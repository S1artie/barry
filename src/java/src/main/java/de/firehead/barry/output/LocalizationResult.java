// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.Region;
import java.util.Collections;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalLong;

/**
 * Immutable barcode-body regions surviving later calls and owner closure, not proof of decodability.
 *
 * <p>Caller builders retain supplied completion and timing facts without reinterpretation or
 * additional validation. Native finalization copies the result list before sampling the original
 * public-entry clock, forcing deadline completion when its budget is consumed.
 */
public final class LocalizationResult {
    private final List<Region> regions;
    private final boolean complete;
    private final Optional<LocalizationStop> stopReason;
    private final double elapsedMs;
    private final ExecutionInfo execution;

    /**
     * Snapshots caller regions without reinterpreting completion or timing facts.
     * @param regions nonnull list with nonnull immutable elements
     * @param complete supplied completion fact
     * @param stopReason optional supplied stop reason, independent of completion
     * @param elapsedMs supplied elapsed milliseconds
     * @param execution nonnull immutable execution snapshot
     * @throws NullPointerException if the list, an element, stop reason wrapper or execution is null
     */
    private LocalizationResult(final List<Region> regions, final boolean complete,
            final Optional<LocalizationStop> stopReason, final double elapsedMs,
            final ExecutionInfo execution) {
        this.regions = OutputSupport.immutableCopy(regions);
        this.complete = complete;
        this.stopReason = Objects.requireNonNull(stopReason);
        this.elapsedMs = elapsedMs;
        this.execution = Objects.requireNonNull(execution);
    }

    /**
     * Snapshots native regions before sampling the original public-entry clock.
     * @param started original monotonic entry timestamp
     * @param regions nonnull native region list
     * @param complete native completion fact
     * @param stopReason nonnull native stop reason
     * @param budgetMs original budget in milliseconds, empty when unlimited
     * @param execution nonnull execution snapshot
     * @throws NullPointerException if a required argument or list element is null
     */
    private LocalizationResult(final long started, final List<Region> regions, final boolean complete,
            final LocalizationStop stopReason, final OptionalLong budgetMs,
            final ExecutionInfo execution) {
        this.regions = OutputSupport.immutableCopy(regions);
        this.execution = Objects.requireNonNull(execution);
        Objects.requireNonNull(stopReason);
        this.elapsedMs = (System.nanoTime() - started) / 1_000_000.0;
        final boolean expired = budgetMs.isPresent() && this.elapsedMs >= budgetMs.getAsLong();
        this.complete = complete && !expired;
        this.stopReason = Optional.of(expired ? LocalizationStop.DEADLINE : stopReason);
    }

    /**
     * Returns an immutable list snapshot with nonnull immutable elements.
     * @return the nonnull list snapshot, independent of caller lists and later calls
     */
    public List<Region> getRegions() { return regions; }

    /**
     * Returns whether configured passes finished; not an exhaustive-recall guarantee.
     * @return whether configured passes finished; not an exhaustive-recall guarantee
     */
    public boolean isComplete() { return complete; }

    /**
     * Returns the recorded stop reason, always present for native results.
     * @return the stop reason or an empty optional for an unspecified caller-built reason
     */
    public Optional<LocalizationStop> getStopReason() { return stopReason; }

    /**
     * Returns the elapsed public-call milliseconds, including validation, wait, conversion and
     * copying.
     * @return the elapsed public-call milliseconds, including validation, wait, conversion and
     *     copying
     */
    public double getElapsedMs() { return elapsedMs; }

    /**
     * Returns the nonnull immutable caller/helper participation snapshot.
     * @return the nonnull immutable caller/helper participation snapshot
     */
    public ExecutionInfo getExecution() { return execution; }

    /**
     * Creates a reusable builder with the required seeds. The result list is empty and millisecond
     * timings are zero by default.
     * <p>Setters retain arguments; build validates and snapshots mutable inputs. Reusing this
     * builder cannot change earlier values.
     * @param complete whether configured passes finished; not an exhaustive-recall guarantee
     * @param stopReason optional supplied stop reason, independent of completion
     * @param execution the nonnull immutable caller/helper participation snapshot
     * @return a new builder
     */
    public static Builder builder(final boolean complete,
            final Optional<LocalizationStop> stopReason, final ExecutionInfo execution) {
        return new Builder(complete, stopReason, execution);
    }

    /**
     * Creates a reusable builder with a present stop reason.
     * @param complete whether the configured operation completed
     * @param stopReason nonnull reason the operation stopped
     * @param execution required execution facts
     * @return a new builder
     * @throws NullPointerException if the stop reason is null
     */
    public static Builder builder(final boolean complete, final LocalizationStop stopReason,
            final ExecutionInfo execution) {
        return builder(complete, Optional.of(stopReason), execution);
    }

    /**
     * Mutable, call-confined construction state. Validation and defensive snapshots occur in
     * {@link #build()}.
     */
    public static final class Builder {
        static LocalizationResult fromNative(final long started, final List<Region> regions,
                final boolean complete, final LocalizationStop stopReason,
                final OptionalLong budgetMs, final ExecutionInfo execution) {
            return new LocalizationResult(started, regions, complete, stopReason, budgetMs,
                    execution);
        }


        private List<Region> regions = Collections.<Region>emptyList();
        private boolean complete;
        private Optional<LocalizationStop> stopReason;
        private double elapsedMs = 0;
        private ExecutionInfo execution;

        private Builder(final boolean complete, final Optional<LocalizationStop> stopReason,
                final ExecutionInfo execution) {
            this.complete = complete;
            this.stopReason = stopReason;
            this.execution = execution;
        }

        /**
         * Stores the nonnull result list with nonnull immutable elements; validation occurs on
         * build.
         * @param regions the nonnull result list with nonnull immutable elements
         * @return this builder
         */
        public Builder regions(final List<Region> regions) { this.regions = regions; return this; }

        /**
         * Stores whether configured passes finished; not an exhaustive-recall guarantee;
         * validation occurs on build.
         * @param complete whether configured passes finished; not an exhaustive-recall guarantee
         * @return this builder
         */
        public Builder complete(final boolean complete) { this.complete = complete; return this; }

        /**
         * Stores the supplied stop reason independently of completion; validation occurs on build.
         * @param stopReason nonnull optional reason, empty to leave it unspecified
         * @return this builder
         */
        public Builder stopReason(final Optional<LocalizationStop> stopReason) {
            this.stopReason = stopReason;
            return this;
        }

        /**
         * Sets a present stop reason.
         * @param stopReason nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder stopReason(final LocalizationStop stopReason) {
            return stopReason(Optional.of(stopReason));
        }

        /**
         * Stores the elapsed public-call milliseconds, including validation, wait, conversion and
         * copying; validation occurs on build.
         * @param elapsedMs the elapsed public-call milliseconds, including validation, wait,
         *     conversion and copying
         * @return this builder
         */
        public Builder elapsedMs(final double elapsedMs) { this.elapsedMs = elapsedMs; return this; }

        /**
         * Stores the nonnull immutable caller/helper participation snapshot; validation occurs on
         * build.
         * @param execution the nonnull immutable caller/helper participation snapshot
         * @return this builder
         */
        public Builder execution(final ExecutionInfo execution) { this.execution = execution; return this; }

        /**
         * Validates properties and creates a new immutable snapshot.
         * @return a new independent immutable value
         * @throws NullPointerException if the list, an element, stop reason wrapper or execution
         *     is null
         */
        public LocalizationResult build() {
            return new LocalizationResult(regions, complete, stopReason, elapsedMs, execution);
        }
    }
}
