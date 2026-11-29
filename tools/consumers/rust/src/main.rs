// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Independent raw-grayscale consumer of Barry's owned Rust API.
//! Raw10 path requests use sixteen TAB fields; --decode-regions adds an absolute
//! JSON path containing only eight-number quads. Explicit --raw-stdin replaces
//! paths with quad-JSON and pixel lengths, followed by both binary segments.
//! Budget 0 is unlimited; positive u64 milliseconds select an explicit timeout.
//!
//! Requests borrow owned pixels through one synchronous operation; the
//! scanner/region decoder keeps reusable scratch, while returned records own
//! their payloads and geometry. JSON reports binary matrix bytes and separate
//! DataBar packets alongside counted text, and elapsed values in milliseconds.
//! A persistent owner is reused sequentially; EOF drops ownership before the
//! close acknowledgement. Deadline stops retain only completed records rather
//! than converting an expired finite duration to the unlimited zero sentinel.
use barry::{DataBarLayout, DataBarLinkage, DecodeOptions, ExecutionOptions, ExecutionInfo, ItfSubtype, SymbologySet,
            DecodingResult, GrayFrame, InitError, LocalizationOptions, LocalizationResult, LocalizationStop, Quad, Region,
            RegionDecoder, ScanError, ScanOptions, Scanner, Symbology, SymbologySelection, OPTIONS_CONTRACT_VERSION};
use std::fmt::Write as _;
use std::io::{self, BufRead, Read, Write};
use std::path::Path;
use std::time::Instant;

mod pdf417_selftest;
mod databar_selftest;

const RAW_PROTOCOL_VERSION: u32 = 11;
const NATIVE_MASK: u32 = 0xfee70;
const MAX_RAW_STDIN_HEADER: usize = 512;
const MAX_RAW_STDIN_QUADS: usize = 64 * 1024;
const MAX_RAW_STDIN_EXTENT: u64 = 100_000_000;

#[derive(Clone, Copy, PartialEq)]
enum Mode { Scan, Localize, Supplied }

/// Quote Unicode text for JSON while preserving control characters as escapes.
fn quote(value: &str) -> String {
    let mut out = String::from("\"");
    for ch in value.chars() {
        match ch {
            '"' => out.push_str("\\\""), '\\' => out.push_str("\\\\"),
            ch if ch.is_control() => { write!(out, "\\u{:04x}", ch as u32).unwrap(); }
            ch => out.push(ch),
        }
    }
    out.push('"'); out
}
fn error(message: &str) -> String { format!("{{\"error\":{}}}", quote(message)) }
fn require(ok: bool, message: &str) -> Result<(), String> {
    if ok { Ok(()) } else { Err(message.into()) }
}
fn stop(value: LocalizationStop) -> &'static str {
    match value { LocalizationStop::Complete => "complete", LocalizationStop::Deadline => "deadline",
        LocalizationStop::RegionLimit => "region_limit", LocalizationStop::WorkLimit => "work_limit" }
}
/// Reject nonfinite output coordinates before emitting clockwise x,y pairs.
fn corners_json(corners: &[f64; 8]) -> Result<String, String> {
    require(corners.iter().all(|x| x.is_finite()), "non-finite output geometry")?;
    Ok(format!("{:?}", corners))
}
/// Enforce format-specific text constraints without trimming meaningful bytes.
fn valid_text(text: &str, symbology: &str) -> bool {
    match symbology {
        "EAN_UPC" => return matches!(text.len(), 8 | 10 | 12 | 13 | 14 | 15 | 17 | 18)
            && text.bytes().all(|value| value.is_ascii_digit()),
        "QR_CODE" | "DATA_MATRIX" | "PDF417" | "AZTEC" | "MAXICODE" => return text.len() <= 8192,
        "DOTCODE" => return text.len() <= 7370,
        "HAN_XIN" => return text.len() <= 13056,
        "GS1_DATABAR" => return (1..=512).contains(&text.len())
            && text.bytes().all(|value| matches!(value, 0x1d | b' '..=b'~')),
        "CODE_128" => return !text.is_empty() && text.len() <= 256
            && text.chars().all(|value| u32::from(value) <= 255),
        "CODE_39" => return (1..=64).contains(&text.len()) && text.bytes().all(|value|
            b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%".contains(&value)),
        "CODE_93" => return (1..=120).contains(&text.len()) && text.is_ascii(),
        "ITF" => (1..=128).contains(&text.len()) && text.bytes().all(|value| value.is_ascii_digit()),
        _ => false,
    }
}

fn valid_itf_text(text: &str, subtype: ItfSubtype) -> bool {
    if !valid_text(text, "ITF") { return false; }
    let length = text.len();
    let gtin14 = length == 14 && text.bytes().enumerate().map(|(i, value)|
        u32::from(value - b'0') * if i % 2 == 0 { 3 } else { 1 }).sum::<u32>() % 10 == 0;
    match subtype {
        ItfSubtype::Standard => length % 2 == 0 && !gtin14,
        ItfSubtype::Iata2Of5 => length <= 81,
        ItfSubtype::Itf14 => gtin14,
    }
}
/// Validate QR correction/append evidence and distinguish matrix from line votes.
fn qr_json(barcode: &barry::Barcode) -> Result<String, String> {
    let Some(qr) = &barcode.qr_info else {
        require(barcode.symbology != "QR_CODE"
            && if ["DATA_MATRIX", "PDF417", "AZTEC", "MAXICODE", "DOTCODE", "HAN_XIN"]
                .contains(&barcode.symbology.as_str()) { barcode.votes == 1 && barcode.scanlines == 0 }
               else { (2..=21).contains(&barcode.votes) && barcode.votes <= barcode.scanlines && barcode.scanlines <= 21 },
            "invalid barcode evidence")?;
        return Ok("null".into());
    };
    let physical = match qr.subtype {
        barry::QrSubtype::Model1 => (1..=14).contains(&qr.version) && qr.fnc1 == 0
            && ["L", "M", "Q", "H"].contains(&qr.error_correction),
        barry::QrSubtype::Model2 => (1..=40).contains(&qr.version)
            && ["L", "M", "Q", "H"].contains(&qr.error_correction),
        barry::QrSubtype::MicroQr => qr.fnc1 == 0 && qr.sequence_count == 0 && qr.mask <= 3
            && match (qr.version, qr.error_correction) {
                (1, "DETECTION_ONLY") => qr.corrected_codewords == 0,
                (2 | 3 | 4, "L" | "M") | (4, "Q") => true,
                _ => false,
            },
    };
    require(barcode.symbology == "QR_CODE" && barcode.votes == 1 && barcode.scanlines == 0
        && physical
        && (0..=7).contains(&qr.mask) && (0..=3706).contains(&qr.corrected_codewords)
        && (0..=2).contains(&qr.fnc1)
        && if qr.fnc1 == 2 { (0..=255).contains(&qr.application_indicator) }
           else { qr.application_indicator == -1 }, "invalid QR evidence")?;
    require((qr.sequence_count == 0 && qr.sequence_index == -1 && qr.sequence_parity == -1)
        || ((1..=16).contains(&qr.sequence_count)
            && (0..qr.sequence_count).contains(&qr.sequence_index)
            && (0..=255).contains(&qr.sequence_parity)), "invalid QR sequence")?;
    Ok(format!("{{\"subtype\":{},\"version\":{},\"error_correction\":{},\"mask\":{},\"corrected_codewords\":{},\"fnc1\":{},\"application_indicator\":{},\"sequence_index\":{},\"sequence_count\":{},\"sequence_parity\":{}}}",
        quote(qr.subtype.as_str()), qr.version, quote(qr.error_correction), qr.mask, qr.corrected_codewords, qr.fnc1,
        qr.application_indicator, qr.sequence_index, qr.sequence_count, qr.sequence_parity))
}

/// Serialize authoritative Data Matrix bytes independently of text availability.
fn dm_json(barcode: &barry::Barcode) -> Result<String, String> {
    let Some(dm) = &barcode.data_matrix_info else {
        require(barcode.symbology != "DATA_MATRIX", "missing DM metadata")?;
        return Ok("null".into());
    };
    require(barcode.symbology == "DATA_MATRIX" && dm.payload_bytes.len() <= 4096
        && (dm.has_text || barcode.text.is_empty()), "invalid DM payload")?;
    let mut raw = String::from("[");
    for (i, byte) in dm.payload_bytes.iter().enumerate() {
        if i != 0 { raw.push(','); }
        write!(raw, "{byte}").unwrap();
    }
    raw.push(']');
    Ok(format!("{{\"payload_bytes\":{},\"has_text\":{},\"rows\":{},\"columns\":{},\"eci\":{},\"gs1\":{},\"corrected_codewords\":{},\"macro\":{},\"sequence_index\":{},\"sequence_count\":{},\"sequence_file_id\":{},\"reader_programming\":{},\"fnc1_position\":{},\"application_indicator\":{}}}",
        raw,dm.has_text,dm.rows,dm.columns,dm.eci,dm.gs1,dm.corrected_codewords,dm.macro_kind,
        dm.sequence_index,dm.sequence_count,dm.sequence_file_id,dm.reader_programming,dm.fnc1_position,dm.application_indicator))
}

/// Validate PDF variant/layout/ECI/Macro evidence before emitting owned payloads.
fn pdf417_json(barcode: &barry::Barcode) -> Result<String, String> {
    let stacked = barcode.symbology == "PDF417";
    let Some(pdf) = &barcode.pdf417_info else {
        require(!stacked, "missing PDF417 metadata")?;
        return Ok("null".into());
    };
    require(stacked && barcode.qr_info.is_none() && barcode.data_matrix_info.is_none()
        && barcode.votes == 1 && barcode.scanlines == 0
        && pdf.payload_bytes.len() <= 4096 && (pdf.has_text || barcode.text.is_empty())
        && pdf.corrected_codewords <= pdf.error_correction_codewords,
        "invalid PDF417 payload or evidence")?;
    let variant = match pdf.variant {
        barry::Pdf417Variant::Full => "full",
        barry::Pdf417Variant::Compact => "compact",
        barry::Pdf417Variant::Micro => "micro",
    };
    let capacity = usize::from(pdf.rows) * usize::from(pdf.columns);
    if variant == "micro" {
        require(pdf.error_correction_level.is_none()
            && (4..=44).contains(&pdf.rows) && (1..=4).contains(&pdf.columns)
            && (7..=50).contains(&pdf.error_correction_codewords)
            && capacity > usize::from(pdf.error_correction_codewords), "invalid MicroPDF417 layout")?;
    } else {
        require(barcode.symbology == "PDF417"
            && (3..=90).contains(&pdf.rows) && (1..=30).contains(&pdf.columns)
            && capacity <= 928 && capacity > usize::from(pdf.error_correction_codewords)
            && pdf.error_correction_level.is_some_and(|level|
                level <= 8 && pdf.error_correction_codewords == (2_u16 << level)),
            "invalid PDF417 layout")?;
    }
    require(pdf.eci.is_none_or(|value| value <= 899), "invalid PDF417 charset")?;
    let mut controls = String::from("[");
    let mut previous = 0;
    let mut last_charset = None;
    for (index, &(offset, codeword, assignment)) in pdf.eci_controls.iter().enumerate() {
        require(offset >= previous && offset <= pdf.payload_bytes.len()
            && match codeword {
                927 => assignment <= 899,
                926 => (900..=810899).contains(&assignment),
                925 => (810900..=811799).contains(&assignment),
                _ => false,
            }, "invalid PDF417 ECI control")?;
        if codeword == 927 { last_charset = Some(assignment); }
        previous = offset;
        if index != 0 { controls.push(','); }
        write!(controls, "[{offset},{codeword},{assignment}]").unwrap();
    }
    controls.push(']');
    require(pdf.eci == last_charset, "inconsistent PDF417 charset")?;
    let macro_json = if let Some(value) = &pdf.macro_info {
        require(value.segment_index <= 99999 && value.file_id.len() <= 8192
            && value.optional_fields.len() <= 928
            && value.optional_fields.iter().all(|&word| word <= 928), "invalid PDF417 Macro metadata")?;
        format!("{{\"segment_index\":{},\"file_id\":{},\"last_segment\":{},\"optional_fields\":{:?}}}",
            value.segment_index, quote(&value.file_id), value.last_segment, value.optional_fields)
    } else { "null".into() };
    Ok(format!("{{\"payload_bytes\":{:?},\"has_text\":{},\"variant\":{},\"rows\":{},\"columns\":{},\"error_correction_level\":{},\"error_correction_codewords\":{},\"corrected_codewords\":{},\"eci\":{},\"eci_controls\":{},\"reader_initialization\":{},\"macro_info\":{}}}",
        pdf.payload_bytes, pdf.has_text, quote(variant), pdf.rows, pdf.columns,
        pdf.error_correction_level.map_or_else(|| "null".into(), |v| v.to_string()),
        pdf.error_correction_codewords, pdf.corrected_codewords,
        pdf.eci.map_or_else(|| "null".into(), |v| v.to_string()), controls,
        pdf.reader_initialization, macro_json))
}

/// Serialize the tagged byte snapshot; ECI offsets index payload octets, not text.
fn write_aztec_json(out: &mut String, barcode: &barry::Barcode) -> Result<(), String> {
    let Some(a) = &barcode.aztec_info else {
        require(barcode.symbology != "AZTEC", "missing Aztec metadata")?;
        out.push_str("null");
        return Ok(());
    };
    require(barcode.symbology == "AZTEC" && (a.has_text || barcode.text.is_empty())
        && a.payload_bytes.len() + a.sequence_id_bytes.len() <= 8192 && a.eci_controls.len() <= 1664
        && (1..=if a.compact { 4 } else { 32 }).contains(&a.layers),
        "invalid Aztec bytes or layout")?;
    let layers = usize::from(a.layers);
    let width = match layers { 1..=2 => 6, 3..=8 => 8, 9..=22 => 10, _ => 12 };
    let words = ((if a.compact { 88 } else { 112 }) + 16 * layers) * layers / width;
    let data = usize::from(a.data_codewords);
    let flag = if a.compact { 32 } else { 1024 };
    require((1..=(words - 3).min(2 * flag)).contains(&data)
        && usize::from(a.corrected_codewords) <= words - data
        && a.mode_corrected_codewords <= if a.compact { 5 } else { 6 },
        "invalid Aztec mode or correction count")?;
    require(!a.reader_initialization || ((if a.compact { layers == 1 } else { layers <= 22 })
        && data <= flag && data + flag > words), "invalid Aztec reader initialization")?;
    require((a.sequence_index == -1 && a.sequence_count == 0 && a.sequence_id_bytes.is_empty())
        || ((2..=26).contains(&a.sequence_count) && a.sequence_index >= 0
            && (a.sequence_index as u32) < a.sequence_count), "invalid Aztec append")?;
    write!(out, concat!("{{\"payload_bytes\":{:?},\"has_text\":{},\"compact\":{},\"layers\":{},",
        "\"data_codewords\":{},\"corrected_codewords\":{},\"mode_corrected_codewords\":{},\"eci_controls\":["),
        a.payload_bytes, a.has_text, a.compact, a.layers, a.data_codewords,
        a.corrected_codewords, a.mode_corrected_codewords).unwrap();
    let mut previous = 0;
    for (index, &(offset, assignment)) in a.eci_controls.iter().enumerate() {
        require(offset >= previous && offset <= a.payload_bytes.len() && assignment <= 999999
            && (!a.has_text || matches!(assignment, 3 | 26)), "invalid Aztec ECI control")?;
        previous = offset;
        if index != 0 { out.push(','); }
        write!(out, "[{offset},{assignment}]").unwrap();
    }
    write!(out, concat!("],\"gs1\":{},\"reader_initialization\":{},\"sequence_index\":{},",
        "\"sequence_count\":{},\"sequence_id_bytes\":{:?}}}"),
        a.gs1, a.reader_initialization, a.sequence_index, a.sequence_count, a.sequence_id_bytes).unwrap();
    Ok(())
}

fn write_maxicode_json(out: &mut String, barcode: &barry::Barcode) -> Result<(), String> {
    let Some(m) = &barcode.maxicode_info else {
        require(barcode.symbology != "MAXICODE", "missing MaxiCode metadata")?;
        out.push_str("null");
        return Ok(());
    };
    require(barcode.symbology == "MAXICODE" && (2..=6).contains(&m.mode)
        && (m.has_text || barcode.text.is_empty()) && m.payload_bytes.len() <= 144 && m.eci_controls.len() <= 144
        && m.primary_corrected_codewords <= 10 && m.secondary_corrected_codewords <= if m.mode == 5 { 56 } else { 40 },
        "invalid MaxiCode mode, data or correction counts")?;
    let postal = m.postal_code.as_deref();
    let country = m.country_code.as_deref();
    let service = m.service_class.as_deref();
    let three_digits = |value: &str| value.len() == 3 && value.bytes().all(|b| b.is_ascii_digit());
    require(match (m.mode, postal, country, service) {
        (2, Some(p), Some(c), Some(s)) =>
            (1..=9).contains(&p.len()) && p.bytes().all(|b| b.is_ascii_digit()) && three_digits(c) && three_digits(s),
        (3, Some(p), Some(c), Some(s)) =>
            p.len() == 6 && p.bytes().all(|b| b.is_ascii_uppercase() || b == b' ' || (34..=58).contains(&b))
                && three_digits(c) && three_digits(s),
        (4..=6, None, None, None) => true,
        _ => false,
    }, "invalid MaxiCode carrier")?;
    require((m.sequence_index == -1 && m.sequence_count == 0)
        || ((2..=8).contains(&m.sequence_count) && (0..m.sequence_count as i32).contains(&m.sequence_index)),
        "invalid MaxiCode append")?;
    write!(out, "{{\"payload_bytes\":{:?},\"has_text\":{},\"mode\":{}",
        m.payload_bytes, m.has_text, m.mode).unwrap();
    for (name, value) in [("postal_code", postal), ("country_code", country), ("service_class", service)] {
        write!(out, ",\"{name}\":").unwrap();
        if let Some(value) = value { out.push_str(&quote(value)); } else { out.push_str("null"); }
    }
    write!(out, concat!(",\"primary_corrected_codewords\":{},\"secondary_corrected_codewords\":{},",
        "\"sequence_index\":{},\"sequence_count\":{},\"eci_controls\":["),
        m.primary_corrected_codewords, m.secondary_corrected_codewords, m.sequence_index, m.sequence_count).unwrap();
    let mut previous = 0;
    for (index, &(offset, assignment)) in m.eci_controls.iter().enumerate() {
        require(offset >= previous && offset <= m.payload_bytes.len() && assignment <= 999999
            && (!m.has_text || matches!(assignment, 3 | 26)), "invalid MaxiCode ECI control")?;
        previous = offset;
        if index != 0 { out.push(','); }
        write!(out, "[{offset},{assignment}]").unwrap();
    }
    out.push_str("]}");
    Ok(())
}

fn write_data_bar_json(out: &mut String, barcode: &barry::Barcode) -> Result<(), String> {
    let Some(d) = &barcode.data_bar_info else {
        require(barcode.symbology != "GS1_DATABAR", "missing DataBar metadata")?;
        out.push_str("null");
        return Ok(());
    };
    require(barcode.symbology == "GS1_DATABAR", "unexpected DataBar metadata")?;
    let (layout, row_range) = match d.layout {
        DataBarLayout::OmnidirectionalOrTruncated => ("OMNIDIRECTIONAL_OR_TRUNCATED", 1..=1),
        DataBarLayout::Stacked => ("STACKED", 2..=2),
        DataBarLayout::StackedOmnidirectional => ("STACKED_OMNIDIRECTIONAL", 2..=2),
        DataBarLayout::Limited => ("LIMITED", 1..=1),
        DataBarLayout::Expanded => ("EXPANDED", 1..=1),
        DataBarLayout::ExpandedStacked => ("EXPANDED_STACKED", 2..=11),
        DataBarLayout::StackedUnspecified => ("STACKED_UNSPECIFIED", 2..=2),
    };
    let linkage = match d.linkage {
        DataBarLinkage::Standalone => "STANDALONE",
        DataBarLinkage::LinkedUnread => "LINKED_UNREAD",
        DataBarLinkage::CcA => "CC_A",
        DataBarLinkage::CcB => "CC_B",
    };
    let text = barcode.text.as_bytes();
    require(row_range.contains(&d.data_rows) && (1..=text.len()).contains(&d.primary_length),
        "invalid DataBar primary metadata")?;
    require(match d.linkage {
        DataBarLinkage::Standalone | DataBarLinkage::LinkedUnread =>
            d.secondary_offset.is_none() && d.primary_length == text.len() && d.extra_packets.is_empty(),
        DataBarLinkage::CcA | DataBarLinkage::CcB => d.secondary_offset.is_some_and(|offset|
            offset <= text.len() && (offset < text.len() || !d.extra_packets.is_empty())
                && (offset == d.primary_length
                    || (offset == d.primary_length + 1 && text.get(d.primary_length) == Some(&0x1d)))),
    }, "invalid DataBar secondary boundary")?;
    write!(out, "{{\"layout\":\"{layout}\",\"data_rows\":{},\"linkage\":\"{linkage}\",\"primary_length\":{},\"secondary_offset\":",
        d.data_rows, d.primary_length).unwrap();
    if let Some(offset) = d.secondary_offset { write!(out, "{offset}").unwrap(); }
    else { out.push_str("null"); }
    out.push_str(",\"extra_packets\":[");
    for (index, packet) in d.extra_packets.iter().enumerate() {
        require(match packet.identifier {
            "]e1" => !packet.bytes.is_empty(),
            "]e2" => d.linkage == DataBarLinkage::CcB && index + 1 == d.extra_packets.len(),
            _ => false,
        }, "invalid DataBar packet")?;
        if index != 0 { out.push(','); }
        write!(out, "{{\"identifier\":\"{}\",\"bytes\":{:?}}}", packet.identifier, packet.bytes).unwrap();
    }
    out.push_str("]}");
    Ok(())
}

fn write_dotcode_json(out: &mut String, barcode: &barry::Barcode) -> Result<(), String> {
    let Some(info) = &barcode.dotcode_info else {
        require(barcode.symbology != "DOTCODE", "missing DotCode metadata")?;
        out.push_str("null");
        return Ok(());
    };
    require(barcode.symbology == "DOTCODE" && barcode.votes == 1 && barcode.scanlines == 0,
        "foreign DotCode metadata or evidence")?;
    write!(out, concat!("{{\"payload_bytes\":{:?},\"has_text\":{},\"rows\":{},\"columns\":{},",
        "\"mask\":{},\"corrected_codewords\":{},\"gs1\":{},\"reader_programming\":{},\"macro_format\":"),
        info.payload_bytes, info.has_text, info.rows, info.columns, info.mask,
        info.corrected_codewords, info.gs1, info.reader_programming).unwrap();
    if let Some(digits) = info.macro_format {
        require(digits.iter().all(u8::is_ascii_digit), "invalid DotCode macro format")?;
        write!(out, "\"{}{}\"", char::from(digits[0]), char::from(digits[1])).unwrap();
    } else {
        out.push_str("null");
    }
    out.push_str(",\"eci_controls\":[");
    for (index, &(offset, assignment)) in info.eci_controls.iter().enumerate() {
        if index != 0 { out.push(','); }
        write!(out, "[{offset},{assignment}]").unwrap();
    }
    if let (Some(index), Some(count)) = (info.sequence_index, info.sequence_count) {
        write!(out, "],\"sequence_index\":{index},\"sequence_count\":{count}}}").unwrap();
    } else {
        require(info.sequence_index.is_none() && info.sequence_count.is_none(),
            "invalid DotCode append part")?;
        out.push_str("],\"sequence_index\":null,\"sequence_count\":null}");
    }
    Ok(())
}

fn write_han_xin_json(out: &mut String, barcode: &barry::Barcode) -> Result<(), String> {
    let Some(info) = &barcode.han_xin_info else {
        require(barcode.symbology != "HAN_XIN", "missing Han Xin metadata")?;
        out.push_str("null");
        return Ok(());
    };
    require(barcode.symbology == "HAN_XIN" && barcode.votes == 1 && barcode.scanlines == 0
        && (1..=84).contains(&info.version) && (1..=4).contains(&info.level) && info.mask <= 3
        && info.corrected_codewords <= 2332
        && info.payload_bytes.len() <= 7827 && info.eci_controls.len() <= 2176
        && (info.has_text || barcode.text.is_empty()) && (!info.gs1 || info.eci_controls.is_empty()),
        "invalid Han Xin metadata")?;
    write!(out, concat!("{{\"payload_bytes\":{:?},\"has_text\":{},\"version\":{},\"level\":{},",
        "\"mask\":{},\"corrected_codewords\":{},\"gs1\":{},\"eci_controls\":["),
        info.payload_bytes, info.has_text, info.version, info.level, info.mask, info.corrected_codewords,
        info.gs1).unwrap();
    let mut previous = 0;
    for (index, &(offset, assignment)) in info.eci_controls.iter().enumerate() {
        require(offset >= previous && offset <= info.payload_bytes.len() && assignment <= 999999,
            "invalid Han Xin ECI")?;
        if index != 0 { out.push(','); }
        write!(out, "[{offset},{assignment}]").unwrap();
        previous = offset;
    }
    out.push_str("]}");
    Ok(())
}

fn ean_upc_json(barcode: &barry::Barcode) -> Result<String, String> {
    let Some(info) = &barcode.ean_upc_info else {
        require(barcode.symbology != "EAN_UPC", "missing EAN/UPC metadata")?;
        return Ok("null".into());
    };
    let primary_length = info.subtype.primary_len();
    let length = usize::from(info.supplement_length);
    let suffix = barcode.ean_upc_supplement();
    require(barcode.symbology == "EAN_UPC" && matches!(length, 0 | 2 | 5)
        && barcode.text.len() == primary_length + length
        && (if length == 0 { suffix.is_none() } else { suffix == barcode.text.get(primary_length..) }),
        "invalid EAN/UPC metadata")?;
    Ok(format!("{{\"subtype\":{},\"supplement\":{}}}", quote(info.subtype.as_str()),
        suffix.map_or_else(|| "null".into(), quote)))
}

fn write_itf_json(out: &mut String, barcode: &barry::Barcode) -> Result<(), String> {
    let Some(info) = &barcode.itf_info else {
        require(barcode.symbology != "ITF", "missing ITF metadata")?;
        out.push_str("null");
        return Ok(());
    };
    require(barcode.symbology == "ITF" && valid_itf_text(&barcode.text, info.subtype)
        && (2..=21).contains(&barcode.votes) && barcode.votes <= barcode.scanlines && barcode.scanlines <= 21
        && barcode.qr_info.is_none() && barcode.data_matrix_info.is_none() && barcode.pdf417_info.is_none()
        && barcode.aztec_info.is_none() && barcode.maxicode_info.is_none() && barcode.data_bar_info.is_none()
        && barcode.dotcode_info.is_none() && barcode.ean_upc_info.is_none(), "invalid ITF metadata")?;
    write!(out, "{{\"subtype\":\"{}\"}}", info.subtype.as_str()).unwrap();
    Ok(())
}

fn execution_json(e: ExecutionInfo) -> String {
    format!("{{\"available_cpus\":{},\"participant_limit\":{},\"pool_helpers\":{},\"participants_used\":{},\"peak_participants\":{}}}",e.available_cpus,e.participant_limit,e.pool_helpers,e.participants_used,e.peak_participants)
}
/// Serialize decoded snapshots with native and independently measured outer timing.
fn decoding_json(result: &DecodingResult, outer: f64) -> Result<String, String> {
    require(result.elapsed_ms.is_finite() && result.localization_ms.is_finite(), "non-finite timing")?;
    let mut out = String::from("{\"barcodes\":[");
    for (i, b) in result.barcodes.iter().enumerate() {
        require((b.symbology == "ITF" || valid_text(&b.text, &b.symbology))
            && b.fit_error.is_finite() && b.fit_error >= 0.0, "invalid barcode output")?;
        if i != 0 { out.push(','); }
        write!(out, "{{\"text\":{},\"symbology\":{},\"left\":{},\"top\":{},\"right\":{},\"bottom\":{},\"corners\":{},\"votes\":{},\"scanlines\":{},\"fit_error\":{:?},\"qr_info\":{},\"data_matrix_info\":{},\"pdf417_info\":{},\"aztec_info\":",
            quote(&b.text), quote(&b.symbology), b.left, b.top, b.right, b.bottom,
            corners_json(&b.corners)?, b.votes, b.scanlines, b.fit_error, qr_json(b)?, dm_json(b)?, pdf417_json(b)?).unwrap();
        write_aztec_json(&mut out, b)?;
        out.push_str(",\"maxicode_info\":");
        write_maxicode_json(&mut out, b)?;
        out.push_str(",\"data_bar_info\":");
        write_data_bar_json(&mut out, b)?;
        out.push_str(",\"dotcode_info\":");
        write_dotcode_json(&mut out, b)?;
        out.push_str(",\"han_xin_info\":");
        write_han_xin_json(&mut out, b)?;
        write!(out, ",\"ean_upc_info\":{}", ean_upc_json(b)?).unwrap();
        out.push_str(",\"itf_info\":");
        write_itf_json(&mut out, b)?;
        out.push('}');
    }
    write!(out, "],\"complete\":{},\"stop_reason\":{},\"elapsed_ms\":{:?},\"localization_ms\":{:?},\"outer_elapsed_ms\":{:?}}}",
        result.complete, quote(stop(result.stop_reason)), result.elapsed_ms, result.localization_ms, outer).unwrap();
    out.pop(); write!(out, ",\"execution\":{}}}",execution_json(result.execution)).unwrap();
    Ok(out)
}
/// Serialize geometry-only snapshots without implying a successful decode.
fn localization_json(result: &LocalizationResult, outer: f64) -> Result<String, String> {
    require(result.elapsed_ms.is_finite(), "non-finite timing")?;
    let mut out = String::from("{\"regions\":[");
    for (i, r) in result.regions.iter().enumerate() {
        if i != 0 { out.push(','); }
        write!(out, "{{\"left\":{},\"top\":{},\"right\":{},\"bottom\":{},\"corners\":{}}}",
               r.left, r.top, r.right, r.bottom, corners_json(&r.corners)?).unwrap();
    }
    write!(out, "],\"complete\":{},\"stop_reason\":{},\"elapsed_ms\":{:?},\"outer_elapsed_ms\":{:?}}}",
           result.complete, quote(stop(result.stop_reason)), result.elapsed_ms, outer).unwrap();
    out.pop(); write!(out, ",\"execution\":{}}}",execution_json(result.execution)).unwrap();
    Ok(out)
}
/// Reject relative/control-containing protocol paths without reading their files.
fn path(value: &str) -> Result<&Path, String> {
    require(Path::new(value).is_absolute() && !value.chars().any(|c| c.is_control()),
            "path must be absolute without control characters")?;
    Ok(Path::new(value))
}
/// Parse decimal-only u64 fields; overflow remains a request error.
fn unsigned(value: &str) -> Result<u64, String> {
    require(!value.is_empty() && (value.len() == 1 || !value.starts_with('0'))
        && value.bytes().all(|c| c.is_ascii_digit()), "invalid unsigned field")?;
    value.parse().map_err(|_| "unsigned field overflow".into())
}

/// Parse normalized ITF bounds without allowing signs or alternate zero spellings.
fn itf_bound(value: &str) -> Result<i32, String> {
    if value == "-1" { return Ok(-1); }
    i32::try_from(unsigned(value)?).map_err(|_| "ITF bound exceeds signed 32-bit range".into())
}

// Restricted, strict JSON grammar: arrays of exactly eight JSON numbers only.
struct QuadJson<'a> { data: &'a [u8], at: usize }
impl<'a> QuadJson<'a> {
    fn ws(&mut self) { while self.at < self.data.len() && b" \t\r\n".contains(&self.data[self.at]) { self.at += 1; } }
    fn take(&mut self, c: u8) -> bool {
        self.ws(); if self.data.get(self.at) == Some(&c) { self.at += 1; true } else { false }
    }
    fn number(&mut self) -> Result<f64, String> {
        self.ws(); let start = self.at;
        if self.data.get(self.at) == Some(&b'-') { self.at += 1; }
        if self.data.get(self.at) == Some(&b'0') { self.at += 1; }
        else {
            let first = self.at;
            while self.data.get(self.at).is_some_and(u8::is_ascii_digit) { self.at += 1; }
            require(self.at > first, "invalid JSON number")?;
        }
        if self.data.get(self.at) == Some(&b'.') {
            self.at += 1; let first = self.at;
            while self.data.get(self.at).is_some_and(u8::is_ascii_digit) { self.at += 1; }
            require(self.at > first, "invalid JSON fraction")?;
        }
        if self.data.get(self.at).is_some_and(|c| *c == b'e' || *c == b'E') {
            self.at += 1;
            if self.data.get(self.at).is_some_and(|c| *c == b'+' || *c == b'-') { self.at += 1; }
            let first = self.at;
            while self.data.get(self.at).is_some_and(u8::is_ascii_digit) { self.at += 1; }
            require(self.at > first, "invalid JSON exponent")?;
        }
        std::str::from_utf8(&self.data[start..self.at]).map_err(|_| "invalid JSON")?
            .parse().map_err(|_| "invalid JSON number".into())
    }
    fn parse(mut self, regions: &mut Vec<Quad>) -> Result<(), String> {
        require(self.take(b'['), "expected JSON quad list")?;
        regions.clear();
        if !self.take(b']') {
            loop {
                require(regions.len() < 128 && self.take(b'['), "invalid region list")?;
                let mut corners = [0.0; 8];
                for (i, x) in corners.iter_mut().enumerate() {
                    if i != 0 { require(self.take(b','), "expected coordinate separator")?; }
                    *x = self.number()?;
                }
                require(self.take(b']'), "expected eight coordinates")?;
                regions.push(Quad::from_corners(corners).map_err(|e| e.to_string())?);
                if self.take(b']') { break; }
                require(self.take(b','), "expected region separator")?;
            }
        }
        self.ws(); require(self.at == self.data.len(), "trailing JSON content")?;
        Ok(())
    }
}
/// The shared options prefix, followed by the transport-specific fields.
fn request_fields(line: &str) -> Result<([&str; 15], std::str::Split<'_, char>), String> {
    let mut fields = line.split('\t');
    let mut words = [""; 15];
    for word in &mut words {
        *word = fields.next().ok_or("incorrect raw protocol10 field count")?;
    }
    Ok((words, fields))
}

struct Request {
    width: u32,
    height: u32,
    stride: usize,
    extent: u64,
    budget_ms: u64,
    cap: u32,
    selection: SymbologySelection,
}

impl Request {
    fn decode_quads(&self, data: &[u8], regions: &mut Vec<Quad>) -> Result<(), String> {
        QuadJson { data, at: 0 }.parse(regions)?;
        require(regions.len() == self.cap as usize, "region cap must equal supplied count")
    }
}

#[derive(Default)]
struct RawStdin {
    header: Vec<u8>,
    quads: Vec<u8>,
    regions: Vec<Quad>,
    pixels: Vec<u8>,
}

impl RawStdin {
    fn read_segment<'a>(input: &mut impl Read, storage: &'a mut Vec<u8>, len: usize, name: &str)
        -> Result<&'a [u8], String> {
        // Hold the high-water length so smaller frames never reinitialize pixels.
        if storage.len() < len {
            storage.resize(len, 0);
        }
        let segment = &mut storage[..len];
        input.read_exact(segment).map_err(|e| format!("cannot read raw stdin {name}: {e}"))?;
        Ok(segment)
    }

    fn request(&mut self, input: &mut impl BufRead, consumer: &mut Consumer) -> Result<Option<String>, String> {
        self.header.clear();
        // The same buffered reader owns any read-ahead from the header or bodies.
        let count = input.by_ref().take(MAX_RAW_STDIN_HEADER as u64).read_until(b'\n', &mut self.header)
            .map_err(|e| format!("cannot read raw stdin header: {e}"))?;
        if count == 0 {
            return Ok(None);
        }
        require(self.header.pop() == Some(b'\n'), "oversized or truncated raw stdin header")?;
        let header = std::str::from_utf8(&self.header).map_err(|_| "invalid raw stdin header")?;
        let (words, mut fields) = request_fields(header)?;
        let (Some(quads), Some(pixels), None) = (fields.next(), fields.next(), fields.next()) else {
            return Err("incorrect raw stdin field count".into());
        };
        let request = consumer.request_options(words)?;
        let (quad_len, pixel_len) = (unsigned(quads)?, unsigned(pixels)?);
        require(pixel_len == request.extent && pixel_len <= MAX_RAW_STDIN_EXTENT, "invalid raw stdin pixel extent")?;
        require(if consumer.mode == Mode::Supplied { (2..=MAX_RAW_STDIN_QUADS as u64).contains(&quad_len) }
                else { quad_len == 0 }, "invalid raw stdin quad length")?;
        if consumer.mode == Mode::Supplied {
            let data = Self::read_segment(input, &mut self.quads, quad_len as usize, "quads")?;
            request.decode_quads(data, &mut self.regions)?;
        }
        let pixels = Self::read_segment(input, &mut self.pixels, pixel_len as usize, "pixels")?;
        consumer.evaluate(request, pixels, &self.regions).map(Some)
    }
}

/// Exactly one mode-specific scratch owner; no owner is shared between requests.
struct Consumer { mode: Mode, scanner: Option<Scanner>, decoder: Option<RegionDecoder> }
impl Consumer {
    /// Finish constructing the selected owner before reporting readiness.
    fn new(mode: Mode, execution: ExecutionOptions) -> Result<Self, InitError> {
        Ok(Self { mode, scanner: if mode != Mode::Supplied { Some(Scanner::try_with_execution_options(execution)?) } else { None },
               decoder: if mode == Mode::Supplied { Some(RegionDecoder::try_with_execution_options(execution)?) } else { None } })
    }
    fn supported_symbologies(&self) -> SymbologySet {
        match (&self.scanner, &self.decoder) {
            (Some(scanner), _) => scanner.supported_symbologies(),
            (_, Some(decoder)) => decoder.supported_symbologies(),
            _ => unreachable!("consumer has one initialized owner"),
        }
    }
    /// Load caller-owned paths, then invoke the same operation as stdin mode.
    fn request(&mut self, line: &str) -> Result<String, String> {
        let (words, mut fields) = request_fields(line)?;
        let image_path = fields.next().ok_or("incorrect raw protocol10 field count")?;
        let regions_path = fields.next();
        require(regions_path.is_some() == (self.mode == Mode::Supplied) && fields.next().is_none(),
            "incorrect raw protocol10 field count")?;
        let request = self.request_options(words)?;
        let pixels = std::fs::read(path(image_path)?).map_err(|e| format!("cannot read raw image: {e}"))?;
        let mut regions = Vec::new();
        if let Some(regions_path) = regions_path {
            let data = std::fs::read(path(regions_path)?).map_err(|e| format!("cannot read regions: {e}"))?;
            request.decode_quads(&data, &mut regions)?;
        }
        self.evaluate(request, &pixels, &regions)
    }

    fn request_options(&self, [w, h, s, b, mask, subtypes, policy, itf_subtypes, itf_min, itf_max,
        qr_mask, pdf_mask, db_mask, db_read_linked, cap]: [&str; 15]) -> Result<Request, String> {
        let (w, h, s, b, c) = (unsigned(w)?, unsigned(h)?, unsigned(s)?, unsigned(b)?, unsigned(cap)?);
        require((1..=65535).contains(&w) && (1..=65535).contains(&h) && w * h <= 100_000_000, "invalid image dimensions")?;
        let extent = s.checked_mul(h - 1).and_then(|v| v.checked_add(w))
            .filter(|&v| v <= isize::MAX as u64 && s >= w && s <= isize::MAX as u64)
            .ok_or("invalid stride")?;
        require(c <= 128 && (c > 0 || self.mode == Mode::Supplied), "invalid options")?;
        let mask = u32::try_from(unsigned(mask)?).map_err(|_| "unknown symbology mask")?;
        let subtypes = u32::try_from(unsigned(subtypes)?).map_err(|_| "unknown EAN/UPC subtype mask")?;
        let policy = u32::try_from(unsigned(policy)?).map_err(|_| "unknown EAN/UPC supplement policy")?;
        let itf_subtypes = u32::try_from(unsigned(itf_subtypes)?).map_err(|_| "unknown ITF subtype mask")?;
        let selection = SymbologySelection::from_words(mask, subtypes, policy, itf_subtypes,
            itf_bound(itf_min)?, itf_bound(itf_max)?,
            u32::try_from(unsigned(qr_mask)?).map_err(|_| "unknown QR subtype mask")?,
            u32::try_from(unsigned(pdf_mask)?).map_err(|_| "unknown PDF417 subtype mask")?,
            u32::try_from(unsigned(db_mask)?).map_err(|_| "unknown DataBar subtype mask")?,
            u32::try_from(unsigned(db_read_linked)?).map_err(|_| "invalid DataBar linked-component selection")?
        ).ok_or("invalid selection")?;
        require(selection.enabled.is_subset_of(self.supported_symbologies()),
            "requested symbology is unsupported by this native owner")?;
        Ok(Request { width: w as u32, height: h as u32, stride: s as usize, extent,
                     budget_ms: b, cap: c as u32, selection })
    }

    /// Start timing after transfer and quad parsing, just before the public API.
    /// Results own their storage and are serialized before the next scratch reuse.
    fn evaluate(&mut self, request: Request, pixels: &[u8], regions: &[Quad]) -> Result<String, String> {
        let Request { width: w, height: h, stride: s, budget_ms: b, cap: c, selection, .. } = request;
        let requested = Some(selection);
        let start=Instant::now();
        let mut response = match self.mode {
            Mode::Localize => {
                let r=self.scanner.as_mut().unwrap().find_regions_gray(pixels,w,h,s,LocalizationOptions {budget_ms:b,max_regions:c,symbologies:requested}).map_err(|e| e.to_string())?;
                localization_json(&r,start.elapsed().as_secs_f64()*1000.0)
            }
            _ => {
                let r=if self.mode == Mode::Supplied {
                    let frame = GrayFrame::strided(pixels, w, h, s).map_err(|e| e.to_string())?;
                    self.decoder.as_mut().unwrap().decode_quads_frame(frame, regions, DecodeOptions {budget_ms:b,symbologies:requested})
                } else { self.scanner.as_mut().unwrap().scan_gray(pixels,w,h,s,ScanOptions {budget_ms:b,max_regions:c,symbologies:requested}) }.map_err(|e| e.to_string())?;
                let outer = start.elapsed().as_secs_f64() * 1000.0;
                for barcode in &r.barcodes {
                    require(selection.enabled.allows_name(&barcode.symbology),
                        "barcode result outside original family selection")?;
                    if let Some(info) = &barcode.qr_info {
                        require(selection.qr_subtypes.contains(info.subtype), "QR result outside original selection")?;
                    }
                    if let Some(info) = &barcode.pdf417_info {
                        require(selection.pdf417_subtypes.contains(info.subtype()), "PDF417 result outside original selection")?;
                    }
                    if let Some(info) = &barcode.data_bar_info {
                        require(info.layout.matches(selection.databar_subtypes), "DataBar result outside original selection")?;
                        require(selection.databar_read_linked_component
                            || !matches!(info.linkage, DataBarLinkage::CcA | DataBarLinkage::CcB),
                            "DataBar linked component outside original selection")?;
                    }
                    if let Some(info) = &barcode.itf_info {
                        require(selection.enabled.contains(Symbology::Itf) && selection.itf.accepts(info.subtype, barcode.text.len()),
                            "ITF result outside original selection")?;
                    }
                }
                decoding_json(&r, outer)
            }
        }?;
        response.pop();
        write!(response, concat!(",\"request_options\":{{\"protocol_version\":{},\"options_contract\":{},",
            "\"budget_ms\":{b},\"enabled_mask\":{mask},\"ean_upc_subtypes\":{subtypes},",
            "\"supplement_policy\":{policy},\"itf_subtypes\":{itf_subtypes},\"itf_min_length\":{itf_min},",
            "\"itf_max_length\":{itf_max},\"qr_subtypes\":{qr_mask},\"pdf417_subtypes\":{pdf_mask},",
            "\"databar_subtypes\":{db_mask},\"databar_read_linked_component\":{db_read_linked},\"max_regions\":{c}}}}}"),
            RAW_PROTOCOL_VERSION, OPTIONS_CONTRACT_VERSION, b=b, mask=selection.enabled.bits(),
            subtypes=selection.ean_upc.subtypes.bits(), policy=selection.ean_upc.supplement as u32,
            itf_subtypes=selection.itf.subtypes.bits(), itf_min=selection.itf.min_length(),
            itf_max=selection.itf.max_length().unwrap_or(-1), qr_mask=selection.qr_subtypes.bits(),
            pdf_mask=selection.pdf417_subtypes.bits(), db_mask=selection.databar_subtypes.bits(),
            db_read_linked=u32::from(selection.databar_read_linked_component), c=c).unwrap();
        Ok(response)
    }
}

// ISO digit encodings used only to render independent self-test truth, before calls.
const L: [&str;10]=["0001101","0011001","0010011","0111101","0100011","0110001","0101111","0111011","0110111","0001011"];
const G: [&str;10]=["0100111","0110011","0011011","0100001","0011101","0111001","0000101","0010001","0001001","0010111"];
/// Rasterize independent linear encoding truth and return its known body quad.
fn fixture(kind: usize) -> (Vec<u8>, Region, &'static str, &'static str) {
    let (text,sym,digits,parity)=match kind {
        0 => ("4006381333931","EAN_13","4006381333931","LGLLGG"),
        1 => ("96385074","EAN_8","96385074","LLLL"),
        2 => ("036000291452","UPC_A","0036000291452","LLLLLL"),
        _ => ("04252614","UPC_E","425261","GLGGLL"),
    };
    let mut bits=String::from("101");
    if kind == 3 {
        for (d,p) in digits.bytes().zip(parity.bytes()) { bits.push_str(if p==b'L' {L[(d-b'0') as usize]} else {G[(d-b'0') as usize]}); }
        bits.push_str("010101");
    } else {
        let half=if kind == 1 {4} else {6}; let offset=if kind == 1 {0} else {1};
        for i in 0..half { let d=(digits.as_bytes()[i+offset]-b'0') as usize;
            bits.push_str(if parity.as_bytes()[i]==b'L' {L[d]} else {G[d]}); }
        bits.push_str("01010");
        for d in digits[offset+half..].bytes() { for c in L[(d-b'0') as usize].bytes() { bits.push(if c==b'0' {'1'} else {'0'}); } }
        bits.push_str("101");
    }
    let left=320-bits.len()*3/2; let right=left+bits.len()*3;
    let mut pixels=vec![255;640*480];
    for y in 180..300 { for (i,b) in bits.bytes().enumerate() { if b==b'1' {pixels[y*640+left+i*3..y*640+left+i*3+3].fill(0);} } }
    (pixels,Region {left:left as u32,top:180,right:right as u32,bottom:300,
        corners:[left as f64,180.0,right as f64,180.0,right as f64,300.0,left as f64,300.0]},text,sym)
}

/// EAN-13 followed by `05` (L0/G5: 05 mod 4 = 1), a 9X gap and shorter add-on bars.
fn ean_upc_self_test() -> Result<(), String> {
    let (mut pixels, region, _, _) = fixture(0);
    for y in 198..288 {
        for (i, bit) in b"10110001101010111001".iter().enumerate() {
            if *bit == b'1' {
                let x = region.right as usize + (9 + i) * 3;
                pixels[y * 640 + x..y * 640 + x + 3].fill(0);
            }
        }
    }
    let mut scanner = Scanner::try_new().map_err(|e| e.to_string())?;
    let mut decoder = RegionDecoder::try_new().map_err(|e| e.to_string())?;
    for (policy, count) in [(2, 1), (3, 0)] {
        let symbologies = Some(SymbologySelection::from_words(0x20000, 1, policy, 7, 0, -1, 7, 3, 127, 1)
            .ok_or("invalid EAN/UPC test selection")?);
        let scan = scanner.scan_gray(&pixels, 640, 480, 640, ScanOptions {
            symbologies, ..ScanOptions::default()
        }).map_err(|e| e.to_string())?;
        let supplied = decoder.decode_regions_gray(&pixels, 640, 480, 640, std::slice::from_ref(&region),
            DecodeOptions { budget_ms: 0, symbologies }).map_err(|e| e.to_string())?;
        for result in [scan, supplied] {
            require(result.barcodes.len() == count && (result.complete
                || count == 0 && result.stop_reason == LocalizationStop::WorkLimit),
                "EAN/UPC supplement policy")?;
            if let Some(b) = result.barcodes.first() {
                require(b.symbology == "EAN_UPC" && b.text == "400638133393105"
                    && ean_upc_json(b)? == r#"{"subtype":"EAN_13","supplement":"05"}"#,
                    "EAN/UPC exact supplemental text or metadata")?;
            }
        }
    }
    Ok(())
}
// Independent Zint 2.15.0 ECC200 text output, not decoder-produced matrices.
// Rows are MSB-first hexadecimal nibbles; the final two bits are right padding.
const DM_TEXT_ROWS: [u32; 10] = [
    0xAA8, 0xA5C, 0x988, 0xE8C, 0x900, 0xC74, 0x9A8, 0xF54, 0x838, 0xFFC,
];
const DM_SHORT_ROWS: [u32; 10] = [
    0xAA8, 0xD8C, 0x8D0, 0x9AC, 0x940, 0x92C, 0xD30, 0xCF4, 0xC20, 0xFFC,
];
const DM_BINARY_ROWS: [u32; 8] = [
    0xAAAA8, 0xE0014, 0xD4C68, 0xBC504, 0xA7160, 0xFDEC4, 0xD0858, 0xFFFFC,
];
/// Expand logical ECC200 modules into an owned grayscale image and body geometry.
fn datamatrix_fixture(rows: &[u32], columns: usize) -> (Vec<u8>, Region) {
    const WIDTH: usize = 256;
    const HEIGHT: usize = 192;
    const MODULE: usize = 6;
    const MARGIN: usize = 64;
    let padded_columns = ((columns + 3) / 4) * 4;
    let mut pixels = vec![255; WIDTH * HEIGHT];
    for (row, &bits) in rows.iter().enumerate() {
        for column in 0..columns {
            if bits & (1_u32 << (padded_columns - 1 - column)) != 0 {
                let left = MARGIN + column * MODULE;
                for y in MARGIN + row * MODULE..MARGIN + (row + 1) * MODULE {
                    pixels[y * WIDTH + left..y * WIDTH + left + MODULE].fill(0);
                }
            }
        }
    }
    let right = MARGIN + columns * MODULE;
    let bottom = MARGIN + rows.len() * MODULE;
    (pixels, Region {
        left: MARGIN as u32, top: MARGIN as u32, right: right as u32, bottom: bottom as u32,
        corners: [MARGIN as f64, MARGIN as f64, right as f64, MARGIN as f64,
                  right as f64, bottom as f64, MARGIN as f64, bottom as f64],
    })
}

// Immutable Zint 2.15.0 ECC200 text output for the bytes 41 42 43 ("ABC"),
// independently written as 16x16 and 16x48 symbols, not sampled decoder output.
// The rectangular symbol has two 16x24 regions; retain every region's tracks.
const DM_ILLUMINATION_SQUARE_ROWS: [&str; 16] = [
    "1010101010101010",
    "1011000001011001",
    "1000010011101000",
    "1011110100000011",
    "1000011010011010",
    "1000111011101011",
    "1001111100011000",
    "1000101101010011",
    "1011000101111010",
    "1111010111100011",
    "1001000000000000",
    "1110000010101011",
    "1011100000000110",
    "1010001110111101",
    "1100000010000010",
    "1111111111111111",
];
const DM_ILLUMINATION_RECTANGULAR_ROWS: [&str; 16] = [
    "101010101010101010101010101010101010101010101010",
    "101100000000000100111001110101100101011011001111",
    "100001001101111111010010110100011001000010100000",
    "101111010010101110001011100111101111111001011001",
    "100001101010101010111010101000011111011000001000",
    "100011101100000001000011100100011000010001010111",
    "100111110010111101011110111001101010110111010010",
    "100010110111001101111001110110110101110011001011",
    "101100101001001101010000100010001111001110100000",
    "111101110001001100101011110000100010111001100011",
    "100101010001100000011100100000011000010000001010",
    "111000101110001101000001111011111101011111010011",
    "101100111000000110011100110101100000100000100000",
    "100110111001111101011111110110100111010000110011",
    "111110001011100001101110111001011111110001100010",
    "111111111111111111111111111111111111111111111111",
];
/// Apply controlled illumination/ink polarity to independent logical fixture rows.
fn datamatrix_illumination_fixture(
    rows: &[&str], glare: bool, reversed_ink: bool,
) -> (Vec<u8>, u32, u32, Region) {
    // Match the independent illumination rasterization in
    // tests/test_datamatrix_geometry.py: constant 5x5 modules, 12-pixel quiet zone.
    // Outer tracks keep contrast; internal region tracks receive the same light.
    const MODULE: usize = 5;
    const MARGIN: usize = 12;
    let columns = rows[0].len();
    let width = columns * MODULE + 2 * MARGIN;
    let height = rows.len() * MODULE + 2 * MARGIN;
    let mut pixels = vec![if reversed_ink { 0 } else { 255 }; width * height];
    for (row, bits) in rows.iter().enumerate() {
        for (column, bit) in bits.bytes().enumerate() {
            let interior = row != 0 && row + 1 != rows.len()
                && column != 0 && column + 1 != columns;
            let gray = if glare {
                if bit == b'1' { if interior { 145 } else { 55 } } else { 235 }
            } else if bit == b'1' { 20 } else if interior { 110 } else { 200 };
            let gray = if reversed_ink { 255 - gray } else { gray };
            let left = MARGIN + column * MODULE;
            for y in MARGIN + row * MODULE..MARGIN + (row + 1) * MODULE {
                pixels[y * width + left..y * width + left + MODULE].fill(gray);
            }
        }
    }
    let right = MARGIN + columns * MODULE;
    let bottom = MARGIN + rows.len() * MODULE;
    (pixels, width as u32, height as u32, Region {
        left: MARGIN as u32, top: MARGIN as u32, right: right as u32, bottom: bottom as u32,
        corners: [MARGIN as f64, MARGIN as f64, right as f64, MARGIN as f64,
                  right as f64, bottom as f64, MARGIN as f64, bottom as f64],
    })
}

/// Exercise supplied geometry, binary/text distinctions and owned snapshots on reuse.
fn supplied_self_test() -> Result<(), String> {
    for (symbology, text) in [
        ("CODE_39", " 00AZ-. $/+% "), ("CODE_93", "\0\n\u{7f} 001"),
        ("ITF", "00"), ("ITF", "00123"), ("ITF", "10012345000017"),
        ("GS1_DATABAR", "10ABC\x1d21123"),
    ] {
        require(valid_text(text, symbology), "valid new typed text rejected")?;
    }
    for (symbology, text) in [
        ("CODE_39", ""), ("CODE_39", "*"), ("CODE_39", "a"), ("CODE_39", "A\0"),
        ("CODE_39", "é"), ("CODE_93", ""), ("CODE_93", "\u{80}"),
        ("ITF", " 00 "), ("ITF", "0\0"), ("ITF", "1001234500001A"),
        ("UNKNOWN", "00"), ("GS1_DATABAR", ""), ("GS1_DATABAR", "10\nABC"),
    ] {
        require(!valid_text(text, symbology), "malformed new typed text accepted")?;
    }
    for (symbology, character, maximum) in [
        ("CODE_39", "A", 64), ("CODE_93", "\0", 120), ("ITF", "0", 128), ("GS1_DATABAR", "1", 512),
    ] {
        require(valid_text(&character.repeat(maximum), symbology)
            && !valid_text(&character.repeat(maximum + 2), symbology), "new typed text bound")?;
    }
    require(valid_itf_text("10012345000018", ItfSubtype::Standard)
        && !valid_itf_text("10012345000017", ItfSubtype::Standard)
        && valid_itf_text("10012345000017", ItfSubtype::Itf14)
        && !valid_itf_text("10012345000018", ItfSubtype::Itf14)
        && valid_itf_text("10012345000017", ItfSubtype::Iata2Of5)
        && valid_itf_text("00123", ItfSubtype::Iata2Of5)
        && !valid_itf_text("00123", ItfSubtype::Standard)
        && !valid_itf_text(&"0".repeat(82), ItfSubtype::Iata2Of5), "ITF typed text boundary")?;
    require(quote("\0\n\u{7f}") == "\"\\u0000\\u000a\\u007f\"", "Code93 JSON controls")?;
    let mut decoder=RegionDecoder::try_new().map_err(|e| e.to_string())?;
    for kind in 0..4 {
        let (pixels,region,text,sym)=fixture(kind); let original=pixels.clone();
        let empty=decoder.decode_regions_gray(&pixels,640,480,640,&[region.clone()],DecodeOptions {budget_ms:1001,symbologies:Some(SymbologySet::EMPTY.into())}).map_err(|e|e.to_string())?;
        require(empty.complete && empty.barcodes.is_empty() && empty.localization_ms==0.0,"empty supplied set searched")?;
        let retained=decoder.decode_regions_gray(&pixels,640,480,640,&[region.clone()], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e|e.to_string())?;
        require(retained.barcodes.len()==1 && retained.barcodes[0].text==text && retained.barcodes[0].symbology=="EAN_UPC"
            && retained.barcodes[0].ean_upc_info.as_ref().is_some_and(|info| info.subtype.as_str() == sym)
            && retained.barcodes[0].ean_upc_supplement().is_none()
            && retained.barcodes[0].votes>=2 && retained.barcodes[0].scanlines>=2 && retained.localization_ms==0.0
            && retained.complete && retained.stop_reason==LocalizationStop::Complete,"unlimited four-subtype supplied acceptance")?;
        let snapshot=retained.barcodes.clone();
        let mut padded=vec![73;647*479+640];
        for y in 0..480 {padded[y*647..y*647+640].copy_from_slice(&pixels[y*640..(y+1)*640]);}
        let r=decoder.decode_regions_gray(&padded,640,480,647,&[region], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e|e.to_string())?;
        require(r.barcodes==snapshot,"padding changes supplied results")?;
        let empty=decoder.decode_regions_gray(&[255],1,1,1,&[], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e|e.to_string())?;
        require(empty.complete && empty.barcodes.is_empty() && empty.localization_ms==0.0,"empty supplied decode")?;
        require(retained.barcodes==snapshot && pixels==original,"owned supplied result or input changed")?;
    }
    // Independent StartA,NUL,newline,CodeB,FNC4,'a',checksum1,stop.
    let widths = b"2114121114221422111141311141311211242221222331112";
    let mut pixels = vec![255; 640 * 480];
    let mut x = 185;
    for (index, width) in widths.iter().enumerate() {
        let end = x + usize::from(*width - b'0') * 3;
        if index % 2 == 0 {
            for y in 180..300 { pixels[y * 640 + x..y * 640 + end].fill(0); }
        }
        x = end;
    }
    let region = Region { left: 185, top: 220, right: 455, bottom: 260,
        corners: [185.0, 220.0, 455.0, 220.0, 455.0, 260.0, 185.0, 260.0] };
    let retained = decoder.decode_regions_gray(&pixels,640,480,640,&[region], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e|e.to_string())?;
    require(retained.barcodes.len() == 1 && retained.barcodes[0].symbology == "CODE_128"
        && retained.barcodes[0].text.as_bytes() == b"\0\n\xc3\xa1", "Code128 counted Unicode decode")?;
    let json = decoding_json(&retained, 0.0)?;
    require(json.contains("\\u0000\\u000aá"), "Code128 JSON escaping")?;
    decoder.decode_regions_gray(&[255],1,1,1,&[], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e|e.to_string())?;
    require(retained.barcodes[0].text == "\0\ná", "Code128 owned Unicode snapshot")?;
    let invalid=Region {left:0,top:0,right:1,bottom:1,corners:[0.0;8]};
    require(decoder.decode_regions_gray(&[255],1,1,1,&[invalid], DecodeOptions { budget_ms: 1, symbologies: None }).is_err(),"invalid geometry accepted at deadline")?;
    // Exercise the real supplied-region ABI with an owned byte-only result
    // retained across a different text symbol and subsequent empty reuse.
    let (binary_pixels, binary_region) = datamatrix_fixture(&DM_BINARY_ROWS, 18);
    let (text_pixels, text_region) = datamatrix_fixture(&DM_TEXT_ROWS, 10);
    let binary_input = binary_pixels.clone();
    let text_input = text_pixels.clone();
    let mut binary_result = decoder.decode_regions_gray(
        &binary_pixels, 256, 192, 256, &[binary_region], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e| e.to_string())?;
    require(binary_result.complete && binary_result.stop_reason == LocalizationStop::Complete
        && binary_result.localization_ms == 0.0 && binary_result.barcodes.len() == 1,
        "Data Matrix binary supplied completion")?;
    {
        let barcode = &binary_result.barcodes[0];
        let dm = barcode.data_matrix_info.as_ref().ok_or("missing binary Data Matrix metadata")?;
        require(barcode.symbology == "DATA_MATRIX" && barcode.text.is_empty()
            && barcode.qr_info.is_none() && barcode.votes == 1 && barcode.scanlines == 0
            && dm.payload_bytes.as_slice() == &[0x00_u8, 0xff] && !dm.has_text
            && dm.rows == 8 && dm.columns == 18,
            "Data Matrix binary typed payload and matrix consensus")?;
    }
    let binary_snapshot = binary_result.barcodes.clone();
    let text_result = decoder.decode_regions_gray(
        &text_pixels, 256, 192, 256, &[text_region], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e| e.to_string())?;
    require(text_result.complete && text_result.stop_reason == LocalizationStop::Complete
        && text_result.localization_ms == 0.0 && text_result.barcodes.len() == 1,
        "Data Matrix text supplied completion")?;
    {
        let barcode = &text_result.barcodes[0];
        let dm = barcode.data_matrix_info.as_ref().ok_or("missing text Data Matrix metadata")?;
        require(barcode.symbology == "DATA_MATRIX" && barcode.text == "DM"
            && barcode.qr_info.is_none() && barcode.votes == 1 && barcode.scanlines == 0
            && dm.payload_bytes.as_slice() == b"DM" && dm.has_text
            && dm.rows == 10 && dm.columns == 10,
            "Data Matrix text typed payload and matrix consensus")?;
    }
    let text_snapshot = text_result.barcodes.clone();
    // Shrinking a persistent result exercises tail clearing, not just equal-sized copies.
    let (short_pixels, short_region) = datamatrix_fixture(&DM_SHORT_ROWS, 10);
    let short_input = short_pixels.clone();
    let short_result = decoder.decode_regions_gray(
        &short_pixels, 256, 192, 256, &[short_region], DecodeOptions { budget_ms: 0, symbologies: None }).map_err(|e| e.to_string())?;
    require(short_result.complete && short_result.barcodes.len() == 1
        && short_result.barcodes[0].symbology == "DATA_MATRIX"
        && short_result.barcodes[0].text == "A"
        && short_result.barcodes[0].data_matrix_info.as_ref().is_some_and(|dm|
            dm.payload_bytes.as_slice() == b"A" && dm.has_text && dm.rows == 10 && dm.columns == 10),
        "shorter supplied Data Matrix payload retains bytes or metadata")?;
    let short_snapshot = short_result.barcodes.clone();
    let mut whole_scanner = Scanner::try_new().map_err(|e| e.to_string())?;
    let whole_binary = whole_scanner.scan_gray(
        &binary_pixels, 256, 192, 256, ScanOptions::default()).map_err(|e| e.to_string())?;
    require(whole_binary.complete && whole_binary.barcodes.len() == 1
        && whole_binary.barcodes[0].data_matrix_info.as_ref().is_some_and(|dm|
            dm.payload_bytes.as_slice() == &[0x00_u8, 0xff] && !dm.has_text),
        "whole-image Data Matrix binary baseline")?;
    let whole_snapshot = whole_binary.barcodes.clone();
    let whole_short = whole_scanner.scan_gray(
        &short_pixels, 256, 192, 256, ScanOptions::default()).map_err(|e| e.to_string())?;
    require(whole_short.complete && whole_short.barcodes.len() == 1
        && whole_short.barcodes[0].symbology == "DATA_MATRIX"
        && whole_short.barcodes[0].text == "A"
        && whole_short.barcodes[0].data_matrix_info.as_ref().is_some_and(|dm|
            dm.payload_bytes.as_slice() == b"A" && dm.has_text),
        "shorter whole-image Data Matrix payload retains bytes or metadata")?;
    drop(whole_scanner);
    require(whole_binary.barcodes == whole_snapshot && short_pixels == short_input,
        "shrinking whole-image Data Matrix result aliases retained output or input")?;
    let empty = decoder.decode_regions_gray(&[255], 1, 1, 1, &[], DecodeOptions { budget_ms: 0, symbologies: None })
        .map_err(|e| e.to_string())?;
    require(empty.complete && empty.stop_reason == LocalizationStop::Complete
        && empty.localization_ms == 0.0 && empty.barcodes.is_empty(),
        "Data Matrix empty supplied reuse")?;
    require(binary_result.barcodes == binary_snapshot && text_result.barcodes == text_snapshot
        && short_result.barcodes == short_snapshot,
        "Data Matrix results changed across text and empty reuse")?;
    let mut payload_copy = binary_result.barcodes[0].data_matrix_info.as_ref().unwrap()
        .payload_bytes.clone();
    payload_copy[0] = 0x7e;
    require(binary_result.barcodes == binary_snapshot && text_result.barcodes == text_snapshot,
        "copied Data Matrix payload aliases a returned result")?;
    binary_result.barcodes[0].data_matrix_info.as_mut().unwrap().payload_bytes[1] = 0x7d;
    require(binary_result.barcodes[0].data_matrix_info.as_ref().unwrap().payload_bytes.as_slice()
            == &[0x00_u8, 0x7d]
        && binary_snapshot[0].data_matrix_info.as_ref().unwrap().payload_bytes.as_slice()
            == &[0x00_u8, 0xff]
        && payload_copy.as_slice() == &[0x7e_u8, 0xff]
        && text_result.barcodes == text_snapshot
        && binary_pixels == binary_input && text_pixels == text_input,
        "owned Data Matrix payload mutation aliases another result or input")?;
    // Eight real supplied-region calls reuse the same public owner. The decoder
    // receives only pixels and a body quad, never modules or symbol dimensions.
    let mut illumination_results = Vec::with_capacity(8);
    for rows in [
        &DM_ILLUMINATION_SQUARE_ROWS[..],
        &DM_ILLUMINATION_RECTANGULAR_ROWS[..],
    ] {
        for glare in [false, true] {
            for reversed_ink in [false, true] {
                let label = format!("Data Matrix {}x{} {} {}", rows.len(), rows[0].len(),
                    if glare { "glare" } else { "shade" },
                    if reversed_ink { "reversed" } else { "normal" });
                let (pixels, width, height, region) =
                    datamatrix_illumination_fixture(rows, glare, reversed_ink);
                let original = pixels.clone();
                let result = decoder.decode_regions_gray(
                    &pixels, width, height, width as usize, &[region], DecodeOptions { budget_ms: 0, symbologies: None })
                    .map_err(|e| format!("{label}: {e}"))?;
                require(result.complete && result.stop_reason == LocalizationStop::Complete
                    && result.localization_ms == 0.0 && result.elapsed_ms.is_finite()
                    && result.barcodes.len() == 1, &format!("{label}: supplied completion"))?;
                let barcode = &result.barcodes[0];
                let dm = barcode.data_matrix_info.as_ref()
                    .ok_or_else(|| format!("{label}: missing Data Matrix metadata"))?;
                require(barcode.symbology == "DATA_MATRIX" && barcode.text == "ABC"
                    && barcode.qr_info.is_none() && barcode.votes == 1 && barcode.scanlines == 0
                    && dm.has_text && dm.payload_bytes.as_slice() == b"ABC"
                    && dm.rows == rows.len() as i32 && dm.columns == rows[0].len() as i32,
                    &format!("{label}: exact typed payload and dimensions"))?;
                Quad::from_corners(barcode.corners)
                    .map_err(|e| format!("{label}: fitted geometry: {e}"))?;
                require(barcode.fit_error.is_finite() && barcode.fit_error >= 0.0
                    && barcode.left < barcode.right && barcode.top < barcode.bottom
                    && barcode.right <= width && barcode.bottom <= height
                    && barcode.corners.chunks_exact(2).all(|point|
                        (0.0..=width as f64).contains(&point[0])
                        && (0.0..=height as f64).contains(&point[1])),
                    &format!("{label}: valid finite fitted geometry"))?;
                let snapshot = result.barcodes.clone();
                illumination_results.push((label, pixels, original, result, snapshot));
            }
        }
    }
    let empty = decoder.decode_regions_gray(&[255], 1, 1, 1, &[], DecodeOptions { budget_ms: 0, symbologies: None })
        .map_err(|e| e.to_string())?;
    require(empty.complete && empty.stop_reason == LocalizationStop::Complete
        && empty.localization_ms == 0.0 && empty.barcodes.is_empty(),
        "Data Matrix illumination empty supplied reuse")?;
    databar_selftest::supplied(&mut decoder)?;
    drop(decoder);
    for (label, pixels, original, result, snapshot) in illumination_results {
        require(result.barcodes == snapshot && pixels == original,
            &format!("{label}: owned result or input changed across reuse and owner drop"))?;
    }
    require(text_result.barcodes == text_snapshot && short_result.barcodes == short_snapshot
        && binary_result.barcodes[0].data_matrix_info.as_ref().unwrap().payload_bytes.as_slice()
            == &[0x00_u8, 0x7d]
        && binary_pixels == binary_input && text_pixels == text_input && short_pixels == short_input,
        "retained baseline Data Matrix result or input changed across illumination reuse")?;
    pdf417_selftest::supplied()?;
    ean_upc_self_test()?;
    Ok(())
}
/// Exercise protocol validation and full-scan or localization behavior on owned controls.
fn self_test(localize: bool) -> Result<(), String> {
    let mut quads = Vec::new();
    for text in ["[true]", "[[0,0,1,1,1,0,0,1]]", "[[0,0,0,0,0,0,0,0]]",
                 "[[0,0,1e999,0,1,1,0,1]]",
                 "[[0,0,1,0,1,1,0,1,2]]", "[[00,0,1,0,1,1,0,1]]", "[]x", "[[],]"] {
        require(QuadJson { data: text.as_bytes(), at: 0 }.parse(&mut quads).is_err(), "malformed JSON accepted")?;
    }
    QuadJson { data: b"[[-2,-1,3,0,4,3,-1,2],[4,3,3,0,-2,-1,-1,2]]", at: 0 }.parse(&mut quads)?;
    require(quads.len() == 2 && quads[0] == quads[1]
        && quads[0].corners() == &[-2., -1., 3., 0., 4., 3., -1., 2.],
        "quad parser changed the unclipped perimeter")?;
    require(path("relative.gray").is_err() && path("/tmp/a\r.gray").is_err(),"invalid path accepted")?;
    require(ScanOptions::default()==ScanOptions {budget_ms:0,max_regions:32,symbologies:None}
        && LocalizationOptions::default()==LocalizationOptions {budget_ms:0,max_regions:32,symbologies:None},"defaults changed")?;
    let mut owner = Consumer::new(if localize { Mode::Localize } else { Mode::Scan },
        ExecutionOptions::default()).map_err(|error| error.to_string())?;
    require(owner.request("1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t32\tnot-a-path")
        == Err("incorrect raw protocol10 field count".into()), "raw8 row reached image work")?;
    require(owner.request("1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t32\tnot-a-path")
        == Err("incorrect raw protocol10 field count".into()), "raw9 row reached image work")?;
    for (words, diagnostic) in [
        ("8\t0\t-1", "invalid selection"), ("7\t5\t4", "invalid selection"),
        ("7\t-1\t-1", "invalid selection"), ("7\t0\t-2", "invalid unsigned field"),
        ("7\t0\t-0", "invalid unsigned field"), ("7\t00\t-1", "invalid unsigned field"),
        ("7\t0\t2147483648", "ITF bound exceeds signed 32-bit range"),
    ] {
        require(owner.request(&format!("1\t1\t1\t0\t0\t15\t0\t{words}\t7\t3\t127\t1\t32\tnot-a-path"))
            == Err(diagnostic.into()),
            "malformed ITF row reached image work")?;
    }
    for (word, diagnostic) in [("2", "invalid selection"), ("-1", "invalid unsigned field")] {
        require(owner.request(&format!("1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t{word}\t32\tnot-a-path"))
            == Err(diagnostic.into()), "malformed DataBar preference reached image work")?;
    }
    let scanner = owner.scanner.as_mut().unwrap();
    let (pixels,_,_,_)=fixture(0); let original=pixels.clone();
    require(matches!(scanner.scan_gray(&[],0,1,1,ScanOptions::default()),Err(ScanError::InvalidDimensions)),"invalid dimensions accepted")?;
    require(scanner.scan_gray(&pixels,640,480,639,ScanOptions::default()).is_err(),"invalid stride accepted")?;
    require(scanner.scan_gray(&[],1,1,1,ScanOptions::default()).is_err(),"short buffer accepted")?;
    let large=scanner.scan_gray(&pixels,640,480,640,ScanOptions {budget_ms:1001,max_regions:32,symbologies:None}).map_err(|e|e.to_string())?;
    require(!large.barcodes.is_empty(),"budget above 1000 rejected or lost payload")?;
    let empty=scanner.scan_gray(&pixels,640,480,640,ScanOptions {budget_ms:u64::MAX,max_regions:32,symbologies:Some(SymbologySet::EMPTY.into())}).map_err(|e|e.to_string())?;
    require(empty.complete && empty.barcodes.is_empty(),"explicit empty set searched")?;
    require(SymbologySet::from_bits(0x0e70).is_some_and(|set| !set.has_aztec()),"explicit subset expanded")?;
    require(SymbologySet::from_bits(0x2000).is_some_and(SymbologySet::has_aztec),"Aztec-only mask rejected")?;
    require(SymbologySet::from_bits(0x2e70).is_some_and(|set| !set.has_maxicode())
        && SymbologySet::from_bits(0x4000).is_some_and(SymbologySet::has_maxicode),
        "MaxiCode selection did not preserve explicit subset")?;
    require(SymbologySet::ALL.bits() == NATIVE_MASK
        && SymbologySet::from_bits(0x6e70).is_some_and(|set| !set.has_databar())
        && SymbologySet::from_bits(0x8000).is_some_and(SymbologySet::has_databar)
        && SymbologySet::from_bits(0xee70).is_some_and(|set| !set.has_dotcode())
        && SymbologySet::from_bits(0x10000).is_some_and(SymbologySet::has_dotcode)
        && SymbologySet::from_bits(0x18000).is_some_and(|set| set.has_databar() && set.has_dotcode())
        && SymbologySelection::from_words(0x20000, 0xf, 4, 7, 0, -1, 7, 3, 127, 1).is_some()
        && SymbologySelection::from_words(0, 0xf, 0, 7, 0, -1, 7, 3, 127, 0)
            .is_some_and(|selection| !selection.databar_read_linked_component)
        && SymbologySelection::from_words(0, 0x10, 0, 7, 0, -1, 7, 3, 127, 1).is_none()
        && SymbologySelection::from_words(0, 0xf, 5, 7, 0, -1, 7, 3, 127, 1).is_none()
        && SymbologySelection::from_words(0, 0xf, 0, 8, 0, -1, 7, 3, 127, 1).is_none()
        && SymbologySelection::from_words(0, 0xf, 0, 7, 5, 4, 7, 3, 127, 1).is_none()
        && SymbologySelection::from_words(0, 0xf, 0, 7, 0, -1, 7, 4, 127, 1).is_none()
        && SymbologySelection::from_words(0, 0xf, 0, 7, 0, -1, 7, 3, 127, 2).is_none()
        && SymbologySet::from_bits(0x40000).is_some_and(|set| set.contains(Symbology::Itf))
        && !SymbologySet::from_bits(0x7ee70).unwrap().has_han_xin()
        && SymbologySet::from_bits(0x80000).is_some_and(SymbologySet::has_han_xin)
        && [1, 0x80, 0x100, 0x1000, 0x3fff0, 0x100000].into_iter().all(|bits| SymbologySet::from_bits(bits).is_none()),
        "family, subtype, policy or retired-bit contract changed")?;
    let d=scanner.scan_gray(&pixels,640,480,640,ScanOptions {budget_ms:1,max_regions:32,symbologies:None}).map_err(|e|e.to_string())?;
    require(!d.complete && d.stop_reason==LocalizationStop::Deadline && d.barcodes.is_empty(),"scan deadline contract")?;
    let blank=scanner.scan_gray(&[255;35],7,5,7,ScanOptions::default()).map_err(|e|e.to_string())?;
    require(blank.barcodes.is_empty() && blank.complete && blank.stop_reason==LocalizationStop::Complete,"unlimited blank scan retained output or timed out")?;
    if localize {
        let options=LocalizationOptions::default();
        let r=scanner.find_regions_gray(&pixels,640,480,640,options).map_err(|e|e.to_string())?;
        require(!r.regions.is_empty() && r.complete && r.stop_reason==LocalizationStop::Complete,"unlimited rendered body was not localized")?;
        let snapshot=r.regions.clone();
        require(scanner.find_regions_gray(&pixels,640,480,640,LocalizationOptions {budget_ms:1001,max_regions:32,symbologies:Some(SymbologySet::EMPTY.into())}).map_err(|e|e.to_string())?.regions.is_empty(),"empty localization set searched")?;
        let mut padded=vec![73;647*479+640];
        for y in 0..480 {padded[y*647..y*647+640].copy_from_slice(&pixels[y*640..(y+1)*640]);}
        let p=scanner.find_regions_gray(&padded,640,480,647,options).map_err(|e|e.to_string())?;
        require(p.regions==snapshot,"padding changes localization geometry")?;
        let d=scanner.find_regions_gray(&pixels,640,480,640,LocalizationOptions {budget_ms:1,..options}).map_err(|e|e.to_string())?;
        require(d.regions.is_empty() && !d.complete && d.stop_reason==LocalizationStop::Deadline,"localization deadline contract")?;
        let blank=scanner.find_regions_gray(&[255;35],7,5,7,LocalizationOptions::default()).map_err(|e|e.to_string())?;
        require(blank.regions.is_empty(),"default localization retained stale regions")?;
        drop(owner); require(r.regions==snapshot,"result did not survive scanner lifetime")?;
    } else {
        let r=scanner.scan_gray(&pixels,640,480,640,ScanOptions::default()).map_err(|e|e.to_string())?;
        require(r.complete && r.stop_reason==LocalizationStop::Complete
            && r.barcodes.iter().any(|b| b.symbology == "EAN_UPC" && b.text == "4006381333931"
                && b.ean_upc_info.as_ref().is_some_and(|info| info.subtype.as_str() == "EAN_13")
                && b.ean_upc_supplement().is_none()),"unlimited rendered scan did not decode EAN-13")?;
        let snapshot=r.barcodes.clone(); drop(owner); require(r.barcodes==snapshot,"result lifetime")?;
        supplied_self_test()?;
    }
    pdf417_selftest::whole(localize)?;
    require(pixels==original,"input mutated")
}
/// Run the sequential protocol; readiness follows construction and close follows Drop.
/// Request errors become JSON diagnostics while setup/I/O failures set process status.
fn main() {
    let mut args:Vec<_>=std::env::args().skip(1).collect();
    let mut participants=0;
    if let Some(at)=args.iter().position(|a|a=="--participants") {
        participants=args.get(at+1).and_then(|v|unsigned(v).ok()).and_then(|v|usize::try_from(v).ok()).unwrap_or_else(||{eprintln!("invalid --participants");std::process::exit(2)});
        args.drain(at..at+2);
    }
    let test=match args.as_slice() { [a] if a=="--self-test"=>Some((false,false)),
        [a] if a=="--self-test-localization"=>Some((true,false)),
        [a] if a=="--self-test-decode-regions"=>Some((false,true)), _=>None };
    if let Some((localize,supplied))=test {
        let result=if supplied {supplied_self_test()} else {self_test(localize)};
        match result { Ok(())=>println!("{{\"{}\":true}}",if supplied {"self_test_decode_regions"} else if localize {"self_test_localization"} else {"self_test"}),
            Err(e)=>{println!("{}",error(&e));std::process::exit(1);} } return;
    }
    let ready_count=args.iter().filter(|a| a.as_str()=="--ready").count();
    if ready_count>1 {eprintln!("--ready may be specified once");std::process::exit(2);}
    let ready=ready_count==1;
    let raw_count=args.iter().filter(|a| a.as_str()=="--raw-stdin").count();
    if raw_count>1 || (raw_count==1 && !ready) {
        eprintln!("--raw-stdin requires --ready and may be specified once");std::process::exit(2);
    }
    let raw_stdin=raw_count==1;
    let args:Vec<_>=args.into_iter().filter(|a| a!="--ready" && a!="--raw-stdin").collect();
    let mode=match args.as_slice() { []=>Mode::Scan,[a] if a=="--localize"=>Mode::Localize,
        [a] if a=="--decode-regions"=>Mode::Supplied,_=>{eprintln!("usage: barry-consumer [--ready [--raw-stdin]] [--localize|--decode-regions] or --self-test|--self-test-localization|--self-test-decode-regions");std::process::exit(2);} };
    let mut consumer = Consumer::new(mode, ExecutionOptions { max_participants: participants })
        .unwrap_or_else(|e| {
            eprintln!("cannot initialize Barry: {e}");
            std::process::exit(if matches!(e, InitError::InvalidExecutionOptions { .. }) { 2 } else { 1 });
        });
    let supported = consumer.supported_symbologies().bits();
    if OPTIONS_CONTRACT_VERSION != 6 || supported != NATIVE_MASK {
        eprintln!("Barry options6/all12 required");
        std::process::exit(1);
    }
    let mut input=io::stdin().lock(); let mut out=io::BufWriter::new(io::stdout().lock()); let mut line=String::new();
    let mut stream=RawStdin::default();
    if ready {
        let operation=match mode {Mode::Scan=>"scan",Mode::Localize=>"find_regions",Mode::Supplied=>"decode_regions"};
        let info=consumer.scanner.as_ref().map(|v|v.execution_info()).unwrap_or_else(||consumer.decoder.as_ref().unwrap().execution_info());
        let transport=if raw_stdin {",\"input_transport\":\"raw-stdin-v1\""} else {""};
        if writeln!(out,"{{\"ready\":true,\"operation\":\"{operation}\",\"protocol_version\":{RAW_PROTOCOL_VERSION},\"options_contract\":{OPTIONS_CONTRACT_VERSION},\"supported_symbologies\":{supported},\"execution\":{}{transport}}}",execution_json(info)).and_then(|_|out.flush()).is_err(){std::process::exit(1);}
    }
    loop {
        let response = if raw_stdin {
            match stream.request(&mut input, &mut consumer) {
                Ok(Some(response)) => response,
                Ok(None) => break,
                Err(e) => {
                    // Never try to recover a header from bytes of a failed frame.
                    let _ = writeln!(out, "{}", error(&e)).and_then(|_| out.flush());
                    std::process::exit(1);
                }
            }
        } else {
            line.clear();
            match input.read_line(&mut line) {
                Ok(0)=>break,
                Ok(_)=>{
                    if line.ends_with('\n') {line.pop();}
                    consumer.request(&line).unwrap_or_else(|e|error(&e))
                }
                Err(e)=>{eprintln!("cannot read request: {e}");std::process::exit(1);}
            }
        };
        if writeln!(out,"{response}").and_then(|_|out.flush()).is_err(){std::process::exit(1);}
    }
    drop(consumer);
    if ready && writeln!(out,"{{\"closed\":true}}").and_then(|_|out.flush()).is_err() {
        std::process::exit(1);
    }
}
