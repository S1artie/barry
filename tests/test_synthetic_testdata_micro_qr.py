# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Physical Micro QR writer tests, without a scanner or decoder."""
from collections import defaultdict
import unittest
from unittest.mock import patch

from barry_testdata import _qr_micro, _zint


_FORMAT_CLASSES = ((1, "DETECTION_ONLY"), (2, "L"), (2, "M"), (3, "L"),
                   (3, "M"), (4, "L"), (4, "M"), (4, "Q"))
_MODES = ("numeric", "alphanumeric", "byte", "kanji")


def _stream_prefix(matrix, mask, length):
    # ISO Micro QR starts in the lower-right two-column stripe, moving up.
    size = len(matrix)
    prefix = 0
    for i in range(length):
        y, x = size - 1 - i // 2, size - 1 - i % 2
        product = x * y
        parity = (y, y // 2 + x // 3, product % 2 + product % 3,
                  (y + x) % 2 + product % 3)[mask] % 2
        prefix = (prefix << 1) | (matrix[y][x] ^ (1 - parity))
    return prefix


class MicroQrFixtureTests(unittest.TestCase):
    def test_schedule_crosses_all_classes_masks_and_legal_modes(self):
        coverage = defaultdict(set)
        for index in range(128):
            with self.subTest(index=index):
                plan = _qr_micro.coverage(index)
                encoded = _qr_micro.scheduled(index, 19 + index)
                version, error = _FORMAT_CLASSES[index % 8]
                mask = (index // 8) % 4
                role = plan["payload_role"]
                coverage[(version, error, mask)].add(role)
                self.assertEqual((encoded.symbology, encoded.subtype, encoded.eci),
                                 ("QR_CODE", "MICRO_QR", False))
                self.assertEqual((encoded.version, encoded.error, encoded.mask), (version, error, mask))
                self.assertEqual(_qr_micro.format_metadata(encoded.matrix), (version, error, mask))
                self.assertEqual(len(encoded.matrix), 9 + 2 * version)
                self.assertEqual(encoded.payload_bytes, encoded.value.encode(encoded.encoding))
                self.assertEqual(encoded.encoding, "shift_jis" if role == "kanji" else "ascii")
                self.assertLessEqual(plan["length_bin"][0], len(encoded.value))
                self.assertLessEqual(len(encoded.value), plan["length_bin"][1])
                mode = _MODES.index(role)
                header_width = version - 1
                count_width = version + (2, 1, 1, 0)[mode]
                prefix = _stream_prefix(encoded.matrix, mask, header_width + count_width)
                self.assertEqual(prefix, (mode << count_width) | len(encoded.value))

        self.assertEqual(coverage, {
            (version, error, mask): set(_MODES[:{1: 1, 2: 2, 3: 4, 4: 4}[version]])
            for version, error in _FORMAT_CLASSES for mask in range(4)
        })
        self.assertEqual(_qr_micro.scheduled(127, 0), _qr_micro.scheduled(127, 0))

    def test_format_word_and_native_parameter_validation(self):
        # ISO/IEC 18004 Micro BCH words for M1, masks 0..3.
        for mask, expected in enumerate((0x4445, 0x4172, 0x4E2B, 0x4B1C)):
            matrix = _qr_micro.encode("01234", version=1, error="DETECTION_ONLY", mask=mask).matrix
            cells = [matrix[y][8] for y in range(1, 9)] + [matrix[8][x] for x in range(7, 0, -1)]
            self.assertEqual(sum(bit << i for i, bit in enumerate(cells)), expected)

        pristine = _qr_micro.encode("01", version=2, error="L", mask=0).matrix
        bad_bch = [list(row) for row in pristine]
        bad_bch[1][8] ^= 1
        with self.assertRaisesRegex(ValueError, "BCH"):
            _qr_micro.format_metadata(bad_bch)
        smaller = [row[:11] for row in pristine[:11]]
        with self.assertRaisesRegex(ValueError, "version disagrees"):
            _qr_micro.format_metadata(smaller)
        with patch.object(_zint, "encode", return_value=pristine):
            for error, mask in (("L", 1), ("M", 0)):
                with self.assertRaisesRegex(ValueError, "changed requested"):
                    _qr_micro.encode("01", version=2, error=error, mask=mask)

    def test_invalid_capacity_and_combination_fail_without_repair(self):
        for value, version, error in (("000000", 1, "DETECTION_ONLY"),
                                      ("X", 1, "DETECTION_ONLY"), ("1", 1, "L"),
                                      ("abcdef", 2, "L"), ("A", 3, "Q"),
                                      ("abcdefghijklmnop", 4, "L")):
            with self.subTest(version=version, error=error, value=value):
                with self.assertRaises(ValueError):
                    _qr_micro.encode(value, version=version, error=error, mask=0)
        with self.assertRaisesRegex(ValueError, "mask"):
            _qr_micro.encode("1", version=1, error="DETECTION_ONLY", mask=4)
