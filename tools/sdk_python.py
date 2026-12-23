# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Detached Python first scans for runtime wheels and the developer source kit."""
from pathlib import Path

from native_tools import targets
from package_python import wheel_filenames
from rust_build_proof import STABLE, artifact_roles
from sdk_contract import ABI, MASK, OPTIONS, desktop_floors


_SCAN = """## Check the read

[scan_gray.py](scan_gray.py) reads [barry.gray](barry.gray): 405 × 100,
unsigned 8-bit luminance, stride 405 bytes, no header or padding.
It submits the immutable bytes to all supported families, without a time
limit. Expect **one** `CODE_39 text='BARRY' bytes=None` and the real stop
reason. Code 39 supplies text, not a separate byte stream. Preserve counted
bytes when present. `None` is not empty text or zero bytes.

Reuse one scanner on its thread, keep the frame stable through the call and
close the scanner there. Results own their data. Draw on the analyzed frame,
not the latest preview; corners can extend outside it and clipped bounds
exclude the right and bottom edges. A positive `budget_ms` sets one deadline;
use `submitted_at` from `time.perf_counter()` at submission to include queue
age. Keep committed reads even when `complete` is false. Complete and empty
means no read in the configured passes; partial and empty is inconclusive.
Neither proves absence. This fixture check fails on either empty case.
Wrong file sizes, invalid frames and backend failures are errors, not reads.
"""


def _example(guide: str, *, source: bool = False) -> dict[str, bytes]:
    samples = Path(__file__).resolve().parents[1] / "examples/python"
    examples = "../examples" if source else "examples"
    wheelhouse = "../wheelhouse" if source else "wheelhouse"
    prepare = f"-m pip download --only-binary=:all: --require-hashes -r {examples}/pillow.txt --dest {wheelhouse}"
    install = (f"-m pip install --no-index --only-binary=:all: --require-hashes --force-reinstall "
               f"--find-links {wheelhouse} -r {examples}/pillow.txt")
    cwd = ("Stay inside the inner sdist. Use `PY=../wheel-test/bin/python` instead "
           "for route B (after building the wheels)." if source else "Stay at the SDK root.")
    images = f"""
## Scan your files

[scan_files.py](scan_files.py) and the CLI use the optional Pillow dependency
of the `images` extra. Without it, `python -m barry` reports setup failure
(exit 1), **not** an empty result. {cwd}

Use one route below. The **connected** command installs only the codec, not
another Barry. For **disconnected** use, run the download step before going
offline, on an authorized host matching the destination's Python, OS and
architecture. Start with an empty `{wheelhouse}`, then transfer it alone;
use the destination SDK's verified [lock](pillow.txt) for installation, too.
Check each command's exit status and stop on error.

Set `PY=.venv/bin/python` for the default POSIX environment. Connected:

```sh
"$PY" -m pip install --only-binary=:all: Pillow==13.0.0
```

Or prepare and then install offline:

```sh
# Prepare online:
.venv/bin/python {prepare}
# Then install offline:
"$PY" {install}
```

```sh
"$PY" -m barry {examples}/barry.png > .venv/scan.json
"$PY" -m json.tool .venv/scan.json
"$PY" {examples}/scan_files.py {examples}/cases/other.png {examples}/cases/blank.png
"$PY" {examples}/scan_files.py --budget-ms 500 --family CODE_39 --family QR_CODE "my photo.jpg"
```
"""
    if not source:
        images += f"""
PowerShell, same alternatives (`$LASTEXITCODE` must be zero after each call):

```powershell
$Py = '.\\.venv\\Scripts\\python.exe'
# Connected alternative:
& $Py -m pip install --only-binary=:all: Pillow==13.0.0
```

Or, with the same `$Py`:

```powershell
# Prepare online:
& $Py {prepare}
# Then install offline:
& $Py {install}
```

```powershell
& $Py -m barry examples/barry.png | ConvertFrom-Json
& $Py examples/scan_files.py examples/cases/other.png examples/cases/blank.png
& $Py examples/scan_files.py --budget-ms 500 --family CODE_39 --family QR_CODE 'my photo.jpg'
```
"""
    images += """
Pillow 13.0.0 has no required transitive dependencies. The lock covers its
64-bit CPython 3.12–3.15 desktop wheels (including 3.14t/3.15t), with **glibc
2.27+** for Linux image input, not a change to Barry's 2.17 raw runtime floor.
Missing hash, digest mismatch or no compatible wheel? Stop; check the verified
lock, interpreter tags and wheelhouse. Re-prepare on a matching system or
use raw frames. Do not remove hash checks or rename files.

Expect the CLI to return one `barcodes` entry for [barry.png](barry.png):
`CODE_39`, `text` = `BARRY`. Its stdout is one JSON document with ASCII
escapes, even in a legacy Windows pipe. Parse JSON to recover Unicode and
embedded NULs. Family details preserve counted bytes as integer lists; use
`has_text` where present. Keep stderr separate. Exit 0 includes empty and
partial results; 1 indicates an input, backend or output error; 2 means usage.

Replace the paths with your own files. The batch example emits **one JSON
line per analyzed frame**, keyed by index and path. It stops on errors, never
replays a frame and does not require a particular read. `load_gray` orients
the first image via EXIF and composites transparency over white before 8-bit
conversion. `frame_from_pillow` snapshots an already normalized `L` image.
Only draw on those pixels: `corners` are unclipped x/y pairs; `bounds` are
clipped left, top, exclusive right and bottom. `text` and `payload_bytes`
are independently nullable; `null` differs from `""` or `[]`. For full
metadata see the CLI. Omit `--family` for all families. The default 1000 ms
per file includes loading, without interrupting the codec; `--budget-ms 0`
is unlimited. The CLI starts its own budget after loading and defaults to
unlimited. Always inspect `complete` and `stop_reason`, even with reads.
"""
    return {"examples/README.md": (guide + _SCAN + images).encode(),
            **{f"examples/{name}": (samples / name).read_bytes()
               for name in ("scan_gray.py", "scan_files.py", "pillow.txt")}}


def files(version: str) -> dict[str, bytes]:
    """Install the exact release from the local six-wheel directory only."""
    names = wheel_filenames(version)
    matrix = targets()
    rows = "\n".join(f"| `{key}` | `{matrix[key]['output']}` | [{name}](../python/{name}) |"
                     for key, name in names.items())
    install = (f'--no-index --only-binary=:all: --no-deps --find-links ./python '
               f'"barry-scanner=={version}"')
    return _example(f"""# First read with the Python runtime

Run from the **extracted SDK root** in a fresh directory. Use a current pip
with 64-bit Python 3.12+ (venv and pip included). Let pip choose by **process**:
for example, translated x86_64 Python on arm64 needs the x86_64 wheel.
Supported systems: {desktop_floors()}.
No compiler, source install, NumPy or Pillow is needed for raw input.

| Expected platform_key | Library | Wheel |
| --- | --- | --- |
{rows}

POSIX (`python3` must be 3.12+):

```sh
unset PYTHONPATH BARRY_NATIVE_LIBRARY
python3 -m venv .venv
.venv/bin/python -m pip install {install}
.venv/bin/barry-backend-info
.venv/bin/python examples/scan_gray.py examples/barry.gray
```

Windows PowerShell (use your chosen 64-bit `python.exe`):

```powershell
Remove-Item Env:PYTHONPATH, Env:BARRY_NATIVE_LIBRARY -ErrorAction SilentlyContinue
python.exe -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install {install}
.\\.venv\\Scripts\\barry-backend-info.exe
.\\.venv\\Scripts\\python.exe examples/scan_gray.py examples/barry.gray
```

Check the diagnostic JSON **before** proceeding: `platform_key` and the
absolute `path` must match one row under this venv's
`site-packages/barry/_native/<platform_key>/`. Expect `abi_version` =
{ABI}, `options_contract` = {OPTIONS} and `capability_mask` = {MASK} (`{MASK:#x}`).
`not_found`, `load_failed` or a
contract mismatch means the deployment needs repair. `NativeScanner(path=...)`
overrides `BARRY_NATIVE_LIBRARY`; neither falls back if invalid. If pip reports
no matching distribution, check interpreter, supported tags (`python -m pip debug
--verbose` in the venv), OS and libc. Do not rename a wheel or remove `--no-index`.

Next: [scan your files](#scan-your-files) with the same installed scanner.

""")


def source_files(version: str) -> dict[str, bytes]:
    """Explain both extraction layers and the two independent producer scopes."""
    sdist = artifact_roles("python", version=version)["python_sdist"]
    source = Path(sdist).name.removesuffix(".tar.gz")
    return _example(f"""# Build a Python scanner from source

This developer kit has **no compiled scanner**. Ordinary `pip install .`,
`pip install` of the sdist and `python -m build` give bindings or a pure
`py3-none-any` wheel template, not a native runtime. For immediate use get
the Python runtime wheel kit for release {version}, not this source archive.
Windows and Intel macOS are consumers, **not** supported producers.

Use a native macOS arm64 process (not Rosetta), or case-sensitive glibc Linux
x86_64 or arm64, with Python 3.12+, venv, pip, C11/C++17 host compilers,
`tar` and `zstd`. Start in a fresh directory. Set `ARCHIVE` to the verified
outer `.tar.zst` file, including any snapshot suffix. If already in the
extracted SDK root, start at `tar -xzf` for the [inner sdist](../{sdist}).

```sh
zstd -dc "$ARCHIVE" | tar -xf -
cd barry-python-source-{version}
tar -xzf {sdist}
cd {source}
unset PYTHONPATH BARRY_NATIVE_LIBRARY BARRY_NATIVE_RELEASE
python3 -m venv .venv
```

Choose one route below from this inner root. See its `docs/native-build.md`
for scoped prerequisites and `src/python/README.md` for standalone sdist use.
The **provision** commands are explicit setup, can use the network and must
run only with authorization before going offline. They prepare pinned Rust
{STABLE}, target standard libraries, Cargo cache, Zig and cargo-zigbuild.
For a ready installation use the same scope with `--record` to authenticate
without acquisition. The kit contains neither toolchains nor cached dependencies.
No JDK, mobile SDK or Pillow is needed. Keep the same environment, paths
and local `.tools` through the offline builds. For optional file input,
[prepare Pillow](#scan-your-files) **before** disconnecting.

Fresh Linux tool installation requires libc `renameat2` (normally glibc
2.28+ or a backport) and kernel and cache filesystem support for
`RENAME_NOREPLACE`. Use a compatible producer or authenticate a fully
provisioned installation with `--record`. This does not change the glibc
2.17 runtime floor. Spaces are supported; quote path arguments.

## A. Host-only editable development

Set `WHEELHOUSE` to a checked local wheelhouse with setuptools 77+ and its
dependencies. To prepare one on the connected producer, use the pinned wheel
from `tools/native-provision.json`:

```sh
WHEELHOUSE="$PWD/.venv/packaging"
PIN=$(.venv/bin/python -c 'import json; p=json.load(open("tools/native-provision.json"))["python_packaging"]["setuptools"]; print(p["url"]+"#sha256="+p["sha256"])')
.venv/bin/python -m pip download --no-deps --only-binary=:all: --dest "$WHEELHOUSE" "$PIN"
```

To check what ordinary pip provides, use a **separate** environment before
building. Installation succeeds but `barry-backend-info` should exit 1 with
`not_found`: the sdist installs bindings only.

```sh
python3 -m venv ../bindings-only
../bindings-only/bin/python -m pip install --no-index --only-binary=:all: --find-links "$WHEELHOUSE" 'setuptools>=77'
../bindings-only/bin/python -m pip install --no-index --no-deps --no-build-isolation ../{sdist}
../bindings-only/bin/barry-backend-info
```

Return to `.venv` for the working host-only route:

```sh
.venv/bin/python -m pip install --no-index --only-binary=:all: --find-links "$WHEELHOUSE" 'setuptools>=77'
.venv/bin/python tools/provision_native.py --scope rust-host-only
# Offline from here
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e .
.venv/bin/python tools/build.py --target rust --rust-host-only
.venv/bin/barry-backend-info
.venv/bin/python ../examples/scan_gray.py ../examples/barry.gray
```

The editable package finds this build's `dist/native/<platform_key>/` library.
Check the absolute path and platform in the diagnostic. To select a matching
library explicitly, set `BARRY_NATIVE_LIBRARY` to its absolute file path;
an invalid override fails without fallback. Do not add sources to `PYTHONPATH`.

## B. Assemble all six platform wheels

This scope also provisions LLVM-MinGW, the other desktop standard libraries
and pinned Python packaging tools from `tools/native-provision.json`. It builds
all six native libraries and packages each with its notices. It is not a GUI
or mobile build. Install one wheel in a separate clean environment:

```sh
.venv/bin/python tools/provision_native.py --scope python
# Offline from here
.venv/bin/python tools/build.py --target python
python3 -m venv ../wheel-test
../wheel-test/bin/python -m pip install --no-index --no-deps --only-binary=:all: --find-links ./dist/python 'barry-scanner=={version}'
../wheel-test/bin/barry-backend-info
../wheel-test/bin/python ../examples/scan_gray.py ../examples/barry.gray
```

Expect six platform-specific wheels and an sdist under `dist/python/`. Check
that the diagnostic now points inside `wheel-test` under `barry/_native/`, not
`dist/native/`. Targets: x86_64 and arm64 processes on {desktop_floors()}.
Cross-building does
not prove execution on another platform. Review `docs/licensing.md` in the
source tree before distributing binaries, including the Apple declaration hold.

""", source=True)
