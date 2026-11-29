// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

/**
 * Immutable caller/helper execution facts, not a promise that every initialized helper ran.
 * Process-wide helpers are shared among owners, not limited to participantLimit minus one. Queries
 * retain the latest operation metrics.
 */
public final class ExecutionInfo {
    private final int availableCpus;
    private final int participantLimit;
    private final int poolHelpers;
    private final int participantsUsed;
    private final int peakParticipants;

    /**
     * Creates a validated execution snapshot.
     * @param availableCpus the observed available logical CPU count, at least one
     * @param participantLimit the owner caller-inclusive allocation, 1..availableCpus
     * @param poolHelpers the initialized process-wide helper capacity, 0..availableCpus-1
     * @param participantsUsed the distinct participants used by this call, 0..participantLimit
     * @param peakParticipants the peak simultaneously active count, 0..participantsUsed
     * @throws IllegalArgumentException if counts violate their bounds or ordering
     */
    private ExecutionInfo(final int availableCpus, final int participantLimit, final int poolHelpers, final int participantsUsed, final int peakParticipants) {
        if (availableCpus < 1 || participantLimit < 1 || participantLimit > availableCpus
                || poolHelpers < 0 || poolHelpers >= availableCpus || participantsUsed < 0
                || participantsUsed > participantLimit || peakParticipants < 0
                || peakParticipants > participantsUsed)
            throw new IllegalArgumentException("invalid execution facts");
        this.availableCpus = availableCpus;
        this.participantLimit = participantLimit;
        this.poolHelpers = poolHelpers;
        this.participantsUsed = participantsUsed;
        this.peakParticipants = peakParticipants;
    }

    /**
     * Returns the observed available logical CPU count, at least one.
     * @return the observed available logical CPU count, at least one
     */
    public int getAvailableCpus() { return availableCpus; }

    /**
     * Returns the owner caller-inclusive allocation, 1..availableCpus.
     * @return the owner caller-inclusive allocation, 1..availableCpus
     */
    public int getParticipantLimit() { return participantLimit; }

    /**
     * Returns the initialized process-wide helper capacity, 0..availableCpus-1.
     * @return the initialized process-wide helper capacity, 0..availableCpus-1
     */
    public int getPoolHelpers() { return poolHelpers; }

    /**
     * Returns the distinct participants used by this call, 0..participantLimit.
     * @return the distinct participants used by this call, 0..participantLimit
     */
    public int getParticipantsUsed() { return participantsUsed; }

    /**
     * Returns the peak simultaneously active count, 0..participantsUsed.
     * @return the peak simultaneously active count, 0..participantsUsed
     */
    public int getPeakParticipants() { return peakParticipants; }

    /**
     * Creates a reusable builder with the required seeds. Helper and latest-operation participant
     * counts default to zero.
     * <p>Setters retain arguments; build validates and snapshots mutable inputs. Reusing this
     * builder cannot change earlier values.
     * @param availableCpus the observed available logical CPU count, at least one
     * @param participantLimit the owner caller-inclusive allocation, 1..availableCpus
     * @return a new builder
     */
    public static Builder builder(final int availableCpus, final int participantLimit) { return new Builder(availableCpus, participantLimit); }

    /**
     * Mutable, call-confined construction state. Validation and defensive snapshots occur in
     * {@link #build()}.
     */
    public static final class Builder {
        static ExecutionInfo fromNative(final int availableCpus, final int participantLimit,
                final int poolHelpers, final int participantsUsed, final int peakParticipants) {
            return new ExecutionInfo(availableCpus, participantLimit, poolHelpers,
                    participantsUsed, peakParticipants);
        }


        private int availableCpus;
        private int participantLimit;
        private int poolHelpers = 0;
        private int participantsUsed = 0;
        private int peakParticipants = 0;

        private Builder(final int availableCpus, final int participantLimit) {
            this.availableCpus = availableCpus;
            this.participantLimit = participantLimit;
        }

        /**
         * Stores the observed available logical CPU count, at least one; validation occurs on
         * build.
         * @param availableCpus the observed available logical CPU count, at least one
         * @return this builder
         */
        public Builder availableCpus(final int availableCpus) { this.availableCpus = availableCpus; return this; }

        /**
         * Stores the owner caller-inclusive allocation, 1..availableCpus; validation occurs on
         * build.
         * @param participantLimit the owner caller-inclusive allocation, 1..availableCpus
         * @return this builder
         */
        public Builder participantLimit(final int participantLimit) { this.participantLimit = participantLimit; return this; }

        /**
         * Stores the initialized process-wide helper capacity, 0..availableCpus-1; validation
         * occurs on build.
         * @param poolHelpers the initialized process-wide helper capacity, 0..availableCpus-1
         * @return this builder
         */
        public Builder poolHelpers(final int poolHelpers) { this.poolHelpers = poolHelpers; return this; }

        /**
         * Stores the distinct participants used by this call, 0..participantLimit; validation
         * occurs on build.
         * @param participantsUsed the distinct participants used by this call, 0..participantLimit
         * @return this builder
         */
        public Builder participantsUsed(final int participantsUsed) { this.participantsUsed = participantsUsed; return this; }

        /**
         * Stores the peak simultaneously active count, 0..participantsUsed; validation occurs on
         * build.
         * @param peakParticipants the peak simultaneously active count, 0..participantsUsed
         * @return this builder
         */
        public Builder peakParticipants(final int peakParticipants) { this.peakParticipants = peakParticipants; return this; }

        /**
         * Validates properties and creates a new immutable snapshot.
         * @return a new independent immutable value
         * @throws IllegalArgumentException if property values are inconsistent
         */
        public ExecutionInfo build() {
            return new ExecutionInfo(availableCpus, participantLimit, poolHelpers, participantsUsed, peakParticipants);
        }
    }
}
