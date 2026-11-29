// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

/**
 * Synchronous lifecycle owners, native loading and optional platform image adapters.
 *
 * <p>{@link de.firehead.barry.Scanner} owns native scanning resources; close each owner after use.
 * Calls on an owner, including adapter conversion and draining close, are serialized. Borrowed
 * grayscale/image storage must remain valid and unchanged until the synchronous call returns.
 * Returned values own their data and survive subsequent operations and owner closure.
 *
 * <p>Caller options live in {@link de.firehead.barry.input}; results and format-specific evidence
 * live in {@link de.firehead.barry.output}. {@link de.firehead.barry.Region} stays in this package.
 * Family and physical subtype enums are shared input/output types in
 * {@link de.firehead.barry.symbologies}. Typed family settings live in
 * {@link de.firehead.barry.input.symbologies}. DataBar results describe the observed layout,
 * which can be ambiguous, rather than the requested subtype.
 * Implementation classes under {@code de.firehead.barry.internal} are not supported public API.
 *
 * <p>{@link de.firehead.barry.ScannerAWT} uses existing image coordinates. Android applications may
 * use {@link de.firehead.barry.ScannerAndroid} with their CameraX runtime dependency; desktop core
 * and AWT use do not require Android classes. Android scanning uses full raw frame coordinates and
 * never closes the caller's proxy. Platform adapters retain the one inherited native owner.
 *
 * <p>Explicit budgets include entry validation, monitor waiting, conversion,
 * native work and result finalization. An absent budget means unlimited; deadlines are not
 * hard real-time scheduling guarantees. Configured-pass completion is not an exhaustive-recall
 * guarantee.
 */
package de.firehead.barry;
