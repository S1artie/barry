// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.Symbology;
import java.util.Objects;
import java.util.Optional;

/**
 * An immutable decoded barcode in the input image's x-right/y-down pixel coordinates.
 * <p>Scanner corners are finite, strictly convex and clockwise, starting at the topmost then
 * leftmost vertex. They are not clipped. Scanner bounds are floor/ceiling corner extents clipped
 * to the image, with exclusive right/bottom edges. Caller-built values do not validate coordinate
 * count, finiteness, winding or bounds.
 * <p>Text is Unicode presentation, possibly containing NUL/control characters, not a raw-byte
 * transport. Data Matrix, PDF, Aztec, MaxiCode, DotCode and Han Xin retain exact payload bytes.
 * DataBar text is required scanner data of at most 512 ASCII bytes including any group separators;
 * additional transmissions retain their exact bytes in {@link DataBarDetails}. Unmarked QR byte
 * runs prefer valid UTF-8, otherwise Latin-1; re-encoding QR text cannot recover original segments.
 * <p>Linear text is nonempty and at most 256 UTF-8 bytes. Code 128 accepts U+0000..U+00FF; Code 39
 * accepts 1..64 characters from {@code 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%}; Code 93
 * accepts 1..120 ASCII characters. ITF text is exact ASCII digits, including leading zeros.
 * Its length and check digit must agree with the physical {@link ItfDetails} subtype.
 * EAN/UPC text is the fixed-width primary (13/8/12/8 digits by subtype) followed by the exact
 * optional two or five digits, with no separator. Matrix and PDF text must be well-formed Unicode
 * of at most 8192 UTF-8 bytes (7370 for DotCode, 13056 for Han Xin).
 */
public final class Barcode {
    private final Symbology symbology;
    private final BarcodeDetails details;
    private final Optional<String> text;
    private final double fitError;
    private final int left;
    private final int top;
    private final int right;
    private final int bottom;
    private final double[] corners;

    /**
     * Validates text and exact enum/details pairing, then snapshots caller corners.
     * @param symbology nonnull canonical format identity
     * @param details nonnull matching concrete evidence
     * @param text Unicode presentation, empty when unavailable
     * @param fitError finite nonnegative dimensionless residual
     * @param left descriptive inclusive left pixel edge
     * @param top descriptive inclusive top pixel edge
     * @param right descriptive exclusive right pixel edge
     * @param bottom descriptive exclusive bottom pixel edge
     * @param corners nonnull caller geometry, copied without geometry validation
     * @throws IllegalArgumentException if evidence, pairing, retail or ITF text, or fit error
     *     is invalid
     * @throws IllegalStateException if other format-specific text limits are violated
     * @throws NullPointerException if the text wrapper or corners are null
     */
    private Barcode(final Symbology symbology, final BarcodeDetails details, final Optional<String> text,
            final double fitError, final int left, final int top, final int right,
            final int bottom, final double[] corners) {
        this(symbology, details, text, false, fitError, left, top, right, bottom, corners);
    }

    private Barcode(final Symbology symbology, final BarcodeDetails details,
            final Optional<String> suppliedText, final boolean useDefaultText,
            final double fitError, final int left, final int top, final int right,
            final int bottom, final double[] corners) {
        if (symbology == null || details == null) throw invalidEvidence();
        final boolean matching;
        switch (symbology) {
            case QR_CODE:
                matching = details instanceof QRDetails;
                break;
            case DATA_MATRIX:
                matching = details instanceof DataMatrixDetails;
                break;
            case PDF417:
                matching = details instanceof Pdf417Details;
                break;
            case AZTEC:
                matching = details instanceof AztecDetails;
                break;
            case MAXICODE:
                matching = details instanceof MaxiCodeDetails;
                break;
            case GS1_DATABAR:
                matching = details instanceof DataBarDetails;
                break;
            case DOTCODE:
                matching = details instanceof DotCodeDetails;
                break;
            case HAN_XIN:
                matching = details instanceof HanXinDetails;
                break;
            case EAN_UPC:
                matching = details instanceof EanUpcDetails;
                break;
            case ITF:
                matching = details instanceof ItfDetails;
                break;
            default:
                matching = details instanceof LinearDetails;
        }
        if (!matching) throw invalidEvidence();
        final boolean textAvailable = details.isTextAvailable();
        final Optional<String> text = useDefaultText
                ? (textAvailable && symbology != Symbology.GS1_DATABAR
                        && symbology != Symbology.DOTCODE && symbology != Symbology.EAN_UPC
                        && symbology != Symbology.ITF
                        ? Optional.of("") : Optional.empty())
                : Objects.requireNonNull(suppliedText);
        if (text.isPresent() && symbology != Symbology.EAN_UPC && symbology != Symbology.ITF)
            OutputSupport.validateText(text.get(), symbology);
        if (textAvailable != text.isPresent() || !Double.isFinite(fitError) || fitError < 0)
            throw invalidEvidence();
        if (symbology == Symbology.GS1_DATABAR)
            ((DataBarDetails) details).validateText(text.get());
        if (symbology == Symbology.DOTCODE)
            ((DotCodeDetails) details).validateText(text);
        if (symbology == Symbology.EAN_UPC)
            ((EanUpcDetails) details).validateText(text.get());
        if (symbology == Symbology.ITF)
            OutputSupport.validateItfText(text.get(), ((ItfDetails) details).getSubtype());
        this.symbology = symbology;
        this.details = details;
        this.text = text;
        this.fitError = fitError;
        this.left = left;
        this.top = top;
        this.right = right;
        this.bottom = bottom;
        this.corners = corners.clone();
    }

    private static IllegalArgumentException invalidEvidence() {
        return new IllegalArgumentException("invalid barcode evidence");
    }

    /**
     * Returns the nonnull canonical enum identity.
     * @return the nonnull canonical enum identity
     */
    public Symbology getSymbology() { return symbology; }

    /**
     * Returns the nonnull matching immutable format evidence.
     * @return the nonnull matching immutable format evidence
     */
    public BarcodeDetails getDetails() { return details; }

    /**
     * Returns the Unicode presentation, distinguishing available empty text from unavailable text.
     * @return the available text (possibly an empty string), or an empty optional
     */
    public Optional<String> getText() { return text; }

    /**
     * Returns the finite nonnegative dimensionless recognition residual, not calibrated
     * confidence.
     * @return the finite nonnegative dimensionless recognition residual, not calibrated confidence
     */
    public double getFitError() { return fitError; }

    /**
     * Returns the inclusive left outer pixel edge.
     * @return the inclusive left outer pixel edge
     */
    public int getLeft() { return left; }

    /**
     * Returns the inclusive top outer pixel edge.
     * @return the inclusive top outer pixel edge
     */
    public int getTop() { return top; }

    /**
     * Returns the exclusive right outer pixel edge.
     * @return the exclusive right outer pixel edge
     */
    public int getRight() { return right; }

    /**
     * Returns the exclusive bottom outer pixel edge.
     * @return the exclusive bottom outer pixel edge
     */
    public int getBottom() { return bottom; }

    /**
     * Returns the caller corner coordinates; scanner output has eight canonical finite
     * coordinates; defensively copied without extra geometry validation.
     * @return the caller corner coordinates; scanner output has eight canonical finite
     *     coordinates; defensively copied without extra geometry validation
     */
    public double[] getCorners() { return corners.clone(); }

    /**
     * Creates a builder with fixed format and details. Omitted text defaults to an empty string
     * when the details mark text available, otherwise to an empty optional. DataBar, DotCode,
     * EAN/UPC and ITF are exceptions: available scanner text must be supplied explicitly. Fit error
     * and bounds default to zero; corners must be supplied.
     * <p>Setters retain arguments. Each build validates and snapshots corners once; builder reuse
     * or later array changes cannot mutate earlier results. Supply corners before building; a
     * missing/null array retains historical null-error behavior. The fixed enum/details pair is
     * validated on build.
     * @param symbology canonical format identity
     * @param details matching immutable format evidence
     * @return a new reusable builder
     */
    public static Builder builder(final Symbology symbology, final BarcodeDetails details) {
        return new Builder(symbology, details);
    }

    /** Mutable construction state with a fixed enum/details pair and build-time validation. */
    public static final class Builder {
        static Barcode fromNative(final Symbology symbology, final BarcodeDetails details,
                final Optional<String> text, final double fitError, final int left,
                final int top, final int right, final int bottom, final double[] corners) {
            return new Barcode(symbology, details, text, fitError, left, top, right, bottom,
                    corners);
        }


        private final Symbology symbology;
        private final BarcodeDetails details;
        private Optional<String> text = Optional.empty();
        private boolean textSpecified;
        private double fitError;
        private int left;
        private int top;
        private int right;
        private int bottom;
        private Optional<double[]> corners = Optional.empty();

        private Builder(final Symbology symbology, final BarcodeDetails details) {
            this.symbology = symbology;
            this.details = details;
        }

        /**
         * Stores the Unicode presentation. Its presence must agree with the details on build.
         * @param text nonnull optional text, present even for an available empty string
         * @return this builder
         */
        public Builder text(final Optional<String> text) {
            this.text = text;
            this.textSpecified = true;
            return this;
        }

        /**
         * Sets a present text.
         * @param text nonnull present value
         * @return this builder
         * @throws NullPointerException if the value is null
         */
        public Builder text(final String text) {
            return text(Optional.of(text));
        }

        /**
         * Stores the finite nonnegative dimensionless recognition residual, not calibrated
         * confidence; validation occurs on build.
         * @param fitError the finite nonnegative dimensionless recognition residual, not
         *     calibrated confidence
         * @return this builder
         */
        public Builder fitError(final double fitError) { this.fitError = fitError; return this; }

        /**
         * Stores the caller corner coordinates; scanner output has eight canonical finite
         * coordinates; validation occurs on build.
         * @param corners the caller corner coordinates; scanner output has eight canonical finite
         *     coordinates
         * @return this builder
         */
        public Builder corners(final double[] corners) {
            this.corners = Optional.ofNullable(corners);
            return this;
        }

        /**
         * Stores descriptive outer pixel-edge bounds without geometry validation.
         * @param left inclusive left edge
         * @param top inclusive top edge
         * @param right exclusive right edge
         * @param bottom exclusive bottom edge
         * @return this builder
         */
        public Builder bounds(final int left, final int top, final int right, final int bottom) {
            this.left = left;
            this.top = top;
            this.right = right;
            this.bottom = bottom;
            return this;
        }

        /**
         * Validates text/evidence and copies corners into a new immutable value.
         * @return a new independent immutable barcode
         * @throws IllegalArgumentException if format/details, text availability, EAN/UPC or ITF
         *     text, or fit error is invalid
         * @throws IllegalStateException if other format-specific text limits are violated
         * @throws NullPointerException if the text wrapper is null or corners are missing
         */
        public Barcode build() {
            return new Barcode(symbology, details, text, !textSpecified, fitError, left, top,
                    right, bottom, corners.orElseThrow(NullPointerException::new));
        }
    }
}
