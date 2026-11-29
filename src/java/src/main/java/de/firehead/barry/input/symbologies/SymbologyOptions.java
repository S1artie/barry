// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input.symbologies;

import de.firehead.barry.symbologies.Symbology;
import java.util.Objects;

/** Options for one enabled barcode family. Selections accept only Barry's option classes. */
public interface SymbologyOptions {
    /**
     * Creates the concrete default options for one enabled family.
     *
     * <p>For example, enable the discovered families but change the EAN/UPC supplement
     * policy. Keep any preferences for disabled families in the application, not in the
     * submitted selection:
     *
     * <pre>{@code
     * final EnumMap<Symbology, SymbologyOptions> enabled = new EnumMap<>(Symbology.class);
     * for (final Symbology family : scanner.getSupportedSymbologies()) {
     *     enabled.put(family, SymbologyOptions.defaultsFor(family));
     * }
     * if (enabled.containsKey(Symbology.EAN_UPC)) {
     *     enabled.put(Symbology.EAN_UPC, EanUpcOptions.builder()
     *             .supplement(EanUpcOptions.SupplementPolicy.READ_IF_FOUND).build());
     * }
     * final ScanOptions options = ScanOptions.builder().symbologies(
     *         enabled.values().toArray(new SymbologyOptions[enabled.size()])).build();
     * }</pre>
     *
     * <p>The operation builder's varargs setter validates and snapshots immediately.
     * Passing no entries explicitly selects no work; omitting the setter selects all
     * supported families with defaults. The separate
     * {@link de.firehead.barry.input.SymbologySelection.Builder selection builder} snapshots
     * its varargs at the setter, but retains a supplied set until {@code build()}; in both
     * cases it validates the entries on build.
     *
     * @param family the enabled family
     * @return immutable defaults of the corresponding family-specific option class
     * @throws NullPointerException if the family is null
     */
    static SymbologyOptions defaultsFor(final Symbology family) {
        switch (Objects.requireNonNull(family, "family")) {
            case CODE_128: return Code128Options.defaults();
            case CODE_39: return Code39Options.defaults();
            case CODE_93: return Code93Options.defaults();
            case QR_CODE: return QrOptions.defaults();
            case DATA_MATRIX: return DataMatrixOptions.defaults();
            case PDF417: return Pdf417Options.defaults();
            case AZTEC: return AztecOptions.defaults();
            case MAXICODE: return MaxiCodeOptions.defaults();
            case GS1_DATABAR: return DataBarOptions.defaults();
            case DOTCODE: return DotCodeOptions.defaults();
            case HAN_XIN: return HanXinOptions.defaults();
            case EAN_UPC: return EanUpcOptions.defaults();
            case ITF: return ItfOptions.defaults();
            default: throw new AssertionError(family);
        }
    }

    /**
     * Returns the family enabled by these options.
     * @return the barcode family
     */
    Symbology getSymbology();
}
