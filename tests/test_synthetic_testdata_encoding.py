# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent module and payload truth for the native developer writer."""
from __future__ import annotations
from collections import Counter

from dataclasses import FrozenInstanceError
import re
import unittest
from unittest.mock import patch

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from barry_testdata._encoding import LINEAR_SYMBOLOGIES, SUPPORTED_SYMBOLOGIES, encode, make_payload


def body_bits(encoded):
    """Expand module runs, excluding the two quiet runs."""
    return "".join(("1" if i % 2 == 0 else "0") * int(width)
                   for i, width in enumerate(encoded.runs[1:-1]))


def check_digit(data):
    # Independent left-to-right GTIN formula, not the native writer.
    first_weight = 3 if len(data) % 2 else 1
    total = sum(int(c) * (first_weight if i % 2 == 0 else 4 - first_weight)
                for i, c in enumerate(data))
    return str((10 - total % 10) % 10)


class SyntheticEncodingTests(unittest.TestCase):
    def test_developer_registry_without_loading_library(self):
        import barry.native as native
        with patch.object(native, "_load_library", side_effect=AssertionError("native startup")):
            self.assertEqual(set(SUPPORTED_SYMBOLOGIES), set(LINEAR_SYMBOLOGIES) |
                             {"QR_CODE", "DATA_MATRIX", "PDF417", "MICROPDF417", "AZTEC",
                              "MAXICODE", "GS1_DATABAR", "DOTCODE"})
            for symbology in LINEAR_SYMBOLOGIES:
                encoded = encode(symbology, make_payload(symbology, 0, 47))
                self.assertEqual(encoded.symbology, symbology)
                self.assertIsInstance(encoded.runs, tuple)
                self.assertTrue(all(type(width) is float and width > 0 for width in encoded.runs))
                self.assertEqual(len(encoded.runs) % 2, 1)
                with self.assertRaises(FrozenInstanceError):
                    encoded.value = "changed"
                with self.assertRaises(FrozenInstanceError):
                    encoded.runs = (1.0,)
                with self.assertRaises(TypeError):
                    encoded.runs[0] = 1.0
                with self.assertRaises(AttributeError):
                    getattr(encoded, "codewords")
                original = encoded.runs
                encode(symbology, make_payload(symbology, 1, 48))
                self.assertEqual(encoded.runs, original)

    def test_ean13_known_modules(self):
        encoded = encode("EAN_13", "4006381333931")
        # Leading 4 selects L G L L G G, followed by six right-side words.
        expected = ("101" "0001101" "0100111" "0101111" "0111101" "0001001" "0110011"
                    "01010" "1000010" "1000010" "1000010" "1110100" "1000010" "1100110" "101")
        self.assertEqual(body_bits(encoded), expected)
        self.assertEqual(len(expected), 95)
        self.assertEqual((encoded.runs[0], encoded.runs[-1]), (11, 7))

    def test_ean8_known_modules(self):
        encoded = encode("EAN_8", "96385074")
        expected = ("101" "0001011" "0101111" "0111101" "0110111" "01010"
                    "1001110" "1110010" "1000100" "1011100" "101")
        self.assertEqual(body_bits(encoded), expected)
        self.assertEqual(len(expected), 67)
        self.assertEqual((encoded.runs[0], encoded.runs[-1]), (7, 7))

    def test_numeric_leading_zeroes_are_exact_values(self):
        for symbology, value in (
            ("EAN_8", "00000000"),
            ("UPC_A", "000000000000"),
            ("UPC_E", "00000000"),
            ("ITF_14", "00000000000000"),
        ):
            with self.subTest(symbology=symbology):
                encoded = encode(symbology, value)
                self.assertEqual(encoded.value, value)
                self.assertEqual(encode(symbology, value).runs, encoded.runs)

    def test_upca_preserves_zero_and_modules(self):
        encoded = encode("UPC_A", "036000291452")
        expected = ("101" "0001101" "0111101" "0101111" "0001101" "0001101" "0001101"
                    "01010" "1101100" "1110100" "1100110" "1011100" "1001110" "1101100" "101")
        self.assertEqual(body_bits(encoded), expected)
        self.assertEqual(encoded.value, "036000291452")
        self.assertEqual((encoded.runs[0], encoded.runs[-1]), (9, 9))

    def test_upce_number_system_and_check_parity(self):
        # Explicit words transcribed from independently specified UPC-E fixtures.
        cases = (
            ("00123457", ("0100111", "0011001", "0011011", "0111101", "0011101", "0110001")),
            ("04252614", ("0011101", "0010011", "0111001", "0011011", "0101111", "0011001")),
            ("14252611", ("0100011", "0010011", "0111001", "0010011", "0000101", "0110011")),
        )
        for value, words in cases:
            with self.subTest(value=value):
                encoded = encode("UPC_E", value)
                self.assertEqual(body_bits(encoded), "101" + "".join(words) + "010101")
                self.assertEqual((encoded.runs[0], encoded.runs[-1]), (9, 7))
                self.assertEqual(encoded.value, value)

    def test_upce_all_expansion_branches(self):
        # Number system + six compressed digits -> independently expanded data.
        for compressed, expanded in (
            ("0123450", "01200000345"), ("0123451", "01210000345"),
            ("0123452", "01220000345"), ("0123453", "01230000045"),
            ("0123454", "01234000005"), ("0123455", "01234500005"),
            ("1123459", "11234500009"),
        ):
            with self.subTest(compressed=compressed):
                value = compressed + check_digit(expanded)
                self.assertEqual(encode("UPC_E", value).value, value)
                bad = value[:-1] + str((int(value[-1]) + 1) % 10)
                with self.assertRaises(ValueError):
                    encode("UPC_E", bad)

    def test_code39_literal_spaces_and_punctuation(self):
        encoded = encode("CODE_39", " A ")
        # '*' nwnnwnwnn, space nwwnnnwnn, 'A' wnnnnwnnw. No Mod43.
        words = ("nwnnwnwnn", "nwwnnnwnn", "wnnnnwnnw", "nwwnnnwnn", "nwnnwnwnn")
        expected = [10.0]
        for i, word in enumerate(words):
            if i:
                expected.append(1.0)
            expected.extend(2.0 if c == "w" else 1.0 for c in word)
        expected.append(10.0)
        self.assertEqual(encoded.runs, tuple(expected))
        punctuation = encode("CODE_39", "$%/+")
        self.assertEqual(punctuation.value, "$%/+")
        self.assertEqual(encode("CODE_39", "A" * 86).value, "A" * 86)

    def test_code39_digit_nine_has_the_canonical_seventh_wide_element(self):
        encoded = encode("CODE_39", "9")
        # Independent ISO narrow/wide vector: nnwwnnwnn. In particular the
        # seventh element is wide; the historical two-wide glyph is invalid.
        self.assertEqual(encoded.runs[11:20], (1., 1., 2., 2., 1., 1., 2., 1., 1.))

    def test_every_code39_data_and_guard_word_has_three_wide_six_narrow_runs(self):
        alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%"
        for character in alphabet:
            with self.subTest(character=character):
                encoded = encode("CODE_39", character)
                self.assertEqual(encoded.value, character)
                for offset in (1, 11, 21):
                    word = encoded.runs[offset:offset + 9]
                    self.assertEqual(Counter(word), {1.: 6, 2.: 3})
                self.assertEqual((encoded.runs[10], encoded.runs[20]), (1., 1.))

    def test_practical_code39_values_stay_frozen_when_digit_nine_rendering_is_corrected(self):
        # Retained phase-one count1000/seed0 campaign literals. None are looked
        # up from build/ or supplied by the current producer at test runtime.
        values = (
            (129686378037435406967050580416069212325, "PRT-ND43865"),
            (67038298942521778597023871401358288046, "LOT US55732370"),
            (247456818351120203546843715260770560462, "ASSET-9038797"),
            (125192854433911012730352000292630930264, "PRT-FF03627"),
            (131031516332851463483214186803194902782, "70092980125"),
            (279536065621504707066375620944351405522, "ASSET-9502802"),
        )
        for index, (seed, expected) in enumerate(values):
            with self.subTest(index=index):
                self.assertEqual(make_payload("CODE_39", index, seed), expected)
                encoded = encode("CODE_39", expected)
                self.assertEqual(encoded.value, expected)
                for position, character in enumerate(expected):
                    if character == "9":
                        offset = 11 + 10 * position
                        self.assertEqual(encoded.runs[offset:offset + 9],
                                         (1., 1., 2., 2., 1., 1., 2., 1., 1.))

    def test_code93_ascii_modules_and_mandatory_checks(self):
        # Independently specified dedicated shifts: NUL=%U, a=+A, LF=$J.
        # C=28 and K=13 (standard pattern 0x194); the final bar follows stop.
        expected = ("101011110" "111011010" "110010110" "100110010" "110101000"
                    "100100110" "100110100" "110101100" "110010100" "101011110" "1")
        encoded = encode("CODE_93", "\x00a\n")
        self.assertEqual(body_bits(encoded), expected)
        self.assertEqual(encoded.value, "\x00a\n")
        self.assertEqual(sum(encoded.runs[1:-1]), 91)
        # DEL=%T instead of LF=$J gives independently calculated C=40, K=1.
        self.assertEqual(body_bits(encode("CODE_93", "\x00a\x7f")),
                         "101011110" "111011010" "110010110" "100110010" "110101000"
                         "111011010" "110100110" "101101110" "101001000" "101011110" "1")

    def test_itf_hand_interleaving_and_type_distinction(self):
        expected = (10., 1., 1., 1., 1., 3., 1., 1., 3., 1., 1., 1., 1., 3., 3., 3., 1., 1., 10.)
        self.assertEqual(encode("ITF", "12").runs, expected)
        self.assertEqual(encode("ITF", "000012").value, "000012")
        self.assertEqual(encode("ITF", "10012345000018").value, "10012345000018")
        checked = encode("ITF_14", "10012345000017")
        self.assertEqual(checked.value, "10012345000017")
        # The raw row has only ITF guards/data, not Zint's raster bearer frame.
        self.assertEqual(checked.runs[1:5], (1., 1., 1., 1.))
        self.assertEqual(checked.runs[-4:-1], (3., 1., 1.))
        self.assertEqual(sum(checked.runs[1:-1]), 135)

    def test_code128_independent_module_controls(self):
        # Literal module widths transcribed from independent Code128 controls;
        # these assert symbol/byte truth, not an exposed encoder word stream.
        cases = (
            ("AB", ("211214", "111323", "131123", "411131", "2331112")),
            ("Hi", ("211214", "231113", "142112", "124112", "2331112")),
            ("012345", ("211232", "222122", "312131", "113123", "121142", "2331112")),
            ("\x00", ("211412", "111422", "111422", "2331112")),
            ("A\x00B", ("211412", "111323", "111422", "131123", "312113", "2331112")),
            ("\x80", ("211412", "311141", "111422", "312131", "2331112")),
            ("\xff", ("211214", "114131", "114113", "124211", "2331112")),
            ("(01)", ("211214", "132212", "123122", "123221", "221213", "321122", "2331112")),
        )
        for value, words in cases:
            with self.subTest(value=repr(value)):
                encoded = encode("CODE_128", value)
                expected_runs = tuple(float(width) for word in words for width in word)
                self.assertEqual(encoded.runs, (10., *expected_runs, 10.))
                self.assertEqual(encoded.value.encode("latin-1"), value.encode("latin-1"))

    def test_code128_literal_input_and_owned_runs(self):
        for value in (" A ", "\x00\xff ", "\\x00", "[01]123", "(01)123", "\x01A\xc1"):
            with self.subTest(value=repr(value)):
                encoded = encode("CODE_128", value)
                self.assertEqual(encoded.value, value)
                self.assertNotEqual(body_bits(encoded), body_bits(encode("CODE_128", "different")))
                self.assertEqual((encoded.runs[0], encoded.runs[-1]), (10., 10.))
        self.assertNotEqual(body_bits(encode("CODE_128", "\\x00")),
                            body_bits(encode("CODE_128", "\x00")))

    def test_native_linear_capacity_boundaries(self):
        for symbology, value in (
            ("CODE_39", "A" * 86),
            ("CODE_93", "A" * 123),
            ("CODE_93", "a" * 61 + "A"),
            ("ITF", "1" * 124),
            ("CODE_128", "A" * 101),
            ("CODE_128", "12" * 101),
        ):
            with self.subTest(symbology=symbology, length=len(value)):
                self.assertEqual(encode(symbology, value).value, value)
        for symbology, value in (
            ("CODE_39", "A" * 87),
            ("CODE_93", "A" * 124),
            ("CODE_93", "a" * 62),
            ("ITF", "1" * 126),
            ("ITF", "1" * 128),
            ("CODE_128", "A" * 102),
            ("CODE_128", "12" * 102),
            ("CODE_128", "A" * 128),
            ("CODE_128", "0" * 256),
            ("CODE_128", "\xff" * 257),
        ):
            with self.subTest(symbology=symbology, length=len(value)):
                with self.assertRaises(ValueError):
                    encode(symbology, value)

    def test_rejects_invalid_values_without_repair(self):
        cases = {
            "EAN_13": ("4006381333932", "400638133393", "0036000291452", "４006381333931"),
            "EAN_8": ("96385075", "9638507", "９6385074"),
            "UPC_A": ("036000291453", "03600029145", "０36000291452"),
            "UPC_E": ("20123457", "00123458", "0123457", "０0123457"),
            "CODE_39": ("", "a", "*", "A*B", "\x00"),
            "CODE_93": ("", "é"),
            "CODE_128": ("", "€"),
            "ITF": ("", "1", "123", "１２", "10012345000017"),
            "ITF_14": ("12", "10012345000018", "１００12345000017"),
        }
        for symbology, values in cases.items():
            for value in values:
                with self.subTest(symbology=symbology, value=repr(value)):
                    with self.assertRaises(ValueError):
                        encode(symbology, value)
        for symbology in ("ean_13", "Code11", "all", None, []):
            with self.assertRaises(ValueError):
                encode(symbology, "12")
        with self.assertRaises(ValueError):
            encode("ITF", 12)

    def test_generated_payloads_are_practical_valid_and_deterministic(self):
        shapes = {
            "CODE_39": r"(?:PRT-[A-Z]{2}[0-9]{4,6}|ASSET-[0-9]{6,9}|LOT [A-Z]{2}[0-9]{4,8}|[0-9]{6,12})",
            "CODE_93": r"(?:TRK-[0-9]{8,14}|AST-[A-Z]{2}[0-9]{5,8}|STK-[A-Z]{3}[0-9]{4,7}|[0-9]{8,16})",
            "CODE_128": r"(?:ORD-[0-9]{6,10}|SN-[A-Za-z]{2,4}[0-9]{6,10}|LOT-[A-Z]{2}[0-9]{6,8}|SKU-[A-Z]{3}[0-9]{4,8}|[0-9]{18,24})",
        }
        for symbology in LINEAR_SYMBOLOGIES:
            values, widths = set(), set()
            for index in range(400):
                seed = 1000 + index
                with self.subTest(symbology=symbology, index=index):
                    value = make_payload(symbology, index, seed)
                    self.assertEqual(value, make_payload(symbology, index, seed))
                    encoded = encode(symbology, value)
                    self.assertEqual(encoded.value, value)
                    self.assertTrue(all(32 <= ord(c) <= 126 for c in value))
                    self.assertEqual(value, value.strip())
                    self.assertTrue(any(c.isalnum() for c in value))
                    values.add(value)
                    widths.add(sum(encoded.runs))
                    if symbology in shapes:
                        self.assertIsNotNone(re.fullmatch(shapes[symbology], value))
                    elif symbology == "ITF":
                        self.assertIn(len(value), (8, 10, 12, 16, 18, 20))
                        self.assertTrue(value.isascii() and value.isdigit())
                    elif symbology == "UPC_E":
                        self.assertEqual(len(value), 8)
                        self.assertEqual(value[0], "0")
                        digits, last = value[1:6], value[6]
                        # Independent UPC-E expansion and canonical branch rules.
                        if last in "012":
                            expanded = "0" + digits[:2] + last + "0000" + digits[2:]
                        elif last == "3":
                            self.assertIn(digits[2], "3456789")
                            expanded = "0" + digits[:3] + "00000" + digits[3:]
                        elif last == "4":
                            self.assertIn(digits[3], "123456789")
                            expanded = "0" + digits[:4] + "00000" + digits[4]
                        else:
                            self.assertIn(digits[4], "123456789")
                            expanded = "0" + digits + "0000" + last
                        self.assertEqual(value[-1], check_digit(expanded))
                    else:
                        self.assertEqual(len(value), {"EAN_13": 13, "EAN_8": 8,
                                                      "UPC_A": 12, "ITF_14": 14}[symbology])
                        self.assertTrue(value.isascii() and value.isdigit())
                        self.assertEqual(value[-1], check_digit(value[:-1]))
                        if symbology == "EAN_13":
                            self.assertIn(value[:3], ("400", "500", "590", "690", "750", "800", "840"))
                        elif symbology == "UPC_A":
                            self.assertIn(value[0], "067")
                        elif symbology == "ITF_14":
                            self.assertIn(value[0], "12345678")
            self.assertGreater(len(values), 390)
            if symbology in (*shapes, "ITF"):
                self.assertGreater(len(widths), 3)

    def test_payload_families_follow_content_rng_not_camera_categories(self):
        from barry_testdata import _recipes, _scenes
        for symbology in LINEAR_SYMBOLOGIES:
            # The same content RNG must not select another family (or value)
            # merely because an index has another clean/degradation category.
            expected = make_payload(symbology, 0, 47)
            for index in range(30):
                self.assertEqual(make_payload(symbology, index, 47), expected)
        family_counts = {"CODE_39": 4, "CODE_93": 4, "CODE_128": 5}
        for symbology, count in family_counts.items():
            per_category = {category: set() for category in _scenes.CATEGORIES}
            for index, seeds in _recipes(symbology, 1000, 0):
                value = make_payload(symbology, index, seeds[0])
                family = "numeric" if value.isdigit() else re.split("[- ]", value)[0]
                per_category[_scenes.CATEGORIES[index % 10]].add(family)
            for category, families in per_category.items():
                with self.subTest(symbology=symbology, category=category):
                    self.assertEqual(len(families), count)
        self.assertEqual({make_payload("EAN_13", i, i)[:3] for i in range(400)},
                         {"400", "500", "590", "690", "750", "800", "840"})
        self.assertEqual({make_payload("UPC_A", i, i)[0] for i in range(400)}, set("067"))
        self.assertEqual({make_payload("UPC_E", i, i)[6] for i in range(400)}, set("0123456789"))
        self.assertEqual({make_payload("ITF_14", i, i)[0] for i in range(400)}, set("12345678"))
        self.assertEqual({len(make_payload("ITF", i, i)) for i in range(400)}, {8, 10, 12, 16, 18, 20})

    def test_payload_argument_validation(self):
        for index in (-1, True, 1.0):
            with self.assertRaises(ValueError):
                make_payload("EAN_13", index, 0)
        for seed in (True, 1.0, None):
            with self.assertRaises(ValueError):
                make_payload("EAN_13", 0, seed)


if __name__ == "__main__":
    unittest.main()
