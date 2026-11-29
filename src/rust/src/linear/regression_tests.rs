// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Independent encoders and constructed source images exercise physical guards,
//! quiet evidence, grammar/checksum rejection, capacity boundaries, and independent copies
//! across decoder reuse. Synthetic perturbations change scale, ink, or individual widths
//! without depending on production codebooks. Tests retain their independent literals
//! and upstream attribution below.

//! Independent scalar fixtures ported from tests/test_{code128,code39,code93,itf}.py
//! and tests/fixtures.py. Encoders below never consult production codebooks.
//! Code93 bit literals originate in ZXing Code93Reader.java, zxing-3.5.3,
//! Copyright 2010 ZXing authors, Apache-2.0 (https://www.apache.org/licenses/LICENSE-2.0).
//! Distributed AS IS, without warranties or conditions of any kind.
use super::{
    code128::Code128Decoder, code39::Code39Decoder, code93::Code93Decoder, ean::EANDecoder,
    itf::ITFDecoder,
};

const BASIC: &str = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%";
const C39: [&str; 44] = [
    "nnnwwnwnn",
    "wnnwnnnnw",
    "nnwwnnnnw",
    "wnwwnnnnn",
    "nnnwwnnnw",
    "wnnwwnnnn",
    "nnwwwnnnn",
    "nnnwnnwnw",
    "wnnwnnwnn",
    "nnwwnnwnn",
    "wnnnnwnnw",
    "nnwnnwnnw",
    "wnwnnwnnn",
    "nnnnwwnnw",
    "wnnnwwnnn",
    "nnwnwwnnn",
    "nnnnnwwnw",
    "wnnnnwwnn",
    "nnwnnwwnn",
    "nnnnwwwnn",
    "wnnnnnnww",
    "nnwnnnnww",
    "wnwnnnnwn",
    "nnnnwnnww",
    "wnnnwnnwn",
    "nnwnwnnwn",
    "nnnnnnwww",
    "wnnnnnwwn",
    "nnwnnnwwn",
    "nnnnwnwwn",
    "wwnnnnnnw",
    "nwwnnnnnw",
    "wwwnnnnnn",
    "nwnnwnnnw",
    "wwnnwnnnn",
    "nwwnwnnnn",
    "nwnnnnwnw",
    "wwnnnnwnn",
    "nwwnnnwnn",
    "nwnwnwnnn",
    "nwnwnnnwn",
    "nwnnnwnwn",
    "nnnwnwnwn",
    "nwnnwnwnn",
];
/// Build independent Code39 runs with explicit narrow scale, wide ratio, quiet and inter-word gap.
fn c39(text: &str, scale: f64, ratio: f64, quiet: f64, gap: f64) -> Vec<f64> {
    let mut runs = vec![quiet * scale];
    for (i, ch) in format!("*{}*", text).bytes().enumerate() {
        if i != 0 {
            runs.push(gap * scale);
        }
        let word = if ch == b'*' {
            43
        } else {
            BASIC.bytes().position(|c| c == ch).unwrap()
        };
        runs.extend(
            C39[word]
                .bytes()
                .map(|c| scale * if c == b'w' { ratio } else { 1.0 }),
        );
    }
    runs.push(quiet * scale);
    runs
}
/// Return the independent literal Code128 width string for the fixture codeword.
fn word128(code: i64) -> &'static str {
    match code {
        0 => "212222",
        1 => "222122",
        2 => "222221",
        11 => "231212",
        12 => "112232",
        17 => "123221",
        25 => "321122",
        33 => "111323",
        34 => "131123",
        35 => "131321",
        36 => "112313",
        41 => "231311",
        45 => "113123",
        63 => "111224",
        64 => "111422",
        65 => "121124",
        66 => "121421",
        67 => "141122",
        68 => "141221",
        74 => "142211",
        76 => "221114",
        87 => "421112",
        91 => "412121",
        96 => "114311",
        97 => "411113",
        98 => "411311",
        99 => "113141",
        100 => "114131",
        101 => "311141",
        102 => "411131",
        103 => "211412",
        104 => "211214",
        105 => "211232",
        106 => "2331112",
        _ => panic!("missing independent word {}", code),
    }
}
/// Build framed Code128 runs; an explicit check overrides the calculated modulo-103 checksum for rejection cases.
fn c128(start: i64, data: &[i64], check: Option<i64>) -> Vec<f64> {
    let checksum = check.unwrap_or_else(|| {
        (start
            + data
                .iter()
                .enumerate()
                .map(|(i, w)| (i as i64 + 1) * w)
                .sum::<i64>())
            % 103
    });
    let mut runs = vec![10.0];
    for word in std::iter::once(start)
        .chain(data.iter().copied())
        .chain([checksum, 106])
    {
        runs.extend(word128(word).bytes().map(|c| (c - b'0') as f64));
    }
    runs.push(10.0);
    runs
}
const BITS93: [u16; 48] = [
    0x114, 0x148, 0x144, 0x142, 0x128, 0x124, 0x122, 0x150, 0x112, 0x10a, 0x1a8, 0x1a4, 0x1a2,
    0x194, 0x192, 0x18a, 0x168, 0x164, 0x162, 0x134, 0x11a, 0x158, 0x14c, 0x146, 0x12c, 0x116,
    0x1b4, 0x1b2, 0x1ac, 0x1a6, 0x196, 0x19a, 0x16c, 0x166, 0x136, 0x13a, 0x12e, 0x1d4, 0x1d2,
    0x1ca, 0x16e, 0x176, 0x1ae, 0x126, 0x1da, 0x1d6, 0x132, 0x15e,
];
/// Convert an independent nine-bit Code93 literal into alternating run widths.
fn widths93(word: usize) -> Vec<f64> {
    let mut runs = Vec::new();
    let mut previous = 2;
    for i in (0..9).rev() {
        let bit = (BITS93[word] >> i) & 1;
        if bit != previous {
            runs.push(1.0);
        } else {
            *runs.last_mut().unwrap() += 1.0;
        }
        previous = bit;
    }
    runs
}
/// Compute an independent modulo-47 checksum with cyclic right-to-left weights.
fn check93(words: &[usize], maximum: usize) -> usize {
    words
        .iter()
        .rev()
        .enumerate()
        .map(|(i, w)| (i % maximum + 1) * w)
        .sum::<usize>()
        % 47
}
/// Build Code93 framing/data/C/K runs; optional supplied checks construct invalid-check controls.
fn c93(words: &[usize], c: Option<usize>, k: Option<usize>) -> Vec<f64> {
    let c = c.unwrap_or_else(|| check93(words, 20));
    let mut with_c = words.to_vec();
    with_c.push(c);
    let k = k.unwrap_or_else(|| check93(&with_c, 15));
    let mut runs = vec![10.0];
    for word in std::iter::once(47)
        .chain(words.iter().copied())
        .chain([c, k, 47])
    {
        runs.extend(widths93(word));
    }
    runs.extend([1.0, 10.0]);
    runs
}
/// Encode one ASCII byte into independent basic/shift Code93 words for renderer coverage.
fn ascii93(value: u8) -> Vec<usize> {
    if let Some(i) = BASIC.bytes().position(|b| b == value) {
        return vec![i];
    }
    let (shift, letter) = match value {
        0 => (44, b'U'),
        1..=26 => (43, value + 64),
        27..=31 => (44, value + 38),
        32..=44 => (45, value + 32),
        58 => (45, b'Z'),
        59..=63 => (44, value + 11),
        64 => (44, b'V'),
        65..=95 => (44, value - 16),
        96 => (44, b'W'),
        97..=122 => (46, value - 32),
        123..=127 => (44, value - 43),
        _ => panic!("ASCII only"),
    };
    vec![shift, BASIC.bytes().position(|b| b == letter).unwrap()]
}
const ITF: [&str; 10] = [
    "NNWWN", "WNNNW", "NWNNW", "WWNNN", "NNWNW", "WNWNN", "NWWNN", "NNNWW", "WNNWN", "NWNWN",
];
/// Build interleaved digit-pair runs with explicit pair scale drift and stop ratio.
fn itf(text: &str, scale: f64, ratio: f64, pair_scales: &[f64], stop_ratio: f64) -> Vec<f64> {
    assert!(text.len() >= 2 && text.len() % 2 == 0);
    let mut runs = vec![10.0 * scale, scale, scale, scale, scale];
    let mut local = scale;
    for (i, pair) in text.as_bytes().chunks_exact(2).enumerate() {
        local = scale
            * if pair_scales.is_empty() {
                1.0
            } else {
                pair_scales[i]
            };
        for (a, b) in ITF[(pair[0] - b'0') as usize]
            .bytes()
            .zip(ITF[(pair[1] - b'0') as usize].bytes())
        {
            runs.push(local * if a == b'W' { ratio } else { 1.0 });
            runs.push(local * if b == b'W' { ratio } else { 1.0 });
        }
    }
    runs.extend([local * stop_ratio, local, local, 10.0 * local]);
    runs
}
/// Join two physical run sequences by merging their adjacent white quiet runs.
fn join(a: &[f64], b: &[f64]) -> Vec<f64> {
    let mut runs = a[..a.len() - 1].to_vec();
    runs.push(a[a.len() - 1] + b[0]);
    runs.extend_from_slice(&b[1..]);
    runs
}

// Shared assertions concern copied outputs and physical extents, not private scratch layout.
macro_rules! scalar_contract {
    ($name:ident,$ty:ty,$good:expr,$text:expr,$kind:expr,$modules:expr) => {
        #[test]
        fn $name() {
            let good: Vec<f64> = $good;
            let original = good.clone();
            let mut d = <$ty>::new();
            assert!(d.decode_runs(&good, good.len() as i64, false));
            assert_eq!(d.text, $text);
            assert_eq!(d.symbology, $kind);
            assert_eq!((d.start_run, d.end_run), (1, good.len() as i64 - 2));
            assert_eq!(d.total_modules, $modules);
            assert!(d.error.is_finite() && d.error >= 0.0);
            let retained = d.text.clone();
            let mut padded = good.clone();
            padded.extend([f64::NAN, -1.0]);
            assert!(d.decode_runs(&padded, good.len() as i64, false));
            let mut prefix = vec![1.0, 10.0];
            prefix.extend_from_slice(&good[1..]);
            assert!(d.decode_runs(&prefix, prefix.len() as i64, true));
            assert_eq!((d.start_run, d.end_run), (2, prefix.len() as i64 - 2));
            let mut reverse = good.clone();
            reverse.reverse();
            assert!(!d.decode_runs(&reverse, reverse.len() as i64, false));
            reverse.reverse();
            assert!(d.decode_runs(&reverse, reverse.len() as i64, false));
            for count in [-1, 0, good.len() as i64 + 1] {
                assert!(!d.decode_runs(&good, count, false));
                assert_eq!(
                    (&*d.text, d.start_run, d.end_run, d.total_modules),
                    ("", -1, -1, 0)
                );
            }
            for invalid in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 0.0, -0.0, -1.0] {
                for index in [0, 7, good.len() - 1] {
                    assert!(d.decode_runs(&good, good.len() as i64, false));
                    let mut bad = good.clone();
                    bad[index] = invalid;
                    assert!(!d.decode_runs(&bad, bad.len() as i64, false));
                    assert_eq!(
                        (&*d.text, d.start_run, d.end_run, d.total_modules),
                        ("", -1, -1, 0)
                    );
                }
            }
            for index in [0, good.len() - 1] {
                let mut bad = good.clone();
                bad[index] = 2.49;
                assert!(!d.decode_runs(&bad, bad.len() as i64, false));
            }
            let mut boundary = good.clone();
            boundary[0] = 2.5;
            *boundary.last_mut().unwrap() = 2.5;
            assert!(d.decode_runs(&boundary, boundary.len() as i64, false));
            assert!(!d.decode_runs(&good[1..], good.len() as i64 - 1, true));
            assert!(!d.decode_runs(&good[..good.len() - 1], good.len() as i64 - 1, false));
            assert!(d.decode_runs(&good, good.len() as i64, false));
            assert_eq!(d.text, retained);
            assert_eq!(good, original);
        }
    };
}
scalar_contract!(
    code128_physical_and_reuse,
    Code128Decoder,
    c128(104, &[33], None),
    "A",
    "CODE_128",
    46
);
scalar_contract!(
    code39_physical_and_reuse,
    Code39Decoder,
    c39("ABC", 1.0, 3.0, 10.0, 1.0),
    "ABC",
    "CODE_39",
    79
);
scalar_contract!(
    code93_physical_and_reuse,
    Code93Decoder,
    c93(&[10], None, None),
    "A",
    "CODE_93",
    46
);
scalar_contract!(
    itf_physical_and_reuse,
    ITFDecoder,
    itf("12", 1.0, 3.0, &[], 3.0),
    "12",
    "ITF",
    0
);

#[test]
/// Exercise code128 sets controls and latin1 using independent constructed evidence; assertions cover acceptance and retained result state.
fn code128_sets_controls_and_latin1() {
    let cases: &[(i64, &[i64], &str)] = &[
        (103, &[33, 34, 35], "ABC"),
        (103, &[0, 64, 74, 0], " \0\n "),
        (104, &[0, 33, 0], " A "),
        (105, &[0, 1, 2, 99], "00010299"),
        (104, &[33, 99, 0, 12, 100, 65, 101, 74], "A0012a\n"),
        (104, &[65, 98, 64, 66], "a\0b"),
        (103, &[33, 98, 65, 34], "AaB"),
        (104, &[102, 33, 102, 34, 96, 97], "A\u{1d}B"),
        (104, &[100, 65, 66], "áb"),
        (104, &[100, 100, 65, 66, 100, 67, 100, 100, 36], "áâcD"),
        (103, &[101, 64, 101, 101, 65, 101, 66], "\u{80}\u{81}\u{2}"),
        (103, &[64, 74, 100, 100, 65], "\0\ná"),
    ];
    let mut d = Code128Decoder::new();
    for &(start, words, expected) in cases {
        let runs = c128(start, words, None);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, expected);
        assert_eq!(d.total_modules, 11 * (words.len() as i64 + 2) + 13);
    }
    for (start, word, expected) in [(105, 0, "0".repeat(256)), (104, 65, "a".repeat(128))] {
        let runs = c128(start, &vec![word; 128], None);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, expected);
    }
    let over = c128(104, &[65; 129], Some(0));
    assert!(!d.decode_runs(&over, over.len() as i64, false));
    for words in [&[98][..], &[100], &[98, 99], &[33, 103]] {
        let runs = c128(104, words, None);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
}
#[test]
/// Exercise code128 local evidence not checksum search using independent constructed evidence; assertions cover acceptance and retained result state.
fn code128_local_evidence_not_checksum_search() {
    let mut d = Code128Decoder::new();
    let bad = c128(104, &[33, 34, 35], Some(0));
    assert!(!d.decode_runs(&bad, bad.len() as i64, false));
    let mut ambiguous = c128(104, &[0], None);
    ambiguous[7..13].copy_from_slice(&[2.0, 1.5, 2.0, 1.5, 2.0, 2.0]);
    assert!(!d.decode_runs(&ambiguous, ambiguous.len() as i64, false));
    let base = c128(104, &[33], None);
    let mut start = base.clone();
    start[1..7].copy_from_slice(&[1., 1., 1., 3., 2., 3.]);
    let mut stop = base.clone();
    let n = stop.len();
    stop[n - 2] = 4.;
    let mut wrong = base.clone();
    wrong[n - 8..n - 2].copy_from_slice(&[1., 1., 1., 3., 2., 3.]);
    for bad in [
        start,
        stop,
        wrong,
        base[..n - 1].to_vec(),
        base[..n - 2].to_vec(),
        base[..n - 5].to_vec(),
    ] {
        assert!(!d.decode_runs(&bad, bad.len() as i64, false));
    }
    for scale in [0.6, 1.0, 3.5] {
        let mut runs = c128(104, &[33, 34, 35], None);
        for r in &mut runs {
            *r *= scale;
        }
        for i in 1..runs.len() - 1 {
            runs[i] +=
                scale * ((if i % 2 == 1 { 0.35 } else { -0.35 }) + [-0.06, 0.04, 0.02][i % 3]);
        }
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, "ABC");
    }
}

#[test]
/// Exercise code39 literal policy and length using independent constructed evidence; assertions cover acceptance and retained result state.
fn code39_literal_policy_and_length() {
    let mut d = Code39Decoder::new();
    let mut texts = vec![
        BASIC.to_string(),
        "CODE39W".into(),
        "CODE39X".into(),
        "$A/A+A%U".into(),
        " A  B ".into(),
        " ".into(),
        "A".repeat(64),
        (BASIC.repeat(2))[..64].into(),
    ];
    texts.extend(BASIC.chars().map(|c| c.to_string()));
    for text in texts {
        let runs = c39(&text, 1., 3., 10., 1.);
        assert!(d.decode_runs(&runs, runs.len() as i64, false), "{}", text);
        assert_eq!(d.text, text);
    }
    for text in [String::new(), "A".repeat(65), "A*B".into()] {
        let runs = c39(&text, 1., 3., 10., 1.);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
}
#[test]
/// Exercise code39 f64 model boundaries and crossings using independent constructed evidence; assertions cover acceptance and retained result state.
fn code39_f64_model_boundaries_and_crossings() {
    let mut d = Code39Decoder::new();
    for scale in [1e-200, 0.6, 1., 3.5, 1e200] {
        for ratio in [2., 2.5, 3.] {
            let runs = c39("A 09$%/+Z", scale, ratio, 10., 1.);
            let original = runs.clone();
            assert!(d.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!(d.text, "A 09$%/+Z");
            assert_eq!(runs, original);
        }
    }
    for ink in [-0.25, 0., 0.25] {
        let mut runs = c39("ABC 012$%/+", 2.3, 2.5, 10., 1.);
        for i in 1..runs.len() - 1 {
            runs[i] +=
                2.3 * ((if i % 2 == 1 { ink } else { -ink }) + [-0.04, 0.02, 0.03, -0.01][i % 4]);
        }
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, "ABC 012$%/+");
        assert!(d.error > 0.);
    }
    for text in ["S", "ASB", "S 09S", "SS"] {
        for scale in [0.6, 1., 3., 10.] {
            let mut runs = c39(text, scale, 3., 10., 1.);
            let offsets = [0., -0.2, -0.2, 0., 0., 0., 0., 0.1, 0.2, 0.2, 0.];
            for (j, c) in text.bytes().enumerate() {
                if c == b'S' {
                    for e in 0..10 {
                        runs[11 + 10 * j + e] += scale * (offsets[e + 1] - offsets[e]);
                    }
                }
            }
            assert!(d.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!(d.text, text);
            assert!(d.error > 0. && d.error < 0.10);
        }
    }
    for scale in [f64::from_bits(1), f64::from_bits(8), 1e-320, 1e-310] {
        for ratio in [2., 3.] {
            let runs = c39("A9", scale, ratio, 3., 1.);
            assert!(d.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!(d.text, "A9");
        }
    }
    for scale in [1e-300, 1., 4e307] {
        for ratio in [1.81, 3.19] {
            for ink in [-0.449, 0.449] {
                let mut runs = c39(" A9$", scale, ratio, 2.5001, 1.);
                for i in 1..runs.len() - 1 {
                    runs[i] += scale * if i % 2 == 1 { ink } else { -ink };
                }
                assert!(d.decode_runs(&runs, runs.len() as i64, false));
                assert_eq!(d.text, " A9$");
                assert!(d.error.is_finite());
            }
        }
    }
    for scale in [1e-301, 1e-300, 1., 4e307] {
        for (ink, jitter) in [
            (0.449, 0.61),
            (0.449, -0.61),
            (-0.449, 0.40),
            (-0.449, -0.40),
        ] {
            let mut runs = c39("A9$", scale, 3., 2.5001, 1.);
            for i in 1..runs.len() - 1 {
                runs[i] += scale * if i % 2 == 1 { ink } else { -ink };
            }
            let offsets = [
                0.,
                jitter,
                0.75 * jitter,
                jitter,
                jitter,
                jitter,
                jitter,
                0.75 * jitter,
                jitter,
                0.,
            ];
            for e in 0..9 {
                runs[1 + e] += scale * (offsets[e + 1] - offsets[e]);
            }
            assert!(runs.iter().all(|v| v.is_finite() && *v > 0.));
            assert!(d.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!(d.text, "A9$");
            runs[0] = 2.49 * scale;
            assert!(!d.decode_runs(&runs, runs.len() as i64, false));
        }
    }
}
#[test]
/// Exercise code39 grammar ambiguity and candidate order using independent constructed evidence; assertions cover acceptance and retained result state.
fn code39_grammar_ambiguity_and_candidate_order() {
    let mut d = Code39Decoder::new();
    for word in [
        [1.; 9],
        [3., 3., 1., 1., 1., 3., 1., 1., 3.],
        [1., 1., 1., 1., 1., 3., 1., 1., 3.],
        [2., 1., 2., 1., 1., 3., 1., 1., 3.],
    ] {
        let mut runs = c39("A", 1., 3., 10., 1.);
        runs[11..20].copy_from_slice(&word);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    for gap in [0.1, 2.1, 4.] {
        let runs = c39("AB", 1., 3., 10., gap);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    let runs = c39("ABC", 1., 3., 10., 1.4);
    assert!(d.decode_runs(&runs, runs.len() as i64, false));
    for ratio in [1.4, 1.65, 3.5, 4.] {
        let runs = c39("ABC", 1., ratio, 10., 1.);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    for factor in [0.4, 2.1] {
        let mut runs = c39("ABC", 1., 3., 10., 1.);
        for r in &mut runs[11..20] {
            *r *= factor;
        }
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    let mut abrupt = c39("ABC", 1., 2., 10., 1.);
    abrupt[11..20].copy_from_slice(&[3., 1., 1., 1., 1., 3., 1., 1., 3.]);
    assert!(!d.decode_runs(&abrupt, abrupt.len() as i64, false));
    let base = c39("ABC", 1., 3., 10., 1.);
    let n = base.len();
    for range in [1..10, n - 10..n - 1] {
        let mut bad = base.clone();
        bad[range].copy_from_slice(&[3., 1., 1., 1., 1., 3., 1., 1., 3.]);
        assert!(!d.decode_runs(&bad, bad.len() as i64, false));
    }
    let mut damaged = base.clone();
    damaged[n - 2] = 5.;
    assert!(!d.decode_runs(&damaged, n as i64, false));
    for cut in [2, 5, 10] {
        assert!(!d.decode_runs(&base[..n - cut], (n - cut) as i64, false));
    }
    let mut merged = base.clone();
    merged.remove(10);
    assert!(!d.decode_runs(&merged, merged.len() as i64, false));
    let mut context = vec![1.; 40];
    context.extend(c39("A9$", 1., 2.5, 2.5001, 1.));
    assert!(d.decode_runs(&context, context.len() as i64, false));
    assert_eq!((d.text.as_str(), d.start_run), ("A9$", 41));
    let mut noisy = c39("NOISY", 1., 2.5, 10., 1.);
    for i in 1..noisy.len() - 1 {
        noisy[i] += [0.06, -0.03, 0.02][i % 3];
    }
    let clean = c39("CLEAN", 1., 2.5, 10., 1.);
    for (first, second, start) in [(&noisy, &clean, noisy.len() as i64), (&clean, &noisy, 1)] {
        let runs = join(first, second);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, "CLEAN");
        assert_eq!(d.start_run, start);
    }
    let tied = join(&c39("A", 1., 2., 10., 1.), &c39("B", 1., 2., 10., 1.));
    assert!(d.decode_runs(&tied, tied.len() as i64, false));
    assert_eq!((d.text.as_str(), d.start_run), ("A", 1));
}

#[test]
/// Exercise code93 full ascii and all shift pairs using independent constructed evidence; assertions cover acceptance and retained result state.
fn code93_full_ascii_and_all_shift_pairs() {
    let mut d = Code93Decoder::new();
    for value in 0..=127u8 {
        let runs = c93(&ascii93(value), None, None);
        assert!(
            d.decode_runs(&runs, runs.len() as i64, false),
            "ASCII {}",
            value
        );
        assert_eq!(d.text.as_bytes(), &[value]);
    }
    for shift in 43..=46 {
        for letter in 0..26 {
            let expected = match shift {
                43 => letter + 1,
                46 => 97 + letter,
                45 => {
                    if letter < 15 {
                        33 + letter
                    } else if letter == 25 {
                        58
                    } else {
                        continue;
                    }
                }
                _ => match letter {
                    0..=4 => 27 + letter,
                    5..=9 => 59 + letter - 5,
                    10..=14 => 91 + letter - 10,
                    15..=19 => 123 + letter - 15,
                    20 => 0,
                    21 => 64,
                    22 => 96,
                    _ => 127,
                },
            };
            let runs = c93(&[shift, 10 + letter], None, None);
            assert!(d.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!(d.text.as_bytes(), &[expected as u8]);
        }
    }
    for text in [
        BASIC,
        " $%/+ A  ",
        "$A%U/A+A",
        "\0\n\r\t\u{1b}\u{1f}\u{7f} abcXYZ\0",
    ] {
        let words: Vec<_> = text.bytes().flat_map(ascii93).collect();
        let runs = c93(&words, None, None);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, text);
    }
    for shift in 43..=46 {
        let trailing = c93(&[shift], None, None);
        assert!(!d.decode_runs(&trailing, trailing.len() as i64, false));
        for following in (0..10).chain(36..47) {
            let runs = c93(&[shift, following], None, None);
            assert!(!d.decode_runs(&runs, runs.len() as i64, false));
        }
    }
    for following in 25..35 {
        let runs = c93(&[45, following], None, None);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    let trailing = c93(&[10, 43], None, None);
    assert!(!d.decode_runs(&trailing, trailing.len() as i64, false));
}
#[test]
/// Exercise code93 checksums capacity and physical rejection using independent constructed evidence; assertions cover acceptance and retained result state.
fn code93_checksums_capacity_and_physical_rejection() {
    let mut d = Code93Decoder::new();
    for length in [1, 14, 15, 16, 19, 20, 21, 39, 40, 41, 119, 120] {
        let words: Vec<_> = (0..length).map(|i| (i * 7 + 3) % 43).collect();
        let expected: String = words.iter().map(|w| BASIC.as_bytes()[*w] as char).collect();
        let runs = c93(&words, None, None);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, expected);
        let c = check93(&words, 20);
        let mut with_c = words.clone();
        with_c.push(c);
        let k = check93(&with_c, 15);
        for bad in [
            c93(&words, Some((c + 1) % 47), None),
            c93(&words, None, Some((k + 1) % 47)),
        ] {
            assert!(!d.decode_runs(&bad, bad.len() as i64, false));
        }
    }
    let raw = c93(&[44, 30, 46, 10], None, None);
    assert!(d.decode_runs(&raw, raw.len() as i64, false));
    assert_eq!(d.text, "\0a");
    let wrong = c93(&[44, 30, 46, 10], Some(97 % 47), None);
    assert!(!d.decode_runs(&wrong, wrong.len() as i64, false));
    for words in [vec![10; 120], [46, 10].repeat(60)] {
        let runs = c93(&words, None, None);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
    }
    for words in [
        vec![],
        vec![10; 121],
        [46, 10].repeat(61),
        vec![10, 47, 11],
        vec![47],
        vec![10, 47],
    ] {
        let runs = c93(&words, None, None);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    let base = c93(&[10, 11, 12], None, None);
    let n = base.len();
    for count in 0..n {
        assert!(!d.decode_runs(&base, count as i64, false));
    }
    for range in [1..7, n - 8..n - 2] {
        let mut bad = base.clone();
        bad[range].copy_from_slice(&widths93(10));
        assert!(!d.decode_runs(&bad, n as i64, false));
    }
    for width in [0.1, 2.] {
        let mut bad = base.clone();
        bad[n - 2] = width;
        assert!(!d.decode_runs(&bad, n as i64, false));
    }
    let mut no_terminal = base[..n - 2].to_vec();
    no_terminal.push(10.);
    assert!(!d.decode_runs(&no_terminal, no_terminal.len() as i64, false));
    let mut ambiguous = c93(&[0], None, None);
    let a = widths93(0);
    let b = widths93(9);
    for i in 0..6 {
        ambiguous[7 + i] = (a[i] + b[i]) / 2.;
    }
    assert!(!d.decode_runs(&ambiguous, ambiguous.len() as i64, false));
    let mut distorted = base.clone();
    distorted[7] += 2.;
    assert!(!d.decode_runs(&distorted, n as i64, false));
    let mut abrupt = base.clone();
    for r in &mut abrupt[7..13] {
        *r *= 1.8;
    }
    assert!(!d.decode_runs(&abrupt, n as i64, false));
    let mut ink_jump = base.clone();
    for i in 7..13 {
        ink_jump[i] += if i % 2 == 1 { 0.7 } else { -0.7 };
    }
    assert!(!d.decode_runs(&ink_jump, n as i64, false));
    for scale in [0.6, 1., 3.5, 1e100] {
        let mut runs = base.clone();
        for r in &mut runs {
            *r *= scale;
        }
        for i in 1..runs.len() - 1 {
            runs[i] +=
                scale * ((if i % 2 == 1 { 0.30 } else { -0.30 }) + [-0.02, 0.01, 0.01][i % 3]);
        }
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, "ABC");
    }
}

#[test]
/// Exercise itf digits gtin aliases and capacity using independent constructed evidence; assertions cover acceptance and retained result state.
fn itf_digits_gtin_aliases_and_capacity() {
    let mut d = ITFDecoder::new();
    for left in b'0'..=b'9' {
        for right in b'0'..=b'9' {
            let text = String::from_utf8(vec![left, right]).unwrap();
            let runs = itf(&text, 1., 3., &[], 3.);
            assert!(d.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!(d.text, text);
        }
    }
    for text in [
        "00".into(),
        "000012".into(),
        format!("{}00123456", "0123456789".repeat(12)),
        "0".repeat(128),
        "000000000000".into(),
        "0000000000000000".into(),
        "00110011".into(),
    ] {
        let runs = itf(&text, 1., 3., &[], 3.);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, text);
        assert_eq!(d.symbology, "ITF");
    }
    for (text, kind) in [
        ("10012345000017", "ITF_14"),
        ("12345678901231", "ITF_14"),
        ("00000000000000", "ITF_14"),
        ("10012345000018", "ITF"),
        ("00000000000001", "ITF"),
        ("01234567890123", "ITF"),
    ] {
        let runs = itf(text, 1., 3., &[], 3.);
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, text);
        assert_eq!(d.symbology, kind);
    }
    let runs = itf(&"0".repeat(130), 1., 3., &[], 3.);
    assert!(!d.decode_runs(&runs, runs.len() as i64, false));
}
#[test]
/// Exercise itf models guards and interleaving using independent constructed evidence; assertions cover acceptance and retained result state.
fn itf_models_guards_and_interleaving() {
    let mut d = ITFDecoder::new();
    for scale in [0.25, 1., 4.25] {
        for ratio in [2., 2.5, 3.] {
            let runs = itf("0123456789", scale, ratio, &[], ratio);
            assert!(d.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!(d.text, "0123456789");
        }
    }
    for ink in [-0.3, 0.3] {
        let mut runs = itf("0123456789", 1., 2.5, &[], 2.5);
        for i in 1..runs.len() - 1 {
            runs[i] += (if i % 2 == 1 { ink } else { -ink }) + [-0.025, 0.015, 0.01][i % 3];
        }
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, "0123456789");
    }
    for runs in [
        itf("0123456789", 1., 3., &[1., 1.04, 1.08, 1.12, 1.16], 3.),
        itf("00", 1., 2., &[], 3.),
        itf("00", 1., 3., &[], 2.),
    ] {
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
    }
    let base = itf("00", 1., 3., &[], 3.);
    let n = base.len();
    for index in 1..5 {
        let mut bad = base.clone();
        bad[index] = 3.;
        assert!(!d.decode_runs(&bad, n as i64, false));
    }
    for stop in [[1., 1., 1.], [3., 3., 1.], [3., 1., 3.], [5., 1., 1.]] {
        let mut bad = base.clone();
        bad[n - 4..n - 1].copy_from_slice(&stop);
        assert!(!d.decode_runs(&bad, n as i64, false));
    }
    for text in ["00", "001100"] {
        let runs = itf(text, 1., 3., &[], 3.);
        for cut in [1, 2, 3, 4] {
            assert!(!d.decode_runs(&runs[..runs.len() - cut], (runs.len() - cut) as i64, false));
        }
    }
    let mut missing = base.clone();
    missing.drain(5..10);
    let mut odd = base[..n - 4].to_vec();
    odd.extend([1., 1., 3., 3., 1.]);
    odd.extend_from_slice(&base[n - 4..]);
    let mut element = itf("0000", 1., 3., &[], 3.);
    element.remove(8);
    let mut noninterleaved = base.clone();
    noninterleaved[5..15].copy_from_slice(&[3., 1., 1., 1., 3., 1., 3., 1., 1., 3.]);
    for bad in [missing, odd, element, noninterleaved] {
        assert!(!d.decode_runs(&bad, bad.len() as i64, false));
    }
    for bars in [
        [1.; 5],
        [3., 1., 1., 1., 1.],
        [3., 3., 3., 1., 1.],
        [3.; 5],
        [2., 2., 1., 1., 3.],
    ] {
        let mut bad = base.clone();
        for i in 0..5 {
            bad[5 + 2 * i] = bars[i];
        }
        assert!(!d.decode_runs(&bad, n as i64, false));
    }
    for bad in [
        itf("00", 1., 1.3, &[], 1.3),
        itf("00", 1., 4.5, &[], 4.5),
        itf("0000", 1., 3., &[1., 1.8], 3.),
        itf("000000", 1., 3., &[1., 1.4, 2.1], 3.),
    ] {
        assert!(!d.decode_runs(&bad, bad.len() as i64, false));
    }
}
/// Construct an ITF enclosing-body fixture with configurable physical scale and quiet.
fn enclosing(scale: f64, quiet: f64) -> Vec<f64> {
    let mut runs = vec![
        quiet, 1., 1., 1., 1., 3., 1., 3., 3., 1., 3., 1., 1., 1., 1., 3., 1., 1., 3., 1., 1., 1.,
        1., 3., 3., 3., 1., 1., quiet,
    ];
    runs[1] += 0.1;
    runs[3] -= 0.1;
    for r in &mut runs {
        *r *= scale;
    }
    runs
}
#[test]
/// Exercise itf enclosing evidence and candidate order using independent constructed evidence; assertions cover acceptance and retained result state.
fn itf_enclosing_evidence_and_candidate_order() {
    let mut d = ITFDecoder::new();
    for scale in [0.25, 1., 4.25] {
        for quiet in [2.5, 10.] {
            let full = enclosing(scale, quiet);
            let detached = &full[10..];
            assert!(d.decode_runs(detached, detached.len() as i64, false));
            assert_eq!(d.text, "12");
            assert_eq!(d.error, 0.);
            for first_black in [false, true] {
                let mut runs = if first_black { vec![scale] } else { vec![] };
                runs.extend_from_slice(&full);
                assert!(d.decode_runs(&runs, runs.len() as i64, first_black));
                assert_eq!(d.text, "3612");
                assert_eq!(d.start_run, 1 + i64::from(first_black));
                assert!(d.error > 0.);
                let second = itf("12", scale, 3., &[], 3.);
                let mut separate = full[..full.len() - 1].to_vec();
                separate.push(quiet * scale);
                separate.extend_from_slice(&second[1..]);
                let mut runs = if first_black { vec![scale] } else { vec![] };
                runs.extend(separate);
                assert!(d.decode_runs(&runs, runs.len() as i64, first_black));
                assert_eq!(d.text, "12");
                assert_eq!(d.start_run, full.len() as i64 + i64::from(first_black));
            }
            let mut cropped = detached.to_vec();
            cropped[0] = 2.5 * scale;
            assert!(d.decode_runs(&cropped, cropped.len() as i64, false));
            cropped[0] = 2.49 * scale;
            assert!(!d.decode_runs(&cropped, cropped.len() as i64, false));
        }
    }
    let mut first = itf("00", 1., 3., &[], 3.);
    let second = itf("98", 1., 3., &[], 3.);
    let tied = join(&first, &second);
    assert!(d.decode_runs(&tied, tied.len() as i64, false));
    assert_eq!((d.text.as_str(), d.start_run), ("00", 1));
    first[1] += 0.15;
    let better = join(&first, &second);
    assert!(d.decode_runs(&better, better.len() as i64, false));
    assert_eq!(d.text, "98");
    assert_eq!(d.start_run, first.len() as i64);
    let mut first = itf("00", 1., 3., &[], 3.);
    first[1] += 0.025;
    first[3] -= 0.025;
    let later = enclosing(1., 10.);
    let mut runs = first[..first.len() - 1].to_vec();
    runs.push(10.);
    runs.extend_from_slice(&later[1..]);
    assert!(d.decode_runs(&runs, runs.len() as i64, false));
    assert_eq!(
        (d.text.as_str(), d.start_run, d.end_run),
        ("00", 1, first.len() as i64 - 2)
    );
}

// EAN literals are the independent ISO bit strings in tests/fixtures.py.
const L: [&str; 10] = [
    "0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011",
    "0110111", "0001011",
];
const G: [&str; 10] = [
    "0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001",
    "0001001", "0010111",
];
const R: [&str; 10] = [
    "1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100",
    "1001000", "1110100",
];
const PARITY: [u8; 10] = [0x00, 0x0b, 0x0d, 0x0e, 0x13, 0x19, 0x1c, 0x15, 0x16, 0x1a];
/// Build independent EAN13 bits, optionally forcing all-G left parity for rejection.
fn ean_bits(text: &str, all_g: bool) -> String {
    let digits: Vec<_> = text.bytes().map(|b| (b - b'0') as usize).collect();
    let mut bits = String::from("101");
    let parity = PARITY[digits[0]];
    for i in 0..6 {
        bits.push_str(if all_g || parity & (1 << (5 - i)) != 0 {
            G[digits[i + 1]]
        } else {
            L[digits[i + 1]]
        });
    }
    bits.push_str("01010");
    for &digit in &digits[7..] {
        bits.push_str(R[digit]);
    }
    bits.push_str("101");
    bits
}
/// Convert literal binary bars/spaces into run widths with outer quiet evidence.
fn bit_runs(bits: &str) -> Vec<f64> {
    let mut runs = vec![10.];
    let mut previous = b'0';
    for b in bits.bytes() {
        if b != previous {
            runs.push(1.);
        } else {
            *runs.last_mut().unwrap() += 1.;
        }
        previous = b;
    }
    if previous == b'0' {
        *runs.last_mut().unwrap() += 10.;
    } else {
        runs.push(10.);
    }
    runs
}
#[test]
/// Exercise ean independent parity checksum guards and upc alias using independent constructed evidence; assertions cover acceptance and retained result state.
fn ean_independent_parity_checksum_guards_and_upc_alias() {
    let mut d = EANDecoder::new();
    for (text, expected, kind) in [
        ("4006381333931", "4006381333931", "EAN_13"),
        ("0036000291452", "036000291452", "UPC_A"),
        ("5901234123457", "5901234123457", "EAN_13"),
    ] {
        let runs = bit_runs(&ean_bits(text, false));
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, expected);
        assert_eq!(d.symbology, kind);
        assert_eq!((d.start_run, d.end_run), (1, runs.len() as i64 - 2));
        let retained = d.text.clone();
        let mut bad = runs.clone();
        bad[8] = f64::NAN;
        assert!(!d.decode_runs(&bad, bad.len() as i64, false));
        assert_eq!((d.text.as_str(), d.start_run, d.end_run), ("", -1, -1));
        assert!(d.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(d.text, retained);
    }
    for (text, all_g) in [
        ("4006381333932", false),
        ("0036000291452", true),
        ("6408430336662", false),
    ] {
        let runs = bit_runs(&ean_bits(text, all_g));
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    let bits = ean_bits("4006381333931", false);
    for (start, end) in [(0, 3), (45, 50), (92, 95)] {
        let mut bad = bits.clone();
        bad.replace_range(start..end, &"0".repeat(end - start));
        let runs = bit_runs(&bad);
        assert!(!d.decode_runs(&runs, runs.len() as i64, false));
    }
    // The source-clipped EAN prefix must not manufacture UPC-E terminal quiet.
    let bits = ean_bits("9315991022001", false);
    let mut runs = bit_runs(&bits[..51]);
    runs.pop();
    assert!(!d.decode_runs(&runs, runs.len() as i64, false));
}

#[test]
/// Exercise independent hand interleaved truth using independent constructed evidence; assertions cover acceptance and retained result state.
fn independent_hand_interleaved_truth() {
    let a128 = vec![
        10., 2., 1., 1., 2., 1., 4., 1., 1., 1., 3., 2., 3., 1., 3., 1., 1., 2., 3., 2., 3., 3.,
        1., 1., 1., 2., 10.,
    ];
    assert_eq!(c128(104, &[33], None), a128);
    let mut d = Code128Decoder::new();
    assert!(d.decode_runs(&a128, a128.len() as i64, false));
    assert_eq!(d.text, "A");
    let a39 = vec![
        10., 1., 3., 1., 1., 3., 1., 3., 1., 1., 1., 3., 1., 1., 1., 1., 3., 1., 1., 3., 1., 1.,
        3., 1., 1., 3., 1., 3., 1., 1., 10.,
    ];
    assert_eq!(c39("A", 1., 3., 10., 1.), a39);
    let mut d = Code39Decoder::new();
    assert!(d.decode_runs(&a39, a39.len() as i64, false));
    assert_eq!(d.text, "A");
    let a93 = vec![
        10., 1., 1., 1., 1., 4., 1., 2., 1., 1., 1., 1., 3., 2., 1., 1., 1., 1., 3., 2., 2., 1.,
        1., 2., 1., 1., 1., 1., 1., 4., 1., 1., 10.,
    ];
    assert_eq!(c93(&[10], None, None), a93);
    let mut d = Code93Decoder::new();
    assert!(d.decode_runs(&a93, a93.len() as i64, false));
    assert_eq!(d.text, "A");
    let a_itf = vec![
        10., 1., 1., 1., 1., 3., 1., 1., 3., 1., 1., 1., 1., 3., 3., 3., 1., 1., 10.,
    ];
    assert_eq!(itf("12", 1., 3., &[], 3.), a_itf);
    let mut d = ITFDecoder::new();
    assert!(d.decode_runs(&a_itf, a_itf.len() as i64, false));
    assert_eq!(d.text, "12");
}

#[test]
/// Exercise code39 full alphabet near model limits reuses owner using independent constructed evidence; assertions cover acceptance and retained result state.
fn code39_full_alphabet_near_model_limits_reuses_owner() {
    let mut d = Code39Decoder::new();
    for scale in [1e-200, 1., 1e200] {
        for ratio in [1.8001, 2.7, 3.1999] {
            for ink in [-0.449, 0.449] {
                let mut runs = c39(BASIC, scale, ratio, 10., 1.);
                for i in 1..runs.len() - 1 {
                    runs[i] += scale * if i % 2 == 1 { ink } else { -ink };
                }
                let original = runs.clone();
                assert!(d.decode_runs(&runs, runs.len() as i64, false));
                assert_eq!(d.text, BASIC);
                assert_eq!((d.start_run, d.end_run), (1, runs.len() as i64 - 2));
                assert_eq!(runs, original);
                let mut ambiguous = c39("A", scale, 2., 10., 1.);
                for (i, value) in [1.5, 1., 1.5, 1., 1., 2., 1., 1., 2.].iter().enumerate() {
                    ambiguous[11 + i] = scale * value;
                }
                assert!(!d.decode_runs(&ambiguous, ambiguous.len() as i64, false));
                assert_eq!((d.text.as_str(), d.start_run, d.end_run), ("", -1, -1));
            }
        }
    }
}

#[test]
/// Exercise counted capacity and long to short ownership using independent constructed evidence; assertions cover acceptance and retained result state.
fn counted_capacity_and_long_to_short_ownership() {
    let oversized = vec![1.; 802];
    let mut c39_owner = Code39Decoder::new();
    let mut c93_owner = Code93Decoder::new();
    let mut itf_owner = ITFDecoder::new();
    assert!(!c39_owner.decode_runs(&oversized, 802, false));
    assert!(!c93_owner.decode_runs(&oversized, 802, false));
    assert!(!itf_owner.decode_runs(&oversized, 802, false));
    for (text, expected_kind) in [
        ("0".repeat(128), "ITF"),
        ("10012345000017".into(), "ITF_14"),
        ("12".into(), "ITF"),
    ] {
        let runs = itf(&text, 1., 3., &[], 3.);
        assert!(itf_owner.decode_runs(&runs, runs.len() as i64, false));
        let retained = itf_owner.text.clone();
        assert_eq!(retained, text);
        assert_eq!(itf_owner.symbology, expected_kind);
        let short = itf("00", 1., 3., &[], 3.);
        assert!(itf_owner.decode_runs(&short, short.len() as i64, false));
        assert_eq!(itf_owner.text, "00");
        assert_eq!(retained, text);
    }
    for words in [vec![10; 120], [46, 10].repeat(60), vec![10, 11]] {
        let runs = c93(&words, None, None);
        assert!(c93_owner.decode_runs(&runs, runs.len() as i64, false));
        let retained = c93_owner.text.clone();
        let short = c93(&[10], None, None);
        assert!(c93_owner.decode_runs(&short, short.len() as i64, false));
        assert_eq!(c93_owner.text, "A");
        assert_eq!(
            retained.len(),
            if words.len() == 120 && words[0] == 46 {
                60
            } else {
                words.len()
            }
        );
    }
}

#[test]
/// Exercise retail requested canonical subtypes do not compete as aliases using independent constructed evidence; assertions cover acceptance and retained result state.
fn retail_requested_canonical_subtypes_do_not_compete_as_aliases() {
    use crate::options::{EanUpcSubtype, EanUpcSubtypeSet};
    let ean = bit_runs(&ean_bits("4006381333931", false));
    let upca = bit_runs(&ean_bits("0036000291452", false));
    let mut decoder = EANDecoder::new();
    for (requested, enabled, disabled, kind) in [
        (EanUpcSubtype::Ean13, &ean, &upca, "EAN_13"),
        (EanUpcSubtype::UpcA, &upca, &ean, "UPC_A"),
    ] {
        decoder.set_subtypes(EanUpcSubtypeSet::EMPTY.with(requested));
        assert!(!decoder.decode_runs(disabled, disabled.len() as i64, false));
        assert!(decoder.decode_runs(enabled, enabled.len() as i64, false));
        assert_eq!(decoder.symbology, kind);
        let retained = decoder.text.clone();
        // A disabled earlier, equally exact body must not become the winner.
        let both = join(disabled, enabled);
        assert!(decoder.decode_runs(&both, both.len() as i64, false));
        assert_eq!(decoder.text, retained);
        assert_eq!(decoder.start_run, disabled.len() as i64);
    }
}

#[test]
/// Exercise itf requested subtype keeps enclosing evidence and source reruns using independent constructed evidence; assertions cover acceptance and retained result state.
fn itf_requested_subtype_keeps_enclosing_evidence_and_source_reruns() {
    use crate::options::{ItfOptions, ItfSubtype, ItfSubtypeSet};
    let valid = itf("10012345000017", 1., 3., &[], 3.);
    let invalid = itf("10012345000018", 1., 3., &[], 3.);
    let short = itf("12", 1., 3., &[], 3.);
    let mut decoder = ITFDecoder::new();
    for (requested, enabled, disabled, kind) in [
        (ItfSubtype::Standard, &invalid, &valid, "ITF"),
        (ItfSubtype::Itf14, &valid, &invalid, "ITF_14"),
    ] {
        decoder.set_options(ItfOptions::new(ItfSubtypeSet::EMPTY.with(requested), None, None).unwrap());
        assert!(!decoder.decode_runs(disabled, disabled.len() as i64, false));
        assert_eq!(decoder.rejected.as_slice(), &[(1, (disabled.len() - 2) as u16)]);
        assert!(decoder.decode_runs(enabled, enabled.len() as i64, false));
        assert_eq!(decoder.symbology, kind);
        let both = join(disabled, enabled);
        assert!(decoder.decode_source_runs(&both, both.len() as i64, false, false, false, f64::INFINITY));
        assert_eq!(decoder.symbology, kind);
        assert_eq!(decoder.start_run, disabled.len() as i64);
    }
    decoder.set_options(ItfOptions::new(ItfSubtypeSet::EMPTY.with(ItfSubtype::Itf14), None, None).unwrap());
    let mut enclosing = itf("3612", 1., 3., &[], 3.);
    enclosing[1] += 0.1;
    enclosing[3] -= 0.1;
    assert!(!decoder.decode_runs(&enclosing, enclosing.len() as i64, false));
    assert!(!decoder.decode_runs(&short, short.len() as i64, false));
    assert!(decoder.decode_source_runs(&valid, valid.len() as i64, false, false, false, f64::INFINITY));
    assert_eq!(decoder.text, "10012345000017");
}

#[cfg(not(target_arch = "wasm32"))]
#[test]
/// Exercise gray ean only refreshes prefix independent cache after upca and expiry using independent constructed evidence; assertions cover acceptance and retained result state.
fn gray_ean_only_refreshes_prefix_independent_cache_after_upca_and_expiry() {
    use crate::algorithm::{DecodeNumerics, GrayProfileKernel, RecordPool};
    use crate::options::{EanUpcSubtype, EanUpcSubtypeSet, Symbology, SymbologySet};
    /// Expand independent bits into a direct gray profile with physical acquisition margins.
    fn profile(bits: &str) -> Vec<f64> {
        // Direct gray profiles must place the start guard inside acquisition's
        // physical window: 120/999, not the old 80/919 below its lower edge.
        let mut output = vec![245.; 120];
        for bit in bits.bytes() {
            output.extend(std::iter::repeat_n(if bit == b'1' { 15. } else { 245. }, 8));
        }
        output.extend([245.; 120]);
        output
    }
    let mut records = RecordPool::new();
    let mut numerics = DecodeNumerics::new(&mut records);
    let owner = crate::execution::ExecutionOwner::new(1);
    owner.bind_numerics(&mut numerics);
    let mut gray = GrayProfileKernel::new();
    let upca = profile(&ean_bits("0036000291452", false));
    let ean = profile(&ean_bits("4006381333931", false));
    owner.with_call(|| {
        numerics.set_symbologies(SymbologySet::EMPTY.with(Symbology::EanUpc),
            EanUpcSubtypeSet::EMPTY.with(EanUpcSubtype::UpcA), crate::ItfOptions::default());
        assert!(gray.decode(&mut numerics, &upca, upca.len() as i64,
            f64::INFINITY, false, f64::INFINITY, true));
        assert_eq!((gray.text.as_str(), gray.symbology.as_str()), ("036000291452", "UPC_A"));
        assert!(gray.start.is_finite() && gray.end > gray.start);
        let retained_upca = gray.text.clone();
        // Poison all cached digit preparations. EAN-only starts at prefix one,
        // so using prefix zero as initialization would read these stale values.
        gray.indices.fill(9);
        gray.right_minima.fill(f32::INFINITY);
        gray.left_minima.fill(f32::INFINITY);
        numerics.set_symbologies(SymbologySet::EMPTY.with(Symbology::EanUpc),
            EanUpcSubtypeSet::EMPTY.with(EanUpcSubtype::Ean13), crate::ItfOptions::default());
        assert!(!gray.decode(&mut numerics, &ean, ean.len() as i64, 0., true, 0., true));
        assert!(gray.text.is_empty() && gray.symbology.is_empty());
        assert!(gray.decode(&mut numerics, &ean, ean.len() as i64,
            f64::INFINITY, true, f64::INFINITY, true));
        assert_eq!((gray.text.as_str(), gray.symbology.as_str()), ("4006381333931", "EAN_13"));
        assert!(!gray.decode(&mut numerics, &upca, upca.len() as i64,
            f64::INFINITY, true, f64::INFINITY, true));
        assert!(gray.text.is_empty() && gray.symbology.is_empty());
        assert_eq!(retained_upca, "036000291452");
        // Disabled gray work must not touch even malformed profile samples.
        numerics.set_symbologies(SymbologySet::EMPTY.with(Symbology::Code128),
            EanUpcSubtypeSet::ALL, crate::ItfOptions::default());
        gray.sorted_profile[0] = 123.;
        assert!(!gray.decode(&mut numerics, &[f64::NAN; 512], 512,
            f64::INFINITY, true, f64::INFINITY, true));
        assert_eq!(gray.sorted_profile[0], 123.);
    });
    numerics.close(&records);
}

/// Construct the independent eight-digit retail guard/data bit control.
fn ean8_bits() -> String {
    let mut bits = String::from("101");
    for digit in [9, 6, 3, 8] { bits.push_str(L[digit]); }
    bits.push_str("01010");
    for digit in [5, 0, 7, 4] { bits.push_str(R[digit]); }
    bits.push_str("101");
    bits
}

/// Construct independent UPC-E bits with valid number-system/check parity and expanded checksum.
fn upce_bits() -> String {
    // Independent writer _encoding.py: NS0/check7 is 0x2A, hence GLGLGL.
    // 421000 expands to UPC-A data 04200000100: weighted sum 13, check 7.
    ["101", G[4], L[2], G[1], L[0], G[0], L[0], "010101"].concat()
}

#[test]
/// Exercise short retail subtypes require their own enabled guards using independent constructed evidence; assertions cover acceptance and retained result state.
fn short_retail_subtypes_require_their_own_enabled_guards() {
    use crate::options::{EanUpcSubtype, EanUpcSubtypeSet};
    let mut decoder = EANDecoder::new();
    for (requested, bits, text) in [
        (EanUpcSubtype::Ean8, ean8_bits(), "96385074"),
        (EanUpcSubtype::UpcE, upce_bits(), "04210007"),
    ] {
        let runs = bit_runs(&bits);
        decoder.set_subtypes(EanUpcSubtypeSet::EMPTY.with(requested));
        assert!(decoder.decode_runs(&runs, runs.len() as i64, false), "{}", requested.as_str());
        assert_eq!(decoder.text, text);
        assert_eq!(decoder.symbology, requested.as_str());
        decoder.set_subtypes(EanUpcSubtypeSet::EMPTY.with(EanUpcSubtype::Ean13));
        assert!(!decoder.decode_runs(&runs, runs.len() as i64, false));
        assert!(decoder.text.is_empty() && decoder.symbology.is_empty());
        decoder.set_subtypes(EanUpcSubtypeSet::EMPTY.with(requested));
        let mut missing_guard = bits.clone();
        missing_guard.replace_range(bits.len() - 3.., "000");
        let damaged = bit_runs(&missing_guard);
        assert!(!decoder.decode_runs(&damaged, damaged.len() as i64, false));
        assert!(decoder.text.is_empty() && decoder.symbology.is_empty());
        assert!(decoder.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!((decoder.text.as_str(), decoder.symbology.as_str()), (text, requested.as_str()));
    }
    // The old fixture had valid check-five parity GLLGGL but an invalid
    // expanded checksum. It must stay rejected, not authorize a reader change.
    let invalid = bit_runs(&["101", G[4], L[2], L[1], G[0], G[0], L[0], "010101"].concat());
    decoder.set_subtypes(EanUpcSubtypeSet::EMPTY.with(EanUpcSubtype::UpcE));
    assert!(!decoder.decode_runs(&invalid, invalid.len() as i64, false));
    assert!(decoder.text.is_empty() && decoder.symbology.is_empty());
}

#[cfg(not(target_arch = "wasm32"))]
#[test]
/// Exercise upce only gray acquires guards without standard retail prepass using independent constructed evidence; assertions cover acceptance and retained result state.
fn upce_only_gray_acquires_guards_without_standard_retail_prepass() {
    use crate::algorithm::{DecodeNumerics, GrayProfileKernel, RecordPool};
    use crate::options::{EanUpcSubtype, EanUpcSubtypeSet, Symbology, SymbologySet};
    let mut records = RecordPool::new();
    let mut numerics = DecodeNumerics::new(&mut records);
    let owner = crate::execution::ExecutionOwner::new(1);
    owner.bind_numerics(&mut numerics);
    numerics.set_symbologies(SymbologySet::EMPTY.with(Symbology::EanUpc),
        EanUpcSubtypeSet::EMPTY.with(EanUpcSubtype::UpcE), crate::ItfOptions::default());
    let mut gray = GrayProfileKernel::new();
    let mut profile = vec![245.; 80];
    for bit in upce_bits().bytes() {
        profile.extend(std::iter::repeat_n(if bit == b'1' { 15. } else { 245. }, 8));
    }
    profile.extend([245.; 80]);
    let count = profile.len() as i64;
    owner.with_call(|| {
        // The skipped standard path must not acquire guards or correlations.
        assert!(!gray.decode(&mut numerics, &profile, count, f64::INFINITY,
            false, f64::INFINITY, true));
        assert!(gray.outer_guard_counts.iter().all(|&count| count == -1));
        assert!(gray.decode_upce(&mut numerics, &mut profile, count,
            f64::INFINITY, f64::INFINITY, true));
        assert_eq!((gray.text.as_str(), gray.symbology.as_str()), ("04210007", "UPC_E"));
        assert!(!gray.winner_reverse);
        assert!(gray.start.is_finite() && gray.end > gray.start && gray.end < count as f64);
        let retained = gray.text.clone();
        let original = profile.clone();
        assert!(!gray.decode_upce(&mut numerics, &mut profile, count, 0., 0., true));
        assert!(gray.text.is_empty() && gray.symbology.is_empty());
        // Remove the terminal guard in source samples; a payload-shaped body
        // alone must not satisfy the independently acquired UPC-E guards.
        profile[80 + 45 * 8..80 + 51 * 8].fill(245.);
        assert!(!gray.decode_upce(&mut numerics, &mut profile, count,
            f64::INFINITY, f64::INFINITY, true));
        assert!(gray.text.is_empty() && gray.symbology.is_empty());
        profile.copy_from_slice(&original);
        assert!(gray.decode_upce(&mut numerics, &mut profile, count,
            f64::INFINITY, f64::INFINITY, true));
        assert_eq!((gray.text.as_str(), gray.symbology.as_str()), ("04210007", "UPC_E"));
        assert_eq!(profile, original);
        profile.reverse();
        let reversed = profile.clone();
        assert!(gray.decode_upce(&mut numerics, &mut profile, count,
            f64::INFINITY, f64::INFINITY, true));
        assert_eq!((gray.text.as_str(), gray.symbology.as_str()), ("04210007", "UPC_E"));
        assert!(gray.winner_reverse);
        assert_eq!(profile, reversed);
        assert_eq!(retained, "04210007");
    });
    numerics.close(&records);
}
