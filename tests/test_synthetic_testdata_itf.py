# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

from collections import Counter
import hashlib
from itertools import groupby
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from barry_testdata import _itf, _itf_named, _json_bytes, default_count, generate, load
from barry_testdata.special_cases import case_ids, generate_special_cases, load_special_cases


IATA = "IATA_2_OF_5"
WRITERS = {"STANDARD": (3, 0), IATA: (4, 0), "ITF_14": (89, None)}


def _snapshot(root):
    return {file.relative_to(root): (hashlib.sha256(file.read_bytes()).hexdigest(), file.stat().st_mtime_ns)
            for file in root.rglob("*") if file.is_file()}


def _row(image, y):
    with image.crop((0, y, image.width, y + 1)) as line:
        return line.tobytes()


class ItfFixtureTests(unittest.TestCase):
    def test_default_schedule_rotates_frozen_subtypes(self):
        count = default_count("ITF")
        self.assertEqual(count, 1000)
        first = ["STANDARD"] * 20
        for i in (2, 9, 16):
            first[i] = IATA
        for i in (5, 12, 19):
            first[i] = "ITF_14"
        actual = [_itf.coverage(i) for i in range(count)]
        self.assertEqual(Counter(actual), {"STANDARD": 700, IATA: 150, "ITF_14": 150})
        for start in range(0, count, 20):
            shift = start // 20 % 20
            self.assertEqual(actual[start:start + 20], first[shift:] + first[:shift])
        for slot in range(10):
            self.assertEqual(set(actual[slot::10]), WRITERS.keys())
        for name in (IATA, "ITF_14"):
            with self.assertRaisesRegex(ValueError, "symbology"):
                default_count(name)

    def _assert_cohort(self, root, count, standard):
        manifest = json.loads((root / "manifest.json").read_bytes())
        contract = manifest["contract"]
        self.assertEqual((contract["symbology"], contract["generator_version"], contract["count"],
                          contract["seed"], contract["generation_profile"]["input"]["profile_version"]),
                         ("ITF", 16, count, 0, 5))
        self.assertEqual((contract["linear_encoder"]["version"], contract["linear_encoder"]["upstream_version"]),
                         ("1.2.2", "2.15.0"))
        entries = manifest["entries"]
        self.assertEqual([entry["index"] for entry in entries], list(range(count)))
        tallies = Counter()
        for index, (entry, sample) in enumerate(zip(entries, load(root), strict=True)):
            sidecar = json.loads(sample.reference_path.read_bytes())
            code, = sample.barcodes
            obj, = sidecar["objects"]
            encoding = sidecar["recipe"]["parameters"]["encoding"]
            value, subtype = obj["value"], obj["itf_subtype"]
            self.assertEqual((sidecar["index"], sample.reference_path, sample.image_path),
                             (index, root / entry["reference"], root / entry["image"]))
            self.assertEqual((code.symbology, code.value, code.itf_subtype, code.region.corners),
                             ("ITF", value, subtype, tuple(obj["corners"])))
            self.assertEqual((encoding["symbology"], encoding["value"], encoding["subtype"],
                              encoding["writer_id"], encoding["option_2"]), ("ITF", value, subtype, *WRITERS[subtype]))
            self.assertRegex(value, r"\A[0-9]+\Z")
            self.assertEqual(encoding["writer_input"], value[:-1] if subtype == "ITF_14" else value)
            if subtype == IATA:
                self.assertIn(len(value), range(7, 13))
                expected_runs = 10 * len(value) + 9
            else:
                self.assertEqual(len(value) % 2, 0)
                expected_runs = 5 * len(value) + 9
            self.assertEqual(len(encoding["runs"]), expected_runs)
            tallies[subtype] += 1
        self.assertEqual(tallies, {"STANDARD": standard, IATA: 3, "ITF_14": 3})

    def test_twenty_images_are_worker_deterministic_and_reuse_is_nonmutating(self):
        with TemporaryDirectory() as temp:
            serial = generate("ITF", 20, seed=0, workers=1, output_dir=Path(temp) / "serial")
            parallel = generate("ITF", 20, seed=0, workers=2, output_dir=Path(temp) / "parallel")
            self.assertEqual(serial.name, parallel.name)
            self._assert_cohort(serial, 20, 14)
            self._assert_cohort(parallel, 20, 14)
            before = _snapshot(serial)
            self.assertEqual({file: state[0] for file, state in before.items()},
                             {file: state[0] for file, state in _snapshot(parallel).items()})
            self.assertEqual(generate("ITF", 20, seed=0, workers=2, output_dir=Path(temp) / "serial"), serial)
            self.assertEqual(_snapshot(serial), before)

    def test_explicit_count_twenty_one_is_not_rounded(self):
        with TemporaryDirectory() as temp:
            self._assert_cohort(generate("ITF", 21, seed=0, workers=1, output_dir=temp), 21, 15)

    def test_rehashed_subtype_or_runs_cannot_redefine_source_truth(self):
        with TemporaryDirectory() as temp:
            root = generate("ITF", 3, seed=0, workers=1, output_dir=temp)
            truth = load(root)
            manifest_path = root / "manifest.json"
            manifest_bytes = manifest_path.read_bytes()
            manifest = json.loads(manifest_bytes)
            entry = manifest["entries"][2]
            reference_path = root / entry["reference"]
            reference_bytes = reference_path.read_bytes()
            for mutation, error in (("subtype", "invalid scheduled ITF digits or subtype"),
                                    ("runs", "inconsistent recipe encoding")):
                with self.subTest(mutation=mutation):
                    reference = json.loads(reference_bytes)
                    if mutation == "subtype":
                        reference["objects"][0]["itf_subtype"] = "STANDARD"
                    else:
                        reference["recipe"]["parameters"]["encoding"]["runs"][7] = 2
                    modified = _json_bytes(reference)
                    reference_path.write_bytes(modified)
                    entry["reference_sha256"] = hashlib.sha256(modified).hexdigest()
                    manifest_path.write_bytes(_json_bytes(manifest))
                    before = _snapshot(root)
                    with self.assertRaisesRegex(ValueError, error):
                        load(root)
                    with self.assertRaisesRegex(ValueError, error):
                        generate("ITF", 3, seed=0, workers=1, output_dir=temp)
                    self.assertEqual(_snapshot(root), before)
            manifest_path.write_bytes(manifest_bytes)
            reference_path.write_bytes(reference_bytes)
            self.assertEqual(load(root), truth)

    def test_literal_iata_capacity_vectors_match_the_independent_writer(self):
        for (value, runs), length, count in zip(_itf_named.IATA_RUN_WITNESSES, (79, 80, 81),
                                                (799, 809, 819), strict=True):
            with self.subTest(length=length):
                self.assertEqual((len(value), len(runs)), (length, count))
                self.assertEqual((runs[:5], runs[-4:]), ((10, 1, 1, 1, 1), (3, 1, 1, 10)))
                self.assertEqual(set(runs[6:-4:2]), {1})
                for first in range(5, len(runs) - 4, 10):
                    self.assertEqual(runs[first:first + 10:2].count(3), 2)
                # 81 physical digits require the writer to append a displayed check.
                add_check = length == 81
                encoded = _itf.encode(IATA, value[:-1] if add_check else value, print_check_digit=add_check)
                self.assertEqual((encoded.value, encoded.runs), (value, runs))

    def test_named_control_pixels_and_separate_decode_localization_truth(self):
        positives = {
            "itf-iata-00123": (IATA, "00123"), "itf-iata-reversed": (IATA, "00123"),
            "itf-iata-oblique": (IATA, "00123"), "itf-iata-single-digit": (IATA, "7"),
            "itf-iata-even-length": (IATA, "0012"), "itf-iata-gtin-lookalike": (IATA, "10012345000017"),
            "itf-standard-bad-check14": ("STANDARD", "10012345000018"),
            "itf-valid-itf14": ("ITF_14", "10012345000017"), "itf-iata-printed-check": (IATA, "001236"),
        }
        malformed = {"itf-iata-bad-guard": (1, 3), "itf-iata-wide-space": (6, 3),
                     "itf-iata-bad-bar-count": (9, 1)}
        cropped, single = "itf-iata-cropped-quiet", "itf-iata-single-row"
        negatives = (*malformed, cropped, single)
        with TemporaryDirectory() as temp:
            root = generate_special_cases("ITF", output_dir=temp)
            cases = {case.case_id: case.sample for case in load_special_cases(root)}
            self.assertEqual(tuple(cases), case_ids("ITF"))
            self.assertEqual(tuple(cases), (*positives, *negatives, "itf-nearby-qr", "itf-independent-bodies"))
            for case_id, expected in positives.items():
                code, = cases[case_id].barcodes
                self.assertEqual((code.itf_subtype, code.value), expected)
                self.assertEqual(code.payload_bytes, expected[1].encode("ascii"))
            for case_id in negatives:
                sample = cases[case_id]
                reference = json.loads(sample.reference_path.read_bytes())
                self.assertEqual(sample.barcodes, ())
                self.assertEqual(len(reference["decode_corners"]), 1)
                self.assertEqual(reference["localization_corners"],
                                 [] if case_id == single else reference["decode_corners"])
            selected = cases["itf-iata-printed-check"]
            witness, = json.loads(selected.reference_path.read_bytes())["required_metadata"]["itf_prints"]
            self.assertEqual((witness["writer_id"], witness["writer_input"], witness["option_2"], witness["value"]),
                             (4, "00123", 1, "001236"))
            mixed = cases["itf-nearby-qr"].barcodes
            self.assertEqual([(code.symbology, code.itf_subtype, code.value) for code in mixed],
                             [("ITF", IATA, "00123"), ("QR_CODE", None, "ITF-NEARBY-QR")])
            independent = cases["itf-independent-bodies"].barcodes
            self.assertEqual([(code.itf_subtype, code.value) for code in independent],
                             [("ITF_14", "10012345000017"), (IATA, "00123")])
            self.assertLess(max(independent[0].region.corners[::2]), min(independent[1].region.corners[::2]))
            # Directly read saved raster rows against the source widths, at 6 pixels/X.
            runs = (10, 1, 1, 1, 1, *map(int, "1111313111" * 2 + "3111111131" + "1131111131" + "3131111111"),
                    3, 1, 1, 10)
            with Image.open(cases["itf-iata-00123"].image_path) as plain:
                center = plain.height // 2
                line = _row(plain, center)
                self.assertEqual(tuple(len(list(run)) for _, run in groupby(line)), tuple(6 * width for width in runs))
                self.assertEqual((line[0], line[60]), (255, 0))
            with Image.open(cases["itf-iata-reversed"].image_path) as reversed_label:
                self.assertEqual(_row(reversed_label, center), line[::-1])
            for case_id, (index, width) in malformed.items():
                with Image.open(cases[case_id].image_path) as label:
                    altered_runs = (*runs[:index], width, *runs[index + 1:])
                    self.assertEqual(tuple(len(list(run)) for _, run in groupby(_row(label, center))),
                                     tuple(6 * width for width in altered_runs))
            with Image.open(cases[cropped].image_path) as label:
                self.assertEqual(_row(label, center), line[:-60])
                self.assertEqual(label.getpixel((label.width - 1, center)), 0)
            with Image.open(cases[single].image_path) as label:
                self.assertEqual([y for y in range(label.height) if 0 in _row(label, y)], [center])
                self.assertEqual(_row(label, center), line)
