# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Collect Android runtime notices from the selected Gradle variant and runner NDK."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import ZipFile


_PROJECT = Path(__file__).resolve().parents[1]
_DATA = _PROJECT / 'tools/flutter_notice_data'
_APACHE = 'src/rust/LICENSE-Code128'  # The complete, unmodified Apache License 2.0.
_APACHE_SHA256 = 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'
_LIBYUV = 'camerax-libyuv-LICENSE.txt'
_LIBYUV_SOURCE = 'camerax-libyuv-source.json'
_LIBYUV_SHA256 = '2b2cc1180c7e6988328ad2033b04b80117419db9c4c584918bbb3cfec7e9364f'
_CAMERA = 'androidx.camera:camera-core:1.6.2'
_PROTOBUF = 'androidx.datastore:datastore-preferences-external-protobuf:1.2.1'
_PROTOBUF_GRANT = 'a01b712fbb30f80b86851468b6fa58e80eab68f69f325e88bbc7ddf47cf1b063'
_BSD_URL = 'https://opensource.org/licenses/BSD-3-Clause'
_ENGINE = 'Flutter engine'
_NDK = 'Flutter runner Android NDK'


def _facts(data):
    return {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}


def _ordinary_file(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f'Missing or non-ordinary Android notice input: {path}')
    return path


def _location(path, cache):
    if cache is not None and path.is_relative_to(cache):
        return path.relative_to(cache).as_posix()
    return path.name


def _coordinate(value):
    part = r'[A-Za-z0-9_][A-Za-z0-9_.+-]*'
    if not isinstance(value, str) or not re.fullmatch(rf'{part}(?::{part}){{2}}', value):
        raise ValueError(f'Invalid Maven coordinate: {value!r}')
    return value.split(':')


def _cache_module(cache, coordinate):
    parts = _coordinate(coordinate)
    return cache.joinpath(*parts) if cache is not None else None


def _pom_model(data, coordinate):
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        raise ValueError(f'Malformed cached POM for {coordinate}.') from error
    if root.tag not in ('project', '{http://maven.apache.org/POM/4.0.0}project'):
        raise ValueError(f'Unsupported cached POM root for {coordinate}: {root.tag}.')
    licenses = []
    for license_ in root.findall('{*}licenses/{*}license'):
        fields = {key: license_.findtext(f'{{*}}{key}', '').strip()
                  for key in ('name', 'url', 'distribution', 'comments')}
        if any(fields.values()) and fields not in licenses:
            licenses.append(fields)
    licenses.sort(key=lambda fields: tuple(fields.values()))
    parent = root.find('{*}parent')
    if licenses or parent is None:
        return licenses, None
    # Gradle's cache is the source of explicit parents, not a POM's relativePath
    # (which addresses a developer checkout, not this selected runtime variant).
    coordinate = ':'.join(parent.findtext(f'{{*}}{key}', '').strip()
                          for key in ('groupId', 'artifactId', 'version'))
    _coordinate(coordinate)
    return licenses, coordinate


def _pom_licenses(cache, module, binary):
    chain = []
    seen = set()
    coordinate = module
    while coordinate is not None:
        if coordinate in seen:
            raise ValueError(f'Cyclic cached POM inheritance for {module}: {coordinate}.')
        seen.add(coordinate)
        _, artifact, version = _coordinate(coordinate)
        filename = f'{artifact}-{version}.pom'
        root = _cache_module(cache, coordinate)
        candidates = set(root.glob(f'*/{filename}')) if root is not None else set()
        if coordinate == module:
            local = binary.parent / filename
            if local.exists() or local.is_symlink():
                candidates.add(local)
        if not candidates:
            return [], chain, f'no cached POM for {coordinate}'
        record = {'coordinate': coordinate, 'files': []}
        chain.append(record)
        models = {}
        for path in sorted(candidates):
            data = _ordinary_file(path).read_bytes()
            facts = _facts(data)
            record['files'].append({'path': _location(path, cache), **facts})
            if facts['sha256'] not in models:
                models[facts['sha256']] = _pom_model(data, coordinate)
        licenses, parent = next(iter(models.values()))
        if any(model != (licenses, parent) for model in models.values()):
            raise ValueError(f'Conflicting cached POM license declarations for {coordinate}.')
        if licenses:
            return licenses, chain, None
        coordinate = parent
    return [], chain, 'no direct or inherited POM license declaration'


def _family(module):
    group, artifact, _ = _coordinate(module)
    if group == 'io.flutter' and re.fullmatch(
            r'(?:flutter_embedding|arm64_v8a|armeabi_v7a|x86(?:_64)?)_(?:debug|profile|release)', artifact):
        return _ENGINE
    if group == 'androidx.camera' or group.startswith('androidx.camera.'):
        return 'CameraX'
    if group.startswith('androidx.'):
        return {'androidx.datastore': 'AndroidX DataStore', 'androidx.media3': 'AndroidX Media3'}.get(group, 'AndroidX Jetpack')
    if group == 'org.jetbrains.kotlin':
        return 'Kotlin standard library'
    if group == 'org.jetbrains.kotlinx':
        for prefix, family in (('atomicfu', 'Kotlin atomicfu'), ('kotlinx-coroutines', 'Kotlin coroutines'),
                               ('kotlinx-serialization', 'Kotlin serialization')):
            if artifact == prefix or artifact.startswith(prefix + '-'):
                return family
        return 'Kotlin extensions'
    return {'com.squareup.okio': 'Okio', 'com.getkeepsafe.relinker': 'ReLinker',
            'com.google.guava': 'Google Guava', 'com.google.dagger': 'Google Dagger',
            'com.google.auto.value': 'Google AutoValue', 'com.google.errorprone': 'Google Error Prone',
            'com.google.j2objc': 'Google J2ObjC',
            'org.jetbrains': 'JetBrains annotations', 'org.jspecify': 'JSpecify',
            'jakarta.inject': 'Jakarta Dependency Injection', 'javax.inject': 'JSR 330 Dependency Injection'}.get(group, group)


def _archive(path, archive_notices):
    with _ordinary_file(path).open('rb') as source:
        fact = {'sha256': hashlib.file_digest(source, 'sha256').hexdigest(),
                'size': os.fstat(source.fileno()).st_size}
        if path.suffix.lower() not in ('.aar', '.jar'):
            return fact, []
        with ZipFile(source) as archive:
            members = sorted(archive_notices(archive))
    return fact, members


def _apache_declaration(declaration):
    name, url = declaration['name'].lower(), declaration['url'].lower()
    return (name in {'apache-2.0', 'apache 2.0', 'apache license 2.0', 'apache license, version 2.0',
                     'the apache license, version 2.0', 'the apache software license, version 2.0'}
            and (not url or re.fullmatch(
                r'https?://(?:www\.)?apache\.org/licenses/license-2\.0(?:\.txt|\.html)?', url) is not None))


def _retained_grant(path, expected):
    data = _ordinary_file(path).read_bytes()
    fact = _facts(data)
    if fact['sha256'] != expected:
        raise ValueError(f'Changed retained Android grant: {path.name}.')
    return data, {'source': path.relative_to(_PROJECT).as_posix(), **fact}


def _camera_grant(archive, licenses, poms):
    source = _ordinary_file(_DATA / _LIBYUV_SOURCE).read_bytes()
    proof = json.loads(source)
    if (proof['coordinate'] != _CAMERA or proof['grant_sha256'] != _LIBYUV_SHA256
            or proof['declared_license'] != 'BSD-3-Clause' or proof['declaration_url'] != _BSD_URL):
        raise ValueError('Invalid CameraX libyuv grant provenance.')
    if archive != proof['archive']:
        raise ValueError(f'Changed reviewed CameraX AAR for {_CAMERA}.')
    if poms and (poms[0]['coordinate'] != _CAMERA or any(
            {'sha256': file['sha256'], 'size': file['size']} != proof['pom'] for file in poms[0]['files']
    ) or not any((row['name'], row['url']) == ('BSD-3-Clause', _BSD_URL) for row in licenses)):
        raise ValueError(f'Changed reviewed CameraX POM for {_CAMERA}.')
    data, fact = _retained_grant(_DATA / _LIBYUV, _LIBYUV_SHA256)
    fact.update({'provenance': proof, 'provenance_file': {
        'source': f'tools/flutter_notice_data/{_LIBYUV_SOURCE}', **_facts(source),
    }})
    return data, fact


def _maven_notices(runtime, gradle_home, archive_notices, documents, gaps):
    cache = Path(gradle_home) / 'caches/modules-2/files-2.1' if gradle_home is not None else None
    artifacts = []
    family_modules = {}
    seen = set()
    apache = None
    for row in sorted(runtime, key=lambda value: (value['module'], value['file'])):
        module = row['module']
        family = _family(module)
        binary = Path(row['file'])
        identity = (module, binary.resolve())
        if identity in seen:
            continue
        seen.add(identity)
        family_modules.setdefault(family, {}).setdefault(module, set())
        root = _cache_module(cache, module)
        sources = set(root.glob('*/*-sources.jar')) if root is not None else set()
        licenses, poms, missing = _pom_licenses(cache, module, binary)
        if missing and family != _ENGINE:
            gaps.add(f'{module}: {missing}; publisher grant coverage is not verified.')
        record = {'coordinate': module, 'family': family, 'poms': poms,
                  'pom_declarations': licenses, 'archives': [], 'grant_sources': []}
        archives = [(path, *_archive(path, archive_notices)) for path in (binary, *sorted(sources - {binary}))]
        embedded = set()
        label = f'{family} · {module}'
        for path, fact, members in archives:
            filename = path.name
            if any(p.name == filename and other != fact for p, other, _ in archives):
                filename += f" ({fact['sha256'][:12]})"
            origin = 'runtime artifact' if path == binary else 'cached sources'
            archive = {'path': _location(path, cache), **fact, 'role': origin, 'notices': {}}
            for member, content in members:
                if member in archive['notices']:
                    raise ValueError(f'Duplicate legal member for {module}: {filename}!/{member}.')
                notice = _facts(content)
                archive['notices'][member] = notice
                if not content:
                    gaps.add(f'{module}: empty archive notice {filename}!/{member}.')
                    continue
                embedded.add(notice['sha256'])
                documents.append((f'{label} · {filename}!/{member}', content))
            record['archives'].append(archive)
        if binary.suffix.lower() not in ('.aar', '.jar'):
            gaps.add(f'{module}: cannot inspect embedded legal text in runtime artifact {binary.name}.')
        if module == _CAMERA:
            grant, proof = _camera_grant(archives[0][1], licenses, poms)
            source = proof['provenance']
            family_modules[family][module].add(f"libyuv publisher grant: {source['full_grant_url']} — {source['scope']}")
            documents.append((f'{label} · libyuv copyright and BSD grant', grant))
            record['grant_sources'].append(proof)
        for declaration in licenses:
            fields = ', '.join(f'{key}: {value}' for key, value in declaration.items() if value)
            declared_by = poms[-1]['coordinate']
            attribution = f'Declared by {declared_by}' if declared_by == module else f'Inherited from {declared_by}'
            family_modules[family][module].add(f'{attribution}: {fields}')
            if _apache_declaration(declaration):
                if apache is None:
                    apache = _retained_grant(_PROJECT / _APACHE, _APACHE_SHA256)
                grant, proof = apache
                documents.append((f'{label} · Apache License 2.0', grant))
                record['grant_sources'].append(proof)
            elif (declaration['name'], declaration['url']) == ('BSD-3-Clause', _BSD_URL) and module == _CAMERA:
                continue  # Verified CameraX/libyuv provenance above.
            elif ((declaration['name'], declaration['url']) == ('BSD-3-Clause', _BSD_URL)
                  and module == _PROTOBUF and _PROTOBUF_GRANT in embedded):
                gaps.add(f'{module}: the publisher BSD text is retained, but it has no copyright attribution line.')
                record['grant_sources'].append({'sha256': _PROTOBUF_GRANT, 'source': 'embedded publisher BSD grant'})
            else:
                gaps.add(f"{module}: full text for the POM grant {declaration['name'] or declaration['url']} is not verified; "
                         'any embedded or cached source notices are retained.')
        if family == _ENGINE:
            record['publisher_notices'] = 'Flutter engine aggregate (NOTICES.Z), retained by the app'
        artifacts.append(record)
    if not artifacts:
        gaps.add('Android: resolved Maven runtime inventory was not supplied. '
                 'Use tools/flutter_apps.py to stage the actual APK or AAB dependencies.')
    for family, modules in sorted(family_modules.items()):
        lines = ['Resolved runtime artifacts', '', 'Maven POM declarations below identify licensing; they are not grant text.', '']
        for module, declarations in sorted(modules.items()):
            lines.extend((module, *(f'  {value}' for value in sorted(declarations))))
        documents.append((f'{family} · resolved coordinates and POM declarations', ('\n'.join(lines) + '\n').encode('utf-8')))
    return artifacts


def _ndk_revision(data):
    revision = re.findall(rb'^Pkg\.Revision[ \t]*=[ \t]*([0-9]+\.[0-9]+\.[0-9]+)[ \t]*\r?$', data, re.MULTILINE)
    return revision[0].decode('ascii') if len(revision) == 1 else None


def _local_android_paths(path):
    if not path.is_file():
        return {}
    paths = {}
    # Read the uncomplicated subset written by Flutter's updateLocalProperties.
    # Reject ambiguous or unsupported Java property escapes rather than guess.
    for line in path.read_text(encoding='utf-8').splitlines():
        key_match = re.match(r'\s*(flutter\.sdk|sdk\.dir|ndk\.dir)(?=[\s=:]|$)', line)
        if not key_match:
            continue
        key = key_match[1]
        match = re.fullmatch(r'\s*=\s*(.*?)\s*', line[key_match.end():])
        if (key == 'ndk.dir' or key in paths or match is None or not match[1]
                or re.search(r'\\(?![\\: =])', match[1])):
            raise ValueError(f'Ambiguous local Android selection: {key}')
        paths[key] = Path(re.sub(r'\\([\\: =])', r'\1', match[1]))
    return paths


def ide_runner_ndk(app, flutter_sdk):
    """Infer only an unambiguous local SDK selection matching Flutter's NDK pin."""
    try:
        local = _local_android_paths(app / 'android/local.properties')
        sdk = Path(flutter_sdk) if flutter_sdk is not None else local.get('flutter.sdk')
        if sdk is None or not sdk.is_absolute():
            return None
        if 'flutter.sdk' in local and local['flutter.sdk'].resolve() != sdk.resolve():
            return None
        extension = sdk / 'packages/flutter_tools/gradle/src/main/kotlin/FlutterExtension.kt'
        pins = re.findall(r'^\s*val ndkVersion:\s*String\s*=\s*"([0-9.]+)"',
                          extension.read_text(encoding='utf-8'), re.MULTILINE)
        if len(pins) != 1:
            return None
        roots = {Path(os.environ[key]) for key in ('ANDROID_HOME', 'ANDROID_SDK_ROOT') if os.environ.get(key)}
        if 'sdk.dir' in local:
            roots.add(local['sdk.dir'])
        if not roots or any(not root.is_absolute() for root in roots):
            return None
        candidates = {(root / 'ndk' / pins[0]).resolve() for root in roots}
        if len(candidates) != 1:
            return None
        ndk = candidates.pop()
        if os.environ.get('ANDROID_NDK_HOME') and Path(os.environ['ANDROID_NDK_HOME']).resolve() != ndk:
            return None
        return ndk if _ndk_revision(_ordinary_file(ndk / 'source.properties').read_bytes()) == pins[0] else None
    except (OSError, UnicodeError, ValueError):
        return None


def _runner_notices(runner_ndk, documents, gaps):
    if runner_ndk is None:
        gaps.add('Android: the selected Flutter runner NDK could not be identified. '
                 'Use tools/flutter_apps.py to stage its runtime grants.')
        return {'selection': 'unverified'}
    root = Path(runner_ndk).resolve()
    props = _ordinary_file(root / 'source.properties').read_bytes()
    revision = _ndk_revision(props)
    if revision is None:
        raise ValueError('Malformed source.properties for the selected Flutter runner NDK.')
    # The Android Flutter runner and JNI plugin both pin flutter.ndkVersion.
    # Clang/LLD can contribute headers, startup objects and static runtime code;
    # a packaged DT_NEEDED list cannot rule this out. Take the selected LLVM
    # and sysroot publisher notices, not the NDK's top-level acquisition pack.
    audit = {'selection': 'selected runner toolchain, separate from the Barry producer NDK',
             'revision': revision, 'source.properties': _facts(props), 'notices': {}, 'excluded': {},
             'scope': 'Complete LLVM and sysroot notices; exact linked archive-member closure is not asserted.'}
    # Inventory candidate runtime inputs for this arm64 runner and its API-21
    # JNI plugin, without claiming which object/section the linker extracted.
    candidates = {}
    patterns = ['lib/clang/*/lib/linux/libclang_rt.builtins-aarch64-android.a']
    for api in (21, 24):
        for name in ('crtbegin_so.o', 'crtend_so.o'):
            patterns.append(f'sysroot/usr/lib/aarch64-linux-android/{api}/{name}')
    prebuilt_roots = sorted(path for path in (root / 'toolchains/llvm/prebuilt').iterdir()
                            if path.is_dir() and (path / 'sysroot/usr/lib/aarch64-linux-android/24').is_dir())
    if len(prebuilt_roots) != 1 or not prebuilt_roots[0].resolve().is_relative_to(root):
        raise ValueError('Missing or ambiguous selected Flutter runner NDK arm64 prebuilt.')
    prebuilt, = prebuilt_roots
    for pattern in patterns:
        for path in sorted(prebuilt.glob(pattern)):
            if not path.resolve().is_relative_to(root):
                raise ValueError(f'Unconfined Flutter runner NDK runtime input: {path}')
            candidates[path.relative_to(root).as_posix()] = _facts(_ordinary_file(path).read_bytes())
    audit['arm64_runtime_candidates'] = candidates
    for name in ('NOTICE', 'sysroot/NOTICE'):
        path = prebuilt / name
        if not path.resolve().is_relative_to(root):
            raise ValueError(f'Unconfined Flutter runner NDK notice: {path}')
        data = _ordinary_file(path).read_bytes()
        audit['notices'][path.relative_to(root).as_posix()] = _facts(data)
        if data:
            documents.append((f'{_NDK} · {revision} · {name}', data))
        else:
            gaps.add(f'{_NDK} {revision}: publisher {name} is empty.')
    for name in ('NOTICE', 'NOTICE.toolchain'):
        path = root / name
        if path.exists() or path.is_symlink():
            audit['excluded'][name] = {**_facts(_ordinary_file(path).read_bytes()),
                                       'reason': 'Top-level NDK acquisition aggregate. The selected LLVM and '
                                                 'sysroot publisher runtime inventories are retained instead.'}
    return audit


def android_notices(runtime, gradle_home, runner_ndk, archive_notices):
    """Return (label, original bytes) documents, a build audit, and coverage gaps."""
    documents = []
    gaps = set()
    maven = _maven_notices(runtime, gradle_home, archive_notices, documents, gaps)
    ndk = _runner_notices(runner_ndk, documents, gaps)
    return documents, {'maven': maven, 'runner_ndk': ndk}, sorted(gaps)
