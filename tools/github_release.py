# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Publish the approved tag build. Never run or unpack downloaded software."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

import github_tag
from github_api import GitHub, publish, resolve_tag
from github_candidate import ROOT, upload_names
from github_review import authorize
from release_packages import verify_downloads
from test import validate_run_id


def approved_source(candidate, env, root):
    tag = candidate['tag']
    if (env['BARRY_RELEASE_ENABLED'] != 'true' or env['BARRY_RELEASE_READY'] != 'true'
            or env['GITHUB_EVENT_NAME'] != 'push' or env['GITHUB_REF_PROTECTED'] != 'true'
            or env['GITHUB_REF'] != 'refs/tags/' + tag or tag != 'v' + candidate['version']
            or env['GITHUB_REPOSITORY'] != candidate['repository']
            or int(env['GITHUB_RUN_ID']) != candidate['run_id']
            or int(env['GITHUB_RUN_ATTEMPT']) != candidate['attempt']
            or github_tag.commit(root) != candidate['sha']):
        raise ValueError('publication disabled or release identity changed')
    validate_run_id(candidate['test_run'])
    notes = github_tag.notes(root, tag)
    if hashlib.sha256(notes.encode()).hexdigest() != candidate['notes_sha256']:
        raise ValueError('release notes changed')
    return notes


def retrieve(api, candidate, directory):
    version = candidate['version']
    names = upload_names(version)
    assets = candidate['assets']
    run = candidate['run_id']
    inventory = api.get(f'actions/runs/{run}/artifacts?per_page=100')
    rows = inventory['artifacts']
    expected = set(names.values())
    if (assets.keys() != expected or inventory['total_count'] != len(expected) or len(rows) != len(expected)
            or {row['name'] for row in rows} != expected or len({row['id'] for row in rows}) != len(expected)):
        raise ValueError('unexpected release artifact inventory')
    for row in rows:
        name = row['name']
        asset = assets[name]
        if (row['id'] != asset['id'] or row['expired'] is not False or row['size_in_bytes'] != asset['size']
                or row['digest'] != 'sha256:' + asset['sha256']):
            raise ValueError(f'changed or expired artifact: {name}')

    directory.mkdir()
    for name, asset in assets.items():
        # GitHub's REST route ends in /zip even for a single archive:false upload.
        # Store the response verbatim, not the contents of the SwiftPM ZIP.
        path = directory / name
        api.download(f"actions/artifacts/{asset['id']}/zip", path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size != asset['size']:
            raise ValueError(f'invalid downloaded artifact: {name}')
    sums = names['checksums']
    expected_list = ''.join(f"{assets[name]['sha256']}  {name}\n" for name in sorted(expected - {sums})).encode('ascii')
    if (hashlib.sha256(expected_list).hexdigest() != candidate['pin'] or assets[sums]['sha256'] != candidate['pin']
            or (directory / sums).read_bytes() != expected_list):
        raise ValueError('downloaded checksums differ from the approved list')
    verify_downloads(directory, version, tested=True)


def promote(api, candidate, previous, env, root, directory):
    notes = approved_source(candidate, env, root)
    authorize(api, candidate, previous)
    if resolve_tag(api, candidate['tag']) != candidate['sha']:
        raise ValueError('release tag moved since build')
    retrieve(api, candidate, directory)
    return publish(api, candidate, directory, notes)


if __name__ == '__main__':
    api = GitHub(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'])
    with tempfile.TemporaryDirectory(dir=os.environ['RUNNER_TEMP']) as work:
        url = promote(api, json.loads(os.environ['CANDIDATE']), os.environ['PREVIOUS_REVIEWS'],
                      os.environ, ROOT, Path(work) / 'assets')
        print(f'Published {url}')
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as output:
            print(f'Published {url}', file=output)
