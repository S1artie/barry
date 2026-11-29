// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

/**
 * Format evidence containing the exact decoded message bytes, independent of text availability.
 * Data Matrix, PDF417, Aztec, MaxiCode, DotCode and Han Xin provide this evidence. MaxiCode carrier
 * fields remain separate. QR text does not recover the original segment bytes, and DataBar
 * additional packets are separate transmissions, not a single message payload.
 */
public interface ExactPayloadDetails extends BarcodeDetails {
    /**
     * Returns the counted message bytes without text conversion or a terminator.
     *
     * @return a nonnull defensive copy, possibly empty
     */
    byte[] getPayloadBytes();
}
