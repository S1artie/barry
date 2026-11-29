# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Real supplied decode: a camera buffer view, an external detector and a binary result."""
import unittest

import numpy as np

from barry import GrayFrame, Region, SymbologySelection
from barry.errors import OwnerError, RequestError
from barry.geometry import polygon_iou
from barry.native import NativeScanner
from barry_testdata._datamatrix import encode


class ApplicationFrameDecodeTests(unittest.TestCase):
    def test_binary_matrix_from_sliced_camera_plane_survives_reuse_and_close(self):
        # The public forward writer supplies modules only, never decoded geometry or text.
        symbol = encode(b"\x00\xff", rows=26, columns=26)
        left, top, pitch = 216, 136, 8
        right, bottom = left + symbol.columns * pitch, top + symbol.rows * pitch
        width, height = 640, 480
        pixels = np.full((height, width), 255, dtype=np.uint8)
        luma = (1 - np.asarray(symbol.matrix, dtype=np.uint8)) * 255
        pixels[top:bottom, left:right] = luma.repeat(pitch, axis=0).repeat(pitch, axis=1)
        packed = GrayFrame.packed(pixels.tobytes(), width=width, height=height)

        # The producer stores Y at every second byte and pads each inter-row gap.
        # End storage exactly at the last visible Y. The input view is read-only,
        # but the producer may overwrite all backing bytes as soon as we return.
        offset, step, stride = 11, 2, width * 2 + 19
        storage = bytearray(offset + (height - 1) * stride + (width - 1) * step + 1)
        camera = np.ndarray(pixels.shape, dtype=np.uint8, buffer=storage,
                            offset=offset, strides=(stride, step))
        camera[:] = pixels
        frame = GrayFrame.from_buffer(memoryview(camera).toreadonly(), width=width, height=height)
        storage[:] = bytes(len(storage))
        self.assertEqual(frame.gray_args, packed.gray_args)

        # Opposite windings denote the same body. The other detector proposal
        # extends outside the image and contains no barcode. Results are sparse.
        readable = Region.from_rect(left, top, right, bottom, width=width, height=height)
        reversed_quad = Region.from_quad((left, bottom, right, bottom, right, top, left, top),
                                         width=width, height=height)
        unread = Region.from_quad((-7, 0, 20, 0, 20, 20, -7, 20), width=width, height=height)
        self.assertEqual(readable, reversed_quad)
        self.assertEqual(unread.left, 0)
        self.assertIn(-7, unread.corners)

        only_matrix = SymbologySelection(("DATA_MATRIX",))
        with NativeScanner(max_participants=1) as scanner:
            reference = scanner.decode_regions_gray(*packed.gray_args, [readable], symbologies=only_matrix)
            bow_tie = Region(0, 0, 20, 20, (0, 0, 20, 20, 20, 0, 0, 20))
            with self.assertRaises(RequestError) as bad:
                scanner.decode_regions_gray(*frame.gray_args, [bow_tie], symbologies=only_matrix)
            self.assertEqual(bad.exception.code, "invalid_field")
            result = scanner.decode_regions_gray(*frame.gray_args, [unread, reversed_quad], symbologies=only_matrix)
            empty = scanner.decode_regions_gray(*frame.gray_args, [reversed_quad], symbologies=SymbologySelection(()))
            self.assertEqual((empty.complete, empty.stop_reason, empty.barcodes), (True, "complete", ()))

        self.assertEqual((result.complete, result.stop_reason, result.localization_ms), (True, "complete", 0))
        self.assertEqual(result.barcodes, reference.barcodes)
        record, = result.barcodes
        self.assertEqual((record.symbology, record.text_or_none, record.payload_bytes_or_none),
                         ("DATA_MATRIX", None, b"\x00\xff"))
        self.assertGreater(polygon_iou(record.corners, readable.corners), .9)
        with self.assertRaises(OwnerError) as closed:
            scanner.decode_regions_gray(*frame.gray_args, [readable])
        self.assertEqual(closed.exception.code, "closed")
