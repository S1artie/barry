// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

/**
 * Immutable caller options for synchronous scanning, localization and supplied-region decoding.
 *
 * <p>Budgets are positive milliseconds when present; an empty wrapper means unlimited.
 * Scan/localization region limits are 1..128, defaulting to 32. An absent format selection uses
 * all actual native capabilities and subtypes, the Ignore supplement policy and no ITF length
 * restrictions. An explicit selection with no enabled families requests no search. An empty child
 * set excludes its family from the search even if the family is enabled. Both still validate input.
 * Sets are immutable defensive snapshots, never live views of caller storage.
 * Execution allocation is caller-inclusive; an absent limit selects
 * {@code min(2, available CPUs)}, and explicit counts must fit available CPUs at native creation.
 *
 * <p>Input values are built with {@code builder()} or {@code defaults()}. Builders validate
 * each build and snapshot mutable inputs. Reusing a builder or input cannot change an earlier
 * value. Use direct setters for present values and empty wrappers to clear them.
 *
 * <pre>{@code
 * import de.firehead.barry.input.ScanOptions;
 * import de.firehead.barry.input.symbologies.Code128Options;
 * import de.firehead.barry.input.symbologies.EanUpcOptions;
 * import de.firehead.barry.input.symbologies.ItfOptions;
 * import de.firehead.barry.input.symbologies.Pdf417Options;
 * import de.firehead.barry.input.symbologies.QrOptions;
 * import de.firehead.barry.symbologies.ItfSubtype;
 * import de.firehead.barry.symbologies.Pdf417Subtype;
 * import de.firehead.barry.symbologies.QrSubtype;
 *
 * final ScanOptions defaults = ScanOptions.defaults();
 * final ScanOptions noSearch = ScanOptions.builder().symbologies().build();
 * final EanUpcOptions requireFive = EanUpcOptions.builder()
 *         .supplement(EanUpcOptions.SupplementPolicy.REQUIRE_5).build();
 * final ScanOptions retailOnly = ScanOptions.builder().symbologies(requireFive).build();
 * final ItfOptions fiveDigitIata = ItfOptions.builder().subtypes(ItfSubtype.IATA_2_OF_5)
 *         .minLength(5).maxLength(5).build();
 * final ScanOptions twoFamilies = ScanOptions.builder().budgetMs(100)
 *         .symbologies(fiveDigitIata, Code128Options.defaults()).build();
 * final ScanOptions microOnly = ScanOptions.builder().symbologies(
 *         QrOptions.builder().subtypes(QrSubtype.MICRO_QR).build(),
 *         Pdf417Options.builder().subtypes(Pdf417Subtype.MICROPDF417).build()).build();
 * }</pre>
 */
package de.firehead.barry.input;
