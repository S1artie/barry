// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

/// Observed physical primary layout, independent of print height for single-row DataBar-14.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum DataBarLayout {
    /// Single-row DataBar-14; print intent (Omnidirectional versus Truncated) is not observable.
    OmnidirectionalOrTruncated = 1,
    /// Two rows with the narrow stacked separator.
    Stacked = 2,
    /// Two rows with the three-strip omnidirectional separator.
    StackedOmnidirectional = 3,
    /// Single-row DataBar Limited.
    Limited = 4,
    /// Single-row DataBar Expanded.
    Expanded = 5,
    /// Multiple DataBar Expanded rows.
    ExpandedStacked = 6,
    /// Two verified DataBar-14 rows without a uniquely resolved separator type.
    StackedUnspecified = 7,
}

impl DataBarLayout {
    /// Whether at least one selected physical shape is compatible with this observation.
    /// Selection never changes the observed layout or constrains Composite linkage.
    pub const fn matches(self, selected: crate::DataBarSubtypeSet) -> bool {
        use crate::DataBarSubtype as Shape;
        match self {
            Self::OmnidirectionalOrTruncated =>
                selected.contains(Shape::Omnidirectional) || selected.contains(Shape::Truncated),
            Self::StackedUnspecified =>
                selected.contains(Shape::Stacked) || selected.contains(Shape::StackedOmnidirectional),
            Self::Stacked => selected.contains(Shape::Stacked),
            Self::StackedOmnidirectional => selected.contains(Shape::StackedOmnidirectional),
            Self::Limited => selected.contains(Shape::Limited),
            Self::Expanded => selected.contains(Shape::Expanded),
            Self::ExpandedStacked => selected.contains(Shape::ExpandedStacked),
        }
    }

    pub(crate) fn from_wire(value: u8) -> Option<Self> {
        Some(match value {
            1 => Self::OmnidirectionalOrTruncated, 2 => Self::Stacked,
            3 => Self::StackedOmnidirectional, 4 => Self::Limited,
            5 => Self::Expanded, 6 => Self::ExpandedStacked, 7 => Self::StackedUnspecified,
            _ => return None,
        })
    }

    pub(crate) fn accepts_rows(self, rows: u8) -> bool {
        match self {
            Self::OmnidirectionalOrTruncated | Self::Limited | Self::Expanded => rows == 1,
            Self::Stacked | Self::StackedOmnidirectional | Self::StackedUnspecified => rows == 2,
            Self::ExpandedStacked => (2..=11).contains(&rows),
        }
    }
}

/// Verified primary linkage and optionally the successfully decoded upper type.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum DataBarLinkage {
    /// The primary encodes no linkage flag.
    Standalone = 0,
    /// The primary is linked but no unambiguous, verified upper was read.
    LinkedUnread = 1,
    /// Linked CC-A upper read and verified.
    CcA = 2,
    /// Linked CC-B upper read and verified.
    CcB = 3,
}

impl DataBarLinkage {
    pub(crate) fn from_wire(value: u8) -> Option<Self> {
        Some(match value {
            0 => Self::Standalone, 1 => Self::LinkedUnread, 2 => Self::CcA, 3 => Self::CcB,
            _ => return None,
        })
    }

    pub(crate) fn complete(self) -> bool { matches!(self, Self::CcA | Self::CcB) }
}

/// An additional counted transmission from a GS1 DataBar Composite symbol.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DataBarPacket {
    /// Symbology identifier `]e1` (symbol separator) or `]e2` (binary escape).
    pub identifier: &'static str,
    /// Exact transmission bytes, not necessarily UTF-8.
    pub bytes: Vec<u8>,
}

/// Independent DataBar primary and Composite metadata. Primary and ordinary
/// supplementary scanner bytes are ranges of the barcode's counted text.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DataBarInfo {
    /// Observed primary layout.
    pub layout: DataBarLayout,
    /// Number of primary data rows; excludes every separator and upper row.
    pub data_rows: u8,
    /// Verified linkage and upper read state.
    pub linkage: DataBarLinkage,
    /// Bytes from the start of the counted text that belong to the primary.
    pub primary_length: usize,
    /// Offset to ordinary supplementary bytes after any join GS. At text length
    /// for a verified empty segment; absent for standalone or unread uppers.
    pub secondary_offset: Option<usize>,
    /// Separate transmissions in physical order, never flattened into text.
    pub extra_packets: Vec<DataBarPacket>,
}

/// Conservative bound for the 1184-bit ordinary field (at most 53 separator
/// packets) plus at most one final escape transmission. A CC-B upper has at
/// most 128 data codewords, each encoding at most three decoded bytes even in
/// PDF417 Numeric mode; ordinary general-purpose mode is bounded more tightly.
pub(crate) const MAX_PACKET_COUNT: usize = 54;
pub(crate) const MAX_PACKET_BYTES: usize = 384;
pub(crate) const MAX_TEXT_BYTES: usize = 512;

/// Native C span into one barcode's packed extra-transmission byte storage.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(C)]
pub struct PacketSpan {
    /// Zero-based byte offset into the packed bank.
    pub offset: u16,
    /// Number of exact bytes in this ordered transmission.
    pub length: u16,
    /// Identifier: 1=`]e1`, 2=`]e2`; zero is unused.
    pub identifier: u8,
    /// Reserved; must be zero.
    pub reserved: u8,
}

#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct Header {
    pub(crate) layout: u8,
    pub(crate) data_rows: u8,
    pub(crate) linkage: u8,
    pub(crate) primary_length: u16,
    pub(crate) secondary_offset: u16,
}

/// Owner-retained record; layout zero is absence. Unused storage is never
/// read and is not copied when transferring live records.
#[derive(Debug)]
pub(crate) struct Record {
    pub(crate) header: Header,
    pub(crate) packets: [PacketSpan; MAX_PACKET_COUNT],
    pub(crate) bytes: [u8; MAX_PACKET_BYTES],
    pub(crate) count: u8,
    pub(crate) bytes_len: u16,
}

impl Record {
    pub(crate) const fn new() -> Self {
        Self {
            header: Header { layout: 0, data_rows: 0, linkage: 0, primary_length: 0, secondary_offset: 0 },
            packets: [PacketSpan { offset: 0, length: 0, identifier: 0, reserved: 0 }; MAX_PACKET_COUNT],
            bytes: [0; MAX_PACKET_BYTES], count: 0, bytes_len: 0,
        }
    }

    pub(crate) fn clear(&mut self) {
        self.header = Header::default();
        self.count = 0;
        self.bytes_len = 0;
    }

    pub(crate) fn copy_from(&mut self, other: &Self) {
        self.header = other.header;
        self.count = other.count;
        self.bytes_len = other.bytes_len;
        self.packets[..usize::from(other.count)].copy_from_slice(other.spans());
        self.bytes[..usize::from(other.bytes_len)].copy_from_slice(other.payload());
    }

    pub(crate) fn spans(&self) -> &[PacketSpan] { &self.packets[..usize::from(self.count)] }
    pub(crate) fn payload(&self) -> &[u8] { &self.bytes[..usize::from(self.bytes_len)] }

    pub(crate) fn push(&mut self, identifier: &str, bytes: &[u8]) -> Option<()> {
        let identifier = match identifier { "]e1" => 1, "]e2" => 2, _ => return None };
        let span = self.packets.get_mut(usize::from(self.count))?;
        let start = usize::from(self.bytes_len);
        let end = start.checked_add(bytes.len())?;
        self.bytes.get_mut(start..end)?.copy_from_slice(bytes);
        *span = PacketSpan { offset: start as u16, length: bytes.len() as u16, identifier, reserved: 0 };
        self.count += 1;
        self.bytes_len = end as u16;
        Some(())
    }

    /// Detach the already validated live record.
    pub(crate) fn snapshot(&self) -> DataBarInfo {
        let layout = DataBarLayout::from_wire(self.header.layout).expect("validated layout");
        let linkage = DataBarLinkage::from_wire(self.header.linkage).expect("validated linkage");
        let extra_packets = self.spans().iter().map(|span| {
            let start = usize::from(span.offset);
            DataBarPacket {
                identifier: if span.identifier == 1 { "]e1" } else { "]e2" },
                bytes: self.payload()[start..start + usize::from(span.length)].to_vec(),
            }
        }).collect();
        DataBarInfo {
            layout, linkage, data_rows: self.header.data_rows,
            primary_length: usize::from(self.header.primary_length),
            secondary_offset: linkage.complete().then_some(usize::from(self.header.secondary_offset)),
            extra_packets,
        }
    }
}

fn text_data(bytes: &[u8]) -> bool {
    !bytes.is_empty() && bytes.first() != Some(&0x1d)
        && bytes.iter().all(|&b| matches!(b, 0x1d | b' '..=b'~'))
        && bytes.last() != Some(&0x1d)
        && !bytes.windows(2).any(|pair| pair == [0x1d; 2])
}

fn element_data(bytes: &[u8]) -> bool {
    bytes.first().is_some_and(u8::is_ascii_digit) && text_data(bytes)
}

pub(crate) fn validate(header: Header, text: &[u8], spans: &[PacketSpan], bytes: &[u8])
    -> Option<(DataBarLayout, DataBarLinkage)>
{
    let layout = DataBarLayout::from_wire(header.layout)?;
    let linkage = DataBarLinkage::from_wire(header.linkage)?;
    let primary_length = usize::from(header.primary_length);
    let primary = text.get(..primary_length)?;
    if !layout.accepts_rows(header.data_rows) || text.len() > MAX_TEXT_BYTES || !element_data(primary)
        || spans.len() > MAX_PACKET_COUNT || bytes.len() > MAX_PACKET_BYTES
    {
        return None;
    }
    if !matches!(layout, DataBarLayout::Expanded | DataBarLayout::ExpandedStacked) {
        if primary.len() != 16 || !primary.starts_with(b"01") || !primary.iter().all(u8::is_ascii_digit)
            || primary[2..].iter().enumerate().map(|(i, &b)|
                u32::from(b - b'0') * if i & 1 == 0 { 3 } else { 1 }).sum::<u32>() % 10 != 0
            || (layout == DataBarLayout::Limited && primary[2] > b'1')
        {
            return None;
        }
    }
    let secondary = usize::from(header.secondary_offset);
    if linkage.complete() {
        if secondary > text.len()
            || secondary != primary_length + usize::from(secondary < text.len() && super::association::join_with_gs(primary)?)
            || (secondary != primary_length && text[primary_length] != 0x1d)
            || (secondary < text.len() && !text_data(&text[secondary..]))
            || (secondary == text.len() && spans.is_empty())
        {
            return None;
        }
    } else if secondary != 0 || text.len() != primary_length || !spans.is_empty() || !bytes.is_empty() {
        return None;
    }
    let mut end = 0;
    for (i, span) in spans.iter().enumerate() {
        let start = usize::from(span.offset);
        if start != end || span.reserved != 0 { return None; }
        end = start + usize::from(span.length);
        let packet = bytes.get(start..end)?;
        match span.identifier {
            1 if packet.len() >= 3 && packet[..2].iter().all(u8::is_ascii_digit) && element_data(packet) => {}
            2 if linkage == DataBarLinkage::CcB && i + 1 == spans.len() => {}
            _ => return None,
        }
    }
    (end == bytes.len()).then_some((layout, linkage))
}
