# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Synthetic geometry, real gradients and checkpoint bounds; no corpus inputs.

Source-only delivery: the integration owner runs these optional-ML tests.
"""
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
class WideSpatialCornerTests(unittest.TestCase):
    POINTS = ((0.237, 0.193), (0.813, 0.271),
              (0.744, 0.817), (0.163, 0.721))

    def setUp(self):
        import torch
        import barry_developer.localization_cnn_widecorners as module
        self.torch = torch
        self.module = module

    def target(self, points=None):
        return [{"corners": self.torch.tensor(
            [self.POINTS if points is None else points], dtype=self.torch.float32)}]


    def test_unsupported_model_inputs_fail_closed(self):
        torch = self.torch
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(480017)
            model = self.module.build_model()
        for image in (torch.zeros((0, 1, 320, 320)), torch.zeros((1, 2, 320, 320)),
                      torch.zeros((1, 1, 319, 320)), torch.zeros((1, 320, 320)),
                      torch.zeros((1, 1, 320, 320), dtype=torch.float64)):
            with self.subTest(shape=image.shape, dtype=image.dtype), self.assertRaises(ValueError):
                model(image)

    def test_real_model_backprop_ownership_and_no_position_fallback(self):
        torch = self.torch
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(480017)
            model = self.module.build_model()
        x = torch.linspace(0, 1, 320)[None, :]
        y = torch.linspace(0, 1, 320)[:, None]
        image = (0.4 + 0.3 * torch.sin(73 * x + 11 * y) + 0.2 * y)[None, None]
        original_image = image.clone()
        original_state = {name: value.clone() for name, value in model.state_dict().items()}
        outputs = model(image)
        objective, _ = self.module.loss(outputs, self.target())
        objective.backward()
        for parameter in (model.corner_maps.weight, model.corner_offsets.weight,
                          model.backbone.stem[0].weight, model.backbone.lateral32[0].weight):
            self.assertIsNotNone(parameter.grad)
            self.assertTrue(bool(torch.isfinite(parameter.grad).all()))
            self.assertGreater(float(parameter.grad.abs().sum()), 0)
        self.assertTrue(torch.equal(image, original_image))
        for name, value in model.state_dict().items():
            self.assertTrue(torch.equal(value, original_state[name]))
        with torch.no_grad():
            reference = model(image)
            outputs["corner_logits"].fill_(float("nan"))
            outputs["corner_offsets"].fill_(float("inf"))
            repeated = model(image)
            for name in reference:
                self.assertTrue(torch.equal(reference[name], repeated[name]))
            image.fill_(float("nan"))
            for value in reference.values():
                self.assertTrue(bool(torch.isfinite(value).all()))
            # Uniform corner queries coincide. A learned position/AABB fallback
            # would fabricate geometry here instead of rejecting the prediction.
            for head in (model.corner_maps, model.corner_offsets):
                head.weight.zero_()
                head.bias.zero_()
            self.assertEqual(self.module.decode(model(original_image)), [])



def load_tests(loader, tests, pattern):
    """Exclude optional model execution from the ordinary all-lane discovery."""
    import os
    if os.environ.get("BARRY_PUBLIC_TEST_SUITE") == "all":
        return unittest.TestSuite()
    return tests


if __name__ == "__main__":
    unittest.main()
