# Flutter scanner application samples

Barry's app code is [MIT-licensed](../LICENSE); dependencies and artwork
retain their respective terms.

- [Barry Barcodes](../apps/barry-flutter-mobile/README.md): rear-camera scanner for Android and iOS.
- [Barry Workbench](../apps/barry-flutter-gui/README.md): still images and live capture on macOS, Linux, Windows and the web.
  The Workbench's **Scanner** view shows source pixels and one overlay at a
  time. Open **History** to pause analysis and inspect results without images.

Both apps use the Dart library's public API with an existing assembled `barry`
path package. No uploaded inputs are required.
App builds are opt-in and are not included in Barry's `all` producer target.

The Android sample's pinned `gradlew`, `gradlew.bat` and
`gradle/wrapper/gradle-wrapper.jar` are source files. The public source audit
requires them even when not building the app; restore missing files from a
complete Barry source tree rather than regenerating them.

The shared Barry logo is included as app brand artwork under its
[separate notice](../apps/barry-flutter-common/NOTICE-BarryLogo), not the MIT code license.

Both format editors offer a **Read linked component** checkbox alongside the GS1 DataBar
subtypes. It is checked by default. Uncheck it to read only the primary of a linked symbol;
the preference is retained when the GS1 DataBar family is disabled. The mobile app saves
the preference with the other format settings.

## Prepare dependencies explicitly

1. On a supported [producer host](native-build.md), build the library from
   `project/` with `python tools/build.py --target flutter`. Keep the complete
   `dist/flutter/` tree and `dist/publication.json` together. Do not mix files
   from different deliveries. A consumer need not be a Barry producer.
2. Install [Flutter 3.50.0 or later](https://docs.flutter.dev/install/archive)
   with bundled Dart `>=3.14.0 <4.0.0` and the selected platform tools. Set
   `BARRY_FLUTTER` to its `bin/flutter` or `bin/flutter.bat`, or pass `--flutter`.
   Run `flutter doctor -v` and `flutter precache` for the selected target before
   going offline. The build checks cache consistency and records the actual
   Flutter and engine revisions; it does not require a particular revision.
3. In the selected app root (against `../../dist/flutter`), run
   `flutter pub get --enforce-lockfile` while connected to populate the selected
   pub cache. Thereafter use `flutter pub get --offline --enforce-lockfile`.
   Run all commands under the same SDK, user and `PUB_CACHE`.
4. Android: install JDK 17+, SDK Platforms 35 (JNI plugin) and 36 (app),
   compatible Build Tools, CMake and the NDK required by the selected Flutter
   SDK (28.2.13676358 with Flutter 3.50.0). Both the runner and the JNI plugin use that NDK.
   Select the same SDK and Gradle user home for bootstrap and offline builds.
   Run `flutter build
   apk --debug --target-platform android-arm64 --no-pub` and `flutter build
   appbundle --release --target-platform android-arm64 --no-pub` in the app root
   during explicit dependency bootstrap to materialize the matching Gradle
   distribution, resolved AARs/POMs, and Flutter engine dependencies. Do not
   select an upload key to prepare the release variant.
5. Apple: install Xcode, accept its agreement separately and install the
   required SDK/simulator. Use Flutter's Swift Package Manager integration for
   these pinned plugins. For IDE runs, resolve the generated application's
   packages in Xcode once before going offline. No signing team or profile is
   supplied; select your own in a private copy only for physical-device use.
6. Linux: use native glibc Linux, the Flutter GTK/CMake/Ninja toolchain, and
   GStreamer core, app and video development libraries and runtime V4L2 plugins.
   On Debian/Ubuntu the camera dependencies are `libgstreamer1.0-dev`,
   `libgstreamer-plugins-base1.0-dev`, `gstreamer1.0-plugins-good`. The camera
   device must be accessible to the user. Windows requires native matching
   Flutter and Visual Studio C++ tooling, Media Foundation and privacy consent.

Neither the wrapper nor a desktop/browser camera request provisions these
inputs. If an offline command reports a missing SDK, archive or dependency,
return to the explicit bootstrap for the selected variant rather than using a
second scanner backend or changing the lockfile.

## Build an application

From `project/`:

```sh
python tools/flutter_apps.py --platform macos
python tools/flutter_apps.py --platform web --base-href /lab/scanner/
python tools/flutter_apps.py --platform web-wasm --base-href /lab/scanner/
```

| `--platform` | Matching host | Runnable output |
|---|---|---|
| `android-apk`, `android-aab` | Android SDK/JDK/Flutter host | arm64 APK for local debug install, or unsigned release AAB |
| `ios-simulator`, `ios-device` | Apple Silicon macOS with Xcode | arm64 simulator app, or unsigned arm64 device app (iOS 15+) |
| `macos` | macOS with Xcode | universal app bundle (macOS 12+) |
| `linux`, `windows` | Native glibc Linux or Windows, x64/arm64 | whole release bundle/directory |
| `web`, `web-wasm` | Flutter web toolchain host | whole static site (Dart2JS or Dart2Wasm) |

Pass `--package DIR` to select an intact copy of the assembled dependency and
`--output FRESH_DIR` to choose a new delivery path. The default is a unique
platform run directory under `build/flutter-apps/`. If a detached product
differs from the current local publication, put its `publication.json` beside
the package and pass `--publication-sha256` with that file's independently
verified SHA-256. Keep the receipt, source and
product digests, and runnable product together when reporting a build issue.
Do not overwrite a previous build or replace any file under `dist/flutter`.
Apps are not signed for distribution, uploaded, or added to `dist/publication.json`.

For direct IDE development, follow the respective README. In particular, run
the same still-image worker compiler before launching the web app; the worker
is not tracked source. After locked pub resolution, run the notice preparation
command with `BARRY_FLUTTER` or the selected SDK on `PATH`. The component menu
opens without loading notice text; choose a component to read it or copy the
whole document. **Flutter and packages** also includes Flutter's unmodified
offline aggregate. If the index was not staged, the page shows a preparation
hint and still opens the aggregate.

The receipt binds the small index and each text by SHA-256 and size, records
the selected native notice origins and exclusions, and lists unresolved
coverage. A verified detached package with unreviewed binaries retains its
unclassified native notices rather than applying the current exclusions.
SDK font and renderer evidence comes from the selected SDK, not the minimum
SDK. Changed, unreviewed grant origins are identified in the coverage gaps.
Neither the staged grants nor the SDK aggregate establish redistribution clearance.

## Serve the web site

`flutter_apps.py` builds the site and prints its path as `Runnable product`.
It does not start an HTTP server or open a browser.

Serve the **whole** emitted site under the configured base, over HTTPS or on a
loopback host. A base such as `/lab/scanner/` must start and end with a slash.
Mount the output directory there; do not flatten or rewrite package, worker or
engine assets to `index.html`. Serve `.js`/`.mjs` as JavaScript and `.wasm` as
`application/wasm`. For local testing, if a directory `serve/lab/scanner/`
contains the site, run `python -m http.server --bind 127.0.0.1 --directory serve
8000`, then open `http://127.0.0.1:8000/lab/scanner/`.

Both browser builds use Barry's local serial module worker and do not require
COOP/COEP for recognition. Browser camera access additionally needs a secure
context, permission, and a working video-frame callback. File input remains
available without it. Browser clipboard access, Wasm rendering support and
physical camera operation are separate from a successful static build.
