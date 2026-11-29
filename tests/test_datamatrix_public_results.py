# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""ML-free public record field ordering and presentation contracts."""
import json
import unittest

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


from barry import DataMatrixInfo, DecodedBarcode, DecodingResult, QRInfo
from barry.results import barcode_payload_display, result_to_dict


class DataMatrixPublicResultsTests(unittest.TestCase):
    def test_available_text_is_verbatim_including_empty_nul_and_gs1(self):
        for text in ("", "00\x00\x1dABC", "é漢字"):
            with self.subTest(text=text):
                record = DecodedBarcode(text, "DATA_MATRIX", 2, 3, 22, 23,
                    (2., 3., 22., 3., 22., 23., 2., 23.), 1, 0, .01,
                    data_matrix_info=DataMatrixInfo(text.encode("utf-8"), True,
                        16, 16, -1, True, 3, 0, 1, 2, 42, False, 1, -1))
                self.assertEqual(record.text, text)
                self.assertTrue(record.data_matrix_info.has_text)
                self.assertEqual(barcode_payload_display(record), text)

    def test_binary_is_explicit_and_json_payload_is_lossless_integer_list(self):
        payload = bytes(range(256))
        record = DecodedBarcode("", "DATA_MATRIX", 2, 3, 22, 23,
            (2., 3., 22., 3., 22., 23., 2., 23.), 1, 0, .01,
            data_matrix_info=DataMatrixInfo(payload, False, 16, 16, -1, True, 3,
                                           0, 1, 2, 42, False, 1, -1))
        result = DecodingResult((record,), True, "complete", 1., 0.)
        value = json.loads(json.dumps(result_to_dict(result), allow_nan=False))
        actual = value["barcodes"][0]
        self.assertEqual(actual["text"], "")
        self.assertFalse(actual["data_matrix_info"]["has_text"])
        self.assertEqual(bytes(actual["data_matrix_info"]["payload_bytes"]), payload)

    def test_legacy_linear_positionals_and_required_typed_qr(self):
        args = ("\x00\x1dé", "CODE_128", 2, 3, 22, 23,
                (2., 3., 22., 3., 22., 23., 2., 23.), 2, 3, .01)
        linear = DecodedBarcode(*args)
        self.assertIsNone(linear.qr_info)
        self.assertIsNone(linear.data_matrix_info)
        self.assertEqual(barcode_payload_display(linear), args[0])
        qr = QRInfo(1, "L", 0, 0, 0, -1, -1, 0, -1, "MODEL_2")
        qr_args = ("QR", "QR_CODE", *args[2:7], 1, 0, args[-1])
        self.assertEqual(DecodedBarcode(*qr_args, qr).qr_info, qr)
        with self.assertRaisesRegex(ValueError, "QR barcode evidence"):
            DecodedBarcode(*args, qr)



if __name__ == "__main__":
    unittest.main()
