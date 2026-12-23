# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Select one Docker invocation's downloads and bind reviewed bytes to Actions IDs."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import github_tag
import release_packages
from docker_distribution import _snapshot_suffix
from github_api import GitHub
from github_review import clearance_comment, review_history
from release_version import library_version
from rust_build_proof import facts
from test import validate_run_id

ROOT = Path(__file__).resolve().parents[1]


def _output(**values):
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        for key, value in values.items():
            if '\n' in str(value) or '\r' in str(value):
                raise ValueError(f'invalid multiline output: {key}')
            print(f'{key}={value}', file=output)


def upload_names(version):
    """The upload step responsible for each release asset, also used at promotion."""
    kits, overview, report = release_packages.asset_names(version, tested=True)
    framework, sums = release_packages.companions(version)
    return {**{key.replace('-', '_'): name for key, name in kits.items()},
            'xcframework': framework, 'overview': overview, 'report': report, 'checksums': sums}


def _run(delivery):
    # The tagged runner must start with no dist tree. Snapshots always use a fresh destination.
    tests = delivery / 'tests'
    run, = tests.iterdir()
    if tests.is_symlink() or run.is_symlink() or not run.is_dir():
        raise ValueError('expected a single Docker test attempt')
    validate_run_id(run.name)
    return run


def select_downloads(delivery, version, verdict, *, tag, sha):
    """Only expose package paths after a verified build. Never promote failed snapshots."""
    packages = delivery / 'packages'
    tests = delivery / 'tests'
    if verdict and (tag or verdict != 1 or not packages.exists()):
        return {'diagnostics': tests} if tests.is_dir() and not tests.is_symlink() else {}
    run = _run(delivery)
    suffix = '' if tag else _snapshot_suffix(run.name, verdict, sha)
    release_packages.verify_downloads(packages, version, tested=True, suffix=suffix)
    if not tag:
        return {'packages': packages}

    # The installer has already authenticated the raw selection, journals, HTML and SDKs.
    # Bind this candidate to that installed selection, never an older passing attempt.
    publication = facts(delivery / 'publication.json')['sha256']
    attempt = json.loads((run / 'attempt.json').read_bytes())
    expected = dict(library_version=version, run_id=run.name, suites=['all'], status='passed',
                    exit_code=0, publication_sha256=publication, qualification=False)
    names = upload_names(version)
    if (tag != 'v' + version or any(attempt.get(k) != v for k, v in expected.items())
            or facts(run / 'test-results.html') != facts(packages / names['report'])):
        raise ValueError('release requires the original passing all attempt, report and publication')
    return dict(packages=packages, publication_sha256=publication, test_run=run.name,
                pin=facts(packages / names['checksums'])['sha256'], tag=tag, sha=sha)


def build():
    tag = github_tag.select(ROOT, os.environ)
    args = [sys.executable, '-u', 'tools/build.py', '--docker', '--suite']
    if tag:
        sha = github_tag.commit(ROOT)
        delivery = ROOT / 'dist'
        if os.path.lexists(delivery):
            raise ValueError('release builds require a fresh checkout without dist')
        args.append('all')
    else:
        sha = os.environ['GITHUB_SHA']
        delivery = Path(tempfile.mkdtemp(dir=os.environ['RUNNER_TEMP'], prefix='barry-snapshot.')) / 'delivery'
        args.extend(['all-small', '--snapshot-output', str(delivery), '--snapshot-commit', sha])
    verdict = subprocess.run(args, cwd=ROOT).returncode
    _output(verdict=verdict)
    _output(**select_downloads(delivery, library_version(ROOT), verdict, tag=tag, sha=sha))


def seal_assets(directory, version, pin, steps):
    """Check every raw upload receipt against the independently pinned checksum list."""
    names = upload_names(version)
    checksums = (directory / names['checksums']).read_bytes()
    if hashlib.sha256(checksums).hexdigest() != pin:
        raise ValueError('verified checksum list changed during upload')
    hashes = {name: digest for digest, name in (line.split('  ', 1) for line in checksums.decode('ascii').splitlines())}
    hashes[names['checksums']] = pin
    assets = {}
    ids = set()
    for key, name in names.items():
        step = steps[key]
        outputs = step['outputs']
        identifier = int(outputs['artifact-id'])
        digest = outputs['artifact-digest'].removeprefix('sha256:')
        if (step['outcome'] != 'success' or digest != hashes[name] or identifier <= 0 or identifier in ids):
            raise ValueError(f'unverified upload: {name}')
        assets[name] = dict(id=identifier, sha256=digest, size=(directory / name).stat().st_size)
        ids.add(identifier)
    return assets


def seal():
    env = os.environ
    steps = json.loads(env['UPLOAD_STEPS'])
    result = steps['build']['outputs']
    tag = result['tag']
    version = tag[1:]
    notes = github_tag.notes(ROOT, tag)
    assets = seal_assets(Path(result['packages']), version, result['pin'], steps)
    candidate = dict(repository=env['GITHUB_REPOSITORY'], run_id=int(env['GITHUB_RUN_ID']),
                     attempt=int(env['GITHUB_RUN_ATTEMPT']), version=version, assets=assets,
                     notes_sha256=hashlib.sha256(notes.encode()).hexdigest(),
                     **{k: result[k] for k in ('tag', 'sha', 'publication_sha256', 'test_run', 'pin')})
    api = GitHub(candidate['repository'], env['GH_TOKEN'])
    previous = review_history(api, candidate['run_id'])
    _output(candidate=json.dumps(candidate, separators=(',', ':')), previous=previous)
    base = f"{env['GITHUB_SERVER_URL']}/{candidate['repository']}/actions/runs/{candidate['run_id']}"
    report = assets[upload_names(version)['report']]
    with open(env['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
        print(f"## {tag} · `{candidate['sha']}`\n\n"
              f"Docker `all` passed: `{result['test_run']}` · [HTML report]({base}/artifacts/{report['id']})\n\n"
              f"Producer run `{candidate['run_id']}`, attempt `{candidate['attempt']}` · "
              f"SHA256SUMS pin `{result['pin']}`.\n\n"
              f"Review the original downloads and confirm redistribution rights. Only after clearance, "
              f"approve `github-release` in **Review deployments** with this exact comment:\n\n"
              f"```text\n{clearance_comment(candidate)}\n```\n\n"
              f"### Release notes\n\n{notes}", file=summary)


if __name__ == '__main__':
    {'build': build, 'seal': seal}[sys.argv[1]]()
