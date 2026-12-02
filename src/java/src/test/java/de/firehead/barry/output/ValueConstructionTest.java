// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.output;

import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.Region;
import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.input.symbologies.*;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.internal.NativeResultAssembly;
import de.firehead.barry.internal.SelectionWords;
import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.OptionalLong;
import java.util.Set;
import org.junit.Test;
import static org.junit.Assert.*;

/** Public construction, ownership and evidence contracts without loading native resources. */
public final class ValueConstructionTest {
    private static final double[] CORNERS = {0, 0, 10, 0, 10, 4, 0, 4};

    private static ExecutionInfo execution() {
        return ExecutionInfo.builder(4, 2).poolHelpers(3).participantsUsed(2)
                .peakParticipants(1).build();
    }

    private static Barcode barcode(final Symbology symbology, final BarcodeDetails details,
            final Optional<String> text) {
        return Barcode.builder(symbology, details).text(text).corners(CORNERS).build();
    }

    private static Pdf417Details.Builder pdf(final Pdf417Details.Variant variant) {
        if (variant == Pdf417Details.Variant.MICRO)
            return Pdf417Details.builder(new byte[0], variant, 11, 1)
                    .errorCorrectionCodewords(7);
        return Pdf417Details.builder(new byte[0], variant, 6, 4)
                .errorCorrectionLevel(OptionalInt.of(2)).errorCorrectionCodewords(8);
    }

    private static void invalid(final Runnable call, final String message) {
        final IllegalArgumentException failure = assertThrows(IllegalArgumentException.class,
                call::run);
        assertEquals(message, failure.getMessage());
    }

    private static void nativeFailure(final Runnable call,
            final Class<? extends RuntimeException> causeType, final String message) {
        final IllegalStateException failure = assertThrows(IllegalStateException.class, call::run);
        assertTrue(causeType.isInstance(failure.getCause()));
        if (message != null) {
            assertEquals(message, failure.getMessage());
            assertEquals(message, failure.getCause().getMessage());
        }
    }

    /** No builder-backed DTO exposes a constructor; outputs still require observed seeds. */
    @Test public void valueConstructionUsesBuildersAndOnlyInputsHaveDefaults() throws Exception {
        final Class<?>[] inputs = {
            ScanOptions.class, LocalizationOptions.class, DecodeOptions.class, ExecutionOptions.class,
            SymbologySelection.class, SubtypeSelection.class,
            Code128Options.class, Code39Options.class, Code93Options.class, QrOptions.class,
            DataMatrixOptions.class, Pdf417Options.class, AztecOptions.class, MaxiCodeOptions.class,
            DataBarOptions.class, DotCodeOptions.class, EanUpcOptions.class, ItfOptions.class,
            HanXinOptions.class
        };
        final Class<?>[] outputs = {
            Barcode.class, DecodingResult.class, LocalizationResult.class, ExecutionInfo.class,
            LinearDetails.class, EanUpcDetails.class, ItfDetails.class, QRDetails.class,
            DataMatrixDetails.class, Pdf417Details.class, Pdf417Details.MacroDetails.class,
            Pdf417Details.EciControl.class, AztecDetails.class, AztecDetails.EciControl.class,
            MaxiCodeDetails.class, MaxiCodeDetails.EciControl.class, DataBarDetails.class,
            DataBarDetails.Packet.class, DotCodeDetails.class, HanXinDetails.class
        };
        for (final Class<?> type : inputs) {
            assertPrivateConstructors(type);
            final Method defaults = type.getMethod("defaults");
            assertSame(type, defaults.getReturnType());
            assertNotSame(type.getName(), defaults.invoke(null), defaults.invoke(null));
        }
        for (final Class<?> type : outputs) {
            assertPrivateConstructors(type);
            assertThrows(type.getName(), NoSuchMethodException.class,
                    () -> type.getDeclaredMethod("defaults"));
        }
    }

    private static void assertPrivateConstructors(final Class<?> type) {
        for (final Constructor<?> constructor : type.getDeclaredConstructors()) {
            // Java 8 emits synthetic bridges for access from nested builders.
            if (!constructor.isSynthetic())
                assertTrue(constructor.toString(), Modifier.isPrivate(constructor.getModifiers()));
        }
    }

    /** Defaults and validation are retained across the builder-only operation APIs. */
    @Test public void optionsRetainDefaultsAndValidateOnBuild() {
        final ScanOptions scan = ScanOptions.defaults();
        assertFalse(scan.getBudgetMs().isPresent());
        assertEquals(32, scan.getMaxRegions());
        assertFalse(scan.getSymbologies().isPresent());
        final LocalizationOptions localize = LocalizationOptions.builder().budgetMs(5)
                .maxRegions(128).build();
        assertEquals(OptionalLong.of(5), localize.getBudgetMs());
        assertEquals(128, localize.getMaxRegions());
        assertFalse(localize.getSymbologies().isPresent());
        final DecodeOptions decode = DecodeOptions.defaults();
        assertFalse(decode.getBudgetMs().isPresent());
        assertFalse(decode.getSymbologies().isPresent());
        assertFalse(ExecutionOptions.defaults().getMaxParticipants().isPresent());
        final ExecutionOptions.Builder execution = ExecutionOptions.builder();
        assertEquals(OptionalInt.of(3), execution.maxParticipants(3).build().getMaxParticipants());
        assertEquals(OptionalInt.of(3), execution.maxParticipants(OptionalInt.of(3))
                .build().getMaxParticipants());
        assertFalse(execution.maxParticipants(OptionalInt.empty()).build().getMaxParticipants().isPresent());
        final ScanOptions.Builder badScan = ScanOptions.builder().budgetMs(OptionalLong.of(-1));
        final LocalizationOptions.Builder badLocalize = LocalizationOptions.builder().maxRegions(129);
        final DecodeOptions.Builder badDecode = DecodeOptions.builder().budgetMs(OptionalLong.of(-1));
        assertThrows(IllegalArgumentException.class, badScan::build);
        assertThrows(IllegalArgumentException.class, badLocalize::build);
        assertThrows(IllegalArgumentException.class, badDecode::build);
        for (final long budget : new long[] {-1, 0}) {
            assertThrows(IllegalArgumentException.class,
                    () -> ScanOptions.builder().budgetMs(budget).build());
            assertThrows(IllegalArgumentException.class,
                    () -> LocalizationOptions.builder().budgetMs(budget).build());
            assertThrows(IllegalArgumentException.class,
                    () -> DecodeOptions.builder().budgetMs(budget).build());
        }
        assertThrows(IllegalArgumentException.class, () -> execution.maxParticipants(-1).build());
        assertThrows(IllegalArgumentException.class, () -> execution.maxParticipants(0).build());
        assertThrows(IllegalArgumentException.class, () -> LocalizationOptions.builder().maxRegions(0).build());
        final ScanOptions.Builder nullBudget = ScanOptions.builder().budgetMs(null);
        final DecodeOptions.Builder nullSelection = DecodeOptions.builder()
                .symbologies((Optional<SymbologySelection>) null);
        assertThrows(NullPointerException.class, nullBudget::build);
        assertThrows(NullPointerException.class, nullSelection::build);
        assertThrows(NullPointerException.class, () -> LocalizationOptions.builder().budgetMs(null).build());
        assertThrows(NullPointerException.class, () -> DecodeOptions.builder().budgetMs(null).build());
        assertThrows(NullPointerException.class, () -> execution.maxParticipants(null).build());
        assertThrows(NullPointerException.class,
                () -> ScanOptions.builder().symbologies((Optional<SymbologySelection>) null).build());
        assertThrows(NullPointerException.class,
                () -> LocalizationOptions.builder().symbologies((Optional<SymbologySelection>) null).build());
        assertThrows(NullPointerException.class,
                () -> ScanOptions.builder().symbologies((SymbologySelection) null));
        assertEquals(1, ScanOptions.builder().maxRegions(1).build().getMaxRegions());
        assertEquals(OptionalLong.of(Long.MAX_VALUE), DecodeOptions.builder()
                .budgetMs(Long.MAX_VALUE).build().getBudgetMs());
        assertFalse(badDecode.budgetMs(OptionalLong.empty()).build().getBudgetMs().isPresent());
    }

    /** Operation builders distinguish omission from explicit empty and snapshot reusable inputs. */
    @Test public void optionSetsAreImmutableOwnedSnapshots() {
        final ScanOptions.Builder scan = ScanOptions.builder();
        final LocalizationOptions.Builder localize = LocalizationOptions.builder();
        final DecodeOptions.Builder decode = DecodeOptions.builder();
        final ScanOptions omittedScan = scan.build();
        final LocalizationOptions omittedLocalize = localize.build();
        final DecodeOptions omittedDecode = decode.build();
        final ScanOptions emptyScan = scan.symbologies().build();
        final LocalizationOptions emptyLocalize = localize.symbologies().build();
        final DecodeOptions emptyDecode = decode.symbologies().build();
        assertTrue(SymbologySelection.defaults().getSymbologies().isEmpty());
        assertTrue(SymbologySelection.builder().build().getSymbologies().isEmpty());

        final QrOptions qr = QrOptions.defaults();
        final EanUpcOptions eanUpc = EanUpcOptions.builder()
                .subtypes(EanUpcSubtype.EAN_13, EanUpcSubtype.UPC_E)
                .supplement(SupplementPolicy.READ_IF_FOUND).build();
        final Set<SymbologyOptions> caller = new LinkedHashSet<>(Arrays.asList(qr, eanUpc));
        final SymbologySelection.Builder selection = SymbologySelection.builder().symbologies(caller);
        final SymbologySelection selected = selection.build();
        final SymbologyOptions[] array = {qr, eanUpc, qr};
        scan.symbologies(array);
        final LocalizationOptions explicitLocalize = localize.symbologies(selected).build();
        final DecodeOptions explicitDecode = decode.symbologies(Optional.of(selected)).build();
        final SymbologySelection.Builder arrayBuilder = SymbologySelection.builder().symbologies(array);
        caller.clear();
        array[0] = null;
        array[1] = null;
        final ScanOptions explicitScan = scan.build();
        assertTrue(selection.build().getSymbologies().isEmpty());
        assertEquals(new LinkedHashSet<>(Arrays.asList(qr, eanUpc)),
                arrayBuilder.build().getSymbologies());
        assertTrue(arrayBuilder.symbologies().build().getSymbologies().isEmpty());
        assertEquals(new LinkedHashSet<>(Arrays.asList(qr, eanUpc)), selected.getSymbologies());
        assertEquals(selected.getSymbologies(), explicitScan.getSymbologies().get().getSymbologies());
        assertSame(selected, explicitLocalize.getSymbologies().get());
        assertSame(selected, explicitDecode.getSymbologies().get());
        assertFalse(scan.symbologies(Optional.empty()).build().getSymbologies().isPresent());
        assertFalse(localize.symbologies(Optional.empty()).build().getSymbologies().isPresent());
        assertFalse(decode.symbologies(Optional.empty()).build().getSymbologies().isPresent());
        assertFalse(omittedScan.getSymbologies().isPresent());
        assertFalse(omittedLocalize.getSymbologies().isPresent());
        assertFalse(omittedDecode.getSymbologies().isPresent());
        assertTrue(emptyScan.getSymbologies().get().getSymbologies().isEmpty());
        assertTrue(emptyLocalize.getSymbologies().get().getSymbologies().isEmpty());
        assertTrue(emptyDecode.getSymbologies().get().getSymbologies().isEmpty());
        assertEquals(0, SelectionWords.wordsOf(emptyScan.getSymbologies().get()).enabledMask);
        final SelectionWords words = SelectionWords.wordsOf(selected);
        assertSame(words, SelectionWords.wordsOf(selected));
        assertEquals(0x20200, words.enabledMask);
        assertEquals(0x9, words.eanUpcSubtypes);
        assertEquals(1, words.supplementPolicy);
        assertEquals(EnumSet.of(EanUpcSubtype.EAN_13, EanUpcSubtype.UPC_E),
                eanUpc.getSubtypes().get().getSubtypes());
        assertThrows(UnsupportedOperationException.class, selected.getSymbologies()::clear);
        assertThrows(UnsupportedOperationException.class, eanUpc.getSubtypes().get().getSubtypes()::clear);
    }

    /** All public options select one and only one named family with unchanged wire defaults. */
    @Test public void allThirteenOptionsMapToStableFamilyBits() {
        final SymbologyOptions[] options = {
            Code128Options.defaults(), Code39Options.defaults(), Code93Options.defaults(),
            QrOptions.defaults(), DataMatrixOptions.defaults(), Pdf417Options.defaults(),
            AztecOptions.defaults(), MaxiCodeOptions.defaults(), DataBarOptions.defaults(),
            DotCodeOptions.defaults(), EanUpcOptions.defaults(), ItfOptions.defaults(), HanXinOptions.defaults()
        };
        final Symbology[] families = {
            Symbology.CODE_128, Symbology.CODE_39, Symbology.CODE_93, Symbology.QR_CODE,
            Symbology.DATA_MATRIX, Symbology.PDF417, Symbology.AZTEC, Symbology.MAXICODE,
            Symbology.GS1_DATABAR, Symbology.DOTCODE, Symbology.EAN_UPC, Symbology.ITF,
            Symbology.HAN_XIN
        };
        final int[] bits = {
            0x10, 0x20, 0x40, 0x200, 0x400, 0x800, 0x2000, 0x4000,
            0x8000, 0x10000, 0x20000, 0x40000, 0x80000
        };
        for (int index = 0; index < families.length; index++) {
            final SymbologyOptions option = options[index];
            assertSame(families[index], option.getSymbology());
            assertSame(option.getClass(), SymbologyOptions.defaultsFor(families[index]).getClass());
            final SymbologySelection selected = SymbologySelection.builder().symbologies(option).build();
            assertEquals(Collections.singleton(option), selected.getSymbologies());
            assertEquals(bits[index], SelectionWords.wordsOf(selected).enabledMask);
        }
        final SymbologySelection all = SymbologySelection.builder().symbologies(options).build();
        final SelectionWords words = SelectionWords.wordsOf(all);
        assertEquals(13, all.getSymbologies().size());
        assertArrayEquals(new int[] {0xfee70, 15, 0, 7, 0, -1, 7, 3, 127, 1},
                new int[] {words.enabledMask, words.eanUpcSubtypes, words.supplementPolicy,
                    words.itfSubtypes, words.itfMinLength, words.itfMaxLength, words.qrSubtypes,
                    words.pdf417Subtypes, words.dataBarSubtypes, words.dataBarReadLinkedComponent});
        assertFalse(EanUpcOptions.defaults().getSubtypes().isPresent());
        assertFalse(ItfOptions.defaults().getSubtypes().isPresent());
        assertFalse(ItfOptions.defaults().getMinLength().isPresent());
        assertFalse(ItfOptions.defaults().getMaxLength().isPresent());
        assertFalse(QrOptions.defaults().getSubtypes().isPresent());
        assertFalse(Pdf417Options.defaults().getSubtypes().isPresent());
        assertFalse(DataBarOptions.defaults().getSubtypes().isPresent());
        assertEquals(1, EanUpcSubtype.EAN_13.getId());
        assertEquals(2, EanUpcSubtype.EAN_8.getId());
        assertEquals(3, EanUpcSubtype.UPC_A.getId());
        assertEquals(4, EanUpcSubtype.UPC_E.getId());
        assertEquals(0, EanUpcOptions.defaults().getSupplement().getId());
        assertSame(SupplementPolicy.IGNORE, EanUpcOptions.defaults().getSupplement());
        assertEquals(1, SupplementPolicy.READ_IF_FOUND.getId());
        assertEquals(2, SupplementPolicy.REQUIRE_2.getId());
        final EanUpcOptions requireFive = EanUpcOptions.builder()
                .supplement(EanUpcOptions.SupplementPolicy.REQUIRE_5).build();
        assertSame(EanUpcOptions.SupplementPolicy.REQUIRE_5, requireFive.getSupplement());
        assertEquals(3, requireFive.getSupplement().getId());
        assertEquals(4, SupplementPolicy.REQUIRE_2_OR_5.getId());
    }

    /** Dynamic sparse profiles retain each typed override without changing earlier options. */
    @Test public void discoveredFamiliesCanBeEditedWithoutDispatchOnFamily() {
        final EnumSet<Symbology> discovered = EnumSet.of(Symbology.QR_CODE, Symbology.EAN_UPC);
        final EnumMap<Symbology, SymbologyOptions> profile = new EnumMap<>(Symbology.class);
        for (final Symbology family : discovered) {
            final SymbologyOptions defaults = SymbologyOptions.defaultsFor(family);
            assertSame(family, defaults.getSymbology());
            profile.put(family, defaults);
        }
        final Set<SymbologyOptions> original = new LinkedHashSet<>(profile.values());
        final ScanOptions.Builder builder = ScanOptions.builder().symbologies(
                profile.values().toArray(new SymbologyOptions[profile.size()]));
        final EanUpcOptions override = EanUpcOptions.builder()
                .supplement(SupplementPolicy.READ_IF_FOUND).build();
        profile.put(Symbology.EAN_UPC, override);
        final ScanOptions before = builder.build();
        final ScanOptions edited = builder.symbologies(
                profile.values().toArray(new SymbologyOptions[profile.size()])).build();
        profile.clear();
        assertEquals(original, before.getSymbologies().get().getSymbologies());
        final Set<SymbologyOptions> submitted = edited.getSymbologies().get().getSymbologies();
        assertTrue(submitted.contains(override));
        final EnumSet<Symbology> recovered = EnumSet.noneOf(Symbology.class);
        for (final SymbologyOptions options : submitted) recovered.add(options.getSymbology());
        assertEquals(discovered, recovered);
        assertThrows(NullPointerException.class, () -> SymbologyOptions.defaultsFor(null));
    }

    /** Invalid family and subtype entries fail even when introduced through type erasure. */
    @SuppressWarnings({"rawtypes", "unchecked"})
    @Test public void invalidFamilyAndSubtypeSelectionsAreRejected() {
        final QrOptions first = QrOptions.defaults();
        final QrOptions second = QrOptions.builder().subtypes(QrSubtype.MICRO_QR).build();
        final SymbologyOptions foreign = () -> Symbology.QR_CODE;
        assertThrows(IllegalArgumentException.class,
                () -> ScanOptions.builder().symbologies(first, second));
        assertThrows(IllegalArgumentException.class,
                () -> SymbologySelection.builder().symbologies(second, first).build());
        assertThrows(IllegalArgumentException.class,
                () -> SymbologySelection.builder().symbologies(new LinkedHashSet<SymbologyOptions>(
                        Arrays.asList(first, second))).build());
        assertThrows(IllegalArgumentException.class,
                () -> SymbologySelection.builder().symbologies(foreign).build());
        assertThrows(IllegalArgumentException.class,
                () -> SymbologySelection.builder().symbologies((Set) Collections.singleton("QR")).build());
        assertThrows(IllegalArgumentException.class,
                () -> SymbologySelection.builder().symbologies(Collections.singleton(null)).build());
        assertThrows(IllegalArgumentException.class,
                () -> DecodeOptions.builder().symbologies((SymbologyOptions) null));
        assertThrows(NullPointerException.class,
                () -> SymbologySelection.builder().symbologies((Set<SymbologyOptions>) null).build());
        assertThrows(NullPointerException.class,
                () -> ScanOptions.builder().symbologies((SymbologyOptions[]) null));
        assertThrows(NullPointerException.class, () -> EanUpcOptions.builder().supplement(null).build());
        assertThrows(IllegalArgumentException.class,
                () -> QrOptions.builder().subtypes((QrSubtype) null));
        assertThrows(NullPointerException.class,
                () -> QrOptions.builder().subtypes((QrSubtype[]) null));
        assertThrows(NullPointerException.class,
                () -> QrOptions.builder().subtypes((SubtypeSelection<QrSubtype>) null));
        assertThrows(NullPointerException.class,
                () -> QrOptions.builder().subtypes((Optional<SubtypeSelection<QrSubtype>>) null).build());
        assertThrows(NullPointerException.class, () -> SubtypeSelection.<QrSubtype>builder()
                .subtypes(null).build());
        assertThrows(IllegalArgumentException.class, () -> SubtypeSelection.<QrSubtype>builder()
                .subtypes(Collections.singleton(null)).build());
        assertThrows(IllegalArgumentException.class,
                () -> SubtypeSelection.builder().subtypes((Set) Collections.singleton("MICRO_QR")).build());
        final Set mixed = new LinkedHashSet<>(Arrays.asList(QrSubtype.MICRO_QR, ItfSubtype.STANDARD));
        assertThrows(IllegalArgumentException.class,
                () -> SubtypeSelection.builder().subtypes(mixed).build());
        final SubtypeSelection wrong = SubtypeSelection.<Symbology>builder()
                .subtypes(Collections.singleton(Symbology.QR_CODE)).build();
        assertThrows(IllegalArgumentException.class, () -> QrOptions.builder().subtypes(wrong).build());
        assertThrows(IllegalArgumentException.class, () -> Pdf417Options.builder().subtypes(wrong).build());
        assertThrows(IllegalArgumentException.class, () -> EanUpcOptions.builder().subtypes(wrong).build());
        assertThrows(IllegalArgumentException.class, () -> ItfOptions.builder().subtypes(wrong).build());
        assertThrows(IllegalArgumentException.class, () -> DataBarOptions.builder().subtypes(wrong).build());
        final SubtypeSelection empty = SubtypeSelection.<Symbology>defaults();
        assertTrue(QrOptions.builder().subtypes(empty).build().getSubtypes().get().getSubtypes().isEmpty());
    }

    /** Subtype sets own snapshots without collapsing an explicit empty into an omitted choice. */
    @Test public void familySubtypeSetsSnapshotExactChoicesAndCacheStableBits() {
        final Set<QrSubtype> caller = EnumSet.of(QrSubtype.MICRO_QR);
        final SubtypeSelection.Builder<QrSubtype> subtypes = SubtypeSelection.<QrSubtype>builder()
                .subtypes(caller);
        final SubtypeSelection<QrSubtype> selected = subtypes.build();
        caller.clear();
        assertTrue(subtypes.build().getSubtypes().isEmpty());
        assertTrue(SubtypeSelection.<QrSubtype>defaults().getSubtypes().isEmpty());
        assertEquals(Collections.singleton(QrSubtype.MICRO_QR), selected.getSubtypes());
        assertThrows(UnsupportedOperationException.class, selected.getSubtypes()::clear);

        final QrOptions.Builder qr = QrOptions.builder();
        final QrOptions omitted = qr.build();
        final QrOptions empty = qr.subtypes().build();
        final QrOptions direct = qr.subtypes(selected).build();
        final QrOptions wrapped = qr.subtypes(Optional.of(selected)).build();
        final QrSubtype[] array = {QrSubtype.MICRO_QR, QrSubtype.MICRO_QR};
        qr.subtypes(array);
        array[0] = QrSubtype.MODEL_2;
        array[1] = null;
        final QrOptions varargs = qr.build();
        final QrOptions reset = qr.subtypes(Optional.empty()).build();
        assertFalse(omitted.getSubtypes().isPresent());
        assertFalse(reset.getSubtypes().isPresent());
        assertTrue(empty.getSubtypes().get().getSubtypes().isEmpty());
        assertSame(selected, direct.getSubtypes().get());
        assertSame(selected, wrapped.getSubtypes().get());
        assertEquals(selected.getSubtypes(), varargs.getSubtypes().get().getSubtypes());
        final int[] expected = {7, 0, 4, 4, 4, 7};
        final QrOptions[] snapshots = {omitted, empty, direct, wrapped, varargs, reset};
        for (int index = 0; index < snapshots.length; index++) {
            final SelectionWords words = SelectionWords.wordsOf(SymbologySelection.builder()
                    .symbologies(snapshots[index]).build());
            assertEquals(0x200, words.enabledMask);
            assertEquals(expected[index], words.qrSubtypes);
        }
        final SelectionWords otherChoices = SelectionWords.wordsOf(SymbologySelection.builder()
                .symbologies(Pdf417Options.builder().subtypes(Pdf417Subtype.STANDARD).build(),
                        DataBarOptions.builder().subtypes(DataBarSubtype.TRUNCATED,
                                DataBarSubtype.EXPANDED_STACKED).build()).build());
        assertEquals(0x8800, otherChoices.enabledMask);
        assertEquals(1, otherChoices.pdf417Subtypes);
        assertEquals(66, otherChoices.dataBarSubtypes);
        final SelectionWords none = SelectionWords.wordsOf(SymbologySelection.builder()
                .symbologies(QrOptions.builder().subtypes().build(),
                        Pdf417Options.builder().subtypes().build(),
                        DataBarOptions.builder().subtypes().build(),
                        EanUpcOptions.builder().subtypes().build(),
                        ItfOptions.builder().subtypes().build()).build());
        assertEquals(0x68a00, none.enabledMask);
        assertArrayEquals(new int[5], new int[] {none.eanUpcSubtypes, none.itfSubtypes,
                none.qrSubtypes, none.pdf417Subtypes, none.dataBarSubtypes});
    }

    /** DataBar policy snapshots independently of subtype admission and retains dormant raw words. */
    @Test public void dataBarLinkedComponentPolicySnapshotsAndRetainsDormantValues() {
        final DataBarOptions.Builder builder = DataBarOptions.builder().subtypes(DataBarSubtype.LIMITED);
        final DataBarOptions omitted = builder.build();
        final DataBarOptions primaryOnly = builder.readLinkedComponent(false).build();
        final DataBarOptions enabled = builder.readLinkedComponent(true).build();
        assertTrue(DataBarOptions.defaults().isReadLinkedComponent());
        assertTrue(omitted.isReadLinkedComponent());
        assertFalse(primaryOnly.isReadLinkedComponent());
        assertTrue(enabled.isReadLinkedComponent());
        assertSame(omitted.getSubtypes().get(), primaryOnly.getSubtypes().get());
        final SelectionWords typed = selectionWords(primaryOnly);
        assertEquals(0x8000, typed.enabledMask);
        assertEquals(16, typed.dataBarSubtypes);
        assertEquals(0, typed.dataBarReadLinkedComponent);
        assertEquals(1, selectionWords(enabled).dataBarReadLinkedComponent);

        final SymbologySelection raw = SelectionWords.fromRaw(0x8000, 15, 0, 7, 0, -1, 7, 3, 16, 0);
        final DataBarOptions rawOption = (DataBarOptions) raw.getSymbologies().iterator().next();
        assertEquals(EnumSet.of(DataBarSubtype.LIMITED), rawOption.getSubtypes().get().getSubtypes());
        assertFalse(rawOption.isReadLinkedComponent());
        final SymbologySelection dormant = SelectionWords.fromRaw(0, 15, 0, 7, 0, -1, 7, 3, 16, 0);
        assertTrue(dormant.getSymbologies().isEmpty());
        assertEquals(0, SelectionWords.wordsOf(dormant).dataBarReadLinkedComponent);
        assertEquals(16, SelectionWords.wordsOf(dormant).dataBarSubtypes);
        for (final int invalid : new int[] {-1, 2}) {
            assertThrows(IllegalArgumentException.class,
                    () -> SelectionWords.fromRaw(0, 15, 0, 7, 0, -1, 7, 3, 127, invalid));
        }
    }

    /** Validates exact width and ASCII digits at public and native retail ownership boundaries. */
    @Test public void retailEvidenceKeepsExactSuffixAndRejectsForeignOrInconsistentMetadata() {
        final String primary = "4006381333931";
        final EanUpcDetails.Builder retail = EanUpcDetails.builder(EanUpcSubtype.EAN_13, 2, 3);
        final EanUpcDetails valid = retail.supplement("05").build();
        assertEquals(valid.getSupplement(), retail.supplement(Optional.of("05")).build().getSupplement());
        assertFalse(retail.supplement(Optional.empty()).build().getSupplement().isPresent());
        final Barcode barcode = barcode(Symbology.EAN_UPC, valid, Optional.of(primary + "05"));
        assertSame(valid, barcode.getDetails());
        assertEquals(Optional.of(primary + "05"), barcode.getText());
        assertEquals(Optional.of("05"), valid.getSupplement());
        assertEquals(2, valid.getVotes());
        assertEquals(3, valid.getScanlines());
        assertTrue(valid.isTextAvailable());
        final String evidence = "invalid barcode evidence";
        for (final String wrong : new String[] {primary, primary + "50", primary + "+05",
                "a" + primary.substring(1) + "05", primary + "\u06605", "0" + primary + "05"}) {
            invalid(() -> barcode(Symbology.EAN_UPC, valid, Optional.of(wrong)), evidence);
        }
        invalid(() -> barcode(Symbology.EAN_UPC, valid, Optional.empty()), evidence);
        invalid(() -> barcode(Symbology.CODE_128, valid, Optional.of(primary)), evidence);
        invalid(() -> barcode(Symbology.EAN_UPC, LinearDetails.builder(2, 3).build(),
                Optional.of(primary)), evidence);
        for (final String wrong : new String[] {"", "0", "0x", "\u06605", "000003"}) {
            invalid(() -> retail.supplement(wrong).build(), evidence);
        }
        invalid(() -> EanUpcDetails.builder(null, 2, 3).build(), evidence);
        invalid(() -> retail.supplement((Optional<String>) null).build(), evidence);
        invalid(() -> EanUpcDetails.builder(EanUpcSubtype.EAN_13, 1, 3).build(), evidence);
        invalid(() -> EanUpcDetails.builder(EanUpcSubtype.EAN_13, 4, 3).build(), evidence);
        invalid(() -> EanUpcDetails.builder(EanUpcSubtype.EAN_13, 2, 22).build(), evidence);

        for (final int[] wrong : new int[][] {{0, 0}, {5, 2}, {1, -1},
                {1, 1}, {1, 5}, {2, 2}, {3, 2}, {4, 2}}) {
            nativeFailure(() -> retailCallback(newOutput(), primary + "05",
                    "EAN_UPC", wrong[0], wrong[1]), IllegalArgumentException.class, evidence);
        }
        nativeFailure(() -> retailCallback(newOutput(), primary + "x5",
                "EAN_UPC", 1, 2), IllegalArgumentException.class, evidence);
        nativeFailure(() -> retailCallback(newOutput(), primary + "05",
                "CODE_128", 1, 2), IllegalArgumentException.class, evidence);
        nativeFailure(() -> retailCallback(newOutput(), primary,
                "CODE_128", 0, 5), IllegalArgumentException.class, evidence);
        assertEquals("invalid native symbology", assertThrows(IllegalStateException.class,
                () -> retailCallback(newOutput(), primary, "EAN_13", 0, 0))
                .getMessage());
        final NativeResultAssembly output = newOutput();
        retailCallback(output, primary, "EAN_UPC", 1, 0);
        retailCallback(output, primary + "00003", "EAN_UPC", 1, 5);
        final long started = System.nanoTime();
        output.finish(true, 0, 0, 1, 1, 0, 1, 1);
        final List<Barcode> records = output.decoding(started, OptionalLong.empty()).getBarcodes();
        assertEquals(2, records.size());
        assertEquals(Optional.empty(), ((EanUpcDetails) records.get(0).getDetails()).getSupplement());
        assertEquals(Optional.of(primary + "00003"), records.get(1).getText());
        assertEquals(Optional.of("00003"), ((EanUpcDetails) records.get(1).getDetails()).getSupplement());
    }

    private static void retailCallback(final NativeResultAssembly output, final String text,
            final String format, final int subtype, final int length) {
        final int[] empty = new int[0];
        output.barcode(text, format, 0, 0, 10, 4, CORNERS, 2, 3, 0, empty, empty,
                new byte[0], null, null, null, null, null, null, null, null, null, null, null, null,
                subtype, length, 0);
    }

    private static final SelectionWords ALL_WITH_SUPPLEMENTS = new SelectionWords(
            0xfee70, 15, SupplementPolicy.READ_IF_FOUND.getId(), 7, 0, -1, 7, 3, 127, 1);

    private static NativeResultAssembly newOutput() {
        return NativeResultAssembly.create(ALL_WITH_SUPPLEMENTS);
    }

    /** A malformed Han Xin callback never installs foreign, unchecked or ambiguous evidence. */
    @Test public void hanXinRejectsInvalidNativeArmsAndKeepsCountedSnapshots() {
        final byte[] bytes = {0, (byte) 255};
        final int[] wire = {0, 1, 1, 3, 4, 0, 0, 26, 2, 26, 2, 999999};
        final String invalid = "invalid Han Xin evidence";
        for (final int[] change : new int[][] {{0, 2}, {1, 85}, {2, 5}, {3, 4}, {4, 5},
                {5, 1}, {6, 3}, {9, 1000000}, {10, 1}}) {
            final int[] malformed = wire.clone();
            malformed[change[0]] = change[1];
            nativeFailure(() -> hanXinCallback(newOutput(), "HAN_XIN", "", bytes, malformed),
                    IllegalArgumentException.class, invalid);
        }
        nativeFailure(() -> hanXinCallback(newOutput(), "HAN_XIN", "",
                bytes, Arrays.copyOf(wire, wire.length - 1)), IllegalArgumentException.class, invalid);
        nativeFailure(() -> hanXinCallback(newOutput(), "HAN_XIN", "", new byte[51], wire),
                IllegalArgumentException.class, invalid);
        nativeFailure(() -> hanXinCallback(newOutput(), "HAN_XIN", "", bytes, null),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> hanXinCallback(newOutput(), "QR_CODE", "", bytes, wire),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> hanXinCallback(newOutput(), "HAN_XIN", "replacement", bytes, wire),
                IllegalArgumentException.class, "invalid barcode evidence");
        final NativeResultAssembly output = newOutput();
        hanXinCallback(output, "HAN_XIN", "", bytes, wire);
        hanXinCallback(output, "HAN_XIN", "", new byte[0], new int[] {1, 1, 1, 0, 0, 1});
        wire[11] = 0;
        output.finish(true, 0, 0, 1, 1, 0, 0, 0);
        final List<Barcode> results = output.decoding(System.nanoTime(), OptionalLong.empty())
                .getBarcodes();
        assertEquals(Optional.empty(), results.get(0).getText());
        assertEquals(Optional.of(""), results.get(1).getText());
        final HanXinDetails first = (HanXinDetails) results.get(0).getDetails();
        assertArrayEquals(bytes, first.getPayloadBytes());
        assertEquals(999999, first.getEciControls()[2].getAssignment());
        assertEquals(2, first.getEciControls()[2].getByteOffset());
        assertTrue(((HanXinDetails) results.get(1).getDetails()).isGs1());
    }

    /** Both counted banks reach their global limits without aliasing caller storage. */
    @Test public void hanXinDetailsSnapshotTheMaximumCountedBanks() {
        final byte[] payload = new byte[7827];
        payload[7826] = 65;
        final HanXinDetails.Builder bytes = HanXinDetails.builder(payload, 84, 1, 0)
                .textAvailable(false);
        final HanXinDetails full = bytes.build();
        payload[7826] = 0;
        assertEquals(65, full.getPayloadBytes()[7826]);
        assertEquals(0, bytes.build().getPayloadBytes()[7826]);
        final HanXinDetails.EciControl[] controls = new HanXinDetails.EciControl[2176];
        Arrays.fill(controls, new HanXinDetails.EciControl(0, 0));
        final HanXinDetails.Builder eci = HanXinDetails.builder(new byte[0], 84, 1, 3)
                .eciControls(controls);
        final HanXinDetails packed = eci.build();
        controls[2175] = new HanXinDetails.EciControl(0, 26);
        packed.getEciControls()[0] = null;
        assertEquals(0, packed.getEciControls()[2175].getAssignment());
        assertEquals(0, packed.getEciControls()[0].getAssignment());
        assertEquals(26, eci.build().getEciControls()[2175].getAssignment());
        invalid(() -> eci.gs1(true).build(), "invalid Han Xin evidence");
        invalid(() -> HanXinDetails.builder(new byte[7828], 84, 1, 0).build(),
                "invalid Han Xin evidence");
        invalid(() -> HanXinDetails.builder(new byte[0], 84, 1, 0)
                .eciControls(new HanXinDetails.EciControl[2177]).build(), "invalid Han Xin evidence");
    }

    private static void hanXinCallback(final NativeResultAssembly output, final String family,
            final String text, final byte[] bytes, final int[] wire) {
        final int[] empty = new int[0];
        output.barcode(text, family, 0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty,
                bytes, null, null, null, null, null, null, null, null, null, null, null, wire,
                0, 0, 0);
    }

    private static SelectionWords selectionWords(final SymbologyOptions... options) {
        return SelectionWords.wordsOf(SymbologySelection.builder().symbologies(options).build());
    }

    /** ITF keeps present zero bounds, validates before selection and exposes no dormant record. */
    @Test public void itfOptionsRetainZeroAndValidateBeforeSelection() {
        final ItfOptions.Builder builder = ItfOptions.builder().subtypes(ItfSubtype.IATA_2_OF_5);
        final ItfOptions direct = builder.minLength(0).maxLength(0).build();
        final ItfOptions wrapped = builder.minLength(OptionalInt.of(0)).maxLength(OptionalInt.of(0)).build();
        assertEquals(OptionalInt.of(0), direct.getMinLength());
        assertEquals(OptionalInt.of(0), direct.getMaxLength());
        assertEquals(direct.getMinLength(), wrapped.getMinLength());
        assertEquals(direct.getMaxLength(), wrapped.getMaxLength());
        assertEquals(EnumSet.of(ItfSubtype.IATA_2_OF_5), direct.getSubtypes().get().getSubtypes());
        assertEquals(19, Symbology.ITF.getId());
        assertEquals(1, ItfSubtype.STANDARD.getId());
        assertEquals(2, ItfSubtype.IATA_2_OF_5.getId());
        assertEquals(3, ItfSubtype.ITF_14.getId());
        final SelectionWords enabled = selectionWords(direct);
        assertEquals(0x40000, enabled.enabledMask);
        assertEquals(2, enabled.itfSubtypes);
        assertEquals(0, enabled.itfMinLength);
        assertEquals(0, enabled.itfMaxLength);
        final ScanOptions disabled = ScanOptions.builder().symbologies(Code128Options.defaults()).build();
        final SymbologySelection sparse = disabled.getSymbologies().get();
        assertEquals(1, sparse.getSymbologies().size());
        assertFalse(sparse.getSymbologies().contains(direct));
        assertEquals(-1, SelectionWords.wordsOf(sparse).itfMaxLength);
        final ItfOptions unbounded = builder.subtypes().minLength(5).maxLength(OptionalInt.empty()).build();
        assertTrue(unbounded.getSubtypes().get().getSubtypes().isEmpty());
        assertEquals(0, selectionWords(unbounded).itfSubtypes);
        assertEquals(OptionalInt.of(5), unbounded.getMinLength());
        assertFalse(unbounded.getMaxLength().isPresent());
        final ItfOptions reset = builder.minLength(OptionalInt.empty()).subtypes(Optional.empty()).build();
        assertFalse(reset.getMinLength().isPresent());
        assertFalse(reset.getSubtypes().isPresent());
        assertEquals(7, selectionWords(reset).itfSubtypes);
        final ItfOptions ceiling = builder.minLength(Integer.MAX_VALUE).maxLength(Integer.MAX_VALUE).build();
        assertEquals(OptionalInt.of(Integer.MAX_VALUE), ceiling.getMaxLength());
        assertThrows(NullPointerException.class, () -> ItfOptions.builder().minLength(null).build());
        assertThrows(NullPointerException.class, () -> ItfOptions.builder().maxLength(null).build());
        for (final int[] bounds : new int[][] {{-1, 4}, {0, -1}, {5, 4}, {1, 0}})
            assertThrows(IllegalArgumentException.class, () -> ItfOptions.builder()
                    .minLength(bounds[0]).maxLength(bounds[1]).build());
    }

    /** Validates exact text and physical evidence for all three canonical ITF subtypes. */
    @Test public void itfEvidenceRetainsPhysicalIdentityAndExactDigits() {
        final String evidence = "invalid barcode evidence";
        final ItfDetails standard = ItfDetails.builder(ItfSubtype.STANDARD, 2, 21).build();
        final ItfDetails iata = ItfDetails.builder(ItfSubtype.IATA_2_OF_5, 3, 5).build();
        final ItfDetails gtin = ItfDetails.builder(ItfSubtype.ITF_14, 2, 3).build();
        final String validGtin = "10012345000017";
        final String badGtin = "10012345000018";
        final Barcode odd = barcode(Symbology.ITF, iata, Optional.of("00123"));
        assertSame(iata, odd.getDetails());
        assertEquals(Optional.of("00123"), odd.getText());
        assertEquals(3, iata.getVotes());
        assertEquals(5, iata.getScanlines());
        assertTrue(iata.isTextAvailable());
        assertSame(standard, barcode(Symbology.ITF, standard, Optional.of(badGtin)).getDetails());
        assertSame(iata, barcode(Symbology.ITF, iata, Optional.of(validGtin)).getDetails());
        assertSame(gtin, barcode(Symbology.ITF, gtin, Optional.of(validGtin)).getDetails());
        assertEquals(Optional.of("0"), barcode(Symbology.ITF, iata, Optional.of("0")).getText());
        final char[] digits = new char[130];
        Arrays.fill(digits, '0');
        assertTrue(barcode(Symbology.ITF, standard, Optional.of(new String(digits, 0, 128)))
                .getText().isPresent());
        assertTrue(barcode(Symbology.ITF, iata, Optional.of(new String(digits, 0, 81)))
                .getText().isPresent());
        invalid(() -> barcode(Symbology.ITF, standard, Optional.of(new String(digits))), evidence);
        invalid(() -> barcode(Symbology.ITF, iata, Optional.of(new String(digits, 0, 82))), evidence);
        for (final String text : new String[] {"", "0", "00123", "\u06605", "1X", validGtin})
            invalid(() -> barcode(Symbology.ITF, standard, Optional.of(text)), evidence);
        for (final String text : new String[] {"", "\u06605", "X", " 0"})
            invalid(() -> barcode(Symbology.ITF, iata, Optional.of(text)), evidence);
        invalid(() -> barcode(Symbology.ITF, gtin, Optional.of(badGtin)), evidence);
        invalid(() -> barcode(Symbology.ITF, gtin, Optional.empty()), evidence);
        invalid(() -> ItfDetails.builder(null, 2, 3).build(), evidence);
        for (final int[] lines : new int[][] {{1, 3}, {3, 2}, {2, 22}})
            invalid(() -> ItfDetails.builder(ItfSubtype.STANDARD, lines[0], lines[1]).build(), evidence);
    }

    /** Rejects foreign tags and valid ITF records outside the exact request at ingress. */
    @Test public void itfNativeCallbackChecksTagsEvidenceAndRequestMembership() {
        final String evidence = "invalid barcode evidence";
        for (final int tag : new int[] {-1, 0, 4})
            nativeFailure(() -> itfCallback(newOutput(), "00123", "ITF", tag, 2, 3),
                    IllegalArgumentException.class, evidence);
        nativeFailure(() -> itfCallback(newOutput(), "00123", "CODE_128", 2, 2, 3),
                IllegalArgumentException.class, evidence);
        nativeFailure(() -> itfCallback(newOutput(), "00123", "ITF", 1, 2, 3),
                IllegalArgumentException.class, evidence);
        nativeFailure(() -> itfCallback(newOutput(), "00123", "ITF", 2, 1, 0),
                IllegalArgumentException.class, evidence);
        assertEquals("invalid native symbology", assertThrows(IllegalStateException.class,
                () -> itfCallback(newOutput(), "10012345000017", "ITF_14", 3, 2, 3)).getMessage());
        final ItfOptions exact = ItfOptions.builder().subtypes(ItfSubtype.IATA_2_OF_5)
                .minLength(5).maxLength(5).build();
        final SelectionWords selected = selectionWords(exact);
        nativeFailure(() -> itfCallback(NativeResultAssembly.create(selected), "0123", "ITF", 2,
                2, 3), IllegalArgumentException.class, evidence);
        nativeFailure(() -> itfCallback(NativeResultAssembly.create(selected), "000123", "ITF", 2,
                2, 3), IllegalArgumentException.class, evidence);
        final ItfOptions standardOnly = ItfOptions.builder().subtypes(ItfSubtype.STANDARD).build();
        nativeFailure(() -> itfCallback(NativeResultAssembly.create(selectionWords(standardOnly)),
                "00123", "ITF", 2, 2, 3), IllegalArgumentException.class, evidence);
        nativeFailure(() -> itfCallback(NativeResultAssembly.create(selectionWords()),
                "00123", "ITF", 2, 2, 3), IllegalArgumentException.class, evidence);
        final ItfOptions zero = ItfOptions.builder().subtypes(ItfSubtype.IATA_2_OF_5)
                .maxLength(0).build();
        nativeFailure(() -> itfCallback(NativeResultAssembly.create(selectionWords(zero)),
                "0", "ITF", 2, 2, 3), IllegalArgumentException.class, evidence);
        final NativeResultAssembly output = NativeResultAssembly.create(selected);
        itfCallback(output, "00123", "ITF", 2, 3, 4);
        output.finish(true, 0, 0, 1, 1, 0, 1, 1);
        final Barcode value = output.decoding(System.nanoTime(), OptionalLong.empty())
                .getBarcodes().get(0);
        final ItfDetails details = (ItfDetails) value.getDetails();
        assertEquals(Optional.of("00123"), value.getText());
        assertEquals(ItfSubtype.IATA_2_OF_5, details.getSubtype());
        assertEquals(3, details.getVotes());
        assertEquals(4, details.getScanlines());
    }

    private static void itfCallback(final NativeResultAssembly output, final String text,
            final String format, final int subtype, final int votes, final int scanlines) {
        final int[] empty = new int[0];
        output.barcode(text, format, 0, 0, 10, 4, CORNERS, votes, scanlines, 0, empty, empty,
                new byte[0], null, null, null, null, null, null, null, null, null, null, null, null,
                0, 0, subtype);
    }

    /** Region and Barcode geometry snapshot arrays while retaining their distinct validation. */
    @Test public void geometrySnapshotsRemainIndependentAcrossBuilderReuse() {
        final double[] corners = CORNERS.clone();
        final Barcode.Builder builder = Barcode.builder(Symbology.CODE_128,
                LinearDetails.builder(2, 3).build())
                .text(Optional.of("4004282542797")).bounds(1, 2, 10, 4).corners(corners).fitError(0.25);
        final Barcode first = builder.build();
        final Region region = new Region(1, 2, 10, 4, corners);
        corners[0] = 99;
        final Barcode second = builder.text(Optional.of("1111111111111")).bounds(4, 3, 2, 1).build();
        assertArrayEquals(CORNERS, first.getCorners(), 0);
        assertArrayEquals(CORNERS, region.getCorners(), 0);
        assertEquals(99, second.getCorners()[0], 0);
        assertEquals(Optional.of("4004282542797"), first.getText());
        assertEquals(0.25, first.getFitError(), 0);
        assertEquals(1, first.getLeft());
        assertEquals(2, first.getTop());
        assertEquals(10, first.getRight());
        assertEquals(4, first.getBottom());
        assertEquals(1, region.getLeft());
        assertEquals(2, region.getTop());
        assertEquals(10, region.getRight());
        assertEquals(4, region.getBottom());
        first.getCorners()[1] = 123;
        region.getCorners()[1] = 123;
        assertArrayEquals(CORNERS, first.getCorners(), 0);
        assertArrayEquals(CORNERS, region.getCorners(), 0);
        final Barcode weakGeometry = builder.corners(new double[] {Double.NaN})
                .bounds(9, 8, -7, -6).build();
        assertTrue(Double.isNaN(weakGeometry.getCorners()[0]));
        assertEquals(-7, weakGeometry.getRight());
        assertThrows(NullPointerException.class, () -> builder.corners(null).build());
        invalid(() -> new Region(0, 0, 1, 1, null), "invalid region geometry");
        invalid(() -> new Region(0, 0, 1, 1, new double[7]), "invalid region geometry");
        final double[] nonfinite = CORNERS.clone();
        nonfinite[0] = Double.POSITIVE_INFINITY;
        invalid(() -> new Region(0, 0, 1, 1, nonfinite), "invalid region geometry");
        // Construction deliberately defers strict shape checks until supplied-region decoding.
        assertArrayEquals(new double[8], new Region(9, 8, -1, -2, new double[8])
                .getCorners(), 0);
    }

    /** An external proposal can start at any corner in either winding. */
    @Test public void cornerFactoryOwnsCanonicalPerimeterAndClipsOnlyBounds() {
        final double[] expected = {-2.5, 1.25, 6.75, 1.25, 8.25, 11, -1, 8};
        for (final int step : new int[] {-1, 1}) {
            for (int start = 0; start < 4; start++) {
                final double[] input = new double[8];
                for (int i = 0; i < 4; i++) {
                    final int vertex = (start + step * i + 4) % 4;
                    System.arraycopy(expected, vertex * 2, input, i * 2, 2);
                }
                final Region region = Region.fromCorners(input, 12, 10);
                input[0] = 99;
                region.getCorners()[0] = 88;
                assertArrayEquals(expected, region.getCorners(), 0);
                assertEquals(0, region.getLeft());
                assertEquals(1, region.getTop());
                assertEquals(9, region.getRight());
                assertEquals(10, region.getBottom());
            }
        }
        final double[] whollyOutside = {4, -3, 7, -3, 7, -1, 4, -1};
        final Region outside = Region.fromCorners(whollyOutside, 3, 3);
        assertArrayEquals(whollyOutside, outside.getCorners(), 0);
        assertEquals(3, outside.getLeft());
        assertEquals(3, outside.getRight());
        assertEquals(0, outside.getTop());
        assertEquals(0, outside.getBottom());
    }

    /** Invalid frame dimensions, nonfinite arithmetic and non-convex proposals fail eagerly. */
    @Test public void cornerFactoryRejectsInvalidShapesAndFrames() {
        for (final int[] bounds : new int[][] {{0, 1}, {1, -1}, {65536, 1}, {1, 65536},
                {10001, 10000}, {65535, 65535}}) {
            invalid(() -> Region.fromCorners(CORNERS, bounds[0], bounds[1]),
                    "invalid image dimensions");
        }
        assertArrayEquals(CORNERS, Region.fromCorners(CORNERS, 10000, 10000).getCorners(), 0);
        assertArrayEquals(CORNERS, Region.fromCorners(CORNERS, 65535, 1).getCorners(), 0);
        for (final double[] bad : new double[][] {null, {0, 0}, {0, 0, 1, 0, 1, Double.NaN, 0, 1},
                {0, 0, 2, 2, 0, 2, 2, 0}, {0, 0, 3, 0, 1, 1, 0, 3}, {0, 0, 1, 0, 2, 0, 0, 2},
                {0, 0, 1, 0, 1, 1e-10, 0, 1e-10},
                {0, 0, Double.MAX_VALUE, 0, Double.MAX_VALUE, 2, 0, 2}}) {
            assertThrows(IllegalArgumentException.class, () -> Region.fromCorners(bad, 10, 10));
        }
    }

    /** Every maintained enum accepts its own details family, including all PDF417 variants. */
    @Test public void allThirteenFamiliesUseTypedEvidence() {
        final String[] linearText = {"code128", "CODE39", "Code93"};
        final Symbology[] formats = {Symbology.CODE_128, Symbology.CODE_39, Symbology.CODE_93};
        assertEquals(13, Symbology.values().length);
        for (int index = 0; index < linearText.length; index++) {
            final Barcode value = barcode(formats[index], LinearDetails.builder(2, 21).build(),
                    Optional.of(linearText[index]));
            assertSame(formats[index], value.getSymbology());
            assertTrue(value.getDetails() instanceof LinearDetails);
            final LinearDetails details = (LinearDetails) value.getDetails();
            assertEquals(2, details.getVotes());
            assertEquals(21, details.getScanlines());
            assertTrue(details.isTextAvailable());
        }
        final QRDetails qr = QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).build();
        final DataMatrixDetails dm = DataMatrixDetails.builder(new byte[] {0, (byte) 255}, 10, 10)
                .build();
        assertTrue(barcode(Symbology.QR_CODE, qr, Optional.of("")).getDetails().isTextAvailable());
        final BarcodeDetails binary = barcode(Symbology.DATA_MATRIX, dm, Optional.empty()).getDetails();
        final ExactPayloadDetails exact = (ExactPayloadDetails) binary;
        assertFalse(exact.isTextAvailable());
        exact.getPayloadBytes()[0] = 42;
        assertArrayEquals(new byte[] {0, (byte) 255}, exact.getPayloadBytes());
        for (final Pdf417Details.Variant variant : Pdf417Details.Variant.values()) {
            final Pdf417Details details = pdf(variant).build();
            assertSame(details, barcode(Symbology.PDF417, details, Optional.empty()).getDetails());
            assertEquals(variant == Pdf417Details.Variant.MICRO
                    ? Pdf417Subtype.MICROPDF417 : Pdf417Subtype.STANDARD, details.getSubtype());
        }
        final AztecDetails aztec = AztecDetails.builder(new byte[0], true, 1, 1).build();
        assertSame(aztec, barcode(Symbology.AZTEC, aztec, Optional.of("")).getDetails());
        final ExactPayloadDetails empty = aztec;
        assertEquals(0, empty.getPayloadBytes().length);
        assertTrue(empty.isTextAvailable());
        assertEquals(14, Symbology.AZTEC.getId());
        final MaxiCodeDetails maxicode = MaxiCodeDetails.builder(new byte[0], 4).build();
        assertSame(maxicode, barcode(Symbology.MAXICODE, maxicode, Optional.of("")).getDetails());
        assertTrue(maxicode.isTextAvailable());
        assertEquals(15, Symbology.MAXICODE.getId());
        final DataBarDetails dataBar = DataBarDetails.builder(DataBarDetails.Layout.LIMITED, 1,
                DataBarDetails.Linkage.STANDALONE, 16).build();
        assertSame(dataBar, barcode(Symbology.GS1_DATABAR, dataBar,
                Optional.of("0113112345678906")).getDetails());
        assertTrue(dataBar.isTextAvailable());
        assertEquals(16, Symbology.GS1_DATABAR.getId());
        final DotCodeDetails dotcode = DotCodeDetails.builder(new byte[] {65}, 15, 16, 0).build();
        assertSame(dotcode, barcode(Symbology.DOTCODE, dotcode, Optional.of("A")).getDetails());
        assertTrue(dotcode.isTextAvailable());
        assertEquals(17, Symbology.DOTCODE.getId());
        final HanXinDetails han = HanXinDetails.builder(new byte[] {65}, 1, 1, 0).build();
        assertSame(han, barcode(Symbology.HAN_XIN, han, Optional.of("A")).getDetails());
        assertEquals(20, Symbology.HAN_XIN.getId());
        final EanUpcSubtype[] subtypes = {EanUpcSubtype.EAN_13, EanUpcSubtype.EAN_8,
                EanUpcSubtype.UPC_A, EanUpcSubtype.UPC_E};
        final String[] primaries = {"4004282542797", "96385074", "012345678905", "01234565"};
        for (int i = 0; i < subtypes.length; i++) {
            final EanUpcDetails details = EanUpcDetails.builder(subtypes[i], 2, 21).build();
            assertSame(details, barcode(Symbology.EAN_UPC, details,
                    Optional.of(primaries[i])).getDetails());
            assertEquals(subtypes[i], details.getSubtype());
            assertFalse(details.getSupplement().isPresent());
        }
        assertEquals(0, LocalizationStop.COMPLETE.getId());
        assertEquals(1, LocalizationStop.DEADLINE.getId());
        assertEquals(2, LocalizationStop.REGION_LIMIT.getId());
        assertEquals(3, LocalizationStop.WORK_LIMIT.getId());
    }

    /** Foreign, absent and cross-family evidence never becomes a barcode. */
    @Test public void pairingAndUnavailableTextRejectWithExistingEvidenceError() {
        final List<BarcodeDetails> families = Arrays.<BarcodeDetails>asList(
                LinearDetails.builder(2, 2).build(),
                QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).build(),
                DataMatrixDetails.builder(new byte[0], 10, 10).build(),
                pdf(Pdf417Details.Variant.FULL).build(),
                pdf(Pdf417Details.Variant.COMPACT).build(),
                pdf(Pdf417Details.Variant.MICRO).build(),
                AztecDetails.builder(new byte[] {0, (byte) 255}, true, 1, 7)
                        .textAvailable(false).build(),
                MaxiCodeDetails.builder(new byte[] {0}, 4).textAvailable(false).build(),
                DataBarDetails.builder(DataBarDetails.Layout.LIMITED, 1,
                        DataBarDetails.Linkage.STANDALONE, 16).build(),
                DotCodeDetails.builder(new byte[] {(byte) 255}, 15, 16, 0)
                        .textAvailable(false).build(),
                HanXinDetails.builder(new byte[] {(byte) 255}, 1, 1, 0)
                        .textAvailable(false).build(),
                EanUpcDetails.builder(EanUpcSubtype.EAN_13, 2, 2).build(),
                ItfDetails.builder(ItfSubtype.STANDARD, 2, 2).build());
        final BarcodeDetails foreign = () -> true;
        final Set<Symbology> simpleLinear = EnumSet.of(Symbology.CODE_128, Symbology.CODE_39,
                Symbology.CODE_93);
        for (final Symbology format : Symbology.values()) {
            invalid(() -> barcode(format, null, Optional.of("")), "invalid barcode evidence");
            invalid(() -> barcode(format, foreign, Optional.of("")), "invalid barcode evidence");
            for (final BarcodeDetails details : families) {
                final boolean matches = details instanceof LinearDetails && simpleLinear.contains(format)
                        || details instanceof QRDetails && format == Symbology.QR_CODE
                        || details instanceof DataMatrixDetails && format == Symbology.DATA_MATRIX
                        || details instanceof AztecDetails && format == Symbology.AZTEC
                        || details instanceof MaxiCodeDetails && format == Symbology.MAXICODE
                        || details instanceof DataBarDetails && format == Symbology.GS1_DATABAR
                        || details instanceof DotCodeDetails && format == Symbology.DOTCODE
                        || details instanceof HanXinDetails && format == Symbology.HAN_XIN
                        || details instanceof EanUpcDetails && format == Symbology.EAN_UPC
                        || details instanceof ItfDetails && format == Symbology.ITF
                        || details instanceof Pdf417Details && format == Symbology.PDF417;
                if (!matches)
                    invalid(() -> barcode(format, details, Optional.of("")), "invalid barcode evidence");
            }
        }
        invalid(() -> barcode(null, families.get(0), Optional.of("abc")), "invalid barcode evidence");
        final Optional<String> unexpectedText = Optional.of("not available");
        invalid(() -> barcode(Symbology.DATA_MATRIX, families.get(2), unexpectedText),
                "invalid barcode evidence");
        invalid(() -> barcode(Symbology.PDF417, families.get(3), unexpectedText),
                "invalid barcode evidence");
        invalid(() -> barcode(Symbology.PDF417, families.get(5), unexpectedText),
                "invalid barcode evidence");
        invalid(() -> barcode(Symbology.AZTEC, families.get(6), unexpectedText),
                "invalid barcode evidence");
        invalid(() -> barcode(Symbology.MAXICODE, families.get(7), unexpectedText),
                "invalid barcode evidence");
        for (final int[] evidence : new int[][] {{1, 1}, {2, 1}, {3, 2}, {2, 22}, {-1, 0}})
            invalid(() -> LinearDetails.builder(evidence[0], evidence[1]).build(),
                    "invalid barcode evidence");
        for (final double residual : new double[] {-1, Double.NaN, Double.POSITIVE_INFINITY})
            invalid(() -> Barcode.builder(Symbology.QR_CODE, families.get(1)).corners(CORNERS)
                    .fitError(residual).build(), "invalid barcode evidence");
    }

    /** Text remains a validated presentation, not an inferred payload or replacement decoding. */
    @Test public void textRulesPreserveEmptyUnicodeAndLinearLimits() {
        final QRDetails qr = QRDetails.builder(QrSubtype.MODEL_2, 40, "H", 7).build();
        final String unicode = "nul\u0000 and supplementary \ud83d\ude00";
        assertEquals(Optional.of(unicode), barcode(Symbology.QR_CODE, qr, Optional.of(unicode)).getText());
        final DataMatrixDetails textAvailable = DataMatrixDetails.builder(new byte[0], 10, 10)
                .textAvailable(true).build();
        final DataMatrixDetails textUnavailable = DataMatrixDetails.builder(new byte[0], 10, 10).build();
        assertEquals(Optional.of(""),
                Barcode.builder(Symbology.DATA_MATRIX, textAvailable).corners(CORNERS).build().getText());
        final Barcode.Builder text = Barcode.builder(Symbology.DATA_MATRIX, textAvailable)
                .corners(CORNERS);
        final Barcode direct = text.text("").build();
        assertEquals(Optional.of(""), direct.getText());
        assertEquals(direct.getText(), text.text(Optional.of("")).build().getText());
        invalid(() -> text.text(Optional.empty()).build(), "invalid barcode evidence");
        assertEquals(Optional.of(""), direct.getText());
        assertThrows(NullPointerException.class, () -> text.text((String) null));
        final Barcode.Builder binary = Barcode.builder(Symbology.DATA_MATRIX, textUnavailable)
                .corners(CORNERS);
        assertFalse(binary.build().getText().isPresent());
        invalid(() -> binary.text(Optional.of("")).build(), "invalid barcode evidence");
        assertFalse(binary.text(Optional.empty()).build().getText().isPresent());
        invalid(() -> barcode(Symbology.QR_CODE, qr, Optional.empty()), "invalid barcode evidence");
        final Barcode.Builder nullText = Barcode.builder(Symbology.QR_CODE, qr).corners(CORNERS)
                .text((Optional<String>) null);
        assertThrows(NullPointerException.class, nullText::build);
        assertThrows(NullPointerException.class, () -> Barcode.builder(Symbology.QR_CODE, qr).build());
        assertThrows(IllegalStateException.class, () -> barcode(Symbology.QR_CODE, qr,
                Optional.of("\ud800")));
        final char[] excessive = new char[8193];
        Arrays.fill(excessive, 'a');
        assertThrows(IllegalStateException.class,
                () -> barcode(Symbology.QR_CODE, qr, Optional.of(new String(excessive))));
        final LinearDetails linear = LinearDetails.builder(2, 2).build();
        invalid(() -> barcode(Symbology.CODE_128, linear, Optional.empty()), "invalid barcode evidence");
        assertThrows(IllegalStateException.class,
                () -> barcode(Symbology.CODE_128, linear, Optional.of("")));
        assertThrows(IllegalStateException.class,
                () -> barcode(Symbology.CODE_39, linear, Optional.of("lowercase")));
        assertThrows(IllegalStateException.class,
                () -> barcode(Symbology.CODE_93, linear, Optional.of("\u0080")));
        assertThrows(IllegalStateException.class,
                () -> barcode(Symbology.CODE_128, linear, Optional.of("\u0100")));
    }

    /** Payload getters copy bytes and reusable Data Matrix builders snapshot each build. */
    @Test public void dataMatrixBytesAndAllMetadataStayOwned() {
        final byte[] bytes = {0, (byte) 255, (byte) 233};
        final DataMatrixDetails.Builder builder = DataMatrixDetails.builder(bytes, 12, 26)
                .textAvailable(false).eci(OptionalInt.of(999999)).gs1(false).correctedCodewords(2178)
                .macro(OptionalInt.of(6)).sequenceIndex(OptionalInt.of(1)).sequenceCount(OptionalInt.of(2))
                .sequenceFileId(OptionalInt.of(64516)).readerProgramming(true)
                .fnc1Position(OptionalInt.of(2)).applicationIndicator(OptionalInt.of(229));
        final DataMatrixDetails first = builder.build();
        bytes[0] = 42;
        final DataMatrixDetails second = builder.build();
        first.getPayloadBytes()[1] = 0;
        assertArrayEquals(new byte[] {0, (byte) 255, (byte) 233}, first.getPayloadBytes());
        assertEquals(42, second.getPayloadBytes()[0]);
        assertFalse(first.isTextAvailable());
        assertEquals(12, first.getRows());
        assertEquals(26, first.getColumns());
        assertEquals(OptionalInt.of(999999), first.getEci());
        assertFalse(first.isGs1());
        assertEquals(2178, first.getCorrectedCodewords());
        assertEquals(OptionalInt.of(6), first.getMacro());
        assertEquals(OptionalInt.of(1), first.getSequenceIndex());
        assertEquals(OptionalInt.of(2), first.getSequenceCount());
        assertEquals(OptionalInt.of(64516), first.getSequenceFileId());
        assertTrue(first.isReaderProgramming());
        assertEquals(OptionalInt.of(2), first.getFnc1Position());
        assertEquals(OptionalInt.of(229), first.getApplicationIndicator());
        final DataMatrixDetails third = builder.payloadBytes(new byte[] {7}).rows(144).columns(144)
                .eci(0).gs1(true).fnc1Position(1)
                .applicationIndicator(OptionalInt.empty()).macro(OptionalInt.empty())
                .sequenceIndex(OptionalInt.empty()).sequenceCount(OptionalInt.empty())
                .sequenceFileId(OptionalInt.empty()).textAvailable(true)
                .readerProgramming(false).correctedCodewords(0).build();
        assertArrayEquals(new byte[] {7}, third.getPayloadBytes());
        assertTrue(third.isTextAvailable());
        assertTrue(third.isGs1());
        assertEquals(OptionalInt.of(0), third.getEci());
        assertEquals(third.getEci(), builder.eci(OptionalInt.of(0)).build().getEci());
        assertFalse(third.getMacro().isPresent());
        assertFalse(third.getSequenceIndex().isPresent());
        assertFalse(third.getSequenceCount().isPresent());
        assertFalse(third.getSequenceFileId().isPresent());
        assertFalse(third.getApplicationIndicator().isPresent());
        assertFalse(builder.eci(OptionalInt.empty()).build().getEci().isPresent());
        assertEquals(OptionalInt.of(0), third.getEci());
        assertEquals(-1, first.getPayloadBytes()[1]);
        assertEquals(12, first.getRows());
    }

    /** QR seeds and every optional header are configurable without changing earlier values. */
    @Test public void qrBuilderRetainsMetadataAndValidatesOptionalTuples() {
        final QRDetails.Builder builder = QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0);
        final QRDetails first = builder.build();
        final QRDetails second = builder.version(40).errorCorrection("H").mask(7)
                .correctedCodewords(3706).fnc1(OptionalInt.of(2)).applicationIndicator(OptionalInt.of(222))
                .sequenceIndex(OptionalInt.of(15)).sequenceCount(OptionalInt.of(16))
                .sequenceParity(OptionalInt.of(255)).build();
        assertEquals(1, first.getVersion());
        assertEquals("L", first.getErrorCorrection());
        assertEquals(0, first.getMask());
        assertEquals(0, first.getCorrectedCodewords());
        assertFalse(first.getFnc1().isPresent());
        assertFalse(first.getApplicationIndicator().isPresent());
        assertFalse(first.getSequenceIndex().isPresent());
        assertFalse(first.getSequenceCount().isPresent());
        assertFalse(first.getSequenceParity().isPresent());
        assertEquals(40, second.getVersion());
        assertEquals("H", second.getErrorCorrection());
        assertEquals(7, second.getMask());
        assertEquals(3706, second.getCorrectedCodewords());
        assertEquals(OptionalInt.of(2), second.getFnc1());
        assertEquals(OptionalInt.of(222), second.getApplicationIndicator());
        assertEquals(OptionalInt.of(15), second.getSequenceIndex());
        assertEquals(OptionalInt.of(16), second.getSequenceCount());
        assertEquals(OptionalInt.of(255), second.getSequenceParity());
        final QRDetails single = QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0)
                .fnc1(OptionalInt.of(2))
                .applicationIndicator(OptionalInt.of(0)).sequenceIndex(OptionalInt.of(0))
                .sequenceCount(OptionalInt.of(1)).sequenceParity(OptionalInt.of(0)).build();
        assertEquals(OptionalInt.of(0), single.getApplicationIndicator());
        assertEquals(OptionalInt.of(0), single.getSequenceIndex());
        assertEquals(OptionalInt.of(1), single.getSequenceCount());
        assertEquals(OptionalInt.of(0), single.getSequenceParity());
        for (final int version : new int[] {0, 41})
            invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, version, "L", 0).build(),
                    "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, null, 0).build(), "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "X", 0).build(), "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 8).build(), "invalid QR metadata");
        invalid(() -> builder.correctedCodewords(3707).build(), "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).fnc1(OptionalInt.of(1))
                .applicationIndicator(OptionalInt.of(0)).build(), "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).fnc1(OptionalInt.of(2))
                .applicationIndicator(OptionalInt.of(100)).build(), "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).fnc1(OptionalInt.of(2)).build(),
                "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0)
                .sequenceCount(OptionalInt.of(1)).build(),
                "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).sequenceCount(OptionalInt.of(2))
                .sequenceIndex(OptionalInt.of(2)).sequenceParity(OptionalInt.of(0)).build(),
                "invalid QR metadata");
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0)
                .sequenceIndex(OptionalInt.of(-1)).build(),
                "invalid QR metadata");
        final QRDetails.Builder nullFnc1 = QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0)
                .fnc1(null);
        assertThrows(NullPointerException.class, nullFnc1::build);
    }

    /** Distinguishes overlapping version numbers and enforces Micro-specific format legality. */
    @Test public void qrSubtypesValidatePhysicalFormatAndControlTuples() {
        final String error = "invalid QR metadata";
        final QRDetails.Builder reusable = QRDetails.builder(QrSubtype.MODEL_1, 14, "Q", 7);
        final QRDetails model1 = reusable.correctedCodewords(396).sequenceIndex(OptionalInt.of(0))
                .sequenceCount(OptionalInt.of(2)).sequenceParity(OptionalInt.of(255)).build();
        assertSame(QrSubtype.MODEL_1, model1.getSubtype());
        assertEquals(OptionalInt.of(2), model1.getSequenceCount());
        invalid(() -> reusable.version(15).build(), error);
        invalid(() -> reusable.version(14).correctedCodewords(397).build(), error);
        invalid(() -> reusable.correctedCodewords(0).fnc1(OptionalInt.of(1)).build(), error);
        assertSame(QrSubtype.MODEL_2, reusable.subtype(QrSubtype.MODEL_2).build().getSubtype());
        assertSame(QrSubtype.MODEL_1, model1.getSubtype());

        final String[][] levels = {{"DETECTION_ONLY"}, {"L", "M"}, {"L", "M"}, {"L", "M", "Q"}};
        final int[][] limits = {{0}, {5, 6}, {6, 8}, {8, 10, 14}};
        for (int v = 0; v < levels.length; v++) {
            final int version = v + 1;
            for (int i = 0; i < levels[v].length; i++) {
                final QRDetails.Builder micro = QRDetails.builder(QrSubtype.MICRO_QR, version,
                        levels[v][i], 3).correctedCodewords(limits[v][i]);
                final QRDetails detail = micro.build();
                assertSame(QrSubtype.MICRO_QR, detail.getSubtype());
                assertEquals(limits[v][i], detail.getCorrectedCodewords());
                final int tooMany = limits[v][i] + 1;
                invalid(() -> micro.correctedCodewords(tooMany).build(), error);
            }
        }
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 1, "L", 0).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 2, "DETECTION_ONLY", 0).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 3, "Q", 0).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 4, "H", 0).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 5, "M", 0).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 4, "L", 4).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MODEL_2, 1, "DETECTION_ONLY", 0).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 3, "M", 0)
                .fnc1(OptionalInt.of(1)).build(), error);
        invalid(() -> QRDetails.builder(QrSubtype.MICRO_QR, 4, "Q", 0)
                .sequenceIndex(OptionalInt.of(0)).sequenceCount(OptionalInt.of(2))
                .sequenceParity(OptionalInt.of(0)).build(), error);
        invalid(() -> QRDetails.builder(null, 1, "L", 0).build(), error);
    }

    /** PDF payload, ECI arrays and nested Macro arrays snapshot once per reusable build. */
    @Test public void pdfControlAndMacroArraysRemainOwned() {
        final byte[] bytes = {0, (byte) 255, 7};
        final int[] optional = {0, 928};
        final Pdf417Details.MacroDetails.Builder macroBuilder = Pdf417Details.MacroDetails
                .builder(0, "000899").lastSegment(true).optionalFields(optional);
        final Pdf417Details.MacroDetails macro = macroBuilder.build();
        final Pdf417Details.EciControl charset = Pdf417Details.EciControl.builder(0, 927, 26).build();
        final Pdf417Details.EciControl general = Pdf417Details.EciControl.builder(3, 926, 900).build();
        final Pdf417Details.EciControl[] controls = {charset, general};
        final Pdf417Details.Builder builder = Pdf417Details.builder(bytes,
                Pdf417Details.Variant.FULL, 6, 4).errorCorrectionLevel(OptionalInt.of(2))
                .errorCorrectionCodewords(8).correctedCodewords(8).eci(OptionalInt.of(26))
                .eciControls(controls).readerInitialization(true).macroDetails(Optional.of(macro));
        final Pdf417Details first = builder.build();
        bytes[0] = 42;
        controls[0] = Pdf417Details.EciControl.builder(0, 927, 3).build();
        optional[0] = 12;
        final Pdf417Details second = builder.eci(OptionalInt.of(3)).build();
        final Pdf417Details.MacroDetails laterMacro = macroBuilder.segmentIndex(1).fileId("001")
                .lastSegment(false).build();
        first.getPayloadBytes()[0] = 99;
        first.getEciControls()[0] = null;
        macro.getOptionalFields()[0] = 99;
        assertArrayEquals(new byte[] {0, (byte) 255, 7}, first.getPayloadBytes());
        assertEquals(42, second.getPayloadBytes()[0]);
        assertSame(charset, first.getEciControls()[0]);
        assertSame(general, first.getEciControls()[1]);
        assertEquals(3, second.getEciControls()[0].getAssignment());
        assertArrayEquals(new int[] {0, 928}, macro.getOptionalFields());
        assertArrayEquals(new int[] {12, 928}, laterMacro.getOptionalFields());
        assertEquals(0, macro.getSegmentIndex());
        assertEquals("000899", macro.getFileId());
        assertTrue(macro.isLastSegment());
        assertEquals(1, laterMacro.getSegmentIndex());
        assertEquals("001", laterMacro.getFileId());
        assertFalse(laterMacro.isLastSegment());
        assertSame(macro, first.getMacroDetails().get());
        assertEquals(0, charset.getOffset());
        assertEquals(927, charset.getControl());
        assertEquals(26, charset.getAssignment());
        assertEquals(Pdf417Details.Variant.FULL, first.getVariant());
        assertEquals(6, first.getRows());
        assertEquals(4, first.getColumns());
        assertEquals(OptionalInt.of(2), first.getErrorCorrectionLevel());
        assertEquals(8, first.getErrorCorrectionCodewords());
        assertEquals(8, first.getCorrectedCodewords());
        assertEquals(OptionalInt.of(26), first.getEci());
        assertTrue(first.isReaderInitialization());
        assertFalse(first.isTextAvailable());
        final Pdf417Details third = builder.payloadBytes(new byte[0])
                .variant(Pdf417Details.Variant.MICRO).rows(11).columns(1)
                .errorCorrectionLevel(OptionalInt.empty()).errorCorrectionCodewords(7).correctedCodewords(0)
                .eci(OptionalInt.empty()).eciControls(new Pdf417Details.EciControl[0])
                .readerInitialization(false).macroDetails(Optional.empty()).textAvailable(true).build();
        assertTrue(third.isTextAvailable());
        assertFalse(third.getMacroDetails().isPresent());
        assertFalse(third.getErrorCorrectionLevel().isPresent());
        assertFalse(third.getEci().isPresent());
        assertEquals(0, third.getEciControls().length);
        assertEquals(6, first.getRows());
    }

    /** A real zero level and empty Macro words differ from an absent fact. */
    @Test public void pdfLevelCharsetAndMacroPresenceAreIndependent() {
        final Pdf417Details.EciControl[] controls = {
            Pdf417Details.EciControl.builder(0, 925, 811799).build(),
            Pdf417Details.EciControl.builder(0, 926, 900).build()
        };
        final Pdf417Details.MacroDetails macro = Pdf417Details.MacroDetails.builder(0, "000").build();
        final Pdf417Details full = Pdf417Details.builder(new byte[0], Pdf417Details.Variant.FULL, 6, 4)
                .errorCorrectionLevel(OptionalInt.of(0)).errorCorrectionCodewords(2)
                .eciControls(controls).macroDetails(Optional.of(macro)).build();
        assertEquals(OptionalInt.of(0), full.getErrorCorrectionLevel());
        assertFalse(full.getEci().isPresent());
        assertArrayEquals(controls, full.getEciControls());
        final Pdf417Details.MacroDetails observed = full.getMacroDetails().get();
        assertEquals(0, observed.getSegmentIndex());
        assertEquals("000", observed.getFileId());
        assertEquals(0, observed.getOptionalFields().length);
        assertFalse(pdf(Pdf417Details.Variant.MICRO).build().getErrorCorrectionLevel().isPresent());
    }

    /** Existing ECC200 bounds and consistent optional headers remain enforced. */
    @Test public void dataMatrixMetadataBoundariesRejectContradictions() {
        final String message = "invalid Data Matrix metadata";
        invalid(() -> DataMatrixDetails.builder(null, 10, 10).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[4097], 10, 10).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 9, 9).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 18, 8).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .eci(OptionalInt.of(1000000)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .eci(OptionalInt.of(-1)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .eci(OptionalInt.of(-2)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .correctedCodewords(2179).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .macro(OptionalInt.of(4)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10).gs1(true).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .fnc1Position(OptionalInt.of(1)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .fnc1Position(OptionalInt.of(2)).applicationIndicator(OptionalInt.of(65)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10)
                .sequenceIndex(OptionalInt.of(0)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10).sequenceIndex(OptionalInt.of(0))
                .sequenceCount(OptionalInt.of(1)).sequenceFileId(OptionalInt.of(1)).build(), message);
        invalid(() -> DataMatrixDetails.builder(new byte[0], 10, 10).sequenceIndex(OptionalInt.of(0))
                .sequenceCount(OptionalInt.of(2)).sequenceFileId(OptionalInt.of(64517)).build(), message);
        assertEquals(4096, DataMatrixDetails.builder(new byte[4096], 8, 18)
                .fnc1Position(OptionalInt.of(2)).applicationIndicator(OptionalInt.of(66))
                .macro(OptionalInt.of(5)).build().getPayloadBytes().length);
    }

    /** PDF layout, correction, ECI ordering and Macro identities preserve established errors. */
    @Test public void pdfMetadataBoundariesRejectContradictions() {
        final String message = "invalid PDF417 metadata";
        invalid(() -> Pdf417Details.builder(new byte[0], Pdf417Details.Variant.FULL, 6, 4)
                .build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).errorCorrectionCodewords(7).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).correctedCodewords(9).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).rows(3).columns(3).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).rows(90).columns(30).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.MICRO).errorCorrectionLevel(OptionalInt.of(0))
                .build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.MICRO).errorCorrectionLevel(OptionalInt.of(-1))
                .build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.MICRO).errorCorrectionCodewords(8).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).variant(null).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).payloadBytes(null).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).payloadBytes(new byte[4097]).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).eciControls(null).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).eciControls(
                new Pdf417Details.EciControl[] {null}).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).eci(OptionalInt.of(26)).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).eci(OptionalInt.of(-1)).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).eciControls(
                new Pdf417Details.EciControl[] {Pdf417Details.EciControl.builder(1, 927, 26).build()})
                .eci(OptionalInt.of(26)).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).payloadBytes(new byte[2]).eci(OptionalInt.of(26))
                .eciControls(new Pdf417Details.EciControl[] {
                    Pdf417Details.EciControl.builder(2, 927, 3).build(),
                    Pdf417Details.EciControl.builder(1, 927, 26).build()}).build(), message);
        invalid(() -> pdf(Pdf417Details.Variant.FULL).textAvailable(true).eciControls(
                new Pdf417Details.EciControl[] {Pdf417Details.EciControl.builder(0, 926, 900).build()})
                .build(), message);
        invalid(() -> Pdf417Details.EciControl.builder(-1, 927, 26).build(), message);
        invalid(() -> Pdf417Details.EciControl.builder(0, 927, 900).build(), message);
        invalid(() -> Pdf417Details.EciControl.builder(0, 926, 899).build(), message);
        invalid(() -> Pdf417Details.EciControl.builder(0, 925, 811800).build(), message);
        invalid(() -> Pdf417Details.EciControl.builder(0, 924, 0).build(), message);
        invalid(() -> Pdf417Details.MacroDetails.builder(-1, "000").build(), message);
        invalid(() -> Pdf417Details.MacroDetails.builder(99999, "000").build(), message);
        for (final String fileId : new String[] {null, "", "00", "900", "00x"})
            invalid(() -> Pdf417Details.MacroDetails.builder(0, fileId).build(), message);
        invalid(() -> Pdf417Details.MacroDetails.builder(0, "000").optionalFields(null)
                .build(), message);
        invalid(() -> Pdf417Details.MacroDetails.builder(0, "000")
                .optionalFields(new int[] {929}).build(), message);
        invalid(() -> Pdf417Details.MacroDetails.builder(0, "000")
                .optionalFields(new int[929]).build(), message);
        assertEquals(99998, Pdf417Details.MacroDetails.builder(99998, "899").build()
                .getSegmentIndex());
    }

    /** Execution counts use the same validation for simple constructors and builder reuse. */
    @Test public void executionBuilderSnapshotsAndValidatesCounts() {
        final ExecutionInfo.Builder builder = ExecutionInfo.builder(1, 1);
        final ExecutionInfo first = builder.build();
        final ExecutionInfo second = builder.availableCpus(4).participantLimit(3)
                .poolHelpers(3).participantsUsed(3).peakParticipants(2).build();
        assertEquals(1, first.getAvailableCpus());
        assertEquals(1, first.getParticipantLimit());
        assertEquals(0, first.getPoolHelpers());
        assertEquals(0, first.getParticipantsUsed());
        assertEquals(0, first.getPeakParticipants());
        assertEquals(4, second.getAvailableCpus());
        assertEquals(3, second.getParticipantLimit());
        assertEquals(3, second.getPoolHelpers());
        assertEquals(3, second.getParticipantsUsed());
        assertEquals(2, second.getPeakParticipants());
        invalid(() -> ExecutionInfo.builder(0, 1).build(), "invalid execution facts");
        invalid(() -> ExecutionInfo.builder(1, 0).build(), "invalid execution facts");
        invalid(() -> ExecutionInfo.builder(1, 2).build(), "invalid execution facts");
        invalid(() -> ExecutionInfo.builder(1, 1).poolHelpers(1).build(), "invalid execution facts");
        invalid(() -> ExecutionInfo.builder(2, 1).participantsUsed(2).build(),
                "invalid execution facts");
        invalid(() -> ExecutionInfo.builder(2, 1).peakParticipants(1).build(),
                "invalid execution facts");
        invalid(() -> ExecutionInfo.builder(2, 1).poolHelpers(-1).build(), "invalid execution facts");
    }

    /** Result lists own snapshots, reject mutation, and preserve caller-supplied facts verbatim. */
    @Test public void resultListsAndReusableBuildersDoNotPublishLiveViews() {
        final Barcode value = barcode(Symbology.QR_CODE,
                QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).build(), Optional.of(""));
        final Region region = new Region(0, 0, 10, 4, CORNERS);
        final List<Barcode> barcodes = new ArrayList<Barcode>();
        final List<Region> regions = new ArrayList<Region>();
        barcodes.add(value);
        regions.add(region);
        final ExecutionInfo facts = execution();
        final DecodingResult.Builder decodedBuilder = DecodingResult.builder(true,
                LocalizationStop.WORK_LIMIT, facts).barcodes(barcodes).elapsedMs(12.5)
                .localizationMs(7.5);
        final LocalizationResult.Builder localizedBuilder = LocalizationResult.builder(false,
                LocalizationStop.COMPLETE, facts).regions(regions).elapsedMs(3.5);
        final DecodingResult firstDecoded = decodedBuilder.build();
        final LocalizationResult firstLocalized = localizedBuilder.build();
        barcodes.clear();
        regions.clear();
        assertEquals(1, firstDecoded.getBarcodes().size());
        assertEquals(1, firstLocalized.getRegions().size());
        assertSame(value, firstDecoded.getBarcodes().get(0));
        assertSame(region, firstLocalized.getRegions().get(0));
        assertTrue(firstDecoded.isComplete());
        assertFalse(firstLocalized.isComplete());
        assertEquals(Optional.of(LocalizationStop.WORK_LIMIT), firstDecoded.getStopReason());
        assertEquals(Optional.of(LocalizationStop.COMPLETE), firstLocalized.getStopReason());
        assertEquals(12.5, firstDecoded.getElapsedMs(), 0);
        assertEquals(7.5, firstDecoded.getLocalizationMs(), 0);
        assertEquals(3.5, firstLocalized.getElapsedMs(), 0);
        assertSame(facts, firstDecoded.getExecution());
        assertSame(facts, firstLocalized.getExecution());
        assertThrows(UnsupportedOperationException.class,
                () -> firstDecoded.getBarcodes().clear());
        assertThrows(UnsupportedOperationException.class,
                () -> firstLocalized.getRegions().add(region));
        final ExecutionInfo different = ExecutionInfo.builder(1, 1).build();
        final DecodingResult secondDecoded = decodedBuilder.complete(false).stopReason(Optional.empty())
                .execution(different).elapsedMs(-1).localizationMs(Double.NaN).build();
        final LocalizationResult secondLocalized = localizedBuilder.complete(true).stopReason(Optional.empty())
                .execution(different).elapsedMs(Double.POSITIVE_INFINITY).build();
        assertTrue(secondDecoded.getBarcodes().isEmpty());
        assertTrue(secondLocalized.getRegions().isEmpty());
        assertFalse(secondDecoded.isComplete());
        assertTrue(secondLocalized.isComplete());
        assertFalse(secondDecoded.getStopReason().isPresent());
        assertFalse(secondLocalized.getStopReason().isPresent());
        assertSame(different, secondDecoded.getExecution());
        assertSame(different, secondLocalized.getExecution());
        assertEquals(-1, secondDecoded.getElapsedMs(), 0);
        assertTrue(Double.isNaN(secondDecoded.getLocalizationMs()));
        assertEquals(Double.POSITIVE_INFINITY, secondLocalized.getElapsedMs(), 0);
        assertEquals(1, firstDecoded.getBarcodes().size());
        assertEquals(1, firstLocalized.getRegions().size());
        assertEquals(0, DecodingResult.builder(false, Optional.of(LocalizationStop.DEADLINE), facts)
                .build().getElapsedMs(), 0);
        assertEquals(0, LocalizationResult.builder(true, Optional.of(LocalizationStop.COMPLETE), facts)
                .build().getElapsedMs(), 0);
        assertEquals(Optional.of(LocalizationStop.DEADLINE),
                decodedBuilder.stopReason(LocalizationStop.DEADLINE).build().getStopReason());
        assertEquals(Optional.of(LocalizationStop.COMPLETE),
                localizedBuilder.stopReason(LocalizationStop.COMPLETE).build().getStopReason());
        assertThrows(NullPointerException.class, () -> decodedBuilder.barcodes(null).build());
        assertThrows(NullPointerException.class, () -> localizedBuilder.regions(null).build());
        assertThrows(NullPointerException.class,
                () -> DecodingResult.builder(false, Optional.empty(), facts)
                        .barcodes(Arrays.asList((Barcode) null)).build());
        assertThrows(NullPointerException.class,
                () -> LocalizationResult.builder(false, Optional.empty(), facts)
                        .regions(Arrays.asList((Region) null)).build());
        assertThrows(NullPointerException.class,
                () -> DecodingResult.builder(false, Optional.empty(), null).build());
        assertThrows(NullPointerException.class,
                () -> LocalizationResult.builder(false, Optional.empty(), null).build());
        final DecodingResult.Builder nullDecodeStop = DecodingResult.builder(
                false, (Optional<LocalizationStop>) null, facts);
        final LocalizationResult.Builder nullLocateStop = LocalizationResult.builder(
                false, (Optional<LocalizationStop>) null, facts);
        assertThrows(NullPointerException.class, nullDecodeStop::build);
        assertThrows(NullPointerException.class, nullLocateStop::build);
    }

    /** Aztec public builders and copied JNI packets enforce the same bounded, ordered evidence. */
    @Test public void aztecMetadataIsDefensiveAndRejectsMalformedPackets() {
        final byte[] payload = {0, (byte) 255, 65, 0};
        final byte[] id = {0, (byte) 254};
        final AztecDetails.EciControl[] controls = {
            AztecDetails.EciControl.builder(0, 3).build(), AztecDetails.EciControl.builder(0, 26).build(),
            AztecDetails.EciControl.builder(4, 999999).build()
        };
        final AztecDetails.Builder builder = AztecDetails.builder(payload, true, 1, 7)
                .textAvailable(false).eciControls(controls).sequenceIndex(1)
                .sequenceCount(2).sequenceIdBytes(id);
        final AztecDetails first = builder.build();
        final AztecDetails wrapped = builder.sequenceIdBytes(Optional.of(id)).build();
        payload[0] = 1;
        id[1] = 2;
        controls[0] = null;
        first.getPayloadBytes()[1] = 0;
        first.getSequenceIdBytes().get()[1] = 0;
        first.getEciControls()[1] = null;
        assertArrayEquals(new byte[] {0, (byte) 255, 65, 0}, first.getPayloadBytes());
        assertArrayEquals(new byte[] {0, (byte) 254}, first.getSequenceIdBytes().get());
        assertArrayEquals(first.getSequenceIdBytes().get(), wrapped.getSequenceIdBytes().get());
        assertEquals(OptionalInt.of(1), first.getSequenceIndex());
        assertEquals(OptionalInt.of(2), first.getSequenceCount());
        assertEquals(26, first.getEciControls()[1].getAssignment());
        assertEquals(999999, first.getEciControls()[2].getAssignment());
        invalid(builder::build, "invalid Aztec evidence");
        invalid(() -> AztecDetails.builder(new byte[8192], true, 1, 7)
                .sequenceIndex(OptionalInt.of(1)).sequenceCount(OptionalInt.of(2))
                .sequenceIdBytes(Optional.of(new byte[1])).build(), "invalid Aztec evidence");
        invalid(() -> AztecDetails.builder(payload, true, 5, 1).build(), "invalid Aztec evidence");
        invalid(() -> AztecDetails.builder(payload, true, 1, 15).build(), "invalid Aztec evidence");
        invalid(() -> AztecDetails.builder(payload, false, 32, 1).readerInitialization(true).build(),
                "invalid Aztec evidence");
        invalid(() -> AztecDetails.builder(payload, true, 1, 7).sequenceCount(OptionalInt.of(2))
                .build(), "invalid Aztec evidence");
        invalid(() -> AztecDetails.builder(payload, true, 1, 7).sequenceIdBytes(Optional.of(id))
                .build(), "invalid Aztec evidence");
        invalid(() -> AztecDetails.builder(payload, true, 1, 7).sequenceIdBytes(id)
                .build(), "invalid Aztec evidence");
        final AztecDetails withoutId = builder.eciControls(new AztecDetails.EciControl[0])
                .sequenceIndex(OptionalInt.of(0)).sequenceIdBytes(Optional.empty()).build();
        assertEquals(OptionalInt.of(0), withoutId.getSequenceIndex());
        assertEquals(OptionalInt.of(2), withoutId.getSequenceCount());
        assertFalse(withoutId.getSequenceIdBytes().isPresent());
        invalid(() -> builder.sequenceIdBytes(Optional.of(new byte[0])).build(), "invalid Aztec evidence");
        invalid(() -> builder.sequenceIdBytes(new byte[0]).build(), "invalid Aztec evidence");
        assertThrows(NullPointerException.class, () -> builder.sequenceIdBytes((byte[]) null));
        assertThrows(NullPointerException.class,
                () -> builder.sequenceIdBytes((Optional<byte[]>) null).build());
        final AztecDetails standalone = builder.sequenceIndex(OptionalInt.empty())
                .sequenceCount(OptionalInt.empty()).sequenceIdBytes(Optional.empty()).build();
        assertFalse(standalone.getSequenceIndex().isPresent());
        assertFalse(standalone.getSequenceCount().isPresent());
        assertFalse(standalone.getSequenceIdBytes().isPresent());
        invalid(() -> AztecDetails.EciControl.builder(0, 1_000_000).build(), "invalid Aztec evidence");

        final int[] empty = new int[0];
        final byte[] noId = new byte[0];
        final int[] valid = {0, 1, 1, 7, 1, 2, 2, 0, 0, -1, 0, 1, 26, 4, 27};
        for (final int[] change : new int[][] {{0, 2}, {1, -1}, {6, 1665}, {7, 2},
                {8, -1}, {9, -2}, {10, 28}, {11, 5}, {13, 0}, {14, -1}}) {
            final int[] wire = valid.clone();
            wire[change[0]] = change[1];
            nativeFailure(() -> newOutput().barcode("", "AZTEC",
                    0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty, payload, null, null, wire, noId,
                    null, null, null, null, null, null, null, null, 0, 0, 0),
                    IllegalArgumentException.class, "invalid Aztec evidence");
        }
        nativeFailure(() -> newOutput().barcode("4004282542797", "CODE_128",
                0, 0, 10, 4, CORNERS, 2, 3, 0, empty, empty, payload, null, null, valid, noId,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> newOutput().barcode("", "AZTEC",
                0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty, payload, null, null, null, noId,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
    }

    /** MaxiCode carrier fields are exact, and both construction paths validate counted evidence. */
    @Test public void maxicodeMetadataIsDefensiveAndRejectsMalformedPackets() {
        final byte[] payload = {0, (byte) 255, 29};
        final MaxiCodeDetails.EciControl[] controls = {MaxiCodeDetails.EciControl.builder(0, 27).build(),
            MaxiCodeDetails.EciControl.builder(3, 3).build()};
        final MaxiCodeDetails.Builder builder = MaxiCodeDetails.builder(payload, 3)
                .postalCode(Optional.of("AB12  ")).countryCode(Optional.of("008"))
                .serviceClass(Optional.of("007"))
                .textAvailable(false).primaryCorrectedCodewords(10).secondaryCorrectedCodewords(40)
                .sequenceIndex(OptionalInt.of(7)).sequenceCount(OptionalInt.of(8)).eciControls(controls);
        final MaxiCodeDetails first = builder.build();
        payload[0] = 1;
        controls[0] = MaxiCodeDetails.EciControl.builder(0, 28).build();
        final MaxiCodeDetails next = builder.build();
        first.getPayloadBytes()[1] = 0;
        first.getEciControls()[0] = null;
        assertArrayEquals(new byte[] {0, (byte) 255, 29}, first.getPayloadBytes());
        assertArrayEquals(new byte[] {1, (byte) 255, 29}, next.getPayloadBytes());
        assertEquals(27, first.getEciControls()[0].getAssignment());
        assertEquals(28, next.getEciControls()[0].getAssignment());
        assertEquals(Optional.of("AB12  "), first.getPostalCode());
        assertEquals(Optional.of("008"), first.getCountryCode());
        assertEquals(Optional.of("007"), first.getServiceClass());
        assertEquals(10, first.getPrimaryCorrectedCodewords());
        assertEquals(40, first.getSecondaryCorrectedCodewords());
        assertEquals(OptionalInt.of(7), first.getSequenceIndex());
        assertEquals(OptionalInt.of(8), first.getSequenceCount());
        assertFalse(first.isTextAvailable());
        final MaxiCodeDetails mode2 = MaxiCodeDetails.builder(payload, 2)
                .postalCode(Optional.of("001234567")).countryCode(Optional.of("008"))
                .serviceClass(Optional.of("007")).build();
        assertEquals(Optional.of("001234567"), mode2.getPostalCode());
        assertEquals(Optional.of("008"), mode2.getCountryCode());
        assertEquals(Optional.of("007"), mode2.getServiceClass());
        final MaxiCodeDetails mode4 = MaxiCodeDetails.builder(payload, 4).build();
        assertFalse(mode4.getPostalCode().isPresent());
        assertFalse(mode4.getCountryCode().isPresent());
        assertFalse(mode4.getServiceClass().isPresent());
        assertFalse(mode4.getSequenceIndex().isPresent());
        assertFalse(mode4.getSequenceCount().isPresent());
        assertEquals(56, MaxiCodeDetails.builder(new byte[144], 5)
                .secondaryCorrectedCodewords(56).build().getSecondaryCorrectedCodewords());
        final String message = "invalid MaxiCode evidence";
        invalid(() -> builder.postalCode(Optional.of("ab12  ")).build(), message);
        invalid(() -> builder.postalCode(Optional.of("AB12! ")).build(), message);
        invalid(() -> builder.postalCode(Optional.of("AB12  ")).countryCode(Optional.of("08")).build(),
                message);
        invalid(() -> builder.countryCode(Optional.empty()).build(), message);
        invalid(() -> MaxiCodeDetails.builder(payload, 2).postalCode(Optional.of("１２３"))
                .countryCode(Optional.of("008")).serviceClass(Optional.of("007")).build(), message);
        invalid(() -> MaxiCodeDetails.builder(payload, 4).serviceClass(Optional.of("007")).build(), message);
        invalid(() -> MaxiCodeDetails.builder(payload, 4).sequenceIndex(OptionalInt.of(0)).build(), message);
        invalid(() -> MaxiCodeDetails.builder(new byte[145], 4).build(), message);
        invalid(() -> MaxiCodeDetails.builder(payload, 6)
                .eciControls(new MaxiCodeDetails.EciControl[145]).build(), message);
        invalid(() -> MaxiCodeDetails.builder(payload, 4).eciControls(
                new MaxiCodeDetails.EciControl[] {MaxiCodeDetails.EciControl.builder(0, 27).build()}).build(),
                message);
        invalid(() -> MaxiCodeDetails.EciControl.builder(0, 1000000).build(), message);

        final int[] empty = new int[0];
        final int[] valid = {0, 5, 10, 56, 1, 2, 2, 0, 27, 3, 999999};
        for (final int[] change : new int[][] {{0, 2}, {1, 1}, {1, 4}, {2, 11}, {3, 57},
                {4, -1}, {4, -2}, {5, 1}, {5, 0}, {5, 9}, {6, 3}, {6, 145}, {7, 4}, {10, -1}}) {
            final int[] wire = valid.clone();
            wire[change[0]] = change[1];
            nativeFailure(() -> newOutput().barcode("", "MAXICODE",
                    0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty, payload, null, null, null,
                    null, wire, null, null, null, null, null, null, null, 0, 0, 0),
                    IllegalArgumentException.class, message);
        }
        nativeFailure(() -> newOutput().barcode("", "MAXICODE",
                0, 0, 10, 4, CORNERS, 2, 0, 0, empty, empty, payload, null, null, null,
                null, valid, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> newOutput().barcode("4004282542797", "CODE_128",
                0, 0, 10, 4, CORNERS, 2, 3, 0, empty, empty, payload, null, null, null,
                null, valid, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
    }

    /** Public DataBar construction retains physical evidence, boundaries and exact extra bytes. */
    @Test public void dataBarValidatesRequiredTextLinkageAndCountedPackets() {
        final String error = "invalid DataBar evidence";
        final String primary = "10ABC";
        final String fixed = "0113112345678906";
        final DataBarDetails.Layout expanded = DataBarDetails.Layout.EXPANDED;
        final DataBarDetails.Layout limited = DataBarDetails.Layout.LIMITED;
        final DataBarDetails.Linkage ccA = DataBarDetails.Linkage.CC_A;
        final DataBarDetails.Linkage ccB = DataBarDetails.Linkage.CC_B;
        final DataBarDetails.Linkage unread = DataBarDetails.Linkage.LINKED_UNREAD;
        final byte[] tail = {0, (byte) 255, 29};
        final DataBarDetails.Packet element = DataBarDetails.Packet.builder("]e1",
                new byte[] {'2', '1', 'X'}).build();
        final DataBarDetails.Packet escaped = DataBarDetails.Packet.builder("]e2", tail).build();
        final List<DataBarDetails.Packet> packets = new ArrayList<DataBarDetails.Packet>();
        packets.add(element);
        packets.add(escaped);
        final DataBarDetails.Builder builder = DataBarDetails.builder(expanded, 1, ccB, 5)
                .secondaryOffset(OptionalInt.of(6)).extraPackets(packets).votes(3).scanlines(21);
        final DataBarDetails details = builder.build();
        packets.clear();
        tail[1] = 42;
        details.getExtraPackets().get(1).getBytes()[1] = 0;
        assertArrayEquals(new byte[] {0, (byte) 255, 29},
                details.getExtraPackets().get(1).getBytes());
        assertEquals("]e1", details.getExtraPackets().get(0).getIdentifier());
        assertThrows(UnsupportedOperationException.class, details.getExtraPackets()::clear);
        assertTrue(builder.build().getExtraPackets().isEmpty());
        assertEquals(3, details.getVotes());
        assertEquals(21, details.getScanlines());

        final char[] extension = new char[504];
        Arrays.fill(extension, 'Z');
        final String longText = primary + "\u001d21" + new String(extension);
        assertEquals(512, longText.length());
        assertEquals(Optional.of(longText),
                barcode(Symbology.GS1_DATABAR, details, Optional.of(longText)).getText());
        assertThrows(IllegalStateException.class,
                () -> barcode(Symbology.GS1_DATABAR, details, Optional.of(longText + "X")));
        for (final String text : new String[] {primary + "X21123", primary + "\u001d21é",
                primary + "\u001d\u001d21123", primary + "\u001d21123\u001d"}) {
            invalid(() -> barcode(Symbology.GS1_DATABAR, details, Optional.of(text)), error);
        }

        final DataBarDetails fixedComplete = DataBarDetails.builder(limited, 1, ccA, 16)
                .secondaryOffset(OptionalInt.of(16)).build();
        final String fixedCompleteText = fixed + "1701061510A123456";
        assertEquals(Optional.of(fixedCompleteText), barcode(Symbology.GS1_DATABAR,
                fixedComplete, Optional.of(fixedCompleteText)).getText());
        final String literalSecondary = fixed + "(21)2D-data";
        assertEquals(Optional.of(literalSecondary), barcode(Symbology.GS1_DATABAR,
                fixedComplete, Optional.of(literalSecondary)).getText());
        invalid(() -> barcode(Symbology.GS1_DATABAR, fixedComplete, Optional.of(fixed)), error);
        invalid(() -> barcode(Symbology.GS1_DATABAR,
                DataBarDetails.builder(limited, 1, ccA, 16).secondaryOffset(OptionalInt.of(17))
                        .build(), Optional.of(fixed + "\u001d21123")), error);
        final DataBarDetails verifiedEmpty = DataBarDetails.builder(limited, 1, ccA, 16)
                .secondaryOffset(OptionalInt.of(16)).extraPackets(Collections.singletonList(element))
                .build();
        assertEquals(Optional.of(fixed), barcode(Symbology.GS1_DATABAR, verifiedEmpty,
                Optional.of(fixed)).getText());
        assertEquals(OptionalInt.of(16), verifiedEmpty.getSecondaryOffset());

        final DataBarDetails primaryOnly = DataBarDetails.builder(limited, 1, unread, 16).build();
        assertEquals(OptionalInt.empty(), primaryOnly.getSecondaryOffset());
        assertTrue(primaryOnly.getExtraPackets().isEmpty());
        assertEquals(Optional.of(fixed), barcode(Symbology.GS1_DATABAR, primaryOnly,
                Optional.of(fixed)).getText());
        invalid(() -> Barcode.builder(Symbology.GS1_DATABAR, primaryOnly).corners(CORNERS).build(),
                "invalid barcode evidence");
        invalid(() -> barcode(Symbology.GS1_DATABAR, primaryOnly, Optional.empty()),
                "invalid barcode evidence");
        invalid(() -> barcode(Symbology.GS1_DATABAR, primaryOnly,
                Optional.of("0113112345678907")), error);
        invalid(() -> barcode(Symbology.GS1_DATABAR, primaryOnly,
                Optional.of("0123112345678903")), error);
        invalid(() -> barcode(Symbology.GS1_DATABAR, primaryOnly,
                Optional.of(fixedCompleteText)), error);
        invalid(() -> DataBarDetails.builder(limited, 2, unread, 16).build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, unread, 15).build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, unread, 16).votes(1).build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, unread, 16).scanlines(22).build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, unread, 16)
                .secondaryOffset(OptionalInt.of(0)).build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, unread, 16)
                .extraPackets(Collections.singletonList(element)).build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, ccA, 16).build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, ccA, 16)
                .secondaryOffset(OptionalInt.of(16)).extraPackets(Collections.singletonList(escaped))
                .build(), error);
        invalid(() -> DataBarDetails.builder(limited, 1, ccB, 16)
                .secondaryOffset(OptionalInt.of(16)).extraPackets(Arrays.asList(escaped, element))
                .build(), error);
        invalid(() -> DataBarDetails.Packet.builder("]e0", new byte[0]).build(), error);
        invalid(() -> DataBarDetails.Packet.builder("]e1", new byte[] {'2', '1', (byte) 255}).build(), error);
        invalid(() -> DataBarDetails.Packet.builder("]e2", new byte[385]).build(), error);
        final List<DataBarDetails.Packet> capacity = new ArrayList<DataBarDetails.Packet>(
                Collections.nCopies(53, element));
        capacity.add(DataBarDetails.Packet.builder("]e2", new byte[225]).build());
        assertEquals(54, builder.extraPackets(capacity).build().getExtraPackets().size());
        capacity.set(53, DataBarDetails.Packet.builder("]e2", new byte[226]).build());
        invalid(builder::build, error);
        capacity.set(53, element);
        capacity.add(escaped);
        invalid(builder::build, error);
    }

    private static void dataBarCallback(final NativeResultAssembly output, final String text,
            final String format, final int votes, final int scanlines, final int[] wire,
            final byte[] bytes) {
        final int[] empty = new int[0];
        output.barcode(text, format, 0, 0, 10, 4, CORNERS, votes, scanlines, 0, empty, empty,
                new byte[0], null, null, null, null, null, null, null, null, wire, bytes, null, null,
                0, 0, 0);
    }

    /** JNI span ingress rejects malformed/foreign metadata and publishes independent packet bytes. */
    @Test public void nativeDataBarPacketSpansAreCountedAndOwned() {
        final String primary = "0113112345678906";
        final String format = "GS1_DATABAR";
        final String error = "invalid DataBar evidence";
        final int[] wire = {4, 1, 3, 16, 16, 1, 0, 3, 2, 3, 3};
        final byte[] bytes = {'2', '1', 'X', 0, (byte) 255, 29};
        for (final int[] change : new int[][] {{0, -1}, {0, 8}, {1, 2}, {2, -1}, {2, 2},
                {3, 15}, {4, 0}, {4, 17}, {5, 0}, {5, 2}, {6, 1}, {7, 2}, {7, -1},
                {8, 1}, {9, 2}, {10, 2}, {10, Integer.MAX_VALUE}}) {
            final int[] malformed = wire.clone();
            malformed[change[0]] = change[1];
            nativeFailure(() -> dataBarCallback(newOutput(), primary, format,
                    2, 3, malformed, bytes), IllegalArgumentException.class, error);
        }
        nativeFailure(() -> dataBarCallback(newOutput(), primary, format,
                2, 3, Arrays.copyOf(wire, wire.length - 1), bytes),
                IllegalArgumentException.class, error);
        nativeFailure(() -> dataBarCallback(newOutput(), primary, format,
                1, 0, wire, bytes), IllegalArgumentException.class, error);
        nativeFailure(() -> dataBarCallback(newOutput(), primary, format,
                2, 3, wire, null), IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> dataBarCallback(newOutput(), primary, format,
                2, 3, null, bytes), IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> dataBarCallback(newOutput(), "4004282542797",
                "CODE_128", 2, 3, wire, bytes), IllegalArgumentException.class,
                "invalid barcode evidence");
        assertThrows(IllegalStateException.class, () -> dataBarCallback(newOutput(),
                null, format, 2, 3, wire, bytes));
        final NativeResultAssembly output = newOutput();
        dataBarCallback(output, primary, format, 3, 4, wire, bytes);
        Arrays.fill(wire, -1);
        Arrays.fill(bytes, (byte) 9);
        output.finish(true, 0, 0, 1, 1, 0, 0, 0);
        final Barcode barcode = output.decoding(System.nanoTime(), OptionalLong.empty())
                .getBarcodes().get(0);
        final DataBarDetails details = (DataBarDetails) barcode.getDetails();
        assertEquals(Optional.of(primary), barcode.getText());
        assertEquals(DataBarDetails.Layout.LIMITED, details.getLayout());
        assertEquals(DataBarDetails.Linkage.CC_B, details.getLinkage());
        assertEquals(OptionalInt.of(16), details.getSecondaryOffset());
        assertEquals(3, details.getVotes());
        assertEquals(4, details.getScanlines());
        assertEquals(2, details.getExtraPackets().size());
        assertArrayEquals(new byte[] {'2', '1', 'X'}, details.getExtraPackets().get(0).getBytes());
        assertEquals("]e2", details.getExtraPackets().get(1).getIdentifier());
        assertArrayEquals(new byte[] {0, (byte) 255, 29},
                details.getExtraPackets().get(1).getBytes());
    }

    /** Native result ingress honors the request even when CC-B adds no visible text. */
    @Test public void dataBarPrimaryOnlyRequestRejectsCompletedComponents() {
        final SelectionWords words = selectionWords(DataBarOptions.builder()
                .readLinkedComponent(false).build());
        final NativeResultAssembly output = NativeResultAssembly.create(words);
        final String primary = "0113112345678906";
        final String format = "GS1_DATABAR";
        nativeFailure(() -> dataBarCallback(output, primary + "21X", format, 2, 3,
                new int[] {4, 1, 2, 16, 16}, new byte[0]), IllegalArgumentException.class,
                "invalid barcode evidence");
        nativeFailure(() -> dataBarCallback(output, primary, format, 2, 3,
                new int[] {4, 1, 3, 16, 16, 1, 0, 3}, new byte[] {'2', '1', 'X'}),
                IllegalArgumentException.class, "invalid barcode evidence");
        for (final int linkage : new int[] {0, 1}) {
            dataBarCallback(output, primary, format, 2, 3,
                    new int[] {4, 1, linkage, 16, 0}, new byte[0]);
        }
        output.finish(true, 0, 0, 1, 1, 0, 0, 0);
        final List<Barcode> records = output.decoding(System.nanoTime(), OptionalLong.empty())
                .getBarcodes();
        assertEquals(2, records.size());
        assertEquals(DataBarDetails.Linkage.STANDALONE,
                ((DataBarDetails) records.get(0).getDetails()).getLinkage());
        final DataBarDetails unread = (DataBarDetails) records.get(1).getDetails();
        assertEquals(DataBarDetails.Linkage.LINKED_UNREAD, unread.getLinkage());
        assertFalse(unread.getSecondaryOffset().isPresent());
        assertTrue(unread.getExtraPackets().isEmpty());
    }

    /** DotCode validates strict text, retains opaque bytes and snapshots ordered controls. */
    @Test public void dotCodeDetailsPreserveExactBytesAndStrictPresentation() {
        final byte[] bytes = {65, 0, (byte) 233, (byte) 240, (byte) 159, (byte) 152, (byte) 128};
        final AztecDetails.EciControl[] eci = {AztecDetails.EciControl.builder(2, 811799).build(),
            AztecDetails.EciControl.builder(2, 3).build(), AztecDetails.EciControl.builder(3, 26).build(),
            AztecDetails.EciControl.builder(7, 899).build()};
        final DotCodeDetails.Builder builder = DotCodeDetails.builder(bytes, 15, 16, 3)
                .eciControls(eci).sequenceIndex(OptionalInt.of(35)).sequenceCount(OptionalInt.of(35))
                .correctedCodewords(6).gs1(true);
        final DotCodeDetails details = builder.build();
        final String exactText = "A\0é😀";
        assertTrue(details.isGs1());
        assertFalse(details.isReaderProgramming());
        assertEquals(OptionalInt.of(35), details.getSequenceIndex());
        assertEquals(OptionalInt.of(35), details.getSequenceCount());
        assertEquals(6, details.getCorrectedCodewords());
        assertEquals(Optional.of(exactText), barcode(Symbology.DOTCODE,
                details, Optional.of(exactText)).getText());
        bytes[0] = 66;
        eci[0] = AztecDetails.EciControl.builder(2, 27).build();
        details.getPayloadBytes()[1] = 99;
        details.getEciControls()[1] = null;
        assertEquals(811799, details.getEciControls()[0].getAssignment());
        assertEquals(3, details.getEciControls()[1].getAssignment());
        assertEquals(65, details.getPayloadBytes()[0]);
        assertEquals(0, details.getPayloadBytes()[1]);
        assertEquals(66, builder.build().getPayloadBytes()[0]);
        final String error = "invalid barcode evidence";
        invalid(() -> barcode(Symbology.DOTCODE, details, Optional.of("A\0é?")), error);
        invalid(() -> barcode(Symbology.DOTCODE, details, Optional.empty()), error);
        invalid(() -> builder.textAvailable(false).build(), error);
        invalid(() -> builder.textAvailable(true).readerProgramming(true).build(), error);
        invalid(() -> DotCodeDetails.builder(new byte[2], 15, 16, 0).eciControls(
                new AztecDetails.EciControl[] {AztecDetails.EciControl.builder(2, 3).build(),
                    AztecDetails.EciControl.builder(1, 26).build()}).build(), error);
        final DotCodeDetails opaque = DotCodeDetails.builder(new byte[] {(byte) 255}, 15, 16, 1)
                .textAvailable(false).eciControls(new AztecDetails.EciControl[] {
                    AztecDetails.EciControl.builder(0, 26).build()
                }).build();
        assertEquals(Optional.empty(), barcode(Symbology.DOTCODE, opaque, Optional.empty()).getText());
        final DotCodeDetails empty = DotCodeDetails.builder(new byte[0], 15, 16, 0).build();
        assertEquals(Optional.of(""), barcode(Symbology.DOTCODE, empty, Optional.of("")).getText());

        final byte[] maximum = new byte[3685];
        Arrays.fill(maximum, (byte) 255);
        final AztecDetails.EciControl[] maxControls = new AztecDetails.EciControl[735];
        Arrays.fill(maxControls, AztecDetails.EciControl.builder(0, 3).build());
        final DotCodeDetails limit = DotCodeDetails.builder(maximum, 199, 200, 3)
                .correctedCodewords(738).eciControls(maxControls).build();
        assertEquals(Optional.of(new String(maximum, java.nio.charset.StandardCharsets.ISO_8859_1)),
                barcode(Symbology.DOTCODE, limit, Optional.of(
                        new String(maximum, java.nio.charset.StandardCharsets.ISO_8859_1))).getText());
        invalid(() -> DotCodeDetails.builder(new byte[3686], 199, 200, 3).build(), error);
        invalid(() -> DotCodeDetails.builder(maximum, 199, 200, 3).correctedCodewords(739).build(), error);
        invalid(() -> DotCodeDetails.builder(maximum, 199, 200, 3)
                .eciControls(new AztecDetails.EciControl[736]).build(), error);
    }

    private static void dotCodeCallback(final NativeResultAssembly output, final String text,
            final String format, final int votes, final int lines, final byte[] bytes,
            final int[] wire) {
        final int[] empty = new int[0];
        output.barcode(text, format, 0, 0, 10, 4, CORNERS, votes, lines, 0, empty, empty, bytes,
                null, null, null, null, null, null, null, null, null, null, wire, null, 0, 0, 0);
    }

    /** JNI rejects malformed metadata or a presentation that disagrees with exact bytes. */
    @Test public void dotCodeCallbackChecksPacketTagCountsControlsAndMacro() {
        final byte[] payload = {'[', ')', '>', 30, '0', '5', 29, 'A', 30, 4};
        final int[] wire = {1, 15, 16, 3, 2, 0, 0, '0', '5', 2, 2, 0, 3, 10, 899};
        final String text = "[)>\u001e05\u001dA\u001e\u0004";
        final String error = "invalid barcode evidence";
        for (final int[] change : new int[][] {{0, 0}, {0, 2}, {1, 4}, {1, 16}, {1, 201},
                {2, 5}, {3, 4}, {4, 50}, {5, 1}, {5, 2}, {6, 1}, {6, -1}, {7, 0}, {8, 'X'},
                {8, '6'}, {9, 0}, {9, 3}, {10, 0}, {10, 36}, {11, 11}, {12, 811800}, {13, 11}}) {
            final int[] malformed = wire.clone();
            malformed[change[0]] = change[1];
            nativeFailure(() -> dotCodeCallback(newOutput(), text, "DOTCODE",
                    1, 0, payload, malformed), IllegalArgumentException.class, error);
        }
        nativeFailure(() -> dotCodeCallback(newOutput(), text, "DOTCODE",
                1, 0, payload, Arrays.copyOf(wire, 12)), IllegalArgumentException.class, error);
        nativeFailure(() -> dotCodeCallback(newOutput(), text, "DOTCODE",
                2, 1, payload, wire), IllegalArgumentException.class, error);
        nativeFailure(() -> dotCodeCallback(newOutput(), text, "DOTCODE",
                1, 0, payload, null), IllegalArgumentException.class, error);
        nativeFailure(() -> dotCodeCallback(newOutput(), "", "QR_CODE",
                1, 0, payload, wire), IllegalArgumentException.class, error);
        nativeFailure(() -> dotCodeCallback(newOutput(), "wrong", "DOTCODE",
                1, 0, payload, wire), IllegalArgumentException.class, error);

        final NativeResultAssembly output = newOutput();
        dotCodeCallback(output, text, "DOTCODE", 1, 0, payload, wire);
        dotCodeCallback(output, "", "DOTCODE", 1, 0, new byte[] {0, (byte) 255, 65, 0},
                new int[] {0, 15, 16, 3, 0, 0, 0, 0, 0, 0, 0, 0, 899});
        Arrays.fill(wire, -1);
        output.finish(true, 0, 0, 1, 1, 0, 0, 0);
        final List<Barcode> results = output.decoding(System.nanoTime(), OptionalLong.empty())
                .getBarcodes();
        assertEquals(2, results.size());
        final DotCodeDetails details = (DotCodeDetails) results.get(0).getDetails();
        assertEquals(Optional.of("05"), details.getMacroFormat());
        assertEquals(OptionalInt.of(2), details.getSequenceIndex());
        assertEquals(OptionalInt.of(2), details.getSequenceCount());
        assertEquals(899, details.getEciControls()[1].getAssignment());
        assertEquals(Optional.of(text), results.get(0).getText());
        assertEquals(Optional.empty(), results.get(1).getText());
        assertArrayEquals(new byte[] {0, (byte) 255, 65, 0},
                ((DotCodeDetails) results.get(1).getDetails()).getPayloadBytes());
        assertThrows(UnsupportedOperationException.class, results::clear);
    }

    private static void matrixCallback(final NativeResultAssembly output, final String family,
            final int[] qr, final int[] pdf) {
        output.barcode("", family, 0, 0, 10, 4, CORNERS, 1, 0, 0, qr, new int[0],
                new byte[0], pdf, null, null, null, null, null, null, null, null, null, null, null,
                0, 0, 0);
    }

    /** Malformed and out-of-selection packets fail before publishing a decoded value. */
    @Test public void familySubtypeCallbacksCheckExactSubmittedChoices() {
        final String error = "invalid barcode evidence";
        final SelectionWords microOnly = selectionWords(
                QrOptions.builder().subtypes(QrSubtype.MICRO_QR).build(),
                Pdf417Options.builder().subtypes(Pdf417Subtype.MICROPDF417).build(),
                DataBarOptions.builder().subtypes().build());
        final int[] empty = new int[0];
        final int[] microQr = {1, 4, 3, 0, 0, -1, -1, 0, -1, 3};
        final int[] model2 = {1, 0, 3, 0, 0, -1, -1, 0, -1, 2};
        final int[] fullPdf = {1, 1, 6, 4, 0, 2, 0, -1, 0, -1, 0, 0, 0};
        final int[] microPdf = {1, 3, 11, 1, -1, 7, 0, -1, 0, -1, 0, 0, 0};
        nativeFailure(() -> matrixCallback(NativeResultAssembly.create(microOnly), "QR_CODE",
                model2, null), IllegalArgumentException.class, error);
        nativeFailure(() -> matrixCallback(NativeResultAssembly.create(microOnly), "PDF417",
                empty, fullPdf), IllegalArgumentException.class, error);
        assertThrows(IllegalStateException.class, () -> matrixCallback(newOutput(), "QR_CODE",
                Arrays.copyOf(microQr, 9), null));
        final int[] badSubtype = microQr.clone();
        badSubtype[9] = 0;
        assertThrows(IllegalStateException.class,
                () -> matrixCallback(newOutput(), "QR_CODE", badSubtype, null));
        assertEquals("invalid native symbology", assertThrows(IllegalStateException.class,
                () -> matrixCallback(newOutput(), "MICROPDF417", empty, microPdf)).getMessage());

        final NativeResultAssembly output = NativeResultAssembly.create(microOnly);
        matrixCallback(output, "QR_CODE", microQr, null);
        matrixCallback(output, "PDF417", empty, microPdf);
        output.finish(true, 0, 0, 1, 1, 0, 0, 0);
        final List<Barcode> records = output.decoding(System.nanoTime(), OptionalLong.empty())
                .getBarcodes();
        assertEquals(2, records.size());
        final QRDetails qr = (QRDetails) records.get(0).getDetails();
        assertSame(QrSubtype.MICRO_QR, qr.getSubtype());
        assertEquals("DETECTION_ONLY", qr.getErrorCorrection());
        assertSame(Pdf417Subtype.MICROPDF417,
                ((Pdf417Details) records.get(1).getDetails()).getSubtype());
    }

    /** Ambiguous DataBar layout matches either compatible switch without being relabeled. */
    @Test public void dataBarSubtypeCallbacksKeepAmbiguousLayoutButRejectCertainDisabledLayout() {
        final String primary = "0113112345678906";
        final byte[] noPackets = new byte[0];
        final int[] layouts = {1, 1, 7, 7};
        final DataBarSubtype[] subtypes = {DataBarSubtype.OMNIDIRECTIONAL, DataBarSubtype.TRUNCATED,
                DataBarSubtype.STACKED, DataBarSubtype.STACKED_OMNIDIRECTIONAL};
        final DataBarDetails.Layout[] observed = {DataBarDetails.Layout.OMNIDIRECTIONAL_OR_TRUNCATED,
                DataBarDetails.Layout.STACKED_UNSPECIFIED};
        for (int i = 0; i < subtypes.length; i++) {
            final SelectionWords selection = selectionWords(
                    DataBarOptions.builder().subtypes(subtypes[i]).build());
            final int[] wire = {layouts[i], i < 2 ? 1 : 2, 0, 16, 0};
            final int[] mismatch = i < 2 ? new int[] {4, 1, 0, 16, 0}
                    : new int[] {i == 2 ? 3 : 2, 2, 0, 16, 0};
            final NativeResultAssembly output = NativeResultAssembly.create(selection);
            dataBarCallback(output, primary, "GS1_DATABAR", 2, 3, wire, noPackets);
            output.finish(true, 0, 0, 1, 1, 0, 0, 0);
            final Barcode barcode = output.decoding(System.nanoTime(), OptionalLong.empty())
                    .getBarcodes().get(0);
            assertSame(observed[i / 2], ((DataBarDetails) barcode.getDetails()).getLayout());
            nativeFailure(() -> dataBarCallback(NativeResultAssembly.create(selection),
                    primary, "GS1_DATABAR", 2, 3, mismatch, noPackets),
                    IllegalArgumentException.class, "invalid barcode evidence");
        }
    }

    /** Malformed native DTO packets are owner-fatal states, never caller-input exceptions. */
    @Test public void malformedNativeBarcodeCallbacksWrapDtoValidationFailures() {
        final int[] empty = new int[0];
        final byte[] noPayload = new byte[0];
        final int[] qr = {1, 0, 0, 0, 0, -1, -1, 0, -1, 2};
        final int[] badQr = qr.clone();
        badQr[0] = 0;
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, CORNERS, 1, 0, 0, badQr, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid QR metadata");
        final int[] badQrIndex = qr.clone();
        badQrIndex[6] = -2;
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, CORNERS, 1, 0, 0, badQrIndex, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid QR metadata");
        final int[] dm = {0, 9, 9, -1, 0, 0, 0, -1, 0, -1, 0, 0, -1, 0};
        nativeFailure(() -> newOutput().barcode("", "DATA_MATRIX",
                0, 0, 10, 4, CORNERS, 1, 0, 0, empty, dm, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid Data Matrix metadata");
        final int[] binaryDm = {0, 10, 10, -1, 0, 0, 0, -1, 0, -1, 0, 0, -1, 0};
        nativeFailure(() -> newOutput().barcode("unexpected text", "DATA_MATRIX",
                0, 0, 10, 4, CORNERS, 1, 0, 0, empty, binaryDm, noPayload, null, null, null,
                null, null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
        assertThrows(IllegalStateException.class,
                () -> newOutput().barcode(null, "DATA_MATRIX",
                        0, 0, 10, 4, CORNERS, 1, 0, 0, empty, binaryDm, noPayload, null, null, null,
                        null, null, null, null, null, null, null, null, null, 0, 0, 0));
        final int[] pdf = {0, 1, 6, 4, 2, 7, 0, -1, 0, -1, 0, 0, 0};
        nativeFailure(() -> newOutput().barcode("", "PDF417",
                0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty, noPayload, pdf, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid PDF417 metadata");
        final int[] noMacro = {0, 1, 6, 4, 0, 2, 0, -1, 0, -1, 0, 0, 0};
        nativeFailure(() -> newOutput().barcode("", "PDF417",
                0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty, noPayload, noMacro, "000", null,
                null, null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid PDF417 metadata");
        final int[] badMacroIndex = noMacro.clone();
        badMacroIndex[9] = -2;
        nativeFailure(() -> newOutput().barcode("", "PDF417",
                0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty, noPayload, badMacroIndex, null, null,
                null, null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid PDF417 metadata");
        nativeFailure(() -> newOutput().barcode("4004282542797", "CODE_128",
                0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, CORNERS, 2, 2, 0, qr, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, CORNERS, 1, 0, Double.NaN, qr, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> newOutput().barcode("", "DATA_MATRIX",
                0, 0, 10, 4, CORNERS, 1, 0, 0, qr, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                IllegalArgumentException.class, "invalid barcode evidence");
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, CORNERS, 1, 0, 0, null, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                NullPointerException.class, null);
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, CORNERS, 1, 0, 0, qr, null, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                NullPointerException.class, null);
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, CORNERS, 1, 0, 0, qr, empty, null, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                NullPointerException.class, null);
        nativeFailure(() -> newOutput().barcode("", "QR_CODE",
                0, 0, 10, 4, null, 1, 0, 0, qr, empty, noPayload, null, null, null, null,
                null, null, null, null, null, null, null, null, 0, 0, 0),
                NullPointerException.class, null);
        final IllegalStateException unknown = assertThrows(IllegalStateException.class,
                () -> newOutput().barcode("", "UNKNOWN",
                        0, 0, 10, 4, CORNERS, 1, 0, 0, qr, empty, noPayload, null, null, null, null,
                        null, null, null, null, null, null, null, null, 0, 0, 0));
        assertEquals("invalid native symbology", unknown.getMessage());
        assertTrue(unknown.getCause() instanceof IllegalArgumentException);
        final IllegalStateException missing = assertThrows(IllegalStateException.class,
                () -> newOutput().barcode("", null,
                        0, 0, 10, 4, CORNERS, 1, 0, 0, qr, empty, noPayload, null, null, null, null,
                        null, null, null, null, null, null, null, null, 0, 0, 0));
        assertEquals("invalid native symbology", missing.getMessage());
        assertTrue(missing.getCause() instanceof NullPointerException);
    }

    /** Geometry and completion callbacks use the same owner-fatal validation boundary. */
    @Test public void malformedNativeGeometryAndExecutionCallbacksAreOwnerFatal() {
        nativeFailure(() -> newOutput().region(0, 0, 10, 4, null),
                IllegalArgumentException.class, "invalid region geometry");
        nativeFailure(() -> newOutput().region(0, 0, 10, 4, new double[7]),
                IllegalArgumentException.class, "invalid region geometry");
        final double[] nonfinite = CORNERS.clone();
        nonfinite[0] = Double.NaN;
        nativeFailure(() -> newOutput().region(0, 0, 10, 4, nonfinite),
                IllegalArgumentException.class, "invalid region geometry");
        final NativeResultAssembly unfinished = newOutput();
        nativeFailure(() -> unfinished.finish(true, 0, 0, 0, 1, 0, 0, 0),
                IllegalArgumentException.class, "invalid execution facts");
        final long started = System.nanoTime();
        assertThrows(IllegalStateException.class,
                () -> unfinished.decoding(started, OptionalLong.empty()));
        assertThrows(IllegalStateException.class,
                () -> unfinished.localization(started, OptionalLong.empty()));
        unfinished.finish(true, 0, 0, 1, 1, 0, 0, 0);
        assertEquals(Optional.of(LocalizationStop.COMPLETE),
                unfinished.decoding(started, OptionalLong.empty()).getStopReason());
        nativeFailure(() -> newOutput().finish(true, 0, 0, 1, 2, 0, 0, 0),
                IllegalArgumentException.class, "invalid execution facts");
        final IllegalStateException stop = assertThrows(IllegalStateException.class,
                () -> newOutput().finish(true, 4, 0, 1, 1, 0, 0, 0));
        assertEquals("invalid localization stop reason", stop.getMessage());
    }

    /** Raw zeroes are facts; only canonical absence encodings disappear from Java values. */
    @Test public void nativeAssemblyPreservesZeroAndEmptyFacts() {
        final NativeResultAssembly output = newOutput();
        final int[] empty = new int[0];
        output.barcode("", "DATA_MATRIX", 0, 0, 10, 4, CORNERS, 1, 0, 0, empty,
                new int[] {0, 10, 10, 0, 0, 0, 0, -1, 0, -1, 0, 0, -1, 0},
                new byte[0], null, null, null, null, null, null, null, null, null, null, null, null,
                0, 0, 0);
        output.barcode("", "PDF417", 0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty,
                new byte[0], new int[] {0, 1, 6, 4, 0, 2, 0, -1, 0, 0, 0, 0, 0}, "000",
                null, null, null, null, null, null, null, null, null, null, 0, 0, 0);
        output.barcode("", "PDF417", 0, 0, 10, 4, CORNERS, 1, 0, 0, empty, empty,
                new byte[0], new int[] {1, 3, 11, 1, -1, 7, 0, -1, 0, -1, 0, 0, 0}, null,
                null, null, null, null, null, null, null, null, null, null, 0, 0, 0);
        output.finish(true, 0, 0, 1, 1, 0, 0, 0);

        final List<Barcode> barcodes = output.decoding(System.nanoTime(), OptionalLong.empty())
                .getBarcodes();
        assertEquals(3, barcodes.size());
        assertFalse(barcodes.get(0).getText().isPresent());
        final DataMatrixDetails dm = (DataMatrixDetails) barcodes.get(0).getDetails();
        assertEquals(OptionalInt.of(0), dm.getEci());
        assertFalse(dm.getMacro().isPresent());
        assertFalse(dm.getSequenceIndex().isPresent());
        final Pdf417Details full = (Pdf417Details) barcodes.get(1).getDetails();
        assertSame(Pdf417Subtype.STANDARD, full.getSubtype());
        assertEquals(OptionalInt.of(0), full.getErrorCorrectionLevel());
        assertFalse(full.getEci().isPresent());
        final Pdf417Details.MacroDetails macro = full.getMacroDetails().get();
        assertEquals(0, macro.getSegmentIndex());
        assertEquals("000", macro.getFileId());
        assertEquals(0, macro.getOptionalFields().length);
        final Pdf417Details micro = (Pdf417Details) barcodes.get(2).getDetails();
        assertEquals(Symbology.PDF417, barcodes.get(2).getSymbology());
        assertSame(Pdf417Subtype.MICROPDF417, micro.getSubtype());
        assertEquals(Optional.of(""), barcodes.get(2).getText());
        assertFalse(micro.getErrorCorrectionLevel().isPresent());
        assertFalse(micro.getMacroDetails().isPresent());
    }

    /** Valid callbacks publish independent typed output and enforce finish/output-kind rules. */
    @Test public void nativeAssemblyPublishesTypedOutputAndRejectsInvalidCallbackOrder() {
        final NativeResultAssembly output = newOutput();
        final double[] corners = CORNERS.clone();
        output.barcode("", "QR_CODE", 0, 0, 10, 4, corners, 1, 0, 0,
                new int[] {1, 0, 0, 0, 2, 0, 0, 1, 0, 2}, new int[0],
                new byte[0], null, null, null, null, null, null, null, null, null, null, null, null, 0, 0, 0);
        corners[0] = 99;
        final long started = System.nanoTime();
        assertThrows(IllegalStateException.class, () -> output.decoding(started, OptionalLong.empty()));
        output.finish(true, 0, 0, 1, 1, 0, 0, 0);
        final DecodingResult result = output.decoding(started, OptionalLong.empty());
        assertTrue(result.isComplete());
        assertEquals(Optional.of(LocalizationStop.COMPLETE), result.getStopReason());
        assertEquals(1, result.getBarcodes().size());
        final Barcode value = result.getBarcodes().get(0);
        assertSame(Symbology.QR_CODE, value.getSymbology());
        assertTrue(value.getDetails() instanceof QRDetails);
        assertTrue(value.getDetails().isTextAvailable());
        assertEquals(Optional.of(""), value.getText());
        final QRDetails details = (QRDetails) value.getDetails();
        assertSame(QrSubtype.MODEL_2, details.getSubtype());
        assertEquals(OptionalInt.of(2), details.getFnc1());
        assertEquals(OptionalInt.of(0), details.getApplicationIndicator());
        assertEquals(OptionalInt.of(0), details.getSequenceIndex());
        assertEquals(OptionalInt.of(1), details.getSequenceCount());
        assertEquals(OptionalInt.of(0), details.getSequenceParity());
        assertArrayEquals(CORNERS, value.getCorners(), 0);
        assertThrows(IllegalStateException.class,
                () -> output.finish(true, 0, 0, 1, 1, 0, 0, 0));
        assertThrows(IllegalStateException.class, () -> output.region(0, 0, 10, 4, CORNERS));
        assertThrows(IllegalStateException.class,
                () -> output.localization(started, OptionalLong.empty()));
        final NativeResultAssembly localized = newOutput();
        localized.region(0, 0, 10, 4, CORNERS);
        localized.finish(true, 0, 0, 1, 1, 0, 0, 0);
        final LocalizationResult location = localized.localization(started, OptionalLong.empty());
        assertEquals(Optional.of(LocalizationStop.COMPLETE), location.getStopReason());
        assertEquals(1, location.getRegions().size());
        assertThrows(IllegalStateException.class,
                () -> localized.decoding(started, OptionalLong.empty()));
    }

    /** A native COMPLETE cannot supersede a deadline crossed at Java finalization. */
    @Test public void assemblyUsesTheOriginalBudgetForBothResultKinds() {
        final long started = System.nanoTime() - 50_000_000L;
        final OptionalLong budget = OptionalLong.of(10);
        final NativeResultAssembly output = newOutput();
        output.finish(true, 0, 2, 1, 1, 0, 0, 0);

        final DecodingResult decoded = output.decoding(started, budget);
        assertEquals(Optional.of(LocalizationStop.DEADLINE), decoded.getStopReason());
        assertFalse(decoded.isComplete());
        assertTrue(decoded.getElapsedMs() >= 50);
        assertEquals(2.0, decoded.getLocalizationMs(), 0);
        final LocalizationResult localized = output.localization(started, budget);
        assertEquals(Optional.of(LocalizationStop.DEADLINE), localized.getStopReason());
        assertFalse(localized.isComplete());
        assertTrue(localized.getElapsedMs() >= 50);
    }
}
