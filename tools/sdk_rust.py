# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline Cargo workspace, image batch and dependency-free direct Rust scan."""
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import tomllib

import check_release
from native_tools import DESKTOP_PLATFORMS, targets
from rust_build_proof import STABLE, rust_crate_filename, rust_variant_roles
from sdk_contract import desktop_floors


_ROOT = Path(__file__).resolve().parents[1]


_MAIN = b'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
use barry::{GrayFrame, ScanOptions, Scanner, Symbology};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let input = std::env::args_os().nth(1).ok_or("provide a raw frame path")?;
    let pixels = std::fs::read(input)?;
    if pixels.len() != 405 * 100 {
        return Err("expected a 405 x 100 grayscale frame, stride 405".into());
    }
    let frame = GrayFrame::strided(&pixels, 405, 100, 405)?;
    let result = {
        let mut scanner = Scanner::try_new()?;
        // In a stream, reuse this owner on this thread for successive frames.
        scanner.scan_frame(frame, ScanOptions::default())?
    }; // The independent result survives dropping the owner here.

    println!("complete={} stop={:?}", result.complete, result.stop_reason);
    for record in &result.barcodes {
        println!("{} text={:?} bytes={:?}", record.symbology,
                 record.text_view(), record.exact_payload());
    }
    if result.barcodes.is_empty() {
        return Err(if result.complete { "completed without a read" }
                   else { "inconclusive partial scan" }.into());
    }
    // Check this fixture only after the unrestricted scan.
    if result.barcodes.len() != 1 || result.barcodes[0].family() != Some(Symbology::Code39)
        || result.barcodes[0].text_view() != Some("BARRY") {
        return Err("unexpected fixture result".into());
    }
    Ok(())
}
'''


_IMAGES = b'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
use barry::{GrayFrame, ScanOptions, Scanner, Symbology, SymbologySet};
use std::num::NonZeroU64;
use std::path::Path;

mod exif;
mod gray;

fn main() -> Result<(), String> {
    let mut args = std::env::args_os().skip(1).peekable();
    let mut options = ScanOptions { budget_ms: 5000, ..ScanOptions::default() };
    while let Some(flag) = args.peek() {
        if flag == "--code39" {
            args.next();
            let selected: SymbologySet = [Symbology::Code39].into_iter().collect();
            options.symbologies = Some(selected.into());
        } else if flag == "--budget-ms" {
            args.next();
            options.budget_ms = args.next()
                .and_then(|v| v.to_str()?.parse::<NonZeroU64>().ok())
                .ok_or("--budget-ms needs a positive whole number of milliseconds")?.get();
        } else {
            if flag == "--" { args.next(); }
            break;
        }
    }
    if args.peek().is_none() {
        return Err("Usage: images [--code39] [--budget-ms N] [--] IMAGE [IMAGE ...]".into());
    }
    let mut scanner = Scanner::try_new().map_err(|e| format!("cannot start Barry: {e}"))?;
    for (index, input) in args.enumerate() {
        let id = index + 1;
        let pixels = gray::load_gray(Path::new(&input))?;
        let (width, height) = pixels.dimensions();
        let frame = GrayFrame::packed(pixels.as_raw(), width, height)
            .map_err(|e| format!("invalid frame {id}: {e}"))?;
        // Submit immediately. Barry starts one monotonic deadline at scan_frame entry.
        let result = scanner.scan_frame(frame, options)
            .map_err(|e| format!("scan failed for frame {id}: {e}"))?;
        drop(pixels); // The result owns every record; no buffer lease escapes.
        println!("frame={id} size={width}x{height} complete={} stop={:?} file={input:?}",
                 result.complete, result.stop_reason);
        for record in &result.barcodes {
            println!("{} text={:?} bytes={:?} corners={:?} bounds={:?}",
                     record.symbology, record.text_view(), record.exact_payload(),
                     record.corners, [record.left, record.top, record.right, record.bottom]);
        }
        if result.barcodes.is_empty() {
            println!("{}", if result.complete { "completed without a read" }
                           else { "inconclusive partial scan" });
        }
    }
    Ok(()) // Drop on the creator thread, including on early return or unwind.
}
'''


def _vendor(version: str) -> dict[str, bytes]:
    """Build Cargo's local-registry format from the reviewed source subset, never a cache."""
    lock, assets = check_release.rust_example_inputs(_ROOT, check_release.read_license_entries(_ROOT))
    lock = lock.replace(b'name = "barry"', f'name = "barry"\nversion = "{version}"'.encode())
    lock = lock.replace(b'name = "barry-image-example"\nversion = "0.1.0"',
                        f'name = "barry-scan"\nversion = "{version}"'.encode())
    inputs = {}
    for name, row in assets.items():
        path = _ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"missing or linked Rust example input: {name}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError(f"Rust example input checksum mismatch: {name}")
        inputs[path.name] = data
    index = json.loads(inputs.pop("index.json"))
    output = {"examples/Cargo.lock": lock}
    notices = {}
    for package in tomllib.loads(lock.decode())["package"]:
        if "source" not in package:
            continue
        name = package["name"]
        tag = f"{name}-{package['version']}"
        filename = f"{tag}.crate"
        data = inputs.pop(filename)
        asset = assets[check_release.RUST_EXAMPLE_SOURCE + filename]
        row = index.pop(tag)
        if (row["name"] != name or row["vers"] != package["version"]
                or package["checksum"] != row["cksum"] or row["cksum"] != asset["sha256"]):
            raise ValueError(f"Cargo source differs from locked package: {tag}")
        output[f"examples/vendor/{filename}"] = data
        # The registry stores one JSON line per version. Two miniz_oxide versions coexist.
        shard = f"3/{name[0]}" if len(name) == 3 else f"{name[:2]}/{name[2:4]}"
        key = f"examples/vendor/index/{shard}/{name}"
        output[key] = output.get(key, b"") + json.dumps(row, separators=(",", ":")).encode() + b"\n"

        # Only read top-level legal texts. Never unpack arbitrary paths onto the producer.
        terms = []
        legal = re.compile(re.escape(tag) + r"/(?:UNLICENSE|LICENSE[-A-Za-z0-9.]*)")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for member in archive:
                if not member.isfile() or not legal.fullmatch(member.name):
                    continue
                terms.append(member.name)
                output[f"examples/notices/{member.name}"] = archive.extractfile(member).read()
        terms.extend(path.removeprefix(check_release.RUST_EXAMPLE_SOURCE)
                     for path in asset["notice"] if path.endswith(".txt"))
        if not terms:
            raise ValueError(f"missing Rust example license: {tag}")
        notices[tag] = {"license": asset["license"], "source": asset["provenance"],
                        "sha256": asset["sha256"], "terms": terms}
    if index or any(not name.endswith(".txt") for name in inputs):
        raise ValueError("unlocked Cargo vendor input")
    for name, body in inputs.items():
        output[f"examples/notices/{name}"] = body
        notices[name] = assets[check_release.RUST_EXAMPLE_SOURCE + name]["provenance"]
    output["examples/notices/index.json"] = json.dumps(notices, indent=2, sort_keys=True).encode() + b"\n"
    return output


def _direct(key: str, target: dict) -> str:
    triple = target["triple"]
    library = f"rust/{key}/{rust_variant_roles(key)['rust_rlib']}"
    windows = key.startswith("windows-")
    command = (f"rustup run {STABLE} rustc --edition=2021 --target {triple} "
               f"--extern barry={library} -C panic=unwind")
    if windows:
        arch = triple.split("-", 1)[0]
        linker = f"{arch}-w64-mingw32-clang.exe"
        command += (f' -C linker={linker} -C target-feature=+crt-static'
                    f' -C "link-arg=-Wl,--subsystem,console:{target["minimum"]}"')
        shell, output, run = "powershell", "scan.exe", r".\scan.exe"
    else:
        command += " -C linker=cc"
        if key.startswith("macos-"):
            command = f"MACOSX_DEPLOYMENT_TARGET={target['minimum']} {command}"
        shell, output, run = "sh", "scan", "./scan"
    return f"""### {key}

Prepare `rustup target add --toolchain {STABLE} {triple}` before going offline.
Then link [this rlib](../{library}) and run on the matching target:

```{shell}
{command} examples/src/main.rs -o {output}
{run} examples/barry.gray
```
"""


def files(version: str) -> dict[str, bytes]:
    """Return the runnable local Cargo package and matching direct-link recipes."""
    crate = rust_crate_filename(version)
    matrix = targets()
    commands = "\n".join(_direct(key, matrix[key]) for key in DESKTOP_PLATFORMS)
    manifest = f'''[workspace]
resolver = "2"

[package]
name = "barry-scan"
version = "{version}"
edition = "2021"
publish = false
default-run = "barry-scan"

[[bin]]
name = "barry-scan"
path = "src/main.rs"

[[bin]]
name = "images"
path = "src/images.rs"
required-features = ["images"]

[features]
images = ["dep:image"]

[dependencies]
barry = {{ path = "../{crate.removesuffix('.crate')}", version = "={version}", default-features = false }}
image = {{ version = "=0.25.8", optional = true, default-features = false, features = ["png", "jpeg"] }}
'''
    config = b'''[source.crates-io]
replace-with = "vendored"

[source.vendored]
local-registry = "vendor"

[net]
offline = true
'''
    guide = f"""# First read with Rust

Start at the **verified, freshly extracted SDK root**. Use the
architecture of your application process, not the producer or physical CPU:
an x86_64 process under translation still needs x86_64. The desktop targets
are x86_64 and arm64 on {desktop_floors()}. Your own linker, libraries and
application can raise these minima.

## Build the local source with Cargo (recommended)

Use Rust {STABLE} or newer with Cargo, target `rust-std` and a native linker:
Command Line Tools with the macOS SDK, `cc` with glibc development files on
Linux, or a Visual Studio Developer PowerShell with C++ Build Tools, the
Windows SDK and a matching MSVC Rust host toolchain. The `rustup run` examples
use the named installed release. Provision it beforehand with
`rustup toolchain install {STABLE} --profile minimal` if necessary.

Use a clean shell without inherited Cargo overrides or ancestor Cargo configs.
For a fresh, empty Cargo home, first run `export CARGO_HOME="$PWD/cargo-home"`
(POSIX) or `$env:CARGO_HOME = Join-Path $PWD 'cargo-home'` (PowerShell) from
the SDK root. Leave the prepared rustup toolchain in its original RUSTUP_HOME.
Unpack the [source crate](../rust/{crate}) once alongside `examples/`, then
**change directory** so Cargo reads [the local configuration](.cargo/config.toml).
In POSIX or PowerShell, stop on the first failure:

```sh
tar -xzf rust/{crate}
cd examples
rustup run {STABLE} cargo fetch --locked --offline
rustup run {STABLE} cargo run --release --locked --offline --bin barry-scan -- barry.gray
```

Expect `CODE_39 text=Some("BARRY") bytes=None`. Next, try [your images](#scan-your-own-files).
The raw route builds no image codec.

## Scan your own files

Stay in `examples/`. Replace the paths with one or more PNG or JPEG files:

```sh
rustup run {STABLE} cargo run --release --locked --offline --features images --bin images -- barry.png cases/other.png
rustup run {STABLE} cargo run --release --locked --offline --features images --bin images -- --code39 --budget-ms 250 barry.png
```

[images.rs](src/images.rs) scans every file in order on one owner, one frame
in flight. It selects all families unless `--code39` narrows the search.
Specify `--budget-ms N` for a positive whole number of milliseconds (default
5000). Decode and normalize the first image before submission. Each synchronous
call starts one monotonic budget, including internal waits, not another per
pass. Preserve committed records even on deadline. Drop the pixels only after
return; the records own their data. File, startup or scan errors end the batch
with nonzero status, not an empty result. Never replay a failed frame. The
scanner drains and drops on this thread.

[Image conversion](src/gray.rs) checks dimensions (1–65535 on each axis,
at most 100 million pixels), composites alpha on white, converts to grayscale
and applies [EXIF orientation](src/exif.rs). Use each `frame=` number, path and
oriented `size=` only with its own records. `corners` are unclipped clockwise
x,y pairs; `bounds` are clipped left, top, right, bottom with exclusive right
and bottom. Do not overlay a previous result on a newer frame. Output shows
all reads, with escaped `Some("")` distinct from `None` and exact payloads
as decimal byte arrays when available. Do not reconstruct bytes from text.

## Offline preparation and troubleshooting

Install the tools above on the destination before disconnecting. No dependency
download, prefilled Cargo cache or checkout is needed. Keep rustup on PATH.
`fetch --locked --offline`
verifies and unpacks this kit's local registry into Cargo's cache, including
target-specific resolution such as `wasm-bindgen`. It does not select another
Barry. A missing package, checksum error or lock mismatch means check the
working directory, hidden `.cargo` directory and extraction. Restore a fresh
verified kit and empty cache, not a registry fallback or an unlocked build.
Using `--manifest-path` from the SDK root alone misses this configuration.

The [manifest](Cargo.toml) and [lock](Cargo.lock) select only the unpacked
Barry at its exact version with default features disabled. For your own app,
adjust the path relative to **your** manifest and prepare your own lock and
dependencies. Only the optional `images` feature needs `image` 0.25.8 with
PNG and JPEG enabled. See [source hashes, grants and notices](notices/index.json)
for the unmodified vendored source archives, including the Zune Zlib grant.
This software is based in part on the work of the Independent JPEG Group.
The image crate translates IJG 9a's `jfdctint.c` to Rust in its JPEG transform;
retain the [original IJG README](notices/IJG-9a-README.txt) and applicable terms.

## Check the read

Both routes use [main.rs](src/main.rs) and [the same raw frame](barry.gray):
405 × 100 unsigned 8-bit luminance samples, stride 405 bytes, no header or
padding. [The PNG](barry.png) holds the same image. Expect one
`CODE_39 text=Some("BARRY") bytes=None` and the actual completion and stop
reason. Code 39 exposes text, not a separate byte stream. Preserve counted
bytes when present; `None` differs from empty text or bytes. Keep the pixels
stable through the call and associate overlays with that exact frame. Corners
can be outside the image; clipped bounds have exclusive right and bottom.

Default options search all families without a time limit. A finite `budget_ms`
uses one deadline, not a fresh allowance per pass. Keep committed reads even
on a partial stop. Complete and empty means no read in the configured passes;
partial and empty is inconclusive. Neither proves absence. This fixture check
fails on either empty case. File, frame validation and startup errors are not
empty results. Correct invalid inputs; never replay a failed call automatically.

## Direct linking instead of Cargo

Start in the **SDK root**, not `examples/`. No Cargo, vendored sources, image
codec or crate extraction is required for this raw-frame check.
Use **exactly** the official Rust {STABLE} compiler and its standard library for
the row's triple. Check `rustup run {STABLE} rustc -vV`. An `.rlib` is neither
a C library nor a stable Rust ABI. Use just one block below on a matching
system with the linker above. A wrong target/compiler, missing `std`, or a
linker for another architecture is a setup error; never rename a library to
fit. Only run the newly linked output after a successful compile.

On Windows both prebuilts use **gnullvm**, not MSVC or `windows-gnu`. Install
the UCRT edition of LLVM-MinGW (including its system libraries and LLD), set
`$env:LLVM_MINGW` to its absolute installation root, and in PowerShell run
`$env:Path = "$env:LLVM_MINGW\\bin;$env:Path"` before the matching block.
For MSVC use Cargo **from source** above; do not pass an MSVC triple to these
prebuilts.

{commands}"""
    files = _vendor(version)
    files.update({"examples/README.md": guide.encode(), "examples/Cargo.toml": manifest.encode(),
                  "examples/.cargo/config.toml": config, "examples/src/main.rs": _MAIN,
                  "examples/src/images.rs": _IMAGES})
    for module in ("exif.rs", "gray.rs"):
        files[f"examples/src/{module}"] = (_ROOT / "examples/rust/src" / module).read_bytes()
    return files
