// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

/**
 * Immutable results, execution snapshots and format-specific barcode evidence.
 *
 * <p>Results survive reuse and close. Array getters return defensive copies; lists are independent
 * immutable snapshots. Builders retain caller arguments until build, then validate and snapshot
 * mutable inputs exactly once. Builder/input reuse never changes earlier values.
 *
 * <p>{@link de.firehead.barry.output.Barcode#getSymbology()} returns the shared enum, not a display
 * name. One nonnull {@link de.firehead.barry.output.BarcodeDetails} identifies evidence:
 * {@link de.firehead.barry.output.LinearDetails}, {@link de.firehead.barry.output.QRDetails},
 * {@link de.firehead.barry.output.DataMatrixDetails},
 * {@link de.firehead.barry.output.Pdf417Details},
 * {@link de.firehead.barry.output.AztecDetails},
 * {@link de.firehead.barry.output.MaxiCodeDetails},
 * {@link de.firehead.barry.output.DataBarDetails}, {@link de.firehead.barry.output.DotCodeDetails},
 * {@link de.firehead.barry.output.HanXinDetails},
 * {@link de.firehead.barry.output.EanUpcDetails} or {@link de.firehead.barry.output.ItfDetails}.
 * All QR encodings report {@link de.firehead.barry.symbologies.Symbology#QR_CODE} with a required subtype.
 * Full, Compact and Micro report {@link de.firehead.barry.symbologies.Symbology#PDF417} with their observed
 * variant. DataBar preserves ambiguous layout labels regardless of the enabled subtype switches.
 * Linear, DataBar, EAN/UPC and ITF details carry physical scanline evidence. EAN/UPC text preserves
 * the primary and exact attached digits; ITF text preserves every digit, including leading zeros.
 * Unavailable text is absent, distinct from present empty text. Data Matrix, PDF, Aztec, MaxiCode,
 * DotCode and Han Xin preserve exact bytes, as do DataBar's additional transmissions.
 * The Han Xin interoperability profile retains ordered controls without interpreting
 * unsupported message modes. QR text re-encoding cannot recover original byte segments.
 * Append parts are not reassembled.
 *
 * <p>Scanner geometry uses input-image x-right/y-down pixel coordinates. Unclipped fitted corners
 * are canonical clockwise quadrilaterals; bounds are clipped floor/ceiling extents with exclusive
 * right/bottom edges. Caller-built Barcode geometry is deliberately not validated. Shared
 * {@link de.firehead.barry.Region} checks eight finite coordinates at construction; strict
 * supplied-decode convexity/area checks happen at decoding.
 *
 * <p>Elapsed milliseconds include validation, monitor waiting, conversion and result copying.
 * Localization milliseconds measure the union of active native localization intervals, not worker
 * sums or elapsed time, and are zero for supplied regions. Native finalization samples the original
 * clock after list copying and supplies a present stop reason. Caller-built results may omit a
 * stop reason; their completion and timing facts remain uninterpreted. Configured-pass
 * completion is not a recall claim.
 *
 * <pre>{@code
 * import de.firehead.barry.symbologies.EanUpcSubtype;
 * import de.firehead.barry.symbologies.Symbology;
 * import de.firehead.barry.output.Barcode;
 * import de.firehead.barry.output.EanUpcDetails;
 * import java.util.Optional;
 *
 * final EanUpcDetails details = EanUpcDetails.builder(EanUpcSubtype.EAN_13, 2, 3)
 *         .supplement("05").build();
 * final Barcode barcode = Barcode.builder(Symbology.EAN_UPC, details)
 *         .text("400638133393105")
 *         .bounds(0, 0, 10, 4)
 *         .corners(new double[] {0, 0, 10, 0, 10, 4, 0, 4})
 *         .build();
 * final EanUpcDetails evidence = (EanUpcDetails) barcode.getDetails();
 * final Optional<String> supplement = evidence.getSupplement();
 * }</pre>
 */
package de.firehead.barry.output;
