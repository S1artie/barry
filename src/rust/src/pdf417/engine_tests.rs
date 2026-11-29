// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! Permanent independent writer/spec vectors. No reader-generated parity or self-roundtrip oracle.
//! Exercises field arithmetic, bounded correction and compaction independently
//! of pixel search. Immutable writer words and generator polynomials provide
//! external parity evidence; deliberate damage tests both known erasures and
//! unknown errors without making this decoder its own encoding oracle.
use super::algebra::{add, inverse, mul, sub, CorrectionError, CorrectionScratch, POWERS};
use super::decoder::{compact, layout_data_count, EciControl};
use super::*;
use crate::{Pdf417Subtype, Pdf417SubtypeSet, Pdf417Variant};

/// Build layout evidence without involving source geometry or pixel sampling.
fn candidate(
    variant: Pdf417Variant,
    rows: u16,
    columns: u16,
    level: Option<u8>,
    parity: u16,
) -> Pdf417Candidate {
    let micro_layout = if variant == Pdf417Variant::Micro {
        tables::MICRO_LAYOUTS
            .iter()
            .position(|m| m.rows == rows && m.columns == columns)
            .map(|v| v as u8)
    } else {
        None
    };
    Pdf417Candidate {
        corners: [0., 0., 100., 0., 100., 100., 0., 100.],
        sampling_corners: [0., 0., 100., 0., 100., 100., 0., 100.],
        variant,
        rows,
        columns,
        error_correction_level: level,
        error_correction_codewords: parity,
        micro_layout,
        inverted: false,
        fit_error: 0.,
    }
}
/// Immutable external codewords paired with exact bytes and optional ECI evidence.
struct WriterVector {
    candidate: Pdf417Candidate,
    words: &'static [u16],
    payload: &'static [u8],
    eci: Option<u32>,
}
/// Return independent Full/Compact/Micro controls, including maximum parity.
fn writer_vectors() -> Vec<WriterVector> {
    vec![
        WriterVector {
            candidate: candidate(Pdf417Variant::Full, 6, 2, Some(2), 8),
            words: &[4, 1, 63, 900, 396, 312, 767, 221, 723, 397, 724, 504],
            payload: &[65, 66, 67, 68],
            eci: None,
        },
        WriterVector {
            candidate: candidate(Pdf417Variant::Compact, 6, 2, Some(2), 8),
            words: &[4, 1, 63, 900, 396, 312, 767, 221, 723, 397, 724, 504],
            payload: &[65, 66, 67, 68],
            eci: None,
        },
        WriterVector {
            candidate: candidate(Pdf417Variant::Micro, 14, 1, None, 7),
            words: &[
                901, 128, 129, 130, 131, 900, 900, 788, 142, 678, 56, 29, 336, 862,
            ],
            payload: &[128, 129, 130, 131],
            eci: None,
        },
        WriterVector {
            candidate: candidate(Pdf417Variant::Micro, 11, 2, None, 9),
            words: &[
                900, 1, 63, 125, 902, 13, 798, 85, 289, 900, 900, 900, 900, 177, 608, 407, 532,
                525, 657, 512, 203, 127,
            ],
            payload: &[
                65, 66, 67, 68, 69, 70, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57,
            ],
            eci: None,
        },
        WriterVector {
            candidate: candidate(Pdf417Variant::Full, 7, 3, Some(2), 8),
            words: &[
                13, 902, 286, 749, 310, 876, 408, 376, 328, 616, 320, 285, 289, 556, 625, 870, 709,
                213, 41, 917, 92,
            ],
            payload: &[
                48, 48, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 48, 49, 50, 51, 52, 53, 54, 55, 56,
                57, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57,
            ],
            eci: None,
        },
        WriterVector {
            candidate: candidate(Pdf417Variant::Micro, 8, 3, None, 14),
            words: &[
                927, 26, 901, 119, 661, 576, 235, 307, 101, 900, 172, 408, 324, 576, 229, 882, 825,
                45, 16, 199, 231, 55, 144, 577,
            ],
            payload: &[71, 114, 195, 188, 195, 159, 101],
            eci: Some(26),
        },
        WriterVector {
            candidate: candidate(Pdf417Variant::Full, 26, 20, Some(8), 512),
            words: &[
                8, 1, 63, 900, 900, 900, 900, 900, 162, 727, 595, 232, 303, 30, 860, 732, 540, 561,
                572, 197, 755, 373, 369, 661, 379, 718, 45, 864, 636, 85, 893, 519, 614, 95, 771,
                451, 35, 757, 146, 501, 463, 205, 198, 710, 8, 640, 391, 241, 195, 252, 167, 138,
                515, 748, 55, 77, 739, 710, 692, 698, 452, 481, 870, 521, 615, 741, 182, 410, 430,
                538, 371, 911, 272, 191, 121, 923, 286, 427, 426, 467, 275, 310, 179, 412, 881,
                905, 291, 515, 126, 579, 634, 688, 377, 697, 79, 114, 827, 834, 207, 162, 243, 458,
                453, 770, 254, 615, 180, 616, 448, 504, 172, 30, 488, 209, 375, 298, 281, 255, 797,
                658, 95, 292, 572, 358, 196, 208, 53, 753, 795, 173, 630, 308, 395, 922, 306, 785,
                634, 66, 101, 561, 531, 106, 174, 102, 555, 346, 256, 451, 30, 764, 128, 785, 398,
                228, 5, 506, 135, 773, 839, 396, 733, 406, 354, 11, 460, 376, 77, 604, 678, 158,
                269, 681, 225, 614, 685, 343, 30, 643, 849, 403, 225, 529, 149, 34, 773, 807, 50,
                0, 165, 711, 329, 96, 540, 693, 174, 588, 113, 597, 121, 396, 549, 360, 105, 115,
                700, 651, 167, 542, 311, 641, 877, 128, 369, 6, 754, 563, 147, 250, 141, 473, 909,
                237, 676, 102, 456, 626, 866, 42, 838, 26, 494, 91, 853, 761, 419, 714, 125, 80,
                575, 236, 168, 787, 226, 434, 886, 132, 912, 451, 53, 394, 429, 195, 114, 800, 368,
                871, 696, 143, 381, 33, 728, 471, 579, 563, 920, 507, 858, 638, 217, 770, 782, 914,
                511, 289, 89, 731, 484, 733, 460, 773, 275, 265, 326, 800, 675, 128, 633, 474, 795,
                532, 777, 741, 441, 779, 752, 286, 156, 244, 792, 924, 772, 402, 148, 588, 141, 58,
                791, 317, 437, 587, 8, 645, 268, 636, 660, 925, 604, 418, 412, 344, 781, 318, 336,
                385, 418, 439, 921, 518, 120, 545, 601, 214, 504, 732, 471, 442, 13, 241, 488, 498,
                196, 377, 732, 25, 803, 877, 359, 296, 783, 55, 17, 758, 40, 80, 253, 522, 650,
                222, 914, 718, 876, 395, 366, 556, 417, 107, 261, 885, 300, 379, 524, 417, 218,
                241, 351, 696, 269, 589, 353, 274, 867, 265, 368, 867, 246, 303, 614, 862, 329,
                312, 197, 740, 907, 444, 243, 685, 638, 327, 757, 272, 12, 506, 585, 859, 404, 657,
                88, 77, 529, 653, 499, 209, 775, 840, 823, 251, 859, 352, 191, 528, 413, 166, 266,
                730, 595, 154, 720, 835, 237, 721, 664, 126, 288, 389, 38, 791, 37, 311, 490, 285,
                261, 210, 676, 678, 617, 661, 789, 252, 578, 546, 77, 338, 421, 674, 856, 185, 856,
                32, 792, 827, 311, 33, 464, 887, 702, 582, 109, 507, 471, 658, 424, 162, 251, 350,
                852, 588, 678, 798, 116, 794, 307, 785, 13, 662, 693, 528, 44, 185, 819, 590, 27,
                55, 377, 567, 416, 447, 568, 757, 78, 322, 184, 335, 500, 333, 536, 659, 206, 348,
                476, 132, 358, 556, 417, 335, 395, 922, 832, 331, 125, 760,
            ],
            payload: &[65, 66, 67, 68],
            eci: None,
        },
    ]
}

// A monic generator polynomial itself is an independently known codeword.
// Descending coefficients below transfer only immutable pdf_coefrs / pdf_Microcoeffs
// from the pinned BSD writer tables (NOTICE-PDF417); no encoder implementation is used.
const GENERATOR_WORDS: &[(usize, &[u16])] = &[
    (2, &[1, 917, 27]),
    (4, &[1, 809, 723, 568, 522]),
    (7, &[1, 437, 691, 784, 597, 537, 925, 76]),
    (8, &[1, 379, 428, 653, 646, 284, 436, 308, 237]),
    (9, &[1, 205, 441, 501, 362, 289, 257, 622, 527, 567]),
    (10, &[1, 612, 266, 691, 818, 841, 826, 244, 64, 457, 377]),
    (11, &[1, 904, 602, 327, 68, 15, 213, 825, 708, 565, 45, 462]),
    (
        12,
        &[1, 851, 69, 7, 388, 127, 347, 684, 646, 201, 757, 864, 597],
    ),
    (
        13,
        &[
            1, 692, 394, 184, 204, 678, 592, 322, 583, 606, 384, 342, 713, 764,
        ],
    ),
    (
        14,
        &[
            1, 215, 105, 833, 691, 915, 478, 354, 274, 286, 241, 187, 154, 677, 669,
        ],
    ),
    (
        15,
        &[
            1, 642, 868, 147, 575, 550, 74, 80, 5, 230, 664, 904, 109, 476, 829, 460,
        ],
    ),
    (
        16,
        &[
            1, 65, 176, 42, 295, 428, 442, 116, 295, 132, 801, 524, 599, 755, 232, 562, 274,
        ],
    ),
    (
        18,
        &[
            1, 573, 760, 756, 233, 321, 560, 202, 312, 297, 120, 739, 275, 855, 37, 624, 315, 577,
            279,
        ],
    ),
    (
        21,
        &[
            1, 568, 259, 193, 165, 347, 691, 310, 610, 624, 693, 763, 716, 422, 553, 681, 425, 129,
            534, 781, 519, 108,
        ],
    ),
    (
        26,
        &[
            1, 169, 764, 847, 131, 858, 325, 454, 441, 245, 699, 893, 446, 830, 159, 121, 269, 608,
            331, 760, 477, 93, 788, 544, 887, 284, 443,
        ],
    ),
    (
        32,
        &[
            1, 410, 63, 330, 685, 390, 231, 133, 803, 320, 571, 800, 593, 147, 263, 494, 273, 517,
            193, 284, 687, 742, 677, 742, 536, 321, 640, 586, 176, 525, 922, 575, 361,
        ],
    ),
    (
        38,
        &[
            1, 518, 117, 125, 231, 289, 554, 771, 920, 689, 95, 229, 745, 658, 284, 32, 812, 233,
            614, 595, 245, 680, 445, 684, 388, 586, 738, 159, 280, 322, 788, 721, 529, 703, 133,
            848, 438, 228, 234,
        ],
    ),
    (
        44,
        &[
            1, 285, 82, 730, 339, 436, 572, 271, 103, 758, 231, 560, 31, 213, 272, 267, 569, 773,
            3, 21, 446, 706, 413, 97, 376, 60, 714, 436, 417, 405, 632, 25, 109, 876, 470, 915,
            157, 840, 764, 64, 678, 848, 659, 36, 476,
        ],
    ),
    (
        50,
        &[
            1, 435, 718, 820, 427, 876, 920, 477, 211, 244, 71, 127, 246, 739, 10, 146, 766, 623,
            579, 26, 865, 593, 919, 233, 264, 102, 575, 96, 534, 230, 637, 155, 909, 535, 188, 303,
            205, 50, 778, 416, 411, 874, 257, 81, 63, 706, 156, 875, 576, 797, 923,
        ],
    ),
    (
        64,
        &[
            1, 543, 264, 623, 843, 381, 4, 629, 840, 771, 280, 97, 404, 83, 717, 733, 648, 502,
            488, 201, 651, 158, 605, 352, 517, 535, 225, 594, 460, 31, 519, 35, 440, 184, 283, 762,
            672, 400, 511, 376, 543, 822, 858, 609, 430, 172, 462, 476, 723, 612, 381, 877, 733,
            505, 107, 287, 610, 106, 453, 771, 862, 93, 6, 422, 539,
        ],
    ),
    (
        128,
        &[
            1, 539, 108, 4, 801, 86, 550, 315, 834, 517, 37, 865, 827, 297, 539, 330, 211, 34, 804,
            587, 814, 130, 354, 454, 845, 898, 375, 269, 600, 726, 242, 374, 157, 616, 670, 432,
            87, 614, 89, 336, 754, 602, 380, 262, 382, 378, 627, 663, 784, 898, 808, 821, 228, 48,
            507, 90, 447, 270, 95, 732, 156, 763, 297, 491, 171, 776, 646, 463, 712, 379, 40, 173,
            278, 775, 192, 287, 236, 186, 129, 219, 193, 569, 860, 606, 686, 432, 684, 96, 272,
            292, 674, 723, 594, 907, 457, 258, 516, 704, 490, 908, 292, 631, 447, 148, 246, 620,
            583, 244, 928, 208, 217, 93, 822, 415, 749, 925, 400, 444, 897, 779, 53, 379, 296, 580,
            858, 547, 864, 310, 521,
        ],
    ),
    (
        256,
        &[
            1, 10, 497, 55, 648, 558, 924, 159, 307, 543, 642, 555, 497, 95, 688, 251, 404, 173,
            481, 579, 505, 656, 41, 402, 83, 449, 872, 29, 167, 20, 189, 829, 609, 532, 910, 191,
            922, 299, 834, 54, 134, 297, 54, 213, 760, 749, 228, 383, 605, 754, 893, 791, 180, 441,
            609, 60, 620, 792, 331, 681, 32, 126, 342, 914, 73, 550, 647, 9, 319, 566, 280, 394,
            836, 238, 500, 144, 32, 795, 49, 118, 503, 528, 726, 421, 434, 773, 231, 60, 756, 755,
            697, 309, 655, 852, 261, 544, 895, 621, 732, 60, 48, 641, 805, 707, 689, 193, 455, 640,
            607, 752, 177, 384, 722, 234, 687, 673, 142, 605, 192, 601, 374, 318, 263, 71, 739,
            130, 479, 320, 628, 134, 10, 462, 188, 588, 355, 580, 802, 49, 329, 903, 655, 199, 743,
            290, 2, 90, 906, 538, 136, 585, 848, 433, 730, 830, 463, 269, 917, 255, 66, 731, 637,
            470, 289, 225, 517, 8, 51, 511, 103, 908, 399, 358, 19, 712, 803, 291, 307, 521, 849,
            376, 334, 461, 684, 812, 749, 162, 877, 274, 490, 793, 329, 70, 315, 884, 209, 549,
            284, 257, 216, 240, 325, 694, 370, 859, 353, 668, 592, 418, 439, 137, 799, 700, 801,
            913, 540, 605, 796, 204, 11, 569, 68, 89, 919, 814, 710, 757, 828, 280, 201, 280, 194,
            733, 438, 850, 375, 190, 275, 913, 311, 194, 858, 720, 138, 786, 905, 250, 708, 586,
            82, 204, 74, 857, 882, 766, 75, 894, 524,
        ],
    ),
    (
        512,
        &[
            1, 263, 303, 121, 31, 244, 389, 410, 675, 738, 282, 304, 366, 251, 863, 310, 63, 647,
            849, 223, 768, 752, 357, 655, 498, 325, 600, 726, 165, 899, 332, 164, 407, 780, 45,
            919, 141, 669, 877, 411, 646, 138, 736, 284, 596, 20, 111, 45, 717, 433, 381, 14, 134,
            175, 533, 752, 762, 321, 297, 531, 190, 464, 616, 171, 447, 656, 46, 610, 721, 486,
            316, 540, 576, 672, 640, 488, 667, 105, 534, 299, 342, 316, 669, 54, 321, 749, 242,
            424, 311, 923, 39, 5, 330, 742, 720, 357, 37, 842, 687, 379, 691, 366, 62, 353, 751,
            667, 116, 923, 183, 296, 610, 273, 375, 437, 286, 336, 535, 425, 16, 62, 187, 817, 907,
            422, 155, 308, 498, 162, 660, 791, 469, 73, 281, 922, 843, 303, 905, 815, 210, 782,
            673, 535, 699, 881, 321, 249, 548, 216, 425, 731, 590, 806, 459, 915, 647, 31, 378,
            795, 473, 309, 851, 808, 397, 665, 756, 310, 560, 87, 61, 631, 307, 224, 720, 837, 838,
            797, 242, 341, 252, 56, 513, 662, 381, 537, 141, 827, 892, 300, 207, 441, 305, 420,
            789, 905, 644, 519, 437, 922, 830, 613, 228, 492, 54, 369, 407, 66, 18, 680, 787, 45,
            184, 247, 331, 751, 695, 632, 757, 269, 346, 597, 77, 833, 424, 586, 618, 777, 35, 536,
            289, 860, 632, 841, 617, 870, 579, 410, 708, 353, 248, 310, 677, 772, 181, 365, 563,
            608, 109, 693, 343, 564, 563, 209, 158, 417, 193, 59, 624, 729, 672, 159, 713, 663,
            873, 145, 62, 559, 714, 644, 560, 521, 721, 383, 842, 408, 43, 688, 699, 777, 589, 327,
            511, 394, 594, 288, 245, 420, 472, 711, 283, 911, 578, 364, 764, 850, 475, 777, 662,
            119, 427, 43, 552, 332, 298, 124, 37, 578, 452, 591, 699, 51, 651, 463, 35, 173, 244,
            342, 167, 452, 902, 45, 669, 820, 533, 466, 684, 51, 289, 797, 856, 323, 578, 361, 248,
            95, 771, 729, 152, 543, 851, 499, 2, 521, 114, 494, 8, 94, 707, 736, 827, 836, 850,
            357, 288, 785, 358, 92, 221, 477, 164, 512, 841, 861, 65, 229, 864, 162, 575, 708, 40,
            402, 304, 168, 89, 710, 676, 207, 531, 429, 151, 237, 156, 641, 415, 381, 570, 303,
            786, 596, 328, 826, 190, 168, 384, 610, 51, 848, 768, 395, 794, 518, 240, 258, 516,
            192, 513, 390, 744, 567, 729, 899, 653, 76, 561, 536, 287, 684, 808, 142, 913, 593,
            451, 297, 20, 180, 482, 62, 99, 85, 855, 407, 681, 204, 290, 741, 658, 860, 784, 107,
            761, 472, 752, 98, 485, 800, 383, 272, 122, 289, 542, 41, 552, 916, 858, 37, 545, 632,
            290, 499, 476, 102, 644, 390, 408, 781, 539, 534, 794, 268, 640, 621, 781, 346, 249,
            666, 203, 543, 435, 520, 327, 75, 846, 781, 352, 193, 87, 88, 306, 871, 294, 643, 229,
            299, 914, 155, 920, 265, 197, 492, 350, 380, 285, 498, 118, 574, 409, 207, 428, 599,
            35, 504, 373, 77, 352,
        ],
    ),
];

/// Check the complete nonzero field cycle and external zero-syndrome controls.
#[test]
fn prime_field_arithmetic_and_independent_syndromes() {
    let mut visited = [false; 929];
    for (index, &power) in POWERS.iter().enumerate() {
        assert!(!visited[power as usize]);
        visited[power as usize] = true;
        assert_eq!(mul(power, inverse(power).unwrap()), 1);
        assert_eq!(add(power, sub(0, power)), 0);
        assert_eq!(mul(power, 3), POWERS[(index + 1) % 928]);
    }
    assert_eq!(inverse(0), None);
    assert_eq!(inverse(929), None);
    for &(parity, words) in GENERATOR_WORDS {
        for &root in &POWERS[1..=parity] {
            let mut syndrome = 0;
            for &word in words {
                syndrome = add(mul(syndrome, root), word);
            }
            assert_eq!(syndrome, 0, "independent generator parity {parity}");
        }
    }
}

/// Validate exact binary output and variant/ECI metadata against writer words.
#[test]
fn independent_writer_words_decode_exact_bytes_variants_and_eci() {
    let mut decoder = Pdf417Decoder::new();
    for vector in writer_vectors() {
        assert_eq!(
            decoder.decode_words(vector.words, &[], &vector.candidate, f64::INFINITY),
            Pdf417Status::Accepted
        );
        assert_eq!(
            &decoder.result.payload[..decoder.result.payload_len],
            vector.payload
        );
        assert_eq!(decoder.result.variant, vector.candidate.variant);
        assert_eq!(decoder.result.rows, vector.candidate.rows);
        assert_eq!(decoder.result.columns, vector.candidate.columns);
        assert_eq!(
            decoder.result.error_correction_level,
            vector.candidate.error_correction_level
        );
        assert_eq!(
            decoder.result.error_correction_codewords,
            vector.candidate.error_correction_codewords
        );
        assert_eq!(decoder.result.corrected_codewords, 0);
        assert_eq!(decoder.result.eci, vector.eci);
        if vector.payload == [128, 129, 130, 131] {
            assert!(!decoder.result.has_text);
            assert_eq!(decoder.text_len, 0);
        } else {
            assert!(decoder.result.has_text);
            assert_eq!(&decoder.text[..decoder.text_len], vector.payload);
        }
    }
}

#[test]
fn loaded_words_of_an_excluded_subtype_do_not_reach_correction() {
    let mut decoder = Pdf417Decoder::new();
    for vector in writer_vectors().into_iter().take(3) {
        let variant = vector.candidate.variant;
        let other = if variant == Pdf417Variant::Micro {
            Pdf417Subtype::Standard
        } else {
            Pdf417Subtype::MicroPdf417
        };
        decoder.set_subtypes(Pdf417SubtypeSet::EMPTY.with(other));
        // If correction ran, this deliberately erased codeword would be repaired.
        let mut words = vector.words.to_vec();
        let erased = (words[0] + 1) % 929;
        words[0] = erased;
        assert_eq!(decoder.decode_words(&words, &[0], &vector.candidate, f64::INFINITY),
            Pdf417Status::NotFound);
        assert_eq!(decoder.words[0], erased);
        assert!(!decoder.result.present);
        decoder.set_subtypes(Pdf417SubtypeSet::EMPTY.with(variant.subtype()));
        assert_eq!(decoder.decode_words(&words, &[0], &vector.candidate, f64::INFINITY),
            Pdf417Status::Accepted);
        assert_eq!(&decoder.result.payload[..decoder.result.payload_len], vector.payload);
    }
}

/// Add deterministic nonzero field errors at specified zero-based word positions.
fn damage(words: &mut [u16], positions: &[usize]) {
    for (index, &position) in positions.iter().enumerate() {
        words[position] = add(words[position], (index % 928 + 1) as u16);
    }
}

/// Exercise the correction bound with pure and mixed errors across parity sizes.
#[test]
fn every_normative_parity_corrects_errors_erasures_and_mixed_capacity() {
    let mut scratch = CorrectionScratch::new();
    for &(parity, original) in GENERATOR_WORDS {
        // Odd Micro parities exercise the floor in 2*errors+erasures <= parity.
        for erasure_count in [0, 1, parity / 2, parity] {
            let errors = (parity - erasure_count) / 2;
            let count = errors + erasure_count;
            let positions: Vec<usize> = (0..count)
                .map(|i| i * original.len() / count.max(1))
                .collect();
            let erasures: Vec<u16> = positions[..erasure_count]
                .iter()
                .map(|&v| v as u16)
                .collect();
            let mut received = original.to_vec();
            damage(&mut received, &positions);
            assert_eq!(
                scratch.correct(&mut received, &erasures, parity, f64::INFINITY),
                Ok(count as u16),
                "parity {parity}, errors {errors}, erasures {erasure_count}"
            );
            assert_eq!(received, original);
        }
        // e=parity-1 plus one unknown error violates the bound by exactly one.
        // The untouched final coefficient uniquely fixes the original dimension1 codeword.
        let mut beyond = original.to_vec();
        damage(&mut beyond, &(0..parity).collect::<Vec<usize>>());
        let erasures: Vec<u16> = (0..parity - 1).map(|v| v as u16).collect();
        assert_eq!(
            scratch.correct(&mut beyond, &erasures, parity, f64::INFINITY),
            Err(CorrectionError::Uncorrectable),
            "beyond parity {parity}"
        );
        // Known erasures need not actually differ; corrected count counts changed words.
        let mut received = original.to_vec();
        assert_eq!(
            scratch.correct(
                &mut received,
                &[0, (original.len() - 1) as u16],
                parity,
                f64::INFINITY
            ),
            Ok(0)
        );
    }
}

/// Cover highest parity and received positions at the fixed-buffer boundary.
#[test]
fn parity512_writer_and_maximum_length_positions_are_not_truncated() {
    let vector = writer_vectors().pop().unwrap();
    let mut decoder = Pdf417Decoder::new();
    for (errors, erasures) in [(256, 0), (255, 2), (128, 256), (0, 512)] {
        let mut received = vector.words.to_vec();
        let positions: Vec<usize> = (0..errors + erasures).collect();
        damage(&mut received, &positions);
        let erased: Vec<u16> = positions[..erasures].iter().map(|&v| v as u16).collect();
        assert_eq!(
            decoder.decode_words(&received, &erased, &vector.candidate, f64::INFINITY),
            Pdf417Status::Accepted
        );
        assert_eq!(
            &decoder.result.payload[..decoder.result.payload_len],
            b"ABCD"
        );
        assert_eq!(
            decoder.result.corrected_codewords,
            (errors + erasures) as u16
        );
    }
    let (_, polynomial) = GENERATOR_WORDS
        .iter()
        .find(|&&(parity, _)| parity == 512)
        .unwrap();
    let mut longest = vec![0; 928];
    longest[928 - polynomial.len()..].copy_from_slice(polynomial);
    let original = longest.clone();
    damage(&mut longest, &[0, 1, 927, 926, 463, 464]);
    let mut scratch = CorrectionScratch::new();
    assert_eq!(
        scratch.correct(&mut longest, &[0, 927], 512, f64::INFINITY),
        Ok(6)
    );
    assert_eq!(longest, original);
}

/// Invalid correction inputs and excessive damage must not publish stale results.
#[test]
fn malformed_and_over_capacity_corrections_publish_nothing() {
    let original = writer_vectors().remove(0);
    let mut decoder = Pdf417Decoder::new();
    let mut scratch = CorrectionScratch::new();
    for erasures in [
        vec![0, 0],
        vec![12],
        vec![u16::MAX],
        (0..9).collect::<Vec<u16>>(),
    ] {
        let mut words = original.words.to_vec();
        assert_eq!(
            scratch.correct(&mut words, &erasures, 8, f64::INFINITY),
            Err(CorrectionError::Invalid)
        );
    }
    for parity in [0, 12, 513] {
        let mut words = original.words.to_vec();
        assert_eq!(
            scratch.correct(&mut words, &[], parity, f64::INFINITY),
            Err(CorrectionError::Invalid)
        );
    }
    let mut invalid = original.words.to_vec();
    invalid[0] = 929;
    assert_eq!(
        scratch.correct(&mut invalid, &[], 8, f64::INFINITY),
        Err(CorrectionError::Invalid)
    );
    // S1=3^3 and S2=9^3 imply a single error at degree3, outside a length3 word.
    // x^3 mod ((x-3)(x-9)) =117*x-324, giving this independent missing-root case.
    assert_eq!(
        scratch.correct(&mut [0, 117, 605], &[], 2, f64::INFINITY),
        Err(CorrectionError::Uncorrectable)
    );
    // A valid zero-syndrome symbol still cannot bypass the PDF length descriptor.
    assert_eq!(
        decoder.decode_words(&[0; 12], &[], &original.candidate, f64::INFINITY),
        Pdf417Status::NotFound
    );
    // Nine nonzero positions declared as erasures cannot fit eight parity words.
    assert_eq!(
        decoder.decode_words(
            original.words,
            &(0..9).collect::<Vec<u16>>(),
            &original.candidate,
            f64::INFINITY
        ),
        Pdf417Status::NotFound
    );
    assert!(!decoder.result.present);
    // This specific independently known word with five independent substitutions exceeds t=4.
    let mut damaged = original.words.to_vec();
    damage(&mut damaged, &[0, 2, 4, 7, 11]);
    assert_eq!(
        decoder.decode_words(&damaged, &[], &original.candidate, f64::INFINITY),
        Pdf417Status::NotFound
    );
    assert!(!decoder.result.present);
    assert_eq!(decoder.text_len, 0);
    assert_eq!(
        decoder.decode_words(original.words, &[], &original.candidate, 0.),
        Pdf417Status::Deadline
    );
    assert_eq!(
        decoder.decode_words(original.words, &[], &original.candidate, f64::NAN),
        Pdf417Status::Deadline
    );
    assert_eq!(
        decoder.decode_words(original.words, &[], &original.candidate, f64::INFINITY),
        Pdf417Status::Accepted
    );
}

/// Reject inconsistent layout metadata before accessing bounded word storage.
#[test]
fn every_micro_layout_and_full_bounds_are_validated_before_indexing() {
    let mut decoder = Pdf417Decoder::new();
    for (index, layout) in tables::MICRO_LAYOUTS.iter().enumerate() {
        let mut c = candidate(
            Pdf417Variant::Micro,
            layout.rows,
            layout.columns,
            None,
            layout.parity,
        );
        assert_eq!(c.micro_layout, Some(index as u8));
        assert_eq!(
            layout_data_count(&c),
            Some((layout.rows * layout.columns - layout.parity) as usize)
        );
        // The zero polynomial is an independent valid codeword at every length.
        // Micro has no descriptor: its initial901 state yields counted NUL bytes.
        let zeros = vec![0; (layout.rows * layout.columns) as usize];
        let data = (layout.rows * layout.columns - layout.parity) as usize;
        assert_eq!(
            decoder.decode_words(&zeros, &[], &c, f64::INFINITY),
            Pdf417Status::Accepted
        );
        assert_eq!(decoder.result.payload_len, data + (data - 1) / 5);
        assert!(decoder.result.payload[..decoder.result.payload_len]
            .iter()
            .all(|&v| v == 0));
        assert_eq!(decoder.text_len, decoder.result.payload_len);
        c.error_correction_level = Some(0);
        assert_eq!(layout_data_count(&c), None);
        c.error_correction_level = None;
        c.error_correction_codewords += 1;
        assert_eq!(layout_data_count(&c), None);
        c.error_correction_codewords = layout.parity;
        c.rows += 1;
        assert_eq!(layout_data_count(&c), None);
    }
    let mut c = candidate(Pdf417Variant::Full, 3, 1, Some(0), 2);
    assert_eq!(layout_data_count(&c), None); // One descriptor but no data capacity.
    c.columns = 2;
    assert_eq!(layout_data_count(&c), Some(4));
    c.rows = 2;
    assert_eq!(layout_data_count(&c), None);
    c.rows = 91;
    assert_eq!(layout_data_count(&c), None);
    c.rows = 90;
    c.columns = 30;
    assert_eq!(layout_data_count(&c), None);
    c.rows = 31;
    c.columns = 30;
    assert_eq!(layout_data_count(&c), None);
    c.rows = 30;
    c.columns = 30;
    c.error_correction_level = Some(8);
    c.error_correction_codewords = 512;
    assert_eq!(layout_data_count(&c), Some(388));
    c.error_correction_level = Some(9);
    assert_eq!(layout_data_count(&c), None);
    c = candidate(Pdf417Variant::Micro, 5, 2, None, 7);
    assert_eq!(layout_data_count(&c), None);
}

/// Cross-check packed patterns, module restoration and exact reverse mapping.
#[test]
fn mappings_are_exact_reverse_lookups_and_restore_the_last_zero_module() {
    // ISO table / pinned writer's first independently numbered values.
    assert_eq!(tables::pattern(0, 0), 0x1D5C0);
    assert_eq!(tables::pattern(1, 0), 0x1F560);
    assert_eq!(tables::pattern(2, 0), 0x1ABE0);
    for cluster in 0..3 {
        for value in 0..929 {
            let bits = tables::pattern(cluster, value);
            assert_eq!(bits & 1, 0);
            assert_eq!(bits >> 16, 1);
            assert_eq!(tables::lookup(cluster, bits), Some(value));
            assert_eq!(
                tables::RUNS[cluster][value as usize]
                    .iter()
                    .map(|&v| v as usize)
                    .sum::<usize>(),
                17
            );
            assert!(tables::RUNS[cluster][value as usize]
                .iter()
                .all(|&v| v > 0 && v <= 6));
        }
    }
    assert_eq!(tables::lookup(3, 0), None);
    assert_eq!(tables::lookup(0, 0), None);
}

/// Isolate compaction from correction and return a copied live text prefix.
fn parse(words: &[u16], micro: bool) -> (Pdf417Status, Box<Pdf417Record>, Vec<u8>) {
    let mut record = Box::new(Pdf417Record::new());
    let mut text = [0; 8192];
    let mut length = 0;
    let status = compact(
        words,
        micro,
        &mut record,
        &mut text,
        &mut length,
        f64::INFINITY,
    );
    (status, record, text[..length].to_vec())
}
/// Assert authoritative bytes independently of whether optional text is available.
fn expect_bytes(words: &[u16], micro: bool, bytes: &[u8], text: Option<&[u8]>) {
    let (status, result, decoded_text) = parse(words, micro);
    assert_eq!(status, Pdf417Status::Accepted);
    assert_eq!(&result.payload[..result.payload_len], bytes);
    assert_eq!(result.has_text, text.is_some());
    assert_eq!(decoded_text, text.unwrap_or(b""));
}

/// Exercise persistent text latches, transient shifts and non-emitting padding.
#[test]
fn text_latches_shifts_byte_shift_and_padding_preserve_exact_bytes() {
    // Literal standard subcodes, including lower's one-character Alpha shift.
    expect_bytes(
        &[27, 57, 63, 840, 760, 895],
        false,
        b"AbCd0!Z",
        Some(b"AbCd0!Z"),
    );
    expect_bytes(&[883, 29], false, b",A", Some(b",A")); // Alpha -> punctuation shift -> Alpha.
    expect_bytes(
        &[1, 913, 0, 63, 900, 900],
        false,
        b"AB\0CD",
        Some(b"AB\0CD"),
    );
    expect_bytes(&[900, 1, 900, 63], true, b"ABCD", Some(b"ABCD"));
    expect_bytes(&[900, 810, 810], false, b"aA", Some(b"aA"));
}

/// Distinguish 901 literal tails from 924 complete six-byte conversion groups.
#[test]
fn byte901_tail_and_byte924_groups_are_distinct_and_binary_exact() {
    expect_bytes(
        &[901, 0, 1, 127, 128, 255],
        false,
        &[0, 1, 127, 128, 255],
        None,
    );
    expect_bytes(
        &[924, 0, 8, 743, 330, 615],
        false,
        &[0, 1, 127, 128, 254, 255],
        None,
    );
    expect_bytes(
        &[901, 0, 8, 743, 330, 615, 65],
        false,
        &[0, 1, 127, 128, 254, 255, 65],
        None,
    );
    expect_bytes(&[65, 66, 0, 67], true, b"AB\0C", Some(b"AB\0C")); // Micro starts in byte mode.
    expect_bytes(&[901, 65, 900, 1], false, b"AAB", Some(b"AAB"));
    for words in [
        &[924, 1, 2, 3, 4][..],
        &[901, 256][..],
        &[901, 0, 8, 743, 330, 615][..],
        &[924, 899, 899, 899, 899, 899][..],
        &[913, 256][..],
        &[901, 65, 913, 66][..],
    ] {
        assert_eq!(parse(words, false).0, Pdf417Status::NotFound);
    }
}

/// Check decimal framing removal and group limits without losing leading zeros.
#[test]
fn numeric_sentinel_leading_zeros_and_fifteen_word_groups() {
    expect_bytes(
        &[902, 13, 798, 85, 289],
        false,
        b"0123456789",
        Some(b"0123456789"),
    );
    expect_bytes(
        &[902, 286, 749, 310, 876, 408, 376, 328, 616, 320, 285, 289],
        false,
        b"00012345678901234567890123456789",
        Some(b"00012345678901234567890123456789"),
    );
    expect_bytes(&[902, 10, 902, 10], false, b"00", Some(b"00"));
    let group = [
        437, 111, 716, 132, 444, 118, 179, 92, 496, 847, 486, 144, 523, 411, 142,
    ];
    let mut words = vec![902];
    words.extend_from_slice(&group);
    words.extend_from_slice(&group);
    let expected =
        b"0000000000000000000000000000000000000000004200000000000000000000000000000000000000000042";
    expect_bytes(&words, false, expected, Some(expected));
    for words in [
        &[902, 0][..],
        &[902, 1][..],
        &[902][..],
        &[902, 900][..],
        &[
            902, 899, 899, 899, 899, 899, 899, 899, 899, 899, 899, 899, 899, 899, 899, 899,
        ][..],
    ] {
        assert_eq!(parse(words, false).0, Pdf417Status::NotFound);
    }
}

/// Preserve ECI event boundaries while refusing unsupported Unicode guesses.
#[test]
fn eci_segments_controls_and_unknown_interpretations_never_guess_unicode() {
    let words = [1, 927, 3, 901, 233, 927, 26, 901, 195, 169];
    let (status, result, text) = parse(&words, false);
    assert_eq!(status, Pdf417Status::Accepted);
    assert!(result.has_text);
    assert_eq!(
        &result.payload[..result.payload_len],
        &[65, 66, 233, 195, 169]
    );
    assert_eq!(text, "ABéé".as_bytes());
    assert_eq!(result.eci, Some(26));
    assert_eq!(
        &result.eci_controls[..result.eci_control_count],
        &[
            EciControl {
                offset: 2,
                control: 927,
                assignment: 3
            },
            EciControl {
                offset: 3,
                control: 927,
                assignment: 26
            }
        ]
    );
    expect_bytes(&[927, 899, 901, 255], false, &[255], None);
    expect_bytes(&[927, 0, 900, 1], false, b"AB", None); // Declared ECI0 is not the no-ECI ASCII default.
    expect_bytes(&[901, 927, 3, 233], false, &[233], Some("é".as_bytes()));
    expect_bytes(&[927, 26, 901, 195], false, &[195], None); // Invalid UTF8 is byte-only.
    expect_bytes(
        &[927, 26, 901, 195, 927, 26, 901, 169],
        false,
        &[195, 169],
        None,
    ); // UTF8 cannot cross segment boundaries.
    let (status, result, text) = parse(&[925, 17, 926, 2, 3, 900, 1], false);
    assert_eq!(status, Pdf417Status::Accepted);
    assert!(!result.has_text);
    assert!(text.is_empty());
    assert_eq!(result.eci, None);
    assert_eq!(
        &result.eci_controls[..result.eci_control_count],
        &[
            EciControl {
                offset: 0,
                control: 925,
                assignment: 810917
            },
            EciControl {
                offset: 0,
                control: 926,
                assignment: 2703
            }
        ]
    );
    for words in [
        &[927][..],
        &[927, 900][..],
        &[925][..],
        &[926, 0][..],
        &[926, 0, 900][..],
    ] {
        assert_eq!(parse(words, false).0, Pdf417Status::NotFound);
    }
}

/// Check reader programming and Macro metadata outside the main payload.
#[test]
fn reader_initialization_and_normative_macro_triplets_are_retained() {
    let (status, result, text) = parse(
        &[
            921, 1, 928, 111, 100, 7, 923, 0, 900, 1, 923, 1, 902, 12, 922, 900,
        ],
        false,
    );
    assert_eq!(status, Pdf417Status::Accepted);
    assert_eq!(text, b"AB");
    assert!(result.reader_initialization);
    assert!(result.macro_present);
    assert_eq!(result.macro_segment_index, 0);
    assert_eq!(&result.macro_file_id[..result.macro_file_id_len], b"007");
    assert!(result.macro_last_segment);
    assert_eq!(
        &result.macro_optional_fields[..result.macro_optional_count],
        &[923, 0, 900, 1, 923, 1, 902, 12]
    );
    let (status, result, _) = parse(&[928, 222, 198, 0, 7, 899], false);
    assert_eq!(status, Pdf417Status::Accepted);
    assert_eq!(result.macro_segment_index, 99998);
    assert_eq!(
        &result.macro_file_id[..result.macro_file_id_len],
        b"000007899"
    );
    assert!(!result.macro_last_segment);
    // Optional fields permit general compaction and ECI, independent of their initial mode.
    let optional = [
        928, 111, 100, 0, 923, 1, 900, 1, 901, 927, 3, 233, 902, 12, 922,
    ];
    let (status, result, _) = parse(&optional, false);
    assert_eq!(status, Pdf417Status::Accepted);
    assert_eq!(
        &result.macro_optional_fields[..result.macro_optional_count],
        &optional[4..optional.len() - 1]
    );
    assert_eq!(result.eci, Some(3));
    assert_eq!(
        &result.eci_controls[..result.eci_control_count],
        &[EciControl {
            offset: 0,
            control: 927,
            assignment: 3
        }]
    );
    let (status, result, text) = parse(
        &[
            927, 3, 901, 233, 928, 111, 100, 7, 923, 0, 927, 26, 900, 1, 922,
        ],
        false,
    );
    assert_eq!(status, Pdf417Status::Accepted);
    assert_eq!(text, "é".as_bytes());
    assert_eq!(&result.payload[..result.payload_len], &[233]);
    assert_eq!(result.eci, Some(26));
    assert_eq!(
        &result.eci_controls[..result.eci_control_count],
        &[
            EciControl {
                offset: 0,
                control: 927,
                assignment: 3
            },
            EciControl {
                offset: 1,
                control: 927,
                assignment: 26
            }
        ]
    );
    let (status, result, text) =
        parse(&[1, 928, 111, 100, 7, 923, 0, 927, 899, 900, 1, 922], false);
    assert_eq!(status, Pdf417Status::Accepted);
    assert!(!result.has_text);
    assert!(text.is_empty());
    assert_eq!(&result.payload[..result.payload_len], b"AB");
    assert_eq!(result.eci, Some(899));
    assert_eq!(
        &result.eci_controls[..result.eci_control_count],
        &[EciControl {
            offset: 2,
            control: 927,
            assignment: 899
        }]
    );
    for words in [
        &[1, 921][..],
        &[921, 921, 1][..],
        &[927, 3, 921, 1][..],
        &[928][..],
        &[928, 111][..],
        &[928, 111, 100, 922][..],
        &[928, 222, 199, 0, 922][..],
        &[928, 0, 0, 0, 922][..],
        &[928, 111, 100, 0, 923, 7, 1, 922][..],
        &[928, 111, 100, 0, 923, 0, 922][..],
        &[928, 111, 100, 0, 923, 0, 1, 923, 0, 1, 922][..],
        &[928, 111, 100, 0, 923, 1, 902, 0, 922][..],
        &[928, 111, 100, 0, 922, 1][..],
        &[928, 111, 100, 0, 923, 1, 913, 1, 922][..],
    ] {
        assert_eq!(
            parse(words, false).0,
            Pdf417Status::NotFound,
            "macro/control stream {words:?}"
        );
    }
}

/// Malformed controls, truncated groups and fixed-capacity overflow fail closed.
#[test]
fn reserved_truncated_and_over_capacity_streams_fail_closed() {
    for word in (903..=920).chain(922..=923) {
        if word != 913 {
            assert_eq!(parse(&[word], false).0, Pdf417Status::NotFound);
        }
    }
    for word in [901, 902, 913, 924, 925, 926, 927, 928, 929, u16::MAX] {
        assert_eq!(parse(&[word], false).0, Pdf417Status::NotFound);
    }
    assert_eq!(parse(&vec![900; 929], false).0, Pdf417Status::NotFound);
    // A dangling Alpha shift is not the legal Punctuation-shift padding29.
    assert_eq!(parse(&[837], false).0, Pdf417Status::NotFound);
    assert_eq!(parse(&[837, 900], false).0, Pdf417Status::NotFound);
    assert_eq!(parse(&[837, 899], false).0, Pdf417Status::NotFound);
    let mut record = Pdf417Record::new();
    let mut text = [0; 8192];
    let mut length = 0;
    assert_eq!(
        compact(&[1], false, &mut record, &mut text, &mut length, 0.),
        Pdf417Status::Deadline
    );
    assert!(!record.present);
}

#[test]
fn composite_linkage_word_is_not_a_standalone_micro_latch() {
    expect_bytes(&[901, 65, 66], true, b"AB", Some(b"AB"));
    let (status, result, text) = parse(&[920, 901, 65, 66], true);
    assert_eq!(status, Pdf417Status::NotFound);
    assert!(!result.present);
    assert!(text.is_empty());
}

/// Reuse and copy must preserve copied prefixes and erase previously live tails.
#[test]
fn shortening_clear_and_copy_preserve_owned_metadata_without_stale_tails() {
    let mut large = Box::new(Pdf417Record::new());
    large.present = true;
    large.payload.fill(255);
    large.payload_len = 4096;
    large.has_text = false;
    large.eci_controls.fill(EciControl {
        offset: 4096,
        control: 927,
        assignment: 26,
    });
    large.eci_control_count = 928;
    large.macro_present = true;
    large.macro_file_id.fill(b'9');
    large.macro_file_id_len = 2784;
    large.macro_optional_fields.fill(899);
    large.macro_optional_count = 928;
    let (_, small, _) = parse(&[1], false);
    let mut owned = Box::new(Pdf417Record::new());
    owned.copy_from(&large);
    owned.copy_from(&small);
    assert_eq!(&owned.payload[..owned.payload_len], b"AB");
    assert!(owned.payload[owned.payload_len..].iter().all(|&v| v == 0));
    assert_eq!(owned.eci_control_count, 0);
    assert!(owned
        .eci_controls
        .iter()
        .all(|&v| v == EciControl::default()));
    assert_eq!(owned.macro_file_id_len, 0);
    assert!(owned.macro_file_id.iter().all(|&v| v == 0));
    assert_eq!(owned.macro_optional_count, 0);
    assert!(owned.macro_optional_fields.iter().all(|&v| v == 0));
    large.clear();
    assert_eq!(&owned.payload[..owned.payload_len], b"AB"); // Retained ownership.
    owned.clear();
    assert!(!owned.present);
    assert_eq!(owned.payload_len, 0);
    assert!(!owned.has_text);
    assert_eq!(owned.eci, None);
    assert!(!owned.reader_initialization);
    assert!(!owned.macro_present);
    let vector = writer_vectors().remove(0);
    let mut decoder = Pdf417Decoder::new();
    assert_eq!(
        decoder.decode_words(vector.words, &[], &vector.candidate, f64::INFINITY),
        Pdf417Status::Accepted
    );
    assert_eq!(
        decoder.decode_words(&[], &[], &vector.candidate, f64::INFINITY),
        Pdf417Status::NotFound
    );
    assert!(!decoder.result.present);
    assert_eq!(decoder.result.payload_len, 0);
    assert_eq!(decoder.text_len, 0);
    assert!(decoder.text.iter().all(|&v| v == 0));
    assert_eq!(
        decoder.decode_words(vector.words, &[], &vector.candidate, f64::INFINITY),
        Pdf417Status::Accepted
    );
}
