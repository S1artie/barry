// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Versioned per-call search options, independent of deployment capability.

/// The observable options contract, independent of C/JNI transport versions.
pub const OPTIONS_CONTRACT_VERSION: u32 = 6;

/// Canonical format identifiers. Compact PDF417 is PDF417 variant metadata.
#[repr(u8)]
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Symbology {
/// Code 128 linear format.
    Code128 = 5,
/// Code 39 linear format.
    Code39 = 6,
/// Code 93 linear format.
    Code93 = 7,
/// QR Code.
    QrCode = 10,
/// Data Matrix.
    DataMatrix = 11,
/// PDF417, including Full, Compact and Micro variants.
    Pdf417 = 12,
/// Ordinary Compact or Full-Range Aztec Code (not Aztec Runes).
    Aztec = 14,
/// MaxiCode, modes 2–6.
    MaxiCode = 15,
/// GS1 DataBar, including DataBar-primary CC-A and CC-B Composite symbols.
    Gs1DataBar = 16,
/// AIM DotCode, including GS1 DotCode.
    DotCode = 17,
    /// EAN/UPC, with independently selectable physical subtypes.
    EanUpc = 18,
    /// ITF family: Standard, IATA 2 of 5 and ITF-14.
    Itf = 19,
    /// Han Xin Code interoperability profile (ordinary modes, ECI and GS1).
    HanXin = 20,
}

impl Symbology {
/// Returns the exact canonical, case-sensitive transport name.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Code128 => "CODE_128", Self::Code39 => "CODE_39",
            Self::Code93 => "CODE_93", Self::Itf => "ITF",
            Self::QrCode => "QR_CODE", Self::DataMatrix => "DATA_MATRIX",
            Self::Pdf417 => "PDF417",
            Self::Aztec => "AZTEC",
            Self::MaxiCode => "MAXICODE",
            Self::Gs1DataBar => "GS1_DATABAR",
            Self::DotCode => "DOTCODE",
            Self::EanUpc => "EAN_UPC",
            Self::HanXin => "HAN_XIN",
        }
    }

/// Parses an exact canonical name; unknown names return None.
    pub fn from_name(name: &str) -> Option<Self> {
        Some(match name {
            "CODE_128" => Self::Code128, "CODE_39" => Self::Code39,
            "CODE_93" => Self::Code93, "ITF" => Self::Itf,
            "QR_CODE" => Self::QrCode, "DATA_MATRIX" => Self::DataMatrix,
            "PDF417" => Self::Pdf417,
            "AZTEC" => Self::Aztec,
            "MAXICODE" => Self::MaxiCode,
            "GS1_DATABAR" => Self::Gs1DataBar,
            "DOTCODE" => Self::DotCode,
            "EAN_UPC" => Self::EanUpc,
            "HAN_XIN" => Self::HanXin,
            _ => return None,
        })
    }
}

// Stable transport-ID order, including gaps left by retired identifiers.
const FAMILIES: &[Symbology] = &[
    Symbology::Code128, Symbology::Code39, Symbology::Code93, Symbology::QrCode,
    Symbology::DataMatrix, Symbology::Pdf417, Symbology::Aztec, Symbology::MaxiCode,
    Symbology::Gs1DataBar, Symbology::DotCode, Symbology::EanUpc, Symbology::Itf,
    Symbology::HanXin,
];

/// An exact set, not an algorithm selector. An empty set searches nothing.
/// `ALL` names all thirteen known families, not a deployment-dependent default.
/// Options with `symbologies: None` request all actually supported families.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct SymbologySet(u32);

impl SymbologySet {
/// No requested formats; validation still runs.
    pub const EMPTY: Self = Self(0);
    /// All thirteen known families; IDs 1–4, 8–9 and 13 are retired.
    pub const ALL: Self = {
        let mut set = Self::EMPTY;
        let mut i = 0;
        while i < FAMILIES.len() {
            set = set.with(FAMILIES[i]);
            i += 1;
        }
        set
    };

    /// Yields just the members of this set in ascending stable format-ID order.
    /// Use `scanner.supported_symbologies().iter()` to populate a settings UI.
    pub fn iter(self) -> impl Iterator<Item = Symbology> {
        FAMILIES.iter().copied().filter(move |&family| self.contains(family))
    }

/// Validates known mask bits; unknown bits return None.
    pub const fn from_bits(bits: u32) -> Option<Self> {
        if bits & !Self::ALL.0 == 0 { Some(Self(bits)) } else { None }
    }
/// Returns the selection mask: bit i-1 is set exactly when format ID i is present.
    pub const fn bits(self) -> u32 { self.0 }
/// Tests exact membership without expanding related formats.
    pub const fn contains(self, symbology: Symbology) -> bool {
        self.0 & (1 << (symbology as u8 - 1)) != 0
    }
/// Returns a set with this exact format included.
    pub const fn with(self, symbology: Symbology) -> Self {
        Self(self.0 | (1 << (symbology as u8 - 1)))
    }
    pub(crate) const fn without(self, symbology: Symbology) -> Self {
        Self(self.0 & !(1 << (symbology as u8 - 1)))
    }
/// Reports whether no formats are selected.
    pub const fn is_empty(self) -> bool { self.0 == 0 }
/// Tests whether every selected format belongs to supported.
    pub const fn is_subset_of(self, supported: Self) -> bool { self.0 & !supported.0 == 0 }
/// Returns only formats present in both sets.
    pub const fn intersection(self, other: Self) -> Self { Self(self.0 & other.0) }
    /// Tests for any original linear scanner family (not the independent DataBar source).
    pub const fn has_linear(self) -> bool {
        self.contains(Symbology::Code128) || self.contains(Symbology::Code39)
            || self.contains(Symbology::Code93) || self.has_retail() || self.contains(Symbology::Itf)
    }
    /// Tests for EAN/UPC family membership.
    pub const fn has_retail(self) -> bool { self.contains(Symbology::EanUpc) }
/// Tests QR membership.
    pub const fn has_qr(self) -> bool { self.contains(Symbology::QrCode) }
/// Tests Data Matrix membership.
    pub const fn has_datamatrix(self) -> bool { self.contains(Symbology::DataMatrix) }
/// Tests PDF417 family membership, independent of its physical subtype selection.
    pub const fn has_pdf417(self) -> bool { self.contains(Symbology::Pdf417) }
/// Tests ordinary Compact and Full-Range Aztec membership.
    pub const fn has_aztec(self) -> bool { self.contains(Symbology::Aztec) }
/// Tests MaxiCode membership.
    pub const fn has_maxicode(self) -> bool { self.contains(Symbology::MaxiCode) }
/// Tests GS1 DataBar membership, independently of the nine legacy linear formats.
    pub const fn has_databar(self) -> bool { self.contains(Symbology::Gs1DataBar) }
/// Tests AIM DotCode membership, independently of other matrix formats.
    pub const fn has_dotcode(self) -> bool { self.contains(Symbology::DotCode) }
    /// Tests Han Xin Code membership.
    pub const fn has_han_xin(self) -> bool { self.contains(Symbology::HanXin) }
/// Maps pattern families 0=EAN/UPC, 1=Code128, 2=Code39, 3=Code93 and
/// 4=ITF to admitted formats. Panics for other family IDs.
    pub const fn pattern_family(self, family: i64) -> bool {
        match family {
            0 => self.has_retail(),
            1 => self.contains(Symbology::Code128),
            2 => self.contains(Symbology::Code39),
            3 => self.contains(Symbology::Code93),
            4 => self.contains(Symbology::Itf),
            _ => panic!("unknown decoding pattern family"),
        }
    }
/// Tests an exact canonical name; unknown names return false.
    pub fn allows_name(self, name: &str) -> bool {
        Symbology::from_name(name).is_some_and(|symbology| self.contains(symbology))
    }
}

impl FromIterator<Symbology> for SymbologySet {
    /// Fold enum values into a set; duplicate formats do not create duplicate work.
    fn from_iter<T: IntoIterator<Item = Symbology>>(values: T) -> Self {
        values.into_iter().fold(Self::EMPTY, Self::with)
    }
}

/// Physical retail identifiers, independent of the top-level family registry.
#[repr(u8)]
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum EanUpcSubtype {
    /// EAN-13, never used for physical leading-zero UPC-A.
    Ean13 = 1,
    /// EAN-8.
    Ean8 = 2,
    /// UPC-A.
    UpcA = 3,
    /// Compressed UPC-E with its number system and check digit.
    UpcE = 4,
}

impl EanUpcSubtype {
    /// Maps a counted wire subtype; zero is absent, not a subtype.
    pub const fn from_id(id: u8) -> Option<Self> {
        Some(match id {
            1 => Self::Ean13,
            2 => Self::Ean8,
            3 => Self::UpcA,
            4 => Self::UpcE,
            _ => return None,
        })
    }

    /// Returns the exact canonical name.
    pub const fn as_str(self) -> &'static str {
        match self { Self::Ean13 => "EAN_13", Self::Ean8 => "EAN_8", Self::UpcA => "UPC_A", Self::UpcE => "UPC_E" }
    }

    /// The number of decimal digits before any attached add-on.
    pub const fn primary_len(self) -> usize {
        match self { Self::Ean13 => 13, Self::UpcA => 12, Self::Ean8 | Self::UpcE => 8 }
    }

    pub(crate) fn from_name(name: &str) -> Option<Self> {
        match name { "EAN_13" => Some(Self::Ean13), "EAN_8" => Some(Self::Ean8),
            "UPC_A" => Some(Self::UpcA), "UPC_E" => Some(Self::UpcE), _ => None }
    }
}

/// Exact physical retail subtype set. Empty disables only retail work.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct EanUpcSubtypeSet(u8);

impl EanUpcSubtypeSet {
    /// Explicitly search no retail subtype.
    pub const EMPTY: Self = Self(0);
    /// Search all four retail subtypes.
    pub const ALL: Self = Self(15);
    /// Reject unknown bits; no default production selection is inferred.
    pub const fn from_bits(bits: u32) -> Option<Self> {
        if bits <= 15 { Some(Self(bits as u8)) } else { None }
    }
    /// Return the exact four-bit transport mask.
    pub const fn bits(self) -> u32 { self.0 as u32 }
    /// Tests the physical subtype without expansion.
    pub const fn contains(self, subtype: EanUpcSubtype) -> bool {
        self.0 & (1 << (subtype as u8 - 1)) != 0
    }
    /// Includes one physical subtype without enabling another.
    pub const fn with(self, subtype: EanUpcSubtype) -> Self {
        Self(self.0 | (1 << (subtype as u8 - 1)))
    }
    /// True when no physical retail subtype is selected.
    pub const fn is_empty(self) -> bool { self.0 == 0 }
}

impl FromIterator<EanUpcSubtype> for EanUpcSubtypeSet {
    fn from_iter<T: IntoIterator<Item = EanUpcSubtype>>(values: T) -> Self {
        values.into_iter().fold(Self::EMPTY, Self::with)
    }
}

/// Decode-only admission of a validated attached supplement.
#[repr(u8)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum SupplementPolicy {
    /// Do not sample add-on bars; return only the original primary.
    #[default]
    Ignore = 0,
    /// Read a verified attachment; retain a verified primary without one.
    ReadIfFound = 1,
    /// Require a complete two-digit add-on, not a five-digit prefix.
    Require2 = 2,
    /// Require a complete five-digit add-on.
    Require5 = 3,
    /// Require either complete legal add-on length.
    Require2Or5 = 4,
}

impl SupplementPolicy {
    /// Returns the exact counted policy or rejects an unknown word.
    pub const fn from_id(id: u32) -> Option<Self> {
        Some(match id {
            0 => Self::Ignore,
            1 => Self::ReadIfFound,
            2 => Self::Require2,
            3 => Self::Require5,
            4 => Self::Require2Or5,
            _ => return None,
        })
    }

    pub(crate) const fn accepts(self, length: usize) -> bool {
        match self {
            Self::Ignore => length == 0,
            Self::ReadIfFound => matches!(length, 0 | 2 | 5),
            Self::Require2 => length == 2,
            Self::Require5 => length == 5,
            Self::Require2Or5 => matches!(length, 2 | 5),
        }
    }
}

/// Request options that apply only to the EAN/UPC family.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct EanUpcOptions {
    /// Exactly the requested primary subtypes; does not enable the family.
    pub subtypes: EanUpcSubtypeSet,
    /// Desired add-on policy for all admitted retail subtypes.
    pub supplement: SupplementPolicy,
}

impl Default for EanUpcOptions {
    fn default() -> Self {
        Self { subtypes: EanUpcSubtypeSet::ALL, supplement: SupplementPolicy::Ignore }
    }
}

/// Physical ITF variants, separate from the family identifier.
#[repr(u8)]
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum ItfSubtype {
    /// Standard interleaved 2 of 5, excluding a valid interleaved GTIN-14.
    Standard = 1,
    /// IATA 2 of 5 with coded bars and narrow spaces.
    Iata2Of5 = 2,
    /// Checksum-valid interleaved GTIN-14.
    Itf14 = 3,
}

impl ItfSubtype {
    /// Decode a counted subtype ID; zero is not a subtype.
    pub const fn from_id(id: u8) -> Option<Self> {
        Some(match id {
            1 => Self::Standard,
            2 => Self::Iata2Of5,
            3 => Self::Itf14,
            _ => return None,
        })
    }

    /// Exact transport name of the physical subtype.
    pub const fn as_str(self) -> &'static str {
        match self { Self::Standard => "STANDARD", Self::Iata2Of5 => "IATA_2_OF_5", Self::Itf14 => "ITF_14" }
    }

    pub(crate) fn from_pattern_name(name: &str) -> Option<Self> {
        match name {
            "ITF" => Some(Self::Standard),
            "IATA_2_OF_5" => Some(Self::Iata2Of5),
            "ITF_14" => Some(Self::Itf14),
            _ => None,
        }
    }
}

/// Exact set of physical ITF subtypes.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct ItfSubtypeSet(u8);

impl ItfSubtypeSet {
    /// No ITF work when this set is selected.
    pub const EMPTY: Self = Self(0);
    /// All three physical variants.
    pub const ALL: Self = Self(7);
    /// Validate only the three known bits.
    pub const fn from_bits(bits: u32) -> Option<Self> {
        if bits <= 7 { Some(Self(bits as u8)) } else { None }
    }
    /// Return the exact subtype bits.
    pub const fn bits(self) -> u32 { self.0 as u32 }
    /// Test one physical subtype without expansion.
    pub const fn contains(self, subtype: ItfSubtype) -> bool { self.with(subtype).0 == self.0 }
    /// Include one physical subtype without changing other selections.
    pub const fn with(self, subtype: ItfSubtype) -> Self { Self(self.0 | (1 << (subtype as u8 - 1))) }
    /// True if no physical subtype is selected.
    pub const fn is_empty(self) -> bool { self.0 == 0 }
}

impl FromIterator<ItfSubtype> for ItfSubtypeSet {
    fn from_iter<T: IntoIterator<Item = ItfSubtype>>(values: T) -> Self {
        values.into_iter().fold(Self::EMPTY, Self::with)
    }
}

/// Independently selected ITF subtypes and a checked inclusive digit interval.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct ItfOptions {
    /// Exact physical subtype selection; does not enable the family.
    pub subtypes: ItfSubtypeSet,
    min_length: i32,
    max_length: Option<i32>,
}

impl ItfOptions {
    /// Construct a valid interval. Absence means minimum zero or unbounded
    /// maximum; negative or inverted finite bounds return `None`.
    pub fn new(subtypes: ItfSubtypeSet, min_length: Option<i32>, max_length: Option<i32>) -> Option<Self> {
        let min_length = min_length.unwrap_or(0);
        if min_length < 0 || max_length.is_some_and(|max| max < min_length) { return None; }
        Some(Self { subtypes, min_length, max_length })
    }

    /// Normalized lower bound, inclusive.
    pub const fn min_length(self) -> i32 { self.min_length }
    /// Upper bound, inclusive, or `None` when no caller maximum applies.
    pub const fn max_length(self) -> Option<i32> { self.max_length }
    /// Whether a fully framed body is eligible for a decode result.
    pub fn accepts(self, subtype: ItfSubtype, length: usize) -> bool {
        self.subtypes.contains(subtype) && length >= self.min_length as usize
            && self.max_length.is_none_or(|max| length <= max as usize)
    }
}

impl Default for ItfOptions {
    fn default() -> Self { Self { subtypes: ItfSubtypeSet::ALL, min_length: 0, max_length: None } }
}

macro_rules! physical_subtypes {
    ($(#[$enum_docs:meta])* $subtype:ident, $(#[$set_docs:meta])* $set:ident,
     {$($(#[$docs:meta])* $variant:ident = $id:literal => $name:literal),+ $(,)?}) => {
        $(#[$enum_docs])*
        #[repr(u8)]
        #[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
        pub enum $subtype {
            $($(#[$docs])* $variant = $id,)+
        }

        impl $subtype {
            /// Decode an exact subtype ID; zero is not a subtype.
            pub const fn from_id(id: u8) -> Option<Self> {
                match id { $($id => Some(Self::$variant),)+ _ => None }
            }

            /// Returns the exact canonical transport name.
            pub const fn as_str(self) -> &'static str {
                match self { $(Self::$variant => $name,)+ }
            }
        }

        $(#[$set_docs])*
        #[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
        pub struct $set(u8);

        impl $set {
            /// No physical subtypes selected.
            pub const EMPTY: Self = Self(0);
            /// Every physical subtype in this family.
            pub const ALL: Self = Self(0 $(| (1 << ($id - 1)))+);
            /// Rejects unrecognized subtype bits.
            pub const fn from_bits(bits: u32) -> Option<Self> {
                if bits & !Self::ALL.bits() == 0 { Some(Self(bits as u8)) } else { None }
            }
            /// Returns the exact requested bits.
            pub const fn bits(self) -> u32 { self.0 as u32 }
            /// Tests a physical subtype without inferring family membership.
            pub const fn contains(self, subtype: $subtype) -> bool { self.with(subtype).0 == self.0 }
            /// Includes exactly one additional physical subtype.
            pub const fn with(self, subtype: $subtype) -> Self { Self(self.0 | (1 << (subtype as u8 - 1))) }
            /// Reports whether this set admits no physical subtype.
            pub const fn is_empty(self) -> bool { self.0 == 0 }
        }

        impl FromIterator<$subtype> for $set {
            fn from_iter<T: IntoIterator<Item = $subtype>>(values: T) -> Self {
                values.into_iter().fold(Self::EMPTY, Self::with)
            }
        }
    };
}

physical_subtypes! {
    /// Physical QR symbol model.
    QrSubtype,
    /// Exact set of selected QR models.
    QrSubtypeSet, {
        /// Original three-finder QR with extension patterns (versions 1–14).
        Model1 = 1 => "MODEL_1",
        /// Three-finder QR with Model 2 structure (versions 1–40).
        Model2 = 2 => "MODEL_2",
        /// Single-finder Micro QR (versions M1–M4).
        MicroQr = 3 => "MICRO_QR",
    }
}

physical_subtypes! {
    /// Standalone PDF417 family selection, separate from variant metadata.
    Pdf417Subtype,
    /// Exact set of selected standalone PDF417 subtypes.
    Pdf417SubtypeSet, {
        /// Full and Compact PDF417.
        Standard = 1 => "STANDARD",
        /// MicroPDF417 with RAP framing, not a linked CC-B component.
        MicroPdf417 = 2 => "MICROPDF417",
    }
}

physical_subtypes! {
    /// Selectable GS1 DataBar physical shapes; output may remain ambiguous.
    DataBarSubtype,
    /// Exact set of selected GS1 DataBar physical shapes.
    DataBarSubtypeSet, {
        /// Single-row Omnidirectional.
        Omnidirectional = 1 => "OMNIDIRECTIONAL",
        /// Single-row Truncated.
        Truncated = 2 => "TRUNCATED",
        /// Two rows with a narrow separator.
        Stacked = 3 => "STACKED",
        /// Two rows with a three-strip separator.
        StackedOmnidirectional = 4 => "STACKED_OMNIDIRECTIONAL",
        /// Limited.
        Limited = 5 => "LIMITED",
        /// Expanded in one row.
        Expanded = 6 => "EXPANDED",
        /// Expanded in two or more rows.
        ExpandedStacked = 7 => "EXPANDED_STACKED",
    }
}

/// Exact requested families with independently typed physical selections.
///
/// Select a parent *and* its physical children. Setting a child preference on
/// a disabled family does not enable it; an enabled family with no children
/// contributes no work.
///
/// ```
/// use barry::{Pdf417Subtype, QrSubtype, ScanOptions, Symbology, SymbologySelection,
///             SymbologySet};
///
/// let micro_qr = SymbologySelection {
///     enabled: SymbologySet::EMPTY.with(Symbology::QrCode),
///     qr_subtypes: [QrSubtype::MicroQr].into_iter().collect(),
///     ..Default::default()
/// };
/// let micro_pdf = SymbologySelection {
///     enabled: SymbologySet::EMPTY.with(Symbology::Pdf417),
///     pdf417_subtypes: [Pdf417Subtype::MicroPdf417].into_iter().collect(),
///     ..micro_qr // retains the QR preference, but QR is no longer enabled
/// };
/// let scan = ScanOptions { symbologies: Some(micro_pdf), ..Default::default() };
/// assert!(!scan.symbologies.unwrap().enabled.contains(Symbology::QrCode));
/// ```
///
/// Use [`ItfOptions::new`] and [`SupplementPolicy`] rather than wire words:
///
/// ```
/// use barry::{EanUpcOptions, ItfOptions, ItfSubtype, SupplementPolicy,
///             Symbology, SymbologySelection};
///
/// let retail = SymbologySelection {
///     enabled: [Symbology::Itf, Symbology::EanUpc].into_iter().collect(),
///     itf: ItfOptions::new([ItfSubtype::Standard].into_iter().collect(),
///                          Some(6), Some(12)).expect("valid digit range"),
///     ean_upc: EanUpcOptions { supplement: SupplementPolicy::ReadIfFound, ..Default::default() },
///     ..Default::default()
/// };
/// assert!(!retail.itf.accepts(ItfSubtype::Standard, 4));
/// ```
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct SymbologySelection {
    /// Explicitly enabled families.
    pub enabled: SymbologySet,
    /// Validated even when the EAN/UPC family is disabled.
    pub ean_upc: EanUpcOptions,
    /// Validated even when ITF is disabled.
    pub itf: ItfOptions,
    /// Exact physical QR subtypes, validated even when QR is disabled.
    pub qr_subtypes: QrSubtypeSet,
    /// Exact standalone PDF417 subtypes, validated when disabled too.
    pub pdf417_subtypes: Pdf417SubtypeSet,
    /// Exact selectable physical DataBar shapes, validated when disabled too.
    pub databar_subtypes: DataBarSubtypeSet,
    /// Read an associated CC-A or CC-B payload when the verified primary is linked.
    /// Defaults to true and does not affect source geometry or family admission.
    pub databar_read_linked_component: bool,
}

impl SymbologySelection {
    /// Validate all ten transport words before admitting work, including disabled families.
    /// Minimum zero and maximum `-1` are the canonical unbounded ITF interval.
    pub fn from_words(enabled: u32, ean_upc_subtypes: u32, supplement_policy: u32,
                      itf_subtypes: u32, itf_min_length: i32, itf_max_length: i32,
                      qr_subtypes: u32, pdf417_subtypes: u32, databar_subtypes: u32,
                      databar_read_linked_component: u32) -> Option<Self> {
        Some(Self {
            enabled: SymbologySet::from_bits(enabled)?,
            ean_upc: EanUpcOptions { subtypes: EanUpcSubtypeSet::from_bits(ean_upc_subtypes)?,
                                    supplement: SupplementPolicy::from_id(supplement_policy)? },
            itf: ItfOptions::new(ItfSubtypeSet::from_bits(itf_subtypes)?,
                Some(itf_min_length), (itf_max_length != -1).then_some(itf_max_length))?,
            qr_subtypes: QrSubtypeSet::from_bits(qr_subtypes)?,
            pdf417_subtypes: Pdf417SubtypeSet::from_bits(pdf417_subtypes)?,
            databar_subtypes: DataBarSubtypeSet::from_bits(databar_subtypes)?,
            databar_read_linked_component: match databar_read_linked_component {
                0 => false,
                1 => true,
                _ => return None,
            },
        })
    }

    pub(crate) const fn effective_families(self) -> SymbologySet {
        let mut enabled = self.enabled;
        if self.ean_upc.subtypes.is_empty() { enabled = enabled.without(Symbology::EanUpc); }
        if self.itf.subtypes.is_empty() { enabled = enabled.without(Symbology::Itf); }
        if self.qr_subtypes.is_empty() { enabled = enabled.without(Symbology::QrCode); }
        if self.pdf417_subtypes.is_empty() { enabled = enabled.without(Symbology::Pdf417); }
        if self.databar_subtypes.is_empty() { enabled = enabled.without(Symbology::Gs1DataBar); }
        enabled
    }

    pub(crate) const fn active_qr(self) -> QrSubtypeSet {
        if self.enabled.has_qr() { self.qr_subtypes } else { QrSubtypeSet::EMPTY }
    }

    pub(crate) const fn active_pdf417(self) -> Pdf417SubtypeSet {
        if self.enabled.has_pdf417() { self.pdf417_subtypes } else { Pdf417SubtypeSet::EMPTY }
    }

    pub(crate) const fn active_databar(self) -> DataBarSubtypeSet {
        if self.enabled.has_databar() { self.databar_subtypes } else { DataBarSubtypeSet::EMPTY }
    }
}

impl From<SymbologySet> for SymbologySelection {
    /// Request these families with the default physical subtype settings.
    fn from(enabled: SymbologySet) -> Self {
        Self { enabled, ean_upc: EanUpcOptions::default(), itf: ItfOptions::default(),
               qr_subtypes: QrSubtypeSet::ALL, pdf417_subtypes: Pdf417SubtypeSet::ALL,
               databar_subtypes: DataBarSubtypeSet::ALL, databar_read_linked_component: true }
    }
}

impl Default for SymbologySelection {
    fn default() -> Self { SymbologySet::ALL.into() }
}

/// Whole-image localization and decoding options; default unlimited, cap 32, all supported formats.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ScanOptions {
    /// Zero is Unlimited; every positive u64 millisecond value is a total-call
    /// duration, without a 1000-ms ceiling. Validation, waits, reader draining and
    /// result snapshot conversion spend the original deadline; OS scheduling may overrun it.
    ///
    /// For a finite application budget, round a positive [`std::time::Duration`]
    /// up and reject zero or overflow rather than accidentally requesting Unlimited.
    ///
    /// ```
    /// use std::num::NonZeroU64;
    /// use std::time::Duration;
    ///
    /// fn finite_ms(duration: Duration) -> Option<NonZeroU64> {
    ///     let ms = duration.as_nanos().div_ceil(1_000_000);
    ///     NonZeroU64::new(u64::try_from(ms).ok()?)
    /// }
    /// assert_eq!(finite_ms(Duration::from_micros(1)).unwrap().get(), 1);
    /// assert_eq!(finite_ms(Duration::ZERO), None);
    /// assert_eq!(finite_ms(Duration::MAX), None);
    /// ```
    pub budget_ms: u64,
/// Region/result capacity in 1–128; default 32.
    pub max_regions: u32,
    /// None means all actual deployment-supported formats; Some(empty) means no search.
    pub symbologies: Option<SymbologySelection>,
}
impl Default for ScanOptions {
    fn default() -> Self { Self { budget_ms: 0, max_regions: 32, symbologies: None } }
}

/// Geometry-only search options; default unlimited, cap 32, all supported formats.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct LocalizationOptions {
/// Total-call milliseconds; zero is Unlimited (default), with no positive-value
/// ceiling below u64::MAX. Original-deadline accounting includes waits/finalization.
    pub budget_ms: u64,
/// Proposal cap in 1–128; default 32.
    pub max_regions: u32,
    /// None selects deployment families with default options.
    /// Supplement policy and ITF digit bounds have no effect on geometry-only search.
    pub symbologies: Option<SymbologySelection>,
}
impl Default for LocalizationOptions {
    fn default() -> Self { Self { budget_ms: 0, max_regions: 32, symbologies: None } }
}

/// Supplied regions have a counted input capacity, not a separate search-region cap.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct DecodeOptions {
/// Total-call milliseconds; zero is Unlimited (default), with no positive-value
/// ceiling below u64::MAX. Original-deadline accounting includes waits/finalization.
    pub budget_ms: u64,
    /// None selects deployment families with default options.
    pub symbologies: Option<SymbologySelection>,
}

/// Persistent execution allocation, selected before image-call timing.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct ExecutionOptions {
    /// Zero uses min(2, available CPUs); positive limits include the caller and
    /// may exceed two, but must not exceed available CPUs. Invalid explicit limits
    /// are rejected, never silently reduced; native helpers are process-wide.
    /// Native recognition uses the parked caller's slot. Increasing the limit
    /// permits more parallel image work, not additional recognition threads.
    pub max_participants: usize,
}

/// Actual computation participation, not a claim that every initialized helper ran.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct ExecutionInfo {
/// CPU availability captured at construction.
    pub available_cpus: usize,
/// Allocated participant cap including the caller.
    pub participant_limit: usize,
/// Initialized process-wide helper capacity on native targets, shared among owners;
/// not a per-owner private allocation or the number necessarily active this call.
    pub pool_helpers: usize,
/// Distinct algorithm participants observed in this call.
    pub participants_used: usize,
/// Peak simultaneously active algorithm participants.
    pub peak_participants: usize,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum FrameMode {
    Scan,
    Localize,
    DecodeRegions,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalog_is_ordered_and_round_trips_sparse_and_empty_profiles() {
        let mut previous = 0;
        for family in SymbologySet::ALL.iter() {
            assert!(family as u8 > previous);
            previous = family as u8;
        }
        let sparse = SymbologySet::EMPTY.with(Symbology::Pdf417).with(Symbology::Code93);
        assert!(sparse.iter().eq([Symbology::Code93, Symbology::Pdf417]));
        assert_eq!(SymbologySet::EMPTY.iter().next(), None);
        for set in [SymbologySet::EMPTY, sparse, SymbologySet::ALL] {
            assert_eq!(set.iter().collect::<SymbologySet>(), set);
        }
        let none = ScanOptions {
            symbologies: Some(SymbologySet::EMPTY.iter().collect::<SymbologySet>().into()),
            ..Default::default()
        };
        assert_eq!(ScanOptions::default().symbologies, None);
        assert!(none.symbologies.unwrap().effective_families().is_empty());
    }

    #[test]
    fn exact_requests_do_not_expand_canonical_subtypes_or_deployment_capability() {
        let retail = [Symbology::EanUpc, Symbology::EanUpc].into_iter().collect::<SymbologySet>();
        assert_eq!(retail.bits(), 0x20000);
        assert!(!retail.allows_name("UPC_A"));
        assert!(retail.pattern_family(0));
        assert!(!retail.pattern_family(1));
        let mixed = retail.with(Symbology::Pdf417);
        assert!(!mixed.is_subset_of(retail));
        assert!(mixed.is_subset_of(SymbologySet::ALL));
        assert!(mixed.has_pdf417());
        assert!(!mixed.allows_name("MICROPDF417"));
        assert_eq!(SymbologySet::ALL.bits(), 0xfee70);
        assert!(!SymbologySet::from_bits(0x7ee70).unwrap().has_han_xin());
        assert!(SymbologySet::from_bits(0x100000).is_none());
        assert!(SymbologySet::from_bits(0x1000).is_none());
        assert!(SymbologySet::from_bits(mixed.bits()).unwrap() == mixed);
        assert!(SymbologySet::from_bits(1 << 31).is_none());
        assert!(SymbologySet::EMPTY.is_empty());
        assert!(!SymbologySet::EMPTY.has_linear());
        assert!(!SymbologySet::EMPTY.has_pdf417());
        let itf = SymbologySet::EMPTY.with(Symbology::Itf);
        assert_eq!(itf.bits(), 0x40000);
        assert!(itf.pattern_family(4) && itf.has_linear());
        assert!(itf.allows_name("ITF"));
        assert!(!itf.allows_name("ITF_14"));
    }

    #[test]
    fn nested_options_validate_even_when_inactive() {
        let request = SymbologySelection::from_words(0x60000, 0, 4, 7, 0, 0, 7, 3, 127, 1).unwrap();
        assert_eq!(request.enabled.bits(), 0x60000);
        assert_eq!(request.effective_families().bits(), 0x40000);
        assert_eq!(request.ean_upc.supplement, SupplementPolicy::Require2Or5);
        assert!(!request.itf.accepts(ItfSubtype::Iata2Of5, 1));
        assert!(SymbologySelection::from_words(0x1ffff, 15, 0, 7, 0, -1, 7, 3, 127, 1).is_none());
        assert!(SymbologySelection::from_words(0, 16, 0, 7, 0, -1, 7, 3, 127, 1).is_none());
        assert!(SymbologySelection::from_words(0, 15, 5, 7, 0, -1, 7, 3, 127, 1).is_none());
        for (subtypes, min, max) in [(8, 0, -1), (7, -1, -1), (7, 0, -2), (7, 5, 4)] {
            assert!(SymbologySelection::from_words(0, 15, 0, subtypes, min, max, 7, 3, 127, 1).is_none());
        }
        let dormant = SymbologySelection::from_words(0x40000, 15, 0, 0, i32::MAX, -1, 7, 3, 127, 0).unwrap();
        assert!(dormant.effective_families().is_empty());
        assert!(!dormant.databar_read_linked_component);
        assert!(SymbologySelection::default().databar_read_linked_component);
        for bad in [2, u32::MAX] {
            assert!(SymbologySelection::from_words(0, 15, 0, 7, 0, -1, 7, 3, 127, bad).is_none());
        }
    }

    #[test]
    fn physical_children_never_enable_a_parent_or_admit_unknown_bits() {
        let enabled = SymbologySet::EMPTY.with(Symbology::QrCode).with(Symbology::Pdf417);
        let request = SymbologySelection::from_words(enabled.bits(), 15, 0, 7, 0, -1, 0, 2, 64, 1).unwrap();
        assert_eq!(request.enabled, enabled);
        assert_eq!(request.effective_families(), SymbologySet::EMPTY.with(Symbology::Pdf417));
        assert!(request.pdf417_subtypes.contains(Pdf417Subtype::MicroPdf417));
        assert!(request.databar_subtypes.contains(DataBarSubtype::ExpandedStacked));
        for (qr, pdf, db) in [(8, 3, 127), (7, 4, 127), (7, 3, 128)] {
            assert!(SymbologySelection::from_words(0, 15, 0, 7, 0, -1, qr, pdf, db, 1).is_none());
        }
    }
}
