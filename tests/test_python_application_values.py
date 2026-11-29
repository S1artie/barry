# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Public application values; real-native window parity runs separately."""
from array import array
from dataclasses import FrozenInstanceError, replace
import json
import math
import os
from pathlib import Path
import sys
import unittest

import barry
from barry.errors import BackendError, BackendResponseError, OwnerError, RequestError, RequestTypeError
from barry.results import barcode_payload_display, result_to_dict


class ApplicationValuesTests(unittest.TestCase):
    def test_packed_identity_and_checked_pitch_snapshot_from_readonly_alias(self):
        packed = b"abcd"
        frame = barry.GrayFrame.packed(packed, width=2, height=2)
        self.assertIs(frame.pixels, packed)
        self.assertIs(barry.GrayFrame.from_buffer(packed, width=2, height=2).pixels, packed)
        parent = bytearray(b"xxab--cdzz")
        for end in (8, 10):  # Exactly the required extent or surplus accessible bytes.
            view = memoryview(parent)[2:end].toreadonly()
            window = barry.GrayFrame.from_buffer(view, width=2, height=2, stride=4)
            view.release()
            self.assertEqual(window.gray_args, (b"ab--cd", 2, 2, 4))
        parent[:] = b"0123456789"
        self.assertEqual(window.pixels, b"ab--cd")
        with self.assertRaises(FrozenInstanceError):
            window.stride = 2
        with self.assertRaises(RequestError) as caught:
            barry.GrayFrame.from_buffer(memoryview(parent)[2:7], width=2, height=2, stride=4)
        self.assertEqual((caught.exception.operation, caught.exception.field), ("GrayFrame.from_buffer", "source"))

    def test_2d_snapshots_pack_visible_pixels_in_logical_row_order(self):
        import numpy as np  # Test-only producer; the installed raw package does not import NumPy.
        source = np.arange(30, dtype=np.uint8).reshape(5, 6)
        for view in (source[::2, 1:6:2], source[::2, 1:6:2].T, source.T):
            expected = bytes(int(byte) for row in view for byte in row)
            frame = barry.GrayFrame.from_buffer(view, width=view.shape[1], height=view.shape[0])
            self.assertEqual(frame.gray_args, (expected, view.shape[1], view.shape[0], view.shape[1]))
        source.fill(200)
        self.assertEqual(frame.pixels, expected)
        for view, pitch in ((source[:, ::-1], None), (np.broadcast_to(source[:1], (5, 6)), None),
                            (np.broadcast_to(source[:, :1], (5, 6)), None), (source, 6)):
            with self.subTest(strides=view.strides, pitch=pitch), self.assertRaises(RequestError):
                barry.GrayFrame.from_buffer(view, width=6, height=5, stride=pitch)
        with self.assertRaises(RequestError):
            barry.GrayFrame.from_buffer(source, width=5, height=6)

    def test_invalid_exporter_format_layout_dimensions_and_storage(self):
        for source in (array('b', [1, 2, 3, 4]), array('H', [0, 0, 0, 0]), memoryview(b"abcd")[::-1],
                       memoryview(b"abcde")[::2], memoryview(b"abcd").cast('B', (2, 2, 1))):
            with self.subTest(source=source), self.assertRaises(RequestError) as caught:
                barry.GrayFrame.from_buffer(source, width=1, height=1)
            self.assertEqual(caught.exception.code, "invalid_field")
        for width, height, stride in ((True, 1, 1), (1, 0, 1), (1, 65536, 1), (10001, 10000, 10001),
                                      (2, 1, 1), (1, 1, sys.maxsize + 1), (1, 3, sys.maxsize)):
            with self.subTest(width=width, height=height, stride=stride), self.assertRaises(RequestError):
                barry.GrayFrame(b"ab", width, height, stride)

        class NotPixels:
            def __len__(self):
                raise AssertionError("borrowed bytes type must be checked before length")

        with self.assertRaises(RequestTypeError) as caught:
            barry.GrayFrame(NotPixels(), 1, 1, 1)
        self.assertIsInstance(caught.exception, TypeError)
        self.assertEqual(caught.exception.code, "invalid_field")

    def test_rejects_indirect_unsigned_2d_rows(self):
        # CPython's real PEP 3118 indirect exporter, without dereferencing
        # pointers or fabricating a Py_buffer by hand in the test.
        try:
            from _testbuffer import ND_PIL, ndarray
        except ImportError:
            self.skipTest("this Python installation lacks the optional indirect-buffer test exporter")
        rows = ndarray([1, 2, 3, 4], shape=[2, 2], format='B', flags=ND_PIL)
        with memoryview(rows) as view:
            self.assertEqual(view.tolist(), [[1, 2], [3, 4]])
            self.assertTrue(any(offset >= 0 for offset in view.suboffsets))
            with self.assertRaises(RequestError) as caught:
                barry.GrayFrame.from_buffer(view, width=2, height=2)
        self.assertEqual((caught.exception.code, caught.exception.field), ("invalid_field", "source"))

    def test_region_factories_snapshot_winding_without_clipping_corners(self):
        clockwise = (1., -1.5, 5.25, 1., 3., 6., -2., 3.)
        reverse = [-2., 3., 3., 6., 5.25, 1., 1., -1.5]
        region = barry.Region.from_quad(reverse, width=6, height=5)
        reverse.clear()
        self.assertEqual(region, barry.Region(0, 0, 6, 5, clockwise))
        self.assertEqual(barry.Region.from_quad(clockwise, width=6, height=5), region)
        self.assertEqual(barry.Region.from_rect(-2., .25, 3.25, 2., width=5, height=3),
                         barry.Region(0, 0, 4, 2, (-2., .25, 3.25, .25, 3.25, 2., -2., 2.)))
        for corners in ((0, 0, 2, 2, 0, 2, 2, 0), (0, 0, 1, 1, 2, 2, 3, 3), (0, 0, 1e-6, 0, 1e-6, 1e-6, 0, 1e-6),
                        (0, 0, 1e308, 0, 1e308, 1e308, 0, 1e308), (0, 0, math.nan, 0, 2, 2, 0, 2),
                        (0, 0, True, 0, 1, 2, 0, 2), clockwise[:-1]):
            with self.subTest(corners=corners), self.assertRaises(RequestError) as caught:
                barry.Region.from_quad(corners, width=3, height=4)
            self.assertEqual(caught.exception.field, "corners")
        for rect in ((2, 0, 1, 3), (0, 1, 3, 1), (-5, 0, -2, 3)):
            with self.subTest(rect=rect), self.assertRaises(RequestError):
                barry.Region.from_rect(*rect, width=4, height=4)

    @staticmethod
    def barcode(family, text, **info):
        return barry.DecodedBarcode(text, family, 0, 0, 2, 2, (0., 0., 2., 0., 2., 2., 0., 2.),
                                    2 if family == 'GS1_DATABAR' else 1,
                                    3 if family == 'GS1_DATABAR' else 0, 0., **info)

    def test_exact_binary_projections_including_missing_or_inactive_arm(self):
        raw = b"\x00\xff"
        dm = barry.DataMatrixInfo(raw, False, 16, 16, -1, False, 0, 0, -1, 0, -1, False, 0, -1)
        pdf = barry.Pdf417Info(raw, False, 'micro', 11, 1, None, 7, 0, None, (), False, None)
        aztec = barry.AztecInfo(raw, False, True, 2, 8, 0, 0, (), False, False, -1, 0, b'')
        maxi = barry.MaxiCodeInfo(raw, False, 4, None, None, None, 0, 0, ((0, 999),), -1, 0)
        dot = barry.DotCodeInfo(raw, False, 13, 12, 3, 0, False, False, None, (), None, None)
        for family, field, info in (("DATA_MATRIX", "data_matrix_info", dm), ("PDF417", "pdf417_info", pdf),
                                    ("AZTEC", "aztec_info", aztec), ("MAXICODE", "maxicode_info", maxi),
                                    ("DOTCODE", "dotcode_info", dot)):
            with self.subTest(family=family):
                row = self.barcode(family, '', **{field: info})
                self.assertIsNone(row.text_or_none)
                self.assertIs(row.payload_bytes_or_none, raw)
                self.assertEqual(barcode_payload_display(row), 'Binary (2 bytes): 00ff')
                empty = self.barcode(family, '', **{field: replace(info, payload_bytes=b'', has_text=True)})
                self.assertEqual((empty.text_or_none, empty.payload_bytes_or_none), ('', b''))
        missing = self.barcode('AZTEC', 'not authoritative', data_matrix_info=dm)
        self.assertEqual((missing.text_or_none, missing.payload_bytes_or_none), (None, None))
        qr = self.barcode('QR_CODE', 'QR', qr_info=barry.QRInfo(1, 'L', 0, 0, 0, -1, -1, 0, -1, 'MODEL_2'),
                          data_matrix_info=dm)
        self.assertEqual((qr.text_or_none, qr.payload_bytes_or_none, barcode_payload_display(qr)), ('QR', None, 'QR'))
        gs = self.barcode('DOTCODE', 'A\x1dB', dotcode_info=replace(dot, has_text=True, payload_bytes=b'A\x1dB'))
        self.assertEqual((gs.text_or_none, gs.payload_bytes_or_none, barcode_payload_display(gs)),
                         ('A\x1dB', b'A\x1dB', 'A<GS>B'))

    def test_databar_packets_and_four_independent_presenter_outcomes(self):
        text = '10ABC\x1d21XYZ'
        details = barry.DataBarInfo('EXPANDED', 1, 'CC_B', 5, 6,
                                    (barry.DataBarPacket(']e1', b'91A'), barry.DataBarPacket(']e2', b'\x00\xff')))
        record = self.barcode('GS1_DATABAR', text, data_bar_info=details)
        self.assertEqual((record.text_or_none, record.payload_bytes_or_none), (text, None))
        # Presenter inputs, not scan/timeout observations.
        for complete, reason in ((True, 'complete'), (False, 'deadline')):
            for records in ((), (record,)):
                result = barry.DecodingResult(records, complete, reason, 1., 0.)
                doc = json.loads(json.dumps(result_to_dict(result)))
                self.assertEqual((doc['complete'], doc['stop_reason'], len(doc['barcodes'])),
                                 (complete, reason, len(records)))
                if records:
                    row, = doc['barcodes']
                    self.assertEqual(row['text'], text)
                    self.assertNotIn('text_or_none', row)
                    self.assertNotIn('payload_bytes_or_none', row)
                    self.assertEqual(row['data_bar_info']['extra_packets'], [
                        {'identifier': ']e1', 'bytes': [57, 49, 65]}, {'identifier': ']e2', 'bytes': [0, 255]}])

    def test_selection_snapshots_and_typed_recovery(self):
        supplied = ['PDF417', 'CODE_39', 'PDF417']
        selection = barry.SymbologySelection(iter(supplied), pdf417_subtypes=iter(['MICROPDF417']))
        supplied.clear()
        self.assertEqual(selection.enabled, ('CODE_39', 'PDF417'))
        self.assertEqual(selection.pdf417_subtypes, ('MICROPDF417',))
        self.assertNotEqual(barry.SymbologySelection((), qr_subtypes=()), barry.SymbologySelection(()))
        with self.assertRaises(RequestError) as caught:
            barry.SymbologySelection((), qr_subtypes=['MICROPDF417'])
        self.assertIsInstance(caught.exception, ValueError)
        self.assertEqual((caught.exception.code, caught.exception.operation, caught.exception.field),
                         ('invalid_field', 'SymbologySelection', 'qr_subtypes'))
        self.assertIn('MICRO_QR', caught.exception.expected)
        path = Path('/opt/barry/libbarry.so')
        mismatch = BackendError('incompatible', operation='inspect_backend', code='abi_mismatch',
                                field='abi_version', path=path, platform_key='linux-x86_64', expected=14, observed=13)
        self.assertEqual((mismatch.field, mismatch.expected, mismatch.observed, mismatch.path, mismatch.platform_key),
                         ('abi_version', 14, 13, path, 'linux-x86_64'))
        for exc, code in ((mismatch, 'abi_mismatch'), (OwnerError('closed', operation='scan_gray', code='closed'), 'closed'),
                          (BackendResponseError('malformed', operation='scan_gray'), 'invalid_response')):
            self.assertIsInstance(exc, RuntimeError)
            self.assertEqual(exc.code, code)


@unittest.skipUnless(os.environ.get('BARRY_TEST_BACKEND') == 'rust', 'requires the selected native product')
class ApplicationFrameNativeTests(unittest.TestCase):
    def test_offset_padded_frame_and_partial_external_proposal_list(self):
        from fixtures import render
        from barry.native import NativeScanner
        image, corners = render('9780201379624', 1.5, 17, size=(281, 211), center=(140, 105))
        width, height = image.size
        pixels = image.tobytes()
        packed = barry.GrayFrame.packed(pixels, width=width, height=height)
        stride, offset = width + 9, 5
        parent = bytearray(offset + (height - 1) * stride + width)
        for y in range(height):
            parent[offset+y*stride:offset+y*stride+width] = pixels[y*width:(y+1)*width]
        crop = barry.GrayFrame.from_buffer(memoryview(parent)[offset:], width=width, height=height, stride=stride)
        parent[:] = bytes(len(parent))
        unread = barry.Region.from_rect(-2, 1, 5, 8, width=width, height=height)
        readable = barry.Region.from_quad(corners, width=width, height=height)
        from barry.images import frame_from_pillow
        import numpy as np
        backing = np.zeros((height, 2 * width), dtype=np.uint8)
        sliced = backing[:, 1::2]
        sliced[:] = np.asarray(image)
        array_frame = barry.GrayFrame.from_buffer(sliced, width=width, height=height)
        pillow_frame = frame_from_pillow(image)
        image.close()
        backing.fill(255)
        selection = barry.SymbologySelection(('EAN_UPC',), barry.EanUpcOptions(('EAN_13',)))
        with NativeScanner(max_participants=1) as scanner:
            first = scanner.scan_gray(*packed.gray_args, symbologies=selection)
            cropped = scanner.scan_gray(*crop.gray_args, symbologies=selection)
            self.assertEqual(first.barcodes, cropped.barcodes)
            for frame in (array_frame, pillow_frame):
                self.assertEqual(frame.gray_args, packed.gray_args)
                self.assertEqual(scanner.scan_gray(*frame.gray_args, symbologies=selection).barcodes, first.barcodes)
            found = scanner.find_regions_gray(*crop.gray_args, symbologies=selection)
            decoded = scanner.decode_regions_gray(*crop.gray_args, found.regions, symbologies=selection)
            self.assertEqual(decoded.localization_ms, 0.)
            with self.assertRaises(RequestError):
                scanner.decode_regions_gray(*crop.gray_args, [barry.Region(0, 0, 1, 1, (0, 0)*4)])
            supplied = scanner.decode_regions_gray(*crop.gray_args, [unread, readable], symbologies=selection)
            # Factory geometry must be drawable. Direct supplied decode still ignores bounds.
            outside = barry.Region(-4, -4, -2, -2, (-4., -4., -2., -4., -2., -2., -4., -2.))
            self.assertFalse(scanner.decode_regions_gray(*crop.gray_args, [outside], symbologies=selection).barcodes)
        self.assertEqual(supplied.localization_ms, 0.)
        for result in (first, cropped, decoded, supplied):
            self.assertTrue(result.complete)
            self.assertEqual([row.text_or_none for row in result.barcodes], ['9780201379624'])
