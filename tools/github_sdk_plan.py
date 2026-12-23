# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Select detached consumers and bind their request to one Docker run attempt."""
import json
import os
from pathlib import Path
import re

from release_version import validate_version
from sdk_acceptance_routes import package


def _targets(release):
    jobs = []

    def add(host, routes, hardware='desktop'):
        for route in routes.split():
            kit = package(route)
            extension = '.zip' if kit == 'xcframework' else '.tar.zst'
            jobs.append(dict(host=host, hardware=hardware, route=route,
                             archive=f'barry-{kit}-{release}{extension}'))

    for system in ('linux', 'macos', 'windows'):
        for cpu in ('x86_64', 'arm64'):
            host = system + '-' + cpu
            add(host, 'native rust java python flutter-desktop')
            if system == 'linux' or host == 'macos-arm64':
                add(host, 'python-source-host python-source-wheels')
            if system == 'macos':
                add(host, 'ios xcframework', 'simulator')
        studio = system + ('-arm64' if system == 'macos' else '-x86_64')
        add(studio, 'android-studio java-studio', 'studio')
    for abi in ('arm64-v8a', 'x86_64'):
        for page in (4096, 16384):
            add('linux-x86_64', 'android android-kotlin android-prefab android-camera java-android java-private',
                f'art-{abi}-{page}')
    add('linux-x86_64', 'flutter-android', 'android-arm64')
    add('macos-arm64', 'flutter-ios', 'simulator')
    add('linux-x86_64', 'wasm flutter-web-js flutter-web-wasm', 'browser')
    return jobs


def producer_run(api, repository, run_id):
    run = api.get(f'actions/runs/{run_id}')
    if (run['id'] != run_id or run['repository']['full_name'] != repository
            or run['path'] != '.github/workflows/docker-build.yml'
            or type(run['run_attempt']) is not int or run['run_attempt'] < 1
            or not re.fullmatch('[a-f0-9]{40}', run['head_sha'])):
        raise ValueError('Expected the selected Docker full build in this repository')
    return run


def require_tag(run, repository, tag, sha):
    # The REST head_branch can be null for tags. The Actions ref itself must be
    # refs/tags/<tag> in both the manual plan and the publisher.
    if (run['event'] != 'push' or run['head_repository']['full_name'] != repository
            or run['head_branch'] not in (None, tag) or run['head_sha'] != sha
            or run['status'] not in ('waiting', 'in_progress') or run['conclusion'] is not None):
        raise ValueError('Expected the active tagged producer at the dispatch commit')


def request(repository, producer, release, pin, ref, sdk_id, sdk_attempt):
    return dict(repository=repository, producer_run_id=producer['id'], producer_attempt=producer['run_attempt'],
                producer_sha=producer['head_sha'], release=release, checksums_sha256=pin,
                sdk_ref=ref, sdk_run_id=sdk_id, sdk_attempt=sdk_attempt,
                initial_status='unexecuted', targets=_targets(release))


def request_bytes(data):
    # Raw release requests are reproducible so the reviewer can check GitHub's
    # artifact digest without extracting or interpreting any consumer upload.
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode('ascii')


def plan(api, env):
    repository = env['GITHUB_REPOSITORY']
    release, pin = env['RELEASE'], env['PIN']
    version, _, suffix = release.partition('-')
    validate_version(version)
    if release != version and not re.fullmatch('[0-9]{12}-[a-f0-9]{7}(-testsFailed)?', suffix):
        raise ValueError('Expected an exact Docker snapshot or plain release version')
    if not re.fullmatch('[a-f0-9]{64}', pin):
        raise ValueError('Expected exact lowercase SHA-256 pin')
    if not re.fullmatch('[1-9][0-9]*', env['PRODUCER_RUN']):
        raise ValueError('Expected a positive Docker workflow run ID')
    producer = producer_run(api, repository, int(env['PRODUCER_RUN']))
    ref = env['GITHUB_REF']
    if release == version:
        tag = 'v' + version
        if ref != 'refs/tags/' + tag or env['GITHUB_REF_PROTECTED'] != 'true':
            raise ValueError('Dispatch release acceptance on the exact protected tag')
        require_tag(producer, repository, tag, env['GITHUB_SHA'])
    return request(repository, producer, release, pin, ref, int(env['GITHUB_RUN_ID']), int(env['GITHUB_RUN_ATTEMPT']))


if __name__ == '__main__':
    from github_api import GitHub

    data = plan(GitHub(os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_TOKEN']), os.environ)
    Path('requested.json').write_bytes(request_bytes(data))
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        print('matrix=' + json.dumps({'include': data['targets']}), file=output)
