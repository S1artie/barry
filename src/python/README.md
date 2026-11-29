# Barry Barcode Scanner for Python

Barry locates and decodes multiple barcodes in grayscale images. The
`barry-scanner` package (import `barry`) ships the native scanner, a typed
Python API, and a command-line tool.

[Python guide](https://github.com/S1artie/barry/blob/main/docs/python-desktop.md) ·
[Python examples](https://github.com/S1artie/barry/tree/main/examples/python) ·
[Source on GitHub](https://github.com/S1artie/barry)

## Install

```sh
python -m pip install --only-binary=:all: barry-scanner
barry-backend-info
```

Wheels support 64-bit Python 3.12+ on macOS 11+, Linux with glibc 2.17+
(not Alpine/musl), and Windows, on x86-64 and ARM64. Pip selects a wheel for
the Python process, which may have a different architecture from the machine.
The wheel bundles the native library; scanning raw frames needs no compiler,
image codec, Qt, or machine-learning runtime. `barry-backend-info` reports
which library the package will load.

## Scan an image file

Install the optional `images` extra for Pillow support, then run `barry`:

```sh
python -m pip install --only-binary=:all: 'barry-scanner[images]'
barry photo.jpg
barry photo.png --symbologies QR_CODE --qr-subtypes MICRO_QR
```

The CLI prints JSON with decoded records, geometry, and the scan's stop reason.
Use `barry --help` for format selection and other options.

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

## Barcode formats

- **Linear:** EAN/UPC (EAN-13, EAN-8, UPC-A, UPC-E), Code 128, Code 39,
  Code 93, GS1 DataBar, and ITF (including ITF-14 and IATA 2 of 5).
- **Matrix and stacked:** QR Code (Model 1, Model 2, Micro QR), Data Matrix
  (ECC200), PDF417 (Full, Compact, MicroPDF417), Aztec (Compact and Full-Range),
  MaxiCode, and DotCode.

By default, the scanner searches all supported families. Use
`SymbologySelection` to limit the work, for example
`SymbologySelection(("PDF417",), pdf417_subtypes=("MICROPDF417",))` as the
`symbologies=` argument to `scan_gray`. A positive `budget_ms` sets a time
budget; the default `None` leaves the scan unlimited.

## License

Barry is [MIT-licensed](https://github.com/S1artie/barry/blob/main/LICENSE).
Wheels include the license and separate third-party notices.
