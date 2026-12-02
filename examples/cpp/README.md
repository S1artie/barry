# C++ single-image example

Barry's example code is [MIT-licensed](../../LICENSE). Third-party components
retain their own licenses and notices.

[Barry on GitHub](https://github.com/S1artie/barry)

`barry-cpp-example IMAGE` is a small C++17 RAII consumer of the public C ABI,
not a C++ recognition implementation. It reads one PNG/JPEG and performs exactly
one full scan; image, heap result records and scanner ownership drain/free on
every normal or exception path. Quote image paths containing spaces.

## Prerequisites and separate build

Use a supported macOS/Linux host, GCC/Clang-compatible C11 and C++17 compilers,
and CMake 3.20+. Set up the public repository's Python 3.12+ environment and
native prerequisites following [native build instructions](../../docs/native-build.md).
From the public repository root:

```sh
# Explicit, one-time online dependency/notice acquisition.
.venv/bin/python tools/provision_native.py --scope rust-host-only
# Smallest library product; offline after provisioning. No preceding all build.
.venv/bin/python tools/build.py --target rust --rust-host-only

# Build this example independently, without acquiring dependencies/building Barry.
cmake -S examples/cpp -B build/example-cpp -DBARRY_DIST="$PWD/dist/native/$PLATFORM"
cmake --build build/example-cpp
build/example-cpp/barry-cpp-example "/absolute/images with spaces/barcode.jpg"
```

Set `PLATFORM` to the native process key, e.g. `macos-arm64` or `linux-x86_64`.

An existing compatible host product is equally suitable. Mandatory `BARRY_DIST`
selects its exact `barry.h`, `libbarry.a` and `link-settings.json`. Configuration
rejects missing members, mismatched public headers and incompatible host
settings. Static linking preserves the producer's complete ordered native link
tokens; no system-library list is guessed. Codec dependencies are already
vendored under [common](../common/README.md), outside all Barry products.

## Behavior

The shared helper normalizes bounded first-frame PNG/JPEG input, honors all
eight EXIF orientations and composites straight alpha over white before integer
grayscale. It uses no second RGBA rotation buffer. Geometry belongs to the
normalized frame; codecs/color management need not match other languages bit
for bit. The one scan uses unlimited budget, default capacity 32, all thirteen
families and automatic participants, after probing ABI16/options6 and capabilities.
The default EAN/UPC selection enables all four subtypes and ignores supplements.
The default ITF selection enables all three subtypes with unrestricted digit counts.

Stdout JSON includes dimensions, every record and all applicable typed detail
fields, counted binary payloads, escaped text and availability, completion/stop
information, timings and every execution counter. Missing details/optional
values are distinct from available empty text. QR text is never relabeled as
original bytes. See [the complete shared output policy](../common/README.md).

Missing/extra arguments: usage on stderr, exit 2. File/codec/library/allocation
or output errors: diagnostic on stderr, exit 1. Completed or partial successful
calls, including zero records: exit 0. Inspect completion/stop fields; no stdin
wait, retry or hidden scan occurs. This host-only example is not a benchmark or
physical-device/quality qualification.
