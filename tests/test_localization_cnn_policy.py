# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Consumer-visible training-policy and bounded-image CNN regressions.

The ML dependency is optional; ordinary portable development need not install it.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/developer"))
HAS_TORCH = importlib.util.find_spec('torch') is not None


@unittest.skipUnless(HAS_TORCH, 'optional ml extra is not installed')
class CnnPolicyTests(unittest.TestCase):

    def test_architecture_resolver_rejects_import_targets_and_forged_owners(self):
        from types import SimpleNamespace
        from barry_developer.checkpoints import _model_module, architecture_id

        for invalid in ('os', 'barry.cnn.localization_cnn_pointpose',
                        'localization_cnn_boxpose', 'localization_cnn_spatialcorners', '', None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _model_module(invalid)
        with self.assertRaises(ValueError):
            architecture_id(SimpleNamespace(__name__='localization_cnn_pointpose'))

    def test_checkpoint_resources_require_the_exact_source_checkout(self):
        from barry_developer import checkpoints
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            module = root / "tools/developer/barry_developer/checkpoints.py"
            module.parent.mkdir(parents=True)
            module.touch()
            models = root / "cnn/models"
            models.mkdir(parents=True)
            manifest = root / "pyproject.toml"
            manifest.touch()
            with patch.object(checkpoints, "__file__", str(module)):
                self.assertEqual(checkpoints.model_resources(), models)
                manifest.unlink()
                with self.assertRaisesRegex(ValueError, "CNN checkpoints require a Barry source checkout with cnn/models"):
                    checkpoints.model_resources()
                manifest.touch()
                models.rmdir()
                with self.assertRaisesRegex(ValueError, "CNN checkpoints require a Barry source checkout with cnn/models"):
                    checkpoints.model_resources()
                models.mkdir()
            foreign = root / "elsewhere/barry_developer/checkpoints.py"
            with patch.object(checkpoints, "__file__", str(foreign)):
                with self.assertRaisesRegex(ValueError, "CNN checkpoints require a Barry source checkout with cnn/models"):
                    checkpoints.model_resources()

    def test_retained_checkpoint_hashes_and_unqualified_architectures_round_trip(self):
        from barry_developer.checkpoints import (
            _model_module, _read_checkpoint, architecture_id, model_resources)
        self.assertEqual(model_resources(), ROOT / "cnn/models")
        for name, digest in (
                ("pointpose", "cac63ae62532c4cf2e32fdf61e96c32183c59b8b7cfc9b35525811a892dec042"),
                ("widecorners", "a966c211a81ad7d4914090759a17ff82ce985c7c2f61da56f7360d6081a7a353")):
            with self.subTest(model=name):
                document, checksum, _, _ = _read_checkpoint(
                    model_resources() / (name + ".pt"), digest)
                module = _model_module(document["model_module"])
                self.assertEqual(architecture_id(module), "localization_cnn_" + name)
                self.assertEqual(checksum, digest)
                model = module.build_model()
                model.load_state_dict(document["state_dict"], strict=True)


    def test_unknown_photo_pixels_are_not_background_negatives(self):
        import torch
        from barry_developer.checkpoints import _model_module
        torch.set_num_threads(1)
        target = torch.tensor([[[.2, .2], [.8, .2], [.8, .8], [.2, .8]]])
        for name, key in (('pointpose', 'heatmap'),):
            module = _model_module('localization_cnn_' + name)
            model = module.build_model()
            for complete in (False, True):
                with self.subTest(model=name, complete=complete):
                    model.zero_grad(set_to_none=True)
                    outputs = model(torch.full((1, 1, 320, 320), .7))
                    logits = outputs[key]
                    logits.retain_grad()
                    loss, _ = module.loss(outputs, [{'corners': target, 'complete': complete}])
                    loss.backward()
                    # Known object supervision must encourage its positive response.
                    self.assertLess(float(logits.grad[0, 0, 40, 40]), 0)
                    outside = float(logits.grad[0, 0, 0, 0])
                    if complete:
                        self.assertGreater(outside, 0)
                    else:
                        self.assertEqual(outside, 0)

    def test_selected_fine_loss_trains_maps_offsets_and_backbone(self):
        import torch
        from barry_developer.checkpoints import _model_module
        torch.set_num_threads(1)
        with torch.random.fork_rng(devices=[]), torch.device('cpu'):
            torch.random.default_generator.manual_seed(380017)
            module = _model_module('localization_cnn_widecorners')
            model = module.build_model()
            outputs = model(torch.linspace(0, 1, 320 * 320).reshape(1, 1, 320, 320))
            corners = torch.tensor([[[.2, .25], [.8, .3], [.75, .7], [.15, .65]]])
            loss, _ = module.loss(outputs, [{'corners': corners, 'complete': False}])
            self.assertTrue(bool(torch.isfinite(loss)))
            loss.backward()
        for layer in (model.corner_maps, model.corner_offsets, model.backbone):
            gradients = [parameter.grad for parameter in layer.parameters()]
            self.assertTrue(all(value is not None and bool(torch.isfinite(value).all())
                                for value in gradients))
            self.assertGreater(sum(float(value.abs().sum()) for value in gradients), 0)

    def test_invalid_quads_cannot_hide_saturated_selected_candidate_queue(self):
        import torch
        from barry_developer import localization_cnn_pointpose as pointpose
        # Every heatmap cell is eligible; regression predicts degenerate quads.
        # Shape rejection must not erase the fact that additional candidates
        # were discarded before the public wrapper could examine them.
        outputs = {'heatmap': torch.zeros(1, 1, 80, 80),
                   'offsets': torch.full((1, 2, 80, 80), .5),
                   'ltrb': torch.ones(1, 4, 80, 80),
                   'shape': torch.zeros(1, 8, 80, 80),
                   'point_logits': torch.zeros(1, 1, 80, 80)}
        candidates = pointpose.decode(outputs)
        self.assertEqual(candidates, [])
        self.assertTrue(candidates.queue_truncated)

    def test_bilinear_sampling_accepts_missing_last_row_padding(self):
        import torch
        from barry_developer.training import letterbox_gray
        pixels = bytes((0, 51, 102, 77, 88, 153, 204, 255))
        canvas, transform = letterbox_gray(pixels, 3, 2, 5, canvas_size=4)
        expected = torch.tensor([[0, .125, .275, .4], [.3, .425, .575, .7],
                                 [.6, .725, .875, 1], [1, 1, 1, 1]])
        torch.testing.assert_close(canvas[0, 0], expected, atol=1e-6, rtol=0)
        self.assertEqual(transform, (4 / 3, 1.5, 0, 0))
        before = canvas.clone()
        letterbox_gray(bytes((255, 0)), 2, 1, 2, canvas_size=4)
        torch.testing.assert_close(canvas, before, atol=0, rtol=0)
        self.assertEqual(pixels, bytes((0, 51, 102, 77, 88, 153, 204, 255)))


def load_tests(loader, tests, pattern):
    """Exclude optional model execution from the ordinary all-lane discovery."""
    import os
    if os.environ.get("BARRY_PUBLIC_TEST_SUITE") == "all":
        return unittest.TestSuite()
    return tests


if __name__ == '__main__':
    unittest.main()
