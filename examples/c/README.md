# C single-image example

Barry's example code is [MIT-licensed](../../LICENSE). Third-party components
retain their own licenses and notices.

[Barry on GitHub](https://github.com/S1artie/barry)

`barry-c-example IMAGE` reads one PNG or JPEG, normalizes its first frame and
calls the public native full-scan API exactly once. It has no stdin protocol,
format switches, fixture dependency or implicit library build. Paths may contain
spaces when quoted.

## Prerequisites and separate build

Use a supported macOS/Linux host, a GCC/Clang-compatible C11 compiler and CMake
3.20+. From the public repository root, set up its Python 3.12+ environment as
in [native build instructions](../../docs/native-build.md). Explicitly provision
and build only the host library target, not `all`:

```sh
# One-time dependency acquisition; requires network and authorized notice inputs.
.venv/bin/python tools/provision_native.py --scope rust-host-only
# Offline product build, after the documented prerequisites are available.
.venv/bin/python tools/build.py --target rust --rust-host-only

# Separate example configure/build: no downloads or Barry compilation.
cmake -S examples/c -B build/example-c -DBARRY_DIST="$PWD/dist/native/$PLATFORM"
cmake --build build/example-c
build/example-c/barry-c-example "/absolute/images with spaces/barcode.png"
```

Set `PLATFORM` to the native process key, e.g. `macos-arm64` or `linux-x86_64`.

`BARRY_DIST` is mandatory and identifies the exact host directory containing
`barry.h`, `libbarry.a` and `link-settings.json`. Already built matching products
may be selected instead; the example does not inspect or rebuild the product's
protocol tools. The selected public header must match this checkout and the
settings must match the configured host target/triple. Linking is static and
uses every ordered native-link token from those settings, without guessing
system libraries. No codec package provisioning is needed: the pinned vendored
PNG/JPEG decoder is compiled only into this example.

## Input and output

[Shared normalization/presentation policy](../common/README.md) describes bounded
EXIF orientation, white-alpha compositing and integer grayscale. Dimensions and
all geometry refer to that normalized frame. A single unlimited/default32 scan
selects all thirteen native families and automatic participants. EAN/UPC starts
with all four subtypes enabled and ignores supplements. ITF starts with all
three subtypes enabled and unrestricted digit counts. JSON on stdout contains
every record, escaped available text, exact binary payloads, typed details
(including EAN/UPC subtype and suffix or ITF subtype), completion, timing and execution counters. QR text
is not advertised as original QR bytes. Unavailable values use `null`; available
empty text remains `""`.

Missing/extra arguments print usage on stderr and exit 2. File/codec/native or
output errors print actionable stderr and exit 1. Successful completed **or
partial** scans, including no records, exit 0; inspect `complete`/`stop_reason`.
There is no retry or capacity-growth rescan. Completion means configured passes
finished, not exhaustive coverage. This host sample is not a mobile app or a
quality/performance qualification tool.
