# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Optional metadata-provider records; no report discovery or workspace access.

``BarryWindow(..., report_provider=provider)`` accepts a callable taking
``(images_root: Path, native_path: Path)`` and returning ``CatalogStatus``. The
window invokes it only on its replaceable LatestIo metadata worker, never on the
UI thread or native owner. Providers must do metadata-only work: opening an
image or refreshing outcomes must not scan it, acquire SDKs, or run campaigns.

A provider owns its explicit evidence/source roots and authentication policy.
Return a fresh empty status when evidence is missing, stale or ineligible; never
merge an old snapshot into a new one. Unexpected exceptions are delivered by the
worker as unavailability. Requests/results carry window generations, so changing
source, refreshing, entering camera mode or closing discards stale deliveries.
Without a provider the public window offers All browsing only and does not look
for a parent workspace. Status records contain presentation data, not authority
to open or execute report-supplied paths.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

NO_CURRENT_REPORT = "No current full-test report — All images remain available."


@dataclass(frozen=True)
class FullRunResults:
    """One authenticated full-run snapshot, independent of later refreshes.

    ``report_path`` identifies the provider's report for display; ``finished_utc``
    is its completion text. ``images_root`` is the canonical direct-image folder.
    ``outcomes`` maps canonical image paths to exact success booleans; callers
    must not mutate this snapshot's mapping after delivering it.
    """
    report_path: Path
    finished_utc: str
    images_root: Path
    outcomes: dict[Path, bool]

    @property
    def successful_count(self) -> int:
        """Number of successful unique images in the provider's snapshot."""
        return sum(self.outcomes.values())

    @property
    def failed_count(self) -> int:
        """Number of unsuccessful unique images, including recorded errors."""
        return len(self.outcomes) - self.successful_count

    def outcome_for(self, path: Path) -> bool | None:
        """Return the direct image's outcome, or None if absent/unresolvable.

        Resolve only the explicitly supplied image path; neighboring folders
        cannot inherit outcomes merely because they share a filename.
        """
        try:
            resolved = Path(path).resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            return None
        if resolved.parent != self.images_root:
            return None
        return self.outcomes.get(resolved)


@dataclass(frozen=True)
class CatalogStatus:
    """Provider delivery: a current snapshot or an empty status with a reason.

    ``reason`` is optional diagnostic text, not a replacement for the stable
    no-current-report message. An absent snapshot always disables both subsets.
    """
    snapshot: FullRunResults | None = None
    reason: str | None = None

    @property
    def message(self) -> str:
        """Stable availability message suitable for presentation."""
        return ("Current full-test report loaded." if self.snapshot is not None
                else NO_CURRENT_REPORT)

    @property
    def subsets_available(self) -> bool:
        """Whether Successful/Failed browsing may use this delivery."""
        return self.snapshot is not None
