// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.internal.NativeResultAssembly;
import java.util.Collections;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalLong;

/**
 * Immutable decoded result snapshots surviving later calls and owner closure.
 *
 * <p>Caller builders retain supplied completion and timing facts without reinterpretation or
 * additional validation. Native finalization copies the result list before sampling the original
 * public-entry clock, forcing deadline completion when its budget is consumed.
 *
 * <p>Localization time is neither time from public entry nor summed worker time. Validation,
 * monitor waiting and decoding are not localization time.
 */
public final class DecodingResult {
    static {
        NativeResultAssembly.registerFactory(NativeOutput::new);
    }

    private final List<Barcode> barcodes;
    private final boolean complete;
    private final Optional<LocalizationStop> stopReason;
    private final double elapsedMs;
    private final double localizationMs;
    private final ExecutionInfo execution;

    /**
     * Snapshots caller results without reinterpreting completion or timing facts.
     * @param barcodes nonnull list with nonnull immutable elements
     * @param complete supplied completion fact
     * @param stopReason optional supplied stop reason, independent of completion
     * @param elapsedMs supplied elapsed milliseconds
     * @param localizationMs supplied active-localization milliseconds
     * @param execution nonnull immutable execution snapshot
     * @throws NullPointerException if the list, an element, stop reason wrapper or execution is null
     */
    private DecodingResult(final List<Barcode> barcodes, final boolean complete,
            final Optional<LocalizationStop> stopReason, final double elapsedMs,
            final double localizationMs, final ExecutionInfo execution) {
        this.barcodes = OutputSupport.immutableCopy(barcodes);
        this.complete = complete;
        this.stopReason = Objects.requireNonNull(stopReason);
        this.elapsedMs = elapsedMs;
        this.localizationMs = localizationMs;
        this.execution = Objects.requireNonNull(execution);
    }

    /**
     * Snapshots native results before sampling the original public-entry clock.
     * @param started original monotonic entry timestamp
     * @param barcodes nonnull native result list
     * @param complete native completion fact
     * @param stopReason nonnull native stop reason
     * @param localizationMs union of active native localization intervals, in milliseconds
     * @param budgetMs original budget in milliseconds, empty when unlimited
     * @param execution nonnull execution snapshot
     * @throws NullPointerException if a required argument or list element is null
     */
    private DecodingResult(final long started, final List<Barcode> barcodes, final boolean complete,
            final LocalizationStop stopReason, final double localizationMs,
            final OptionalLong budgetMs, final ExecutionInfo execution) {
        this.barcodes = OutputSupport.immutableCopy(barcodes);
        this.localizationMs = localizationMs;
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
    public List<Barcode> getBarcodes() { return barcodes; }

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
     * Returns the milliseconds in the union of active native localization intervals, zero for
     * supplied regions.
     * @return the milliseconds in the union of active native localization intervals, zero for
     *     supplied regions
     */
    public double getLocalizationMs() { return localizationMs; }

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
        static DecodingResult fromNative(final long started, final List<Barcode> barcodes,
                final boolean complete, final LocalizationStop stopReason,
                final double localizationMs, final OptionalLong budgetMs,
                final ExecutionInfo execution) {
            return new DecodingResult(started, barcodes, complete, stopReason, localizationMs,
                    budgetMs, execution);
        }


        private List<Barcode> barcodes = Collections.<Barcode>emptyList();
        private boolean complete;
        private Optional<LocalizationStop> stopReason;
        private double elapsedMs = 0;
        private double localizationMs = 0;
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
         * @param barcodes the nonnull result list with nonnull immutable elements
         * @return this builder
         */
        public Builder barcodes(final List<Barcode> barcodes) { this.barcodes = barcodes; return this; }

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
         * Stores the milliseconds in the union of active native localization intervals, zero for
         * supplied regions; validation occurs on build.
         * @param localizationMs the milliseconds in the union of active native localization
         *     intervals, zero for supplied regions
         * @return this builder
         */
        public Builder localizationMs(final double localizationMs) { this.localizationMs = localizationMs; return this; }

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
        public DecodingResult build() {
            return new DecodingResult(barcodes, complete, stopReason, elapsedMs, localizationMs, execution);
        }
    }
}
