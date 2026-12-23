# Barry for Flutter

## Install the extracted package

Use the **`flutter/` directory** from your Barry Flutter download (or the
complete staged Flutter package). Its [pubspec](pubspec.yaml) identifies the
release. Do not mix versions, or point to the source template. No Barry build,
Rust installation, hosted copy of Barry or camera is needed.

Use **Flutter 3.50.0+**, bundled **Dart >=3.14.0 <4.0.0**, and the matching
platform toolchain. Before going offline, run `flutter doctor -v`, precache
Flutter for the platforms you need and populate your pub cache for the app
template and this local path dependency (including `code_assets`, `ffi`,
`hooks`, `native_toolchain_c` and their dependencies). Use the same SDK,
user and `PUB_CACHE` offline. Also prepare platform build dependencies
such as Android SDK, NDK, JDK and Gradle artifacts, Xcode SDKs, Linux GTK,
CMake and Ninja, or Visual Studio C++ tools. A missing cache entry is a
setup issue; don't remove the path dependency to get around it.

For a quick web scan, in a fresh directory:

```sh
flutter create --empty --no-pub --platforms=web barry_scan
cd barry_scan
```

In the existing `dependencies:` block of the app's `pubspec.yaml`, add
the following, replacing the path with the directory containing **this**
README. Use forward slashes even on Windows, e.g. `C:/kits/barry/flutter`.

```yaml
  barry:
    path: '/absolute/path/to/flutter'
```

Copy [example/main.dart](example/main.dart) to the app's `lib/main.dart`.
Run `flutter pub get --offline`, then `flutter run --no-pub --no-web-resources-cdn -d chrome`.
The example renders its own grayscale pixels and should show `Code 39: BARRY`.
The SDK download also includes a separate raw-file example. To use pub.dev
instead of a local package, check that the **exact** version in the supplied
pubspec has actually been published first. Do not combine the two routes.

## Scan one frame

```dart
import 'dart:typed_data';
import 'package:barry/barry.dart';

Future<void> readFrame(Uint8List pixels, int width, int height, int stride) async {
  final scanner = await BarryScanner.open();
  try {
    final frame = GrayFrame(pixels, width: width, height: height, stride: stride);
    final result = await scanner.scanGray(frame);
    if (!result.complete) print('Partial: ${result.stopReason.name}');
    if (result.complete && result.barcodes.isEmpty) print('No read');
    for (final barcode in result.barcodes) {
      print('${barcode.symbology.name}: ${barcode.text}');
      if (barcode.payloadBytes != null) print(barcode.payloadBytes);
    }
  } finally {
    await scanner.close();
  }
}
```

Reuse one scanner for a stream and close it in `finally`. `GrayFrame` borrows
the buffer; an accepted call snapshots the active window before returning.
Use one byte per pixel, 0 black to 255 white, positive dimensions and
`stride >= width`. The last row needs no trailing padding. Retain the exact
analyzed frame for overlays: corners are unclipped, and clipped bounds have
exclusive right and bottom edges. `findRegionsGray` only locates geometry;
`decodeRegionsGray` accepts perimeter quadrilaterals in submitted coordinates.

One running and one pending call are allowed. Handle `BarryException` for a
full queue, invalid frame or failed initialization separately from a completed
empty scan. `budgetMs: 0` is unlimited. A deadline can leave a partial result;
use its committed reads and inspect `stopReason` even if none were found.
Neither partial nor empty means a barcode was absent. Results outlive scanner
reuse and close. Null text differs from an empty string. Preserve counted
`payloadBytes` where present; they are not reconstructed from the display text.

GS1 DataBar reads its linked component by default. Set `dataBarReadLinkedComponent: false`
on the `SymbologySelection` for a decode call to read only a valid primary. A linked symbol
then reports `DataBarLinkage.linkedUnread`, with no secondary offset or extra packets. This
does not change the admitted DataBar subtypes or geometry-only localization.

Select `Symbology.hanXin` to read only Han Xin Code, or omit the selection
to include it with all other families. `Barcode.hanXinInfo` owns exact bytes,
version, correction level, mask, correction count, GS1 flag and ordered ECI
transitions. `Barcode.text` is null when strict text is unavailable. This is
an interoperability profile, not full ISO/IEC 20830:2021 support: adaptive
Unicode and compacted URI are not decoded, and GS1 framing does not validate
application identifiers. Find Regions can locate symbols with unsupported
payload modes without returning a decoded result.

## Application targets

- **Android:** arm64 only, API 24+. Set `minSdk` to at least 24 and limit app Gradle ABI filters to `arm64-v8a`. Build with `flutter build apk --no-pub --target-platform android-arm64` (or use `appbundle` instead of `apk`). Both native code assets support 16 KiB pages. No x86_64 emulator or 32-bit slice.
- **iOS:** arm64 device and arm64 simulator only, iOS 15+. Set the app deployment target and `ARCHS[sdk=iphonesimulator*] = arm64` in all iOS Xcode configurations. An Intel or universal simulator build requests x64, which Barry does not ship. Flutter's hook uses the matching static archive and its link settings; Xcode performs the final link, embedding and signing. Select your own signing team for devices.
- **macOS:** x86_64 and arm64, macOS 12+. Keep both app release architectures enabled for a universal build.
- **Linux and Windows:** x86_64 and arm64 processes, using matching Flutter hosts and system toolchains. The core needs glibc 2.17+ (not musl) or Windows 10+ with UCRT. Your Flutter application and platform SDK can impose higher floors.
- **Browser:** `flutter build web --no-pub --no-web-resources-cdn --no-web-content-hash` (JS) or add `--wasm` (Dart Wasm). Both use Barry's local SIMD module worker. The default serial worker needs no isolation headers. Set `threadedWeb: true` only with cross-origin isolation (COOP `same-origin`, COEP `require-corp`, same-origin workers) and shared memory support. Check `crossOriginIsolated`; an explicit threaded request fails without these capabilities, never falls back to serial.

On web, deploy under the app's base URL over HTTPS or loopback HTTP. Preserve the packaged asset names and relative layout; Flutter's optional `--web-content-hash` rewriting is incompatible with this module-relative tree. Serve `.mjs`/`.js` as JavaScript and `.wasm` as `application/wasm`; missing assets must return 404 before SPA rewrites. No npm, CDN, or global registration is required for Barry.

## License

Barry is MIT-licensed; retain the [canonical grant](LICENSE).
Apple declaration review is unresolved: redistribution of affected macOS
and iOS artifacts is blocked pending independent clearance of the exact Zig
`libSystem.tbd` and cargo-zigbuild iconv/charset declarations. A successful
build and the included notices do not clear those rights. Check the final
app's Flutter engine, fonts, plugins, runtimes and other dependencies separately.

For the full staged package, retain the [native redistribution notices](notices/README.md)
and the complete web tree including its notices. Surface the applicable texts
alongside Flutter's own licenses in the deployed app.
