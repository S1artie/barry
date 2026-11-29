# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Bounded selected-model checkpoint loading for offline training and asset export.

No model execution, detector construction or inference API lives here. Stable
unqualified architecture names are serialization IDs in the untouched model files.
"""
from __future__ import annotations

import hashlib
import importlib
import io
from pathlib import Path

import torch

CANVAS_SIZE = 320
PREDICTION_GEOMETRY = "directional"
_MODEL_MODULES = frozenset(("localization_cnn_pointpose", "localization_cnn_widecorners"))
_CHECKPOINT_LIMIT = 256 * 1024


def model_resources():
    """Locate retained checkpoints only in this module's public source checkout."""
    module = Path(__file__).resolve()
    root = module.parents[3]
    models = root / "cnn/models"
    if ((root / "tools/developer/barry_developer/checkpoints.py").resolve() == module
            and (root / "pyproject.toml").is_file() and models.is_dir()):
        return models
    raise ValueError("CNN checkpoints require a Barry source checkout with cnn/models")


def _read_checkpoint(path, expected_sha256=None):
    """Read at most 256 KiB, optionally authenticate SHA256, and return schema, digest, serialized and tensor byte counts. Dense finite CPU float32 state is required; malformed schema or bounds raise ValueError."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size > _CHECKPOINT_LIMIT:
        raise ValueError("CNN checkpoint must be a file of at most 256 KiB")
    with path.open("rb") as stream:
        encoded = stream.read(_CHECKPOINT_LIMIT + 1)
    if len(encoded) > _CHECKPOINT_LIMIT:
        raise ValueError("serialized CNN checkpoint exceeds 256 KiB")
    checksum = hashlib.sha256(encoded).hexdigest()
    if expected_sha256 is not None and checksum != expected_sha256:
        raise ValueError("CNN checkpoint changed after provenance snapshot")
    document = torch.load(io.BytesIO(encoded), weights_only=True, map_location="cpu")
    required = {"schema_version", "model_module", "canvas_size",
                "prediction_geometry", "state_dict"}
    if not isinstance(document, dict) or set(document) != required:
        raise ValueError("CNN checkpoint must contain only the fixed inference schema")
    if (type(document["schema_version"]) is not int or document["schema_version"] != 1
            or type(document["canvas_size"]) is not int or document["canvas_size"] != CANVAS_SIZE
            or type(document["model_module"]) is not str
            or document["model_module"] not in _MODEL_MODULES
            or document["prediction_geometry"] != PREDICTION_GEOMETRY):
        raise ValueError("unsupported CNN checkpoint schema/model/geometry")
    state = document["state_dict"]
    if not isinstance(state, dict) or not state:
        raise ValueError("CNN checkpoint requires a nonempty state_dict")
    numerical_bytes = 0
    for name, value in state.items():
        if (type(name) is not str or type(value) is not torch.Tensor
                or value.device.type != "cpu" or value.layout != torch.strided
                or value.dtype != torch.float32):
            raise ValueError("CNN state_dict requires named dense CPU float32 tensors")
        numerical_bytes += value.numel() * value.element_size()
        if numerical_bytes > _CHECKPOINT_LIMIT:
            raise ValueError("numerical CNN state exceeds 256 KiB")
        if not torch.isfinite(value).all().item():
            raise ValueError("nonfinite CNN checkpoint weights")
    return document, checksum, len(encoded), numerical_bytes


def _model_module(name):
    """Resolve stable checkpoint IDs, never an arbitrary import target."""
    if type(name) is not str or name not in _MODEL_MODULES:
        raise ValueError("CNN model module is not allowlisted")
    return importlib.import_module(f"{__package__}.{name}")


def architecture_id(module):
    """Return the validated serialization ID, not a qualified import name."""
    name = getattr(module, "__name__", "").rsplit(".", 1)[-1]
    if name not in _MODEL_MODULES or module is not _model_module(name):
        raise ValueError("CNN architecture module is not an allowlisted owner")
    return name
