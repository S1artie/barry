# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline PointPose/WideCorners candidate validation for developer training.

This preserved validation procedure is not a production scanner backend. Only
explicit training tools construct it with authenticated candidate checkpoints.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from time import perf_counter

import numpy as np
import torch
from barry.frames import validate_gray
from . import validation as runtime


_TILE_SIDE = 256
# A kernel cannot be interrupted. Admission is explicit, not a wall-time claim.
_MIN_VIEW_TIME_SECONDS = .018
_RECOVERY_WINDOWS = ((0., 0., 1.), (.25, .25, .5),
                     (0., 0., .5), (.5, 0., .5), (0., .5, .5), (.5, .5, .5),
                     (.25, 0., .5), (0., .25, .5), (.5, .25, .5), (.25, .5, .5))


def _crop_tensor(data, width, height, stride, window, *, sampling="letterbox",
                 quarter_turns=0):
    """Borrow strided bytes into a bounded tile with an exact per-axis inverse."""
    if type(sampling) is not str or sampling not in ("letterbox", "stretch"):
        raise ValueError("crop sampling must be letterbox or stretch")
    if (type(quarter_turns) is not int or not 0 <= quarter_turns <= 3
            or (quarter_turns and sampling != "stretch")):
        raise ValueError("invalid CNN crop quarter turn")
    left, top, right, bottom = window
    if (not all(math.isfinite(v) for v in window)
            or not 0 <= left < right <= width or not 0 <= top < bottom <= height):
        raise ValueError("invalid CNN crop window")
    crop_width, crop_height = right - left, bottom - top
    if sampling == "stretch":
        rw = rh = _TILE_SIDE
    else:
        scale = _TILE_SIDE / max(crop_width, crop_height)
        rw, rh = max(1, round(crop_width * scale)), max(1, round(crop_height * scale))
    sx, sy = rw / crop_width, rh / crop_height
    px, py = (runtime.CANVAS_SIZE - rw) // 2, (runtime.CANVAS_SIZE - rh) // 2
    source = np.ndarray((height, width), dtype=np.uint8, buffer=data, strides=(stride, 1))
    x = left + (np.arange(rw, dtype=np.float64) + .5) / sx - .5
    y = top + (np.arange(rh, dtype=np.float64) + .5) / sy - .5
    np.clip(x, 0, width - 1, out=x)
    np.clip(y, 0, height - 1, out=y)
    x0, y0 = x.astype(np.intp), y.astype(np.intp)
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    wx, wy = (x - x0).astype(np.float32)[None, :], (y - y0).astype(np.float32)[:, None]
    upper = source[y0[:, None], x0[None, :]].astype(np.float32)
    upper *= 1 - wx
    upper += source[y0[:, None], x1[None, :]] * wx
    lower = source[y1[:, None], x0[None, :]].astype(np.float32)
    lower *= 1 - wx
    lower += source[y1[:, None], x1[None, :]] * wx
    upper *= 1 - wy
    lower *= wy
    upper += lower
    upper *= 1 / 255
    np.clip(upper, 0, 1, out=upper)
    canvas = np.ones((1, 1, runtime.CANVAS_SIZE, runtime.CANVAS_SIZE), dtype=np.float32)
    canvas[0, 0, py:py + rh, px:px + rw] = (
        np.rot90(upper, quarter_turns) if quarter_turns else upper)
    # x_canvas = x_source*sx + (pad - crop_origin*sx).
    return torch.from_numpy(canvas), (sx, sy, px - left * sx, py - top * sy)


def _context_window(region, width, height, context):
    """Expand region bounds by a multiplicative context factor around the center and constrain the window to source pixel bounds."""
    cx, cy = (region.left + region.right) / 2, (region.top + region.bottom) / 2
    rx = (region.right - region.left) * context / 2
    ry = (region.bottom - region.top) * context / 2
    return (max(0., cx - rx), max(0., cy - ry),
            min(float(width), cx + rx), min(float(height), cy + ry))




def _predict_view(detector, data, width, height, stride, window, deadline, *,
                  quarter_turns=0):
    """Admit one view only with remaining original-deadline time; release tensors after inference and return mapped bounded proposals, or None on deadline. Kernels are not interruptible."""
    if deadline - perf_counter() < _MIN_VIEW_TIME_SECONDS:
        return None
    pixels, mapping = (runtime.letterbox_gray(data, width, height, stride) if window is None
                       else _crop_tensor(data, width, height, stride, window,
                                         sampling="stretch", quarter_turns=quarter_turns))
    if deadline - perf_counter() < _MIN_VIEW_TIME_SECONDS:
        del pixels
        return None
    with torch.inference_mode():
        outputs = detector._model(pixels)
        if perf_counter() < deadline:
            proposals = detector._decode(outputs, score_threshold=detector._score_threshold,
                                         max_candidates=runtime._CANDIDATE_LIMIT)
        else:
            proposals = None
        del outputs
    del pixels
    if proposals is None or perf_counter() >= deadline:
        return None
    if not isinstance(proposals, runtime.DecodedCandidates) or len(proposals) > runtime._CANDIDATE_LIMIT:
        raise ValueError("selected CNN decode must return bounded accounted proposals")
    if quarter_turns:
        for proposal in proposals:
            corners = proposal["corners"]
            for _ in range(quarter_turns):
                corners = [value for x, y in zip(corners[::2], corners[1::2])
                           for value in (1.-y, x)]
            proposal["corners"] = corners
    return proposals, mapping


def build_validation_pipeline(coarse_checkpoint, fine_checkpoint):
    """Return the offline candidate validator class and source/model facts.

    Paths must contain the selected PointPose and WideCorners schemas; combined
    serialized and numerical sizes may not exceed 256 KiB. Construction binds
    both digests and rejects conflicting source provenance. The returned class
    reloads those exact checkpoints; callers must use its instances sequentially
    and preserve the process-wide single-thread Torch settings.
    """
    base, metadata = runtime.build_validation_stage(coarse_checkpoint, "localization_cnn_pointpose")
    fine_base, fine_metadata = runtime.build_validation_stage(fine_checkpoint, "localization_cnn_widecorners")
    primary = metadata["immutable_configuration"]
    secondary = fine_metadata["immutable_configuration"]
    numerical = primary["numerical_state_bytes"] + secondary["numerical_state_bytes"]
    serialized = primary["serialized_checkpoint_bytes"] + secondary["serialized_checkpoint_bytes"]
    if max(numerical, serialized) > runtime._CHECKPOINT_LIMIT:
        raise ValueError(f"combined coarse+fine exceeds256KiB: numeric={numerical}, serialized={serialized}")

    class Detector(base):
        """Sequential-use coarse/fine CPU candidate validator; image bytes are borrowed only during each call and results own their geometry."""
        def __init__(self):
            """Construct the authenticated coarse stage and a distinct authenticated fine stage; no image is retained."""
            super().__init__()
            self._fine_detector = fine_base()

        def find_regions_gray(self, data, width, height, stride, *,
                              budget_ms=None, max_regions=32):
            """Find regions without a timeout, or within explicit 1..1000 ms.

            Borrow grayscale byte rows of ``width`` pixels with byte ``stride``;
            trailing padding after the final row is not required. Validation
            errors propagate before inference. ``max_regions`` defaults to 32
            and uses the shared localization-options range. Returned regions
            own source-pixel geometry and may be partial on deadline, candidate
            work limit or region limit. The original entry clock includes
            validation, sampling and result construction; individual
            Torch kernels cannot be interrupted. A 1 ms budget admits no view.
            """
            started = perf_counter()
            runtime._localization_options(budget_ms, max_regions)
            validate_gray(data, width, height, stride, operation="find_regions_gray")
            deadline = (float("inf") if budget_ms is None
                        else started + (budget_ms - 1) / 1000)
            return self._find_regions_gray(
                data, width, height, stride, started=started, deadline=deadline,
                budget_ms=budget_ms, max_regions=max_regions)

        def _find_regions_gray(self, data, width, height, stride, *, started,
                               deadline, budget_ms, max_regions):
            """Drain primary-view progress under one original deadline and finalize independent regions with elapsed-time accounting."""
            accepted, reason = (), "deadline"
            for accepted, reason, _ in self._primary_views_gray(
                    data, width, height, stride, deadline=deadline,
                    budget_ms=budget_ms, max_regions=max_regions):
                pass
            return runtime._finish(list(accepted), reason, started, budget_ms)

        def _primary_views_gray(self, data, width, height, stride, *,
                                deadline, budget_ms, max_regions):
            """Borrow pixels only while the caller drives complete CNN views."""
            accepted, priorities = [], []
            if budget_ms == 1 or perf_counter() >= deadline:
                yield (), "deadline", True
                return
            if torch.get_num_threads() != 1 or torch.get_num_interop_threads() != 1:
                raise RuntimeError("CNN CPU experiment requires unchanged single-thread torch settings")
            windows, visited = [None], set()
            reason, truncated = "complete", False
            for window in windows:
                prior_accepted = list(accepted)
                prior_priorities = list(priorities)
                predictor = self if window is None else self._fine_detector
                predicted = _predict_view(predictor, data, width, height, stride, window, deadline)
                if predicted is None:
                    reason = "deadline"
                    break
                proposals, mapping = predicted
                overflow = proposals.queue_truncated
                if type(overflow) is not bool:
                    raise ValueError("CNN decode queue_truncated must be a bool")
                truncated |= overflow
                quality = min(mapping[0], mapping[1])
                for proposal in proposals:
                    if perf_counter() >= deadline:
                        reason = "deadline"
                        break
                    candidate = runtime._proposal_region(proposal, mapping, width, height)
                    if candidate is None or candidate[2] < self._score_threshold:
                        continue
                    region, angle, score = candidate
                    priority = (int(window is not None), quality, score)
                    duplicates, dominated = [], False
                    for index, (other, other_angle) in enumerate(accepted):
                        if perf_counter() >= deadline:
                            reason = "deadline"
                            break
                        difference = abs(angle - other_angle)
                        if (min(difference, math.pi - difference) <= runtime._NMS_ANGLE
                                and runtime.polygon_iou(region.corners, other.corners) >= runtime._NMS_IOU):
                            if priorities[index] >= priority:
                                dominated = True
                                break
                            duplicates.append(index)
                    if reason == "deadline" or perf_counter() >= deadline:
                        reason = "deadline"
                        break
                    if dominated:
                        continue
                    if not duplicates and len(accepted) == max_regions:
                        reason = "region_limit"
                        break
                    # A genuinely finer view wins only over its oriented-IoU
                    # duplicates. Never merge bodies merely sharing an AABB.
                    for index in reversed(duplicates):
                        del accepted[index]
                        del priorities[index]
                    accepted.append((region, angle))
                    priorities.append(priority)
                del proposals, predicted
                if reason in ("deadline", "region_limit"):
                    if reason == "deadline":
                        accepted, priorities = prior_accepted, prior_priorities
                    break
                if window is None:
                    for region, _ in accepted:
                        if len(windows) > 4:
                            break
                        crop = _context_window(region, width, height, 1.8)
                        if crop is not None and crop not in visited:
                            visited.add(crop)
                            windows.append(crop)
                if window != windows[-1]:
                    yield tuple(accepted), "work_limit" if truncated else "complete", False
            if perf_counter() >= deadline:
                reason = "deadline"
            elif reason not in ("deadline", "region_limit"):
                reason = "work_limit" if truncated else "complete"
            yield tuple(accepted), reason, True

        def _recovery_view_gray(self, data, width, height, stride, index,
                                deadline, max_regions):
            """One fixed unseeded fine view; no payload/identity inputs."""
            x, y, side = _RECOVERY_WINDOWS[index // 4]
            quarter_turns = index % 4
            window = (x*width, y*height, (x+side)*width, (y+side)*height)
            return self._recovery_window_gray(
                data, width, height, stride, window, quarter_turns, deadline, max_regions)

        def _square_recovery_view_gray(self, data, width, height, stride, context,
                                       quarter_turns, deadline, max_regions):
            """Refine one pixel-space context, never lending its guessed height."""
            left, top, right, bottom = context
            side = min(float(width), float(height), max(right-left, bottom-top))
            left = max(0., min(float(width)-side, (left+right-side)*.5))
            top = max(0., min(float(height)-side, (top+bottom-side)*.5))
            return self._recovery_window_gray(
                data, width, height, stride, (left, top, left+side, top+side),
                quarter_turns, deadline, max_regions)

        def _recovery_window_gray(self, data, width, height, stride, window,
                                   quarter_turns, deadline, max_regions):
            """Run one fine view, reject invalid mapped geometry, suppress angle/IoU duplicates and return independent regions plus completion/deadline/limit reason."""
            predicted = _predict_view(
                self._fine_detector, data, width, height, stride, window, deadline,
                quarter_turns=quarter_turns)
            if predicted is None:
                return (), "deadline"
            proposals, mapping = predicted
            accepted = []
            reason = "work_limit" if proposals.queue_truncated else "complete"
            for proposal in proposals:
                if perf_counter() >= deadline:
                    return tuple(region for region, _ in accepted), "deadline"
                candidate = runtime._proposal_region(proposal, mapping, width, height)
                if candidate is None or candidate[2] < self._score_threshold:
                    continue
                region, angle, _ = candidate
                if any(min(abs(angle-other_angle), math.pi-abs(angle-other_angle))
                       <= runtime._NMS_ANGLE and
                       runtime.polygon_iou(region.corners, other.corners) >= runtime._NMS_IOU
                       for other, other_angle in accepted):
                    continue
                if len(accepted) == max_regions:
                    reason = "region_limit"
                    break
                accepted.append((region, angle))
            return tuple(region for region, _ in accepted), reason


        def _recovery_view_count(self):
            """Return the fixed number of recovery windows times their four quarter-turn orientations."""
            return 4*len(_RECOVERY_WINDOWS)

    metadata = dict(metadata)
    path = Path(__file__).resolve()
    metadata["target"] = f"{__name__}:Detector"
    metadata["source_files"] = {**metadata["source_files"],
                                str(path): hashlib.sha256(path.read_bytes()).hexdigest()}
    for source, checksum in fine_metadata["source_files"].items():
        if source in metadata["source_files"] and metadata["source_files"][source] != checksum:
            raise ValueError("conflicting coarse/fine source provenance")
        metadata["source_files"][source] = checksum
    metadata["immutable_configuration"] = {
        **metadata["immutable_configuration"], "refinement_views": 4,
        "crop_context_scale": 1.8, "crop_sampling_longest_side": _TILE_SIDE,
        "crop_sampling": "stretch",
        "minimum_remaining_view_ms_with_timeout": _MIN_VIEW_TIME_SECONDS * 1000,
        "crop_seed_policy": "neural-order coarse regions; specialized model context even without a resolution gain",
        "duplicate_priority": "specialist view, finer source sampling, then neural score",
        "clock_policy": "optional one entry deadline for every view and owned return; unlimited when omitted; no public sub-call or hidden warmup",
        "unseeded_recovery_windows": _RECOVERY_WINDOWS,
        "recovery_quarter_turns": (0, 1, 2, 3),
        "recovery_policy": "private independent unread-body full-scan views; primary EAN_13 successes retain original admission; geometry-only remains primary coarse plus seeded fine",
        "pixel_square_recovery_contexts": 1,
        "pixel_square_recovery_max_views": 4,
        "pixel_square_recovery_quarter_turns": (0, 1, 2, 3),
        "pixel_square_recovery_policy": "after all40 original private views, refine only first original-pixel stripe context; square side=min(image short-side, context maximum extent); center then shift whole square inside image; four turns; no context-height fallback; primary EAN_13 admission unchanged",
        "pixel_square_recovery_cap_rationale": "bounded eight-miss pixel-only diagnostic: first square repairs both observed gains; seven further contexts add none",
    }
    metadata["immutable_configuration"].update(
        refinement_model=fine_metadata["immutable_configuration"],
        combined_numerical_state_bytes=numerical,
        combined_serialized_checkpoint_bytes=serialized)
    return Detector, metadata
