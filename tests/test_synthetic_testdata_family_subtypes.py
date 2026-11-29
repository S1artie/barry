# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

from collections import Counter
from hashlib import sha256
import unittest

from barry_testdata import _family_mix, _qr_model1


class FamilySubtypeFixtureTests(unittest.TestCase):
    def test_annex_m_pinned_sample_including_trailing_space(self):
        # ZXing-C++ commit 6a005487, test/samples/qrcode-1/qr-model-1.png.
        # Digest of 625 observed 0/1 bytes in row-major body order; no image redistribution.
        matrix = _qr_model1.matrix((("byte", "QR Code Model 1 "),), version=2, error="M", mask=5)
        self.assertEqual(sha256(bytes(bit for row in matrix for bit in row)).hexdigest(),
                         "9cac3c90fbc41ac373bf4d556b3819a48f81c1507168594511c81830fd2e566f")

    def test_annex_m_version_fourteen_numeric_capacity(self):
        self.assertEqual(len(_qr_model1.matrix((("numeric", "1" * 1167),), version=14, error="L", mask=4)), 73)
        with self.assertRaisesRegex(ValueError, "exceed selected capacity"):
            _qr_model1.matrix((("numeric", "1" * 1168),), version=14, error="L", mask=4)

    def test_exact_quotas_per_default_scene_slot_and_original_order_ranks(self):
        for family, subtype_counts in (("QR_CODE", {"MODEL_1": 15, "MODEL_2": 70, "MICRO_QR": 15}),
                                       ("PDF417", {"STANDARD": 70, "MICROPDF417": 30})):
            self.assertEqual(_family_mix.schedule(family, 0), ())
            one = "MODEL_2" if family == "QR_CODE" else "STANDARD"
            self.assertEqual(_family_mix.schedule(family, 1), ((one, 0),))
            for count, expected in ((20, [3, 14, 3] if family == "QR_CODE" else [14, 6]),
                                    (21, [3, 15, 3] if family == "QR_CODE" else [15, 6])):
                self.assertEqual(Counter(name for name, _ in _family_mix.schedule(family, count)),
                                 dict(zip(subtype_counts, expected, strict=True)))
            schedule = _family_mix.schedule(family, 1000)
            for slot in range(10):
                self.assertEqual(Counter(name for name, _ in schedule[slot::10]), subtype_counts)
            for name, quota in subtype_counts.items():
                self.assertEqual([rank for subtype, rank in schedule if subtype == name], list(range(quota * 10)))
