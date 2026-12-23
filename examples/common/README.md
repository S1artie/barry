# Sample-only C/C++ image and presentation support

Barry's sample support code is [MIT-licensed](../../LICENSE); the bundled image
decoder retains its separate grant, described below.

[Barry on GitHub](https://github.com/S1artie/barry)

These helpers belong only to the independent [C](../c/README.md) and
[C++](../cpp/README.md) image examples. They are not part of Barry's public
library or the regression/protocol consumers. Each example's CMake
project compiles `image.c` and `details.c` directly. No full product build
compiles teaching examples.

## Image boundary

`image.h` exports `ExampleImage`, `example_image_load` and
`example_image_free`. A successful load owns a tightly packed unsigned grayscale
plane; failure frees intermediates and leaves a zeroed output. The loader:

- Accepts only PNG/JPEG first frames and bounds metadata reads by both the
  enclosing APP1/eXIf segment/chunk and actual file size. It reads only classic
  TIFF IFD0's inline SHORT orientation tag. Missing orientation is 1;
  malformed encountered metadata fails instead of silently rotating incorrectly.
- Uses `stbi_info` before raster allocation, rejecting axes outside 1..65535
  and a widened product above100,000,000 pixels. Decoded dimensions are rechecked.
- Decodes RGBA and writes directly into one final oriented grayscale plane.
  Orientations 1..8 map `(x,y)` respectively to `(x,y)`, `(w-1-x,y)`,
  `(w-1-x,h-1-y)`, `(x,h-1-y)`, `(y,x)`, `(h-1-y,x)`,
  `(h-1-y,w-1-x)`, `(y,w-1-x)`. Transforms 5..8 swap output dimensions.
- Rounds each straight-alpha channel over white as
  `(channel*alpha + 255*(255-alpha) + 127)/255`, then computes grayscale as
  `(299*r + 587*g + 114*b + 500)/1000`. It never rotates another RGBA frame.

The [Java file example](../java/README.md#pixels-output-and-exit-status) uses the
same orientation, alpha and grayscale rules. PNG/JPEG codecs and color
management need not produce bit-identical rasters across languages. Geometry
always describes the normalized scanned plane, not the file's encoded axes.
No TIFF-file codec, animation playback or display allocation is added.

## Complete presentation

`details.c` extracts only presentation from
`tools/consumers/c/barry_consumer.c`, not its protocol, validation or self-tests.
It emits JSON with dimensions; every returned record's counted/escaped text and
availability; symbology; bounds; eight corners; fit error; votes/scanlines; QR
version/level/mask/correction/FNC1/append controls; Data Matrix counted unsigned
bytes, layout, ECI, GS1, corrections, macro, append, programming and FNC1 controls;
PDF full/Compact/Micro layout, correction, counted unsigned bytes, ordered ECI,
initialization and counted Macro fields; and Aztec variant/layers, separate mode
and payload corrections, ordered ECI, GS1, reader initialization and counted
payload/append ID. QR's API does not expose original binary payload, so none is
invented by re-encoding text.

Nonapplicable format objects and negative optional sentinels become `null`.
Available empty text is `""` with `has_text:true`; unavailable text is `null`
with `has_text:false`. Native zero control/count values retain their API meaning
(e.g. no append, no FNC1, no Data Matrix macro). PDF Macro `file_id` is counted
ASCII numeric groups, not inferred text from payload; optional fields remain
unsigned codewords. All native result timings, completion/stop information and
all five execution counters are printed. This is convenient example output,
not a new cross-language wire protocol.
MaxiCode includes its exact message and carrier strings in modes 2/3. When no
text is available, the example shows hex. Mode 6 is labeled scanner-programming
data and is never executed.
GS1 DataBar carries typed layout/linkage and separate counted packets. Measured
primary text survives when a linked component is unread; JSON escapes GS without
changing its decoded value.
DotCode reports counted bytes and independent strict-text availability, plus
grid dimensions, corrections, GS1/programming flags, macro digits, ordered
ECI transitions and individual append parts.
EAN/UPC uses one family ID. `ean_upc_info` names the exact subtype and carries
the counted supplement as a digit string (or `null`); `text` already includes
the supplement when present, with no separator.
ITF also uses one family ID. `itf_info` reports `STANDARD`, `IATA_2_OF_5` or
`ITF_14`; counted `text` is the exact digits, including leading zeroes.
QR results name `MODEL_1`, `MODEL_2` or `MICRO_QR`; Micro QR M1 reports
`DETECTION_ONLY`. Full, Compact and Micro PDF417 share the `PDF417` family ID;
their `pdf417_info.variant` remains distinct.
Han Xin Code reports exact payload bytes and ordered ECI alongside version,
level, mask, correction count and GS1 framing. A byte-only result reports no
text and includes a hex presentation.

Both entrypoints require exactly one IMAGE argument (usage/exit2 otherwise).
They probe ABI16/options6/all thirteen families, normalize before constructing
the scanner, heap-allocate 32 records, create automatic participants, and call
`barry_scan_gray` once with budget 0, `barry_symbology_selection_default()`,
original entry 0 and capacity 32. Errors exit 1; successful partial
or completed calls, even zero records, exit0 with truthful stop information.

## Pinned codec and linking

`stb_image.h` is vendored **unmodified** from revision
[`9600522de53973336fa033a289858a4354cbb04c`](https://github.com/nothings/stb/tree/9600522de53973336fa033a289858a4354cbb04c),
[exact upstream file](https://raw.githubusercontent.com/nothings/stb/9600522de53973336fa033a289858a4354cbb04c/stb_image.h).
Its SHA256 is
`deb4f18c9ca21b751a1323019031c94c0bf5ca1d2929ef5913cc56f00aab6e91`.
The file retains Sean Barrett's MIT license and alternative public-domain
license in full; the examples use the MIT option. Acquisition is explicit at
source maintenance time, never during builds. Only `image.c` defines
`STB_IMAGE_IMPLEMENTATION`, `STBI_ONLY_PNG` and `STBI_ONLY_JPEG`.

`BarryExample.cmake` requires an explicit native macOS/Linux host `BARRY_DIST`.
It validates the selected product header against this checkout's public header
and checks the settings' target/triple. The exact `libbarry.a` is linked first,
followed by shell-parsed native settings tokens in their original order through
a quoted compiler-driver response file. Repeated framework/library tokens are
not regrouped or deduplicated by CMake. Missing/incompatible inputs fail; there
is no product-builder invocation, download, fallback library lookup or guessed
platform dependency list. Use GCC/Clang-compatible host compilers and CMake3.20+
as documented in each example README.
