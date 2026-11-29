# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Verify the mixed PDF417 writer schedule without invoking a reader."""
from collections import Counter
from copy import deepcopy
import unittest

from barry_testdata import _pdf417 as pdf


class MixedPdf417Tests(unittest.TestCase):
    def test_standard_uses_the_unchanged_full_compact_schedule(self):
        roles = [pdf.mixed_coverage(rank, "STANDARD") for rank in range(700)]
        self.assertEqual(Counter(role["variant"] for role in roles), {"full": 350, "compact": 350})
        for rank, role in enumerate(roles):
            self.assertEqual(role, {**pdf.coverage(rank), "subtype": "STANDARD"})
        for rank in (0, 1, 9, 10):
            legacy = pdf.scheduled(rank, 47)
            mixed = pdf.mixed_scheduled(rank, 47, "STANDARD")
            self.assertEqual(pdf.mixed_metadata(mixed), {**pdf.metadata(legacy), "subtype": "STANDARD"})
            self.assertEqual(pdf.label_geometry(mixed, 110), pdf.label_geometry(legacy, 110))

    def test_micro_starts_with_each_authenticated_witness_once(self):
        catalog = pdf.witness_catalog()
        for rank, witness in enumerate(catalog["witnesses"]):
            with self.subTest(rank=rank):
                legacy_index = 10 * rank + rank % 10
                role = pdf.mixed_coverage(rank, "MICROPDF417", catalog=catalog)
                self.assertEqual(role, {**pdf.coverage(legacy_index, "MICROPDF417", catalog=catalog),
                                        "subtype": "MICROPDF417"})
                self.assertEqual(role["witness_index"], rank)
                mixed = pdf.mixed_scheduled(rank, 47, "MICROPDF417", catalog=catalog)
                self.assertEqual((mixed.symbology, mixed.subtype, mixed.variant),
                                 ("PDF417", "MICROPDF417", "micro"))
                self.assertEqual((mixed.rows, mixed.columns, mixed.ecc_codewords),
                                 (witness["rows"], witness["columns"], witness["ecc_codewords"]))
                self.assertEqual(mixed.payload_bytes.hex(), witness["payload_hex"])
                self.assertEqual(pdf.matrix_sha256(mixed.matrix), witness["matrix_sha256"])
                self.assertEqual(mixed.row_height, role["row_height"])
                self.assertEqual(mixed.quiet_modules, 1)

        corrupt = deepcopy(catalog)
        corrupt["witnesses"][0]["matrix_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "size witness changed"):
            pdf.mixed_scheduled(0, 47, "MICROPDF417", catalog=corrupt)

    def test_remaining_micro_preserves_all_payload_roles_and_geometry(self):
        seen = set()
        for rank in range(34, 300):
            with self.subTest(rank=rank):
                legacy_index = 340 + rank - 34
                role = pdf.mixed_coverage(rank, "MICROPDF417")
                self.assertEqual(role, {**pdf.coverage(legacy_index, "MICROPDF417"),
                                        "subtype": "MICROPDF417"})
                self.assertIsNone(role["witness_index"])
                if role["role"] in seen:
                    continue
                seen.add(role["role"])
                legacy = pdf.scheduled(legacy_index, 47, "MICROPDF417")
                mixed = pdf.mixed_scheduled(rank, 47, "MICROPDF417")
                self.assertEqual(pdf.mixed_metadata(mixed),
                                 {**pdf.metadata(legacy), "symbology": "PDF417", "subtype": "MICROPDF417"})
                self.assertEqual(pdf.label_geometry(mixed, 110), pdf.label_geometry(legacy, 110))
        self.assertEqual(seen, set(pdf.ROLES))

    def test_invalid_subtype_and_local_rank_are_rejected(self):
        for rank, subtype in ((False, "STANDARD"), (-1, "MICROPDF417"), (0, "PDF417")):
            with self.subTest(rank=rank, subtype=subtype):
                with self.assertRaises(ValueError):
                    pdf.mixed_coverage(rank, subtype)
                with self.assertRaises(ValueError):
                    pdf.mixed_scheduled(rank, 47, subtype)
