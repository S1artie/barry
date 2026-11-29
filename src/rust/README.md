<!-- MIT License - see LICENSE file in the project root for details. -->
<!-- SPDX-License-Identifier: MIT -->
<!-- Copyright (c) 2026 Barry contributors -->
# Use Barry in a native Rust application

[Barry on GitHub](https://github.com/S1artie/barry) · [Barry on crates.io](https://crates.io/crates/barry)

## Install from crates.io

Add Barry to your application's `Cargo.toml`:

```toml
[dependencies]
barry = { version = "1.0.0", default-features = false }
```

Use Rust **1.99.1** or later. Cargo builds Barry for your application's target;
no separate native library or model install is needed. Disabling default features
omits the C ABI exports, not the Rust scanner. See [Scan one frame](#scan-one-frame)
for the Rust API.

## Use a local checkout or crate

Add a **path dependency** to your application's `Cargo.toml`. Point it at the directory containing this README and the `barry` manifest: `src/rust` in the public source tree, or the root directory extracted from a local `.crate`. For example, with your app next to a `barry` source checkout:

```toml
[dependencies]
barry = { path = "../barry/src/rust", default-features = false }
```

The supported native compiler floor is Rust **1.99.1**. Cargo builds Barry for the app's own target and compiler. No prebuilt `.rlib`, native library, image codec, model installation or product build is required. This route does not depend on a registry publication.

## Scan one frame

Put this in `src/main.rs` and run `cargo +1.99.1 run` from your app. The one-pixel example needs no file I/O. In a live app, open one owner on the thread that will use it, then pass each new frame to that same owner.

```rust
use barry::{GrayFrame, LocalizationStop, ScanOptions, Scanner};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut scanner = Scanner::try_new()?;
    let pixels = [255];
    let frame = GrayFrame::packed(&pixels, 1, 1)?;
    let result = scanner.scan_frame(frame, ScanOptions { budget_ms: 1, ..Default::default() })?;

    // Records belong to the result, not the scanner or its borrowed frame.
    for barcode in &result.barcodes {
        println!("{:?}: text={:?}, bytes={:?}", barcode.family(), barcode.text_view(),
                 barcode.exact_payload());
    }
    match result.stop_reason {
        LocalizationStop::Complete if result.barcodes.is_empty() => println!("No read in these passes"),
        LocalizationStop::Complete => println!("Configured passes finished"),
        reason => println!("Incomplete ({reason:?}); {} committed reads", result.barcodes.len()),
    }
    Ok(()) // dropping the last owner on its thread drains and joins the shared helpers
}
```

This valid 1-ms blank call returns an **empty, incomplete `Deadline` result**, not an error. Do not infer absence or automatically retry. A partial result may also contain committed records. Invalid image dimensions or selection are request errors: correct them and reuse the owner. An `InitError` means the owner was not opened; inspect the error before deciding how to recover. A panicked owner should not be reused.

- **Pixels:** one byte of luminance per pixel. For a crop in a padded plane, pass the slice starting at the crop's first pixel to `GrayFrame::strided` with the parent row stride. Its minimum accessible length is `(height - 1) * stride + width`; no final padding is needed. Results are local to that submitted frame. Translate by its pixel origin (and apply your display transform) for presentation.
- **Known corners:** `RegionDecoder::try_new()` opens a decoder without a localizer. Use `Quad::from_corners` and `decode_quads_frame` for an external polygon. For detected proposals, call `Scanner::find_regions_frame`, then `RegionDecoder::decode_regions_frame` on the **same frame**. Those are two independently budgeted calls, not one split budget. The latter reports zero localization time. Only successful reads produce records; do not zip them with input proposals. Use separate calls, each with its own budget, when attribution is required.
- **Payloads:** `text_view()` distinguishes unavailable text (`None`) from available empty text (`Some("")`). `exact_payload()` borrows the counted bytes where provided, including NUL or `ff`; do not rebuild bytes from QR text. Preserve literal GS (`\x1d`) in storage. GS1 DataBar extra transmissions remain separate in `DataBarInfo::extra_packets`. Keeping the result after scanner reuse or drop retains its data.

## Configure work with native Rust types

Enumerate `scanner.supported_symbologies().iter()` for a settings UI. It yields typed families in stable ID order, without retired IDs. The default `ScanOptions::default().symbologies == None` searches all supported families. To submit an explicitly empty selection, use `Some(SymbologySet::EMPTY.into())`. With either empty work or an expired budget, request validation still applies.

`SymbologySelection` lets an app keep subtype preferences independently of enabled parents. For a MicroPDF417-only profile:

```rust
use barry::{Pdf417Subtype, ScanOptions, Symbology, SymbologySelection, SymbologySet};

let profile = SymbologySelection {
    enabled: SymbologySet::EMPTY.with(Symbology::Pdf417),
    pdf417_subtypes: [Pdf417Subtype::MicroPdf417].into_iter().collect(),
    ..Default::default()
};
let options = ScanOptions { symbologies: Some(profile), ..Default::default() };
```

For Micro QR instead, enable `Symbology::QrCode` and collect `[QrSubtype::MicroQr]` into `qr_subtypes`. An enabled parent with an empty subtype set contributes no work; a preferred child never enables a disabled parent. Families in results describe observations, not your requested settings. The `SymbologySelection` API docs also show checked ITF digit limits and EAN/UPC supplement policy.

Zero `budget_ms` means **Unlimited**. If a UI accepts a positive `Duration`, round `duration.as_nanos().div_ceil(1_000_000)` **up**, check it fits `u64` and reject zero for a finite budget. `ScanOptions::budget_ms` docs contain a checked, runnable adapter. Generate local API docs with `cargo +1.99.1 doc -p barry --no-default-features --no-deps --open` from the crate directory.

## Features and other targets

| Use | What to select |
| --- | --- |
| Native Rust app | `default-features = false`. All Rust scanning APIs remain available. Keeping the default also works; it adds the native `c-abi` exports. |
| C/C++ or Java | The native `c-abi` and optional `jni` features provide the corresponding foreign interfaces. Use the matching native SDK or Java/Android product when consuming those interfaces. A compiled `.rlib` is compiler- and target-specific, not a portable foreign ABI. |
| Browser | Use the complete browser package and its JS worker entry point. `wasm-threads` is for building the separate threaded Wasm product, not a setting for native Rust threads. |

The native product matrix targets 64-bit macOS (11+), glibc Linux (2.17+) and Windows (UCRT), each on x86_64 and arm64; Android API 24+ on arm64 and x86_64; and iOS arm64 devices and arm64/x86_64 simulators (C-only static product). Producing the full distribution is separate from compiling a Rust dependency. In the public source tree, `docs/native-build.md` covers producer toolchains; `examples/rust/` has standalone file and bounded worker applications.

## License

Barry's Rust code is [MIT-licensed](https://github.com/S1artie/barry/blob/main/LICENSE).
The packaged crate includes `LICENSE` plus `LICENSE-Code128`, `NOTICE-Code128`,
`NOTICE-LinearFormats`, `NOTICE-MaxiCode`, `NOTICE-PDF417`, `NOTICE-DotCode` and `NOTICE-HanXin`.
Keep the applicable third-party notices when redistributing.
