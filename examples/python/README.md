# Python: scan a file or a stream of owned frames

Barry's example code is [MIT-licensed](../../LICENSE). The platform wheels
retain separate licenses and notices for bundled components.

[Barry on GitHub](https://github.com/S1artie/barry)

## Start with the local platform wheel

Use the `barry-scanner` wheel (import name `barry`) for your 64-bit Python 3.12+
process, not just the CPU in your machine. It includes the matching native
library and notices. Use macOS 11+, Windows 10+ with UCRT, or Linux glibc 2.17+
(not musl). No checkout, Pillow, ML runtime or editable install is needed to run
the raw-frame example.

Set `WHEELS` to the extracted Python SDK's `python/` directory (one release)
and `SAMPLES` to this sample script directory, both absolute paths. From a
fresh directory:

```sh
unset PYTHONPATH BARRY_NATIVE_LIBRARY
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --only-binary=:all: --no-deps --find-links "$WHEELS" barry-scanner
barry-backend-info
python "$SAMPLES/scan_gray.py" "$WHEELS/../examples/barry.gray"
python "$SAMPLES/live_frames.py" --mode batch
```

[scan_gray.py](scan_gray.py) checks for one Code 39 `BARRY` read only after
scanning the supplied grayscale bytes (405 × 100, stride 405). For the
SDK alone, use the copy under its `examples/` directory; the stream and
file scripts here are also included in the developer sdist.

`--library` on `live_frames.py`, like `NativeScanner(path=...)`, overrides the
environment. An invalid explicit selection fails, without trying another
library or loading a camera. The backend diagnostic checks the absolute path,
process key, ABI 16, options 6 and mask `0xfee70`, without allocating a scanner.
The [format selection reference](../../docs/barcode-formats.md#format-and-subtype-selection) lists all thirteen supported families and their subtype choices.
MicroPDF417 is a `PDF417` subtype, not another family.

## Asyncio: preview differs from batch

[live_frames.py](live_frames.py) opens one scanner on a dedicated non-daemon
thread. `open_stream()` yields only after initialization; only the owner thread
calls/queries/frees the scanner. Each admitted job carries immutable pixels,
frame ID, settings generation and its application submission `perf_counter()`
sample, even with `budget_ms=None`. `submitted_at` charges queueing without
restarting the budget at native entry.

* `--mode preview` offers three frames. At most one call is dispatched and one
  **latest pending** preview waits. Superseded pending frames are not scanned.
  One newest completed delivery is retained; a slow display does not build a
  result or event-loop callback backlog. Paint `delivery.request.frame`, not
  a newer live preview. A capture producer should also bound conversion **before**
  snapshotting camera pixels; handing off a `GrayFrame` cannot undo that cost.
* `--mode batch` scans two frames and prints two independent JSON results, one
  per line. `scan_batch` pulls the next input only after the consumer requests
  the next output. Backpressure rather than replacement is the right policy
  when every input matters. If breaking early use `contextlib.aclosing` on
  the async iterator so the native owner closes at a known point.
* `reset(settings)` retires completed, pending and still-running deliveries,
  even if the new settings compare equal. It does not interrupt the native
  call. `stop()` immediately closes admission and wakes the receiver; exit
  the async context to drain the active call, close on its owner and join.
  Don't start a thread per frame or pass a shared scanner to `asyncio.to_thread`.

The sample prints the full result, not only a successful string. With no
records, `complete=True` means no read in the configured passes;
`complete=False` is inconclusive. With records, consume every one even if
partial, and report `stop_reason` separately. Neither empty case proves
absence. Use `text_or_none` (`None` is not `""`) and `payload_bytes_or_none`
(`None` is not `b""`); a binary `00 ff` is two counted bytes. Never synthesize
original QR bytes, join DataBar extra packets or replace a stored literal GS
with display text. The [Python guide](../../docs/python-desktop.md) has worked
ROI/NumPy and two-budget same-frame quad recipes, a typed failure/recovery
table and an installed typing client.

## Scan one PNG or JPEG

The file examples use Pillow (the `images` extra). Install only the codec
with `python -m pip install --only-binary=:all: Pillow==13.0.0` on a connected
host, or use the [wheel hash lock](pillow.txt) as follows. Prepare on an
authorized host matching the destination interpreter, OS and architecture,
then transfer the fresh `wheelhouse` and install against the original lock.
See the [Python guide](../../docs/python-desktop.md#optional-codecs-and-installed-typing)
for supported interpreter tags, PowerShell and optional typing tools.

```sh
# Connected preparation:
python -m pip download --only-binary=:all: --require-hashes -r "$SAMPLES/pillow.txt" --dest wheelhouse
# Offline:
python -m pip install --no-index --only-binary=:all: --require-hashes --force-reinstall --find-links wheelhouse -r "$SAMPLES/pillow.txt"
barry "$WHEELS/../examples/barry.png" > scan.json
python -m json.tool scan.json
python "$SAMPLES/scan_image.py" /absolute/image.jpg
python "$SAMPLES/scan_files.py" --family PDF417 --budget-ms 500 /absolute/image.jpg /absolute/micro.png
barry /absolute/micro.png --symbologies PDF417 --pdf417-subtypes MICROPDF417
```

[scan_files.py](scan_files.py) is also supplied in both SDKs. Give it one or
more paths. It emits one JSON line per file, reusing one scanner. Omit
`--family` for all formats or repeat it for a subset. Its 1000 ms default
budget starts before loading each file; 0 means unlimited. Use `index` and
`path` to associate results with the analyzed frame. The CLI writes one
ASCII-escaped JSON document, so even legacy redirected output round-trips
Unicode and embedded NULs. Parse it as JSON and check the command status.

In Python, that child-only request is
`SymbologySelection(("PDF417",), pdf417_subtypes=("MICROPDF417",))`.
Omission selects all supported work; `SymbologySelection(())` selects none.
An enabled parent with no selected children contributes no work; child
preferences don't enable a disabled parent.

The standalone file sample accepts one PNG/JPEG path, normalizes first-frame
EXIF orientation and alpha over white with `barry.images.load_gray`, then scans once.
The output JSON contains normalized dimensions and every result, payload,
metadata and execution field. Binary bytes are unsigned integer lists; absent
metadata and unavailable text remain distinct. Coordinates belong to that
normalized frame. Codec color management is not cross-language bit parity.

## Develop from a source checkout instead

Use native macOS arm64 or glibc Linux x86_64/arm64. Windows and Intel macOS
users should install platform wheels, not attempt a producer build. From the
public project or extracted sdist root, first provision the optional codec and
host toolchain with authorized network access:

```sh
unset PYTHONPATH BARRY_NATIVE_LIBRARY BARRY_NATIVE_RELEASE
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[images]'
.venv/bin/python tools/provision_native.py --scope rust-host-only
# Offline from here
.venv/bin/python tools/build.py --target rust --rust-host-only
.venv/bin/barry-backend-info
.venv/bin/python examples/python/scan_image.py '/absolute/image with spaces.png'
```

The editable installation makes `barry` available from `src/python/src/barry`
without setting `PYTHONPATH`.
With Pillow and packaging tools already provisioned, the equivalent explicit
offline setup is
`.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e '.[images]'`.

Only the host `rust` product is needed. A plain source install or a pure
setuptools wheel alone has no native library. To produce six platform-specific
wheel layouts instead, use the separate `--scope python` and `--target python`
[source recipe](../../src/python/README.md#build-from-source). See
[native build prerequisites](../../docs/native-build.md). Installed Barry can be
used from another working directory; pass the script's absolute path. Library
selection uses the normal installed lookup or an explicit environment setting:

```sh
BARRY_NATIVE_LIBRARY=/absolute/libbarry.dylib /absolute/project/.venv/bin/python /absolute/examples/python/scan_image.py /absolute/image.jpg
```

On Linux select `libbarry.so` (Windows: a compatible `barry.dll`). No Python
recognition implementation, ML runtime or SDK is used. Native library errors
are actionable; there is no fallback or implicit build/download. Missing/extra
arguments return2 with stderr usage; file/codec/native errors return1; complete
or partial results, including zero records, return0 and report their real stop
reason. Limits are 65535 per axis and 100000000 pixels. Scans use Unlimited,
default32, all supported formats and automatic caller-inclusive execution.

For an explicit ITF request, the installed CLI can select physical subtypes and
independent inclusive decode bounds:

```sh
.venv/bin/python -m barry image.png --symbologies ITF --itf-subtypes IATA_2_OF_5 --itf-min-length 5 --itf-max-length 5
```

An IATA result for `00123` retains those exact digits as `text` and reports
`"symbology": "ITF"` and `"itf_info": {"subtype": "IATA_2_OF_5"}`.
Omit a bound for no restriction at that end; `--itf-max-length 0` deliberately
excludes all ITF decodes, without filtering any other family or region geometry.

Barry's checked 100M-pixel limit applies even when Pillow's soft warning starts
lower. The example retains Pillow's hard decompression-bomb error and validates
dimensions before raster allocation; it does not change global Pillow settings.

## Check the installed live example

Use a **fresh** wheel-only venv as above. From the public root copy just this
standalone script and its native regression module into an external directory
(`RUN`). Set `PY` to that venv's absolute Python path:

```sh
mkdir -p "$RUN/examples/python" "$RUN/tests"
cp examples/python/live_frames.py "$RUN/examples/python/"
cp tests/test_python_live_frames.py "$RUN/tests/"
(cd "$RUN" && unset PYTHONPATH MYPYPATH BARRY_NATIVE_LIBRARY && \
  BARRY_TEST_BACKEND=rust "$PY" -I -m unittest \
    discover -v -s tests -p test_python_live_frames.py)
```

The event-gated tests exercise real calls, including queue expiration, reset
to equal settings and stop while a call is admitted. The CLI check copies the
script by itself and runs both batch and preview. These are controlled
grayscale inputs, not a physical camera or performance qualification.
