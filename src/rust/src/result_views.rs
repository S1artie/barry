// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Borrowed application views over an independent barcode snapshot.

use crate::{Barcode, Symbology};

impl Barcode {
    /// The observed family, or `None` if the public tag is not a known name.
    /// The tag alone identifies the family; unrelated metadata never overrides it.
    pub fn family(&self) -> Option<Symbology> {
        Symbology::from_name(&self.symbology)
    }

    /// The stored text, including an available empty string and any control characters.
    /// For an exact-byte family, returns `None` if the matching metadata is missing
    /// or reports unavailable text. An unknown family has no text projection.
    pub fn text_view(&self) -> Option<&str> {
        self.payload_views().0
    }

    /// Exact message bytes, possibly empty, borrowed from the matching Data Matrix,
    /// PDF417, Aztec, MaxiCode, DotCode or Han Xin metadata. Returns `None` for missing
    /// metadata or other families; QR text and separate DataBar transmissions are
    /// never repackaged as an original byte stream.
    pub fn exact_payload(&self) -> Option<&[u8]> {
        self.payload_views().1
    }

    fn payload_views(&self) -> (Option<&str>, Option<&[u8]>) {
        use Symbology::*;
        let exact = match self.family() {
            Some(DataMatrix) => self.data_matrix_info.as_ref().map(|i| (i.has_text, &i.payload_bytes)),
            Some(Pdf417) => self.pdf417_info.as_ref().map(|i| (i.has_text, &i.payload_bytes)),
            Some(Aztec) => self.aztec_info.as_ref().map(|i| (i.has_text, &i.payload_bytes)),
            Some(MaxiCode) => self.maxicode_info.as_ref().map(|i| (i.has_text, &i.payload_bytes)),
            Some(DotCode) => self.dotcode_info.as_ref().map(|i| (i.has_text, &i.payload_bytes)),
            Some(HanXin) => self.han_xin_info.as_ref().map(|i| (i.has_text, &i.payload_bytes)),
            Some(Code128 | Code39 | Code93 | Itf | EanUpc | QrCode | Gs1DataBar) => {
                return (Some(&self.text), None);
            }
            None => return (None, None),
        };
        match exact {
            Some((has_text, bytes)) => (has_text.then_some(self.text.as_str()), Some(bytes.as_slice())),
            None => (None, None),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{AztecInfo, DataBarInfo, DataBarLayout, DataBarLinkage, DataBarPacket,
                DataMatrixInfo, DotCodeInfo, MaxiCodeInfo, Pdf417Info, Pdf417Variant};

    // Deliberately caller-edited: several metadata arms coexist. Only the tag's
    // arm may supply evidence, regardless of declaration order or payload contents.
    fn record() -> Barcode {
        Barcode {
            text: String::new(), symbology: Symbology::DataMatrix.as_str().into(),
            left: 0, top: 0, right: 1, bottom: 1, corners: [0., 0., 1., 0., 1., 1., 0., 1.],
            votes: 1, scanlines: 0, fit_error: 0.,
            qr_info: None, ean_upc_info: None, itf_info: None,
            han_xin_info: None,
            data_matrix_info: Some(DataMatrixInfo {
                payload_bytes: vec![0, 0xff], has_text: false, rows: 10, columns: 10, eci: -1,
                gs1: false, corrected_codewords: 0, macro_kind: 0, sequence_index: -1,
                sequence_count: 0, sequence_file_id: -1, reader_programming: false,
                fnc1_position: 0, application_indicator: -1,
            }),
            pdf417_info: Some(Pdf417Info {
                payload_bytes: vec![], has_text: true, variant: Pdf417Variant::Micro,
                rows: 11, columns: 1, error_correction_level: None, error_correction_codewords: 7,
                corrected_codewords: 0, eci: None, eci_controls: vec![],
                reader_initialization: false, macro_info: None,
            }),
            aztec_info: Some(AztecInfo {
                payload_bytes: vec![0x1d], has_text: true, compact: true, layers: 1,
                data_codewords: 5, corrected_codewords: 0, mode_corrected_codewords: 0,
                eci_controls: vec![], gs1: false, reader_initialization: false,
                sequence_index: -1, sequence_count: 0, sequence_id_bytes: vec![],
            }),
            maxicode_info: Some(MaxiCodeInfo {
                payload_bytes: vec![0x80], has_text: false, mode: 4, postal_code: None,
                country_code: None, service_class: None, primary_corrected_codewords: 0,
                secondary_corrected_codewords: 0, eci_controls: vec![], sequence_index: -1,
                sequence_count: 0,
            }),
            dotcode_info: Some(DotCodeInfo {
                payload_bytes: vec![0, 0x1d], has_text: true, rows: 9, columns: 20, mask: 0,
                corrected_codewords: 0, gs1: false, reader_programming: false, macro_format: None,
                eci_controls: vec![], sequence_index: None, sequence_count: None,
            }),
            data_bar_info: Some(DataBarInfo {
                layout: DataBarLayout::Limited, data_rows: 1, linkage: DataBarLinkage::CcB,
                primary_length: 14, secondary_offset: Some(15),
                extra_packets: vec![DataBarPacket { identifier: "]e2", bytes: vec![0xff] }],
            }),
        }
    }

    #[test]
    fn exact_views_borrow_only_the_tagged_payload_even_when_text_is_empty_or_unavailable() {
        let mut record = record();
        let bytes = &record.data_matrix_info.as_ref().unwrap().payload_bytes;
        assert_eq!(record.family(), Some(Symbology::DataMatrix));
        assert_eq!(record.exact_payload(), Some([0, 0xff].as_slice()));
        assert!(std::ptr::eq(record.exact_payload().unwrap(), bytes.as_slice()));
        assert_eq!(record.text_view(), None);

        record.symbology = Symbology::Pdf417.as_str().into();
        assert_eq!(record.text_view(), Some(""));
        assert_eq!(record.exact_payload(), Some([].as_slice()));
        record.pdf417_info = None;
        assert_eq!(record.family(), Some(Symbology::Pdf417));
        assert_eq!((record.text_view(), record.exact_payload()), (None, None));

        for (family, text, expected, bytes) in [
            (Symbology::Aztec, "\x1d", Some("\x1d"), &[0x1d][..]),
            (Symbology::MaxiCode, "ignored", None, &[0x80][..]),
            (Symbology::DotCode, "\0\x1d", Some("\0\x1d"), &[0, 0x1d][..]),
        ] {
            record.symbology = family.as_str().into();
            record.text = text.into();
            assert_eq!(record.text_view(), expected);
            assert_eq!(record.exact_payload(), Some(bytes));
        }
    }

    #[test]
    fn ordinary_views_never_reencode_or_join_packets_and_unknown_tags_have_no_views() {
        let mut record = record();
        for family in [Symbology::QrCode, Symbology::Code128, Symbology::Gs1DataBar] {
            record.symbology = family.as_str().into();
            record.text = "01234567890123\x1dABC".into();
            assert!(std::ptr::eq(record.text_view().unwrap(), record.text.as_str()));
            assert_eq!(record.exact_payload(), None);
        }
        assert_eq!(record.data_bar_info.as_ref().unwrap().extra_packets[0].bytes, [0xff]);
        record.symbology = "MICROPDF417".into(); // child name, not a family
        assert_eq!((record.family(), record.text_view(), record.exact_payload()), (None, None, None));
    }
}
