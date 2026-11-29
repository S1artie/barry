# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Provider-neutral display annotations never replace qualified SDK validation."""
from copy import deepcopy
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/barry-python-gui/src"))

from barry.reference import load_reference_sidecar
from barry_gui.images import load_image
from barry_gui.references import load_adjacent, load_manual
from reference_fixtures import sidecar_record


class DisplayAnnotationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.image_path = Path(self.temporary.name).resolve() / "image.jpg"
        self.sidecar = self.image_path.with_suffix(".json")
        self.image(1)

    def image(self, orientation):
        exif = Image.Exif()
        exif[274] = orientation
        Image.new("L", (100, 80), 93).save(self.image_path, exif=exif)
        self.identity = load_image(self.image_path, 1).identity

    def annotation(self, source="an unfamiliar annotator"):
        return {
            "symbology": None, "value": None,
            "corners": [10, 20, 40, 20, 40, 50, 10, 50],
            "rect": {"left": 10, "top": 20, "right": 40, "bottom": 50},
            "geometry_status": "manual-reference-annotation",
            "provenance": {"source": source, "source_image": self.image_path.name,
                "width": 100, "height": 80, "coordinate_system": "original-image-pixels",
                "coordinate_units": "pixels", "symbology_status": "not-verified"},
        }

    def load(self, records, *, manual=False):
        self.sidecar.write_text(json.dumps(records))
        if manual:
            return load_manual(self.sidecar, self.identity, self.image_path)
        return load_adjacent(self.image_path, self.identity)

    def test_source_is_descriptive_and_unknown_payload_and_format_stay_unknown(self):
        for source in ("some editor v99", "synthetic-reader", "manual-visual-annotation", "", "校正 / édition"):
            record = self.annotation(source)
            item, = self.load([record], manual=True).barcodes
            self.assertEqual((item.source, item.symbology, item.value), (source, None, None))
            self.assertEqual(item.region.corners, tuple(record["corners"]))
            self.assertEqual(item.geometry_status, "manual-reference-annotation")
            with self.assertRaises(FrozenInstanceError):
                item.source = "changed"
            with self.assertRaises(ValueError):
                load_reference_sidecar(self.sidecar, **self.identity.kwargs())

    def test_all_exif_rotations_and_mirrors_map_to_the_normalized_frame(self):
        expected = {
            1: (10, 20, 40, 20, 40, 50, 10, 50),
            2: (60, 20, 90, 20, 90, 50, 60, 50),
            3: (60, 30, 90, 30, 90, 60, 60, 60),
            4: (10, 30, 40, 30, 40, 60, 10, 60),
            5: (20, 10, 50, 10, 50, 40, 20, 40),
            6: (30, 10, 60, 10, 60, 40, 30, 40),
            7: (30, 60, 60, 60, 60, 90, 30, 90),
            8: (20, 60, 50, 60, 50, 90, 20, 90),
        }
        for orientation, corners in expected.items():
            with self.subTest(orientation=orientation):
                self.image(orientation)
                item, = self.load([self.annotation()]).barcodes
                self.assertEqual(item.region.corners, corners)
                self.assertEqual((item.region.left, item.region.top, item.region.right, item.region.bottom),
                    (min(corners[::2]), min(corners[1::2]), max(corners[::2]), max(corners[1::2])))

    def test_mixed_sdk_and_manual_regions_preserve_text_and_original_sdk_geometry(self):
        sdk = sidecar_record(self.identity.kwargs(), text="A\0\x1dB")
        sdk["provenance"]["source"] = "reader renamed by its operator"
        overlay = self.annotation("custom geometry editor")
        sdk["reference_geometry"] = {**overlay, **overlay["provenance"]}
        del sdk["reference_geometry"]["provenance"]
        items = self.load([sdk, self.annotation()]).barcodes
        self.assertEqual([(item.symbology, item.value) for item in items],
                         [("EAN-13", "A\0\x1dB"), (None, None)])
        self.assertEqual(items[0].region.corners, tuple(overlay["corners"]))
        self.sidecar.write_text(json.dumps([sdk]))
        strict, = load_reference_sidecar(self.sidecar, **self.identity.kwargs())
        self.assertEqual(strict.region.corners, tuple(sdk["corners"]))
        self.assertEqual(strict.source, "reader renamed by its operator")
        for changes in ({"value": 42}, {"sdk_type": None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.load([{**sdk, **changes}])
        sdk["provenance"]["sdk_library_sha256"] = "not a digest"
        with self.assertRaises(ValueError):
            self.load([sdk])

    def test_bad_geometry_types_dimensions_and_supplied_hashes_still_reject(self):
        base = self.annotation()
        mutations = [
            lambda r: r.update(corners=[0, 0] * 4),
            lambda r: r.update(corners=[float("nan"), 20, 40, 20, 40, 50, 10, 50]),
            lambda r: r["rect"].update(right=41),
            lambda r: r["rect"].update(left=True),
            lambda r: r["provenance"].update(width=101),
            lambda r: r["provenance"].update(coordinate_units="percentage"),
            lambda r: r["provenance"].update(origin="bottom-left"),
            lambda r: r.update(x_axis="left"),
            lambda r: r["provenance"].update(source_sha512="0" * 128),
            lambda r: r["provenance"].update(normalized_sha256="0" * 64),
            lambda r: r["provenance"].update(source_image="other.jpg"),
        ]
        for mutate in mutations:
            record = deepcopy(base)
            mutate(record)
            with self.assertRaises(ValueError):
                self.load([record])
        for invalid in (None, 4, [], {}):
            record = self.annotation()
            record["provenance"]["source"] = invalid
            with self.subTest(source=invalid), self.assertRaises(ValueError):
                self.load([record])

    def test_normalized_hash_bound_annotation_needs_no_filename_guess_or_original_metadata(self):
        record = self.annotation()
        record["provenance"].update(self.identity.kwargs(), coordinate_system="exif-normalized-grayscale-pixels",
                                    source_image="a different historical filename.jpg")
        self.sidecar.write_text(json.dumps([record]))
        item, = load_manual(self.sidecar, self.identity).barcodes
        self.assertEqual(item.region.corners, tuple(record["corners"]))
        record["provenance"]["normalized_sha256"] = "f" * 64
        with self.assertRaises(ValueError):
            self.load([record])

    def test_original_annotation_refuses_an_image_changed_since_open(self):
        self.image_path.write_bytes(self.image_path.read_bytes() + b"changed after loading")
        with self.assertRaises(ValueError):
            self.load([self.annotation()])
        self.image(1)
        self.image_path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.load([self.annotation()])


if __name__ == "__main__":
    unittest.main()
