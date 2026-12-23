# Barry Barcode Scanner Library

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/barry-logo-full-dark.svg">
    <img src="assets/barry-logo-full.svg" alt="Barry logo" height="50" align="left">
  </picture>
  <a href="https://crates.io/crates/barry"><img src="https://img.shields.io/crates/v/barry?logo=rust" alt="Crates.io Version" height="20"></a><br>
  <a href="https://github.com/S1artie/barry/actions/workflows/docker-build.yml"><img src="https://github.com/S1artie/barry/actions/workflows/docker-build.yml/badge.svg" alt="Docker full build" height="20"></a><br clear="left">
</p>

[![Launch in your Browser](assets/web-app.svg)](https://s1artie.github.io/barry/)
[![Download on the App Store](https://raw.githubusercontent.com/S1artie/barry/32f8fd742a890c3eb9f1e8a78c192de045e929d9/assets/app-store.svg)](https://hither.link/6838954553)
[![Get it on Google Play](https://raw.githubusercontent.com/S1artie/barry/32f8fd742a890c3eb9f1e8a78c192de045e929d9/assets/google-play.svg)](https://play.google.com/store/apps/details?id=de.firehead.barry.scanner)

A barcode scanner/decoder library implemented from scratch in **Rust**, exposed through **Rust**, **C**, **Python**,**Java**, **Flutter** and **WebAssembly**.

## Features

Barry implements *production-quality* camera image based barcode decoding tech in the open-source space!

- Decoding of a large number of supported symbologies (see formats section below) from camera images
- Multiple barcodes (same or different symbology) per image supported
- Decoding works with blurry, distorted, rotated, grainy, tilted images (within certain bounds, of course)
- Fast decoder engine (sub-100ms on most hardware), especially when limiting the symbologies to look out for
- Detailed results - not just the barcode string, but any metadata imaginable is returned

## Use Barry in an application

Start with the [examples](examples/README.md) to scan your first image.
With a [standalone SDK download](docs/native-build.md#verify-and-extract-an-sdk),
choose by **process** OS and architecture in the distribution overview. Check
the exact archive against trusted checksums before extraction. `VERIFY.md`
covers fresh-tree checks with or without Python. Start at `examples/README.md`
for the known-answer scan, then try your own frames. `REFERENCE.md` covers
formats, partial reads, deployment and upgrades. No checkout or registry copy
of Barry is needed.

| Platform or language | Start here |
| --- | --- |
| Rust | [Rust integration guide](src/rust/README.md) · [crates.io](https://crates.io/crates/barry) |
| C/C++ | [C example](examples/c/README.md) · [C++ example](examples/cpp/README.md) |
| Java desktop | [Java library guide](docs/java-library.md) · [Maven Central](https://central.sonatype.com/artifact/de.firehead.barry/barry-all) |
| Android | [Image picker](examples/android/README.md) · [CameraX example for live scanning](examples/android/camerax/README.md) · [Maven Central](https://central.sonatype.com/artifact/de.firehead.barry/barry-android) |
| iOS | [Swift/Xcode camera scanner](examples/ios/README.md) using the static `Barry.xcframework` |
| Python | [Python library and CLI guide](docs/python-desktop.md) · [PyPI](https://pypi.org/project/barry-scanner/) |
| Browser | [Browser library guide](docs/browser-library.md) · [npm](https://www.npmjs.com/package/@slartie/barry) |
| Flutter | [Flutter library guide](src/flutter/README.md) · [pub.dev](https://pub.dev/packages/barry) |

To scan an image file, use the [Python CLI](examples/python/README.md) or
[Java CLI](examples/java/README.md). For complete app samples, see
[Flutter mobile](apps/barry-flutter-mobile/README.md)
and the [Flutter workbench](apps/barry-flutter-gui/README.md).

## Formats

- EAN/UPC
  - EAN-13
  - EAN-8
  - UPC-A
  - UPC-E
- Code 128
- Code 39
- Code 93
- ITF
  - Interleaved 2 of 5
  - IATA 2 of 5
  - ITF-14
- GS1 DataBar
  - Omnidirectional
  - Truncated
  - Stacked
  - Stacked Omnidirectional
  - Limited
  - Expanded
  - Expanded Stacked
- QR Code
  - Model 1
  - Model 2
  - Micro QR
- Data Matrix (ECC200)
- PDF417
  - Full
  - Compact
  - MicroPDF417
- Aztec
  - Compact
  - Full-Range
- MaxiCode
- DotCode
- Han Xin Code

See the [barcode format reference](docs/barcode-formats.md) for coverage limits,
what results contain, and how to select formats and subtypes.

## More documentation

- [Tune scanning performance in your app](docs/performance.md)
- [Build Barry from source](docs/native-build.md)
- [Run tests and generate test images](docs/testing.md)
- [Navigate the source tree](docs/source-guide.md)
- [Verify a public source release](docs/release-check.md)
- [Read the changelog](CHANGELOG.md)

## License

Barry source code and binaries are released under the [MIT License](LICENSE).
Third-party tables, dependencies and codecs retain
their own licenses and notices. Developer-only zint-bindings (Apache-2.0) bundles
libzint (BSD-3-Clause); neither is bundled in Barry's runtime library or relabeled MIT.
