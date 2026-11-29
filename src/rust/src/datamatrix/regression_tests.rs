// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Independent ECC200 encoding and malformed-input regression coverage.
//! Tests build symbols without production placement/RS/charset tables so shared
//! implementation mistakes cannot make a decoder validate its own generated data.
//! ECC200 consumer regressions migrated from test_datamatrix_matrix.py.
//! The test writer below is the independent Annex F/Table7/GF(0x12d) writer
//! from test_synthetic_testdata_datamatrix.py, checked there against the
//! published ZXing3.5.3 placement golden and authenticated Zint. It never reads
//! production layout, placement, RS or charset tables.
use super::matrix::DmMatrixDecoder;
type Layout = [usize; 7];
const SYMBOLS: [Layout; 30] = [
    [10, 10, 3, 10, 10, 3, 5],
    [12, 12, 5, 12, 12, 5, 7],
    [14, 14, 8, 14, 14, 8, 10],
    [16, 16, 12, 16, 16, 12, 12],
    [18, 18, 18, 18, 18, 18, 14],
    [20, 20, 22, 20, 20, 22, 18],
    [22, 22, 30, 22, 22, 30, 20],
    [24, 24, 36, 24, 24, 36, 24],
    [26, 26, 44, 26, 26, 44, 28],
    [32, 32, 62, 16, 16, 62, 36],
    [36, 36, 86, 18, 18, 86, 42],
    [40, 40, 114, 20, 20, 114, 48],
    [44, 44, 144, 22, 22, 144, 56],
    [48, 48, 174, 24, 24, 174, 68],
    [52, 52, 204, 26, 26, 102, 42],
    [64, 64, 280, 16, 16, 140, 56],
    [72, 72, 368, 18, 18, 92, 36],
    [80, 80, 456, 20, 20, 114, 48],
    [88, 88, 576, 22, 22, 144, 56],
    [96, 96, 696, 24, 24, 174, 68],
    [104, 104, 816, 26, 26, 136, 56],
    [120, 120, 1050, 20, 20, 175, 68],
    [132, 132, 1304, 22, 22, 163, 62],
    [144, 144, 1558, 24, 24, 156, 62],
    [8, 18, 5, 8, 18, 5, 7],
    [8, 32, 10, 8, 16, 10, 11],
    [12, 26, 16, 12, 26, 16, 14],
    [12, 36, 22, 12, 18, 22, 18],
    [16, 36, 32, 16, 18, 32, 24],
    [16, 48, 49, 16, 24, 49, 28],
];
/// Resolve an independent seven-field writer layout by exact dimensions.
fn symbol(rows: usize, columns: usize) -> Layout {
    *SYMBOLS
        .iter()
        .find(|s| s[0] == rows && s[1] == columns)
        .unwrap()
}
/// Multiply encoder field bytes by polynomial reduction, independent of production GF tables.
fn mul(mut a: u8, mut b: u8) -> u8 {
    let mut result = 0;
    while b != 0 {
        if b & 1 != 0 {
            result ^= a;
        }
        let high = a & 128 != 0;
        a <<= 1;
        if high {
            a ^= 0x2d;
        }
        b >>= 1;
    }
    result
}
/// Construct generator polynomial and parity using the independent encoder field arithmetic.
fn parity(data: &[u8], degree: usize) -> Vec<u8> {
    let mut polynomial = vec![1];
    let mut root = 1;
    for _ in 0..degree {
        root = mul(root, 2);
        let mut product = vec![0; polynomial.len() + 1];
        for (i, &c) in polynomial.iter().enumerate() {
            product[i] ^= c;
            product[i + 1] ^= mul(c, root);
        }
        polynomial = product;
    }
    let mut dividend = data.to_vec();
    dividend.resize(data.len() + degree, 0);
    for i in 0..data.len() {
        let factor = dividend[i];
        for (offset, &c) in polynomial.iter().enumerate() {
            dividend[i + offset] ^= mul(factor, c);
        }
    }
    dividend[data.len()..].to_vec()
}
// Each placed cell retains (word, bit). This directly records encoder ownership
// for damage; no decoder placement index or decoded value is consulted.
/// Assign each interior cell its owning codeword/bit using independent ECC200 placement.
fn place(rows: usize, columns: usize) -> Vec<Option<(usize, usize)>> {
    /// Record wrapped bit ownership for one independent placement shape.
    fn word(
        cells: &mut [Option<(usize, usize)>],
        rows: i32,
        columns: i32,
        position: &mut usize,
        coords: [(i32, i32); 8],
    ) {
        for (i, (mut y, mut x)) in coords.into_iter().enumerate() {
            if y < 0 {
                y += rows;
                x += 4 - (rows + 4) % 8;
            }
            if x < 0 {
                x += columns;
                y += 4 - (columns + 4) % 8;
            }
            cells[(y * columns + x) as usize] = Some((*position, 7 - i));
        }
        *position += 1;
    }
    let mut cells = vec![None; rows * columns];
    let (r, c) = (rows as i32, columns as i32);
    let (mut y, mut x) = (4, 0);
    let mut pos = 0;
    loop {
        if y == r && x == 0 {
            word(
                &mut cells,
                r,
                c,
                &mut pos,
                [
                    (r - 1, 0),
                    (r - 1, 1),
                    (r - 1, 2),
                    (0, c - 2),
                    (0, c - 1),
                    (1, c - 1),
                    (2, c - 1),
                    (3, c - 1),
                ],
            );
        }
        if y == r - 2 && x == 0 && c % 4 != 0 {
            word(
                &mut cells,
                r,
                c,
                &mut pos,
                [
                    (r - 3, 0),
                    (r - 2, 0),
                    (r - 1, 0),
                    (0, c - 4),
                    (0, c - 3),
                    (0, c - 2),
                    (0, c - 1),
                    (1, c - 1),
                ],
            );
        }
        if y == r - 2 && x == 0 && c % 8 == 4 {
            word(
                &mut cells,
                r,
                c,
                &mut pos,
                [
                    (r - 3, 0),
                    (r - 2, 0),
                    (r - 1, 0),
                    (0, c - 2),
                    (0, c - 1),
                    (1, c - 1),
                    (2, c - 1),
                    (3, c - 1),
                ],
            );
        }
        if y == r + 4 && x == 2 && c % 8 == 0 {
            word(
                &mut cells,
                r,
                c,
                &mut pos,
                [
                    (r - 1, 0),
                    (r - 1, c - 1),
                    (0, c - 3),
                    (0, c - 2),
                    (0, c - 1),
                    (1, c - 3),
                    (1, c - 2),
                    (1, c - 1),
                ],
            );
        }
        loop {
            if y < r && x >= 0 && cells[(y * c + x) as usize].is_none() {
                word(
                    &mut cells,
                    r,
                    c,
                    &mut pos,
                    [
                        (y - 2, x - 2),
                        (y - 2, x - 1),
                        (y - 1, x - 2),
                        (y - 1, x - 1),
                        (y - 1, x),
                        (y, x - 2),
                        (y, x - 1),
                        (y, x),
                    ],
                );
            }
            y -= 2;
            x += 2;
            if y < 0 || x >= c {
                break;
            }
        }
        y += 1;
        x += 3;
        loop {
            if y >= 0 && x < c && cells[(y * c + x) as usize].is_none() {
                word(
                    &mut cells,
                    r,
                    c,
                    &mut pos,
                    [
                        (y - 2, x - 2),
                        (y - 2, x - 1),
                        (y - 1, x - 2),
                        (y - 1, x - 1),
                        (y - 1, x),
                        (y, x - 2),
                        (y, x - 1),
                        (y, x),
                    ],
                );
            }
            y += 2;
            x -= 2;
            if y >= r || x < 0 {
                break;
            }
        }
        y += 3;
        x += 1;
        if y >= r && x >= c {
            break;
        }
    }
    cells
}
struct Body {
    layout: Layout,
    cells: Vec<i64>,
    owners: Vec<Vec<usize>>,
}
/// Build bordered ECC200 modules with independently generated padding and parity.
fn matrix(initial: &[u8], layout: Option<Layout>) -> Body {
    let layout = layout.unwrap_or_else(|| *SYMBOLS.iter().find(|s| s[2] >= initial.len()).unwrap());
    let [rows, columns, capacity, rr, rc, block_data, ecc] = layout;
    assert!(initial.len() <= capacity);
    let mut words = initial.to_vec();
    if words.len() < capacity {
        words.push(129);
    }
    while words.len() < capacity {
        let pad = 129 + (149 * (words.len() + 1)) % 253 + 1;
        words.push(if pad <= 254 {
            pad as u8
        } else {
            (pad - 254) as u8
        });
    }
    let blocks = capacity.div_ceil(block_data);
    let mut checks = Vec::new();
    for block in 0..blocks {
        let data: Vec<_> = words.iter().skip(block).step_by(blocks).copied().collect();
        checks.push(parity(&data, ecc));
    }
    for offset in 0..ecc {
        for block in &checks {
            words.push(block[offset]);
        }
    }
    let (nr, nc) = (rows - 2 * (rows / rr), columns - 2 * (columns / rc));
    let placement = place(nr, nc);
    let mut cells = vec![0; rows * columns];
    let mut owners = vec![Vec::new(); words.len()];
    for y in 0..rows {
        for x in 0..columns {
            let index = y * columns + x;
            cells[index] = if y % rr == 0 {
                (x % 2 == 0) as i64
            } else if y % rr == rr - 1 || x % rc == 0 {
                1
            } else if x % rc == rc - 1 {
                (y % 2 == 1) as i64
            } else {
                let (iy, ix) = (y - 2 * (y / rr) - 1, x - 2 * (x / rc) - 1);
                if let Some((word, bit)) = placement[iy * nc + ix] {
                    owners[word].push(index);
                    ((words[word] >> bit) & 1) as i64
                } else {
                    ((iy == nr - 1 && ix == nc - 1) || (iy == nr - 2 && ix == nc - 2)) as i64
                }
            };
        }
    }
    assert!(owners.iter().all(|cells| cells.len() == 8));
    Body {
        layout,
        cells,
        owners,
    }
}
/// Encode test bytes with the ASCII upper-shift rules.
fn ascii(bytes: &[u8]) -> Vec<u8> {
    let mut words = Vec::new();
    for &b in bytes {
        if b < 128 {
            words.push(b + 1);
        } else {
            words.extend([235, b - 127]);
        }
    }
    words
}
/// Pack test triplets into paired compact-mode codewords.
fn compact(values: &[u8]) -> Vec<u8> {
    assert_eq!(values.len() % 3, 0);
    let mut words = Vec::new();
    for v in values.chunks_exact(3) {
        let n = 1600 * v[0] as usize + 40 * v[1] as usize + v[2] as usize + 1;
        words.extend([(n / 256) as u8, n as u8]);
    }
    words
}
/// Pack independent six-bit EDIFACT test values.
fn edifact(bytes: &[u8]) -> Vec<u8> {
    let mut bits = Vec::new();
    for b in bytes.iter().copied().chain([31]) {
        for shift in (0..6).rev() {
            bits.push((b >> shift) & 1);
        }
    }
    while bits.len() % 8 != 0 {
        bits.push(0);
    }
    let mut words = vec![240];
    for chunk in bits.chunks_exact(8) {
        words.push(chunk.iter().fold(0, |n, &b| n * 2 + b));
    }
    words
}
/// Apply encoder-side Base256 position randomization.
fn randomize(value: usize, position: usize) -> u8 {
    ((value + (149 * position) % 255 + 1) % 256) as u8
}
/// Build explicit/implicit Base256 test segments with independently encoded lengths.
fn base256(bytes: &[u8], mut prefix: Vec<u8>, implicit: bool) -> Vec<u8> {
    prefix.push(231);
    let n = bytes.len();
    let header = if implicit {
        vec![0]
    } else if n <= 249 {
        vec![n]
    } else {
        vec![249 + n / 250, n % 250]
    };
    for value in header.into_iter().chain(bytes.iter().map(|&b| b as usize)) {
        prefix.push(randomize(value, prefix.len() + 1));
    }
    prefix
}
/// Encode an ECI assignment into test header codewords.
fn eci(assignment: usize) -> Vec<u8> {
    if assignment <= 126 {
        vec![241, (assignment + 1) as u8]
    } else if assignment <= 16382 {
        let n = assignment - 127;
        vec![241, (n / 254 + 128) as u8, (n % 254 + 1) as u8]
    } else {
        let n = assignment - 16383;
        vec![
            241,
            (n / 64516 + 192) as u8,
            ((n % 64516) / 254 + 1) as u8,
            (n % 254 + 1) as u8,
        ]
    }
}
/// Copy the valid raw payload prefix for stable assertions across decoder reuse.
fn payload(d: &DmMatrixDecoder) -> Vec<u8> {
    d.payload[..d.payload_length as usize]
        .iter()
        .map(|&v| v as u8)
        .collect()
}
/// Copy the valid UTF-8 prefix independently of raw-byte assertions.
fn text(d: &DmMatrixDecoder) -> Vec<u8> {
    d.utf8[..d.utf8_length as usize]
        .iter()
        .map(|&v| v as u8)
        .collect()
}
/// Invoke the consumer on an independently built matrix.
fn decode(d: &mut DmMatrixDecoder, b: &Body, deadline: f64) -> bool {
    d.decode_matrix(&b.cells, b.layout[0] as i64, b.layout[1] as i64, deadline)
}
/// Assert successful output, metadata basics and optional text against independent expected values.
fn accept(d: &mut DmMatrixDecoder, b: &Body, expected: &[u8], expected_text: Option<&str>) {
    let original = b.cells.clone();
    assert!(
        decode(d, b, f64::INFINITY),
        "size {:?}, diagnostic {}",
        &b.layout[..2],
        d.error_code
    );
    assert_eq!(payload(d), expected);
    assert_eq!(
        (d.rows, d.columns),
        (b.layout[0] as i64, b.layout[1] as i64)
    );
    assert!(d.complete);
    assert_eq!((d.stop_code, d.error_code), (0, 0));
    if let Some(expected) = expected_text {
        assert!(d.has_text);
        assert_eq!(text(d), expected.as_bytes());
    }
    assert_eq!(b.cells, original);
}
/// Assert failure clears output and restores absent metadata rather than leaking earlier successful state.
fn reset(d: &DmMatrixDecoder, error: i64, expired: bool) {
    assert_eq!((d.payload_length, d.utf8_length), (0, 0));
    assert!(!d.has_text);
    assert_eq!(
        (d.eci, d.gs1, d.rows, d.columns, d.corrected_codewords),
        (-1, false, 0, 0, 0)
    );
    assert_eq!(
        (
            d.py_macro,
            d.sequence_index,
            d.sequence_count,
            d.sequence_file_id,
            d.reader_programming
        ),
        (0, -1, 0, -1, false)
    );
    assert_eq!((d.fnc1_position, d.application_indicator), (0, -1));
    assert_eq!(d.error_code, error);
    assert_eq!(
        (d.complete, d.stop_code),
        if expired { (false, 1) } else { (true, 0) }
    );
}
/// Inject errors/erasures using encoder-provided placement indices, never decoder placement.
fn damage(b: &Body, errors: &[usize], erasures: &[usize]) -> (Body, i64) {
    let mut cells = b.cells.clone();
    let mut changed = errors.len() as i64;
    for &i in errors {
        cells[b.owners[i][0]] ^= 1;
    }
    for &i in erasures {
        let index = b.owners[i]
            .iter()
            .find(|&&p| b.cells[p] == 1)
            .copied()
            .unwrap_or(*b.owners[i].last().unwrap());
        if b.owners[i].iter().any(|&p| b.cells[p] == 1) {
            changed += 1;
        }
        cells[index] = -1;
    }
    (
        Body {
            layout: b.layout,
            cells,
            owners: b.owners.clone(),
        },
        changed,
    )
}

/// A photographed missing fixed diagonal must not invalidate protected codewords.
#[test]
fn observed_12x12_blank_fixed_corner_decodes() {
    let observed = [
        "101010101010",
        "110000110111",
        "111010001100",
        "110100000011",
        "100000111010",
        "111100010101",
        "101001000100",
        "100111110111",
        "101100110000",
        "110010010001",
        "101100111000",
        "111111111111",
    ];
    let b = Body {
        layout: symbol(12, 12),
        cells: observed.iter().flat_map(|row| row.bytes().map(|v| (v - b'0') as i64)).collect(),
        owners: Vec::new(),
    };
    let mut d = DmMatrixDecoder::new();
    accept(&mut d, &b, b"9751220", Some("9751220"));
    assert_eq!(d.corrected_codewords, 0);
}

/// Filler polarity and unknown filler observations cannot change protected payload.
#[test]
fn nondata_corner_polarity_does_not_change_protected_payload() {
    let mut d = DmMatrixDecoder::new();
    for size in [12, 16, 20, 24] {
        for value in [0, 1, -1] {
            let mut b = matrix(&[66, 67], Some(symbol(size, size)));
            for y in size - 3..size - 1 {
                for x in size - 3..size - 1 {
                    let index = y * size + x;
                    assert!(!b.owners.iter().any(|word| word.contains(&index)));
                    b.cells[index] = value;
                }
            }
            accept(&mut d, &b, b"AB", Some("AB"));
            assert_eq!(d.corrected_codewords, 0);
        }
    }
}

/// Ignoring nondata filler preserves RS, syntax, border and value rejection.
#[test]
fn nondata_corner_damage_preserves_stream_rejection() {
    let mut d = DmMatrixDecoder::new();
    let mut b = matrix(&[66, 67], Some(symbol(12, 12)));
    for y in 9..11 {
        for x in 9..11 {
            b.cells[y * 12 + x] = 0;
        }
    }
    let (correctable, _) = damage(&b, &[0, 1, 2], &[]);
    accept(&mut d, &correctable, b"AB", Some("AB"));
    assert_eq!(d.corrected_codewords, 3);
    for (errors, erasures) in [
        (&[0, 1, 2, 3][..], &[][..]),
        (&[][..], &[0, 1, 2, 3, 4, 5, 6, 7][..]),
    ] {
        let (observed, _) = damage(&b, errors, erasures);
        assert!(!decode(&mut d, &observed, f64::INFINITY));
        reset(&d, 4, false);
        accept(&mut d, &b, b"AB", Some("AB"));
    }
    let mut malformed = matrix(&[0], Some(symbol(12, 12)));
    for y in 9..11 {
        for x in 9..11 {
            malformed.cells[y * 12 + x] = 0;
        }
    }
    assert!(!decode(&mut d, &malformed, f64::INFINITY));
    reset(&d, 5, false);
    accept(&mut d, &b, b"AB", Some("AB"));
    let mut border = matrix(&[66, 67], Some(symbol(12, 12)));
    border.cells[..12].fill(0);
    for y in 9..11 {
        for x in 9..11 {
            border.cells[y * 12 + x] = 0;
        }
    }
    assert!(!decode(&mut d, &border, f64::INFINITY));
    reset(&d, 2, false);
    accept(&mut d, &b, b"AB", Some("AB"));
    b.cells[9 * 12 + 9] = 2;
    assert!(!decode(&mut d, &b, f64::INFINITY));
    reset(&d, 1, false);
    accept(&mut d, &matrix(&[66, 67], Some(symbol(12, 12))), b"AB", Some("AB"));
    assert_eq!(d.corrected_codewords, 0);
}
/// Regression: independent writer matches published placement and parity. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn independent_writer_matches_published_placement_and_parity() {
    // ZXing3.5.3 PlacementTestCase (Apache2, LICENSE-Code128), explicit AIMAIM.
    let words = [
        66, 74, 78, 66, 74, 78, 129, 56, 35, 102, 192, 96, 226, 100, 156, 1, 107, 221,
    ];
    assert_eq!(parity(&words[..8], 10), words[8..]);
    let expected = [
        "011100001111",
        "001010101000",
        "010001010100",
        "001010100010",
        "000111000100",
        "011000010100",
        "000100001101",
        "011000010000",
        "001100001101",
        "100010010111",
        "011101011010",
        "001011001010",
    ];
    let p = place(12, 12);
    for y in 0..12 {
        for x in 0..12 {
            let (w, b) = p[y * 12 + x].unwrap();
            assert_eq!((words[w] >> b) & 1, expected[y].as_bytes()[x] - b'0');
        }
    }
}
/// Regression: all thirty standard layouts full nonconstant capacity and reuse. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn all_thirty_standard_layouts_full_nonconstant_capacity_and_reuse() {
    let mut d = DmMatrixDecoder::new();
    for layout in SYMBOLS
        .into_iter()
        .chain([SYMBOLS[0], SYMBOLS[23], SYMBOLS[29], SYMBOLS[0]])
    {
        let raw: Vec<_> = (0..layout[2])
            .map(|i| (32 + (i * 37 + layout[0]) % 95) as u8)
            .collect();
        accept(
            &mut d,
            &matrix(&ascii(&raw), Some(layout)),
            &raw,
            Some(std::str::from_utf8(&raw).unwrap()),
        );
        assert_eq!(d.corrected_codewords, 0);
        assert_eq!((d.eci, d.py_macro, d.sequence_index), (-1, 0, -1));
    }
}
/// Regression: ascii controls digit pairs upper shift and binary lengths. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn ascii_controls_digit_pairs_upper_shift_and_binary_lengths() {
    let mut d = DmMatrixDecoder::new();
    let raw = b"\0\t\n\rA\x1dZ\x7f";
    accept(
        &mut d,
        &matrix(&ascii(raw), None),
        raw,
        Some(std::str::from_utf8(raw).unwrap()),
    );
    accept(
        &mut d,
        &matrix(&[130, 139, 172, 229, 66], None),
        b"00094299A",
        Some("00094299A"),
    );
    accept(
        &mut d,
        &matrix(&ascii(b"\x80\xff"), None),
        b"\x80\xff",
        None,
    );
    assert!(!d.has_text);
    assert_eq!(d.utf8_length, 0);
    for size in [256, 1, 249, 250, 251, 512, 1500, 1555] {
        let raw: Vec<_> = (0..size)
            .map(|i| {
                if size == 256 {
                    i as u8
                } else {
                    ((i * 73 + 129) % 256) as u8
                }
            })
            .collect();
        accept(
            &mut d,
            &matrix(&base256(&raw, vec![], false), None),
            &raw,
            None,
        );
    }
    accept(
        &mut d,
        &matrix(&base256(b"\0\x81\xf1", vec![], true), Some(symbol(12, 12))),
        b"\0\x81\xf1",
        None,
    );
    let words: Vec<_> = (0..1558).map(|i| (130 + i % 100) as u8).collect();
    let expected: String = (0..1558).map(|i| format!("{:02}", i % 100)).collect();
    accept(
        &mut d,
        &matrix(&words, Some(symbol(144, 144))),
        expected.as_bytes(),
        Some(&expected),
    );
    assert_eq!(d.payload_length, 3116);
}
/// Regression: all compactions mixed unlatches shifts and edifact alignment. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn all_compactions_mixed_unlatches_shifts_and_edifact_alignment() {
    let mut d = DmMatrixDecoder::new();
    let specs: &[(u8, &[u8], &[u8])] = &[
        (230, &[14, 15, 16], b"ABCA"),
        (239, &[14, 15, 16], b"abcA"),
        (238, &[0, 1, 2, 3, 4, 13, 14, 15, 16], b"\r*> 09ABCA"),
        (230, &[0, 0, 0, 9, 3, 14], b"\0\t A"),
        (239, &[2, 1, 2, 26, 2, 31], b"AZ\x7f"),
        (230, &[2, 0, 2, 26, 2, 31], b"`z\x7f"),
        (230, &[1, 0, 1, 27, 14, 15], b"!\x1dAB"),
        (230, &[1, 30, 14], b"\xc1"),
        (239, &[1, 30, 14], b"\xe1"),
    ];
    for &(latch, values, expected) in specs {
        let mut words = vec![latch];
        words.extend(compact(values));
        words.push(254);
        if matches!(expected, b"ABCA" | b"abcA" | b"\r*> 09ABCA") {
            words.push(66);
        }
        accept(&mut d, &matrix(&words, None), expected, None);
        assert!(!d.gs1);
    }
    let mut mixed = vec![66, 172, 230];
    mixed.extend(compact(&[14, 15, 16]));
    mixed.extend([254, 239]);
    mixed.extend(compact(&[14, 15, 16]));
    mixed.extend([254, 238]);
    mixed.extend(compact(&[14, 15, 16]));
    mixed.push(254);
    mixed.extend(edifact(b"EFGH"));
    mixed = base256(b"\0\xfe", mixed, false);
    mixed.push(91);
    accept(
        &mut d,
        &matrix(&mixed, None),
        b"A42ABCabcABCEFGH\0\xfeZ",
        None,
    );
    for (latch, expected) in [(230, b"ABC"), (239, b"abc"), (238, b"ABC")] {
        let mut words = vec![latch];
        words.extend(compact(&[14, 15, 16]));
        accept(
            &mut d,
            &matrix(&words, Some(symbol(10, 10))),
            expected,
            None,
        );
        let mut words = vec![latch];
        words.extend(compact(&[14, 15, 16, 14, 15, 16, 14, 15, 16]));
        words.push(66);
        let mut raw = expected.repeat(3);
        raw.push(b'A');
        accept(&mut d, &matrix(&words, Some(symbol(14, 14))), &raw, None);
    }
    for latch in [230, 239] {
        let mut words = vec![latch];
        words.extend(compact(&[0, 0, 0]));
        accept(
            &mut d,
            &matrix(&words, Some(symbol(10, 10))),
            b"\0",
            Some("\0"),
        );
        words.extend([254, 66]);
        accept(
            &mut d,
            &matrix(&words, Some(symbol(12, 12))),
            b"\0A",
            Some("\0A"),
        );
    }
    for raw in [
        &b"A"[..],
        &b"AB"[..],
        &b"ABC"[..],
        &b"ABCD"[..],
        &b"ABCDE"[..],
        &b"ABCDEF"[..],
        &b"ABCDEFG"[..],
        &b"ABCD?^"[..],
    ] {
        let mut words = edifact(raw);
        words.push(91);
        let mut expected = raw.to_vec();
        expected.push(b'Z');
        accept(
            &mut d,
            &matrix(&words, None),
            &expected,
            Some(std::str::from_utf8(&expected).unwrap()),
        );
    }
    let mut words = base256(b"\0\xff\x80", vec![], false);
    words.push(66);
    accept(&mut d, &matrix(&words, None), b"\0\xff\x80A", None);
}
/// Regression: eci multibyte exact binary and segment switches. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn eci_multibyte_exact_binary_and_segment_switches() {
    let mut d = DmMatrixDecoder::new();
    let cases: &[(usize, &[u8], &str)] = &[
        (0, b"\x82", "é"),
        (1, b"\xe9", "é"),
        (2, b"\x82", "é"),
        (3, b"\0\xff", "\0ÿ"),
        (20, b"\x8a\xbf", "漢"),
        (25, b"\0A\x6f\x22", "A漢"),
        (26, b"\0\xc3\xa9\xf0\x9f\x98\x80", "\0é😀"),
        (27, b"\0\x7f", "\0\x7f"),
        (170, b"A\0\x7f", "A\0\x7f"),
        (28, b"\xa4\xa4", "中"),
        (29, b"\xca\xe9", "书"),
        (31, b"\x81\x40", "丂"),
        (32, b"\x81\x30\x81\x30", "\u{80}"),
        (30, b"\xb0\xa1", "가"),
        (33, b"A\0\x22\x6f\x3d\xd8\0\xde", "A漢😀"),
        (34, b"\0\0\0A\0\0\x6f\x22\0\x01\xf6\0", "A漢😀"),
        (35, b"A\0\0\0\x22\x6f\0\0\0\xf6\x01\0", "A漢😀"),
    ];
    for &(assignment, raw, expected) in cases {
        accept(
            &mut d,
            &matrix(&base256(raw, eci(assignment), false), None),
            raw,
            Some(expected),
        );
        assert_eq!(d.eci, assignment as i64);
    }
    for assignment in [14, 899, 16382, 16383, 999999] {
        accept(
            &mut d,
            &matrix(&base256(b"\0\x80\xffA", eci(assignment), false), None),
            b"\0\x80\xffA",
            None,
        );
        assert_eq!(d.eci, assignment as i64);
        assert!(!d.has_text);
        assert_eq!(d.utf8_length, 0);
    }
    let mut words = base256(b"\xe9", eci(3), false);
    words.extend(eci(26));
    words = base256(b"\xc3\xa9", words, false);
    accept(&mut d, &matrix(&words, None), b"\xe9\xc3\xa9", Some("éé"));
    assert_eq!(d.eci, 26);
}
/// Regression: registered single byte eci independent mapping facts. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn registered_single_byte_eci_independent_mapping_facts() {
    // Encoded bytes below are standard Python codec facts frozen without a reader.
    let cases: &[(usize, u8, &str)] = &[
        (4, 0xa3, "Ł"),
        (5, 0xa1, "Ħ"),
        (6, 0xc0, "Ā"),
        (7, 0xcf, "Я"),
        (8, 0xd4, "ش"),
        (9, 0xd9, "Ω"),
        (10, 0xe0, "א"),
        (11, 0xd0, "Ğ"),
        (12, 0xaf, "Ŋ"),
        (13, 0xa1, "ก"),
        (15, 0xc2, "Ā"),
        (16, 0xa1, "Ḃ"),
        (17, 0xa4, "€"),
        (18, 0xaa, "Ș"),
        (21, 0xa3, "Ł"),
        (22, 0xdf, "Я"),
        (23, 0x80, "€"),
        (24, 0xd4, "ش"),
    ];
    let mut d = DmMatrixDecoder::new();
    for &(assignment, byte, character) in cases {
        let raw = [b'A', 0, byte];
        let expected = String::from("A\0") + character;
        accept(
            &mut d,
            &matrix(&base256(&raw, eci(assignment), false), None),
            &raw,
            Some(&expected),
        );
        assert_eq!(d.eci, assignment as i64);
    }
}
/// Regression: explicit charset contradictions fail closed and reset all outputs. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn explicit_charset_contradictions_fail_closed_and_reset_all_outputs() {
    let cases: &[(usize, &[u8])] = &[
        (26, b"\xc0\x80"),
        (26, b"\xed\xa0\x80"),
        (26, b"\xf4\x90\x80\x80"),
        (26, b"\xe2\x82"),
        (25, b"\xd8\0"),
        (25, b"\0"),
        (27, b"\x80"),
        (170, b"\x80"),
        (20, b"\x81"),
        (29, b"\xa1"),
        (28, b"\xa4"),
        (28, b"\xa4\x20"),
        (29, b"\x81\x30\x81\x30"),
        (31, b"\x81"),
        (31, b"\x81\x30"),
        (32, b"\x81\x30\x81"),
        (32, b"\x81\x30\x20\x30"),
        (30, b"\xb0"),
        (30, b"\xb0\x20"),
        (33, b"\0\xd8"),
        (33, b"\0\xdc"),
        (33, b"A"),
        (34, b"\0\0\xd8\0"),
        (34, b"\0\x11\0\0"),
        (34, b"\0\0\0"),
        (35, b"\0\xd8\0\0"),
        (35, b"\0\0\x11\0"),
        (35, b"\0"),
    ];
    let mut d = DmMatrixDecoder::new();
    for &(assignment, raw) in cases {
        accept(&mut d, &matrix(&[66], None), b"A", Some("A"));
        assert!(!decode(
            &mut d,
            &matrix(&base256(raw, eci(assignment), false), None),
            f64::INFINITY
        ));
        reset(&d, 7, false);
    }
    let national = [35, 36, 64, 91, 92, 93, 94, 96, 123, 124, 125, 126];
    accept(
        &mut d,
        &matrix(&base256(&national, eci(27), false), None),
        &national,
        Some(std::str::from_utf8(&national).unwrap()),
    );
    for byte in national {
        assert!(!decode(
            &mut d,
            &matrix(&base256(&[byte], eci(170), false), None),
            f64::INFINITY
        ));
        reset(&d, 7, false);
    }
}
/// Regression: fnc1 gs1 application indicators macro append and reader programming. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn fnc1_gs1_application_indicators_macro_append_and_reader_programming() {
    let mut d = DmMatrixDecoder::new();
    accept(
        &mut d,
        &matrix(&[232, 140, 66, 232, 151, 67], None),
        b"10A\x1d21B",
        Some("10A\x1d21B"),
    );
    assert!(d.gs1);
    assert_eq!((d.fnc1_position, d.application_indicator), (1, -1));
    accept(
        &mut d,
        &matrix(&[66, 89, 232, 67], None),
        b"AX\x1dB",
        Some("AX\x1dB"),
    );
    assert!(!d.gs1);
    accept(&mut d, &matrix(&[232], None), b"", Some(""));
    assert!(d.gs1);
    for (identifier, raw) in [
        (66, &b"A"[..]),
        (91, &b"Z"[..]),
        (98, &b"a"[..]),
        (123, &b"z"[..]),
        (130, &b"00"[..]),
        (229, &b"99"[..]),
    ] {
        for structured in [false, true] {
            let mut words = if structured {
                vec![233, 15, 1, 1]
            } else {
                vec![]
            };
            words.extend([identifier, 232, 67]);
            let mut expected = raw.to_vec();
            expected.push(b'B');
            accept(
                &mut d,
                &matrix(&words, None),
                &expected,
                Some(std::str::from_utf8(&expected).unwrap()),
            );
            assert!(!d.gs1);
            assert_eq!(
                (d.fnc1_position, d.application_indicator),
                (2, identifier as i64)
            );
        }
    }
    accept(
        &mut d,
        &matrix(&[49, 232, 67], None),
        b"0\x1dB",
        Some("0\x1dB"),
    );
    assert_eq!((d.fnc1_position, d.application_indicator), (0, -1));
    for (control, number) in [(236, 5), (237, 6)] {
        let mut words = vec![control];
        words.extend(ascii(b"A\0Z"));
        let mut raw = b"[)>\x1e0".to_vec();
        raw.push(b'0' + number);
        raw.extend(b"\x1dA\0Z\x1e\x04");
        accept(
            &mut d,
            &matrix(&words, None),
            &raw,
            Some(std::str::from_utf8(&raw).unwrap()),
        );
        assert_eq!(d.py_macro, number as i64);
        assert!(!d.gs1);
    }
    for (index, count, first, second) in [
        (0, 2, 1, 1),
        (1, 2, 254, 254),
        (0, 16, 1, 254),
        (15, 16, 254, 1),
    ] {
        let words = [233, (index << 4) | (17 - count), first, second, 232, 66];
        accept(&mut d, &matrix(&words, None), b"A", Some("A"));
        assert_eq!(
            (d.sequence_index, d.sequence_count, d.sequence_file_id),
            (
                index as i64,
                count as i64,
                (first as i64 - 1) * 254 + second as i64
            )
        );
        assert!(d.gs1);
    }
    accept(&mut d, &matrix(&[67], None), b"B", Some("B"));
    assert_eq!(
        (d.sequence_index, d.sequence_count, d.sequence_file_id),
        (-1, 0, -1)
    );
    let mut words = vec![234];
    words.extend(ascii(b"\0PROGRAM\x1b"));
    accept(
        &mut d,
        &matrix(&words, None),
        b"\0PROGRAM\x1b",
        Some("\0PROGRAM\x1b"),
    );
    assert!(d.reader_programming);
    accept(&mut d, &matrix(&[66], None), b"A", Some("A"));
    assert!(!d.reader_programming);
    let mut words = base256(b"\0A", eci(25), false);
    words.push(232);
    words = base256(b"\0B", words, false);
    accept(&mut d, &matrix(&words, None), b"\0A\x1d\0B", Some("A\x1dB"));
    assert_eq!(d.eci, 25);
    let mut prefix = vec![236];
    prefix.extend(eci(25));
    accept(
        &mut d,
        &matrix(&base256(b"\0A", prefix, false), None),
        b"[)>\x1e05\x1d\0A\x1e\x04",
        Some("[)>\x1e05\x1dA\x1e\x04"),
    );
    assert_eq!((d.py_macro, d.eci), (5, 25));
}
/// Regression: independent rs error erasure mixed boundaries and residual syndromes. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn independent_rs_error_erasure_mixed_boundaries_and_residual_syndromes() {
    let mut d = DmMatrixDecoder::new();
    for layout in [
        symbol(10, 10),
        symbol(12, 12),
        symbol(18, 18),
        symbol(16, 48),
        symbol(52, 52),
    ] {
        let b = matrix(&[66, 67], Some(layout));
        let blocks = layout[2].div_ceil(layout[5]);
        let ecc = layout[6];
        let mut indices: Vec<_> = (0..layout[2]).step_by(blocks).collect();
        indices.extend((0..ecc).map(|i| layout[2] + i * blocks));
        for (errors, erasures) in [
            (ecc / 2, 0),
            (0, ecc),
            (1, ecc - 2),
            (ecc / 2 - 1, ecc - 2 * (ecc / 2 - 1)),
        ] {
            let (observed, changed) =
                damage(&b, &indices[..errors], &indices[errors..errors + erasures]);
            accept(&mut d, &observed, b"AB", Some("AB"));
            assert_eq!(d.corrected_codewords, changed);
        }
        let (observed, _) = damage(&b, &[], &indices[..ecc + 1]);
        assert!(!decode(&mut d, &observed, f64::INFINITY));
        reset(&d, 4, false);
    }
    // Odd degrees guarantee t+1 errors cannot be within t of another word.
    for layout in [symbol(10, 10), symbol(12, 12), symbol(8, 32)] {
        let b = matrix(&[66], Some(layout));
        let errors: Vec<_> = (0..layout[6] / 2 + 1).collect();
        let (observed, _) = damage(&b, &errors, &[]);
        assert!(!decode(&mut d, &observed, f64::INFINITY));
        reset(&d, 4, false);
        accept(&mut d, &b, b"A", Some("A"));
    }
    let b = matrix(&[66, 67], Some(symbol(10, 10)));
    let mut observed = matrix(&[66, 67], Some(symbol(10, 10)));
    for i in 0..2 {
        for &p in &b.owners[i] {
            observed.cells[p] = -1;
        }
    }
    accept(&mut d, &observed, b"AB", Some("AB"));
    assert_eq!(d.corrected_codewords, 2);
}
/// Regression: iso144 uneven blocks last data column and full parity erasure budgets. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn iso144_uneven_blocks_last_data_column_and_full_parity_erasure_budgets() {
    let layout = symbol(144, 144);
    let raw: Vec<_> = (0..layout[2]).map(|i| (32 + (i * 19) % 95) as u8).collect();
    let b = matrix(&ascii(&raw), Some(layout));
    let mut d = DmMatrixDecoder::new();
    accept(&mut d, &b, &raw, None);
    let mut errors = vec![];
    let mut erasures = vec![];
    for block in 0..10 {
        errors.extend([
            block,
            block + 10 * if block < 8 { 155 } else { 154 },
            1558 + block,
        ]);
        erasures.extend([10 + block, 1558 + 61 * 10 + block]);
    }
    let (observed, changed) = damage(&b, &errors, &erasures);
    accept(&mut d, &observed, &raw, None);
    assert_eq!(d.corrected_codewords, changed);
    let mut all_parity: Vec<_> = (1558..2178).collect();
    let (observed, changed) = damage(&b, &[], &all_parity);
    accept(&mut d, &observed, &raw, None);
    assert_eq!(d.corrected_codewords, changed);
    all_parity.push(9);
    let (observed, _) = damage(&b, &[], &all_parity);
    assert!(!decode(&mut d, &observed, f64::INFINITY));
    reset(&d, 4, false);
}
/// Regression: malformed high level headers modes lengths and truncation. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn malformed_high_level_headers_modes_lengths_and_truncation() {
    let small = Some(symbol(10, 10));
    let mut cases: Vec<(Vec<u8>, Option<Layout>)> = vec![
        (vec![0], None),
        (vec![242], None),
        (vec![254, 66], None),
        (vec![255, 66], None),
        (vec![66, 66, 254], small),
        (vec![66, 66, 235], small),
        (vec![239, 0, 0], small),
        (vec![238, 255, 255], small),
        (vec![240, 255, 255], small),
        (vec![66, 66, 231], small),
        (vec![235, 0], None),
        (vec![235, 129], None),
        (vec![241, 255, 66], small),
        (vec![241, 128, 0], small),
        (vec![241, 192, 1], small),
        (vec![66, 66, 241], small),
        (vec![233, 1, 1], small),
        (vec![233, 0, 1, 1], None),
        (vec![233, 16, 1, 1], None),
        (vec![233, 47, 1, 1], None),
        (vec![233, 15, 0, 1], None),
        (vec![233, 15, 1, 255], None),
        (vec![66, 233, 15, 1, 1], None),
        (vec![66, 234], None),
        (vec![66, 236], None),
        (vec![236, 237], None),
        (vec![231, randomize(250, 2), randomize(1, 3)], small),
    ];
    for (latch, values) in [(230, [0, 32, 14]), (239, [2, 32, 14])] {
        let mut words = vec![latch];
        words.extend(compact(&values));
        cases.push((words, small));
    }
    let mut d = DmMatrixDecoder::new();
    for (words, layout) in cases {
        accept(
            &mut d,
            &matrix(&[236, 66], None),
            b"[)>\x1e05\x1dA\x1e\x04",
            None,
        );
        assert!(
            !decode(&mut d, &matrix(&words, layout), f64::INFINITY),
            "words {words:?}"
        );
        reset(&d, 5, false);
    }
}
/// Regression: malformed dimensions cells physical regions and expiry reuse. Independent writer inputs exercise this contract across decoder reuse.
#[test]
fn malformed_dimensions_cells_physical_regions_and_expiry_reuse() {
    let mut d = DmMatrixDecoder::new();
    let valid = matrix(&[66], None);
    for (values, rows, columns) in [
        (&valid.cells[..], 10, 12),
        (&valid.cells[..], 0, 10),
        (&valid.cells[..], -10, 10),
        (&valid.cells[..99], 10, 10),
        (&vec![0; 8 * 48][..], 8, 48),
    ] {
        assert!(!d.decode_matrix(values, rows, columns, f64::INFINITY));
        reset(&d, 1, false);
    }
    for invalid in [-2, 2, 255] {
        let mut b = matrix(&[66], None);
        b.cells[22] = invalid;
        assert!(!decode(&mut d, &b, f64::INFINITY));
        reset(&d, 1, false);
    }
    for invert in [false, true] {
        let mut b = matrix(&[66], None);
        for v in &mut b.cells {
            *v = if invert { 1 - *v } else { 0 };
        }
        assert!(!decode(&mut d, &b, f64::INFINITY));
        reset(&d, 2, false);
    }
    let mut b = matrix(&[66], Some(symbol(64, 64)));
    b.cells[16 * 64..17 * 64].fill(0);
    b.cells[31 * 64..32 * 64].fill(0);
    assert!(!decode(&mut d, &b, f64::INFINITY));
    reset(&d, 2, false);
    for layout in [
        symbol(10, 10),
        symbol(144, 144),
        symbol(144, 144),
        symbol(8, 32),
    ] {
        let b = matrix(&[66], Some(layout));
        accept(&mut d, &b, b"A", Some("A"));
        let (pl, tl) = (d.payload_length as usize, d.utf8_length as usize);
        assert!(!decode(&mut d, &b, f64::NEG_INFINITY));
        reset(&d, 9, true);
        assert!(d.payload[..pl].iter().all(|&v| v == 0));
        assert!(d.utf8[..tl].iter().all(|&v| v == 0));
        accept(&mut d, &b, b"A", Some("A"));
    }
    let b = matrix(&[233, 15, 1, 1, 232, 66], None);
    accept(&mut d, &b, b"A", Some("A"));
    assert!(!decode(&mut d, &b, f64::NEG_INFINITY));
    reset(&d, 9, true);
    accept(
        &mut d,
        &matrix(&[237, 67], None),
        b"[)>\x1e06\x1dB\x1e\x04",
        None,
    );
    assert_eq!((d.py_macro, d.sequence_index, d.gs1), (6, -1, false));
}
