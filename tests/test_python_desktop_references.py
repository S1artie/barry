# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Manual/adjacent reference admission remains independent from inference."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/barry-python-gui/src"))

from barry_gui.images import FileIdentity
from barry_gui.references import load_adjacent, load_manual


class ManualReferenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "manual.json"
        self.identity = FileIdentity("a" * 128, "b" * 64, 100, 80)
        self.row = {**self.identity.kwargs(), "filename": "unrelated-name.jpg",
                    "coverage": "positive-only", "status": "accepted", "objects": [
                        {"type": 7, "subtype": 7, "success": True, "geometry_status": "valid",
                         "provenance": "sdk", "text": " *00042* \u0000",
                         "corners": [10, 10, 90, 10, 90, 70, 10, 70],
                         "sdk_extension": {"original": "preserved"}}]}
        self.document = {"schema_version": 1, "coverage": "positive-only", "metadata": {
            "sdk": {"library_sha256": "c" * 64},
            "coordinate_policy": {"units": "pixels", "geometry_policy": "full-body"}},
            "images": [self.row]}

    def tearDown(self):
        self.directory.cleanup()

    def load(self):
        self.path.write_text(json.dumps(self.document))
        return load_manual(self.path, self.identity)

    def test_hash_match_ignores_filename_and_owns_verbatim_metadata(self):
        result = self.load()
        self.assertEqual(result.barcodes[0].value, " *00042* \u0000")
        self.assertEqual(result.barcodes[0].region.corners, (10, 10, 90, 10, 90, 70, 10, 70))
        self.assertEqual(json.loads(result.metadata[0])["object"]["sdk_extension"], {"original": "preserved"})
        self.row["objects"][0]["text"] = "mutated"
        self.assertEqual(result.barcodes[0].value, " *00042* \u0000")

    def test_mismatched_or_duplicate_identity_rejected(self):
        for key, wrong in (("source_sha512", "f" * 128), ("normalized_sha256", "f" * 64),
                           ("width", 101), ("height", 81)):
            with self.subTest(key=key):
                old = self.row[key]
                self.row[key] = wrong
                with self.assertRaises(ValueError):
                    self.load()
                self.row[key] = old
        self.document["images"].append(dict(self.row))
        with self.assertRaises(ValueError):
            self.load()

    def test_empty_or_uncalibrated_export_rejected(self):
        self.row["objects"] = []
        with self.assertRaises(ValueError):
            self.load()
        self.document["metadata"]["coordinate_policy"] = {}
        with self.assertRaises(ValueError):
            self.load()

    def test_sidecar_empty_missing_malformed_and_duplicate_json(self):
        image = self.path.with_suffix(".png")
        self.assertIsNone(load_adjacent(image, self.identity))
        self.path.write_text("[]")
        self.assertEqual(load_adjacent(image, self.identity).barcodes, ())
        for content in ('{broken', '[{"value":1,"value":2}]'):
            self.path.write_text(content)
            with self.assertRaises(ValueError):
                load_adjacent(image, self.identity)


if __name__ == "__main__":
    unittest.main()
