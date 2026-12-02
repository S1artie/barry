// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.Region;
import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.internal.NativeResultAssembly;
import java.util.ArrayList;
import java.util.Optional;
import java.util.OptionalLong;

/**
 * Call-confined JNI12 assembly with synchronous copied arrays and exactly one finish callback.
 *
 * <p>Publication snapshots lists before the final original-entry clock sample. Malformed packets
 * fail the owning native call rather than publishing empty or partially converted output.
 */
final class NativeOutput extends NativeResultAssembly {
    private final SelectionWords selection;
    private final ArrayList<Barcode> barcodes = new ArrayList<Barcode>();
    private final ArrayList<Region> regions = new ArrayList<Region>();
    private Optional<Finished> finished = Optional.empty();

    private static final class Finished {
        private final boolean complete;
        private final LocalizationStop stop;
        private final double localizationMs;
        private final ExecutionInfo execution;

        private Finished(final boolean complete, final LocalizationStop stop,
                final double localizationMs, final ExecutionInfo execution) {
            this.complete = complete;
            this.stop = stop;
            this.localizationMs = localizationMs;
            this.execution = execution;
        }
    }

    /** Creates call-confined assembly state for the validated request. */
    NativeOutput(final SelectionWords selection) { this.selection = selection; }

    /** Rejects callbacks after the one finish callback. */
    private void requireBuilding() {
        if (finished.isPresent()) throw new IllegalStateException("native result already finalized");
    }

    /** {@inheritDoc} */
    @Override
    public void barcode(final String text, final String symbology, final int left, final int top,
            final int right, final int bottom, final double[] corners, final int votes,
            final int scanlines, final double fitError, final int[] qr, final int[] dm,
            final byte[] payload, final int[] pdf, final String macroFileId,
            final int[] aztec, final byte[] sequenceId, final int[] maxicode,
            final String postalCode, final String countryCode, final String serviceClass,
            final int[] dataBar, final byte[] dataBarBytes, final int[] dotcode,
            final int[] hanXin,
            final int eanUpcSubtype, final int eanUpcSupplementLength, final int itfSubtype) {
        requireBuilding();
        try {
            barcodes.add(assembleBarcode(text, symbology, left, top, right, bottom,
                    corners, votes, scanlines, fitError, qr, dm, payload, pdf, macroFileId,
                    aztec, sequenceId, maxicode, postalCode, countryCode, serviceClass,
                    dataBar, dataBarBytes, dotcode, hanXin, eanUpcSubtype, eanUpcSupplementLength,
                    itfSubtype));
        } catch (final IllegalArgumentException | NullPointerException failure) {
            throw new IllegalStateException(failure.getMessage(), failure);
        }
    }

    private void validateSelection(final Symbology family, final BarcodeDetails evidence,
            final int textLength, final int supplementLength) {
        if (!SelectionWords.has(selection.enabledMask, family.getId())) throw invalidEvidence();
        if (family == Symbology.ITF) {
            final ItfDetails details = (ItfDetails) evidence;
            if (!SelectionWords.has(selection.itfSubtypes, details.getSubtype().getId())
                    || textLength < selection.itfMinLength
                    || (selection.itfMaxLength != -1 && textLength > selection.itfMaxLength))
                throw invalidEvidence();
        } else if (family == Symbology.EAN_UPC) {
            final EanUpcDetails details = (EanUpcDetails) evidence;
            final int policy = selection.supplementPolicy;
            if (!SelectionWords.has(selection.eanUpcSubtypes, details.getSubtype().getId())
                    || (policy == SupplementPolicy.IGNORE.getId() && supplementLength != 0)
                    || (policy == SupplementPolicy.REQUIRE_2.getId() && supplementLength != 2)
                    || (policy == SupplementPolicy.REQUIRE_5.getId() && supplementLength != 5)
                    || (policy == SupplementPolicy.REQUIRE_2_OR_5.getId() && supplementLength == 0))
                throw invalidEvidence();
        } else if (family == Symbology.QR_CODE) {
            if (!SelectionWords.has(selection.qrSubtypes, ((QRDetails) evidence).getSubtype().getId()))
                throw invalidEvidence();
        } else if (family == Symbology.PDF417) {
            if (!SelectionWords.has(selection.pdf417Subtypes,
                    ((Pdf417Details) evidence).getSubtype().getId()))
                throw invalidEvidence();
        } else if (family == Symbology.GS1_DATABAR) {
            final DataBarDetails details = (DataBarDetails) evidence;
            final DataBarDetails.Linkage linkage = details.getLinkage();
            if (!acceptsDataBar(selection.dataBarSubtypes, details.getLayout())
                    || (selection.dataBarReadLinkedComponent == 0
                            && (linkage == DataBarDetails.Linkage.CC_A
                                    || linkage == DataBarDetails.Linkage.CC_B)))
                throw invalidEvidence();
        }
    }

    private static boolean acceptsDataBar(final int requested,
            final DataBarDetails.Layout layout) {
        switch (layout) {
            case OMNIDIRECTIONAL_OR_TRUNCATED:
                return SelectionWords.has(requested, DataBarSubtype.OMNIDIRECTIONAL.getId())
                        || SelectionWords.has(requested, DataBarSubtype.TRUNCATED.getId());
            case STACKED_UNSPECIFIED:
                return SelectionWords.has(requested, DataBarSubtype.STACKED.getId())
                        || SelectionWords.has(requested, DataBarSubtype.STACKED_OMNIDIRECTIONAL.getId());
            case STACKED: return SelectionWords.has(requested, DataBarSubtype.STACKED.getId());
            case STACKED_OMNIDIRECTIONAL: return SelectionWords.has(requested, DataBarSubtype.STACKED_OMNIDIRECTIONAL.getId());
            case LIMITED: return SelectionWords.has(requested, DataBarSubtype.LIMITED.getId());
            case EXPANDED: return SelectionWords.has(requested, DataBarSubtype.EXPANDED.getId());
            case EXPANDED_STACKED: return SelectionWords.has(requested, DataBarSubtype.EXPANDED_STACKED.getId());
            default: return false;
        }
    }

    /**
     * Validates one synchronous native packet without publishing a partial barcode.
     * @param text native presentation
     * @param symbology canonical native format name
     * @param left inclusive left bound
     * @param top inclusive top bound
     * @param right exclusive right bound
     * @param bottom exclusive bottom bound
     * @param corners copied native corner coordinates
     * @param votes physical votes for linear or DataBar, one otherwise
     * @param scanlines tested primary samples for linear or DataBar, zero otherwise
     * @param fitError finite nonnegative recognition residual
     * @param qr QR header or empty array
     * @param dm Data Matrix header or empty array
     * @param payload exact copied bytes
     * @param pdf counted PDF packet or null
     * @param macroFileId Macro identity or null
     * @param aztec counted Aztec packet or null
     * @param sequenceId copied Aztec identifier (empty when absent), or null for other formats
     * @param maxicode counted MaxiCode packet or null
     * @param postalCode encoded postal code for MaxiCode modes 2/3, null otherwise
     * @param countryCode encoded country code for MaxiCode modes 2/3, null otherwise
     * @param serviceClass encoded service class for MaxiCode modes 2/3, null otherwise
     * @param dataBar counted DataBar header with additional transmission spans, or null
     * @param dataBarBytes packed DataBar extra packet bytes, or null
     * @param dotcode counted DotCode header with ECI pairs, or null
     * @param hanXin counted Han Xin header with ECI pairs, or null
     * @param eanUpcSubtype retail subtype ID, zero otherwise
     * @param eanUpcSupplementLength counted retail suffix digits, zero when absent
     * @param itfSubtype physical ITF subtype ID, zero otherwise
     * @return a validated immutable barcode independent of native scratch
     * @throws IllegalArgumentException if DTO metadata or evidence is invalid
     * @throws NullPointerException if required native arrays are null
     * @throws IllegalStateException if the native packet shape, text or format is invalid
     */
    private Barcode assembleBarcode(final String text, final String symbology,
            final int left, final int top, final int right, final int bottom,
            final double[] corners, final int votes, final int scanlines, final double fitError,
            final int[] qr, final int[] dm, final byte[] payload, final int[] pdf,
            final String macroFileId, final int[] aztec, final byte[] sequenceId,
            final int[] maxicode, final String postalCode, final String countryCode,
            final String serviceClass, final int[] dataBar, final byte[] dataBarBytes,
            final int[] dotcode, final int[] hanXin, final int eanUpcSubtype,
            final int eanUpcSupplementLength,
            final int itfSubtype) {
        final Symbology format;
        try {
            format = Symbology.valueOf(symbology);
        } catch (final IllegalArgumentException | NullPointerException failure) {
            throw new IllegalStateException("invalid native symbology", failure);
        }
        if (format != Symbology.MAXICODE && (maxicode != null || postalCode != null
                || countryCode != null || serviceClass != null)) {
            throw invalidEvidence();
        }
        if (format != Symbology.GS1_DATABAR && (dataBar != null || dataBarBytes != null))
            throw invalidEvidence();
        if (format != Symbology.DOTCODE && dotcode != null)
            throw invalidEvidence();
        if (format != Symbology.HAN_XIN && hanXin != null)
            throw invalidEvidence();
        if (format != Symbology.EAN_UPC && (eanUpcSubtype != 0 || eanUpcSupplementLength != 0))
            throw invalidEvidence();
        if (format != Symbology.ITF && itfSubtype != 0)
            throw invalidEvidence();
        if (format != Symbology.AZTEC && (aztec != null || sequenceId != null))
            throw invalidEvidence();
        if (pdf == null && macroFileId != null)
            throw new IllegalStateException("unexpected native PDF Macro metadata");
        if (pdf != null && format != Symbology.PDF417)
            throw invalidEvidence();
        if ((qr.length != 0 && format != Symbology.QR_CODE)
                || (dm.length != 0 && format != Symbology.DATA_MATRIX)) {
            throw invalidEvidence();
        }
        final BarcodeDetails details;
        switch (format) {
            case QR_CODE:
                requireNoPayload(payload);
                details = QRDetails.Builder.fromNative(qr);
                break;
            case DATA_MATRIX:
                details = DataMatrixDetails.Builder.fromNative(payload, dm);
                break;
            case PDF417:
                if (pdf == null) throw invalidEvidence();
                details = Pdf417Details.Builder.fromNative(payload, pdf, macroFileId);
                break;
            case AZTEC:
                if (aztec == null || sequenceId == null) throw invalidEvidence();
                details = AztecDetails.Builder.fromNative(payload, aztec, sequenceId);
                break;
            case MAXICODE:
                if (maxicode == null) throw invalidEvidence();
                details = MaxiCodeDetails.Builder.fromNative(payload, maxicode, postalCode, countryCode,
                        serviceClass);
                break;
            case GS1_DATABAR:
                if (dataBar == null || dataBarBytes == null) throw invalidEvidence();
                requireNoPayload(payload);
                details = DataBarDetails.Builder.fromNative(votes, scanlines, dataBar, dataBarBytes);
                break;
            case DOTCODE:
                if (dotcode == null) throw invalidEvidence();
                details = DotCodeDetails.Builder.fromNative(payload, dotcode);
                break;
            case HAN_XIN:
                if (hanXin == null) throw invalidEvidence();
                details = HanXinDetails.Builder.fromNative(payload, hanXin);
                break;
            case EAN_UPC:
                requireNoPayload(payload);
                details = EanUpcDetails.Builder.fromNative(eanUpcSubtype, eanUpcSupplementLength, text,
                        votes, scanlines);
                break;
            case ITF:
                requireNoPayload(payload);
                details = ItfDetails.Builder.fromNative(itfSubtype, votes, scanlines);
                break;
            default:
                requireNoPayload(payload);
                details = LinearDetails.Builder.fromNative(votes, scanlines);
        }
        if (!(details instanceof LinearDetails) && format != Symbology.GS1_DATABAR
                && format != Symbology.EAN_UPC && format != Symbology.ITF
                && (votes != 1 || scanlines != 0))
            throw invalidEvidence();
        final boolean textAvailable = details.isTextAvailable();
        if (text == null || (!textAvailable && !text.isEmpty())) {
            OutputSupport.validateText(text, format);
            throw invalidEvidence();
        }
        validateSelection(format, details, text.length(), eanUpcSupplementLength);
        return Barcode.Builder.fromNative(format, details, textAvailable ? Optional.of(text) : Optional.empty(),
                fitError, left, top, right, bottom, corners);
    }

    private static void requireNoPayload(final byte[] payload) {
        if (payload.length != 0)
            throw new IllegalStateException("unexpected native binary payload");
    }

    private static IllegalArgumentException invalidEvidence() {
        return new IllegalArgumentException("invalid barcode evidence");
    }

    /** {@inheritDoc} */
    @Override
    public void region(final int left, final int top, final int right, final int bottom,
            final double[] corners) {
        requireBuilding();
        try {
            regions.add(new Region(left, top, right, bottom, corners));
        } catch (final IllegalArgumentException | NullPointerException failure) {
            throw new IllegalStateException(failure.getMessage(), failure);
        }
    }

    /** {@inheritDoc} */
    @Override
    public void finish(final boolean complete, final int stop, final double localizationMs,
            final int availableCpus, final int participantLimit, final int poolHelpers,
            final int participantsUsed, final int peakParticipants) {
        requireBuilding();
        try {
            final LocalizationStop reason = LocalizationStop.fromId(stop);
            final ExecutionInfo execution = ExecutionInfo.Builder.fromNative(availableCpus, participantLimit,
                    poolHelpers, participantsUsed, peakParticipants);
            finished = Optional.of(new Finished(complete, reason, localizationMs, execution));
        } catch (final IllegalArgumentException | NullPointerException failure) {
            throw new IllegalStateException(failure.getMessage(), failure);
        }
    }

    /** {@inheritDoc} */
    @Override
    public DecodingResult decoding(final long started, final OptionalLong budgetMs) {
        if (!finished.isPresent() || !regions.isEmpty())
            throw new IllegalStateException("invalid native decoding result");
        final Finished facts = finished.get();
        return DecodingResult.Builder.fromNative(started, barcodes, facts.complete, facts.stop,
                facts.localizationMs, budgetMs, facts.execution);
    }

    /** {@inheritDoc} */
    @Override
    public LocalizationResult localization(final long started, final OptionalLong budgetMs) {
        if (!finished.isPresent() || !barcodes.isEmpty())
            throw new IllegalStateException("invalid native localization result");
        final Finished facts = finished.get();
        return LocalizationResult.Builder.fromNative(started, regions, facts.complete, facts.stop, budgetMs,
                facts.execution);
    }
}
