# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Point-query supervision, learned geometry ranking, and ownership boundaries."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/developer"))
HAS_TORCH = importlib.util.find_spec("torch") is not None


@unittest.skipUnless(HAS_TORCH, "optional ml extra is not installed")
class PointPoseTests(unittest.TestCase):
    def _outputs(self, *, batch=1, gradients=False):
        import torch
        shape = torch.tensor([0., 0., 1., 0.1, 0.8, 1., 0.1, 0.9])
        values = {
            "heatmap": torch.full((batch, 1, 80, 80), -8.),
            "offsets": torch.full((batch, 2, 80, 80), 0.5),
            "ltrb": torch.full((batch, 4, 80, 80), 0.08),
            "shape": shape[None, :, None, None].expand(batch, 8, 80, 80).clone(),
            "point_logits": torch.zeros((batch, 1, 80, 80)),
        }
        return {key: value.requires_grad_(gradients) for key, value in values.items()}

    def _quads(self):
        import torch
        return torch.tensor([
            [[0.12, 0.13], [0.32, 0.15], [0.30, 0.29], [0.13, 0.27]],
            [[0.62, 0.61], [0.84, 0.63], [0.80, 0.85], [0.64, 0.81]],
        ])

    def _mixture(self, quads):
        """Independent direct Gaussian construction for ordinary interior points."""
        import torch
        centers = quads.mean(dim=1) * 80
        axis = torch.arange(80, dtype=quads.dtype) + 0.5
        distributions = []
        for x, y in centers:
            energy = -0.5 * ((axis[None, :] - x).square() +
                             (axis[:, None] - y).square())
            distributions.append(energy.flatten().softmax(dim=0).reshape(80, 80))
        return torch.stack(distributions).mean(dim=0)

    def test_equal_positive_mixture_gradient_and_order_cyclic_invariance(self):
        import torch
        import barry_developer.localization_cnn_boxpose as base
        import barry_developer.localization_cnn_pointpose as module
        quads = self._quads()
        expected = self._mixture(quads)
        baseline = None
        for corners in (quads, quads.flip(0), quads.roll(1, dims=1)):
            outputs = self._outputs(gradients=True)
            with torch.no_grad():
                outputs["point_logits"][0, 0, :, 40:] = 1.3
            target = [{"corners": corners, "complete": False}]
            total, diagnostics = module.loss(outputs, target)
            base_total, _ = base.loss(outputs, target)
            log_p = outputs["point_logits"].flatten().log_softmax(dim=0)
            wanted_ce = -(expected.flatten() * log_p).sum()
            self.assertTrue(torch.allclose(diagnostics["query_ce"], wanted_ce, atol=2e-6))
            self.assertTrue(torch.allclose(total, base_total + 0.1 * wanted_ce))
            gradient = torch.autograd.grad(total, outputs["point_logits"])[0]
            wanted_gradient = 0.1 * (log_p.exp().reshape(80, 80) - expected)
            self.assertTrue(torch.allclose(gradient[0, 0], wanted_gradient, atol=1e-7))
            if baseline is not None:
                self.assertTrue(torch.allclose(gradient, baseline, atol=1e-7))
            baseline = gradient

    def test_outside_raw_centroids_are_finite_and_not_clipped_to_boundary(self):
        import torch
        import barry_developer.localization_cnn_pointpose as module
        # Both centers lie outside, but their normalized Gaussian tail densities
        # differ. Clamping raw centers to 1 would erase that distinction.
        gradients = []
        for displacement in (0.29, 1.75):
            outputs = self._outputs(gradients=True)
            corners = self._quads()[1:] + displacement
            total, diagnostics = module.loss(
                outputs, [{"corners": corners, "complete": False}])
            gradient = torch.autograd.grad(total, outputs["point_logits"])[0]
            self.assertTrue(bool(torch.isfinite(total)))
            self.assertTrue(bool(torch.isfinite(diagnostics["query_ce"])))
            self.assertTrue(bool(torch.isfinite(gradient).all()))
            self.assertLess(float(gradient[0, 0, -1, -1]), -0.05)
            gradients.append(gradient)
        self.assertFalse(torch.equal(*gradients))

    def test_empty_incomplete_has_connected_zero_without_background_labels(self):
        import torch
        import barry_developer.localization_cnn_pointpose as module
        for complete in (False, True):
            outputs = self._outputs(gradients=True)
            target = [{"corners": torch.empty((0, 4, 2)), "complete": complete}]
            total, diagnostics = module.loss(outputs, target)
            gradients = torch.autograd.grad(total, tuple(outputs.values()))
            self.assertEqual(float(diagnostics["query_ce"]), 0)
            self.assertTrue(torch.equal(gradients[-1], torch.zeros_like(gradients[-1])))
            if complete:
                self.assertGreater(float(gradients[0].sum()), 0)
            else:
                self.assertEqual(float(total), 0)
                for gradient in gradients:
                    self.assertEqual(float(gradient.abs().sum()), 0)

    def test_mean_excludes_empty_images_and_leaves_their_query_unsupervised(self):
        import torch
        import barry_developer.localization_cnn_pointpose as module
        outputs = self._outputs(batch=2, gradients=True)
        corners = self._quads()
        total, diagnostics = module.loss(outputs, [
            {"corners": corners, "complete": False},
            {"corners": torch.empty((0, 4, 2)), "complete": False},
        ])
        one = self._outputs(gradients=True)
        _, single_diagnostics = module.loss(one, [{"corners": corners, "complete": False}])
        self.assertTrue(torch.equal(diagnostics["query_ce"], single_diagnostics["query_ce"]))
        gradient = torch.autograd.grad(total, outputs["point_logits"])[0]
        expected = 0.1 * (torch.full((80, 80), 1 / 6400) - self._mixture(corners))
        self.assertTrue(torch.allclose(gradient[0, 0], expected, atol=1e-7))
        self.assertEqual(float(gradient[1].abs().sum()), 0)

    def test_query_selects_different_physical_box_without_changing_geometry(self):
        import torch
        import barry_developer.localization_cnn_boxpose as base
        import barry_developer.localization_cnn_pointpose as module
        outputs = self._outputs()
        outputs["heatmap"][0, 0, 20, 16] = 2
        outputs["heatmap"][0, 0, 55, 62] = 1
        outputs["ltrb"][0, :, 55, 62] = torch.tensor([0.12, 0.06, 0.07, 0.11])
        original = base.decode(outputs, max_candidates=2)
        self.assertEqual(len(original), 2)
        outputs["point_logits"][0, 0, 55, 62] = 8
        snapshot = {name: value.clone() for name, value in outputs.items()}
        identities = {name: id(value) for name, value in outputs.items()}
        selected = module.decode(outputs, score_threshold=0.1, max_candidates=1)
        self.assertEqual(len(selected), 1)
        self.assertTrue(selected.queue_truncated)
        self.assertEqual(selected[0]["corners"], original[1]["corners"])
        self.assertNotEqual(selected[0]["corners"], original[0]["corners"])
        self.assertTrue(module.decode(outputs, max_candidates=0).queue_truncated)
        self.assertEqual(len(module.decode(outputs, score_threshold=1.0)), 0)
        for name in outputs:
            self.assertEqual(id(outputs[name]), identities[name])
            self.assertTrue(torch.equal(outputs[name], snapshot[name]))
        # The unbatched public decoder boundary has the same geometry/ranking.
        unbatched = {name: value[0] for name, value in outputs.items()}
        self.assertEqual(module.decode(unbatched, max_candidates=1), selected)

    def test_loss_preserves_predictions_and_target_ownership(self):
        import torch
        import barry_developer.localization_cnn_pointpose as module
        outputs = self._outputs(gradients=True)
        targets = [{"corners": self._quads(), "complete": False}]
        before = {name: value.detach().clone() for name, value in outputs.items()}
        corners = targets[0]["corners"].clone()
        module.loss(outputs, targets)
        self.assertTrue(torch.equal(targets[0]["corners"], corners))
        for name, value in outputs.items():
            self.assertTrue(torch.equal(value, before[name]))

    def test_invalid_heads_are_rejected_by_both_public_boundaries(self):
        import torch
        import barry_developer.localization_cnn_pointpose as module
        changes = [
            ("point_logits", lambda value: value[:, :, :-1]),
            ("point_logits", lambda value: value.expand(1, 2, 80, 80)),
            ("point_logits", lambda value: value.double()),
            ("point_logits", lambda value: value.to(torch.int64)),
            ("heatmap", lambda value: value.double()),
            ("offsets", lambda value: value[:, :, :, :-1]),
        ]
        for name in ("point_logits", "heatmap", "offsets", "ltrb", "shape"):
            for invalid in (float("nan"), float("inf")):
                def corrupt(value, invalid=invalid):
                    value = value.clone()
                    value.flatten()[0] = invalid
                    return value
                changes.append((name, corrupt))
        for name, change in changes:
            with self.subTest(head=name, change=change):
                outputs = self._outputs()
                outputs[name] = change(outputs[name])
                with self.assertRaises(ValueError):
                    module.decode(outputs)
                with self.assertRaises(ValueError):
                    module.loss(outputs, [{"corners": self._quads(), "complete": False}])

    def test_invalid_target_shape_or_nonfinite_raw_geometry_is_rejected(self):
        import torch
        import barry_developer.localization_cnn_pointpose as module
        invalid_targets = [torch.zeros((4, 2)), torch.zeros((1, 8)),
                           torch.full((1, 4, 2), float("nan")),
                           torch.full((1, 4, 2), float("inf"))]
        for corners in invalid_targets:
            with self.subTest(shape=tuple(corners.shape)):
                with self.assertRaises(ValueError):
                    module.loss(self._outputs(), [{"corners": corners, "complete": False}])


def load_tests(loader, tests, pattern):
    """Exclude optional model execution from the ordinary all-lane discovery."""
    import os
    if os.environ.get("BARRY_PUBLIC_TEST_SUITE") == "all":
        return unittest.TestSuite()
    return tests


if __name__ == "__main__":
    unittest.main()
