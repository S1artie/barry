# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline candidate geometry validation for retained training tools only.

This is not a production scanner backend or a qualified deployment target.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import math
from pathlib import Path
import platform
from time import perf_counter

import numpy as np
import torch

import barry

from barry import geometry

from barry import LocalizationResult, Region, _localization_options

from barry.geometry import canonical_corners, polygon_iou
from .checkpoints import _read_checkpoint, _model_module, architecture_id
from .training import letterbox_gray

CANVAS_SIZE = 320

PREDICTION_GEOMETRY = "directional"

_MODEL_MODULES = frozenset(("localization_cnn_pointpose", "localization_cnn_widecorners"))

_CHECKPOINT_LIMIT = 256 * 1024

_CANDIDATE_LIMIT = 256

_OUTPUT_LIMIT = 128

_NMS_IOU = 0.7

_NMS_ANGLE = math.pi / 12

class DecodedCandidates(list):
    """Decoded proposal list with exact pre-invalid-filter overflow accounting.

    Entries carry flattened normalized x/y corners and a numeric score; this
    container copies the iterable, not its nested records. ``queue_truncated``
    defaults to False and records nomination overflow even if later geometry
    rejection leaves fewer entries. Capacity is enforced by decoders/callers,
    not by this list subclass.
    """

    def __init__(self, values=(), *, queue_truncated=False):
        """Copy candidate records into the list and retain a strict boolean queue_truncated flag; invalid flag types raise ValueError."""
        if type(queue_truncated) is not bool:
            raise ValueError("queue_truncated must be a bool")
        super().__init__(values)
        self.queue_truncated = queue_truncated

def _digest(path):
    """Stream file bytes into SHA256 and return the hexadecimal digest; filesystem errors propagate."""
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def _native_distribution(name):
    """Hash RECORD and all packaged native binaries, a stable coverage superset."""
    distribution = importlib.metadata.distribution(name)
    if distribution.files is None:
        raise ValueError(f"{name} distribution has no installed-file inventory")
    native, records = set(), set()
    for entry in distribution.files:
        filename = str(entry).lower()
        if filename.endswith(".dist-info/record"):
            records.add(Path(distribution.locate_file(entry)).resolve(strict=True))
        elif (filename.endswith((".so", ".dylib", ".dll", ".pyd"))
              or ".so." in filename):
            native.add(Path(distribution.locate_file(entry)).resolve(strict=True))
    if not records or not native:
        raise ValueError(f"{name} native binaries/RECORD are unavailable for provenance")
    return native, records

def _runtime_provenance(checkpoint, architecture=None):
    """Bind the selected checkpoint/source graph and installed Torch/NumPy native inventories to hashes and CPU execution metadata; this is not portability qualification."""
    directory = Path(__file__).resolve().parent
    if architecture is None:
        document, _, _, _ = _read_checkpoint(checkpoint)
        architecture = _model_module(document["model_module"])
    architecture_id(architecture)
    # Only the selected graph and its inherited computation belong to runtime
    # provenance; unrelated imported training experiments are not dependencies.
    paths = {directory / name for name in (
        "__init__.py", "checkpoints.py", "training.py", "validation.py",
        "validation_cascade.py", "localization_cnn_pointpose.py",
        "localization_cnn_boxpose.py", "localization_cnn_widecorners.py",
        "localization_cnn_corner_backbone.py", "localization_cnn_spatialcorners.py")}
    paths.add(Path(checkpoint).resolve(strict=True))
    for module in (barry, geometry, architecture):
        paths.add(Path(module.__file__).resolve(strict=True))
    native_libraries, distribution_records = {}, {}
    for name in ("torch", "numpy"):
        native, records = _native_distribution(name)
        paths.update(native)
        paths.update(records)
        native_libraries[name] = sorted(str(path) for path in native)
        distribution_records[name] = sorted(str(path) for path in records)
    numpy_core = importlib.import_module("numpy._core._multiarray_umath")
    extensions = {"torch._C": str(Path(torch._C.__file__).resolve(strict=True)),
                  "numpy._core._multiarray_umath": str(Path(numpy_core.__file__).resolve(strict=True))}
    paths.update(Path(path) for path in extensions.values())
    sources = {str(path): _digest(path) for path in sorted(paths)}
    runtime = {
        "policy": "pytorch-cpu", "torch_version": str(torch.__version__),
        "numpy_version": np.__version__, "device": "cpu", "dtype": "float32",
        "machine": platform.machine(), "processor": platform.processor(),
        "platform": platform.platform(), "torch_build_configuration": torch.__config__.show(),
        "torch_cpu_capability": torch.backends.cpu.get_cpu_capability(),
        "numpy_cpu_baseline": list(getattr(numpy_core, "__cpu_baseline__", ())),
        "numpy_cpu_dispatch": list(getattr(numpy_core, "__cpu_dispatch__", ())),
        "numpy_cpu_features": {str(key): bool(value) for key, value in
                               sorted(getattr(numpy_core, "__cpu_features__", {}).items())},
        "execution_extensions": extensions,
        "packaged_native_libraries": native_libraries,
        "distribution_records": distribution_records,
        "native_library_scope": "All installed torch/numpy native binaries, including unused backends; not a claim that every binary executes.",
        "portability": "Unproved: Python-invoked PyTorch/NumPy CPU experiment, not a compiled portable-core target.",
    }
    return sources, runtime

def _proposal_region(proposal, mapping, width, height):
    """Reject unusable learned geometry without clipping its fitted corners."""
    if not isinstance(proposal, dict):
        return None
    values, score = proposal.get("corners"), proposal.get("score")
    if (not isinstance(values, (tuple, list)) or len(values) != 8
            or type(score) not in (int, float) or not math.isfinite(score)
            or not all(type(value) in (int, float) and math.isfinite(value) for value in values)):
        return None
    sx, sy, ox, oy = mapping
    mapped = [((value * CANVAS_SIZE - ox) / sx if index % 2 == 0
               else (value * CANVAS_SIZE - oy) / sy)
              for index, value in enumerate(values)]
    try:
        corners = tuple(canonical_corners(mapped))
    except (ValueError, OverflowError):
        return None
    points = list(zip(corners[::2], corners[1::2]))
    turns = [(b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
             for a, b, c in zip(points, points[1:] + points[:1], points[2:] + points[:2])]
    if not all(math.isfinite(turn) and turn > 0 for turn in turns):
        return None
    left = max(0, min(width, math.floor(min(corners[::2]))))
    right = max(0, min(width, math.ceil(max(corners[::2]))))
    top = max(0, min(height, math.floor(min(corners[1::2]))))
    bottom = max(0, min(height, math.ceil(max(corners[1::2]))))
    if left >= right or top >= bottom:
        return None
    # The existing geometry helper consistently uses the long-edge/bar axis.
    angle = geometry._angle(corners) % math.pi
    return Region(left, top, right, bottom, corners), angle, float(score)

def _finish(accepted, reason, started, budget_ms):
    """Sort accepted regions into independent output, clear temporary storage, and account final allocation against the original millisecond budget."""
    accepted.sort(key=lambda item: (item[0].top, item[0].left, item[1]))
    # Populate the frozen object before the last clock sample, so result output
    # allocation is measured too.  These private final field stores happen
    # before publication; no returned object is ever mutated or retained.
    regions = tuple(item[0] for item in accepted)
    accepted.clear()
    result = LocalizationResult(regions, reason == "complete", reason, 0.0)
    elapsed = (perf_counter() - started) * 1000
    if budget_ms is not None and elapsed >= budget_ms:
        object.__setattr__(result, "complete", False)
        object.__setattr__(result, "stop_reason", "deadline")
    object.__setattr__(result, "elapsed_ms", elapsed)
    return result

class _SelectedStage:
    """Sequential-use frozen CPU model; no frame, proposal or answer cache."""

    def __init__(self, checkpoint, checkpoint_sha256, model_name, score_threshold):
        """Configure single-thread Torch execution, authenticate and strictly load the checkpoint, then freeze CPU float32 model parameters."""
        torch.set_num_threads(1)
        if torch.get_num_interop_threads() != 1:
            # Refuse an already-initialized incompatible global thread pool;
            # silently running with more threads would falsify this experiment.
            torch.set_num_interop_threads(1)
        document, _, _, _ = _read_checkpoint(checkpoint, checkpoint_sha256)
        if document["model_module"] != model_name:
            raise ValueError("CNN checkpoint model changed after provenance snapshot")
        module = _model_module(model_name)
        if module.CANVAS_SIZE != CANVAS_SIZE or module.PREDICTION_GEOMETRY != PREDICTION_GEOMETRY:
            raise ValueError("CNN source does not implement the declared canvas/geometry")
        with torch.device("cpu"):
            model = module.build_model().to(device="cpu", dtype=torch.float32)
        model.load_state_dict(document["state_dict"], strict=True)
        model.eval()
        model.requires_grad_(False)
        self._model = model
        self._decode = module.decode
        self._score_threshold = score_threshold

def build_validation_stage(checkpoint, expected_model):
    """Return a checkpoint-bound stage class and its provenance metadata.

    ``expected_model`` must be an allowlisted serialization ID matching the
    bounded checkpoint. Hashes cover source and installed numerical libraries,
    not merely package versions. Invalid schema/model or changed bytes raise
    ValueError; filesystem and package-inventory failures propagate. Instances
    load frozen CPU float32 state at a fixed 0.15 score threshold and require
    sequential use with unchanged single-thread Torch configuration.
    """
    if expected_model not in _MODEL_MODULES:
        raise ValueError("unsupported selected CNN stage")
    checkpoint_path = Path(checkpoint).resolve(strict=True)
    document, checksum, serialized_bytes, numerical_bytes = _read_checkpoint(checkpoint_path)
    model_name = document["model_module"]
    if model_name != expected_model:
        raise ValueError(f"selected CNN stage requires {expected_model}")
    sources, runtime = _runtime_provenance(checkpoint_path, _model_module(model_name))
    if sources[str(checkpoint_path)] != checksum:
        raise ValueError("CNN checkpoint changed during provenance snapshot")
    frozen_path = str(checkpoint_path)

    class Stage(_SelectedStage):
        """Factory-bound selected checkpoint stage; construction reauthenticates the captured digest before loading frozen CPU state."""
        def __init__(self):
            """Instantiate the factory-captured checkpoint, digest and fixed 0.15 score threshold."""
            super().__init__(frozen_path, checksum, model_name, .15)

    metadata = {
        "target": f"{__name__}:Stage", "experimental": False,
        "source_files": sources, "scalar_primitives": {}, "python_code_sha256": {},
        "namespace_packages": {}, "runtime_policy": "pytorch-cpu", "runtime": runtime,
        "immutable_configuration": {
            "checkpoint": frozen_path, "checkpoint_sha256": checksum,
            "model_module": model_name, "score_threshold": .15,
            "canvas_size": CANVAS_SIZE, "prediction_geometry": PREDICTION_GEOMETRY,
            "torch_intraop_threads": 1, "torch_interop_threads": 1,
            "max_candidates": _CANDIDATE_LIMIT, "max_output_regions": _OUTPUT_LIMIT,
            "serialized_checkpoint_bytes": serialized_bytes, "numerical_state_bytes": numerical_bytes,
            "nms_polygon_iou": _NMS_IOU, "nms_angle_degrees": 15,
            "resampler": "bounded-strided-numpy-bilinear-pixel-centers-white-letterbox",
            "decode_saturation_policy": "Exact pre-invalid-filter queue_truncated",
        },
        "audit_scope": "Selected CPU computation and authenticated model/public geometry sources, distribution RECORDs and packaged Torch/NumPy native binaries are source-bound. Numerical native qualification remains separate.",
    }
    return Stage, metadata
