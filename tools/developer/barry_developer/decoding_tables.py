# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exact, lazily constructed tables for explicit developer-only asset export.

The cached bundle owns immutable byte-backed arrays, including side/screen
layouts. Importing this module does not import numerical or ML dependencies.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import erf, sqrt
from threading import Lock
from typing import Any

_L = ("0001101", "0011001", "0010011", "0111101", "0100011",
      "0110001", "0101111", "0111011", "0110111", "0001011")
_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
           "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")


def _render(bits, x, sigma, spread, before=0, after=0):
    """Dark ink, with positive spread expanding each black interval."""
    import numpy as np
    values = np.full(len(x), float(before), dtype=np.float64)
    previous = before
    for edge, bit in enumerate(tuple(bits) + (after,)):
        change = bit - previous
        if change:
            boundary = edge - spread * change
            z = (x - boundary) / (sigma * sqrt(2.0))
            values += change * np.fromiter((.5 + .5 * erf(float(v)) for v in z),
                                          dtype=np.float64, count=len(x))
        previous = bit
    return values


def _detrend(values, x):
    """Remove only a constant and linear illumination, not barcode structure."""
    centered = values - values.mean(axis=-1, keepdims=True)
    return centered - ((centered * x).sum(axis=-1, keepdims=True)
                       / float(x @ x)) * x


@dataclass(frozen=True, slots=True)
class GrayTables:
    """Read-only process-wide numerical tables; no per-decoder state.

    ``_models`` pairs Gaussian sigma and ink spread in module units; ``_phases``
    holds module shifts. ``_warps`` and ``_warp_penalty`` pair geometric search
    coefficients with their costs. ``_digit_x`` samples 28 positions over seven
    modules and ``_digit_axis`` centers that axis for illumination removal.
    ``_digits`` has model/family/phase/sample axes; ``_digit_norm`` contains
    squared norms and ``_unit_digits`` normalizes the last axis.
    ``_side_templates`` transposes the two twenty-pattern side families for
    matrix products. ``_screen_digits`` uses only zero-spread models and
    ``_screen_models`` records their count; screening is not final scoring.
    ``_phase_penalty`` adds phase costs. Each ``_guards`` entry carries sample
    coordinates, centered axis, detrended templates and squared norms.
    ``_parity`` encodes G-family flags by leading digit. ``_width_factors`` and
    ``_positions`` hold dimensionless search samples. All arrays are backed by
    immutable bytes; frozen fields alone would not prevent NumPy writes.
    """
    _models: Any
    _phases: Any
    _warps: Any
    _warp_penalty: Any
    _digit_x: Any
    _digit_axis: Any
    _digits: Any
    _digit_norm: Any
    _unit_digits: Any
    _side_templates: Any
    _screen_digits: Any
    _screen_models: Any
    _phase_penalty: Any
    _guards: Any
    _parity: Any
    _width_factors: Any
    _positions: Any


def _construct_gray_tables() -> GrayTables:
    """Build blur/spread/phase digit and guard templates in reference numerical order, then recursively freeze arrays on immutable bytes backing."""
    import numpy as np

    # Retain the reference constructor's operation and reduction order.
    class Builder:
        """Temporary mutable namespace used only while assembling the immutable table bundle."""
        pass

    self = Builder()
    self._models = tuple((sigma, spread)
                         for sigma in (.18, .40, .65, .90)
                         for spread in (-.30, 0., .30))
    self._phases = (-.50, -.25, 0., .25, .50)
    self._warps = np.asarray(
        [(a, b, 0.) for a in (-.70, 0., .70) for b in (-.70, 0., .70)]
        + [(0., 0., c) for c in (-.08, -.04, .04, .08)], dtype=np.float64)
    self._warp_penalty = (.004 * np.abs(self._warps[:, :2]).sum(axis=1)
                          + .05 * np.abs(self._warps[:, 2])).astype(np.float32)
    self._digit_x = (np.arange(28, dtype=np.float64) + .5) / 4.
    self._digit_axis = self._digit_x - 3.5
    families = []
    for family in range(4):
        patterns = []
        for pattern in _L:
            bits = tuple(int(c) for c in pattern)
            if family == 1:
                bits = tuple(1 - bit for bit in reversed(bits))
            elif family == 2:
                bits = tuple(1 - bit for bit in bits)
            elif family == 3:
                bits = tuple(reversed(bits))
            patterns.append(bits)
        families.extend(patterns)
    templates = np.empty((len(self._models), 40, len(self._phases), 28), dtype=np.float64)
    for model, (sigma, spread) in enumerate(self._models):
        for pattern, bits in enumerate(families):
            before = 1 if pattern < 20 else 0
            for phase, shift in enumerate(self._phases):
                templates[model, pattern, phase] = _render(
                    bits, self._digit_x - shift, sigma, spread,
                    before=before, after=1 - before)
    self._digits = _detrend(templates, self._digit_axis).astype(np.float32)
    self._digit_norm = (self._digits * self._digits).sum(axis=-1)
    self._unit_digits = self._digits / np.sqrt(self._digit_norm)[..., None]
    self._side_templates = (self._digits[:, :20].reshape(-1, 28).T.copy(),
                            self._digits[:, 20:].reshape(-1, 28).T.copy())
    # Screening orders envelopes only; final costs retain all spread models.
    self._screen_models = len(self._models[1::3])
    self._screen_digits = self._unit_digits[1::3].reshape(-1, 28).T.copy()
    self._phase_penalty = np.asarray((.010, .004, 0., .004, .010), dtype=np.float32)
    self._guards = []
    # Quiet-side support is deliberately three modules, not one white run.
    for start, count, bits in ((-3.75, 14, (1, 0, 1)),
                               (.25, 10, (0, 1, 0, 1, 0)),
                               (.25, 14, (1, 0, 1))):
        x = start + .5 * np.arange(count, dtype=np.float64)
        axis = x - x.mean()
        adjacent = int(len(bits) == 5)
        table = np.asarray([_render(bits, x, sigma, spread,
                                    before=adjacent, after=adjacent)
                            for sigma, spread in self._models])
        table = _detrend(table, axis)
        self._guards.append((x, axis, table, (table * table).sum(axis=1)))
    self._parity = np.asarray([[int(c == "G") for c in p]
                               for p in _PARITY], dtype=np.intp)
    self._width_factors = np.geomspace(.28 / 95., .94 / 67., 36)
    self._positions = np.linspace(.008, .992, 1024)

    def immutable(value):
        """Copy arrays to immutable byte-backed views and recursively replace sequence containers with tuples; scalar values pass through."""
        if isinstance(value, np.ndarray):
            # Bytes backing prevents callers from re-enabling write access.
            return np.frombuffer(value.tobytes(order="C"), dtype=value.dtype).reshape(value.shape)
        if isinstance(value, (tuple, list)):
            return tuple(immutable(item) for item in value)
        return value

    return GrayTables(immutable(self._models), immutable(self._phases), immutable(self._warps), immutable(self._warp_penalty), immutable(self._digit_x), immutable(self._digit_axis), immutable(self._digits), immutable(self._digit_norm), immutable(self._unit_digits), immutable(self._side_templates), immutable(self._screen_digits), immutable(self._screen_models), immutable(self._phase_penalty), immutable(self._guards), immutable(self._parity), immutable(self._width_factors), immutable(self._positions))


_tables: GrayTables | None = None
_tables_lock = Lock()


def get_gray_tables() -> GrayTables:
    """Return the single immutable bundle, constructing it outside API clocks."""
    global _tables
    with _tables_lock:
        if _tables is None:
            _tables = _construct_gray_tables()
        return _tables
