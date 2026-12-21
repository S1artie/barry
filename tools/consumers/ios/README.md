# Swift / iOS XCFramework regression consumer

Barry's regression consumer code is [MIT-licensed](../../../LICENSE).
The XCFramework retains its grant and the notices for bundled components.

[Barry on GitHub](https://github.com/S1artie/barry)

`BarrySmoke.swift` imports the actual packaged C module with `import Barry`.
There is no Swift decoder wrapper, downloaded library, or alternate
implementation. It requires ABI **16**, options contract **6**, and
native capability mask `0xfee70` (thirteen families), shared by JNI12 Java and
serial/threaded Wasm worker/helper protocol 13. The 40-byte ten-word selection,
40-byte QR detail and 42,632-byte record stride are checked before layout-dependent calls.

This maintained regression harness lives under `tools/consumers/ios`. The
independent teaching camera scanner is documented in
[`../../../examples/ios/README.md`](../../../examples/ios/README.md).

The example links a small **unsigned Swift executable** for arm64 iOS or either
simulator architecture. This is a final application-executable link, not a Barry
library build. It does not create a signed/installable device application or
claim device execution. An application embedding these static archives must use
**Do Not Embed**, keep the packaged notices, and arrange its own app lifecycle,
provisioning profile, entitlements and signing.

## Prepare generated controls

Run from the public project root with the [dev-extra wheel installation](../../../docs/native-build.md#setup-and-complete-build).
The thirteen families use authenticated zint-bindings 1.2.2 (Apache-2.0), with bundled
libzint2.15.0 (BSD-3-Clause); no separate Zint CLI, writer environment variables
or Segno is required. Use the shared generator authority rather than an
example-local copy:

```sh
.venv/bin/python tools/generated_controls.py \
  --output "$PWD/build/ios-generated-controls"
```

The explicit fresh output contains `controls.json` and its relative `.gray` files.
Pass that **same directory** as `--inputs-root`. The shared helper generates
count 30, seed 0 and selects predetermined clean indices **0, 10, 20** for
ordinary families except EAN/UPC (count 40, indices 0/10/20/30) and
ITF (count 60, indices 0/40/50). It also emits all three physical ITF subtype
witnesses and the independent EAN-13 `4006381333931`, an adjacent binary-long/short Data Matrix
pair, Compact, Full and binary Aztec witnesses, and MaxiCode witnesses covering modes
2–6, opaque ECI, structured append and an independently inverted secondary data module.
It includes physical QR Model 1, Model 2 and Micro QR witnesses; PDF417
witnesses cover Full, Compact and Micro variants under the one PDF417 family.
GS1 DataBar witnesses cover standalone and linked layouts, a primary-only crop,
a conditional join with GS, and separately transmitted packets. The consumer
exercises every included GS1 DataBar control and reports the observed count.
DotCode witnesses cover textual and opaque byte payloads, GS1, programming,
macro, multiple ordered ECI transitions, append and controlled corrections.
Android and the public generated smokes use the same manifest and preparation
tool.

The manifest requires `schema_version: 1`. Its `controls` array is ordered.
Each entry declares:

- `file`: a raw grayscale filename relative to the explicit input root; no escape
  paths or symlinks escaping that root.
- `width`, `height`: integer pixels, each 1…65535, total at most 100,000,000;
  `stride`: bytes per row, at least width. File length must be exactly
  `(height - 1) * stride + width`; final-row padding is not required.
- `symbology`: the exact C family ID: Code 128=5, Code 39=6, Code 93=7, QR=10,
  Data Matrix=11, PDF417=12 (including Micro), Aztec=14, MaxiCode=15, GS1 DataBar=16,
  DotCode=17, EAN/UPC=18 and ITF=19. IDs 1–4, 8, 9 and 13 are retired.
- `text`: exact decoded text or JSON `null` for absent text; empty text is distinct
  from absent text. It is compared as counted UTF-8, never NUL-terminated text.
- `payloadHex`: exact bytes for Data Matrix, PDF417, Aztec, MaxiCode and DotCode;
  for linear and GS1 DataBar it must equal the text's UTF-8 bytes. For QR it
  verifies the authored text in `encoding`; the C result exposes decoded UTF-8
  text only, not the original encoded bytes. NUL and high bytes are preserved
  in byte-oriented formats; a GS byte is `1d`.
- `corners`: a flat array `[x0,y0,x1,y1,x2,y2,x3,y3]` of finite pixel-edge
  coordinates forming a convex quad.
  A single-body entry can supply a one-element `decode_corners` array containing
  an independent quad in the same flat format; otherwise the consumer supplies
  `corners`. It does not reuse localized geometry or invoke the localizer.
  Native bounds have exclusive right/bottom edges; corners can extend outside the image.
- `role`: ordinary controls are `clean`. A `binary` Data Matrix containing NUL and a high byte
  must immediately precede a `short` Data Matrix. Aztec controls declare `compact` and `layers`,
  including named `compact`, `full`, `long-binary` and `binary` witnesses.
  The harness exercises long Aztec, short Aztec and the fixed EAN-13 consecutively on one owner.
  QR controls declare `qr_subtype`, `qr_version`, `qr_error` and `qr_mask`.
  PDF417 controls declare `pdf417_subtype` (derived `STANDARD` or `MICROPDF417`),
  physical `variant` (`full`, `compact` or `micro`), `rows` and `columns`.
  MaxiCode controls declare `mode`, nullable `postal_code`, `country_code`, `service_class`,
  ordered `eci_controls` as `[byte_offset, assignment]` pairs, `sequence_index`/`sequence_count`,
  and exact `primary_corrected_codewords`/`secondary_corrected_codewords` when controlled.
  `maxicode-carrier.gray` retains bytes `41 1d 42` separate from carrier fields
  `001234567`, `840`, and `007`. Mode 6 data is never executed.
  GS1 DataBar controls declare `data_bar_info`: uppercase `layout` and `linkage`,
  `data_rows`, `primary_length`, nullable `secondary_offset`, and ordered
  `extra_packets` with `identifier` and `bytes_hex`.
  DotCode controls declare `dotcode_info` with `rows`, `columns`, `mask`, `gs1`,
  `reader_programming`, nullable `macro_format`, `eci_controls` as ordered
  `[byte_offset, assignment]` pairs, and nullable one-based `sequence_index`/`sequence_count`.
  Named correction witnesses additionally supply `corrected_codewords`.
  ITF controls declare `itfSubtype`, one of `STANDARD`, `IATA_2_OF_5` or `ITF_14`,
  and exact digit bytes; the consumer compares the checked typed result and physical evidence.

The Swift consumer validates raw hashes in the generated manifest. It does not
authenticate a native release or a writer installation; the exact result comparison
uses explicit independent manifest truth.

## Link all three architectures

Use an **already built and authenticated** XCFramework. In particular, cross-host
acceptance must select the Linux-produced framework and must not replace it with
a locally rebuilt one. The following defaults to the public staged location;
set `XCFRAMEWORK` to the actual authenticated product path when consuming a release.
An authorized Xcode installation is required for this final consumer link only.
Python 3.12+ is required by the script; set `PYTHON` if `python3` is another version.

```sh
XCFRAMEWORK="${XCFRAMEWORK:-$PWD/dist/native/ios/Barry.xcframework}"
OUT="$PWD/build/ios-consumer"
tools/consumers/ios/build-smoke.sh --xcframework "$XCFRAMEWORK" \
  --sdk iphonesimulator --target arm64-apple-ios14.0-simulator \
  --output "$OUT/BarrySmoke-simulator-arm64"
tools/consumers/ios/build-smoke.sh --xcframework "$XCFRAMEWORK" \
  --sdk iphonesimulator --target x86_64-apple-ios13.0-simulator \
  --output "$OUT/BarrySmoke-simulator-x86_64"
tools/consumers/ios/build-smoke.sh --xcframework "$XCFRAMEWORK" \
  --sdk iphoneos --target arm64-apple-ios13.0 \
  --output "$OUT/BarrySmoke-device-arm64"
```

`--xcframework`, `--sdk`, `--target`, and `--output` are all required. The target is
an explicit **Swift** versioned target triple, not Rust's unversioned compilation
triple. The device and x86_64 simulator floors are iOS 13; the arm64 simulator
floor is iOS 14. A later explicit deployment version is accepted. SDK/target
mismatches and pre-existing output/log/receipt paths fail.

The script reads `Info.plist` to select the actual C module and archive. It reads
`link-settings.json` in the package root using the native build's real schema:
`deployment_minimums`, `abi`, `options_contract`, `supported_symbologies`, `jni`,
and the per-key `link_flags` map. Every token of the selected compiler-recorded
`native-static-libs` string is forwarded, in order, through Swift's `-Xlinker`.
There is no hardcoded replacement list of system libraries, missing-flag fallback,
SDK-free claim for this final link, archive rewriting, or automatic acquisition.

Each executable has a `.link.log` and a `.link.json` beside it. The unsigned
receipt records the SDK path/version, Swift compiler/version, exact invocation,
consumed archive/header/module/settings/source hashes and output hash. It records
runtime as `not-executed`; successful linking alone is not decode/localization
execution evidence. Failed-link diagnostics are retained without a success receipt.

## Run on an available simulator

Select and boot a simulator explicitly in Xcode or with `xcrun simctl`; no example
script installs runtimes or chooses another architecture on failure. For a booted
arm64 simulator with an OS meeting the target minimum:

```sh
xcrun simctl list devices booted
xcrun simctl spawn booted "$PWD/build/ios-consumer/BarrySmoke-simulator-arm64" \
  --manifest "$PWD/build/ios-generated-controls/controls.json" \
  --inputs-root "$PWD/build/ios-generated-controls"
```

Use `BarrySmoke-simulator-x86_64` on a compatible x86_64 simulator. If multiple
simulators are booted, replace `booted` with the selected device's actual UDID.
The executable receives explicit absolute manifest/raw-root arguments in that
order; a bare launch with no inputs fails. These host paths must be accessible
to the simulator process. No device file-transfer or device-launch fallback is
implied. Physical-device execution requires integrating the consumer into the
application owner's properly signed app and transferring its explicit inputs.

The executable uses one thread-confined owner at a time and fixed heap output
storage. It performs full scan, independent geometry-only localization, and
supplied-region decode separately on every control. Full scan and supplied
geometry must each return exactly one finished record of the expected type and
bytes; localization must return finite, image-clipped regions. Exact committed
records remain usable when search ends with a work limit. Actual completion/stop
flags and API times are printed separately for all three operations; they are
not an exhaustive-search or timing floor. This is a functional check, not an
IoU/coverage or photographic quality qualification.

Two create/free cycles preserve earlier copied Swift counted-byte snapshots across
output reuse and scanner destruction. A copied EAN plane additionally exercises a
padded stride with no final-row padding. Explicit sparse subsets exclude
MaxiCode, GS1 DataBar, DotCode and Han Xin. Han Xin Code additionally preserves
strict text availability, version, level, mask, GS1 and ordered ECI controls.
The C probe rejects the retired ITF bits, former MicroPDF417 bit `0x1000`,
and unknown bit `0x100000`. With unchanged pixels and supplied geometry, the
named Micro QR M1 `12345`, Compact PDF417 `BARRY-417`, and standalone DataBar
Omnidirectional controls exercise matching, nonmatching and empty subtype masks
in scan, localization and supplied decode. DataBar still reports the ambiguous
`OMNIDIRECTIONAL_OR_TRUNCATED` layout even under Omnidirectional-only selection.
On named IATA `00123`, an exact `[5,5]` range admits the symbol, maximum 4 or 0 excludes
it in full and supplied scans, and maximum 0 leaves geometry-only localization
available. All three operations reject inverted bounds even with ITF disabled.
An explicit empty set returns no results/work; a valid 1-ms call must return
the ABI's empty deadline result.
All ordinary controls use an unlimited budget and retain one original monotonic
entry across native validation/search/copying. A processing error fails the run
and frees the handle rather than attempting reuse of a potentially poisoned owner.

Exit 0 and the final success line occur only after all these runtime comparisons.
A simulator pass does not establish signed-device, physical-hardware,
other-architecture or timing qualification.
