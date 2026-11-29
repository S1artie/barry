// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input;

import java.util.Objects;
import java.util.OptionalInt;

/**
 * Immutable caller-inclusive participant allocation.
 *
 * <p>Automatic allocation selects {@code min(2, available CPUs)}. Positive counts are honored
 * without silent reduction, but do not promise a speedup. Native owner initialization rejects
 * requests exceeding available logical CPUs.
 */
public final class ExecutionOptions {
    private final OptionalInt maxParticipants;

    /**
     * Creates automatic allocation settings.
     * @return a new immutable value
     */
    public static ExecutionOptions defaults() { return builder().build(); }

    private ExecutionOptions(final OptionalInt maxParticipants) {
        Objects.requireNonNull(maxParticipants, "maxParticipants");
        if (maxParticipants.isPresent() && maxParticipants.getAsInt() <= 0)
            throw new IllegalArgumentException("maxParticipants must be positive when present");
        this.maxParticipants = maxParticipants;
    }

    /**
     * Returns the requested caller-inclusive allocation.
     *
     * @return the optional positive participant count
     */
    public OptionalInt getMaxParticipants() { return maxParticipants; }

    /**
     * Creates a reusable builder defaulting to automatic allocation.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /** Mutable, call-confined participant allocation settings. */
    public static final class Builder {
        private OptionalInt maxParticipants = OptionalInt.empty();

        private Builder() { }

        /**
         * Sets the requested allocation.
         * @param maxParticipants positive participant count, or empty for automatic allocation
         * @return this builder
         */
        public Builder maxParticipants(final OptionalInt maxParticipants) {
            this.maxParticipants = maxParticipants;
            return this;
        }

        /**
         * Sets a present caller-inclusive participant count.
         * @param maxParticipants present value
         * @return this builder
         */
        public Builder maxParticipants(final int maxParticipants) {
            return maxParticipants(OptionalInt.of(maxParticipants));
        }

        /**
         * Validates the allocation and creates an immutable value.
         * @return a new allocation value
         * @throws NullPointerException if the wrapper is null
         * @throws IllegalArgumentException if a present count is not positive
         */
        public ExecutionOptions build() { return new ExecutionOptions(maxParticipants); }
    }
}
