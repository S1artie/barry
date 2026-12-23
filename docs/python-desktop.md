# Python: install Barry and scan a frame

Barry's source code and binaries are [MIT-licensed](../LICENSE). Platform wheels
ship the grant in their licenses directory with separate third-party notices.

Start with this release's Python runtime kit. The `barry-scanner` platform
wheel (import `barry`) carries the matching native library and notices for
your 64-bit Python 3.12+ process. Choose x86_64 or arm64 **by process**, even
under translation. Use macOS 11+, Linux glibc 2.17+ (not musl/Alpine) or
Windows 10+ with UCRT.

## Install a local wheel

In the extracted `barry-python-<version>/` SDK root, let pip select from the
six supplied wheels. No checkout, Pillow, NumPy or compiler is needed.
On POSIX:

```sh
unset BARRY_NATIVE_LIBRARY PYTHONPATH
python3.12 -m venv .venv
. .venv/bin/activate
VERSION=$(python -c 'import json; print(json.load(open("MANIFEST.json"))["version"])')
python -m pip install --no-index --no-deps --only-binary=:all: --find-links ./python "barry-scanner==$VERSION"
barry-backend-info
python examples/scan_gray.py examples/barry.gray
```

Windows PowerShell, with a matching `python.exe` on PATH:

```powershell
Remove-Item Env:PYTHONPATH, Env:BARRY_NATIVE_LIBRARY -ErrorAction SilentlyContinue
python.exe -m venv .venv
$Version = (Get-Content -Raw MANIFEST.json | ConvertFrom-Json).version
.\.venv\Scripts\python.exe -m pip install --no-index --no-deps --only-binary=:all: --find-links ./python "barry-scanner==$Version"
.\.venv\Scripts\barry-backend-info.exe
.\.venv\Scripts\python.exe examples/scan_gray.py examples/barry.gray
```

Expect one `CODE_39` read with text `BARRY`. A missing compatible wheel is
a setup error. Only consider [PyPI](https://pypi.org/project/barry-scanner/)
if that exact release and target are published. Do not substitute an sdist:
ordinary pip or setuptools installation from source does not build the native
backend. For development or six-wheel assembly, see the
[standalone sdist instructions](../src/python/README.md#build-from-source).

## Scan one frame

Check that `barry-backend-info` points into this venv's
`barry/_native/<platform_key>/` and reports ABI 16, options contract 6 and
capability mask 1044080 (`0xfee70`). The blank frame below exercises the API;
the kit's first scan uses a 405 × 100 packed grayscale frame with stride 405.

The diagnostic prints JSON with the absolute `path`, `platform_key`,
`abi_version`, `options_contract` and `capability_mask` without constructing an
owner or opening an image. `barry.native.inspect_backend(path)` returns the
same facts as an immutable `BackendInfo`. An open owner's `scanner.backend_info`
is its already-checked identity.

```python
from barry import GrayFrame
from barry.native import NativeScanner

frame = GrayFrame.packed(bytes([255]), width=1, height=1)
with NativeScanner() as scanner:  # reuse this owner across successive frames
    result = scanner.scan_gray(*frame.gray_args)

# These values do not borrow native scratch, even after close.
for barcode in result.barcodes:
    print(barcode.symbology, repr(barcode.text_or_none), barcode.payload_bytes_or_none)
print("complete:", result.complete, "stop:", result.stop_reason)
```

### Optional codecs and installed typing

The file CLI and Pillow adapter require the `images` extra. Without Pillow,
`barry examples/barry.png` exits 1 with an `images` diagnostic, not an empty
scan. The shipped `py.typed` marker and inline annotations are part of the
base wheel; the `typecheck` extra
adds a development-time checker, **not** a scanner runtime dependency. A
`NativeScanner` subclass retains its type inside `with`. Subtype names such as
`Pdf417Subtype` and stop reasons such as `StopReason` are public `Literal`
types; selections also accept dynamically supplied name iterables and validate
and snapshot them. See the [installed typing client](../tests/fixtures/detached/python/consumer_types.py)
for checked nullable payloads, region containers and deliberate negative calls.

The `images` extra needs only Pillow. With authorized network access after
installing Barry, use `python -m pip install --only-binary=:all: Pillow==13.0.0`
(or `& .\.venv\Scripts\python.exe -m pip install --only-binary=:all: Pillow==13.0.0`
on PowerShell). For disconnected use instead, prepare an empty wheelhouse
on a connected host matching the destination interpreter, OS and architecture.
At the SDK root, use the shipped [wheel lock](../examples/python/pillow.txt).
Transfer just the wheelhouse and recheck against the original verified lock:

```sh
# Online preparation:
python -m pip download --only-binary=:all: --require-hashes -r examples/pillow.txt --dest wheelhouse
# Offline:
python -m pip install --no-index --only-binary=:all: --require-hashes --force-reinstall --find-links wheelhouse -r examples/pillow.txt
python -m barry examples/barry.png > scan.json
python -m json.tool scan.json
python examples/scan_files.py --budget-ms 500 examples/cases/other.png examples/cases/blank.png
```

```powershell
$Py = '.\.venv\Scripts\python.exe'
# Online preparation:
& $Py -m pip download --only-binary=:all: --require-hashes -r examples/pillow.txt --dest wheelhouse
# Offline:
& $Py -m pip install --no-index --only-binary=:all: --require-hashes --force-reinstall --find-links wheelhouse -r examples/pillow.txt
& $Py -m barry examples/barry.png | ConvertFrom-Json
& $Py examples/scan_files.py --budget-ms 500 examples/cases/other.png examples/cases/blank.png
```

The lock covers Pillow's 64-bit CPython 3.12–3.15 wheels, including 3.14t
and 3.15t, with glibc 2.27+ on Linux. Missing wheel, absent hash or mismatch?
Check pip's compatible tags and prepare again from a trusted source; never
drop the hashes. Raw scanning still works without the codec. For optional
typing checks, prepare a separate hash-locked wheelhouse for `mypy==1.19.1`
and all its dependencies. Install with `--require-hashes --no-index` and
run `python -m mypy --strict --warn-unused-ignores --python-version 3.12 consumer_types.py`
in a detached client directory without `PYTHONPATH` or `MYPYPATH`.

The CLI emits a single ASCII-escaped JSON document even on legacy Windows
pipes. Parse JSON to recover exact Unicode, controls and NULs. Keep stderr
separate and check the command status (`$LASTEXITCODE` on PowerShell).
The batch script writes one JSON line per file and preserves nullable text
and payload bytes separately. See [file examples](../examples/python/README.md#scan-one-png-or-jpeg)
and [detached checks](testing.md).

### Editable development

For development on a supported producer (native macOS arm64 or glibc Linux
x86_64/arm64), provision the [native prerequisites](native-build.md).
For a host-only build and a file scan, run from the public root with a fresh
virtual environment:

```sh
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python tools/provision_native.py --scope rust-host-only
.venv/bin/python tools/build.py --target rust --rust-host-only
.venv/bin/python -m barry path/to/image.png
```

With dependencies and packaging tools already provisioned, refresh the editable
installation offline with
`.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e .`.
Neither source use nor installed use needs runtime `PYTHONPATH` injection.
See the [source recipes](../src/python/README.md#build-from-source) for a raw
frame scan without Pillow or for six-wheel assembly.

Base imports do not import Torch or an external SDK. The file CLI uses
`barry.native.NativeScanner`; there is no Python decoder, external-reader
fallback or automatic native download.

## Library selection and packaging

`NativeScanner(path, max_participants=0)` accepts an explicit library and an
immutable caller-inclusive execution limit. Zero (Auto, the default) conservatively
chooses `min(2, available CPUs)`; explicit positive limits through the actual available
CPU count are honored without silent reduction. Larger limits are opt-in, not a
speedup guarantee. Owners share the persistent process pool,
not a new machine-wide pool per scanner. `path=` takes precedence over
`BARRY_NATIVE_LIBRARY`; either explicit selection, if invalid, fails without
falling back. Absent both, discovery uses the process OS and architecture. It
checks the matching library in the wheel first, then project-local native/host
release paths. ABI **16** is probed before binding changed exports;
options **6** and the exact thirteen-family capability mask **0xfee70** are checked
before allocation. A library on an older ABI is incompatible even if it has
the right basename. Replace the deployment pair, not the scan request.

## Python and command-line options

`scan_gray(..., budget_ms=None, max_regions=32, symbologies=None)` and
`find_regions_gray` take the same keyword options. Supplied decoding uses
`decode_regions_gray(..., regions, budget_ms=None, symbologies=None)`.
`None` is Unlimited. Finite budgets must be positive built-in Python integers
through `18446744073709551615`; booleans, zero, subclasses, floats and overflow
are errors. There is no 1000 ms library ceiling. A finite budget covers original
Python entry, validation, native work/waits/drain and final independent-result copying.
The correlated native entry receives the original full budget; spent time is
never rounded into a new budget or converted to Unlimited. Each of the three
calls also accepts keyword-only `submitted_at`: a finite same-process
`time.perf_counter()` sample between owner readiness and this call's entry.
Pass the time the application submitted the work (also on Unlimited), not a
camera timestamp or wall clock. Default `None` starts timing at method entry.
Do not subtract queue age from the budget or use zero for an expired request.

For the thirteen parent names (`EAN_UPC`, `CODE_128`, `CODE_39`, `CODE_93`,
`ITF`, `QR_CODE`, `DATA_MATRIX`, `PDF417`, `AZTEC`, `MAXICODE`,
`GS1_DATABAR`, `DOTCODE`, `HAN_XIN`) and their child choices, see the
[format selection reference](barcode-formats.md#format-and-subtype-selection). Query the open owner
via `scanner.supported_symbologies`. Omission means all thirteen; an explicit
`SymbologySelection(())` searches none. For MicroPDF417 only, use
`SymbologySelection(("PDF417",), pdf417_subtypes=("MICROPDF417",))`:
`MICROPDF417` is a **child**, never a top-level selection. Disabled parents
retain but do not activate their child preferences; an enabled parent with
no children contributes no work. Ambiguous observed physical layouts are
not renamed to match a request.
`SymbologySelection` snapshots family and subtype settings. The default
selects every retail subtype with supplement policy `IGNORE` and every ITF
subtype without digit bounds. Unknown selections reject the call without closing
the scanner. Selection gates work, not merely returned results.
`DecodedBarcode.ean_upc_info` preserves subtype and exact nullable supplement.
The text appends verified digits without a delimiter, and corners enclose the pair.

Han Xin Code (`HAN_XIN`) has no subtype. `DecodedBarcode.han_xin_info`
contains exact message bytes, version, level, mask, changed codewords, GS1
framing, and ordered `(byte_offset, assignment)` ECI controls. Use `text_or_none`
to distinguish empty text from an unavailable strict text projection. If text
is unavailable, use the verified message bytes. This is an interoperability
profile, not full ISO/IEC 20830:2021 support. Find Regions returns geometry only.

The ITF family carries the physical `STANDARD`, `IATA_2_OF_5` or `ITF_14`
subtype in `DecodedBarcode.itf_info` alongside the unchanged digit text and
linear scanline evidence. The field is `None` for other families.
`ItfOptions` selects all three by default and accepts independent, inclusive
`min_length` and `max_length` bounds on complete decoded digits. Each bound
is `None` or a built-in integer from 0 through 2147483647; a finite maximum
must be at least the minimum. An omitted minimum means zero, an omitted
maximum means no limit, and an explicit maximum zero excludes ITF decodes.
Bounds affect neither other families nor Find Regions. Invalid options are
rejected even when ITF is not selected.

`DecodedBarcode.dotcode_info` is an immutable `DotCodeInfo` for DotCode and
`None` for other formats. Its counted `payload_bytes` are independent of the
result's optional strict text. Metadata preserves the mask, grid dimensions,
corrections, reader-programming/GS1 flags, macro digits, ordered ECI offsets
and append index/count; the scanner neither executes commands nor joins parts.

DataBar text contains the ordinary scanner message with literal GS bytes. The
frozen `data_bar_info` holds layout, linkage, primary length, optional secondary
offset and exact separate packet bytes. `LINKED_UNREAD` retains the verified
primary; it is not an upper decode or a scan stop reason.
Use `SymbologySelection(..., databar_read_linked_component=False)` to skip
linked payload decoding and return primary bytes and geometry with no secondary
offset or packets. The default is `True`. Neither choice changes Find Regions
or enables the DataBar family.

`DecodedBarcode.aztec_info` contains immutable exact payload bytes, text availability,
ordered ECI controls, layout/correction evidence, GS1, reader initialization and
optional structured-append metadata.
JSON retains the unsigned payload and append-ID byte lists independently of text.

`DecodedBarcode.maxicode_info` holds immutable exact bytes, text availability,
mode, correction counts, ordered ECI controls and the append part index/count.
Modes 2/3 return secondary-message bytes and separate postal, country and service
strings, preserving leading zeros and postcode spaces. Modes 4–6 have no carrier
fields; mode 6 is labeled as scanner-programming data, never executed. JSON uses
the common `text` field plus `maxicode_info` (null for other formats), with
payload bytes and `[offset, assignment]` pairs as lists.

Both result dataclasses carry immutable independent `ExecutionInfo`: `available_cpus`,
`participant_limit`, `pool_helpers`, `participants_used`, `peak_participants`.
`barry.results.result_to_dict` includes it as `execution`. Native results always
provide these facts; non-native developer result construction may leave it absent.
Retaining results across reuse/close does not retain native scratch.
`scanner.execution_info` queries actual initialized allocation/current metrics
without processing a warmup image.

```sh
python -m barry image.png --budget-ms 5000 --participants 2 --symbologies EAN_UPC QR_CODE --ean-upc-supplement READ_IF_FOUND
python -m barry image.png --symbologies ITF --itf-subtypes IATA_2_OF_5 --itf-min-length 5 --itf-max-length 5
python -m barry image.png --find-regions --symbologies  # explicit empty set
python -m barry image.png --symbologies QR_CODE --qr-subtypes MICRO_QR
python -m barry image.png --symbologies PDF417 --pdf417-subtypes MICROPDF417
python -m barry image.png --symbologies GS1_DATABAR --no-databar-read-linked-component
```

CLI defaults are Unlimited/all thirteen supported families/Auto (`min(2, available CPUs)`).
Use `--participants N` to explicitly request any count from 1 through
the actual available CPU count. CLI `--budget-ms 0` translates to Python `None`;
`--symbologies` without names requests none. A subtype flag without names
(for example `--qr-subtypes`) explicitly excludes that family's children;
omitting the flag enables all of them. For a Micro QR input, see the
[focused test controls](testing.md#focused-physical-family-controls).
A current installed CLI identifies its actual backend as `ctypes-abi16`,
`options_contract: 6`, with execution metadata.

## Frames, coordinates and two-stage decoding

The three raw calls accept immutable `bytes`, width, height and byte stride.
`GrayFrame.gray_args` supplies exactly that tuple. Width and height must each be
1–65535, with at most 100,000,000 pixels. An exact immutable `bytes` can be
used without a copy; `.tobytes()` and adapting other buffer exporters are not
zero-copy. For a 1-D unsigned-byte Y plane with unit element stride and row
padding, start a view at the ROI's top-left byte:

```python
from barry import GrayFrame

def crop_y(plane: memoryview, pitch: int, x: int, y: int,
           width: int, height: int) -> GrayFrame:
    # Caller already checked the rectangle against the parent's visible image.
    start = y * pitch + x
    span = (height - 1) * pitch + width
    return GrayFrame.from_buffer(plane[start:start + span],
                                 width=width, height=height, stride=pitch)
```

The last row needs no trailing padding. The snapshot owns the checked span;
use `(x, y)` to translate a submitted-frame corner back to the parent, **not**
`start`. Apply display orientation/mirroring separately. Keep the producer
stable while snapshotting, even if the view is marked readonly: another alias
may be able to write the backing store.

For a 2-D NumPy `uint8` image, `GrayFrame.from_buffer(gray, width=w, height=h)`
packs the visible `(h, w)` pixels in logical row order, including positive-stride
slices. Omit `stride` here; the resulting pitch is `w`. For OpenCV BGR first use
`gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY); h, w = gray.shape`. Neither
dependency is required by Barry. Reject wrong format (anything but unsigned
`B`), channel count, mismatched extents, negative/broadcast strides or indirect
buffers; do not cast a color or multibyte buffer to `B` to bypass validation.
For files, `with load_gray(path) as image: frame = frame_from_pillow(image)`
uses the `barry.images` helpers. `load_gray` checks dimensions at the header,
applies EXIF orientation to the first page/frame, composites transparency
over white, converts to Pillow `L` and closes the file. Coordinates refer to
that normalized image. `frame_from_pillow` takes normalized `L` only;
arbitrary color conversions belong to the caller. File support depends on
the installed Pillow codecs; a codec failure is an opening error.

```python
from barry import GrayFrame, Region
from barry.native import NativeScanner

def two_stage(scanner: NativeScanner, frame: GrayFrame) -> None:
    found = scanner.find_regions_gray(*frame.gray_args, budget_ms=100)
    decoded = scanner.decode_regions_gray(*frame.gray_args, found.regions, budget_ms=100)
    for record in decoded.barcodes:
        print(record.corners, repr(record.text_or_none))  # the record's own geometry
    print("find:", found.stop_reason, "decode:", decoded.stop_reason, decoded.localization_ms)

# For an external detector, use Region.from_quad, not dummy integer bounds:
roi = Region.from_quad((-2, 1, 9, 0, 10, 8, 0, 9), width=12, height=12)
box = Region.from_rect(0, 0, 10, 9, width=12, height=12)
```

Find returns candidates, not payloads. Decode a list/tuple of at most 128
regions on the **same immutable frame** and coordinate system, not a later
preview. The calls have two independent budgets and two completeness outcomes;
supplied `localization_ms` is zero. Unread proposals may produce no record;
never `zip` the two collections. Quads need four finite perimeter vertices in
either winding, strictly convex with area greater than 1e-9. Both factories
derive clipped half-open floor/ceil bounds, retaining canonical **unclipped**
corners. They reject empty drawable intersections. Rectangles must have
increasing, exclusive right/bottom edges. Raw supplied decode uses corners,
not decorative bounds.

## Decide what a result means

| Committed records | Complete | Incomplete (`deadline`, `region_limit` or `work_limit`) |
| --- | --- | --- |
| None | Configured passes finished without a read. Not proof of absence. | Inconclusive; report the stop reason, not “no barcode”. |
| One or more | Consume every record and its measured geometry. | Consume every committed record **and** mark the result partial. |

`record.text_or_none` distinguishes unavailable (`None`) from available empty
(`""`) and nonempty text. Use `is None`, not truthiness. For Data Matrix, PDF417,
Aztec, MaxiCode, DotCode and Han Xin, `record.payload_bytes_or_none` carries counted bytes
independently: `b""` is available empty; `b"\x00\xff"` is two bytes even if text
is unavailable. QR text cannot reconstruct original QR segment bytes. Preserve
leading zeros, literal GS (`"\x1d"`) in stored text, and separate DataBar packets
in `data_bar_info.extra_packets`. Never concatenate packets or execute
scanner-programming payloads. `barry.results.result_to_dict` preserves JSON
fields, including byte lists such as `[0, 255]`; substitute `<GS>` or show
hex **only for display**.

### Handle failure separately from completion

Catch the classes from `barry.errors`; use `error.code` and `error.operation`
(optionally `field`/`expected`), not substrings of exception messages:

| Category | Application action |
| --- | --- |
| `RequestError` (`ValueError`), `RequestTypeError` (`TypeError`): `invalid_field`, `invalid_argument`, `unsupported_selection` | Fix the input/selection. The owner is reusable. |
| `BackendError`: `unsupported_platform`, `not_found`, `load_failed`, `missing_export`, `abi_mismatch`, `options_mismatch`, `capability_mismatch`, `initialization_failed` | Check process architecture, selected path, expected/observed contract and worker resources. Repair the deployment before opening again. |
| `OwnerError`: `closed` or `invalidated` | Stop submitting. Only open a fresh owner for new work after resolving the cause; do not replay. |
| `BackendResponseError`: `invalid_response` | Treat malformed output as a backend fault. Stop, dispose and investigate the library; do not resize and retry. |

File/codec failures occur before scanning. A normal deadline or region limit
raises none of these errors.

## Live frames and ownership

For an asyncio application see the [live and batch examples](../examples/python/README.md).
Keep each result with the exact immutable frame submitted for analysis,
not the latest preview.
Their dedicated non-daemon thread constructs, scans and closes one `NativeScanner`.
Frame ID and generation bind results to the submitted frame and settings; a reset
invalidates even an equal settings value. An ordinary `asyncio.to_thread` per
scan does not establish ownership, and cancellation of a future cannot interrupt
a native call. Use bounded preview replacement for a display, demand-driven
batch admission when every job matters, and stop/drain/join before exit.
