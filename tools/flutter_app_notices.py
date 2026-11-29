#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Stage the Flutter apps' component-based supplemental notice pack offline."""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
from zipfile import BadZipFile, ZipFile

from flutter_notice_pack import ASSET, Notices, confined_file, confined_name, file_fact, publish, read_json
from flutter_web_notices import sdk_notices, web_notices

NATIVE_PLATFORMS = {
    'android-apk': ('android-arm64',), 'android-aab': ('android-arm64',),
    'ios-device': ('ios-device-arm64',), 'ios-simulator': ('ios-simulator-arm64',),
    'macos': ('macos-arm64', 'macos-x86_64'),
    'linux': ('linux-arm64', 'linux-x86_64'),
    'windows': ('windows-arm64', 'windows-x86_64'),
    'web': (), 'web-wasm': (),
}
GST_MODULES = ('gstreamer-1.0', 'gstreamer-app-1.0', 'gstreamer-video-1.0')


def legal_name(name):
    return re.fullmatch(r'(?:licen[cs]e|notice|copying|copyright|patent_grant)(?:[._-].*)?',
                        name, re.IGNORECASE) is not None


def plugins(notices, app, platform):
    system = platform.split('-', 1)[0]
    config = read_json(app / '.flutter-plugins-dependencies')
    selected = {}
    for entry in config['plugins'][system]:
        root = Path(entry['path'])
        name = entry['name']
        documents = sorted(p for p in root.iterdir() if p.is_file() and legal_name(p.name))
        for path in documents:
            notices.file(f'{name} · {path.name}', path)
        if not documents:
            notices.gaps.add(f'{name}: no license or notice file at its locked pub package root.')
        info = {'notices': {path.name: file_fact(path) for path in documents}}
        if system in ('ios', 'macos') and entry.get('native_build', True):
            manifests = sorted(p for directory in (root / system, root / 'darwin')
                               for p in directory.glob('*/Package.swift'))
            if len(manifests) != 1:
                raise ValueError(f'{name}: expected one cached local Swift package for {system}; '
                                 'review the changed plugin dependency before an offline app build.')
            manifest = manifests[0]
            # The maintained plugins have no Swift package dependencies except FlutterFramework.
            declarations = re.findall(r'\.package\s*\(([^)]*)\)', manifest.read_text(encoding='utf-8'))
            if any(not re.search(r'\bpath\s*:\s*"\.\./FlutterFramework"\s*$', value)
                   for value in declarations):
                raise ValueError(f'{name}: changed Swift package dependencies in {manifest}; '
                                 'explicitly provision and review their grants before building offline.')
            info['swift_package'] = {manifest.relative_to(root).as_posix(): file_fact(manifest)}
        selected[name] = info
    return selected


def archive_notices(archive):
    names = archive.namelist()
    if len(set(names)) != len(names):
        raise ValueError('Duplicate archive members in Maven notice source')
    for member in names:
        if not confined_name(member.rstrip('/')):
            raise ValueError(f'Unconfined member in Maven notice source: {member!r}')
        path = PurePosixPath(member)
        under_legal_dir = (path.parts and path.parts[0].upper() == 'LICENSES'
                           or len(path.parts) > 1 and path.parts[0].upper() == 'META-INF'
                           and path.parts[1].upper() == 'LICENSES')
        if not member.endswith('/') and (under_legal_dir or legal_name(path.name)):
            yield member, archive.read(member)
        elif member == 'classes.jar' or (member.startswith('libs/') and member.endswith('.jar')):
            with ZipFile(io.BytesIO(archive.read(member))) as nested:
                for name, data in archive_notices(nested):
                    yield f'{member}!/{name}', data


def query(*args):
    if not shutil.which(args[0]):
        return ''
    result = subprocess.run(args, capture_output=True, encoding='utf-8', errors='replace', check=False,
                            env=dict(os.environ, LC_ALL='C'))
    return result.stdout.strip() if result.returncode == 0 else ''


def distro_notices(notices, binary):
    owners = (query('dpkg-query', '-S', str(binary)) or query('dpkg-query', '-S', str(binary.resolve())))
    if owners:
        name = owners.splitlines()[0].split(': ', 1)[0]
        version = query('dpkg-query', '-W', '-f=${Version}', name)
        copyright_ = Path('/usr/share/doc') / name.split(':', 1)[0] / 'copyright'
        if copyright_.is_file():
            label = f'{name} {version}'
            data = copyright_.read_bytes()
            notices.add(f'{label} · distribution copyright', data)
            references = set(re.findall(rb'/usr/share/common-licenses/[\w.+-]+', data))
            for reference in sorted(references):
                path = Path(os.fsdecode(reference.rstrip(b'.')))
                if path.is_file():
                    notices.file(f'{label} · {path.name}', path)
                else:
                    notices.gaps.add(f'{label}: missing distribution grant {path.name}.')
            return label
    owner = query('rpm', '-qf', str(binary.resolve()))
    if owner:
        files = [Path(p) for p in query('rpm', '-q', '--licensefiles', owner).splitlines()]
        files = [p for p in files if p.is_file()]
        for path in files:
            notices.file(f'{owner} · {path.name}', path)
        if files:
            return owner
    notices.gaps.add(f'Linux host library {binary.name}: no owning distro copyright/license file found.')
    return None


def linux_notices(notices):
    result = {}
    for module in (*GST_MODULES, 'gtk+-3.0'):
        version = query('pkg-config', '--modversion', module)
        libdir = query('pkg-config', '--variable=libdir', module)
        library = {'gstreamer-1.0': 'libgstreamer-1.0.so', 'gstreamer-app-1.0': 'libgstapp-1.0.so',
                   'gstreamer-video-1.0': 'libgstvideo-1.0.so', 'gtk+-3.0': 'libgtk-3.so'}[module]
        binary = Path(libdir) / library
        if libdir and binary.is_file():
            result[module] = {'version': version, 'distro_package': distro_notices(notices, binary)}
        else:
            notices.gaps.add(f'Linux host library {module}: package-config library not found.')
    for element in ('v4l2src', 'appsink', 'videoconvert', 'videoscale', 'jpegdec', 'pipewiresrc'):
        result_text = query('gst-inspect-1.0', element)
        filename = re.search(r'^\s*Filename\s+(/[^\r\n]+?)\s*$', result_text, re.MULTILINE)
        metadata = re.search(r'^\s*License\s+(.+?)\s*$', result_text, re.MULTILINE)
        if filename:
            binary = Path(filename[1])
            result[element] = {'distro_package': distro_notices(notices, binary),
                               'declared_license': metadata[1] if metadata else None}
        elif element != 'pipewiresrc':
            notices.gaps.add(f'Linux host runtime: {element} not identified by gst-inspect-1.0.')
    return result


def assemble(app, package, platform, *, runtime=(), gradle_home=None, flutter_sdk=None, runner_ndk=None):
    from flutter_native_notices import native_notices, render_rust_html

    groups = {group: Notices() for group in ('barry', 'zxing', 'zint', 'hanxin', 'runtime', 'flutter', 'android')}
    web = platform.startswith('web')
    if web:
        barry = web_notices(package, groups, render_rust_html)
    else:
        groups['barry'].file('Barry · LICENSE', confined_file(package, 'LICENSE'))
        documents, barry, gaps = native_notices(package, NATIVE_PLATFORMS[platform])
        for group, label, content in documents:
            groups[group].add(label, content)
        groups['runtime'].gaps.update(gaps)

    flutter = groups['flutter']
    selected_plugins = plugins(flutter, app, platform)
    system = platform.split('-', 1)[0]
    templates = app.parent / 'barry-flutter-common'
    groups['barry'].file('Barry brand artwork · NOTICE-BarryLogo', confined_file(templates, 'NOTICE-BarryLogo'))
    flutter.file('Flutter runner template · LICENSE-Flutter', confined_file(templates, 'LICENSE-Flutter'))
    sdk = sdk_notices(flutter, flutter_sdk, web=web)
    host = {}
    android_exclusions = {}
    if system == 'android':
        from flutter_android_notices import android_notices

        documents, native, gaps = android_notices(runtime, gradle_home, runner_ndk, archive_notices)
        for label, data in documents:
            group = ('flutter' if label.startswith('Flutter engine · ')
                     else 'runtime' if label.startswith('Flutter runner Android NDK · ') else 'android')
            groups[group].add(label, data)
        groups['android'].gaps.update(gaps)
        android_exclusions = {name: {**file_fact(confined_file(templates, name)),
                                     'reason': 'Gradle wrapper grant accompanies distributed runner sources, not the runtime.'}
                              for name in ('LICENSE-Gradle', 'NOTICE-Gradle')}
        scope = 'Android system APIs are supplied by the OS, not by this app.'
    elif system == 'linux':
        distro = Notices()
        native = linux_notices(distro)
        for digest, row in distro.entries.items():
            host[digest] = {'attributions': row['labels'], 'text': distro.generated[digest].decode('utf-8'),
                            'reason': 'Host-supplied GTK/GStreamer dependency, not redistributed.'}
        flutter.gaps.update(distro.gaps)
        scope = 'GTK, glibc and GStreamer (including capture elements) are supplied by the Linux host.'
    elif system == 'windows':
        native = {}
        scope = ('Windows Media Foundation, COM and system codecs are provided by Windows. '
                 'If not already present, install the official Microsoft Visual C++ Redistributable. '
                 'No redistribution rights for Windows or Microsoft runtime files are asserted here.')
    elif system in ('macos', 'ios'):
        native = {}
        scope = ('Swift plugin sources are the local locked pub packages. AVFoundation and other Apple '
                 'system frameworks are supplied by the OS. Apple SDK, signing and distribution terms are separate.')
    else:
        native = {}
        scope = 'Both Barry WebAssembly variants ship locally. The browser and camera API are not redistributed.'
    coverage = ('This index includes local notices and gives access to Flutter’s unmodified SDK aggregate. '
                'It is not redistribution clearance or an audit of every host library.\n\n' + scope)
    gaps = sorted(set().union(*(notices.gaps for notices in groups.values())))
    if gaps:
        coverage += '\n\nUnresolved notice coverage:\n' + '\n'.join(f'• {reason}' for reason in gaps)
    titles = {'barry': 'Barry Barcode Scanner', 'zxing': 'ZXing barcode tables', 'zint': 'Zint barcode tables',
              'hanxin': 'Han Xin Code attribution',
              'runtime': 'Rust and WebAssembly runtime' if web else 'Rust and native runtime',
              'flutter': 'Flutter and packages', 'android': 'Android runtime libraries'}
    assets, rows, generated_bytes = publish(app, package, [(titles[key], value) for key, value in groups.items()], coverage)
    return {'asset': assets, 'menu_rows': rows, 'generated_bytes': generated_bytes,
            'barry': barry, 'pub_plugins': selected_plugins, 'sdk': sdk,
            'native_dependencies': native, 'host_notices': host, 'android_source_only': android_exclusions,
            'coverage_gaps': gaps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app-dir', type=Path, required=True, help='App root, after locked flutter pub get')
    parser.add_argument('--package', type=Path, required=True, help='Assembled Barry Flutter package used by this app')
    parser.add_argument('--platform', choices=NATIVE_PLATFORMS, required=True)
    parser.add_argument('--publication-sha256', help='Trusted SHA-256 of the publication beside a detached package')
    parser.add_argument('--flutter-sdk', type=Path, help='Selected Flutter SDK root, otherwise from BARRY_FLUTTER or PATH')
    parser.add_argument('--audit', type=Path, help='Write the selection and asset audit as JSON to a fresh file')
    args = parser.parse_args()
    try:
        from flutter_apps import verify_package

        package, _, publication = verify_package(args.package, args.publication_sha256)
        app = args.app_dir.resolve()
        executable = shutil.which(os.environ.get('BARRY_FLUTTER', 'flutter'))
        sdk = args.flutter_sdk.resolve() if args.flutter_sdk else (
            Path(executable).resolve().parents[1] if executable else None)
        runner_ndk = None
        if args.platform.startswith('android-'):
            from flutter_android_notices import ide_runner_ndk

            runner_ndk = ide_runner_ndk(app, sdk)
        if args.audit and (args.audit.exists() or args.audit.is_symlink()):
            raise ValueError(f'Refusing to replace notice audit: {args.audit}')
        evidence = assemble(app, package, args.platform, flutter_sdk=sdk, runner_ndk=runner_ndk)
        if args.audit:
            with args.audit.open('x', encoding='utf-8') as stream:
                json.dump({**evidence, 'package': publication}, stream, ensure_ascii=False, indent=2)
                stream.write('\n')
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        parser.exit(2, f'{error}\nExplicitly build/select Barry and run Flutter pub get first.\n')
    print(args.app_dir / ASSET)
    for gap in evidence['coverage_gaps']:
        print(f'Notice: {gap}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
