// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input;

import java.util.Objects;
import java.util.OptionalLong;

/** Shared budget validation. */
final class OptionSupport {
    private OptionSupport() { }

    /** Validates a caller timeout without changing its presence or value. */
    static OptionalLong budget(final OptionalLong budgetMs) {
        Objects.requireNonNull(budgetMs, "budgetMs");
        if (budgetMs.isPresent() && budgetMs.getAsLong() <= 0)
            throw new IllegalArgumentException("budgetMs must be positive when present");
        return budgetMs;
    }
}
