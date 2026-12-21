# Python: install Barry and scan a frame

Barry's source code and binaries are [MIT-licensed](../LICENSE). Platform wheels
ship the grant in their licenses directory with separate third-party notices.

Install [Barry on PyPI](https://pypi.org/project/barry-scanner/) or use a local
wheel. The `barry-scanner` wheel (import `barry`) carries the matching native
library and notices for your 64-bit Python 3.12+ process. Linux wheels need
glibc 2.17+ (not musl/Alpine).

## Install from PyPI

In your application's virtual environment:

```sh
python -m pip install --only-binary=:all: "barry-scanner==1.0.0"
```

Pip selects a compatible wheel for the Python process. Import the scanner from
`barry.native`; see [Scan one frame](#scan-one-frame) for a complete grayscale
example. Qt and Pillow are not needed for raw frames.

## Install a local wheel

Set `WHEEL` to the absolute path of that wheel for a local offline install.
No checkout, Qt, Pillow, NumPy, ML runtime or SDK is needed:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps "$WHEEL"
barry-backend-info
```

## Scan one frame

Run `barry-backend-info` to check the native library selected by either install.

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

Use the `images` extra for the file CLI and Pillow adapter. The shipped `py.typed`
marker and inline annotations are part of the base wheel; the `typecheck` extra
adds a development-time checker, **not** a scanner runtime dependency. A
`NativeScanner` subclass retains its type inside `with`. Subtype names such as
`Pdf417Subtype` and stop reasons such as `StopReason` are public `Literal`
types; selections also accept dynamically supplied name iterables and validate
and snapshot them. See the [installed typing client](../tests/fixtures/detached/python/consumer_types.py)
for checked nullable payloads, region containers and deliberate negative calls.

Provision optional wheels **separately** on an authorized networked machine
with the target Python version, OS and architecture. Use your reviewed, fully
pinned and SHA256-locked requirements (`LOCK`) for compatible Pillow,
`mypy==1.19.1` and **all** their transitive dependencies. For example:

```sh
python -m pip download --require-hashes --only-binary=:all: -r "$LOCK" --dest "$WHEELHOUSE"
```

Transfer that checked wheelhouse to the offline host. Only there, in the
already installed venv, run:

```sh
python -m pip install --no-index --only-binary=:all: --find-links "$WHEELHOUSE" "$WHEEL[images,typecheck]"
barry image.png --symbologies PDF417 --pdf417-subtypes MICROPDF417
# In a detached directory containing the client; no PYTHONPATH or MYPYPATH.
python -m mypy --strict --warn-unused-ignores --python-version 3.12 consumer_types.py
```

A missing compatible wheel is a provisioning error. Do not fetch a substitute
during an offline verification run. The [detached checks](testing.md) include
artifact membership, diagnosis, a raw padded frame and the installed file CLI.

### Editable development and the optional Qt desktop

Only when developing in the public project, provision the
[native prerequisites](native-build.md) and install the separate app if wanted:

```sh
.venv/bin/python -m pip install -e '.[dev]' -e ./apps/barry-python-gui
.venv/bin/python tools/provision_native.py --scope rust-host-only
.venv/bin/python tools/build.py --target rust --rust-host-only
.venv/bin/python -m barry_gui path/to/image-or-folder
```

For already provisioned dependencies and packaging tools, explicitly refresh both
editable distributions offline with
`.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e . -e ./apps/barry-python-gui`.
Normal installed use installs `barry-scanner` and `barry-python-gui` together; the
library wheel alone provides no GUI package or command. The app's own metadata,
source and local MIT license are under `apps/barry-python-gui`; see its
[independent build instructions](../apps/barry-python-gui/README.md).
Neither source use nor installed use needs runtime `PYTHONPATH` injection.

`barry` records, references and base imports do not import Qt, Torch or an SDK.
The desktop uses only `barry.native.NativeScanner`; there is no Python decoder,
backend selector, external-reader fallback or automatic native download.

## Library selection and packaging

`NativeScanner(path, max_participants=0)` accepts an explicit library and an
immutable caller-inclusive execution limit. Zero (Auto, the default) conservatively
chooses `min(2, available CPUs)`; explicit positive limits through the actual available
CPU count are honored without silent reduction. Larger limits are opt-in, not a
speedup guarantee. Owners share the persistent process pool,
not a new machine-wide pool per scanner. `path=` takes precedence over
`BARRY_NATIVE_LIBRARY`; either explicit selection, if invalid, fails without
falling back. Absent both, discovery uses the process OS and architecture. It
checks the matching library in the wheel first, then packaged `barry_gui`/app
resources and project-local native/host release paths. ABI **16** is probed before binding changed exports;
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
to distinguish empty text from an unavailable strict text projection; the app
shows verified bytes in hex if text is unavailable. This is an interoperability
profile, not full ISO/IEC 20830:2021 support. Find Regions shows geometry only.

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
or enables the DataBar family. Qt's **Read linked component** control submits
the same per-call preference.

`DecodedBarcode.aztec_info` contains immutable exact payload bytes, text availability,
ordered ECI controls, layout/correction evidence, GS1, reader initialization and
optional structured-append metadata. Qt shows explicit hex when text is unavailable;
JSON retains the unsigned payload and append-ID byte lists independently of text.

`DecodedBarcode.maxicode_info` holds immutable exact bytes, text availability,
mode, correction counts, ordered ECI controls and the append part index/count.
Modes 2/3 return secondary-message bytes and separate postal, country and service
strings, preserving leading zeros and postcode spaces. Modes 4–6 have no carrier
fields; mode 6 is labeled as scanner-programming data, never executed. JSON uses
the common `text` field plus `maxicode_info` (null for other formats), with
payload bytes and `[offset, assignment]` pairs as lists. Qt shows text when
available and counted hex otherwise.

Both result dataclasses carry immutable independent `ExecutionInfo`: `available_cpus`,
`participant_limit`, `pool_helpers`, `participants_used`, `peak_participants`.
`barry.results.result_to_dict` includes it as `execution`. Native results always
provide these facts; non-native developer result construction may leave it absent.
Retaining results across reuse/close does not retain native scratch.
`scanner.execution_info` queries actual initialized allocation/current metrics
without processing an image; desktop readiness uses that query, never a warmup.

```sh
python -m barry image.png --budget-ms 5000 --participants 2 --symbologies EAN_UPC QR_CODE --ean-upc-supplement READ_IF_FOUND
python -m barry image.png --symbologies ITF --itf-subtypes IATA_2_OF_5 --itf-min-length 5 --itf-max-length 5
python -m barry image.png --find-regions --symbologies  # explicit empty set
python -m barry image.png --symbologies QR_CODE --qr-subtypes MICRO_QR
python -m barry image.png --symbologies PDF417 --pdf417-subtypes MICROPDF417
python -m barry image.png --symbologies GS1_DATABAR --no-databar-read-linked-component
python -m barry_gui image-or-folder --participants 2
```

CLI defaults are Unlimited/all thirteen supported families/Auto (`min(2, available CPUs)`).
Both CLIs accept `--participants N` to explicitly request any count from 1 through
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
normalizes the first page/frame and closes the file. `frame_from_pillow` takes
normalized `L` only; arbitrary color conversions belong to the caller.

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
Aztec, MaxiCode and DotCode, `record.payload_bytes_or_none` carries counted bytes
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

## Packaging the Qt application

The desktop build requires only the host native library plus explicitly
provisioned Python/Qt/PyInstaller prerequisites:

```sh
BARRY_NATIVE_RELEASE="$PWD/dist/native" .venv/bin/python tools/build.py --target desktop
open dist/desktop/barry-python-gui.app
```

The build authenticates a supplied native release or builds the host C library;
neither an eight-library JNI matrix nor Java, Android or iOS is a desktop prerequisite.
macOS produces `dist/desktop/barry-python-gui.app`; Linux produces the
`dist/desktop/barry-python-gui` onedir bundle (launch
`dist/desktop/barry-python-gui/barry-python-gui`) and its archive. Both carry
Python/Qt, the selected native library and runtime notices without relying on
a checkout, developer venv or working directory. macOS also carries
`NSCameraUsageDescription`. Release signing, hardened-runtime entitlements
and notarization remain the distributor's responsibility. Do not grant camera
permission to a launcher with missing usage metadata: the controller refuses
that macOS configuration before requesting access.

## Images and explicit operations

Use **Scanner** to open and analyze sources and **Results** to inspect the
current result; no scan history is stored. The header shows the packaged Barry
library version when available.

Open an image or folder, drop local files/folders, or use Cmd/Ctrl+O. Folder files
are sorted case-insensitively with stable filename ties. Previous/Next and
Alt+Left/Alt+Right navigate without inference. Detect decodes the selected native
linear and matrix formats, including MaxiCode; Find Regions returns geometry only. Each has its
own duration control: **0 means Unlimited**, translated to Python `None`. The Qt
widget accepts signed-int milliseconds through 2147483647, not a library ceiling.
The Formats menu independently enables canonical formats (all checked initially;
uncheck all for validation/no search). The shared region cap is 1–128, default 32.
ITF options expose Standard ITF, IATA 2 of 5 and ITF-14 independently. Disabling
ITF keeps its subtype choices and digit bounds. Leave a bound blank to omit it;
zero is numeric, not blank. Invalid bounds prevent submission and retire any
old analysis, including in-flight results.
Settings changes clear prior output and require an explicit operation.
Escape/Cancel invalidates delivery, not an already-running native call.

Still images use `barry.images.load_gray`: first image/page, EXIF/XMP orientation,
alpha over white, then the established Pillow L conversion. Opening, normalization,
reference reading and report I/O are outside native operation timing and off the
UI thread. Supported extensions are JPEG, PNG, BMP, TIFF, WebP, GIF, PBM/PGM/PPM,
ICO and AVIF. Install a Pillow build with these codecs; an unavailable codec gives
an explicit opening error. HEIC is not an additional supported desktop format.
The migrated normalization tests recreate the retained 127 golden controls in a
temporary directory, preserve source/pixel identities and retain the two small
AVIF/XMP regression fixtures. They do not use Qt's grayscale conversion as an oracle.

The source/latest-preview and exact-analyzed-frame surfaces are independent.
Native overlays belong only to the latter, even while the camera preview advances.
Choose **Bounds** for native bounding rectangles (including Find Regions results)
or **Decodes** for decoded polygons only. Click the selected button again to
hide all barcode graphics and labels. The **References (incomplete)** checkbox
adds dashed amber reference bounds only in Bounds mode; it does not change the
reference table.
Drag to pan; wheel or +/− to zoom; Fit and 100% affect both surfaces independently
of source pixels. The Scanner panel shows symbology and text only, distinguishing
an empty payload from unavailable text. Results has no images: use it for the
selectable decoded output, binary hex, result and reference tables, full metadata,
API and worker timing, and participant allocation. Byte-only payloads are not
turned into invented text.

## References and report subsets

Adjacent `<image-stem>.json` arrays may contain mixed SDK/manual display records.
`source` is informational, not a provider registry or trust credential; unknown
sources/types remain unknown. Explicit `reference_geometry` overrides and original
pixels are mapped through EXIF orientation. Hashless manual geometry remains an
unverified visual claim, not a calibrated SDK reference. Qualified SDK loading
still requires its independent identity/payload/geometry checks, including
full-body extent and complete variant metadata for PDF417 and MicroPDF417.
Load references also accepts a schema-v1 calibrated EAN-13 export, selected by exact
source/normalized hashes and dimensions rather than filenames. Invalid, empty,
missing or mismatched annotations clear old rows/geometry. References never become
scanner input or proof of barcode absence; opening them runs neither SDK nor inference.

The standalone application offers **All** browsing without a provider.
Successful/Failed are unavailable until an embedding caller explicitly supplies
`BarryWindow(report_provider=...)`.
That callable receives `(images_root: Path, native_path: Path)` and returns the
presentation records `barry_gui.reporting.CatalogStatus`/`FullRunResults`.

The provider owns explicit evidence/source roots and its authentication policy:
only complete, current, correctly authenticated full-corpus metadata can enable
subsets. Missing, stale or ineligible evidence must return a fresh empty status,
not reused outcomes. Work runs on the replaceable metadata worker, never the Qt
or native-owner thread; source/refresh/camera/close generations discard stale
deliveries. An empty subset clears source, analyzed frame, results and references.
Provider status grants no authority to execute report-supplied paths.

“No current full-test report — All images remain available” is a display status
only. Opening images and refreshing outcomes do not start a scan or a quality
campaign.

## Camera and ownership

QtMultimedia enumerates stable native device IDs, not transient list indexes.
Select a device and Start; permission denial, disconnection and capture/format
failure preserve still-image access and explain remediation. Start streams the
selected operation. Detect/Find Regions changes it; Cancel stops inference while
preview may continue. Freeze retires queued capture/conversion and analyzes the
last displayed immutable frame once. Resume retires old replies and restarts live
analysis. Stop/device changes invalidate capture and permission generations, so
old callbacks cannot restart a stopped camera.
Switching to Results retains the accepted result and exact analyzed frame but
retires pending or in-flight analysis. Returning to Scanner resumes previously
active live analysis on the next camera frame, or re-submits a still or frozen
operation only if its result was still outstanding. It does not undo Cancel.

RGB camera ingress uses `(19595R + 38470G + 7471B + 32768) >> 16`, explicit stride,
clockwise 0/90/180/270 rotation followed by horizontal mirroring. Conversion runs
on a bounded background owner, not the Qt event loop. Controlled-ingress tests
are not physical-camera or permission-prompt qualification.

One persistent native owner constructs, calls and closes the scanner. There is
one active call and one replaceable latest pending frame; source/session/settings/
operation/frame identities, including the copied format set and full budget,
gate results. Accepted worker submissions keep their invocation clock through
queueing and independent-result copying, even if expired before admission. Opening starts
no inference. Cancellation never frees an active ctypes
handle on the UI thread. Closing disables controls and asynchronously waits for
native, camera-conversion and metadata owners to drain before destroying Qt.

For an asyncio application see the [Qt-free live and batch examples](../examples/python/README.md).
Their dedicated non-daemon thread constructs, scans and closes one `NativeScanner`.
Frame ID and generation bind results to the submitted frame and settings; a reset
invalidates even an equal settings value. An ordinary `asyncio.to_thread` per
scan does not establish ownership, and cancellation of a future cannot interrupt
a native call. Use bounded preview replacement for a display, demand-driven
batch admission when every job matters, and stop/drain/join before exit.

## Integration checks

The following are intended integration commands, not claims of execution:

```sh
PYTHONPATH="$PWD/tools:$PWD/tests:$PWD/apps/barry-python-gui/src" \
  .venv/bin/python -m unittest discover -s tests -p 'test_python_desktop*.py'
.venv/bin/python -m barry_gui path/to/existing/image.png
```

Exercise the shown installed and packaged applications: explicit Detect/Find
Regions, finite/unlimited reuse, source/settings/cancel/close, references, empty
filters, pan/zoom and controlled exact-frame camera ingress. Physical-device,
permission, signing and foreign-platform acceptance must be recorded separately.
