# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent Aztec writer, scene truth and recipe replay contracts."""
from collections import Counter
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from barry_testdata import _aztec, _json_bytes, _recipes, aztec_fixtures, generate, load


class SyntheticAztecTests(unittest.TestCase):
    def test_all_seed_zero_layouts_encode_without_substitution(self):
        counts = Counter()
        by_category = {}
        for index, (seed, _, _) in _recipes("AZTEC", 1000, 0):
            encoded = _aztec.scheduled(index, seed)
            expected = _aztec.coverage(index)
            self.assertEqual((encoded.compact, encoded.layers), (expected["compact"], expected["layers"]))
            self.assertEqual(encoded.rows, _aztec.side(encoded.compact, encoded.layers))
            counts[encoded.variant] += 1
            by_category.setdefault((encoded.variant, index % 10), set()).add(encoded.layers)
        self.assertEqual(counts, {"compact": 500, "full": 500})
        for (variant, _), sizes in by_category.items():
            self.assertEqual(sizes, set(range(1, 5 if variant == "compact" else 33)))

    def test_control_witnesses_and_layout_collisions(self):
        objects = aztec_fixtures.symbols()
        binary = objects["compact-binary"]
        self.assertEqual((binary.payload_bytes, binary.value), (b"\x00\xffA\x00", None))
        segmented = objects["segmented-eci"]
        self.assertEqual((segmented.payload_bytes, segmented.value, segmented.eci_controls),
                         (b"\xe9\xc3\xb1X", "éñX", ((0, 3), (1, 26), (3, 3))))
        gs1 = objects["gs1"]
        self.assertEqual((gs1.payload_bytes, gs1.gs1), (b"10LOT\x1d21SER", True))
        literal = objects["literal-gs"]
        self.assertEqual((literal.payload_bytes, literal.gs1), (b"\x1dLOT", False))
        append = objects["append"]
        self.assertEqual((append.sequence_index, append.sequence_count, append.sequence_id_bytes),
                         (1, 4, b"ID42"))
        for layers in (1, 2, 3):
            compact = objects[f"compact-{layers+1}"]
            full = objects[f"full-{layers}"]
            self.assertEqual(compact.rows, full.rows)
            self.assertNotEqual(compact.matrix, full.matrix)
        self.assertEqual(objects["full-32"].rows, 151)
        self.assertEqual(len(aztec_fixtures.rune()), 11)
        damaged = aztec_fixtures.damaged_symbols(objects["compact-text"])
        for name, count in (("one-error", 1), ("at-radius", 5), ("beyond-radius", 6)):
            words = aztec_fixtures.compact_words(damaged[name].matrix)
            self.assertEqual(sum(x != y for x, y in zip(words, aztec_fixtures.TEXT_WORDS)), count)
        for name, image, corners in aztec_fixtures.scenes(objects):
            with image, self.subTest(scene=name):
                self.assertEqual(len(corners), 2 if name in ("mixed-qr", "two-identical") else 1)
                self.assertTrue(all(0 <= x < image.width and 0 <= y < image.height
                                    for quad in corners for x, y in zip(quad[::2], quad[1::2])))

    def test_replay_and_rehashed_binary_truth_tamper(self):
        with TemporaryDirectory() as root:
            dataset = generate("AZTEC", 11, workers=1, output_dir=Path(root))
            self.assertEqual(generate("AZTEC", 11, workers=1, output_dir=Path(root)), dataset)
            samples = load(dataset)
            self.assertEqual((samples[0].barcodes[0].variant, samples[10].barcodes[0].variant),
                             ("compact", "full"))
            self.assertIsNone(samples[1].barcodes[0].value)
            self.assertEqual(samples[1].barcodes[0].payload_bytes[:2], b"\x00\xff")
            manifest_path = dataset / "manifest.json"
            manifest = json.loads(manifest_path.read_bytes())
            entry = manifest["entries"][1]
            reference_path = dataset / entry["reference"]
            reference = json.loads(reference_path.read_bytes())
            reference["objects"][0]["eci_controls"] = [[0, 26]]
            reference_path.write_bytes(_json_bytes(reference))
            entry["reference_sha256"] = hashlib.sha256(reference_path.read_bytes()).hexdigest()
            manifest_path.write_bytes(_json_bytes(manifest))
            with self.assertRaisesRegex(ValueError, "scheduled AZTEC byte/layout truth"):
                load(dataset)
