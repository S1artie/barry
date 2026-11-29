# Barry for Flutter

Barry is a production-quality barcode scanner library, capable of finding and decoding popular 1D and 2D barcode symbologies from camera images taken with smartphone cameras or webcams. Barry is open-source and available for many platorms, see [source on GitHub](https://github.com/S1artie/barry).

A Flutter Web application using this very library [can be tested online immediately](https://s1artie.github.io/barry/) - you can be decoding barcodes from your computers' or smartphones' camera in your browser within seconds!

## Install from pub.dev

Add Barry to your application's `pubspec.yaml`:

```yaml
dependencies:
  barry: 1.0.0
```

Run `flutter pub get` from the application directory. Import `package:barry/barry.dart`
and follow [Scan one frame](#scan-one-frame). The Flutter toolchain uses the
packaged native and web assets; you do not need a local Barry build.

## Install locally

Build the package on a supported Barry producer with `python tools/build.py --target flutter`. Point the application to the staged package directory (or an intact copy):

```yaml
dependencies:
  barry:
    path: /absolute/path/to/dist/flutter
```

Run `flutter pub get` in the application. The app uses its ordinary Flutter toolchain to build the bridge and select the packaged runtime. Neither Rust nor another Barry installation is needed.

## Scan one frame

```dart
import 'dart:typed_data';
import 'package:barry/barry.dart';

Future<void> readFrame(Uint8List pixels, int width, int height, int stride) async {
  final scanner = await BarryScanner.open();
  try {
    final frame = GrayFrame(pixels, width: width, height: height, stride: stride);
    final result = await scanner.scanGray(frame);
    for (final barcode in result.barcodes) {
      print(barcode.text ?? barcode.payloadBytes);
    }
  } finally {
    await scanner.close();
  }
}
```

Reuse a scanner across frames. Accepted calls snapshot only the required pixel window before returning. The final row needs no trailing padding. One running and one pending call are allowed; handle `BarryException` to drop or defer further submissions. Zero budget means Unlimited. Partial results may contain successful reads; results outlive scanner reuse and close. `findRegionsGray` performs geometry-only localization; `decodeRegionsGray` takes perimeter quadrilaterals in submitted pixel coordinates.

The [package example](https://pub.dev/packages/barry/example) scans a built-in
Code 39 frame and displays `Code 39: BARRY`. To try it without a camera or image
file, create a Flutter app (`flutter create --platforms=web barry_scan_example`),
add Barry as above, copy the example to the app's `lib/main.dart`, and run
`flutter run -d chrome`.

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

- **Android:** arm64, API 24+. Set the app Gradle ABI filter to `arm64-v8a` and build with `--target-platform android-arm64` for APK or app bundle. Both native code assets support 16 KiB pages.
- **iOS:** arm64 device and arm64 simulator, iOS 15+. Set `ARCHS[sdk=iphonesimulator*] = arm64` in the app's iOS Xcode configurations; a universal simulator build also requests x64, which Barry does not ship. Flutter and the selected Xcode SDK perform the final link, embedding and signing. Device signing remains the app's responsibility.
- **macOS:** x86_64 and arm64, macOS 12+. Keep both app release architectures enabled for a universal build.
- **Linux and Windows:** x86_64 and arm64, using the matching Flutter build host and system toolchain. Linux needs glibc, not musl.
- **Browser:** both the default Flutter JS build and `flutter build web --wasm`; Barry itself uses the existing SIMD module worker in either case. Set `threadedWeb: true` only when cross-origin isolation is configured (COOP `same-origin`, COEP `require-corp`) and supported. It never falls back to serial.

On web, deploy under the app's base URL over HTTPS or loopback HTTP. Preserve the packaged asset names and relative layout; Flutter's optional `--web-content-hash` rewriting is incompatible with this module-relative tree. Serve `.mjs`/`.js` as JavaScript and `.wasm` as `application/wasm`; missing assets must return 404 before SPA rewrites. No npm, CDN, or global registration is required for Barry.

## License

Barry code and binaries are [MIT-licensed](https://github.com/S1artie/barry/blob/main/LICENSE).
The assembled package includes [LICENSE](LICENSE) and separate
[native redistribution notices](notices/README.md). The web tree retains its own notices.
