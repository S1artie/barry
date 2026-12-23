# Barry Barcode Scanner for Python

Barry locates and decodes multiple barcodes in grayscale images. The
`barry-scanner` package (import `barry`) provides a typed API and CLI.
**Only the platform wheels bundle the native scanner.** An ordinary pip
install from the source distribution (sdist) or a local directory installs
bindings, not a working scanner. See [Build from source](#build-from-source).

[Python guide](https://github.com/S1artie/barry/blob/main/docs/python-desktop.md) ·
[Python examples](https://github.com/S1artie/barry/tree/main/examples/python) ·
[Source on GitHub](https://github.com/S1artie/barry)

## Install a runtime wheel

Set `WHEELS` to the directory containing **only this release's** six platform
wheels (`python/` in the extracted Python SDK). In a fresh virtual environment
with `PYTHONPATH` and `BARRY_NATIVE_LIBRARY` unset:

```sh
python -m pip install --no-index --only-binary=:all: --no-deps --find-links "$WHEELS" barry-scanner
barry-backend-info
```

Wheels support 64-bit Python 3.12+ on macOS 11+, Linux with glibc 2.17+
(not Alpine/musl), and Windows 10+ with UCRT, on x86-64 and ARM64. Pip selects a wheel for
the Python process, which may have a different architecture from the machine.
The wheel bundles the native library; scanning raw frames needs no compiler,
image codec or machine-learning runtime. `barry-backend-info` reports
which library the package will load. Verify its absolute path is under
`barry/_native/<platform_key>/` in the venv. If no wheel matches, check the
interpreter and platform tags; do not install the sdist as a fallback. Only
use a registry if the exact wanted version and target are available there.

## Scan an image file

After installing a runtime, install **only Pillow** for the `images` extra.
The optional file tools below are separate from raw scanning. With network
access authorized, the straightforward setup is:

```sh
python -m pip install --only-binary=:all: Pillow==13.0.0
```

For a reproducible offline install instead, use `examples/python/pillow.txt`
in the extracted standalone sdist (or `examples/pillow.txt` in either SDK).
Run the download with the destination Python version, OS and architecture on
an authorized connected machine, into an empty wheelhouse. Transfer only the
wheelhouse. Use the original verified requirements file again at installation.

```sh
# At the sdist root, before disconnecting:
.venv/bin/python -m pip download --only-binary=:all: --require-hashes -r examples/python/pillow.txt --dest .venv/wheelhouse
# Offline, after either source build below. For route B set PY=../wheel-test/bin/python instead.
PY=.venv/bin/python
"$PY" -m pip install --no-index --only-binary=:all: --require-hashes --force-reinstall --find-links .venv/wheelhouse -r examples/python/pillow.txt
"$PY" -m barry .venv/barry.png > .venv/scan.json
"$PY" -m json.tool .venv/scan.json
"$PY" examples/python/scan_files.py .venv/barry.png "my photo.jpg"
"$PY" examples/python/scan_files.py --budget-ms 500 --family QR_CODE --family CODE_39 "my photo.jpg"
```

For Windows PowerShell use the **runtime SDK**, not a source build, with the
wheel installed in `.venv` at that SDK root:

```powershell
$Py = '.\.venv\Scripts\python.exe'
# Online preparation:
& $Py -m pip download --only-binary=:all: --require-hashes -r examples/pillow.txt --dest wheelhouse
# Offline:
& $Py -m pip install --no-index --only-binary=:all: --require-hashes --force-reinstall --find-links wheelhouse -r examples/pillow.txt
& $Py -m barry examples/barry.png | ConvertFrom-Json
& $Py examples/scan_files.py examples/barry.png 'my photo.jpg'
```

Stop on any error (`$LASTEXITCODE` in PowerShell). The lock covers 64-bit
CPython 3.12–3.15 (including 3.14t/3.15t) on macOS, Windows and glibc 2.27+
Linux. Missing or incompatible wheel or wrong hash? Re-prepare for that
interpreter, without bypassing hashes, or stay on raw input. Pillow is not
bundled. It has no required transitive dependencies at this pin.

The CLI writes one ASCII-escaped JSON document to stdout. Parse it as JSON,
not literal escape sequences, to recover Unicode and NULs on legacy Windows
pipes. Check `complete` and `stop_reason`; exit 0 includes empty and partial
results, 1 indicates an input, setup or output failure and 2 a usage error.
The supplied PNG should read `CODE_39` with text `BARRY`.

`scan_files.py` reuses one scanner and prints one JSON line per file. Omit
`--family` for all families. Its 1000 ms default includes file loading; set
`--budget-ms 0` for unlimited. `barry.images.load_gray` orients the first
frame using EXIF and composites alpha over white; `frame_from_pillow` takes
a snapshot of an already normalized `L` image. Use only that frame for the
unclipped corners and clipped, right/bottom-exclusive bounds. Keep each
record's nullable `text` and `payload_bytes` independently.

## Scan a grayscale frame

```python
from barry import GrayFrame
from barry.native import NativeScanner

# Replace this blank frame with your own 8-bit grayscale pixels.
frame = GrayFrame.packed(b"\xff" * 16, width=4, height=4)
with NativeScanner() as scanner:
    result = scanner.scan_gray(*frame.gray_args)

for barcode in result.barcodes:
    print(barcode.symbology, barcode.text_or_none, barcode.payload_bytes_or_none)
print("complete:", result.complete, "stop:", result.stop_reason)
```

Reuse one scanner for successive frames on the same thread. Results remain
valid after the next scan or after closing the scanner. Keep decoded records
from partial results, and check `complete` and `stop_reason` separately. An
empty result does not prove that the image contains no barcode. Preserve exact
payload bytes when provided; `None` means unavailable, not an empty payload.

Use `find_regions_gray` for geometry without decoding, or `decode_regions_gray`
when you already have regions in the same frame's coordinates. The
[Python guide](https://github.com/S1artie/barry/blob/main/docs/python-desktop.md#frames-coordinates-and-two-stage-decoding)
shows how to pass padded buffers, NumPy images, or region coordinates.

## Build from source

Use native macOS arm64 (not Rosetta) or glibc Linux x86_64 or arm64 on a
case-sensitive filesystem. Windows and Intel macOS are **consumers only**;
use the runtime wheel there. Install Python 3.12+ with venv and pip, `tar`,
and C11/C++17 host compilers. No Pillow, JDK or mobile SDK is required.

Set `VERSION` to the library version from the package metadata (without a
snapshot suffix). If starting with the `python-source` SDK, set `ARCHIVE` to
the verified outer `.tar.zst` and use `zstd` to unpack in a fresh directory:

```sh
zstd -dc "$ARCHIVE" | tar -xf -
cd "barry-python-source-$VERSION"
```

Set `SDIST` to `python/barry_scanner-$VERSION.tar.gz` there, or to your
standalone `.tar.gz` if skipping the outer layer. From a fresh destination:

```sh
tar -xzf "$SDIST"
cd "barry_scanner-$VERSION"
unset PYTHONPATH BARRY_NATIVE_LIBRARY BARRY_NATIVE_RELEASE
python3 -m venv .venv
(cd tools && ../.venv/bin/python -c 'from pathlib import Path; from sdk_fixture import files; data=files(); [Path("../.venv", name).write_bytes(data["examples/"+name]) for name in ("barry.gray", "barry.png")]')
```

The last command makes the raw and PNG examples without Flutter or codecs.
For optional file scans, [prepare Pillow](#scan-an-image-file) before going
offline; no codec is needed to build or run the raw checks.
Choose **one** route below. Each `provision_native.py --scope` is explicit
acquisition: run it with authorization **before** going offline. It prepares
Rust, Cargo dependencies, target standard libraries, Zig and cargo-zigbuild.
With these inputs already installed, append `--record` to authenticate the
scope without acquisition. Keep the same paths and caches. See
`docs/native-build.md` inside the sdist for exact pins and prerequisites.

Fresh Linux tool extraction needs libc `renameat2` (normally glibc 2.28+
or a backport) and kernel and cache filesystem support for `RENAME_NOREPLACE`.
Use a compatible producer or authenticate preinstalled tools; never replace a
conflicting installation. This does not change Barry's glibc 2.17 runtime floor.

### A. Editable bindings and host-only native build

Provide a verified local `WHEELHOUSE` with setuptools 77+ and dependencies.
To prepare one on the connected producer, download its pinned wheel:

```sh
WHEELHOUSE="$PWD/.venv/packaging"
PIN=$(.venv/bin/python -c 'import json; p=json.load(open("tools/native-provision.json"))["python_packaging"]["setuptools"]; print(p["url"]+"#sha256="+p["sha256"])')
.venv/bin/python -m pip download --no-deps --only-binary=:all: --dest "$WHEELHOUSE" "$PIN"
```

To see why a native build is necessary, try a normal non-editable install
in a separate environment **before** building. The final diagnostic should
exit 1 with `not_found`, not silently fetch or build a backend:

```sh
python3 -m venv ../bindings-only
../bindings-only/bin/python -m pip install --no-index --only-binary=:all: --find-links "$WHEELHOUSE" 'setuptools>=77'
../bindings-only/bin/python -m pip install --no-index --no-deps --no-build-isolation .
../bindings-only/bin/barry-backend-info
```

Use the original `.venv` for editable development:

```sh
.venv/bin/python -m pip install --no-index --only-binary=:all: --find-links "$WHEELHOUSE" 'setuptools>=77'
.venv/bin/python tools/provision_native.py --scope rust-host-only
# Offline from here
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e .
.venv/bin/python tools/build.py --target rust --rust-host-only
.venv/bin/barry-backend-info
.venv/bin/python examples/python/scan_gray.py .venv/barry.gray
```

The editable install finds `dist/native/<platform_key>/libbarry.so` on Linux
or `libbarry.dylib` on macOS. With a non-editable source install, select
that matching library by absolute `BARRY_NATIVE_LIBRARY` or explicit
`NativeScanner(path=...)`. Invalid overrides fail without fallback.

### B. Build the six platform wheels

Plain `python -m build` produces an sdist and a pure `py3-none-any` template.
It does **not** assemble runtime wheels. The `python` scope also prepares
LLVM-MinGW, all desktop targets and pinned Python packaging tools. It embeds
one matching native library and its notices per platform wheel at build time.

```sh
.venv/bin/python tools/provision_native.py --scope python
# Offline from here
.venv/bin/python tools/build.py --target python
python3 -m venv ../wheel-test
../wheel-test/bin/python -m pip install --no-index --only-binary=:all: --no-deps --find-links ./dist/python "barry-scanner==$VERSION"
../wheel-test/bin/barry-backend-info
../wheel-test/bin/python examples/python/scan_gray.py .venv/barry.gray
```

Expect six wheels and one sdist under `dist/python/`. Confirm that this
diagnostic selects the wheel bundle in `wheel-test`, not `dist/native/`.
Either raw example should report one `CODE_39` with text `BARRY` and the
actual stop reason on a 405 × 100 frame, stride 405. A failed backend probe
is a setup error, not an empty scan. A host scan does not qualify other
platforms. Review `docs/licensing.md` in the sdist before distributing,
including the hold on affected Apple declaration uses.

## Barcode formats

- **Linear:** EAN/UPC (EAN-13, EAN-8, UPC-A, UPC-E), Code 128, Code 39,
  Code 93, GS1 DataBar, and ITF (including ITF-14 and IATA 2 of 5).
- **Matrix and stacked:** QR Code (Model 1, Model 2, Micro QR), Data Matrix
  (ECC200), PDF417 (Full, Compact, MicroPDF417), Aztec (Compact and Full-Range),
  MaxiCode, DotCode and the Han Xin Code interoperability profile.

By default, the scanner searches all supported families. Use
`SymbologySelection` to limit the work, for example
`SymbologySelection(("PDF417",), pdf417_subtypes=("MICROPDF417",))` as the
`symbologies=` argument to `scan_gray`. A positive `budget_ms` sets a time
budget; the default `None` leaves the scan unlimited.

## License

Barry is [MIT-licensed](https://github.com/S1artie/barry/blob/main/LICENSE).
Wheels include the license and separate third-party notices.
