// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

/** Immutable format-specific evidence accompanying a decoded barcode. */
public interface BarcodeDetails {
    /**
     * Reports whether a supported Unicode presentation is available.
     *
     * <p>Available empty text differs from unavailable text. {@link ExactPayloadDetails}
     * provides counted message bytes independently of text. DataBar additional packets
     * remain separate; QR text does not recover segment bytes.
     *
     * @return true for available text, including valid empty text
     */
    boolean isTextAvailable();
}
