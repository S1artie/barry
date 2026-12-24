# Third-party notices and distribution boundary

Barry source is MIT licensed; see [LICENSE](LICENSE), `Copyright (c) 2026 Barry contributors`. This does not relicense third-party constants, dependencies, toolchains or runtime libraries. [LICENSE-ASSETS.json](LICENSE-ASSETS.json) binds non-header data/resources to exact source-tree paths; it is not an assertion that every path in that source index is present in every binary package.

## Material retained in this source tree

- **ZXing 3.5.3 constants:** Code128 widths and Code39/Code93/ITF patterns retain Apache-2.0 terms and upstream copyrights. See [LICENSE-Code128](src/rust/LICENSE-Code128), [NOTICE-Code128](src/rust/NOTICE-Code128) and [NOTICE-LinearFormats](src/rust/NOTICE-LinearFormats). Independent regression fixtures and historical synthetic provenance retain attribution in [NOTICE-SyntheticTestdata](tests/barry_testdata/NOTICE-SyntheticTestdata); current dataset generation uses Zint, not these hand-specified oracles. Barry's independent algorithms are not a grant to remove these notices.
- **Zint PDF417, GS1 DataBar and MaxiCode facts:** immutable PDF417 codeword/RAP/layout constants, DataBar and Composite width/finder/compaction facts, and MaxiCode module placement/character-set assignments retain their BSD-3-Clause grants, copyrights and disclaimers in [NOTICE-PDF417](src/rust/NOTICE-PDF417) and [NOTICE-MaxiCode](src/rust/NOTICE-MaxiCode). This does not license the separate Zint application under MIT.
- **Zint DotCode facts and vectors:** the immutable symbol character map and published named example grids retain BSD-3-Clause under [NOTICE-DotCode](src/rust/NOTICE-DotCode). No Zint runtime dependency.
- **Zint and BWIPP Han Xin facts and vectors:** the cross-checked capacity/layout facts and GS1 regressions retain BSD-3-Clause and MIT notices in [NOTICE-HanXin](src/rust/NOTICE-HanXin). Neither writer is a runtime dependency.
- **Segno 1.6.6 static-vector provenance:** unchanged QR regression resources retain their independent Segno/qrcode provenance, including Segno copyright 2016–2025 Lars Heuer, BSD-3-Clause; [LICENSE-Segno](tests/barry_testdata/LICENSE-Segno). Segno is not a current generation/loading or runtime decoder dependency, and these vectors are not a qualification claim.
- **Charset lookup fragments:** Barry's packed ECI/Shift-JIS/GB2312/GB18030 representations are MIT-licensed code/data arrangements of Python standard-codec mapping facts, not copied decoder implementations. Historical source declarations and exact integer correspondence establish their provenance; see the licensing guide. This does not relicense Python's codec implementations or ISO publications.
- **Rust SDK example only:** [the example lock](examples/rust/Cargo.lock) and [asset index](LICENSE-ASSETS.json) identify the exact upstream crates.io source archives, registry facts and grants in `tools/sdk_rust_crates/`, including target-specific dependencies. Keep the archives' own copyrights and terms, including Unicode-3.0, and the supplemental Zune [copyright](tools/sdk_rust_crates/zune-LICENSE.txt) and [Zlib grant](tools/sdk_rust_crates/zune-LICENSE-ZLIB.txt). This software is based in part on the work of the Independent JPEG Group. In `image` 0.25.8, `src/codecs/jpeg/transform.rs` translates `jfdctint.c` from IJG 9a into Rust; Barry ships the upstream crate unchanged. Keep the original [IJG README](tools/sdk_rust_crates/IJG-9a-README.txt), including its copyright and disclaimer. These dependencies are not added to the Barry library.
- **stb_image (sample-only PNG/JPEG codec):** `examples/common/stb_image.h` is unmodified upstream source from [nothings/stb revision 9600522de53973336fa033a289858a4354cbb04c](https://github.com/nothings/stb/blob/9600522de53973336fa033a289858a4354cbb04c/stb_image.h), SHA256 `deb4f18c9ca21b751a1323019031c94c0bf5ca1d2929ef5913cc56f00aab6e91`. Its embedded copyright, MIT license and alternative public-domain/Unlicense grant remain intact; the Barry MIT header is deliberately not added. Changed bytes fail the source audit. Only independent C/C++ examples compile this codec; Barry libraries and protocol tools do not bundle it.
- **Flutter app runner templates:** runner sources, metadata and default artwork from [Flutter 3.50.0](https://github.com/flutter/flutter/tree/ab2912035e160d9cad6306df307576da6128ebdb/packages/flutter_tools/templates/app) retain [the Flutter Authors' BSD-3-Clause grant](apps/barry-flutter-common/LICENSE-Flutter). The SDK-supplied Gradle 2.10 wrapper scripts and JAR retain their [license](apps/barry-flutter-common/LICENSE-Gradle) and [notice](apps/barry-flutter-common/NOTICE-Gradle); the wrapper selects a distinct Gradle release at build time. See exact file entries in the asset index. Neither set is relabeled as original Barry source.
- **Flutter app notice supplements:** the public app tooling preserves the complete [compiler-builtins 0.1.160](tools/flutter_notice_data/compiler-builtins-LICENSE.txt) and [libm 0.2.16](tools/flutter_notice_data/rust-libm-LICENSE.txt) publisher terms tied to [stable Rust 1.99.1](tools/flutter_notice_data/rust-runtime-source.json), and the [libyuv BSD-3-Clause grant](tools/flutter_notice_data/camerax-libyuv-LICENSE.txt) tied to [CameraX Core 1.6.2](tools/flutter_notice_data/camerax-libyuv-source.json). These files are notice inputs, not dependency implementations or a redistribution claim.
- **Barry documentation logos (LicenseRef-Barry-App-Brand):** `assets/barry-logo-full.svg`, `assets/barry-logo-full-dark.svg`, and `assets/barry-logo-small.svg` are copyright (c) 2026 Barry contributors. They may be included and redistributed with the public Barry source and documentation to identify Barry. They are not covered by the MIT code grant; no other trademark rights are granted.

## Checkout-only marketing artwork

The README badges were adapted from official [Apple App Store](https://developer.apple.com/app-store/marketing/guidelines/) and [Google Play](https://play.google.com/intl/en_us/badges/) marketing artwork. App Store and the Apple logo are marks of Apple Inc.; Google Play and the Google Play logo are trademarks of Google LLC. The badge SVGs are not covered by Barry's MIT license and are omitted from source exports and packages. The README references the original hosted bytes so the badges still render without bundling the files.

## Dependencies and toolchains

Cargo, Python, Maven and npm dependency metadata is not a license for those packages. Redistributors must preserve the actual applicable license texts and notices of linked/bundled dependencies, including Rust standard/compiler libraries, JNI/Wasm support and any bundled native toolchain runtime. Build outputs collect the authenticated dependency notice closure; this summary is not a replacement for it. Source archives exclude installed toolchains, `node_modules`, caches, environments and generated build products.

**All 15 generated families use developer-only zint-bindings 1.2.2 (Apache-2.0), which bundles libzint 2.15.0 (BSD-3-Clause).** The binding wheel installs through `.[dev]` and retains its upstream grants/notices; the installed native bytes are authenticated for generation. No separate Zint CLI/source provisioning is required. Neither the binding nor its bundled library is included in Barry's source or runtime library; redistribution of either remains subject to its own license, not the Barry MIT grant. See the [binding distribution](https://pypi.org/project/zint-bindings/1.2.2/) and [libzint upstream](https://github.com/zint/zint).

**psutil7.2.2 is a Darwin-only developer/test prerequisite, BSD-3-Clause.**
It supplies real process-ownership observations, not barcode recognition. Its
installed Python distribution retains the upstream BSD copyright/grant; prepared
runtime inventories bind that notice and actual package/native-extension bytes.
It is not bundled in Barry's source or recognition library merely because the
test tool uses it, and the Barry MIT grant does not relicense it.

## Earlier frozen bundles only

Redistribution of earlier frozen Qt bundles remains blocked pending review of
the exact binaries. Barry's MIT license does not cover Qt, PySide, codecs or
plugins. Preserve each bundle's notices and audit records. Establish the
corresponding source, modifications and build configuration, provide a usable
replacement or relinking route and required installation information, and
permit debugging and reverse engineering for modifications as required by the
applicable LGPL terms. Removing a product from current releases does not
clear these obligations.

## Unresolved Apple declaration provenance

SDK-free macOS linking uses interface declarations shipped with Zig0.14.1 and cargo-zigbuild0.20.1. Zig's `lib/libc/darwin/libSystem.tbd` was last updated by [a68119f8](https://github.com/ziglang/zig/commit/a68119f8f1d54b70e713e1e8ce07491ddba0f093), “macos: vendored libc: bump to SDK15.1”; that file has no inline grant. Cargo-zigbuild additionally embeds and caches [iconv/charset stubs](https://github.com/rust-cross/cargo-zigbuild/tree/v0.20.1/src/macos) without separate inline grants. Individual Darwin headers retain their own Apple/Berkeley notices. These installed tools, headers, declarations and caches are excluded from Barry's source export and are not relicensed MIT. Their path-specific redistribution basis remains unlocated in the inspected primary sources. This is distinct from compiled Barry component licensing: importing operating-system symbols or retaining unresolved static system references does not itself distribute the system implementations or complete stub texts.
