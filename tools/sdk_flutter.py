# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Project only a verified Flutter publication; never mutate the package."""
from __future__ import annotations

import json
from pathlib import Path
import re

import indexed_notices
import package_flutter as package
from release_version import validate_version
import sdk_flutter_notices


_SOURCE = Path(__file__).resolve().parents[1]
_NOTICES = 'THIRD-PARTY-NOTICES.txt'
_RUNTIME = package.BROWSER_SOURCE | package.BROWSER_GENERATED


def compact(dist: Path, members: dict[str, str], *, evidence=None) -> dict[str, bytes]:
    """Rekey unmodified assets and return only newly rendered SDK members."""
    build, notices, report = sdk_flutter_notices.review(dist, evidence=evidence is not None)
    # Never use the historical audit alone to authorize a current export.
    # Require the intact staging contract, including all current sources.
    package.verify(dist / 'flutter', build['embedded_inputs'])
    guide = (dist / 'flutter/README.md').read_text(encoding='utf-8')
    generated = project_verified(dist, members, build, notices, guide)
    if evidence is not None:
        evidence.update(report)
    return generated


def project_verified(dist: Path, members: dict[str, str], build: dict, notices: bytes, guide: str):
    """Render from reviewed bytes and an explicit current guide, without writing the source."""
    expected = set(build['artifact_inventory'])
    for path in build['artifact_inventory']:
        while (path := path.rpartition('/')[0]) and path not in expected:
            expected.add(path)
    if members.keys() != expected or any(source != name for name, source in members.items()):
        raise ValueError(f'Flutter projection differs from the original publication: {members.keys() ^ expected}')
    browser = build['embedded_inputs']['browser']
    old = 'flutter/' + package.web_prefix(browser)
    metadata = json.loads((dist / old / 'package.json').read_bytes())
    # This is no longer an npm distribution. Keep the module identity and
    # exports but not references to omitted npm inventories or notices.
    metadata['files'] = sorted(_RUNTIME)
    manifest = (json.dumps(metadata, indent=2, ensure_ascii=False) + '\n').encode()
    assets = {name: browser[name] for name in _RUNTIME}
    assets['package.json'] = indexed_notices._facts(manifest)
    new = 'flutter/' + package.web_prefix(assets)
    onboarding = guide.index('For a quick web scan, in a fresh directory:')
    guide = guide[:onboarding] + '''For a first scan, run the [complete SDK app](../examples/README.md)
directly from `examples/`. Its `pubspec.yaml` and lock both resolve `../flutter`.
The app includes native runners, a raw-file check and an image picker. The
[standalone snippet](example/main.dart) instead generates pixels in memory.

''' + guide[guide.index('## Scan one frame'):]
    start = guide.index('For the full staged package, retain')
    guide = guide[:start] + f'''Keep the [combined third-party notices]({_NOTICES}) alongside the
grant. Both are available offline as Flutter assets, including in web builds:
`packages/barry/LICENSE` and `packages/barry/{_NOTICES}`. The sample in
the SDK verifies and retains both before reporting readiness. Retain the
Flutter aggregate too: on web its default license page would fetch `NOTICES`
on demand. Keep equivalent access in your app and check the final build.

Serve the complete web tree at `assets/packages/barry/{package.web_prefix(assets)}/`
relative to the deployed app. Update the app, package assets and notices together.
'''
    hashes = {'LICENSE': build['artifact_inventory']['flutter/LICENSE']['sha256'],
              _NOTICES: indexed_notices._facts(notices)['sha256']}
    generated = {
        'examples/lib/notice_hashes.dart': f'const noticeHashes = {json.dumps(hashes)};\n'.encode(),
        f'flutter/{_NOTICES}': notices,
        'flutter/README.md': guide.encode(),
        'flutter/' + package.GENERATED: package.web_asset(assets),
        'flutter/pubspec.yaml': package.pubspec(assets) + f'    - LICENSE\n    - {_NOTICES}\n'.encode(),
        f'{new}/package.json': manifest,
    }
    # Remove the old digest directory, subdirectories and both producer
    # catalogs, not just files recognised by a license-like suffix.
    for name in expected:
        if name in generated or name == 'flutter/notices' or name.startswith('flutter/notices/'):
            del members[name]
        elif name == old or name.startswith(old + '/'):
            source = members.pop(name)
            relative = name[len(old) + 1:]
            if relative in _RUNTIME:
                members[f'{new}/{relative}'] = source
    return generated


_WEB = b'''<!doctype html>
<html lang="en">
<head>
  <base href="$FLUTTER_BASE_HREF">
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Barry scan</title>
</head>
<body><script src="flutter_bootstrap.js" async></script></body>
</html>
'''

# Flutter invokes these names. Use only a consumer-installed Gradle; never
# redistribute the old wrapper or let it download a distribution on demand.
_GRADLE = b'''#!/bin/sh
: "${GRADLE_HOME:?Set GRADLE_HOME to your verified Gradle 9.5.0 installation}"
exec "$GRADLE_HOME/bin/gradle" "$@"
'''
_GRADLE_BAT = rb'''@echo off
if not defined GRADLE_HOME (
  echo Set GRADLE_HOME to your verified Gradle 9.5.0 installation 1>&2
  exit /b 1
)
"%GRADLE_HOME%\bin\gradle.bat" %*
'''.replace(b'\n', b'\r\n')


def _app_lock(lock: bytes, version: str) -> bytes:
    # The published release version is the only mutable field in the
    # reviewed resolution. Fail closed before projecting that exact graph.
    normalized = re.sub(rb'    source: path\n    version: "\d+\.\d+\.\d+"\n  barry_flutter_common:',
                        b'    source: path\n    version: "VERSION"\n  barry_flutter_common:', lock)
    if indexed_notices._facts(normalized)['sha256'] != '363ed448f9a7d0548d618ebfdf3bb042a6f49943defac20404ddafce49ed9a46':
        raise ValueError('Flutter unreviewed example dependency graph; resolve and review the sample lock')
    # Remove only the workbench, camera and lint dependencies. The picker
    # consumes web transitively; crypto is now an explicit dependency.
    body = re.sub(rb'^  (barry_flutter_common|camera\w*|flutter_lints|flutter_plugin_android_lifecycle|'
                  rb'lints|stream_transform):\n(?:    [^\n]*\n)+', b'', normalized, flags=re.MULTILINE)
    return (body.replace(b'../../dist/flutter', b'../flutter').replace(b'"VERSION"', f'"{version}"'.encode())
            .replace(b'  web:\n    dependency: "direct main"', b'  web:\n    dependency: transitive')
            .replace(b'  crypto:\n    dependency: transitive', b'  crypto:\n    dependency: "direct main"'))


def _runner(path: str, data: bytes) -> bytes:
    if path.endswith(('.png', '.ico', '.dart')):
        return data
    # Keep a distinct installation identity and no camera entitlements.
    data = data.replace(b'de.firehead.barry.flutter.gui', b'de.firehead.barry.flutter.sample')
    data = data.replace(b'de.firehead.barry.flutter.mobile', b'de.firehead.barry.flutter.sample')
    data = re.sub(rb'\bgui\b', b'barry_scan', data)
    data = data.replace(b'Barry Workbench', b'barry_scan').replace(b'Barry Barcodes', b'Barry scan')
    data = data.replace(b'<string>mobile</string>', b'<string>barry_scan</string>')
    if path.endswith(('Info.plist', '.entitlements')):
        data = re.sub(rb'\t<key>(NSCameraUsageDescription|com.apple.security.device.camera)</key>\n\t[^\n]*\n',
                      b'', data)
    if path == 'android/app/src/main/AndroidManifest.xml':
        data = data[:data.index(b'    <uses-permission')] + data[data.index(b'    <application'):]
    if path == 'android/settings.gradle.kts':
        data = data.replace(b'pluginManagement {\n', b'pluginManagement {\n'
                            b'    check(gradle.gradleVersion == "9.5.0") { "Use Gradle 9.5.0" }\n')
    return data


_SERVER = '''# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Loopback development server for a Flutter build/web directory."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('directory', type=Path)
parser.add_argument('--isolated', action='store_true')
args = parser.parse_args()
if not (args.directory / 'index.html').is_file():
    parser.error('pass the Flutter build/web directory')


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      '.mjs': 'text/javascript', '.js': 'text/javascript', '.wasm': 'application/wasm'}

    def __init__(self, *request):
        super().__init__(*request, directory=args.directory)

    def end_headers(self):
        if args.isolated:
            self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
            self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


with ThreadingHTTPServer(('127.0.0.1', 8080), Handler) as server:
    print('Open http://127.0.0.1:8080/')
    server.serve_forever()
'''


def files(version: str) -> dict[str, bytes]:
    version = validate_version(version)
    runners, lock = sdk_flutter_notices.runner_inputs(_SOURCE)
    pubspec = f'''name: barry_scan
publish_to: none
version: {version}
environment:
  sdk: '>=3.14.0 <4.0.0'
  flutter: '>=3.50.0'
dependencies:
  flutter:
    sdk: flutter
  crypto: 3.0.8
  file_selector: 1.1.0
  image: 4.13.1
  material_ui: 1.11.0
  barry:
    path: ../flutter
dev_dependencies:
  flutter_test:
    sdk: flutter
flutter:
  uses-material-design: true
  assets:
    - barry.gray
    - cases/other.png
    - cases/multiple.png
    - cases/binary.png
    - cases/blank.png
'''
    templates = _SOURCE / 'tools/consumers/flutter/sample'
    result = {
        'examples/README.md': _GUIDE.encode(),
        'examples/pubspec.yaml': pubspec.encode(),
        'examples/pubspec.lock': _app_lock(lock, version),
        'examples/serve.py': _SERVER.encode(),
        'examples/web/index.html': _WEB,
        'examples/android/gradlew': _GRADLE,
        'examples/android/gradlew.bat': _GRADLE_BAT,
        'examples/test/app_test.dart': (templates / 'app_test.dart').read_bytes(),
    }
    for name in ('main.dart', 'notices.dart', 'scans.dart', 'process_abi.dart', 'process_abi_web.dart'):
        result[f'examples/lib/{name}'] = (templates / name).read_bytes()
    for name, body in runners.items():
        path = name.split('/', 2)[2].replace('kotlin/de/firehead/barry/flutter/mobile/',
                                            'kotlin/de/firehead/barry/flutter/sample/')
        result['examples/' + path] = _runner(path, body)
    return result


_GUIDE = '''# Run Barry in Flutter

From the verified SDK root, open **examples/** as the app. No project creation,
camera, Rust, npm or hosted Barry package is needed. Use Flutter 3.50.0 with
bundled Dart 3.14.x for the supplied lock (newer compatible SDKs must accept
the same lock; the [library](../flutter/README.md) requires Flutter 3.50.0+
and Dart >=3.14.0 <4.0.0). Install Chrome or the [native tools](#native).

## Prepare once while connected

Use the same Flutter installation, user, PUB_CACHE and platform caches throughout.
Prepare the SDK and locked third-party packages **before** disconnecting:

```sh
cd examples
flutter doctor -v
flutter precache
flutter pub get --enforce-lockfile
```

For a single target you can use e.g. `flutter precache --web`. Do the extra
[device preparation](#native) below before disconnecting. Do not remove the
[path dependency](pubspec.yaml), change [the lock](pubspec.lock), use an
override or run `pub upgrade`. An unavailable pinned package is a preparation
failure: restore the prepared cache or repeat the connected step.

## First scan, also offline

From `examples/` (PowerShell or POSIX):

```sh
flutter pub get --offline --enforce-lockfile
flutter run --no-pub --no-web-resources-cdn -d chrome
```

Expect **Code 39: BARRY** and **Offline notices ready**. The [app](lib/main.dart)
scans [barry.gray](barry.gray) (405 × 100 Gray8, stride 405) with unlimited
time and no family or payload hint. [barry.png](barry.png) is the same image
for the picker. Quit with `q`. For the focused checks, run
`flutter test --no-pub test/app_test.dart` on a supported desktop host.

## Your own files

**Choose images** accepts one or several local PNG or JPEG files. **Scan
examples** uses the same [scan loop](lib/scans.dart) on four supplied PNGs.
**QR only** filters the next batch; off selects all families. The [decoder](lib/still_codec.dart)
takes the first frame, applies orientation and composites transparency over
white. The pinned Dart web codec can reject large uncompressed PNG blocks;
if a valid PNG gives a decode error, save it with PNG compression enabled.
No image upload. One owner is reused, one image at a time; each
submission gets its own 2000 ms monotonic budget, never restarted on a wait.
The loop drains and closes the owner in `finally`.

Each JSON result keeps that oriented frame's name, dimensions and all
committed reads. `corners` are unclipped x,y pairs; `bounds` are clipped
[left, top, right, bottom] with exclusive right and bottom. Never draw them
on a later frame. `bytes` are exact octets when supplied; null is unavailable
and differs from an empty list. Likewise `text: null` differs from `text: ""`.
Check `complete` and `stopReason` even with no reads. A partial result can
still contain useful records. Neither a complete empty result nor an incomplete
one proves absence. Bad files are identified individually; owner, picker or
setup errors are not empty scans.

For a recorded check, add `--dart-define=BARRY_CHECK=true` to `flutter run`
or a web build. It logs `BARRY_ABI` (the runtime's actual `Abi.current()` on
native, `web` in browsers), checks the raw result after recognition, runs **Scan
examples**, and logs each actual `BARRY_FRAME` JSON followed by
`BARRY_CHECK_DONE` or `BARRY_CHECK_FAILED`. Compare the frames separately;
completion alone is not a recognition verdict.

## Native

Use `flutter devices`, then `flutter run --no-pub -d macos` (or `linux`,
`windows`, or a supported device ID). Install platform tools before connected
preparation. The package's native hook compiles a C bridge and selects the
matching packaged library, not a host or registry substitute.

- **Desktop:** x86_64 or arm64 process. macOS 12+ with Xcode; glibc Linux
  (library minimum 2.17, not musl) with Clang, GTK, CMake and Ninja; Windows
  10+ with UCRT and Visual Studio C++ desktop tools. Flutter or the OS
  toolchain can require higher floors. Keep the whole built bundle.
- **Android:** arm64-v8a only, API 24+, no x86_64 emulator or 32-bit slice.
  Install JDK 17, Android SDK Platform 36, matching Build Tools, CMake and
  Flutter's NDK (28.2.13676358 for 3.50.0). Install Gradle 9.5.0 separately;
  verify its archive against the publisher's trusted SHA-256 before use.
  Set `GRADLE_HOME` to its extracted root. The supplied `gradlew` and
  `gradlew.bat` launch only that installation. Flutter may stage its unused
  wrapper JAR locally. With `BARRY_FLUTTER_APPS_OFFLINE` unset, prepare the
  debug variant using `flutter build apk --debug --no-pub --target-platform android-arm64`
  while connected (Gradle plugins, Maven artifacts and engine dependencies).
  Keep the same GRADLE_USER_HOME. Before offline builds or runs set
  `export BARRY_FLUTTER_APPS_OFFLINE=1` (PowerShell:
  `$env:BARRY_FLUTTER_APPS_OFFLINE='1'`). Do not enable SDK auto-install.
- **iOS:** Apple Silicon Mac with Xcode, iOS 15+ arm64 device or arm64
  simulator only. The runner sets the floor and restricts simulator ARCHS.
  No Intel simulator. Select your own team and profile for a device, not for
  the simulator. On Apple platforms prepare Xcode SDKs, the desired simulator
  and Flutter SwiftPM integration, then resolve packages once while connected
  (e.g. `flutter build ios --simulator --debug --no-pub` or
  `flutter build macos --debug --no-pub`).

## Web deployment

Use a fresh output directory per deployment. From the app directory build
and serve **one** site at a time (optional [loopback server](serve.py):
Python 3.10+, `py -3` instead of `python3` on Windows). Open
http://127.0.0.1:8080/ each time. Stop with Ctrl+C before the next build.

```sh
flutter build web --no-pub --no-web-resources-cdn --no-web-content-hash
python3 serve.py build/web
flutter build web --no-pub --no-web-resources-cdn --no-web-content-hash --wasm
python3 serve.py build/web
flutter build web --no-pub --no-web-resources-cdn --no-web-content-hash --dart-define=BARRY_THREADS=true
python3 serve.py build/web --isolated
flutter build web --no-pub --no-web-resources-cdn --no-web-content-hash --wasm --dart-define=BARRY_THREADS=true
python3 serve.py build/web --isolated
```

JS and Dart Wasm builds use the local Barry SIMD module worker. The default
serial mode needs no isolation. Threads require shared memory, COOP
`same-origin` and COEP `require-corp`. Without isolation (`crossOriginIsolated`
false) expect explicit threaded startup failure, **not** serial fallback.
Check the active browser renderer and Dart runtime, not just build success.
Serve the whole tree under HTTPS or loopback, with same-origin workers, JS
MIME for `.mjs`/`.js`, `application/wasm` for `.wasm`, and 404 for missing
assets before SPA rewrites. Allow workers, modules and Wasm in your CSP.
For a subpath build with e.g. `--base-href /scan/` and mount there. Do not
rename module-relative assets or enable Flutter content hashing. Deploy
atomically and revalidate the app and legal URLs together. Only immutable
digest paths may be cached across versions.

## Offline terms and redistribution

[Notice preparation](lib/notices.dart) checks both package documents against
the selected digests in `lib/notice_hashes.dart` and retains the exact UTF-8
texts in memory. Web also retains Flutter's own `assets/NOTICES` aggregate.
A missing or invalid document reports **Notice preparation failed**, not
readiness. Compare `assets/packages/barry/LICENSE` and
`assets/packages/barry/THIRD-PARTY-NOTICES.txt` with [the grant](../flutter/LICENSE)
and [combined terms](../flutter/THIRD-PARTY-NOTICES.txt). Using the no-store
server, wait for the fixture and **Offline notices ready**, then stop the
server. Open **LICENSE**, **THIRD-PARTY-NOTICES.txt** and **Flutter and
packages** for the first time without reloading. All must remain readable.
This is not a promise that a disconnected browser can reload the site.

Keep equivalent access in your app. Combined terms include the adapted
Flutter 3.50.0 native runners and artwork; audit final Flutter, engine, fonts,
plugins and third-party dependencies separately. The [Apple redistribution
hold](../flutter/README.md#license) remains unresolved.

## Migration and optional fresh web app

The former loose `examples/main.dart` moved to `examples/lib/main.dart`.
Run the shipped app in place. If you prefer your own web shell, start in
the verified SDK root with **no existing barry_scan directory**. Create it
**inside** the SDK, next to `flutter/` and `examples/`, not next to the SDK.
Both app locations then resolve `../flutter`. Copy all Dart files, the lock
and the listed assets before resolving. POSIX or PowerShell:

```sh
flutter create --no-pub --empty --platforms=web barry_scan
cp examples/lib/*.dart barry_scan/lib/
cp examples/pubspec.yaml barry_scan/pubspec.yaml
cp examples/pubspec.lock barry_scan/pubspec.lock
cp examples/barry.gray barry_scan/barry.gray
mkdir barry_scan/cases
cp examples/cases/*.png barry_scan/cases/
cd barry_scan
flutter pub get --enforce-lockfile
flutter pub get --offline --enforce-lockfile
flutter run --no-pub --no-web-resources-cdn -d chrome
```

Use the same SDK and connected precache step as above. If you later relocate
the app, update the path relative to the **destination** pubspec and resolve
and review the new lock before disconnecting. Do not splice package files,
app pins or legal assets from another release.
'''
