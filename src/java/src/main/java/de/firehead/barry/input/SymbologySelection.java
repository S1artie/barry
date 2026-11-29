// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.input;

import de.firehead.barry.input.symbologies.AztecOptions;
import de.firehead.barry.input.symbologies.Code128Options;
import de.firehead.barry.input.symbologies.Code39Options;
import de.firehead.barry.input.symbologies.Code93Options;
import de.firehead.barry.input.symbologies.DataBarOptions;
import de.firehead.barry.input.symbologies.DataMatrixOptions;
import de.firehead.barry.input.symbologies.DotCodeOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.input.symbologies.HanXinOptions;
import de.firehead.barry.input.symbologies.ItfOptions;
import de.firehead.barry.input.symbologies.MaxiCodeOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.input.symbologies.SubtypeSelection;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.internal.SelectionWords;
import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;
import java.util.Collections;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.Objects;
import java.util.Set;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.function.ToIntFunction;

/** Immutable selection containing options only for enabled barcode families. */
public final class SymbologySelection {
    static {
        SelectionWords.register(new SelectionWords.Access() {
            @Override public SelectionWords wordsOf(final SymbologySelection selection) {
                return selection.words;
            }

            @Override public SymbologySelection fromRaw(final SelectionWords words) {
                return rawSelection(words);
            }
        });
    }

    private final Set<SymbologyOptions> symbologies;
    private final SelectionWords words;

    private SymbologySelection(final Set<SymbologyOptions> requested, final SelectionWords raw) {
        Objects.requireNonNull(requested, "symbologies");
        final Set<SymbologyOptions> copy = new LinkedHashSet<>();
        int families = 0;
        int retail = SelectionWords.ALL_EAN_UPC;
        int supplement = SupplementPolicy.IGNORE.getId();
        int itf = SelectionWords.ALL_ITF;
        int min = 0;
        int max = -1;
        int qr = SelectionWords.ALL_QR;
        int pdf417 = SelectionWords.ALL_PDF417;
        int dataBar = SelectionWords.ALL_DATA_BAR;
        int dataBarReadLinkedComponent = 1;
        for (final Object value : requested) {
            if (!(value instanceof Code128Options
                    || value instanceof Code39Options
                    || value instanceof Code93Options
                    || value instanceof QrOptions
                    || value instanceof DataMatrixOptions
                    || value instanceof Pdf417Options
                    || value instanceof AztecOptions
                    || value instanceof MaxiCodeOptions
                    || value instanceof DataBarOptions
                    || value instanceof DotCodeOptions
                    || value instanceof HanXinOptions
                    || value instanceof EanUpcOptions
                    || value instanceof ItfOptions))
                throw new IllegalArgumentException("invalid or unsupported family options");
            final SymbologyOptions option = (SymbologyOptions) value;
            if (!copy.add(option)) continue;
            final Symbology family = option.getSymbology();
            final int bit = SelectionWords.bit(family.getId());
            if ((families & bit) != 0)
                throw new IllegalArgumentException("duplicate family options: " + family);
            families |= bit;
            if (raw != null) continue;
            switch (family) {
                case EAN_UPC: {
                    final EanUpcOptions settings = (EanUpcOptions) option;
                    retail = mask(settings.getSubtypes(), EanUpcSubtype::getId, retail);
                    supplement = settings.getSupplement().getId();
                    break;
                }
                case ITF: {
                    final ItfOptions settings = (ItfOptions) option;
                    itf = mask(settings.getSubtypes(), ItfSubtype::getId, itf);
                    min = settings.getMinLength().orElse(0);
                    max = settings.getMaxLength().orElse(-1);
                    break;
                }
                case QR_CODE:
                    qr = mask(((QrOptions) option).getSubtypes(), QrSubtype::getId, qr);
                    break;
                case PDF417:
                    pdf417 = mask(((Pdf417Options) option).getSubtypes(), Pdf417Subtype::getId, pdf417);
                    break;
                case GS1_DATABAR: {
                    final DataBarOptions settings = (DataBarOptions) option;
                    dataBar = mask(settings.getSubtypes(), DataBarSubtype::getId, dataBar);
                    dataBarReadLinkedComponent = settings.isReadLinkedComponent() ? 1 : 0;
                    break;
                }
                default: break;
            }
        }
        symbologies = Collections.unmodifiableSet(copy);
        words = raw != null ? raw : new SelectionWords(families, retail, supplement, itf,
                min, max, qr, pdf417, dataBar, dataBarReadLinkedComponent);
    }

    private static <S extends Enum<S>> int mask(final Optional<SubtypeSelection<S>> requested,
            final ToIntFunction<S> id, final int all) {
        if (!requested.isPresent()) return all;
        int result = 0;
        for (final S subtype : requested.get().getSubtypes())
            result |= SelectionWords.bit(id.applyAsInt(subtype));
        return result;
    }

    private static <S extends Enum<S>> SubtypeSelection<S> fromMask(final Class<S> type,
            final ToIntFunction<S> id, final int mask) {
        final EnumSet<S> selected = EnumSet.noneOf(type);
        for (final S value : EnumSet.allOf(type))
            if (SelectionWords.has(mask, id.applyAsInt(value))) selected.add(value);
        return SubtypeSelection.<S>builder().subtypes(selected).build();
    }

    private static SupplementPolicy supplementPolicy(final int id) {
        for (final SupplementPolicy policy : SupplementPolicy.values())
            if (policy.getId() == id) return policy;
        throw new IllegalArgumentException("unknown EAN/UPC supplement policy");
    }

    private static SymbologySelection rawSelection(final SelectionWords words) {
        final Set<SymbologyOptions> selected = new LinkedHashSet<>();
        for (final Symbology family : Symbology.values()) {
            if (!SelectionWords.has(words.enabledMask, family.getId())) continue;
            switch (family) {
                case CODE_128: selected.add(Code128Options.defaults()); break;
                case CODE_39: selected.add(Code39Options.defaults()); break;
                case CODE_93: selected.add(Code93Options.defaults()); break;
                case QR_CODE:
                    selected.add(QrOptions.builder().subtypes(fromMask(QrSubtype.class,
                            QrSubtype::getId, words.qrSubtypes)).build());
                    break;
                case DATA_MATRIX: selected.add(DataMatrixOptions.defaults()); break;
                case PDF417:
                    selected.add(Pdf417Options.builder().subtypes(fromMask(Pdf417Subtype.class,
                            Pdf417Subtype::getId, words.pdf417Subtypes)).build());
                    break;
                case AZTEC: selected.add(AztecOptions.defaults()); break;
                case MAXICODE: selected.add(MaxiCodeOptions.defaults()); break;
                case GS1_DATABAR:
                    selected.add(DataBarOptions.builder().subtypes(fromMask(DataBarSubtype.class,
                            DataBarSubtype::getId, words.dataBarSubtypes))
                            .readLinkedComponent(words.dataBarReadLinkedComponent != 0).build());
                    break;
                case DOTCODE: selected.add(DotCodeOptions.defaults()); break;
                case HAN_XIN: selected.add(HanXinOptions.defaults()); break;
                case EAN_UPC:
                    selected.add(EanUpcOptions.builder().subtypes(fromMask(EanUpcSubtype.class,
                            EanUpcSubtype::getId, words.eanUpcSubtypes))
                            .supplement(supplementPolicy(words.supplementPolicy)).build());
                    break;
                case ITF:
                    selected.add(ItfOptions.builder().subtypes(fromMask(ItfSubtype.class,
                            ItfSubtype::getId, words.itfSubtypes))
                            .minLength(words.itfMinLength).maxLength(words.itfMaxLength == -1
                                    ? OptionalInt.empty() : OptionalInt.of(words.itfMaxLength)).build());
                    break;
                default: throw new AssertionError(family);
            }
        }
        return new SymbologySelection(selected, words);
    }

    /**
     * Returns the exact immutable set of enabled family options.
     * @return family options, possibly empty
     */
    public Set<SymbologyOptions> getSymbologies() { return symbologies; }

    /**
     * Creates an explicit empty selection, not the omitted operation default.
     * @return a new immutable empty selection
     */
    public static SymbologySelection defaults() { return builder().build(); }

    /**
     * Creates a reusable builder initially selecting no families.
     * @return a new builder
     */
    public static Builder builder() { return new Builder(); }

    /** Mutable, call-confined construction state. */
    public static final class Builder {
        private Set<SymbologyOptions> symbologies = Collections.emptySet();

        private Builder() { }

        /**
         * Sets the family options; the set is copied on build.
         * @param symbologies nonnull family option set
         * @return this builder
         */
        public Builder symbologies(final Set<SymbologyOptions> symbologies) {
            this.symbologies = symbologies;
            return this;
        }

        /**
         * Snapshots the supplied array; repeated references select a family once.
         * @param values options for enabled families; no entries means no work
         * @return this builder
         * @throws NullPointerException if the array is null
         */
        public Builder symbologies(final SymbologyOptions... values) {
            return symbologies(new LinkedHashSet<>(Arrays.asList(values)));
        }

        /**
         * Validates and snapshots the selection.
         * @return an independent immutable selection
         * @throws NullPointerException if the set is null
         * @throws IllegalArgumentException if entries are null, foreign or conflict by family
         */
        public SymbologySelection build() { return new SymbologySelection(symbologies, null); }
    }
}
