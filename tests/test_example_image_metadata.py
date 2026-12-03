# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""File-ingress limits, pixel normalization and strict sample metadata policy."""
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import warnings
import zlib

from PIL import Image

from barry.errors import RequestError, RequestTypeError
from barry.images import frame_from_pillow, load_gray

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/python/image_metadata.py"
SPEC = importlib.util.spec_from_file_location("example_image_metadata", SOURCE)
metadata = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(metadata)


class ExampleExifTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "image with spaces.bin"

    def orientation(self, encoded):
        self.path.write_bytes(encoded)
        return metadata.orientation(self.path)

    @staticmethod
    def tiff(value, little=True, field_type=3, count=1):
        order = "<" if little else ">"
        return ((b"II" if little else b"MM") + struct.pack(order + "HIH", 42, 8, 1)
                + struct.pack(order + "HHIHHI", 0x112, field_type, count, value, 0, 0))

    @staticmethod
    def jpeg(payload):
        return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + b"\xff\xd9"

    @staticmethod
    def png(payload):
        # CRC bytes are outside this metadata parser; the real PNG codec validates them.
        return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(payload)) + b"eXIf" + payload + b"\0" * 4

    def test_every_orientation_and_byte_order_survives_both_containers(self):
        for value in range(1, 9):
            for little in (False, True):
                tiff = self.tiff(value, little)
                for encoded in (self.jpeg(b"Exif\0\0" + tiff), self.png(tiff)):
                    with self.subTest(value=value, little=little, encoded=encoded[:8]):
                        self.assertEqual(value, self.orientation(encoded))

    def test_malformed_headers_and_fields_fail_instead_of_defaulting(self):
        payloads = (b"Exif", b"Exif\0", b"Exifxx", b"Exif\0\0", b"Exif\0\0II*\0",
                    b"Exif\0\0" + self.tiff(0), b"Exif\0\0" + self.tiff(9),
                    b"Exif\0\0" + self.tiff(1, field_type=4),
                    b"Exif\0\0" + self.tiff(1, count=2))
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.orientation(self.jpeg(payload))
        for payload in (b"", b"II*\0", self.tiff(0), self.tiff(9), self.tiff(1)[:-5]):
            with self.subTest(png=payload), self.assertRaises(ValueError):
                self.orientation(self.png(payload))

    def test_offsets_cannot_escape_enclosing_metadata(self):
        corrupt = bytearray(self.tiff(6))
        corrupt[4:8] = struct.pack("<I", 0xfffffff0)
        for encoded in (self.jpeg(b"Exif\0\0" + corrupt), self.png(corrupt)):
            with self.subTest(encoded=encoded[:8]), self.assertRaises(ValueError):
                self.orientation(encoded)
        for encoded in (b"\xff\xd8\xff\xe1\xff\xffExif", b"\x89PNG\r\n\x1a\n\xff\xff\xff\xffeXIf"):
            with self.subTest(truncated=encoded), self.assertRaises(ValueError):
                self.orientation(encoded)

    def test_unrelated_app1_and_absent_orientation_remain_valid(self):
        self.assertEqual(1, self.orientation(self.jpeg(b"not EXIF")))
        self.assertEqual(1, self.orientation(b"\x89PNG\r\n\x1a\n\0\0\0\0IDAT\0\0\0\0"))


class PillowIngressTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "input"

    def test_size_rejected_from_header_without_a_decodable_raster(self):
        for width, height in ((65536, 1), (1, 65536), (10001, 10000)):
            with self.subTest(width=width, height=height), warnings.catch_warnings():
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                self.path.write_bytes(f"P5\n{width} {height}\n255\n".encode("ascii"))
                with self.assertRaises(RequestError) as error:
                    load_gray(self.path)
                self.assertEqual((error.exception.operation, error.exception.code),
                                 ("load_gray", "invalid_field"))
                with Image.open(self.path) as encoded, self.assertRaises(RequestError) as error:
                    frame_from_pillow(encoded)
                self.assertEqual((error.exception.operation, error.exception.code),
                                 ("frame_from_pillow", "invalid_field"))
        # The same missing raster on an admissible header is an actual codec error.
        self.path.write_bytes(b"P5\n2 1\n255\n")
        with self.assertRaises(OSError):
            load_gray(self.path)

    def test_load_gray_preserves_callers_pillow_warning_policy(self):
        limit = Image.MAX_IMAGE_PIXELS
        if limit is None:
            self.skipTest("Pillow's pixel warning is disabled")
        self.path.write_bytes(f"P5\n{limit + 1} 1\n255\n".encode("ascii"))
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with self.assertRaises(Image.DecompressionBombWarning):
                load_gray(self.path)

    def test_first_frame_is_not_restricted_to_sample_containers(self):
        with Image.new("L", (2, 1), 42) as first, Image.new("L", (2, 1), 105) as second:
            first.save(self.path, format="TIFF", save_all=True, append_images=[second])
        with load_gray(self.path) as gray:
            self.assertEqual(frame_from_pillow(gray).gray_args, (b"**", 2, 1, 2))
        with self.assertRaises(ValueError):
            metadata.orientation(self.path)

    def test_orientation_white_composite_and_detached_frame(self):
        with Image.new("RGBA", (2, 1), (0, 0, 0, 0)) as image:
            image.putpixel((1, 0), (0, 0, 0, 255))
            exif = Image.Exif()
            exif[0x0112] = 6
            image.save(self.path, format="PNG", exif=exif)
        with load_gray(self.path) as gray:
            self.assertEqual(gray.mode, "L")
            frame = frame_from_pillow(gray)
            gray.putpixel((0, 0), 0)
        self.assertEqual(frame.gray_args, (b"\xff\x00", 1, 2, 1))

    def test_adapter_does_not_guess_a_color_or_channel_conversion(self):
        for mode in ("1", "P", "RGB", "RGBA", "I;16"):
            with self.subTest(mode=mode), Image.new(mode, (1, 1)) as image:
                with self.assertRaises(RequestError) as error:
                    frame_from_pillow(image)
                self.assertEqual((error.exception.code, error.exception.field),
                                 ("invalid_field", "mode"))
        with self.assertRaises(RequestTypeError):
            frame_from_pillow(b"\0")


@unittest.skipUnless(os.environ.get("BARRY_NATIVE_LIBRARY"), "requires an explicit native product")
class ExampleImageRangeIntegrationTests(unittest.TestCase):
    @staticmethod
    def write_white_png(path, width, height):
        """Stream a valid large frame without allocating a second test raster."""
        def chunk(stream, kind, payload):
            stream.write(struct.pack(">I", len(payload)) + kind + payload
                         + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))

        compressor = zlib.compressobj(1)
        row = b"\0" + b"\xff" * width
        with path.open("wb") as stream:
            stream.write(b"\x89PNG\r\n\x1a\n")
            chunk(stream, b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            for _ in range(height):
                encoded = compressor.compress(row)
                if encoded:
                    chunk(stream, b"IDAT", encoded)
            chunk(stream, b"IDAT", compressor.flush())
            chunk(stream, b"IEND", b"")

    @staticmethod
    def run_example(path):
        return subprocess.run(
            [sys.executable, str(ROOT / "examples/python/scan_image.py"), str(path)],
            cwd=path.parent, env=dict(os.environ, PYTHONPATH=""),
            capture_output=True, text=True, timeout=120)

    def test_valid_frame_above_pillow_soft_limit_scans_within_barry_limit(self):
        with tempfile.TemporaryDirectory(prefix="barry-example-range-") as directory:
            path = Path(directory) / "valid 90M pixels.png"
            self.write_white_png(path, 10000, 9000)
            run = self.run_example(path)
            self.assertEqual(run.returncode, 0, run.stderr)
            value = json.loads(run.stdout)
            self.assertEqual((value["width"], value["height"]), (10000, 9000))
            self.assertEqual(value["result"]["barcodes"], [])
            # The input is valid even if an unlimited scan reaches a built-in work cap.
            result = value["result"]
            self.assertIn(result["stop_reason"], ("complete", "work_limit"), result)
            self.assertIs(result["complete"], result["stop_reason"] == "complete")

    def test_frame_above_barry_pixel_limit_is_an_input_error(self):
        with tempfile.TemporaryDirectory(prefix="barry-example-range-") as directory:
            path = Path(directory) / "over 100M pixels.png"
            self.write_white_png(path, 10001, 10000)
            run = self.run_example(path)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(run.stdout, "")


if __name__ == "__main__":
    unittest.main()
