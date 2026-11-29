# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Conventional stacked-label behavior; no reader selects or grades layouts."""
from collections import Counter
from pathlib import Path
import random
import unittest
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from barry_testdata import _pdf417 as pdf, _zint


START = tuple(map(int, "11111111010101000"))
STOP = tuple(map(int, "111111101000101001"))


def modules(variant="full", columns=3, rows=8):
    """Structural logical modules, not a claimed encoded payload."""
    width = pdf.bit_width(variant, columns)
    end = STOP if variant == "full" else (1,)
    bits = START + (0,) * (width - len(START) - len(end)) + end
    return (bits,) * rows


class ConventionalPolicyTests(unittest.TestCase):
    def test_readable_balanced_deterministic_schedule(self):
        roles = [pdf.coverage(i) for i in range(1000)]
        self.assertEqual(Counter(r["variant"] for r in roles), {"full": 500, "compact": 500})
        for slot in range(10):
            self.assertEqual(Counter(r["variant"] for r in roles[slot::10]),
                             {"full": 50, "compact": 50})
        for variant in ("full", "compact"):
            selected = [r for r in roles if r["variant"] == variant]
            self.assertEqual({r["ecc"] for r in selected}, {2, 3, 4})
            self.assertEqual({r["row_height"] for r in selected}, {3, 4})
            self.assertEqual({r["role"] for r in selected}, {"digits", "text"})
        payloads = set()
        for i, role in enumerate(roles):
            self.assertEqual(role["policy_version"], 2)
            self.assertIsNone(role["rows"])
            self.assertIsNone(role["columns"])
            actual = pdf.scheduled_input(i, 101 + i)
            self.assertEqual(actual, pdf.scheduled_input(i, 101 + i, policy_version=2))
            payload, eci, encoding = actual
            self.assertTrue(24 <= len(payload) <= 96)
            self.assertTrue(all(32 <= b <= 126 for b in payload))
            self.assertEqual(payload, payload.strip())
            if role["role"] == "digits":
                self.assertTrue(payload.isdigit())
            self.assertIsNone(eci)
            self.assertEqual(encoding, "ascii")
            payloads.add(payload)
        self.assertGreater(len(payloads), 900)

    def test_policy_one_payload_and_micro_witness_schedule_stay_frozen(self):
        role = pdf.coverage(0, policy_version=1)
        self.assertEqual(role, {"policy_version": 1, "variant": "full", "rows": 3,
                                "columns": 2, "ecc": 0, "ecc_codewords": 2,
                                "row_height": 3, "data_codewords": 3, "role": "digits"})
        rng = random.Random("pdf417-payload-v1:123")
        expected = bytes(rng.choice(b"0123456789") for _ in range(rng.randint(1, 2)))
        self.assertEqual(pdf.scheduled_input(0, 123, policy_version=1), (expected, None, "ascii"))
        for cycle, (rows, columns, checks) in enumerate(pdf.MICRO_SIZES):
            role = pdf.coverage(cycle * 10, "MICROPDF417")
            self.assertEqual(role, pdf.coverage(cycle * 10, "MICROPDF417", policy_version=1))
            self.assertEqual((role["rows"], role["columns"], role["ecc_codewords"]),
                             (rows, columns, checks))
            self.assertEqual(role["witness_index"], cycle)
            self.assertEqual(role["role"], "size-witness")
        for i in range(340, 400):
            self.assertEqual(pdf.scheduled_input(i, 77, "MICROPDF417"),
                             pdf.scheduled_input(i, 77, "MICROPDF417", policy_version=1))

    def test_incompatible_and_boolean_policies_fail_before_encoding(self):
        with patch.object(pdf, "encode", side_effect=AssertionError("writer reached")):
            for name, versions in (("PDF417", (True, False, 0, 3, "2", 2.0)),
                                   ("MICROPDF417", (True, False, 0, 2, "1", 1.0))):
                for version in versions:
                    for method, args in ((pdf.coverage, (0, name)),
                                         (pdf.scheduled_input, (0, 7, name)),
                                         (pdf.scheduled, (0, 7, name))):
                        with self.subTest(name=name, version=version, method=method.__name__):
                            with self.assertRaises(ValueError):
                                method(*args, policy_version=version)


class AutomaticModuleTests(unittest.TestCase):
    def encode_modules(self, matrix, **options):
        with patch.object(_zint, "encode", return_value=matrix) as writer:
            symbol = pdf.encode(b"ORDINARY ASCII PAYLOAD 1234", **options)
            self.assertEqual(writer.call_count, 1)
            return symbol

    def test_unique_automatic_width_preserves_actual_dimensions_and_metadata(self):
        for variant in ("full", "compact"):
            for columns in (1, 3, 30):
                symbol = self.encode_modules(modules(variant, columns, 12), variant=variant)
                self.assertEqual((symbol.rows, symbol.columns), (12, columns))
                self.assertEqual(symbol.ecc, 2)
                self.assertEqual(symbol.bit_width, pdf.bit_width(variant, columns))
                self.assertEqual(pdf.metadata(symbol)["matrix_size"], [12, symbol.bit_width])

    def test_malformed_output_is_rejected_without_layout_retry(self):
        good = modules()
        missing_start = good[:4] + ((0,) + good[4][1:],) + good[5:]
        missing_stop = good[:5] + (good[5][:-1] + (0,),) + good[6:]
        bad_outputs = ((), ((),) * 8, ((0,),) * 8, (good[0][:-1],) * 8,
                       missing_start, missing_stop, modules(rows=2), modules(rows=91),
                       modules(columns=30, rows=32), modules(columns=1, rows=3),
                       good[:1] + modules(columns=4, rows=7))
        for matrix in bad_outputs:
            with self.subTest(matrix=matrix[:1]), self.assertRaises(ValueError):
                self.encode_modules(matrix)
        for options in ({"rows": 9}, {"columns": 4}, {"ecc": 8}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.encode_modules(good, **options)
        with self.assertRaises(ValueError):
            self.encode_modules(modules("compact"), variant="full")

    def test_warning_is_not_a_successful_automatic_layout(self):
        for detail in ("Warning 746: rows increased", "Error 999: failure"):
            with patch.object(_zint, "encode", side_effect=RuntimeError(detail)) as writer:
                with self.assertRaises(ValueError):
                    pdf.encode(b"ORDINARY ASCII PAYLOAD 1234")
                self.assertEqual(writer.call_count, 1)

    def test_micro_still_requires_explicit_legal_columns(self):
        with patch.object(_zint, "encode", side_effect=AssertionError("writer reached")):
            for options in ({}, {"columns": None}, {"columns": True}, {"columns": 5},
                            {"columns": 2, "rows": 8}, {"columns": 2, "ecc": 2}):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    pdf.encode(b"ABC", variant="micro", **options)


class ConventionalWriterTests(unittest.TestCase):
    def assert_structure(self, symbol):
        self.assertTrue(3 <= symbol.rows <= 90)
        self.assertTrue(1 <= symbol.columns <= 30)
        self.assertTrue(symbol.ecc_codewords + 2 <= symbol.rows * symbol.columns <= 928)
        self.assertEqual(len(symbol.matrix), symbol.rows)
        self.assertEqual(symbol.bit_width, pdf.bit_width(symbol.variant, symbol.columns))
        for row in symbol.matrix:
            self.assertEqual(len(row), symbol.bit_width)
            self.assertEqual(row[:17], START)
            self.assertEqual(row[-18:] if symbol.variant == "full" else row[-1:],
                             STOP if symbol.variant == "full" else (1,))

    def test_payload_sized_growth_and_bounded_padding(self):
        for variant in ("full", "compact"):
            capacities = []
            for length in (24, 48, 96):
                symbol = pdf.encode(b"A" * length, variant=variant, encoding="ascii")
                self.assert_structure(symbol)
                capacity = symbol.rows * symbol.columns
                capacities.append(capacity)
                # Uppercase text needs roughly one word per pair of characters;
                # allow a complete final row plus writer sizing/length overhead.
                self.assertLessEqual(capacity, length // 2 + symbol.ecc_codewords
                                     + max(symbol.rows, symbol.columns) + 8)
                self.assertEqual(symbol.payload_bytes, b"A" * length)
            self.assertEqual(capacities, sorted(capacities))
            self.assertGreater(capacities[-1], capacities[0])

    def test_scheduled_labels_have_legal_truthful_actual_structure(self):
        for index in range(30):
            role = pdf.coverage(index)
            symbol = pdf.scheduled(index, 700 + index)
            self.assert_structure(symbol)
            self.assertEqual(symbol.variant, role["variant"])
            self.assertEqual(symbol.row_height, role["row_height"])
            self.assertEqual(symbol.ecc, role["ecc"])
            self.assertEqual(symbol.payload_bytes, pdf.scheduled_input(index, 700 + index)[0])
            self.assertEqual(symbol.value, symbol.payload_bytes.decode("ascii"))
            self.assertEqual(pdf.metadata(symbol)["columns"], symbol.columns)

    def test_partial_explicit_constraints_preserve_requested_dimension(self):
        for variant in ("full", "compact"):
            symbol = pdf.encode(b"CONVENTIONAL ASCII PAYLOAD 1234", variant=variant, columns=4)
            self.assert_structure(symbol)
            self.assertEqual(symbol.columns, 4)
            symbol = pdf.encode(b"CONVENTIONAL ASCII PAYLOAD 1234", variant=variant, rows=12)
            self.assert_structure(symbol)
            self.assertEqual(symbol.rows, 12)

    def test_explicit_boundaries_and_exact_binary_eci_remain_supported(self):
        for variant in ("full", "compact"):
            for rows, columns, ecc in ((5, 1, 0), (3, 30, 2), (90, 10, 4), (32, 29, 8)):
                symbol = pdf.encode(b"A", variant=variant, rows=rows, columns=columns, ecc=ecc)
                self.assert_structure(symbol)
                self.assertEqual((symbol.rows, symbol.columns, symbol.ecc), (rows, columns, ecc))
            for payload, eci, encoding in ((b"\x00\xff\x80\x1d", None, None),
                                           ("é".encode("utf-8"), 26, "utf-8")):
                symbol = pdf.encode(payload, variant=variant, eci=eci, encoding=encoding)
                self.assert_structure(symbol)
                self.assertEqual(symbol.payload_bytes, payload)
                self.assertEqual((symbol.eci, symbol.encoding), (eci, encoding))
                self.assertEqual(symbol.value, payload.decode(encoding) if encoding else None)


if __name__ == "__main__":
    unittest.main()
