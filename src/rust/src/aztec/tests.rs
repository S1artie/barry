// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use super::{GridDecoder, Mode, UNKNOWN};

const FOREVER: f64 = f64::INFINITY;

pub(crate) struct Grid {
    pub(crate) cells: Vec<u8>,
    pub(crate) side: usize,
}

impl Grid {
    pub(crate) fn named(name: &str) -> Self {
        super::grid_vectors::VECTORS.lines()
            .map(|line| line.split_ascii_whitespace())
            .find_map(|mut row| (row.next()? == name).then(|| Self::parse(row)))
            .expect("unknown test grid")
    }

    fn parse<'a>(mut row: impl Iterator<Item = &'a str>) -> Self {
        let side: usize = row.next().unwrap().parse().unwrap();
        let cells: Vec<_> = row.next().unwrap().chars().flat_map(|c| {
            let hex = c.to_digit(16).unwrap() as u8;
            (0..4).rev().map(move |bit| (hex >> bit) & 1)
        }).take(side * side).collect();
        assert_eq!(cells.len(), side * side);
        Self { cells, side }
    }

    pub(crate) fn at(&self, x: i32, y: i32) -> u8 {
        let center = self.side as i32 / 2;
        self.cells[((y + center) as usize) * self.side + (x + center) as usize]
    }

    pub(crate) fn identify(&self, decoder: &mut GridDecoder) -> Mode {
        decoder.identify(|x, y| self.at(x, y), Some(self.side), FOREVER).expect("expected Aztec mode")
    }
}

#[test]
fn all_word_widths_and_same_size_variants_use_observed_mode() {
    let mut decoder = GridDecoder::new();
    for (name, compact, layers) in [
        ("compact-text", true, 1), ("compact-2", true, 2), ("compact-3", true, 3),
        ("compact-4", true, 4), ("full-1", false, 1), ("full-2", false, 2),
        ("full-3", false, 3), ("full-8", false, 8), ("full-9", false, 9),
        ("full-22", false, 22), ("full-23", false, 23), ("full-32", false, 32),
    ] {
        let grid = Grid::named(name);
        let mode = grid.identify(&mut decoder);
        assert_eq!((mode.compact, mode.layers, mode.mode_corrections), (compact, layers, 0));
        assert_eq!(decoder.decode(mode, |x, y| grid.at(x, y), FOREVER), Some(0), "{name}");
        if layers == 32 {
            assert_eq!(decoder.payload.bytes, b"\0\xffA\0".repeat(192));
            assert!(!decoder.payload.has_text);
        } else {
            assert_eq!(decoder.payload.bytes, b"BARRY42");
            assert_eq!(decoder.payload.text, "BARRY42");
            assert!(decoder.payload.has_text);
        }
    }
}

#[test]
fn orientation_and_mirror_preserve_counted_binary() {
    let mut decoder = GridDecoder::new();
    let grid = Grid::named("compact-binary");
    for orientation in 0..8 {
        let sample = |x, y| {
            let (x, y) = super::orient(orientation, x, y);
            grid.at(x, y)
        };
        let mode = decoder.identify(sample, Some(grid.side), FOREVER).unwrap();
        assert_eq!(decoder.decode(mode, sample, FOREVER), Some(0));
        assert_eq!(decoder.payload.bytes, b"\0\xffA\0");
        assert!(!decoder.payload.has_text);
    }
}

#[test]
fn exact_controls_and_text_survive_reuse_without_inference() {
    let mut decoder = GridDecoder::new();
    for (name, expected, text, eci, gs1, reader_init) in [
        ("gs1", &b"10LOT\x1d21SER"[..], Some("10LOT\x1d21SER"), &[][..], true, false),
        ("literal-gs", b"\x1dLOT", Some("\x1dLOT"), &[], false, false),
        ("utf8", b"\xc3\xa9", Some("é"), &[(0, 26)], false, false),
        ("segmented-eci", b"\xe9\xc3\xb1X", Some("éñX"), &[(0, 3), (1, 26), (3, 3)], false, false),
        ("unknown-eci", b"ABC", None, &[(0, 27)], false, false),
        ("reader-full", b"BARRY42", Some("BARRY42"), &[], false, true),
        ("reader-compact", b"BARRY42", Some("BARRY42"), &[], false, true),
        ("append", b"BARRY42", Some("BARRY42"), &[], false, false),
        ("compaction", b"aB . , : \r\n1234567890,., \x1b~^{}_`",
            Some("aB . , : \r\n1234567890,., \x1b~^{}_`"), &[], false, false),
        ("lower-numeric", b"hello123456ABCDE., xyz", Some("hello123456ABCDE., xyz"), &[], false, false),
    ] {
        let grid = Grid::named(name);
        let mode = grid.identify(&mut decoder);
        assert_eq!(mode.reader_initialization, reader_init, "{name}");
        assert_eq!(decoder.decode(mode, |x, y| grid.at(x, y), FOREVER), Some(0), "{name}");
        let payload = &decoder.payload;
        assert_eq!(payload.bytes, expected, "{name}");
        assert_eq!(payload.has_text.then_some(payload.text.as_str()), text, "{name}");
        assert_eq!(payload.eci.iter().map(|e| (e.offset, e.assignment)).collect::<Vec<_>>(), eci, "{name}");
        assert_eq!(payload.gs1, gs1);
        let expected_append = if name == "append" { (1, 4, &b"ID42"[..]) } else { (-1, 0, &[][..]) };
        assert_eq!((payload.sequence_index, payload.sequence_count, &payload.sequence_id[..]), expected_append);
    }
}

#[test]
fn independent_corruption_controls_validate_mode_payload_and_distance_separately() {
    let mut decoder = GridDecoder::new();
    for (name, expected) in [
        ("one-error", Some(1)), ("at-radius", Some(5)), ("beyond-radius", None),
        ("invalid-stuffing-zero", None), ("invalid-stuffing-one", None),
        ("truncated-binary", None), ("reserved-flag", None),
    ] {
        let grid = Grid::named(name);
        let mode = grid.identify(&mut decoder);
        assert_eq!((mode.data_words, mode.mode_corrections), (7, 0));
        assert_eq!(decoder.decode(mode, |x, y| grid.at(x, y), FOREVER), expected, "{name}");
        if expected.is_some() {
            assert_eq!(decoder.payload.bytes, b"BARRY42");
        }
    }
    let grid = Grid::named("beyond-radius");
    let sample = |x, y| match (x, y) {
        (-7, -6 | -3) => UNKNOWN, // Six changed words; two known erasures.
        (-3, -5) => grid.at(x, y) ^ 1, // Independently damage a mode-ring nibble.
        _ => grid.at(x, y),
    };
    let mode = decoder.identify(sample, Some(grid.side), FOREVER).unwrap();
    assert_eq!(mode.mode_corrections, 1);
    assert!(decoder.decode(mode, sample, FOREVER).is_some());
    assert_eq!(decoder.payload.bytes, b"BARRY42");
    assert_eq!(decoder.decode(mode, sample, 0.0), None);
    assert!(decoder.decode(mode, sample, FOREVER).is_some());
    for name in ["rune", "art"] {
        let grid = Grid::named(name);
        assert!(decoder.identify(|x, y| grid.at(x, y), Some(grid.side), FOREVER).is_none());
    }
}

#[test]
fn mode_count_high_bit_remains_data_when_physical_capacity_allows_it() {
    // Independent mode rings from forced Zint Compact 3 / Full 32
    // encodings of 30 / 1500 FF bytes respectively.
    let mut decoder = GridDecoder::new();
    for (name, radius, words, count) in [
        ("compact-3", 5, &([10u8, 3, 5, 13, 1, 8, 1])[..], 36),
        ("full-32", 7, &([15u8, 12, 4, 4, 11, 14, 5, 7, 9, 4])[..], 1093),
    ] {
        let mut grid = Grid::named(name);
        let center = grid.side as i32 / 2;
        let mut bits = words.iter().flat_map(|&word| (0..4).rev().map(move |n| (word >> n) & 1));
        for side in 0..4 {
            for t in (2 - radius)..=(radius - 2) {
                if radius == 7 && t == 0 { continue; }
                let (x, y) = match side {
                    0 => (t, -radius), 1 => (radius, t), 2 => (-t, radius), _ => (-radius, -t),
                };
                grid.cells[(y + center) as usize * grid.side + (x + center) as usize] = bits.next().unwrap();
            }
        }
        let mode = grid.identify(&mut decoder);
        assert_eq!(mode.data_words, count);
        assert!(!mode.reader_initialization);
    }
}
