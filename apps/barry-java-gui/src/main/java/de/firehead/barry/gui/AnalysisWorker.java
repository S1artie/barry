// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.Scanner;
import de.firehead.barry.input.SymbologySelection;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalLong;
import java.util.concurrent.Executor;

/**
 * Serial native-owner loop with one active call and at most the newest pending
 * request. All owner creation, operations and release occur on its dedicated
 * non-daemon thread; listeners run through the supplied delivery executor.
 * Generations are checked at delivery time, not just when work finishes, so a
 * queued callback cannot revive cancelled results. Active JNI is never interrupted.
 */
final class AnalysisWorker {
    /** Explicit operations; localization never implies payload decoding. */
    enum Operation {
        /** Localizes and decodes selected image content. */
        DETECT,
        /** Returns fitted geometry without decoding payloads. */
        FIND_REGIONS
    }
    /** Native resource confined to the owner thread; replaceable for scheduling tests. */
    interface Owner extends AutoCloseable {
        /**
         * Runs combined detection on a tightly packed normalized frame.
         *
         * @param frame grayscale input snapshot
         * @param budget millisecond deadline, or empty for unlimited
         * @param cap maximum localization regions
         * @param selection immutable enabled-family settings, or empty for defaults
         * @return independent decoding snapshot
         */
        DecodingResult detect(final ImageNormalizer.Frame frame, final OptionalLong budget,
                final int cap, final Optional<SymbologySelection> selection);
        /**
         * Runs geometry-only localization in normalized image coordinates.
         *
         * @param frame grayscale input snapshot
         * @param budget millisecond deadline, or empty for unlimited
         * @param cap maximum localization regions
         * @param selection immutable enabled-family settings, or empty for defaults
         * @return independent localization snapshot
         */
        LocalizationResult localize(final ImageNormalizer.Frame frame, final OptionalLong budget,
                final int cap, final Optional<SymbologySelection> selection);
        /** Releases the native resource after the final active call has drained. */
        void close();
    }
    /** Lazily creates the owner on its eventual operation thread. */
    interface Factory {
        /**
         * Opens the resource lazily on the native-owner thread.
         *
         * @return owner used for every subsequent operation and final release
         */
        Owner open();
    }
    /** Delivery callbacks; operation replies are filtered by current generation. */
    interface Listener {
        /**
         * Receives the current successful operation.
         *
         * @param request immutable submitted inputs
         * @param outcome independent result snapshot and elapsed call time
         */
        void completed(final Request request, final Outcome outcome);
        /**
         * Receives a current initialization or operation failure.
         *
         * @param request failed operation inputs
         * @param failure original failure
         */
        void failed(final Request request, final Throwable failure);
        /**
         * Receives terminal closure even when no owner was ever initialized.
         *
         * @param failure release failure, or empty after successful release
         */
        void closed(final Optional<Throwable> failure);
    }
    /** Input snapshot whose generation also identifies its delivery validity. */
    static final class Request {
        final long generation;
        final ImageNormalizer.Frame frame;
        final Operation operation;
        final OptionalLong budget;
        final int cap;
        final Optional<SymbologySelection> selection;
        /**
         * Captures immutable queued inputs and their delivery generation.
         *
         * @param generation delivery generation identifying this request
         * @param frame normalized grayscale input
         * @param operation explicit decoding or geometry-only operation
         * @param budget millisecond deadline, or empty for unlimited
         * @param cap maximum localization regions
         * @param selection immutable enabled-family settings, or empty for defaults
         */
        private Request(final long generation, final ImageNormalizer.Frame frame,
                final Operation operation, final OptionalLong budget, final int cap,
                final Optional<SymbologySelection> selection) {
            this.generation = generation; this.frame = frame; this.operation = operation;
            this.budget = budget; this.cap = cap;
            this.selection = selection;
        }
    }
    /** Exactly one result kind plus call time, excluding lazy initialization. */
    static final class Outcome {
        final Optional<DecodingResult> decoding;
        final Optional<LocalizationResult> localization;
        final double outerMs;
        /**
         * Captures one result kind and elapsed worker-call time.
         *
         * @param decoding independent decoding snapshot, or empty for localization
         * @param localization independent localization snapshot, or empty for decoding
         * @param outerMs worker-call elapsed milliseconds, excluding lazy initialization
         */
        private Outcome(final Optional<DecodingResult> decoding,
                final Optional<LocalizationResult> localization, final double outerMs) {
            this.decoding = decoding; this.localization = localization; this.outerMs = outerMs;
        }

        static Outcome decoding(final DecodingResult result, final double outerMs) {
            return new Outcome(Optional.of(result), Optional.empty(), outerMs);
        }

        static Outcome localization(final LocalizationResult result, final double outerMs) {
            return new Outcome(Optional.empty(), Optional.of(result), outerMs);
        }
    }
    private final Executor delivery;
    private final Listener listener;
    private final Factory factory;
    private long generation;
    private Optional<Request> pending = Optional.empty();
    private boolean closing;

    /**
     * Starts the idle owner thread with the supplied delivery and resource factory.
     *
     * @param delivery callback executor
     * @param listener generation-filtered callback recipient
     */
    AnalysisWorker(final Executor delivery, final Listener listener) {
        this(delivery, listener, () -> {
            final Scanner scanner = new Scanner();
            return new Owner() {
                /** {@inheritDoc} */
                public DecodingResult detect(final ImageNormalizer.Frame f, final OptionalLong b,
                        final int c, final Optional<SymbologySelection> selection) {
                    return scanner.scanGray(f.pixels, f.width, f.height, f.width,
                            ScanOptions.builder().budgetMs(b).maxRegions(c).symbologies(selection).build());
                }
                /** {@inheritDoc} */
                public LocalizationResult localize(final ImageNormalizer.Frame f,
                        final OptionalLong b, final int c,
                        final Optional<SymbologySelection> selection) {
                    return scanner.findRegionsGray(f.pixels, f.width, f.height, f.width,
                            LocalizationOptions.builder().budgetMs(b).maxRegions(c).symbologies(selection).build());
                }
                /** {@inheritDoc} */
                public void close() { scanner.close(); }
            };
        });
    }
    /**
     * Starts the idle owner thread with the supplied delivery and resource factory.
     *
     * @param delivery callback executor
     * @param listener generation-filtered callback recipient
     * @param factory owner-thread resource factory
     */
    AnalysisWorker(final Executor delivery, final Listener listener, final Factory factory) {
        this.delivery = delivery; this.listener = listener; this.factory = factory;
        // Non-daemon: disposing a window must not terminate a live JNI call before drain/close.
        new Thread(this::run, "barry-native-owner").start();
    }
    /**
     * Cancels pending work and invalidates active or already-queued replies.
     *
     * @return new delivery generation
     */
    synchronized long invalidate() {
        generation++;
        pending = Optional.empty();
        return generation;
    }
    /**
     * Replaces any pending request without interrupting the active native call.
     *
     * @param frame normalized grayscale input
     * @param operation explicit decoding or geometry-only operation
     * @param budget millisecond deadline, or empty for unlimited
     * @param cap maximum localization regions
     * @param selection immutable enabled-family settings, or empty for defaults
     * @throws IllegalArgumentException if budget or cap is outside the option bounds
     */
    synchronized void submit(final ImageNormalizer.Frame frame, final Operation operation,
            final OptionalLong budget, final int cap, final Optional<SymbologySelection> selection) {
        if (closing) return;
        // Validate before queuing; both operations have the same bounds.
        ScanOptions.builder().budgetMs(budget).maxRegions(cap).build();
        Objects.requireNonNull(selection);
        pending = Optional.of(new Request(++generation, frame, operation, budget, cap, selection));
        notifyAll();
    }
    /**
     * Rechecks validity on the delivery thread, closing the queued-reply race.
     *
     * @param request submitted input snapshot
     * @return whether this request may still update current UI state
     */
    synchronized boolean accepts(final Request request) {
        return !closing && request.generation == generation;
    }
    /** Requests nonblocking drain and owner-thread release; repeated calls are harmless. */
    synchronized void closeAsync() {
        if (closing) return;
        closing = true;
        invalidate();
        notifyAll();
    }
    // A bad request leaves an admitted owner reusable. Other native failures retire it.
    /** Drains serial requests and releases the reusable owner on its dedicated thread. */
    private void run() {
        Optional<Owner> owner = Optional.empty();
        Optional<Throwable> terminalFailure = Optional.empty();
        Optional<Throwable> closeFailure = Optional.empty();
        try {
            while (true) {
                final Request request;
                synchronized (this) {
                    while (!closing && !pending.isPresent()) {
                        try { wait(); } catch (final InterruptedException ignored) {
                            // Cancellation is generation invalidation, never thread interruption.
                        }
                    }
                    if (closing) break;
                    request = pending.get();
                    pending = Optional.empty();
                }
                if (terminalFailure.isPresent()) {
                    reportFailure(request, terminalFailure.get());
                    continue;
                }
                try {
                    if (!owner.isPresent()) {
                        owner = Optional.of(factory.open());
                    }
                    final Owner active = owner.get();
                    // Native initialization and image normalization are outside both operation clocks.
                    final long start = System.nanoTime();
                    final Outcome outcome;
                    if (request.operation == Operation.DETECT) {
                        final DecodingResult result = active.detect(request.frame, request.budget,
                            request.cap, request.selection);
                        outcome = Outcome.decoding(result, (System.nanoTime() - start) / 1_000_000.0);
                    } else {
                        final LocalizationResult result = active.localize(request.frame, request.budget,
                            request.cap, request.selection);
                        outcome = Outcome.localization(result, (System.nanoTime() - start) / 1_000_000.0);
                    }
                    delivery.execute(() -> {
                        if (accepts(request)) listener.completed(request, outcome);
                    });
                } catch (final RuntimeException | Error failure) {
                    if (!owner.isPresent() || !(failure instanceof IllegalArgumentException)) {
                        terminalFailure = Optional.of(failure);
                        if (owner.isPresent()) {
                            try { owner.get().close(); }
                            catch (final RuntimeException | Error closingError) {
                                closeFailure = Optional.of(closingError);
                            }
                            owner = Optional.empty();
                        }
                    }
                    reportFailure(request, failure);
                }
            }
        } finally {
            if (owner.isPresent()) {
                try { owner.get().close(); }
                catch (final RuntimeException | Error failure) { closeFailure = Optional.of(failure); }
            }
            final Optional<Throwable> failure = closeFailure;
            delivery.execute(() -> listener.closed(failure));
        }
    }

    private void reportFailure(final Request request, final Throwable failure) {
        delivery.execute(() -> {
            if (accepts(request)) listener.failed(request, failure);
        });
    }
}
