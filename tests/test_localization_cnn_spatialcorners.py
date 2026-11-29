# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Isolated deterministic geometry/training tests; no dataset or SDK inputs."""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/developer"))
HAS_TORCH = importlib.util.find_spec("torch") is not None


@unittest.skipUnless(HAS_TORCH, "optional ml extra is not installed")
class SpatialCornerTests(unittest.TestCase):
    POINTS = ((0.237, 0.193), (0.813, 0.271),
              (0.744, 0.817), (0.163, 0.721))

    def _target(self, points=None, *, complete=False):
        import torch
        return [{"corners": torch.tensor([self.POINTS if points is None else points],
                                          dtype=torch.float32), "complete": complete}]

    def _maps(self, points=None, *, gradients=False):
        """Bilinear spatial mass plus actual learned offsets, not coordinate IO."""
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        points = self.POINTS if points is None else points
        size = module.MAP_SIZE
        logits = torch.full((1, 4, size, size), -80.0)
        offsets = torch.zeros((1, 4, 2, size, size))
        for corner, point in enumerate(points):
            # Interior base is a fixture construction, NOT decoder clipping.
            base = [min(0.95, max(0.05, coordinate)) for coordinate in point]
            grid = [coordinate * size - 0.5 for coordinate in base]
            x, y = [math.floor(coordinate) for coordinate in grid]
            fx, fy = grid[0] - x, grid[1] - y
            for dy, wy in ((0, 1 - fy), (1, fy)):
                for dx, wx in ((0, 1 - fx), (1, fx)):
                    logits[0, corner, y + dy, x + dx] = math.log(wx * wy)
            for coordinate in range(2):
                offsets[0, corner, coordinate].fill_(
                    (point[coordinate] - base[coordinate]) * size)
        return {"corner_logits": logits.requires_grad_(gradients),
                "corner_offsets": offsets.requires_grad_(gradients)}

    def _gaussians(self, points=None, *, split=0, gradients=False):
        """Independent Gaussian/mixture renderer with identical actual means."""
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        points = self.POINTS if points is None else points
        size = module.MAP_SIZE
        axis = (torch.arange(size, dtype=torch.float32) + 0.5) / size
        sigma = module.GAUSSIAN_SIGMA_CELLS / size
        maps = []
        offsets = torch.zeros((1, 4, 2, size, size))
        for corner, (x, y) in enumerate(points):
            log_y = -0.5 * ((axis - y) / sigma).square()
            if split:
                displacement = split / size
                left = -0.5 * ((axis - x + displacement) / sigma).square()
                right = -0.5 * ((axis - x - displacement) / sigma).square()
                log_x = torch.logaddexp(left, right) - math.log(2)
            else:
                log_x = -0.5 * ((axis - x) / sigma).square()
            logits = log_y[:, None] + log_x[None, :]
            p = logits.flatten().softmax(dim=0).reshape(size, size)
            mean_x = (p.sum(dim=0) * axis).sum()
            mean_y = (p.sum(dim=1) * axis).sum()
            offsets[0, corner, 0].fill_((x - float(mean_x)) * size)
            offsets[0, corner, 1].fill_((y - float(mean_y)) * size)
            maps.append(logits)
        return {"corner_logits": torch.stack(maps)[None].requires_grad_(gradients),
                "corner_offsets": offsets.requires_grad_(gradients)}

    def test_actual_subpixel_quad_not_grid_snapped_or_replaced_with_aabb(self):
        import barry_developer.localization_cnn_spatialcorners as module
        outputs = self._maps()
        decoded = module.decode(outputs)
        self.assertEqual(len(decoded), 1)
        expected = tuple(value for point in self.POINTS for value in point)
        for actual, wanted in zip(decoded[0]["corners"], expected):
            self.assertAlmostEqual(actual, wanted, places=6)
        self.assertNotEqual(decoded[0]["corners"][1], decoded[0]["corners"][3])
        self.assertEqual(decoded[0]["score"], 1.0)
        self.assertFalse(decoded.queue_truncated)
        _, diagnostics = module.loss(outputs, self._target())
        self.assertAlmostEqual(diagnostics["box_iou"], 1.0, places=6)
        self.assertLess(diagnostics["corners"], 1e-9)
        self.assertTrue(all(type(value) is float for value in diagnostics.values()))
        rolled = {name: value.roll(2, dims=1) for name, value in outputs.items()}
        for actual, wanted in zip(module.decode(rolled)[0]["corners"], expected):
            self.assertAlmostEqual(actual, wanted, places=6)

    def test_same_coordinate_means_do_not_hide_malformed_multimodal_maps(self):
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        good = self._gaussians()
        malformed = self._gaussians(split=6, gradients=True)
        good_loss, good_diagnostics = module.loss(good, self._target())
        malformed_loss, malformed_diagnostics = module.loss(malformed, self._target())
        self.assertLess(good_diagnostics["spatial_js"], 1e-6)
        self.assertGreater(malformed_diagnostics["spatial_js"], 0.3)
        for name in ("corners", "relative_edges", "giou"):
            self.assertLess(abs(good_diagnostics[name] - malformed_diagnostics[name]), 2e-6)
        self.assertGreater(float(malformed_loss.detach()), float(good_loss.detach()) + 0.3)
        gradient = torch.autograd.grad(malformed_loss, malformed["corner_logits"])[0]
        self.assertTrue(bool(torch.isfinite(gradient).all()))
        self.assertGreater(float(gradient.abs().sum()), 0)

    def test_shared_cyclic_assignment_preserves_spatial_and_coordinate_gradients(self):
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        truth = self._target()[0]["corners"] + torch.tensor([0.027, 0.019])
        baseline = None
        for rotation in range(4):
            outputs = self._gaussians(gradients=True)
            total, diagnostics = module.loss(outputs, [{"corners": truth.roll(rotation, 1)}])
            gradients = torch.autograd.grad(total, tuple(outputs.values()))
            if baseline is None:
                baseline = (total.detach(), diagnostics, gradients)
            else:
                self.assertTrue(torch.allclose(total, baseline[0], atol=1e-6, rtol=1e-6))
                self.assertEqual(diagnostics, baseline[1])
                for actual, expected in zip(gradients, baseline[2]):
                    self.assertTrue(torch.allclose(actual, expected, atol=1e-6, rtol=1e-6))
        # Rotating the output corner identities must rotate the assigned Gaussian
        # too, not leave the spatial term attached to a canonical corner index.
        outputs = self._gaussians()
        reference, diagnostics = module.loss(outputs, self._target())
        rolled = {name: value.roll(1, 1) for name, value in outputs.items()}
        rotated, rotated_diagnostics = module.loss(rolled, self._target())
        self.assertTrue(torch.allclose(reference, rotated, atol=1e-6, rtol=1e-6))
        self.assertAlmostEqual(diagnostics["spatial_js"], rotated_diagnostics["spatial_js"], places=6)
        with self.assertRaises(ValueError):
            module.loss(outputs, [{"corners": truth.flip(1)}])

    def test_unknown_pixels_never_become_complete_photo_negatives(self):
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        truth = self._target()[0]["corners"] + torch.tensor([0.035, 0.02])
        results = []
        for complete in (False, True):
            outputs = self._gaussians(gradients=True)
            total, _ = module.loss(outputs, [{"corners": truth, "complete": complete}])
            gradients = torch.autograd.grad(total, tuple(outputs.values()))
            results.append((total.detach(), gradients))
            self.assertTrue(bool((gradients[1].sum(dim=(-2, -1)) < 0).all()))
            self.assertGreater(float(gradients[0].abs().sum()), 0)
            self.assertTrue(torch.allclose(gradients[0].sum(dim=(-2, -1)),
                                           torch.zeros((1, 4)), atol=2e-6, rtol=0))
        self.assertTrue(torch.equal(results[0][0], results[1][0]))
        for incomplete, complete in zip(results[0][1], results[1][1]):
            self.assertTrue(torch.equal(incomplete, complete))

    def test_outside_canvas_targets_learn_actual_offsets_and_decode_unclipped(self):
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        points = ((-0.75, 0.18), (0.85, -0.60), (1.65, 0.82), (0.06, 1.45))
        outputs = self._gaussians(points)
        decoded = module.decode(outputs)[0]["corners"]
        expected = points[1:] + points[:1]
        for actual, wanted in zip(decoded, (v for point in expected for v in point)):
            self.assertAlmostEqual(actual, wanted, places=5)
        total, diagnostics = module.loss(outputs, self._target(points))
        self.assertTrue(math.isfinite(float(total)))
        self.assertLess(diagnostics["corners"], 1e-9)
        self.assertLess(abs(diagnostics["spatial_js"]), 1e-6)
        self.assertGreater(diagnostics["offset_magnitude"], 1)
        # The maps already point at the appropriate support boundary. Missing
        # offsets must STILL get actual outside-coordinate regression gradients.
        missing = {"corner_logits": outputs["corner_logits"].clone().requires_grad_(),
                   "corner_offsets": torch.zeros_like(outputs["corner_offsets"], requires_grad=True)}
        failed_loss, _ = module.loss(missing, self._target(points))
        gradient = torch.autograd.grad(failed_loss, missing["corner_offsets"])[0]
        summed = gradient.sum(dim=(-2, -1))
        self.assertGreater(float(summed[0, 0, 0]), 0)
        self.assertGreater(float(summed[0, 1, 1]), 0)
        self.assertLess(float(summed[0, 2, 0]), 0)
        self.assertLess(float(summed[0, 3, 1]), 0)
        self.assertTrue(bool(torch.isfinite(gradient).all()))

    def test_far_offsupport_gaussian_query_is_normalized_without_zero_mass(self):
        import barry_developer.localization_cnn_spatialcorners as module
        # Loss reaches the same query path; targets are not filtered as outside.
        points = ((-100.0, -90.0), (-80.0, -90.0), (-80.0, -70.0), (-100.0, -70.0))
        total, diagnostics = module.loss(self._maps(), self._target(points))
        self.assertTrue(math.isfinite(float(total)))
        self.assertTrue(all(math.isfinite(value) for value in diagnostics.values()))
        self.assertGreater(diagnostics["local_offsets"], 0)
        self.assertGreater(diagnostics["spatial_js"], 0.5)

    def test_undue_offsets_penalized_even_when_their_expectation_cancels(self):
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        baseline = self._gaussians()
        inflated = {name: value.clone() for name, value in baseline.items()}
        p = baseline["corner_logits"].flatten(2).softmax(-1).reshape_as(baseline["corner_logits"])
        axis = (torch.arange(module.MAP_SIZE) + 0.5) / module.MAP_SIZE
        mean = (p.sum(-2) * axis).sum(-1)
        inflated["corner_offsets"][:, :, 0] += 1000 * (axis[None, None, None, :] - mean[:, :, None, None])
        _, before = module.loss(baseline, self._target())
        _, after = module.loss(inflated, self._target())
        self.assertLess(abs(before["corners"] - after["corners"]), 1e-7)
        self.assertGreater(after["offset_magnitude"], before["offset_magnitude"] + 1)

    def test_invalid_geometry_is_rejected_without_reordering_or_fallback(self):
        import barry_developer.localization_cnn_spatialcorners as module
        cases = (((0.4, 0.4),) * 4,
                 ((0.2, 0.2), (0.4, 0.4), (0.6, 0.6), (0.8, 0.8)),
                 (self.POINTS[0], self.POINTS[2], self.POINTS[1], self.POINTS[3]),
                 self.POINTS[::-1])
        for points in cases:
            with self.subTest(points=points):
                result = module.decode(self._maps(points))
                self.assertEqual(result, [])
                self.assertFalse(result.queue_truncated)
        for name, bad in (("corner_logits", float("nan")),
                          ("corner_offsets", float("inf"))):
            outputs = self._maps()
            outputs[name].flatten()[0] = bad
            self.assertEqual(module.decode(outputs), [])
            with self.assertRaises(ValueError):
                module.loss(outputs, self._target())

    def test_queue_truncation_counts_nomination_before_invalid_filter(self):
        import barry_developer.localization_cnn_spatialcorners as module
        for outputs in (self._maps(), self._maps(((0.4, 0.4),) * 4)):
            rejected = module.decode(outputs, max_candidates=0)
            self.assertEqual(rejected, [])
            self.assertTrue(rejected.queue_truncated)
            below = module.decode(outputs, max_candidates=0, score_threshold=1.01)
            self.assertEqual(below, [])
            self.assertFalse(below.queue_truncated)
        self.assertEqual(len(module.decode(self._maps(), score_threshold=1, max_candidates=1)), 1)
        self.assertFalse(module.decode(self._maps(), score_threshold=1.01).queue_truncated)
        with self.assertRaises(ValueError):
            module.decode(self._maps(), score_threshold=float("nan"))

    def test_singleton_finite_target_and_head_boundaries(self):
        import torch
        import barry_developer.localization_cnn_spatialcorners as module
        outputs = self._maps()
        for count in (0, 2):
            with self.subTest(count=count), self.assertRaises(ValueError):
                module.loss(outputs, [{"corners": torch.empty((count, 4, 2))}])
        with self.assertRaises(ValueError):
            module.loss(outputs, [])
        for bad in (float("nan"), float("inf")):
            truth = self._target()[0]["corners"]
            truth[0, 0, 0] = bad
            with self.assertRaises(ValueError):
                module.loss(outputs, [{"corners": truth}])
        doubled = {name: value.repeat(2, *([1] * (value.ndim - 1)))
                   for name, value in outputs.items()}
        with self.assertRaises(ValueError):
            module.decode(doubled)
        malformed = dict(outputs, corner_offsets=outputs["corner_offsets"][:, :, :, :-1])
        with self.assertRaises(ValueError):
            module.decode(malformed)
        mixed = dict(outputs, corner_offsets=outputs["corner_offsets"].double())
        with self.assertRaises(ValueError):
            module.loss(mixed, self._target())



def load_tests(loader, tests, pattern):
    """Exclude optional model execution from the ordinary all-lane discovery."""
    import os
    if os.environ.get("BARRY_PUBLIC_TEST_SUITE") == "all":
        return unittest.TestSuite()
    return tests


if __name__ == "__main__":
    unittest.main()
