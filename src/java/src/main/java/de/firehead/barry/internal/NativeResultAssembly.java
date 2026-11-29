// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.internal;

import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.LocalizationResult;
import java.util.Objects;
import java.util.Optional;
import java.util.OptionalLong;
import java.util.function.Function;

/**
 * Java-only, defining-classloader-local access to package-private output construction.
 *
 * <p>Each sink is call-confined. Initialization must precede native owner creation and operation
 * budgets. Registration never initializes another class while holding its monitor. Constructing
 * output builders or initializing this bridge does not load a native library or open an owner.
 */
public abstract class NativeResultAssembly implements NativeBridge.ResultSink {
    private static volatile Optional<Function<SelectionWords, NativeResultAssembly>> factory =
            Optional.empty();

    /** Creates package-private output assembly state through the registered implementation. */
    protected NativeResultAssembly() { }

    /**
     * Initializes output construction in this defining classloader, without native loading.
     *
     * @throws IllegalStateException if output initialization fails or registration is absent
     */
    public static void initialize() {
        if (!factory.isPresent()) {
            try {
                Class.forName(DecodingResult.class.getName(), true,
                        DecodingResult.class.getClassLoader());
            } catch (final ClassNotFoundException | LinkageError | SecurityException failure) {
                throw new IllegalStateException("native result assembly unavailable", failure);
            }
            if (!factory.isPresent())
                throw new IllegalStateException("native result assembly unavailable");
        }
    }

    /**
     * Creates a fresh synchronous, call-confined callback sink.
     *
     * @param selection exact validated selection for the call
     * @return a fresh sink, never an empty-output fallback
     * @throws NullPointerException if the selection is null
     * @throws IllegalStateException if output initialization is unavailable
     */
    public static NativeResultAssembly create(final SelectionWords selection) {
        initialize();
        return factory.get().apply(Objects.requireNonNull(selection, "selection"));
    }

    /**
     * Registers the output implementation once in this defining classloader.
     *
     * @param supplier nonnull factory; invoked only outside the registration monitor
     * @throws NullPointerException if supplier is null
     * @throws IllegalStateException if a factory was already registered
     */
    public static void registerFactory(
            final Function<SelectionWords, NativeResultAssembly> supplier) {
        Objects.requireNonNull(supplier, "factory");
        synchronized (NativeResultAssembly.class) {
            if (factory.isPresent())
                throw new IllegalStateException("native result assembly already registered");
            factory = Optional.of(supplier);
        }
    }

    /**
     * Publishes immutable decoded output, copying lists before the final original-clock sample.
     *
     * @param started original public-entry {@link System#nanoTime()} timestamp
     * @param budgetMs original positive budget in milliseconds, or empty for unlimited
     * @return independent immutable decoding result
     * @throws IllegalStateException if native callbacks did not finish or mixed output kinds
     */
    public abstract DecodingResult decoding(final long started, final OptionalLong budgetMs);

    /**
     * Publishes immutable localized output, copying lists before the final original-clock sample.
     *
     * @param started original public-entry {@link System#nanoTime()} timestamp
     * @param budgetMs original positive budget in milliseconds, or empty for unlimited
     * @return independent immutable localization result
     * @throws IllegalStateException if native callbacks did not finish or mixed output kinds
     */
    public abstract LocalizationResult localization(final long started, final OptionalLong budgetMs);
}
