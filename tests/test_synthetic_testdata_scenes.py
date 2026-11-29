# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent construction-geometry and pixel-behavior checks for synthetic scenes."""
from collections import Counter
import hashlib
import math
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
import copy
import io

import numpy as np
from PIL import Image

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from barry.geometry import canonical_corners
from barry.images import load_gray
from barry_testdata._encoding import LINEAR_SYMBOLOGIES, EncodedBarcode, encode, make_payload
from barry_testdata._scenes import (
    CATEGORIES, _apply_effects, _background, _effect_parameters, _homography,
    _label, _lighting, _motion_blur, _package, _placement, _project_label, _schedule, _transform_points, render,
)
from barry_testdata._profiles import resolve_profile
from barry_testdata._scenes import _sensor_grain, _render_components, render_diagnostic


def _inside(corners, x, y, tolerance=1.5):
    points = list(zip(corners[::2], corners[1::2]))
    return all((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
               >= -tolerance * math.hypot(b[0] - a[0], b[1] - a[1])
               for a, b in zip(points, points[1:] + points[:1]))


def _neutral_effects():
    return {"lighting": {"kind": "normal"},
            "defocus_radius": 0.0, "motion_length": 0, "motion_angle": 0.0}


def _profile(geometry=0, lift=0, *, version=2):
    return {"profile_version": version, "geometry_level": geometry, "resolution_lift": lift,
            "category_levels": {category: 0 for category in CATEGORIES if category != "clean"}}


def _project(matrix, points):
    """Independent continuous point projection for consumer-side checks."""
    coordinates = np.asarray(points, dtype=float).reshape(-1, 2)
    homogeneous = np.column_stack((coordinates, np.ones(len(coordinates))))
    projected = homogeneous @ np.asarray(matrix, dtype=float).T
    return (projected[:, :2] / projected[:, 2:]).reshape(-1).tolist()


def _full_label(recipe):
    x, y = recipe["package"]["label_origin"]
    width, height = recipe["label"]["label_size"]
    return _project(recipe["homography"],
                    (x, y, x + width, y, x + width, y + height, x, y + height))


def _coverage(corners, size):
    width, height = size
    return max((max(corners[::2]) - min(corners[::2])) / width,
               (max(corners[1::2]) - min(corners[1::2])) / height)


class SyntheticSceneGeometryTests(unittest.TestCase):
    def assert_body_support(self, image, corners):
        gray = np.asarray(image.convert("L"))
        yy, xx = np.nonzero(gray < 64)
        self.assertGreater(len(xx), 0)
        points = [(float(x) + .5, float(y) + .5) for x, y in zip(xx, yy)]
        self.assertTrue(all(_inside(corners, x, y) for x, y in points))
        vertices = list(zip(corners[::2], corners[1::2]))
        for a, b in zip(vertices, vertices[1:] + vertices[:1]):
            distances = [abs((b[0] - a[0]) * (y - a[1])
                             - (b[1] - a[1]) * (x - a[0]))
                         / math.hypot(b[0] - a[0], b[1] - a[1]) for x, y in points]
            self.assertLess(min(distances), 1.6)

    def test_fractional_runs_retain_area_through_final_projection(self):
        barcode = EncodedBarcode("CODE_39", "A", (10.0, 1.25, 2.5, 3.75, 10.0))
        label, body, parameters = _label(barcode, pixels_per_module=2.3, body_height=31,
                                         show_text=False, bearer=False)
        logical_width = math.ceil(27.5 * 2.3)
        logical_size = tuple(parameters["label_size"])
        self.assertEqual(logical_size, (logical_width, 55))
        self.assertEqual(label.mode, "RGB")
        self.assertEqual(label.width / logical_width, label.height / logical_size[1])
        self.assertGreater(label.width, logical_width)
        np.testing.assert_allclose(body, (10 * logical_width / 27.5, 12.0,
                                         17.5 * logical_width / 27.5, 12.0,
                                         17.5 * logical_width / 27.5, 43.0,
                                         10 * logical_width / 27.5, 43.0), atol=1e-13)
        for scale, phase in ((1., 0.), (.83, .37), (1.17, .61)):
            with self.subTest(scale=scale, phase=phase):
                matrix = np.array(((scale, 0., 11. + phase),
                                   (0., 1., 7.), (0., 0., 1.)))
                image = _project_label(Image.new("RGB", (120, 80), "white"), label, matrix)
                # Analytic pixel/continuous-bar intersection, not a copy of the
                # supersampler or an assertion on its incidental scale constant.
                expected_ink = np.zeros(image.width)
                for first, last in ((10., 11.25), (13.75, 17.5)):
                    left, right = (11. + phase + edge * logical_width / 27.5 * scale
                                   for edge in (first, last))
                    x = np.arange(image.width)
                    expected_ink += np.maximum(0., np.minimum(x + 1, right) - np.maximum(x, left))
                actual_ink = 1 - np.asarray(image)[27, :, 0].astype(float) / 255
                np.testing.assert_allclose(actual_ink, expected_ink, atol=.10, rtol=0)
                self.assertAlmostEqual(float(actual_ink.sum()), float(expected_ink.sum()), delta=.16)
                corners = canonical_corners(_transform_points(matrix, body))
                self.assert_body_support(image, corners)

    def test_all_formats_have_clear_final_body_and_quiet_support(self):
        for symbology in LINEAR_SYMBOLOGIES:
            with self.subTest(symbology=symbology):
                encoded = encode(symbology, make_payload(symbology, 0, 991))
                label, body, parameters = _label(encoded, pixels_per_module=3,
                                                  show_text=False, bearer=False)
                width, height = parameters["label_size"]
                image = _project_label(Image.new("RGB", (width, height), "white"),
                                       label, np.eye(3))
                self.assert_body_support(image, body)
                pixels = np.asarray(image)
                self.assertTrue(np.all(pixels[12:122, :math.floor(body[0])] == 255))
                self.assertTrue(np.all(pixels[12:122, math.ceil(body[2]):] == 255))
                padding, ppm = parameters["horizontal_padding"], parameters["pixels_per_module"]
                self.assertAlmostEqual(body[0] - padding, encoded.runs[0] * ppm)
                self.assertAlmostEqual(width - padding - body[2], encoded.runs[-1] * ppm)
                matrix = np.array(((1., .08, 30.), (-.02, 1., 45.), (.0002, .0001, 1.)))
                projected = _project_label(Image.new("RGB", (width + 100, height + 100), "white"),
                                           label, matrix)
                corners = canonical_corners(_transform_points(matrix, body))
                self.assert_body_support(projected, corners)

    def test_final_bearers_and_print_remain_outside_body_and_quiet_runs(self):
        encoded = encode("ITF_14", "10012345000017")
        bare, body, bare_parameters = _label(encoded, show_text=False, bearer=False)
        printed, same_body, parameters = _label(encoded)
        self.assertEqual(body, same_body)
        self.assertTrue(parameters["bearer_bars"])
        canvas = (parameters["label_size"][0] + 40, parameters["label_size"][1] + 40)
        matrix = np.array(((1., 0., 20.), (0., 1., 20.), (0., 0., 1.)))
        final_bare = _project_label(Image.new("RGB", canvas, "white"), bare, matrix)
        final_printed = _project_label(Image.new("RGB", canvas, "white"), printed, matrix)
        left, top, right, _, _, bottom, _, _ = body
        box = (math.ceil(left) + 20, int(top) + 20, math.floor(right) + 20, int(bottom) + 20)
        self.assertEqual(final_printed.crop(box).tobytes(), final_bare.crop(box).tobytes())
        pixels = np.asarray(final_printed)
        self.assertTrue(np.any(pixels[25:29, 20:20 + parameters["label_size"][0]] == 0))
        padding = parameters["horizontal_padding"]
        self.assertTrue(np.all(pixels[int(top) + 20:int(bottom) + 20,
                                      20 + padding:20 + math.floor(left)] == 255))
        self.assertTrue(np.all(pixels[int(top) + 20:int(bottom) + 20,
                                      20 + math.ceil(right):20 + parameters["label_size"][0] - padding] == 255))
        self.assertEqual(bare_parameters["pixels_per_module"], parameters["pixels_per_module"])

    def test_identity_quarter_turn_and_exclusive_bounds(self):
        corners = (0, 0, 10, 0, 10, 20, 0, 20)
        identity = _homography(corners, corners)
        np.testing.assert_allclose(identity, np.eye(3), atol=1e-13)
        rotation = np.array(((0., -1., 100.), (1., 0., 10.), (0., 0., 1.)))
        canonical = canonical_corners(_transform_points(rotation, corners))
        self.assertEqual(canonical, [80., 10., 100., 10., 100., 20., 80., 20.])
        # Pixel bounds are exclusive, not inclusive or a transformed source AABB.
        bounds = (math.floor(min(canonical[::2])), math.floor(min(canonical[1::2])),
                  math.ceil(max(canonical[::2])), math.ceil(max(canonical[1::2])))
        self.assertEqual(bounds, (80, 10, 100, 20))

    def test_nonaffine_homography_matches_independent_rational_coordinates(self):
        source = (0, 0, 100, 0, 100, 50, 0, 50)
        # x'=(x+10)/(1+.002x), y'=(y+20)/(1+.002x).
        destination = (10, 20, 110 / 1.2, 20 / 1.2, 110 / 1.2, 70 / 1.2, 10, 70)
        matrix = _homography(source, destination)
        np.testing.assert_allclose(matrix, ((1, 0, 10), (0, 1, 20), (.002, 0, 1)), atol=1e-12)
        actual = _transform_points(matrix, (20, 5, 80, 5, 80, 45, 20, 45))
        expected = (30 / 1.04, 25 / 1.04, 90 / 1.16, 25 / 1.16,
                    90 / 1.16, 65 / 1.16, 30 / 1.04, 65 / 1.04)
        np.testing.assert_allclose(actual, expected, atol=1e-12)
        canonical = canonical_corners(actual)
        self.assertEqual(canonical[:2], list(actual[2:4]))
        self.assertEqual((math.floor(min(canonical[::2])), math.floor(min(canonical[1::2])),
                          math.ceil(max(canonical[::2])), math.ceil(max(canonical[1::2]))),
                         (28, 21, 78, 63))

    def test_projected_raster_agrees_with_body_without_print_or_bearers(self):
        label, body, _ = _label(encode("EAN_13", "4006381333931"), body_height=70,
                                show_text=False, bearer=False)
        matrices = (np.array(((1., 0., 30.), (0., 1., 25.), (0., 0., 1.))),
                    np.array(((0., -1., 180.), (1., 0., 20.), (0., 0., 1.))),
                    np.array(((-1., 0., 400.), (0., -1., 150.), (0., 0., 1.))),
                    np.array(((0., 1., 30.), (-1., 0., 400.), (0., 0., 1.))),
                    np.array(((1., .08, 30.), (-.04, 1., 45.), (.0005, .0003, 1.))))
        for matrix in matrices:
            with self.subTest(matrix=matrix.tolist()):
                image = _project_label(Image.new("RGB", (500, 450), "white"), label, matrix)
                corners = canonical_corners(_transform_points(matrix, body))
                self.assert_body_support(image, corners)

    def test_clipped_white_label_has_no_dark_transparent_edge_fringe(self):
        label = Image.new("RGB", (37 * 8, 23 * 8), "white")
        background = Image.new("RGB", (61, 47), (91, 127, 163))
        before = background.tobytes()
        for matrix in (np.array(((.83, .17, -4.37), (-.11, .91, 5.61), (.002, .001, 1.))),
                       np.array(((.91, -.13, 45.37), (.17, .83, 31.61), (.001, .002, 1.)))):
            with self.subTest(matrix=matrix.tolist()):
                result = _project_label(background, label, matrix)
                pixels = np.asarray(result)
                self.assertEqual(result.size, background.size)
                self.assertTrue(np.all(pixels >= np.asarray((91, 127, 163))))
                self.assertTrue(np.any(np.all(pixels == 255, axis=2)))
                self.assertTrue(np.any(np.all(pixels == (91, 127, 163), axis=2)))
        self.assertEqual(background.tobytes(), before)

    def test_schedule_bounds_coverage_and_clean_angles(self):
        sizes, angles, templates, categories = set(), set(), set(), []
        for index in range(1000):
            category, size, angle, template = _schedule(index, random.Random(index))
            self.assertTrue(768 <= min(size) <= 1536)
            self.assertTrue(1024 <= max(size) <= 2048)
            sizes.add(size)
            templates.add(template)
            categories.append(category)
            if category == "clean":
                angles.add(angle)
                self.assertEqual(angle, _schedule(index, random.Random(index + 1))[2])
        self.assertEqual(len(angles), 8)
        self.assertEqual(templates, {0, 1, 2, 3})
        self.assertIn((1024, 768), sizes)
        self.assertIn((2048, 1536), sizes)
        self.assertTrue(any(w < h for w, h in sizes))
        self.assertTrue(any(w > h for w, h in sizes))
        self.assertEqual(categories.count("clean"), 200)
        for category in set(CATEGORIES) - {"clean"}:
            self.assertEqual(categories.count(category), 100)

    def test_resolution_lift_preserves_schedule_and_relaxes_clean_fit_limits(self):
        grew = Counter()
        for index in range(1000):
            baseline = _schedule(index, random.Random(index), 0)
            previous = baseline
            for lift in range(1, 5):
                lifted = _schedule(index, random.Random(index), lift)
                self.assertEqual((baseline[0], baseline[2:]), (lifted[0], lifted[2:]))
                self.assertEqual(baseline[1][0] < baseline[1][1], lifted[1][0] < lifted[1][1])
                self.assertGreaterEqual(min(lifted[1]), min(previous[1]))
                self.assertGreaterEqual(max(lifted[1]), max(previous[1]))
                self.assertTrue(768 <= min(lifted[1]) <= 1536)
                self.assertTrue(1024 <= max(lifted[1]) <= 2048)
                if lifted[1] != baseline[1]:
                    grew[baseline[0]] += 1
                previous = lifted
        self.assertEqual(set(grew), set(CATEGORIES))

    def test_relative_full_label_framing_across_lengths_orientations_and_scene_kinds(self):
        # Practical short/long payloads; indices cover clean 0/90/45 degrees,
        # camera arbitrary rotation, both portrait and landscape.
        cases = (
            ("UPC_E", "04252614", .056, .141, 0, 0),
            ("EAN_8", "96385074", .068, .154, 10, 4),
            ("CODE_39", "004219987654", .169, .257, 20, 2),
            ("CODE_128", "SHIP-2026-004219-A", .138, .265, 2, 2),
            ("EAN_8", "96385074", .068, .154, 12, 4),
            ("CODE_39", "004219987654", .169, .257, 22, 0),
        )
        orientations, kinds, angles = set(), set(), []
        for symbology, value, camera_min, clean_min, index, level in cases:
            with self.subTest(symbology=symbology, index=index, level=level):
                image, corners, recipe = _render_components(
                    encode(symbology, value), index, 91, 27, _profile(geometry=level))
                self.assertEqual(list(image.size), recipe["dimensions"])
                self.assertTrue(768 <= min(image.size) <= 1536)
                self.assertTrue(1024 <= max(image.size) <= 2048)
                orientations.add(image.width < image.height)
                clean = recipe["category"] == "clean"
                kinds.add(clean)
                angles.append(recipe["angle_clockwise"])
                label = _full_label(recipe)
                fraction = _coverage(label, image.size)
                minimum = (clean_min if clean else camera_min) * (2 + level / 4)
                self.assertGreaterEqual(fraction, minimum - 1e-9)
                self.assertLessEqual(fraction, .95 + 1e-9)
                self.assertAlmostEqual(fraction, recipe["requested_frame_fraction"], places=9)
                self.assertTrue(all(-1e-7 <= x <= image.width + 1e-7 for x in label[::2]))
                self.assertTrue(all(-1e-7 <= y <= image.height + 1e-7 for y in label[1::2]))
                projected = recipe["projected"]
                np.testing.assert_allclose(projected["label_corners"], label, atol=1e-7)
                aabb = [min(label[::2]), min(label[1::2]), max(label[::2]), max(label[1::2])]
                np.testing.assert_allclose(projected["label_aabb"], aabb, atol=1e-7)
                self.assertAlmostEqual(projected["label_frame_fraction"], fraction, places=10)
                self.assertAlmostEqual(projected["label_clearance"],
                                       min(aabb[0], aabb[1], image.width - aabb[2],
                                           image.height - aabb[3]), places=7)
                expected_body = _project(recipe["homography"], recipe["source_body_corners"])
                np.testing.assert_allclose(corners, canonical_corners(expected_body), atol=1e-7)
                self.assertEqual(list(corners), canonical_corners(corners))
                canonical_label = canonical_corners(label)
                self.assertTrue(all(_inside(canonical_label, x, y, tolerance=1e-6)
                                    for x, y in zip(corners[::2], corners[1::2])))
                # Quiet support is visibly white in the actual pre-camera
                # composite, not merely represented by a metadata rectangle.
                origin_x, _ = recipe["package"]["label_origin"]
                label_width = recipe["label"]["label_size"][0]
                left, top, right, _, _, bottom, _, _ = recipe["source_body_corners"]
                probes = _project(recipe["homography"],
                                  ((origin_x + left) / 2, (top + bottom) / 2,
                                   (right + origin_x + label_width) / 2, (top + bottom) / 2))
                gray = np.asarray(image.convert("L"))
                for x, y in zip(probes[::2], probes[1::2]):
                    ix, iy = math.floor(x), math.floor(y)
                    self.assertGreater(float(gray[iy - 1:iy + 2, ix - 1:ix + 2].mean()), 250)
                if clean:
                    self.assertEqual(recipe["effects"], _neutral_effects())
                    self.assertEqual(recipe["codec"], {"format": "PNG"})
                stream = io.BytesIO()
                image.save(stream, **recipe["codec"])
                stream.seek(0)
                with Image.open(stream) as saved:
                    self.assertEqual(saved.size, image.size)
                    if clean:
                        self.assertEqual(saved.tobytes(), image.tobytes())
                image.close()
        self.assertEqual(orientations, {False, True})
        self.assertEqual(kinds, {False, True})
        self.assertTrue(any(angle % 90 for angle in angles))

    def test_near_upper_limit_fits_whole_label_not_carrier(self):
        label_origin, label_size = (500, 400), (700, 160)
        source_label = (500, 400, 1200, 400, 1200, 560, 500, 560)
        for size, angle in (((1024, 768), 0), ((768, 1024), 90), ((1024, 768), 37)):
            with self.subTest(size=size, angle=angle):
                matrix, placement = _placement(
                    (1800, 1000), size, angle, random.Random(19), clean=False,
                    label_origin=label_origin, label_size=label_size,
                    requested_frame_fraction=.949, corner_jitter=.08)
                label = _project(matrix, source_label)
                self.assertAlmostEqual(_coverage(label, size), .949, places=8)
                self.assertTrue(all(-1e-7 <= x <= size[0] + 1e-7 for x in label[::2]))
                self.assertTrue(all(-1e-7 <= y <= size[1] + 1e-7 for y in label[1::2]))
                np.testing.assert_allclose(placement["destination_label_corners"], label, atol=1e-7)
                carrier = _project(matrix, (0, 0, 1800, 0, 1800, 1000, 0, 1000))
                self.assertTrue(any(x < 0 or x > size[0] for x in carrier[::2])
                                or any(y < 0 or y > size[1] for y in carrier[1::2]))
                # Full opaque quiet support survives even with carrier clipped.
                white_label = Image.new("RGB", tuple(8 * v for v in label_size), "white")
                translate = np.array(((1., 0., 500.), (0., 1., 400.), (0., 0., 1.)))
                image = _project_label(Image.new("RGB", size, (70, 90, 110)),
                                       white_label, matrix @ translate)
                for source in ((505, 480), (1195, 480), (850, 405), (850, 555)):
                    x, y = _project(matrix, source)
                    self.assertTrue(np.all(np.asarray(image)[math.floor(y), math.floor(x)] == 255))
                image.close()
                white_label.close()

    def test_framing_seed_repeatability_and_clean_degradation_independence(self):
        encoded = encode("EAN_8", "96385074")
        for index in (0, 12):
            profile = _profile(geometry=2)
            first, corners, recipe = render(encoded, index, 91, 27, profile)
            repeat, same_corners, same_recipe = render(encoded, index, 91, 27, profile)
            changed, other_corners, other_recipe = render(encoded, index, 91, 99, profile)
            self.assertEqual(first.tobytes(), repeat.tobytes())
            self.assertEqual(corners, same_corners)
            self.assertEqual(recipe, same_recipe)
            self.assertEqual(corners, other_corners)
            self.assertEqual(_full_label(recipe), _full_label(other_recipe))
            if index == 0:
                self.assertEqual(first.tobytes(), changed.tobytes())
            else:
                self.assertNotEqual(first.tobytes(), changed.tobytes())
            first.close()
            repeat.close()
            changed.close()

    def test_four_templates_keep_sticker_opaque_and_artwork_outside_final_bars(self):
        label, body, label_parameters = _label(encode("EAN_8", "96385074"),
                                                show_text=False, bearer=False)
        logical_size = tuple(label_parameters["label_size"])
        width, height = logical_size
        package_pixels, background_pixels = [], []
        for template in range(4):
            with self.subTest(template=template):
                rng = random.Random(17)
                noise = np.random.Generator(np.random.PCG64(18))
                background, _ = _background((240, 180), template, rng, noise)
                package, alpha, translated, params = _package(logical_size, body, template, rng, noise)
                x, y = params["label_origin"]
                self.assertTrue(0 <= x < x + width <= package.width)
                self.assertTrue(0 <= y < y + height <= package.height)
                self.assertTrue(np.all(np.asarray(alpha)[y:y + height, x:x + width] == 255))
                # Package artwork contains white support, not a separately
                # sampled low-resolution copy of the barcode underneath.
                self.assertTrue(np.all(np.asarray(package)[y + 1:y + height - 1,
                                                          x + 1:x + width - 1] == 255))
                expected = tuple(v + (x if i % 2 == 0 else y) for i, v in enumerate(body))
                self.assertEqual(translated, expected)
                matrix = np.array(((1., 0., x), (0., 1., y), (0., 0., 1.)))
                final = _project_label(package, label, matrix)
                sticker = final.crop((x, y, x + width, y + height))
                self.assert_body_support(sticker, body)
                pixels = np.asarray(sticker)
                self.assertTrue(np.all(pixels[12:122, :math.floor(body[0])] == 255))
                self.assertTrue(np.all(pixels[12:122, math.ceil(body[2]):] == 255))
                package_pixels.append(package.tobytes())
                background_pixels.append(background.tobytes())
        self.assertEqual(len(set(package_pixels)), 4)
        self.assertEqual(len(set(background_pixels)), 4)

    def test_render_recipe_geometry_is_exact_and_camera_effects_leave_it_unchanged(self):
        encoded = encode("EAN_13", "4006381333931")
        first, corners, recipe = render(encoded, 32, 47, 3)
        second, same_corners, second_recipe = render(encoded, 32, 47, 99)
        self.assertEqual(recipe["encoding"], {
            "symbology": "EAN_13", "value": "4006381333931", "runs": list(encoded.runs),
        })
        self.assertEqual(second_recipe["encoding"], recipe["encoding"])
        self.assertEqual(first.mode, "RGB")
        self.assertTrue(768 <= min(first.size) <= 1536)
        self.assertEqual(corners, same_corners)
        self.assertEqual(recipe["homography"], second_recipe["homography"])
        self.assertEqual(corners, tuple(canonical_corners(_transform_points(
            np.asarray(recipe["homography"]), recipe["source_body_corners"]))))
        for x, y in zip(corners[::2], corners[1::2]):
            self.assertTrue(0 <= x <= first.width and 0 <= y <= first.height)
        self.assertEqual(recipe["codec"]["format"], "JPEG")
        self.assertNotEqual(recipe["codec"]["quality"], None)
        # Degraded variants retain precisely the same scene-space source truth.
        for index in (33, 34, 35, 36, 37, 38, 39):
            with self.subTest(index=index):
                _, corners_a, params_a = render(encoded, index, 123, 5)
                _, corners_b, params_b = render(encoded, index, 123, 6)
                self.assertEqual(corners_a, corners_b)
                self.assertEqual(params_a["homography"], params_b["homography"])
                self.assertEqual(params_a["source_body_corners"], params_b["source_body_corners"])


class SyntheticCameraEffectTests(unittest.TestCase):
    def test_low_light_two_halves_rgb_deviation_from_identity_before_quantization(self):
        pixels = np.array([[[0, 64, 255], [180, 120, 60], [255, 255, 255]],
                           [[19, 87, 231], [0, 0, 0], [37, 149, 203]]], dtype=np.uint8)
        image = Image.fromarray(pixels)
        source = pixels.astype(np.float64)
        for level in range(5):
            old_profile, new_profile = _profile(version=1), _profile()
            old_profile["category_levels"]["low-light"] = level
            new_profile["category_levels"]["low-light"] = level
            for seed in (0, 47):
                with self.subTest(level=level, seed=seed):
                    old = _effect_parameters("low-light", random.Random(seed), image.size, (1, 1),
                                             old_profile)["lighting"]
                    new = _effect_parameters("low-light", random.Random(seed), image.size, (1, 1),
                                             new_profile)["lighting"]
                    self.assertNotIn("attenuation_scale", old)
                    self.assertEqual(new, old | {"attenuation_scale": .5})
                    old_pixels, new_pixels = _lighting(image, old), _lighting(image, new)
                    expected_old = source * (old["gain"] * np.asarray(old["tint"]))
                    np.testing.assert_allclose(old_pixels, expected_old, atol=3e-5, rtol=0)
                    np.testing.assert_allclose(new_pixels - source, .5 * (old_pixels - source),
                                               atol=3e-5, rtol=0)
            # Include the maximum darkness endpoint, with unequal RGB tints:
            # merely moving gain halfway to one would not halve tint influence.
            light = resolve_profile(old_profile)["categories"]["low-light"]["lighting"]
            low, high = light["tint"]
            tint = [low, (low + high) / 2, high]
            for gain in light["gain"]:
                old = {"kind": "low-light", "gain": gain, "tint": tint}
                new = old | {"attenuation_scale": .5}
                old_pixels, new_pixels = _lighting(image, old), _lighting(image, new)
                np.testing.assert_allclose(new_pixels, source + .5 * (old_pixels - source),
                                           atol=3e-5, rtol=0)

    def test_profile_two_motion_sampling_reaches_halved_ceiling_and_preserves_floor(self):
        class BoundaryRandom(random.Random):
            def __init__(self, value):
                super().__init__(0)
                self.value = value
                self.draws = 0

            def random(self):
                self.draws += 1
                return self.value

        maxima = {"motion-blur": (15, 12, 9, 6, 3), "combined": (9, 8, 6, 5, 3)}
        for category, old_maxima in maxima.items():
            for level, old_maximum in enumerate(old_maxima):
                old_profile, new_profile = _profile(version=1), _profile()
                old_profile["category_levels"][category] = level
                new_profile["category_levels"][category] = level
                new_maximum = max(3, math.ceil(old_maximum / 2))
                for endpoint, old_expected, new_expected in (
                        (0., 3, 3), (math.nextafter(1., 0.), old_maximum, new_maximum)):
                    with self.subTest(category=category, level=level, endpoint=endpoint):
                        old_rng, new_rng = BoundaryRandom(endpoint), BoundaryRandom(endpoint)
                        old = _effect_parameters(category, old_rng, (100, 80), (50, 40), old_profile)
                        new = _effect_parameters(category, new_rng, (100, 80), (50, 40), new_profile)
                        self.assertEqual(old["motion_length"], old_expected)
                        self.assertEqual(new["motion_length"], new_expected)
                        self.assertEqual(old_rng.draws, new_rng.draws)
                        del old["motion_length"], new["motion_length"]
                        self.assertEqual(old, new)

    def test_profile_revision_keeps_all_other_sampled_effects_and_rng_state(self):
        for level in range(5):
            old_profile, new_profile = _profile(version=1), _profile()
            old_profile["category_levels"] = dict.fromkeys(old_profile["category_levels"], level)
            new_profile["category_levels"] = dict.fromkeys(new_profile["category_levels"], level)
            for category in CATEGORIES:
                for seed in (0, 47):
                    with self.subTest(level=level, category=category, seed=seed):
                        old_rng, new_rng = random.Random(seed), random.Random(seed)
                        old = _effect_parameters(category, old_rng, (100, 80), (50, 40), old_profile)
                        new = _effect_parameters(category, new_rng, (100, 80), (50, 40), new_profile)
                        self.assertEqual(old_rng.getstate(), new_rng.getstate())
                        if category in ("motion-blur", "combined"):
                            del old["motion_length"], new["motion_length"]
                        elif category == "low-light":
                            self.assertEqual(new["lighting"].pop("attenuation_scale"), .5)
                        self.assertEqual(old, new)

    def test_centered_motion_spreads_impulse_without_wrapping_edges(self):
        pixels = np.zeros((41, 41, 3), dtype=np.uint8)
        pixels[20, 20] = 255
        blurred = np.asarray(_motion_blur(Image.fromarray(pixels), 9, 0))[:, :, 0]
        self.assertEqual(np.flatnonzero(blurred[20]).tolist(), list(range(16, 25)))
        np.testing.assert_array_equal(blurred[20, 16:25], blurred[20, 16:25][::-1])
        self.assertLessEqual(abs(int(blurred.sum()) - 255), 4)
        pixels[:] = 0
        pixels[20, 0] = 255
        edge = np.asarray(_motion_blur(Image.fromarray(pixels), 9, 0))
        self.assertTrue(np.all(edge[:, -5:] == 0))
        self.assertTrue(np.any(edge[:, :5] > 0))
        solid = Image.new("RGB", (31, 25), (74, 113, 190))
        self.assertEqual(_motion_blur(solid, 14, 37).tobytes(), solid.tobytes())

    def test_defocus_softens_a_step_and_preserves_far_plateaus(self):
        pixels = np.zeros((41, 41, 3), dtype=np.uint8)
        pixels[:, 20:] = 255
        effects = _neutral_effects()
        effects["defocus_radius"] = 1.2
        result = np.asarray(_apply_effects(Image.fromarray(pixels), effects, 0))
        self.assertGreater(int(result[20, 19, 0]), 0)
        self.assertLess(int(result[20, 20, 0]), 255)
        self.assertEqual(int(result[20, 0, 0]), 0)
        self.assertEqual(int(result[20, -1, 0]), 255)

    def test_low_light_darkens_tints_and_adds_deterministic_sensor_noise(self):
        image = Image.new("RGB", (100, 80), (180, 180, 180))
        effects = _neutral_effects()
        effects.update(lighting={"kind": "low-light", "gain": .35, "tint": [.8, 1., 1.2]},
                       grain={"read_sigma": 7., "shot_sigma": 0., "correlation_pixels": 4,
                              "weights": [.8, .6]})
        first = _apply_effects(image, effects, 27)
        self.assertEqual(first.tobytes(), _apply_effects(image, effects, 27).tobytes())
        self.assertNotEqual(first.tobytes(), _apply_effects(image, effects, 28).tobytes())
        values = np.asarray(first, dtype=np.float64)
        self.assertLess(values.mean(), 90)
        self.assertGreater(values[:, :, 0].std(), 5)
        self.assertLess(values[:, :, 0].mean(), values[:, :, 1].mean())
        self.assertLess(values[:, :, 1].mean(), values[:, :, 2].mean())

    def test_overexposure_clips_a_soft_highlight_not_the_entire_frame(self):
        effects = _neutral_effects()
        effects["lighting"] = {"kind": "overexposure", "gain": 1.8, "offset": 40,
                               "highlight_center": [50., 40.], "highlight_radii": [20., 15.],
                               "highlight_strength": 100.}
        result = np.asarray(_apply_effects(Image.new("RGB", (100, 80), (100, 100, 100)), effects, 0))
        self.assertTrue(np.all(result >= 220))
        self.assertEqual(int(result[40, 50, 0]), 255)
        self.assertLess(int(result[0, 0, 0]), 255)
        self.assertGreater(int(result[40, 70, 0]), int(result[0, 0, 0]))

    def test_uneven_light_changes_spatial_brightness_without_changing_flat_color(self):
        effects = _effect_parameters("uneven-light", random.Random(12), (100, 80), (50, 40), _profile())
        effects.pop("grain")
        result = np.asarray(_apply_effects(Image.new("RGB", (100, 80), (180, 180, 180)), effects, 0))
        self.assertGreater(int(result.max()) - int(result.min()), 25)
        np.testing.assert_array_equal(result[:, :, 0], result[:, :, 1])
        self.assertGreaterEqual(int(result.min()), 80)
        self.assertLessEqual(int(result.max()), 199)

    def test_grain_floors_and_saved_jpeg_residual_all_categories_levels(self):
        image = Image.new("RGB", (256, 256), (128, 128, 128))
        for level in range(5):
            profile = _profile()
            profile["category_levels"] = {key: level for key in profile["category_levels"]}
            resolved = resolve_profile(profile)
            for category, policy in resolved["categories"].items():
                for quality in policy["jpeg_quality"]:
                    with self.subTest(level=level, category=category, quality=quality):
                        grain = copy.deepcopy(policy["grain"])
                        grain["read_sigma"] = grain["read_sigma"][0]
                        grain["shot_sigma"] = grain["shot_sigma"][0]
                        self.assertGreater(grain["read_sigma"], 0)
                        self.assertGreater(grain["shot_sigma"], 0)
                        grain["codec_compensation"] = 1 + (95 - quality) / 75
                        effects = _neutral_effects()
                        effects.update(grain=grain, defocus_radius=1.8,
                                       motion_length=15, motion_angle=27.)
                        noisy = _apply_effects(image, effects, 917)
                        def reloaded(frame):
                            stream = io.BytesIO()
                            frame.save(stream, format="JPEG", quality=quality, subsampling=2,
                                       optimize=False, progressive=False)
                            stream.seek(0)
                            return np.asarray(Image.open(stream).convert("L"), dtype=np.float64)
                        residual = reloaded(noisy) - reloaded(image)
                        self.assertGreaterEqual(float(residual.std()), 1.25)
                        self.assertGreater(float(residual.std()), float(reloaded(image).std()))

    def test_sensor_signal_variance_shared_luma_and_domain_separation(self):
        grain = {"read_sigma": 3., "shot_sigma": 9., "correlation_pixels": 4,
                 "weights": [.8, .6]}
        variances = []
        for luminance in (32, 128, 224):
            image = Image.new("RGB", (256, 256), (luminance,) * 3)
            first = _sensor_grain(image, grain, 78)
            self.assertEqual(first.tobytes(), _sensor_grain(image, grain, 78).tobytes())
            self.assertNotEqual(first.tobytes(), _sensor_grain(image, grain, 79).tobytes())
            pixels = np.asarray(first, dtype=np.float64)
            np.testing.assert_array_equal(pixels[:, :, 0], pixels[:, :, 1])
            variances.append(pixels[:, :, 0].var())
        self.assertLess(variances[0], variances[1])
        self.assertLess(variances[1], variances[2])
        self.assertAlmostEqual(variances[2] / variances[0],
                               (9 + 81 * 224 / 255) / (9 + 81 * 32 / 255), delta=.15)

    def test_diagnostics_preserve_sampled_recipe_and_composite(self):
        encoded = encode("EAN_8", "96385074")
        composite, corners, recipe = _render_components(encoded, 39, 81, 47, _profile())
        original, original_corners, original_recipe = render(encoded, 39, 81, 47, _profile())
        self.assertEqual(corners, original_corners)
        self.assertEqual(recipe, original_recipe)
        self.assertNotEqual(original.tobytes(), composite.tobytes())
        for effect in ("grain", "motion", "defocus", "lighting", "jpeg"):
            diagnostic, diagnostic_corners, actual = render_diagnostic(
                encoded, 39, 81, 47, _profile(), disabled_effects=(effect,))
            self.assertEqual(corners, diagnostic_corners)
            for key in ("encoding", "homography", "effects", "background", "package"):
                self.assertEqual(recipe[key], actual[key])
            self.assertEqual(actual["diagnostic"]["disabled_effects"], [effect])
            if effect == "jpeg":
                self.assertEqual(diagnostic.tobytes(), original.tobytes())
                self.assertEqual(actual["codec"], {"format": "PNG"})
            else:
                self.assertNotEqual(diagnostic.tobytes(), original.tobytes())
        clean, _, clean_recipe = render(encoded, 0, 81, 47, _profile())
        clean_composite, _, _ = _render_components(encoded, 0, 81, 47, _profile())
        self.assertEqual(clean.tobytes(), clean_composite.tobytes())
        self.assertNotIn("grain", clean_recipe["effects"])

    def test_pristine_control_uses_final_body_geometry_and_stays_noise_free(self):
        encoded = encode("EAN_8", "96385074")
        first, corners, recipe = render_diagnostic(encoded, 39, 81, 47, _profile(), pristine=True)
        second, same_corners, _ = render_diagnostic(encoded, 39, 81, 999, _profile(), pristine=True)
        self.assertEqual(first.tobytes(), second.tobytes())
        self.assertEqual(corners, same_corners)
        self.assertEqual(recipe["codec"], {"format": "PNG"})
        self.assertTrue(recipe["diagnostic"]["pristine"])
        self.assertEqual(recipe["angle_clockwise"], 0.)
        self.assertAlmostEqual(recipe["projected"]["min_ppm"], 4., places=10)
        self.assertTrue(768 <= min(first.size) <= 1536)
        self.assertTrue(1024 <= max(first.size) <= 2048)
        # No text, bearers or camera effects can supply a false body witness.
        gray = np.asarray(first.convert("L"))
        yy, xx = np.nonzero(gray < 64)
        self.assertGreater(len(xx), 0)
        self.assertTrue(all(_inside(corners, float(x) + .5, float(y) + .5)
                            for x, y in zip(xx, yy)))
        self.assertLess(abs(float(xx.min()) + .5 - min(corners[::2])), 1.6)
        self.assertLess(abs(float(xx.max()) + .5 - max(corners[::2])), 1.6)
        self.assertTrue(np.all(gray[:, :math.floor(min(corners[::2])) - 1] == 255))
        self.assertTrue(np.all(gray[:, math.ceil(max(corners[::2])) + 1:] == 255))

    def test_jpeg_normalized_identity_uses_saved_lossy_pixels(self):
        image, corners, recipe = render(encode("EAN_13", "4006381333931"), 37, 47, 48, _profile())
        self.assertTrue(20 <= recipe["codec"]["quality"] <= 45)
        before = hashlib.sha256(image.convert("L").tobytes()).hexdigest()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "example.jpg"
            image.save(path, **recipe["codec"])
            normalized = load_gray(path)
            with Image.open(path) as saved:
                self.assertEqual(saved.mode, "RGB")
                self.assertFalse(saved.getexif())
                expected = hashlib.sha256(saved.convert("L").tobytes()).hexdigest()
            after = hashlib.sha256(normalized.tobytes()).hexdigest()
            self.assertEqual(after, expected)
            self.assertNotEqual(after, before)
            self.assertEqual(normalized.size, image.size)
        self.assertEqual(corners, tuple(canonical_corners(_transform_points(
            np.asarray(recipe["homography"]), recipe["source_body_corners"]))))


if __name__ == "__main__":
    unittest.main()
