# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Ordinary QR/PDF physical coverage; image ordinals and phase seeds do not move."""
from __future__ import annotations

from functools import lru_cache

PRODUCER = 17
WEIGHTS = {
    "QR_CODE": (("MODEL_1", 15), ("MODEL_2", 70), ("MICRO_QR", 15)),
    "PDF417": (("STANDARD", 70), ("MICROPDF417", 30)),
}


@lru_cache(maxsize=8)
def schedule(symbology: str, count: int) -> tuple[tuple[str, int], ...]:
    """Return (physical subtype, local ordinal) in original image order."""
    strata = WEIGHTS[symbology]
    scaled = [count * weight for _, weight in strata]
    quotas = [value // 100 for value in scaled]
    remainder_order = sorted(range(len(strata)), key=lambda i: (-(scaled[i] % 100), i))
    for i in remainder_order[:count - sum(quotas)]:
        quotas[i] += 1

    assignments = [0] * count
    assigned = [0] * len(strata)
    k = 0
    for slot in range(10):
        for ordinal in range(slot, count, 10):
            i = max((i for i, quota in enumerate(quotas) if assigned[i] < quota),
                    key=lambda i: (k + 1) * quotas[i] - count * assigned[i])
            assignments[ordinal] = i
            assigned[i] += 1
            k += 1

    ranks = [0] * len(strata)
    result = []
    for i in assignments:
        result.append((strata[i][0], ranks[i]))
        ranks[i] += 1
    return tuple(result)
