# Barcode format reference

## Format and subtype selection

The current family IDs are sparse. Each mask bit is `1 << (ID - 1)`.

| ID | Family | Mask bit |
| ---: | --- | --- |
| 5 | `CODE_128` | `0x10` |
| 6 | `CODE_39` | `0x20` |
| 7 | `CODE_93` | `0x40` |
| 10 | `QR_CODE` | `0x200` |
| 11 | `DATA_MATRIX` (ECC200) | `0x400` |
| 12 | `PDF417` | `0x800` |
| 14 | `AZTEC` (Compact and Full-Range, not Runes) | `0x2000` |
| 15 | `MAXICODE` | `0x4000` |
| 16 | `GS1_DATABAR` | `0x8000` |
| 17 | `DOTCODE` (AIM) | `0x10000` |
| 18 | `EAN_UPC` | `0x20000` |
| 19 | `ITF` | `0x40000` |
| 20 | `HAN_XIN` (interoperability profile) | `0x80000` |

Omitting family selection enables all thirteen families (`0xfee70`); a family
mask of `0` searches none. The former explicit mask `0x7ee70` still excludes
Han Xin. IDs 1–4, 8–9 and 13 are retired and rejected. For matching runtime
components and compatibility versions, see [products and capabilities](native-build.md#products-and-capabilities).

| Family | Independently selectable subtypes, in native ID order | All child bits |
| --- | --- | --- |
| QR Code | `MODEL_1`, `MODEL_2`, `MICRO_QR` | `0x7` |
| PDF417 | `STANDARD` (Full and Compact), `MICROPDF417` | `0x3` |
| GS1 DataBar | `OMNIDIRECTIONAL`, `TRUNCATED`, `STACKED`, `STACKED_OMNIDIRECTIONAL`, `LIMITED`, `EXPANDED`, `EXPANDED_STACKED` | `0x7f` |
| EAN/UPC | `EAN_13`, `EAN_8`, `UPC_A`, `UPC_E` | `0xf` |
| ITF | `STANDARD` (interleaved), `IATA_2_OF_5`, `ITF_14` | `0x7` |

Child IDs start at 1 for each family. A child mask uses `1 << (subtype ID - 1)`
independently of the family mask. Leaving a child set unspecified enables all
its subtypes; an explicit empty set excludes just that family from Scan,
supplied decode and Find Regions. Selecting a child does not enable an excluded
parent. Invalid selections are rejected even for disabled parents. Full and
Compact PDF417 share the `STANDARD` selector. Options decide what Barry searches;
results describe the physical variant observed, not the selection used.

## Format-specific results and limits

### EAN/UPC

The default supplement policy, Ignore, reads only the primary. Optional and
required policies validate an attached two- or five-digit supplement. A verified
pair appends those digits without a separator, reports the physical subtype and
exact supplement separately, and returns combined bar geometry. Find Regions
does not decode supplements.

### ITF

Optional inclusive digit bounds apply only after complete framing. They do not
guarantee that a damaged symbol cannot yield an in-range read. Results retain
the physical subtype and exact digits, including leading zeros.

### GS1 DataBar

Results report the observed layout, not the selected child.
`OMNIDIRECTIONAL_OR_TRUNCATED` is eligible if either single-row choice is enabled;
`STACKED_UNSPECIFIED` is eligible if either stacked-14 choice is enabled.
Neither result is relabeled, even with one matching child selected.

A verified linked primary without an accepted CC-A or CC-B upper component is
`LINKED_UNREAD`, with primary-only text and geometry. Complete results expose
byte boundaries and separate `]e1` or CC-B Basic Channel `]e2` packets. Extra
packet bytes are not part of ordinary text. Extended Channel (`]e3` with ECI)
is not exposed. Linkage is not a subtype.

Linked component reading is on by default. Turn it off per request to read only
the verified primary: linked symbols report `LINKED_UNREAD` without a secondary
offset or packets, and unlinked symbols remain `STANDALONE`. The setting does
not change Find Regions or standalone PDF417/MicroPDF417.

For interoperability, the first ordinary field of a verified method-0 CC-A or
CC-B may omit its GS1 Application Identifier. Barry returns the exact text at
`secondary_offset` without adding an identifier. This extension is not
GS1-conforming; subsequent AI fields and separate transmissions still follow
their existing rules.

### QR Code

Results expose the observed subtype, version, error-correction class and mask.
Model 1 covers versions 1–14; Model 2 covers versions 1–40. Micro QR versions
1–4 mean M1–M4 and use masks 0–3. M1 detects errors but does not correct them:
it reports `DETECTION_ONLY` and zero corrected codewords. QR text is a UTF-8
representation, not the original segment bytes.

### Data Matrix

Barry reads ECC200 symbols.

### PDF417

Full, Compact and MicroPDF417 all return the `PDF417` family. Results preserve
the physical Full, Compact or Micro variant, with the selection subtype derived
from it. Exact counted bytes are independent of optional strict text.
`MICROPDF417` is a child name only; use the `PDF417` parent.

### Aztec

Barry reads Compact and Full-Range symbols, not Aztec Runes.

### MaxiCode

Modes 2–6 keep exact message bytes, optional text, carrier fields for modes 2
and 3, correction counts, ECI and individual structured-append parts. Mode 6 is
reported as scanner-programming data and is never executed. Find Regions can
locate the symbol body even if the payload cannot be read. Support is not a
timing or photographic quality qualification.

### DotCode

Results report exact bytes independently of optional strict text, canonical grid
dimensions (odd rows, even columns), observed mask, corrections and GS1,
programming, macro, ECI and append metadata. Programming data is never executed
and append parts are not assembled.

### Han Xin Code

The interoperability profile supports numeric, text, binary, common Chinese and
GB18030 modes, ECI, and BWIPP-compatible GS1 framing and separators. Results
retain exact bytes, optional strict text, version, level, mask, changed payload
codewords and ordered controls. Adaptive Unicode and compacted URI never produce
a decoded record; Find Regions can still show independently supported geometry.
This is not full ISO/IEC 20830 conformance.

## Selection in your binding

- [Rust](../src/rust/README.md#configure-work-with-native-rust-types)
- [Python and CLI](python-desktop.md#python-and-command-line-options)
- [Java](java-library.md#synchronous-api-and-independent-results)
- [Browser](browser-library.md#choose-families-per-call)
- [Flutter](../src/flutter/README.md#scan-one-frame)
- [C header](../bindings/c/barry.h)
