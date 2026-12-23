# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Commands for the selected download. No imports from SDK generators or producer state."""
import base64
import json
import os
from pathlib import Path
import re
import sys
import tarfile
import tomllib
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit
from urllib.request import url2pathname

from sdk_fixture import check_result

TOOLS = Path(__file__).resolve().parent
ANDROID = ('android', 'android-kotlin', 'android-prefab', 'android-camera', 'android-studio',
           'java-android', 'java-private', 'java-studio')
FLUTTER = ('flutter-desktop', 'flutter-android', 'flutter-ios', 'flutter-web-js', 'flutter-web-wasm')
PREPARE = (*ANDROID, *FLUTTER, 'python', 'python-source-host', 'python-source-wheels')
ROUTES = (*PREPARE, 'native', 'java', 'rust', 'ios', 'xcframework', 'wasm')
SEQUENCE = ('other', 'multiple', 'binary', 'blank', 'other')


def package(route):
    return 'python-source' if route.startswith('python-source-') else route.split('-')[0]


def check(value, diagnostic):
    if not value:
        raise ValueError(diagnostic)


def needed(job, key):
    if not job.data[key]:
        raise FileNotFoundError(f"{job.data['route']} requires --{key.replace('_', '-')}")
    return job.data[key]


def local(root, path):
    path = path.resolve(strict=True)
    check(path.is_relative_to(root), f'not the selected local Barry: {path} (expected under {root})')
    return path


def executable(name):
    return name + ('.exe' if os.name == 'nt' else '')


def venv(root):
    return root / ('Scripts' if os.name == 'nt' else 'bin')


def gradle(job):
    route = job.data['route']
    flags = {'java-private': ['-Proute=private'], 'android-kotlin': ['-Psample=kotlin'],
             'android-prefab': ['-Psample=prefab'], 'android-camera': ['-Psample=camera']}.get(route, [])
    job.env['BARRY_PYTHON'] = sys.executable
    return 'gradle.bat' if os.name == 'nt' else 'gradle', flags


def prepare(job):
    root, route = job.root, job.data['route']
    if route in ANDROID:
        tool, flags = gradle(job)
        project = root / 'examples/android'
        job.run(tool, '--version', expect=r'Gradle 9\.6\.0', cwd=project)
        job.run(tool, *flags, ':app:prepareExampleDependencies', ':app:assembleDebug',
                ':app:assembleDebugAndroidTest', ':app:assembleRelease', ':app:bundleRelease',
                cwd=project, category='prepare')
        if route.endswith('-studio'):
            job.env['ANDROID_SERIAL'] = needed(job, 'device')
            studio(job, project)
        # Do not let an online Gradle build satisfy the subsequent consumer by being UP-TO-DATE.
        job.run(tool, '--offline', *flags, ':app:clean', cwd=project, category='prepare')
        cache = Path(job.env['GRADLE_USER_HOME']) / 'caches/modules-2/files-2.1/de.firehead.barry'
        check(not cache.exists(), 'registry Barry in prepared Gradle cache')
    elif route in FLUTTER:
        project = root / 'examples'
        flutter = 'flutter.bat' if os.name == 'nt' else 'flutter'
        manifest = (project / 'pubspec.yaml').read_text(encoding='utf-8')
        check(re.search(r'(?m)^  barry:\s+path: [\'"]?\.\./flutter[\'"]?\s*$', manifest)
              and not (project / 'pubspec_overrides.yaml').exists(), 'Flutter must use the sibling path package')
        job.run(flutter, 'precache', cwd=project, category='prepare')
        job.run(flutter, 'pub', 'get', '--enforce-lockfile', cwd=project, category='prepare')
        flutter_package(project)
        if route == 'flutter-android':
            job.run(flutter, 'build', 'apk', '--debug', '--no-pub', '--target-platform=android-arm64',
                    cwd=project, category='prepare')
        if route == 'flutter-ios':
            job.run(flutter, 'build', 'ios', '--simulator', '--debug', '--no-pub', cwd=project, category='prepare')
        if route == 'flutter-desktop' and sys.platform == 'darwin':
            job.run(flutter, 'build', 'macos', '--debug', '--no-pub', cwd=project, category='prepare')
    else:
        job.run(sys.executable, '-m', 'pip', 'download', '--only-binary=:all:', '--require-hashes',
                '-r', 'examples/pillow.txt', '--dest', 'wheelhouse', category='prepare')
        check(all(p.name.lower().startswith('pillow-') for p in (root / 'wheelhouse').iterdir()),
              'unexpected wheel in the Pillow wheelhouse')
        if route == 'python':
            return
        source, = (root / 'python').glob('*.tar.gz')
        project = root / source.name.removesuffix('.tar.gz')
        with tarfile.open(source, 'r:gz') as archive:
            archive.extractall(root, filter='data')
        job.data['source'] = str(project)
        job.run(sys.executable, '-m', 'venv', '.venv', cwd=project, category='prepare')
        python = venv(project / '.venv') / 'python'
        host = route == 'python-source-host'
        if host:
            pin = json.loads((project / 'tools/native-provision.json').read_bytes())['python_packaging']['setuptools']
            job.run(python, '-m', 'pip', 'download', '--no-deps', '--only-binary=:all:', '--dest', '.venv/packaging',
                    pin['url'] + '#sha256=' + pin['sha256'], cwd=project, category='prepare')
            job.run(python, '-m', 'pip', 'install', '--no-index', '--only-binary=:all:', '--find-links',
                    '.venv/packaging', 'setuptools>=77', cwd=project, category='prepare')
        job.run(python, 'tools/provision_native.py', '--scope', 'rust-host-only' if host else 'python',
                cwd=project, category='prepare', timeout=3600)


def read(family, text, payload):
    return dict(family=family, text=text, hex=None if payload is None else bytes(payload).hex())


def json_frames(output, language):
    for i, line in enumerate(output.splitlines()):
        row = json.loads(line)
        if language == 'python':
            check(row['index'] == i, 'out of order Python frame')
        if language == 'native':
            check(row['frame'] == i+1, 'out of order native frame')
        records = []
        for record in row.get('records', row.get('barcodes')):
            if language == 'ios':
                family = {6: 'CODE_39', 11: 'DATA_MATRIX'}[record['symbology']]
                payload = record['payload']
                if payload is not None:
                    payload = base64.b64decode(payload, validate=True)
            elif language == 'native':
                family, payload = record['family'], record['bytes']
                if payload is not None:
                    payload = bytes.fromhex(payload)
            elif language == 'flutter':
                family = {'code39': 'CODE_39', 'dataMatrix': 'DATA_MATRIX'}[record['symbology']]
                payload = record['bytes']
            else:
                family, payload = record['symbology'], record['payload_bytes']
            records.append(read(family, record['text'], payload))
        stop = row.get('stop', row.get('stop_reason', row.get('stopReason')))
        if row['complete'] is True:
            check(stop == 0 or str(stop).lower() == 'complete', 'inconsistent complete frame stop')
            stop = 'complete'
        else:
            check(row['complete'] is False and (stop == 1 or str(stop).lower() == 'deadline'),
                  f'unexpected partial stop: {stop}')
            stop = 'deadline'
        yield row['width'], row['height'], stop, records


def text_frames(output, language):
    java = language == 'java'
    header = r'^Frame (\d+): (\d+)x(\d+)' if java else r'^frame=(\d+) size=(\d+)x(\d+)'
    frames = list(re.finditer(header, output, re.MULTILINE))
    for index, frame in enumerate(frames):
        check(int(frame[1]) == index + 1, 'stale or reordered frame')
        body = output[frame.end():frames[index+1].start() if index+1 < len(frames) else None]
        records = []
        if java:
            stop = 'complete' if 'Complete: ' in body else 'deadline' if 'Partial: DEADLINE' in body else None
            for match in re.finditer(r'^([A-Z_0-9]+): (.*)\n(?:\d+ bytes:([ 0-9a-f]+)\n)?bounds=', body, re.M):
                text = None if match[2] == '<unavailable>' else json.loads(match[2])
                records.append(read(match[1], text, bytes.fromhex(match[3]) if match[3] else None))
        else:
            stop = 'complete' if 'complete=true ' in body else 'deadline' if 'stop=Deadline' in body else None
            for match in re.finditer(r'^([A-Z_0-9]+) text=(?:Some\((".*?")\)|None) bytes=(?:Some\((\[.*?\])\)|None)',
                                     body, re.M):
                records.append(read(match[1], json.loads(match[2] or 'null'), json.loads(match[3] or 'null')))
        check(len(records) == body.count('bounds='), 'unrecognized record format')
        yield int(frame[2]), int(frame[3]), stop, records


def compare(cases, sequence, frames):
    for name, (width, height, stop, records) in zip(sequence, frames, strict=True):
        case = cases[name]
        check((width, height) == (case['width'], case['height']), f'wrong dimensions for {name}')
        check_result(case, stop=stop, reads=records)


def images(job, language, command, *, cwd=None):
    cases = job.data['expected_cases']
    directory = job.root / 'examples/cases'
    parser = text_frames if language in ('java', 'rust') else json_frames
    args, invalid, bad_code = [], directory / 'invalid.gray', 1
    if language == 'native':
        args = ['--ms', '5000']
        # Wrap raw inputs as P5 without re-encoding, letting one scanner see different sizes.
        paths = []
        for name in SEQUENCE:
            case = cases[name]
            path = job.work / f'{name}.pgm'
            if not path.exists():
                with path.open('xb') as stream:
                    stream.write(f"P5\n{case['width']} {case['height']}\n255\n".encode())
                    stream.write((job.root / case['file']).read_bytes())
            paths.append(path)
        case = cases['invalid']
        bad = ['--raw', case['width'], case['height'], case['stride'], invalid]
    else:
        paths = [directory / f'{name}.png' for name in SEQUENCE]
        if language in ('python', 'rust'):
            args = ['--budget-ms', '5000']
        elif language == 'java':
            args = ['ALL', '5000']
        elif language == 'ios':
            bad_code = 2
        bad = [*args, invalid]
    output = job.run(*command, *args, *paths, cwd=cwd, category='user frames')
    compare(cases, SEQUENCE, parser(output, language))
    narrow = {'java': ['CODE_39', '5000'], 'rust': ['--code39'], 'python': ['--family', 'CODE_39'],
              'ios': ['--qr-only'], 'native': ['--family', 'CODE_39']}[language]
    output = job.run(*command, *narrow, paths[0], cwd=cwd, category='excluded family')
    compare({'other': dict(cases['other'], reads=[])}, ['other'], parser(output, language))
    job.run(*command, *bad, cwd=cwd, category='invalid input', code=bad_code,
            expect={'java': 'Invalid image', 'python': 'Cannot read', 'rust': 'Error:',
                    'native': r'(?i)short|truncat|size|invalid|input|raw', 'ios': r'(?i)invalid|image|decode'}[language])
    deadline = {'java': ['ALL', '1'], 'rust': ['--budget-ms', '1'], 'python': ['--budget-ms', '1'],
                'ios': ['--deadline-ms', '1'], 'native': ['--ms', '1']}[language]
    output = job.run(*command, *deadline, paths[0], cwd=cwd, category='deadline',
                     code=3 if language == 'native' else 0)
    compare(cases, ['partial'], parser(output, language))


def python(job):
    root, route = job.root, job.data['route']
    project = Path(job.data.get('source', root))
    host = route == 'python-source-host'
    wheels = route == 'python-source-wheels'
    install = root / ('wheel-test' if wheels else '.venv')
    if host or wheels:
        builder = venv(project / '.venv') / 'python'
        if host:
            job.run(builder, '-m', 'pip', 'install', '--no-index', '--no-deps', '--no-build-isolation', '-e', '.',
                    cwd=project, category='install')
            install = project / '.venv'
        job.run(builder, 'tools/build.py', '--target', *(['rust', '--rust-host-only'] if host else ['python']),
                cwd=project, category='build', timeout=3600)
    bin_dir = venv(install)
    interpreter = bin_dir / executable('python')
    if not host:
        job.run(sys.executable, '-m', 'venv', install, category='install')
        directory = project / ('dist/python' if wheels else 'python')
        if wheels:
            check(len(list(directory.glob('*.whl'))) == 6, 'missing platform wheels')
        job.run(interpreter, '-m', 'pip', 'install', '--no-index', '--only-binary=:all:', '--no-deps',
                '--find-links', directory, 'barry-scanner==' + job.data['publication']['version'], category='install')
    job.run(interpreter, '-m', 'pip', '--version')
    info = json.loads(job.run(bin_dir / executable('barry-backend-info'), category='loading'))
    check(info['platform_key'] == job.data['process'], 'wrong Python platform')
    local(project / 'dist/native' if host else install, Path(info['path']))
    job.run(interpreter, 'examples/scan_gray.py', 'examples/barry.gray', category='fixture',
            expect=r"CODE_39 text='BARRY' bytes=None")
    job.run(interpreter, '-m', 'pip', 'install', '--no-index', '--only-binary=:all:', '--require-hashes', '--force-reinstall',
            '--find-links', 'wheelhouse', '-r', 'examples/pillow.txt', category='install')
    job.run(interpreter, '-m', 'barry', 'examples/barry.png', expect=r'"text":\s*"BARRY"', category='fixture')
    images(job, 'python', [interpreter, 'examples/scan_files.py'])


def rust(job):
    project = job.root / 'examples'
    version = job.data['publication']['version']
    job.run('tar', '-xzf', f'rust/barry-{version}.crate', category='install')
    lock = tomllib.loads((project / 'Cargo.lock').read_text(encoding='utf-8'))
    barry, = [p for p in lock['package'] if p['name'] == 'barry']
    check('source' not in barry and barry['version'] == version, 'registry or wrong Barry in Cargo.lock')
    manifest = tomllib.loads((project / 'Cargo.toml').read_text(encoding='utf-8'))
    dependency = manifest['dependencies']['barry']
    check(isinstance(dependency, dict) and dependency.get('path') == f'../barry-{version}' and
          dependency.get('default-features') is False, 'Cargo Barry is not the selected path dependency')
    guide = (project / 'README.md').read_text(encoding='utf-8')
    toolchain, = set(re.findall(r'rustup run ([0-9.]+) cargo run', guide))
    rustup = ['rustup', 'run', toolchain]
    host = 'aarch64' if job.data['process'].endswith('arm64') else 'x86_64'
    job.run(*rustup, 'rustc', '-vV', expect='host: ' + host + '-')
    job.run(*rustup, 'cargo', '--version')
    check(not any(Path(job.env['CARGO_HOME']).iterdir()), 'Cargo home is not empty')
    job.run(*rustup, 'cargo', 'fetch', '--locked', '--offline', cwd=project, category='install')
    cargo = [*rustup, 'cargo', 'run', '--release', '--locked', '--offline']
    job.run(*cargo, '--bin', 'barry-scan', '--', 'barry.gray', cwd=project, category='fixture',
            expect=r'CODE_39 text=Some\("BARRY"\) bytes=None')
    images(job, 'rust', [*cargo, '--features', 'images', '--bin', 'images', '--'], cwd=project)


def native(job):
    job.run('cmake', '--version')
    job.run('ninja', '--version')
    host = job.data['process']
    for static in (False, True):
        build = job.root / ('build-static' if static else 'build')
        flags = ['-DBARRY_STATIC=ON'] if static else []
        if host.startswith('macos-'):
            flags.append('-DCMAKE_OSX_ARCHITECTURES=' + host.split('-')[1])
        if static and os.name == 'nt':
            compiler = ('aarch64' if host.endswith('arm64') else 'x86_64') + '-w64-mingw32-clang'
            flags.extend(['-DCMAKE_C_COMPILER=' + compiler, '-DCMAKE_CXX_COMPILER=' + compiler + '++'])
        job.run('cmake', '-S', 'examples', '-B', build, '-G', 'Ninja', '-DBarry_TARGET=' + host,
                *flags, category='configure')
        job.run('cmake', '--build', build, category='link')
        for suffix in ('c', 'cpp'):
            job.run(build / executable('scan-' + suffix), 'examples/barry.gray', category='fixture',
                    expect='CODE_39: BARRY')
            images(job, 'native', [build / executable('images-' + suffix)])


def java(job):
    info = job.run('java', '-XshowSettings:properties', '-version')
    arch = re.search(r'os.arch = (\S+)', info)[1]
    check(job.data['process'].endswith({'amd64': 'x86_64', 'aarch64': 'arm64'}.get(arch, arch)),
          'wrong Java process ABI')
    major = int(re.search(r'java.specification.version = (\d+)', info)[1])
    jar = 'java/all/barry-all.jar'
    job.run('javac', '--release', '8', '-cp', jar, '-d', 'classes',
            *sorted(job.root.glob('examples/desktop/src/main/java/example/*.java')), category='compile')
    job.run('jar', 'cf', 'first.jar', '-C', 'classes', '.', category='packaging')
    launch = ['java', *(['--enable-native-access=ALL-UNNAMED'] if major >= 24 else []),
              '-cp', 'first.jar' + os.pathsep + jar]
    job.run(*launch, 'example.FirstScan', 'examples/barry.gray', category='fixture', expect='CODE_39: BARRY')
    images(job, 'java', [*launch, 'example.ScanImages'])


def studio(job, project):
    # Studio import is not Gradle CLI sync. Use a fresh IDE profile, with its own sync log.
    launcher = needed(job, 'studio')
    properties = job.work / 'studio.properties'
    profile = job.work / 'studio'
    properties.write_text(''.join(f'idea.{name}.path={(profile / name).as_posix()}\n'
                                  for name in ('config', 'system', 'log', 'plugins')), encoding='utf-8')
    log_path = profile / 'log/idea.log'
    if log_path.is_file():
        log_path.rename(job.work / 'preparation.log')
    job.env['STUDIO_PROPERTIES'] = str(properties)
    job.run(launcher, project, cwd=project, category='IDE import', timeout=1800)
    log = log_path.read_text(encoding='utf-8')
    sync = [line for line in log.splitlines() if re.search(r'(?i)gradle sync (finished|completed|failed)', line)]
    phase = job.data['phase']
    job.data['studio_' + phase] = [line for line in log.splitlines() if 'Android Studio' in line][:3] + sync
    check(sync and not any('failed' in line.lower() for line in sync) and (project / '.idea/gradle.xml').is_file(),
          'no successful Android Studio sync of the extracted project')
    job.data['ide'] = 'Android Studio default import and sync: ' + phase


def android(job):
    project = job.root / 'examples/android'
    serial = needed(job, 'device')
    job.env['ANDROID_SERIAL'] = serial
    tool, flags = gradle(job)
    job.run('adb', 'version')
    adb = ['adb', '-s', serial, 'shell']
    abi = job.run(*adb, 'getprop', 'ro.product.cpu.abi', expect=r'^(arm64-v8a|x86_64)\s*$').strip()
    job.data['target'] = abi
    page_size = job.run(*adb, 'getconf', 'PAGE_SIZE', expect=r'^(4096|16384)\s*$').strip()
    job.data['page_size'] = int(page_size)
    if job.data['art_target']:
        check(abi + '-' + page_size == job.data['art_target'], 'wrong ART ABI or page size')
    api = job.run(*adb, 'getprop', 'ro.build.version.sdk').strip()
    check(int(api) >= 24, 'requires Android API 24+')
    if job.data['route'].endswith('-studio'):
        studio(job, project)
    job.run(tool, '--offline', *flags, ':app:installDebug', cwd=project,
            expect='BUILD SUCCESSFUL', category='packaging')
    route = job.data['route']
    if route == 'android-camera':
        activity = 'de.firehead.barry.camerax/.CameraActivity'
        test = 'de.firehead.barry.camerax.CameraFixtureTest'
        methods = ['paddedY', 'staleAndExpiredFrames']
    else:
        activity = 'org.example.barry/example.' + ('FirstKotlin' if route == 'android-kotlin' else 'FirstActivity')
        test = 'example.FixtureTest'
        methods = ['firstScan', 'userFrames', 'noImplicitRoute', 'missingFile']
        if route != 'java-private':
            methods.append('alteredFile')
    job.run(*adb, 'am', 'start', '-S', '-W', '-n', activity, expect=r'Status: ok', category='launch')
    for method in methods:
        job.run(tool, '--offline', *flags, f'-Pandroid.testInstrumentationRunnerArguments.class={test}#{method}',
                ':app:connectedDebugAndroidTest', category='ART ' + method, cwd=project, expect='BUILD SUCCESSFUL')
        results = project / 'app/build/outputs/androidTest-results/connected/debug'
        cases = [case for report in results.rglob('TEST-*.xml') for case in ET.parse(report).iter('testcase')
                 if case.get('classname') == test and case.get('name') == method]
        check(len(cases) == 1 and not any(child.tag in ('skipped', 'failure', 'error') for child in cases[0]),
              f'require one executed ART result for {test}#{method}')
        job.data.setdefault('art_results', []).append(dict(cases[0].attrib))


def apple(job):
    job.env['PYTHON'] = sys.executable
    job.run('xcode-select', '-p')
    job.run('xcodebuild', '-version')
    job.run('swift', '--version')
    root, work = job.root, job.work
    arch = job.data['process'].split('-')[1]
    if job.data['route'] == 'xcframework':
        job.run('swift', 'package', 'compute-checksum', work / job.data['archive'],
                expect=job.data['archive_sha256'], category='packaging')
        for sdk, target in [('iphoneos', 'arm64-apple-ios13.0'), ('iphonesimulator',
                            arch + '-apple-ios' + ('14.0' if arch == 'arm64' else '13.0') + '-simulator')]:
            try:
                job.run('sh', TOOLS / 'consumers/ios/build-smoke.sh', '--xcframework', root, '--sdk', sdk,
                        '--target', target, '--output', work / sdk, category='unsigned link')
            finally:
                # The isolated tree is disposable; preserve Swift's separate diagnostics.
                log = work / f'{sdk}.link.log'
                if log.is_file():
                    job.data['steps'][-1]['link_log'] = log.read_text(encoding='utf-8', errors='replace')
                    job.save()
        job.data['runtime'] = 'unexecuted: independent framework link only'
        return
    udid = needed(job, 'device')
    job.run('xcrun', 'simctl', 'list', 'devices', 'booted', expect=re.escape(udid))
    job.run('xcrun', 'simctl', 'bootstatus', udid, category='simulator startup')
    # Simulator runtimes need not include uname; a host utility can even
    # run translated. Check the destination and the actual thin probes.
    job.run('xcrun', 'simctl', 'getenv', udid, 'SIMULATOR_ARCHS',
            expect=rf'\b{arch}\b', category='simulator architectures')
    # Follow the SDK's onboarding order: run the app before the CLI examples.
    apple_app(job, udid)
    spawn = ['xcrun', 'simctl', 'spawn', udid]
    out = work / 'cli'
    job.run('sh', 'examples/ios/build-example.sh', '--consumer-sdk', root, '--manifest-sha256',
            job.data['identity_sha256'], '--sdk', 'iphonesimulator', '--arch', arch, '--output', out,
            category='link')
    for language in ('Swift', 'ObjC'):
        job.run('xcrun', 'lipo', '-archs', out / ('Scan' + language),
                expect=rf'^{arch}\s*$', category='simulator ABI')
        job.run(*spawn, out / ('Scan' + language), root / 'examples/barry.gray',
                category='fixture', expect='Code 39: BARRY')
        images(job, 'ios', [*spawn, out / ('Images' + language)])
    job.run('sh', 'examples/ios/link-scans.sh', work / 'direct', arch, category='direct link')
    for language in ('Swift', 'ObjC'):
        job.run(*spawn, work / 'direct' / ('Scan' + language), root / 'examples/barry.gray',
                category='direct fixture', expect='Code 39: BARRY')


def apple_app(job, udid):
    work = job.work
    copy = work / 'SDK copy'
    job.run('ditto', job.root, copy, category='install')
    # macOS rejects nested sandbox_apply. Only the built-in, already-probed
    # sandbox-exec runner supplies the outer fence for this trusted manifest.
    flags = ['--disable-sandbox'] if job.data['launcher'][0] == 'sandbox-exec' else []
    job.run('swift', 'package', *flags, '--package-path', copy, '--scratch-path', work / 'spm',
            'resolve', category='local SwiftPM')
    project = copy / 'examples/ios/BarryExample.xcodeproj'
    job.run('xcodebuild', '-list', '-project', project, category='IDE import', expect='BarryExample')
    job.run('xcodebuild', '-project', project, '-scheme', 'BarryExample', '-configuration', 'Debug',
            '-destination', 'platform=iOS Simulator,id=' + udid, '-derivedDataPath', work / 'derived',
            'build', category='Xcode build')
    job.data['ide'] = 'selected Xcode project import and build (xcodebuild, not GUI)'
    job.run('xcrun', 'simctl', 'install', udid, work / 'derived/Build/Products/Debug-iphonesimulator/BarryExample.app',
            category='install')
    app = 'de.firehead.barry.example'
    job.run('xcrun', 'simctl', 'launch', '--console', udid, app, category='simulator app',
            expect='Code 39: BARRY', finish=('Code 39: BARRY', lambda: job.run(
                'xcrun', 'simctl', 'terminate', udid, app, category='cleanup')), timeout=120)


def browser(job):
    job.env['BARRY_BROWSER_TOOLS'] = needed(job, 'browser_tools')
    job.env['PYTHON'] = sys.executable
    chromium = needed(job, 'chromium')
    job.run('node', '--version')
    job.run(chromium, '--version')
    return chromium


def flutter_package(project):
    config = project / '.dart_tool/package_config.json'
    barry, = [item for item in json.loads(config.read_bytes())['packages'] if item['name'] == 'barry']
    uri = urlsplit(urljoin(config.as_uri(), barry['rootUri']))
    check(uri.scheme == 'file' and not uri.netloc and Path(url2pathname(uri.path)).resolve() == project.parent / 'flutter',
          'Flutter resolved Barry outside the extracted SDK')


def flutter(job):
    project, route = job.root / 'examples', job.data['route']
    tool = 'flutter.bat' if os.name == 'nt' else 'flutter'
    if route == 'flutter-android':
        job.env['BARRY_FLUTTER_APPS_OFFLINE'] = '1'
    job.run(tool, '--version', cwd=project)
    job.run(tool, 'pub', 'get', '--offline', '--enforce-lockfile', cwd=project, category='install')
    flutter_package(project)
    define = '--dart-define=BARRY_CHECK=true'
    if route.startswith('flutter-web'):
        chromium = browser(job)
        for threaded in (False, True):
            options = ['--wasm'] if route.endswith('wasm') else []
            if threaded:
                options.append('--dart-define=BARRY_THREADS=true')
            job.run(tool, 'build', 'web', '--no-pub', '--no-web-resources-cdn', '--no-web-content-hash',
                    *options, define, cwd=project, category='web build')
            output = job.run('node', TOOLS / 'sdk_acceptance_flutter.mjs', chromium,
                             'threads' if threaded else 'serial', route.split('-')[-1], cwd=project,
                             category='web UI', expect='BARRY_CHECK_DONE')
            flutter_frames(job, output)
            if not threaded:
                (project / 'build/web').rename(job.work / 'serial deployment')
    else:
        device = job.data['process'].split('-')[0] if route == 'flutter-desktop' else needed(job, 'device')
        platforms = json.loads(job.run(tool, 'devices', '--machine', cwd=project))
        selected, = [item for item in platforms if item['id'] == device]
        job.data['target'] = selected
        if route == 'flutter-android':
            check(selected['targetPlatform'] == 'android-arm64', 'expected Android arm64 device')
        elif route == 'flutter-ios':
            check(selected['targetPlatform'] == 'ios' and selected['emulator'], 'expected an iOS simulator')
            job.run('xcrun', 'simctl', 'getenv', device, 'SIMULATOR_ARCHS',
                    expect=r'\barm64\b', category='simulator architectures')
        output = job.run(tool, 'run', '--no-pub', '-d', device, define, cwd=project, category='native UI',
                         expect='BARRY_CHECK_DONE', finish=('BARRY_CHECK_(DONE|FAILED)', 'q\n'))
        abi = (job.data['process'].replace('x86_64', 'x64').replace('-', '_') if route == 'flutter-desktop'
               else 'android_arm64' if route == 'flutter-android' else 'ios_arm64')
        check(re.search(rf'BARRY_ABI {abi}\b', output), f'wrong Flutter process ABI: expected {abi}')
        flutter_frames(job, output)


def flutter_frames(job, output):
    check('Code 39: BARRY' in output and 'Offline notices ready' in output and 'BARRY_CHECK_FAILED' not in output,
          'missing Flutter first scan or notice readiness')
    frames = '\n'.join(re.findall(r'BARRY_FRAME (\{.*\})', output))
    compare(job.data['expected_cases'], SEQUENCE[:-1], json_frames(frames, 'flutter'))


def consume(job):
    route = job.data['route']
    if route != 'xcframework':
        job.data['expected_cases'] = json.loads((job.root / 'examples/cases.json').read_bytes())
    if route in ANDROID:
        android(job)
    elif route in FLUTTER:
        flutter(job)
    elif route in ('ios', 'xcframework'):
        apple(job)
    elif route == 'wasm':
        chromium = browser(job)
        output = job.run('node', TOOLS.parent / 'tests/browser_sdk_smoke.mjs', job.root, chromium,
                         category='JS/TS serial/threaded browser UI and worker controls')
        reports = [json.loads(line) for line in output.splitlines() if line.startswith('{')]
        check({(r['application'], r['mode']) for r in reports if r['direct'] and r['worker'] and r['recovery']}
              == {(app, mode) for app in ('JS', 'TypeScript') for mode in ('serial', 'threads')},
              'missing browser route or worker recovery')
    elif route.startswith('python'):
        python(job)
    else:
        {'java': java, 'native': native, 'rust': rust}[route](job)
