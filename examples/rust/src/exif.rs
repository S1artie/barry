// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Strict, bounded metadata preflight: codec orientation APIs silently ignore bad EXIF.
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

type Checked<T> = Result<T, &'static str>;

struct Metadata {
    file: File,
    size: u64,
}

impl Metadata {
    fn read<const N: usize>(&mut self, offset: u64, end: u64) -> Checked<[u8; N]> {
        if offset > end || end > self.size || N as u64 > end - offset {
            return Err("truncated image orientation metadata");
        }
        let mut bytes = [0; N];
        self.file.seek(SeekFrom::Start(offset)).map_err(|_| "cannot seek image metadata")?;
        self.file.read_exact(&mut bytes).map_err(|_| "cannot read image metadata")?;
        Ok(bytes)
    }

    fn tiff(&mut self, base: u64, end: u64) -> Checked<u8> {
        let header = self.read::<8>(base, end)?;
        let little = match &header[..2] {
            b"II" => true,
            b"MM" => false,
            _ => return Err("invalid EXIF byte order"),
        };
        if u16_at(&header[2..4], little) != 42 {
            return Err("expected classic TIFF EXIF");
        }
        let offset = u64::from(u32_at(&header[4..8], little));
        if offset < 8 || offset > end - base {
            return Err("invalid EXIF directory offset");
        }
        let count_bytes = self.read::<2>(base + offset, end)?;
        let count = u64::from(u16_at(&count_bytes, little));
        let directory = base + offset + 2;
        if count * 12 > end - directory {
            return Err("truncated EXIF directory");
        }
        for index in 0..count {
            let entry = self.read::<12>(directory + index * 12, end)?;
            if u16_at(&entry[..2], little) == 0x112 {
                let value = u16_at(&entry[8..10], little);
                if u16_at(&entry[2..4], little) != 3
                    || u32_at(&entry[4..8], little) != 1 || !(1..=8).contains(&value)
                {
                    return Err("invalid EXIF orientation; expected inline SHORT1..8");
                }
                return Ok(value as u8);
            }
        }
        Ok(1)
    }

    fn orientation(&mut self) -> Checked<u8> {
        if self.read::<2>(0, self.size)? == [0xff, 0xd8] {
            let mut cursor = 2;
            while cursor < self.size {
                if self.read::<1>(cursor, self.size)? != [0xff] {
                    return Err("malformed JPEG metadata marker");
                }
                cursor += 1;
                let mut marker = self.read::<1>(cursor, self.size)?[0];
                while marker == 0xff {
                    cursor += 1;
                    marker = self.read::<1>(cursor, self.size)?[0];
                }
                cursor += 1;
                if marker == 0xda || marker == 0xd9 { return Ok(1); }
                if marker == 1 || (0xd0..=0xd7).contains(&marker) { continue; }
                let length = u64::from(u16::from_be_bytes(self.read::<2>(cursor, self.size)?));
                if length < 2 || length > self.size - cursor {
                    return Err("malformed or truncated JPEG metadata segment");
                }
                let start = cursor + 2;
                let end = cursor + length;
                if marker == 0xe1 && end - start >= 4 && self.read::<4>(start, end)? == *b"Exif" {
                    if end - start < 6 || self.read::<2>(start + 4, end)? != [0, 0] {
                        return Err("malformed JPEG EXIF header");
                    }
                    return self.tiff(start + 6, end);
                }
                cursor = end;
            }
            return Err("truncated JPEG metadata");
        }
        if self.read::<8>(0, self.size)? != *b"\x89PNG\r\n\x1a\n" {
            return Err("expected PNG or JPEG image");
        }
        let mut cursor = 8;
        while cursor < self.size {
            let header = self.read::<8>(cursor, self.size)?;
            let length = u64::from(u32_at(&header[..4], false));
            let start = cursor + 8;
            if length > i32::MAX as u64 || self.size - start < 4 || length > self.size - start - 4 {
                return Err("malformed or truncated PNG metadata chunk");
            }
            match &header[4..] {
                b"eXIf" => return self.tiff(start, start + length),
                b"IDAT" | b"IEND" => return Ok(1),
                _ => cursor = start + length + 4,
            }
        }
        Err("truncated PNG metadata")
    }
}

fn u16_at(bytes: &[u8], little: bool) -> u16 {
    if little { u16::from_le_bytes([bytes[0], bytes[1]]) }
    else { u16::from_be_bytes([bytes[0], bytes[1]]) }
}

fn u32_at(bytes: &[u8], little: bool) -> u32 {
    let values = [bytes[0], bytes[1], bytes[2], bytes[3]];
    if little { u32::from_le_bytes(values) } else { u32::from_be_bytes(values) }
}

/// Validate only encountered classic-TIFF orientation, without raster allocation.
pub fn orientation(path: &Path) -> Checked<u8> {
    let file = File::open(path).map_err(|_| "cannot open image for EXIF preflight")?;
    let size = file.metadata().map_err(|_| "cannot inspect image length")?.len();
    Metadata { file, size }.orientation()
}
