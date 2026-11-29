# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Qt-free desktop ownership and request identities."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import barry


@dataclass(frozen=True, slots=True)
class Frame:
    """Bind a source frame ID to its checked, immutable normalized pixels."""
    id: int
    gray: barry.GrayFrame


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated immutable operation options used as part of result identity.

    ``operation`` is detect or regions. ``budget_ms=None`` is unlimited;
    ``max_regions`` defaults to 32 and uses the core's validated limits.
    ``symbologies=None`` selects defaults. A selection snapshots enabled families
    and all nested subtype choices, retail supplement policy and ITF bounds.
    """
    operation: str = "detect"
    budget_ms: int | None = None
    max_regions: int = 32
    symbologies: barry.SymbologySelection | None = None

    def __post_init__(self):
        """Validate operation options before submission."""
        if self.operation not in ("detect", "regions"):
            raise ValueError("unknown operation")
        barry._decoding_options(self.budget_ms, self.max_regions)
        barry._validate_selection(self.symbologies)


@dataclass(frozen=True, slots=True)
class AnalysisKey:
    """Result authority: cancellation session, source generation, options and frame ID."""
    session: int
    generation: int
    settings: Settings
    frame_id: int


class DesktopState:
    """UI-thread-only ownership of browsing, preview and accepted analysis.

    ``source`` is the latest preview Frame; ``analyzed`` and ``result`` remain an
    inseparable accepted snapshot until invalidated. Both initially are None.
    ``references`` is incomplete display geometry, initially empty. ``path`` and
    ``identity`` bind file metadata, or are None without a file. ``session`` retires
    work; ``generation`` retires sources; ``last_frame=-1`` accepts the first frame.
    ``files`` and ``visible_files`` hold the full and filtered path inventories.
    """
    def __init__(self):
        """Initialize empty file browsing with default Settings and no analysis."""
        self.session = 0
        self.generation = 0
        self.settings = Settings()
        self.source = None
        self.analyzed = None
        self.result = None
        self.references = ()
        self.path = None
        self.identity = None
        self.last_frame = -1
        self.files = []
        self.visible_files = []

    def invalidate(self):
        """Retire analysis authority while preserving the current preview source."""
        self.session += 1
        self.analyzed = self.result = None
        self.last_frame = -1

    def clear_source(self):
        """Retire source/analysis and discard file identity and reference geometry."""
        self.generation += 1
        self.invalidate()
        self.source = self.path = self.identity = None
        self.references = ()

    def accept(self, key, frame, result):
        """Accept only matching, strictly newer frames; never attach results to previews."""
        if (key.session != self.session or key.generation != self.generation
                or key.settings != self.settings or key.frame_id != frame.id
                or frame.id <= self.last_frame):
            return False
        self.analyzed, self.result = frame, result
        self.last_frame = frame.id
        return True

    def filter_files(self, kind, snapshot):
        """Apply exact snapshot booleans; clear a source removed by the subset."""
        if kind == "All":
            self.visible_files = list(self.files)
        elif snapshot is None:
            self.visible_files = []
        else:
            wanted = kind == "Successful"
            self.visible_files = [p for p in self.files if snapshot.outcomes.get(p.resolve()) is wanted]
        if self.path is not None and self.path not in self.visible_files:
            self.clear_source()
        return self.visible_files

    def neighbor(self, offset):
        """Return a clamped neighbor path, or None for an empty visible inventory."""
        if not self.visible_files:
            return None
        try:
            index = self.visible_files.index(self.path)
        except ValueError:
            index = -1 if offset > 0 else len(self.visible_files)
        return self.visible_files[max(0, min(len(self.visible_files) - 1, index + offset))]


def sorted_images(paths):
    """Resolve, deduplicate and deterministically sort supported existing image files."""
    from .images import IMAGE_SUFFIXES
    return sorted({Path(p).resolve() for p in paths
                   if Path(p).is_file() and Path(p).suffix.lower().lstrip(".") in IMAGE_SUFFIXES},
                  key=lambda p: (p.name.casefold(), p.name))
