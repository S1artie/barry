// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;

/** Immutable explicit physical subtype selection. An empty set selects no subtypes.
 * @param <S> physical subtype enum
 */
public final class SubtypeSelection<S extends Enum<S>> {
    private final Set<S> subtypes;
    private final Class<?> declaringClass;

    @SuppressWarnings("unchecked")
    private SubtypeSelection(final Set<S> requested) {
        final Set<S> copy = new LinkedHashSet<>();
        Class<?> type = null;
        for (final Object entry : Objects.requireNonNull(requested, "subtypes")) {
            if (!(entry instanceof Enum<?>))
                throw new IllegalArgumentException("invalid subtype enum entry");
            final Enum<?> value = (Enum<?>) entry;
            if (type != null && value.getDeclaringClass() != type)
                throw new IllegalArgumentException("mixed subtype enum entries");
            type = value.getDeclaringClass();
            copy.add((S) value);
        }
        subtypes = Collections.unmodifiableSet(copy);
        declaringClass = type;
    }

    static <S extends Enum<S>> Optional<SubtypeSelection<S>> checked(final Class<S> type,
            final Optional<SubtypeSelection<S>> requested) {
        Objects.requireNonNull(requested, "subtypes");
        if (requested.isPresent()) {
            final SubtypeSelection<S> selection = requested.get();
            if (selection.declaringClass != null && selection.declaringClass != type)
                throw new IllegalArgumentException("expected subtype enum " + type.getSimpleName());
        }
        return requested;
    }

    /**
     * Returns the exact immutable subtype set.
     * @return enabled subtypes, possibly empty
     */
    public Set<S> getSubtypes() { return subtypes; }

    /**
     * Creates an explicit empty subtype selection.
     * @param <S> physical subtype enum
     * @return a new immutable empty selection
     */
    public static <S extends Enum<S>> SubtypeSelection<S> defaults() {
        return SubtypeSelection.<S>builder().build();
    }

    /**
     * Creates a reusable builder initially selecting no subtypes.
     * @param <S> physical subtype enum
     * @return a new builder
     */
    public static <S extends Enum<S>> Builder<S> builder() { return new Builder<>(); }

    /**
     * Mutable, call-confined construction state.
     * @param <S> physical subtype enum
     */
    public static final class Builder<S extends Enum<S>> {
        private Set<S> subtypes = Collections.emptySet();

        private Builder() { }

        /**
         * Sets the subtypes; the set is copied on build.
         * @param subtypes nonnull subtype set
         * @return this builder
         */
        public Builder<S> subtypes(final Set<S> subtypes) {
            this.subtypes = subtypes;
            return this;
        }

        /**
         * Validates and snapshots the selection.
         * @return a new immutable selection
         * @throws NullPointerException if the set is null
         * @throws IllegalArgumentException if entries are null or of different enum types
         */
        public SubtypeSelection<S> build() { return new SubtypeSelection<>(subtypes); }
    }
}
