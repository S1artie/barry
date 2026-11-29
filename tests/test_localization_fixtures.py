# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Geometry checks on independent truth, without invoking any detector."""
import math
import unittest

from fixtures import localization_scenes, multiple, negatives, render


def inside(corners, x, y, tolerance=1.5):
    """Clockwise convex-body containment with a raster edge allowance."""
    points = list(zip(corners[::2], corners[1::2]))
    return all((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
               >= -tolerance * math.hypot(b[0] - a[0], b[1] - a[1])
               for a, b in zip(points, points[1:] + points[:1]))


class LocalizationFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenes = localization_scenes()

    def test_clean_and_transformed_ink_stays_in_body(self):
        for name in ("clean-0", "clean-17", "clean-103", "curved",
                     "short-height", "perspective", "near-edge", "small-in-large"):
            with self.subTest(name=name):
                scene = self.scenes[name]
                image = scene["image"]
                corners = scene["objects"][0]["corners"]
                dark = [(i % image.width + .5, i // image.width + .5)
                        for i, value in enumerate(image.tobytes()) if value < 64]
                self.assertTrue(dark)
                self.assertTrue(all(inside(corners, x, y) for x, y in dark))
                # All four intended outer body edges have raster support; this
                # detects an enclosing but accidentally oversized truth polygon.
                points = list(zip(corners[::2], corners[1::2]))
                for a, b in zip(points, points[1:] + points[:1]):
                    distance = min(abs((b[0] - a[0]) * (y - a[1])
                                       - (b[1] - a[1]) * (x - a[0]))
                                   / math.hypot(b[0] - a[0], b[1] - a[1])
                                   for x, y in dark)
                    self.assertLess(distance, 2)

    def test_corruption_keeps_original_body_and_pixels(self):
        originals = negatives()
        for name, text, angle in (("invalid-checksum", "4006381333932", 17),
                                  ("impossible-parity", "0036000291452", 0),
                                  ("broken-guard", "4006381333931", 0),
                                  ("extreme-blur", "4006381333931", 17)):
            with self.subTest(name=name):
                scene = self.scenes[name]
                _, expected = render(text, 2, angle, validate=False)
                self.assertEqual(scene["objects"][0]["corners"], expected)
                self.assertEqual(scene["image"].tobytes(), originals[name].tobytes())
        self.assertEqual(self.scenes["repeated-stripes"]["category"], "structured-distractor")
        self.assertFalse(self.scenes["repeated-stripes"]["objects"])

    def test_multiple_bodies_preserve_separate_instances(self):
        for name, options in (("multiple", {}), ("repeated", {"repeated": True}),
                              ("close", {"close": True})):
            with self.subTest(name=name):
                expected_image, expected = multiple(**options)
                scene = self.scenes[name]
                self.assertEqual(scene["image"].tobytes(), expected_image.tobytes())
                self.assertEqual([obj["corners"] for obj in scene["objects"]],
                                 [corners for _, corners in expected])
                self.assertEqual(len({tuple(obj["corners"]) for obj in scene["objects"]}), len(expected))

    def test_truth_is_finite_convex_and_inside_canonical_frame(self):
        for name, scene in self.scenes.items():
            for obj in scene["objects"]:
                with self.subTest(name=name):
                    corners = obj["corners"]
                    self.assertEqual(len(corners), 8)
                    self.assertTrue(all(math.isfinite(v) for v in corners))
                    points = list(zip(corners[::2], corners[1::2]))
                    for x, y in points:
                        self.assertGreaterEqual(x, 0)
                        self.assertGreaterEqual(y, 0)
                        self.assertLessEqual(x, scene["image"].width)
                        self.assertLessEqual(y, scene["image"].height)
                    for i in range(4):
                        a, b, c = points[i], points[(i + 1) % 4], points[(i + 2) % 4]
                        self.assertGreater((b[0] - a[0]) * (c[1] - b[1])
                                           - (b[1] - a[1]) * (c[0] - b[0]), 0)
                    if obj["bar_axis"] is not None:
                        self.assertAlmostEqual(obj["bar_axis"], math.atan2(
                            corners[5] - corners[3], corners[4] - corners[2]) % math.pi)
        near = self.scenes["near-edge"]["objects"][0]["corners"]
        self.assertLess(min(near[::2]), 2)
        self.assertIsNone(self.scenes["perspective"]["objects"][0]["bar_axis"])


if __name__ == "__main__":
    unittest.main()
