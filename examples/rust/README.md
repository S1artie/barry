<!-- MIT License - see LICENSE file in the project root for details. -->
<!-- SPDX-License-Identifier: MIT -->
<!-- Copyright (c) 2026 Barry contributors -->

# Native Rust: one file or a stream of grayscale frames

Barry's example code is [MIT-licensed](../../LICENSE). Third-party components
retain their own licenses and notices.

[Barry on GitHub](https://github.com/S1artie/barry)

`barry-image-example IMAGE` loads one PNG or JPEG and calls Barry's public
`Scanner::scan_frame` exactly once. There is no stdin protocol or extra runtime
switch. For an application that already owns pixels, skip the codec: depend on
`barry = { path = "/path/to/barry/src/rust", default-features = false }` in your
own Cargo project. No `.rlib`, native shared library, product build or registry
download of Barry is needed. The [bounded worker](examples/frame_loop.rs) shows
how to reuse an owner for a stream. These examples target native Rust **1.99.1**,
not the browser/Wasm package.

## Acquire dependencies, then build offline

Run from the public project root. Select your explicitly installed Cargo in
`PATH` (see [native build documentation](../../docs/native-build.md)). Acquisition
is a separate, explicitly online operation:

```sh
export BARRY_EXAMPLE_CARGO_HOME="$HOME/.cache/barry-image-example-cargo"
CARGO_HOME="$BARRY_EXAMPLE_CARGO_HOME" cargo +1.99.1 fetch --manifest-path examples/rust/Cargo.toml --locked
```

Then build and run without dependency acquisition:

```sh
CARGO_HOME="$BARRY_EXAMPLE_CARGO_HOME" cargo +1.99.1 build --manifest-path examples/rust/Cargo.toml --release --locked --offline
examples/rust/target/release/barry-image-example "/absolute/images with spaces/code.png"
examples/rust/target/release/barry-image-example "/absolute/images with spaces/code.jpg"
CARGO_HOME="$BARRY_EXAMPLE_CARGO_HOME" cargo +1.99.1 run --manifest-path examples/rust/Cargo.toml --release --locked --offline --example frame_loop
```

This package has its own workspace and committed `Cargo.lock`. Its minimal Barry
product is the Rust path library at `../../src/rust`, with default features
disabled; Cargo builds that library directly. No preceding `tools/build.py`
invocation, `all` build, installed C library, JNI or GUI is required. The public
full build does not build this example. The exact `image = 0.25.8` PNG/JPEG codec
closure is example-only and is fetched with the command above, not added to the
root product workspace or its provisioning scope/cache. Keep this separate cache
selected for both commands, even if product-build instructions set `CARGO_HOME`.
Keep the supplied local lock and use `--locked`; do not run `cargo update` as part
of a normal build.

## Normalization and output

The example checks image dimensions before decoding the raster: each dimension
must be 1–65535, and the widened product must not exceed 100,000,000 pixels.
`ImageReader` also applies explicit dimension and decoder-allocation limits.
It decodes the first image, reads decoder EXIF orientation, composites straight
alpha over white using `(channel*alpha + 255*(255-alpha) + 127)/255`, and converts
to grayscale using `(299*r + 587*g + 114*b + 500)/1000`. All eight orientation
transforms are applied to grayscale only, before scanner construction; dimensions
printed on stdout and result coordinates refer to that normalized frame. Codec
and color-management differences can produce different pixels than other
language examples; cross-language bit-identical raster values are not promised.

The file CLI borrows packed `L8` bytes, opens with `Scanner::try_new`, and uses
default scan options: Unlimited budget, up to 32 output records, all supported
families. Automatic participant allocation is an owner setting, not a per-frame
option. Output includes the normalized dimensions, borrowed projections from
each owned record, and the complete `Debug` result with geometry, optional
metadata, timings and execution counters. `text_view() == None` (unavailable)
differs from `Some("")`. `exact_payload()` can return bytes including `00 ff`,
even without text; QR text is not evidence of the original QR bytes. Debug
escaping is presentation, not modification of a literal GS. DataBar's extra
transmissions stay separate; scanner-programming payloads are never executed.

Consume every committed record first, then inspect `complete` and `stop_reason`.
Completed empty means no reads in the configured passes, not proof of absence.
A partial result may have no records (inconclusive) or usable records; neither
case is an API error. Do not discard, retry or infer missing reads automatically.

Exit status is **0** for a returned result (including empty or partial results),
**2** for missing/extra arguments with usage on stderr, and **1** for file,
unsupported-format, codec or scanner failures with an actionable stderr message.
Decoding completes before scanner construction. The image and scanner are local
Rust values; unwinding drops the scanner and drains workers without retrying.

## A bounded owner thread

`frame_loop` takes no arguments or camera permission. It moves owned luma
planes and their immutable settings/IDs through a one-slot `sync_channel`.
The worker creates the scanner, borrows each plane only for the call, and
returns an independent, tagged snapshot through another one-slot channel.
A full preview queue drops the **new** preview without blocking; batch sends
wait and never silently drop a job. A production camera can apply that policy
to buffer leases before conversion. If the display has advanced to a different
frame, settings generation or transform, discard the stale *display* delivery,
not its association with the original frame.

The demo submits a short plane and handles its validation error. On the same
owner it then processes two valid frames: one with a finite 1 ms budget (empty,
`Deadline`) and one with an explicitly empty selection (empty, `Complete`).
It also offers a preview non-blockingly. Dispatch age includes sender
backpressure and queue residence, **outside** Barry's `elapsed_ms`. Closing
the input sender stops admission; drain results and join before disposing of
the thread. The two snapshots remain readable after join. Startup errors are
reported separately from invalid frames; an owner panic is terminal and never
replayed. A participant cap of one limits participation, not native pool
initialization. `Arc<Mutex<Scanner>>` does not make a thread-confined owner
movable. An async app should send work to that thread rather than move the owner
between executor threads or construct one in each blocking task.

The worker crops at **(1, 1)** from a 3×3 plane of pitch 5. It starts the slice
at byte 6, keeping pitch 5; the 2×2 crop needs seven accessible bytes, not ten.
No row copy or final-row padding is needed. Add `(1, 1)` to each local corner
to draw it on that parent, not `6`. Apply any presentation rotation/mirroring
after that translation. For separate localization and supplied decode, pass
`find_regions_frame`'s regions on the *same* frame to
`RegionDecoder::decode_regions_frame`; these are two calls with two budgets.
If your app supplies external corners, use `Quad::from_corners` and
`decode_quads_frame` instead of inventing bounds. Unread proposals have no
result and results may be reordered: never zip an input list to the output.
For strict proposal attribution use separate calls with separate budgets.

## Typed settings without format IDs

Enumerate `scanner.supported_symbologies().iter()` for a settings panel. A
set of checked rows (including **zero** rows) can be collected back into
`SymbologySet`. `symbologies: None` uses all deployment-supported families.
`Some(SymbologySet::EMPTY.into())` explicitly searches none. For example:

```rust
use barry::{EanUpcOptions, ItfOptions, ItfSubtypeSet, Pdf417Subtype, QrSubtype,
    ScanOptions, SupplementPolicy, Symbology, SymbologySelection, SymbologySet};

let micro_qr = SymbologySelection {
    enabled: [Symbology::QrCode].into_iter().collect(),
    qr_subtypes: [QrSubtype::MicroQr].into_iter().collect(),
    ..SymbologySelection::default()
};
let micro_pdf = SymbologySelection {
    enabled: [Symbology::Pdf417].into_iter().collect(),
    pdf417_subtypes: [Pdf417Subtype::MicroPdf417].into_iter().collect(),
    ..micro_qr
};
// The Micro QR preference is still saved, but QR is disabled in micro_pdf.
let options = ScanOptions { symbologies: Some(micro_pdf), ..ScanOptions::default() };

let retail = SymbologySelection {
    enabled: [Symbology::Itf, Symbology::EanUpc].into_iter().collect(),
    itf: ItfOptions::new(ItfSubtypeSet::ALL, Some(6), Some(14)).expect("valid digit interval"),
    ean_upc: EanUpcOptions { supplement: SupplementPolicy::ReadIfFound, ..Default::default() },
    ..SymbologySelection::default()
};
let none: SymbologySet = SymbologySet::EMPTY.iter().collect();
assert_eq!(none, SymbologySet::EMPTY);
```

An enabled parent with no selected children contributes no work. Child choices
cannot enable a disabled parent; a request also cannot relabel an ambiguous
observed layout. ITF's bounds and the retail supplement policy apply to
decoding, not localization. For a UI timeout see `budget_ms` in `frame_loop`:
only `None` selects Unlimited; it rejects zero/overflow and rounds positive
durations up to checked `u64` milliseconds (500 µs → 1 ms).
