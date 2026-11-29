// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input;

import de.firehead.barry.input.symbologies.SymbologyOptions;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalLong;

/**
 * Immutable supplied-region decoding settings.
 * <p>The original public-entry budget includes validation, owner-monitor wait, conversion and
 * result finalization. Scheduling may finish after the requested duration. A valid
 * one-millisecond call returns empty deadline output without searching; expired budgets and empty
 * format sets still validate input and supplied regions.
 * <p>Absent selection uses all families and subtypes, ignores retail supplements and imposes
 * no ITF length restrictions.
 */
public final class DecodeOptions {
    private final OptionalLong budgetMs;
    private final Optional<SymbologySelection> symbologies;

    /**
     * Creates unlimited settings with all formats.
     * @return a new immutable value
     */
    public static DecodeOptions defaults() { return builder().build(); }

    private DecodeOptions(final OptionalLong budgetMs,
            final Optional<SymbologySelection> symbologies) {
        this.budgetMs = OptionSupport.budget(budgetMs);
        this.symbologies = Objects.requireNonNull(symbologies, "symbologies");
    }

    /**
     * Returns the public-call budget in milliseconds.
     * @return positive milliseconds, or empty for unlimited
     */
    public OptionalLong getBudgetMs() { return budgetMs; }

    /**
     * Returns the immutable family and subtype selection.
     * @return explicit selection, or empty for defaults
     */
    public Optional<SymbologySelection> getSymbologies() { return symbologies; }

    /**
     * Creates a reusable builder defaulting to unlimited budget and all formats.
     * <p>Setters retain arguments; build validates the resulting settings. Reusing this
     * builder cannot change earlier values.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /**
     * Mutable, call-confined construction state. Validation occurs in
     * {@link #build()}.
     */
    public static final class Builder {
        private OptionalLong budgetMs = OptionalLong.empty();
        private Optional<SymbologySelection> symbologies = Optional.empty();

        private Builder() {
        }

        /**
         * Stores the public-call budget; validation occurs on build.
         * @param budgetMs positive milliseconds, or empty for unlimited
         * @return this builder
         */
        public Builder budgetMs(final OptionalLong budgetMs) {
            this.budgetMs = budgetMs;
            return this;
        }

        /**
         * Sets a present public-call budget in milliseconds.
         * @param budgetMs present value
         * @return this builder
         */
        public Builder budgetMs(final long budgetMs) {
            return budgetMs(OptionalLong.of(budgetMs));
        }

        /**
         * Stores the requested formats; validation occurs on build.
         * @param symbologies explicit family and subtype choices, or empty for defaults
         * @return this builder
         */
        public Builder symbologies(final Optional<SymbologySelection> symbologies) {
            this.symbologies = symbologies;
            return this;
        }

        /**
         * Sets a present family selection.
         * @param symbologies nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder symbologies(final SymbologySelection symbologies) {
            return symbologies(Optional.of(symbologies));
        }

        /**
         * Immediately snapshots the exact enabled options.
         * @param values family options; no entries explicitly disables all families
         * @return this builder
         * @throws NullPointerException if the array is null
         * @throws IllegalArgumentException if entries are invalid or conflict
         */
        public Builder symbologies(final SymbologyOptions... values) {
            return symbologies(SymbologySelection.builder().symbologies(values).build());
        }

        /**
         * Validates properties and creates a new immutable snapshot.
         * @return a new independent immutable value
         * @throws NullPointerException if an option wrapper is null
         * @throws IllegalArgumentException if property values are inconsistent
         */
        public DecodeOptions build() {
            return new DecodeOptions(budgetMs, symbologies);
        }
    }
}
