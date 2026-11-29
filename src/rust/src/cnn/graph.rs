// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Fixed coarse/fine inference graph over one retained binary32 arena.
//! Layer calls use explicit element offsets into channel-major square feature maps.
//! Work banks alternate while saved backbone maps survive for pyramid fusion;
//! parameter offsets address the immutable CNN parameter array. Every stage shares
//! the original absolute deadline and stops rather than consuming an unfinished map.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Retained fixed-layout feature arena for coarse and fine CNN execution.
#[derive(Debug)]
pub struct CNNGraph {
    /// Reusable binary32 feature/scratch arena; offsets count elements, not bytes.
    pub arena: crate::buffers::F32Buffer,
}

impl CNNGraph {
    /// Allocate the retained graph arena once; layer calls reuse its fixed element layout.
    pub fn new() -> Self {
        let mut __field_arena: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        '__ctor_7: {
            __field_arena = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(1638400_i64).expect("negative capacity"));
        }
        CNNGraph {
            arena: __field_arena,
        }
    }

    /// Execute the coarse backbone, saved multi-scale maps, pyramid and output heads in arena order.
    /// Returns false when any stage exhausts the original deadline; unfinished heads
    /// must not be consumed. Saved maps survive work-bank reuse until pyramid fusion.
    pub fn run_coarse(&mut self, deadline: f64) -> bool {
        // The 320-square input becomes 160-square stem maps, then stride-two
        // separable stages save 80/40/20-square maps before work-bank reuse.
        if !{ let __barry_arg_1 = 0_i64; let __barry_arg_2 = 102400_i64; let __barry_arg_3 = 12_i64; let __barry_arg_4 = 0_i64; let __barry_arg_5 = deadline; cnn_stem(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 12_i64; let __barry_arg_3 = 160_i64; let __barry_arg_4 = 108_i64; let __barry_arg_5 = 120_i64; let __barry_arg_6 = deadline; cnn_groupnorm_relu(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 12_i64; let __barry_arg_5 = 16_i64; let __barry_arg_6 = 160_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 132_i64; let __barry_arg_10 = 240_i64; let __barry_arg_11 = 432_i64; let __barry_arg_12 = 448_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 921600_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = deadline; cnn_copy(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 16_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 464_i64; let __barry_arg_10 = 608_i64; let __barry_arg_11 = 992_i64; let __barry_arg_12 = 1016_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 40_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 1040_i64; let __barry_arg_10 = 1256_i64; let __barry_arg_11 = 1832_i64; let __barry_arg_12 = 1856_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1075200_i64; let __barry_arg_3 = 38400_i64; let __barry_arg_4 = deadline; cnn_copy(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 40_i64; let __barry_arg_6 = 40_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 1880_i64; let __barry_arg_10 = 2096_i64; let __barry_arg_11 = 3056_i64; let __barry_arg_12 = 3096_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 40_i64; let __barry_arg_5 = 40_i64; let __barry_arg_6 = 20_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 3136_i64; let __barry_arg_10 = 3496_i64; let __barry_arg_11 = 5096_i64; let __barry_arg_12 = 5136_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1126400_i64; let __barry_arg_3 = 16000_i64; let __barry_arg_4 = deadline; cnn_copy(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 40_i64; let __barry_arg_5 = 64_i64; let __barry_arg_6 = 20_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 5176_i64; let __barry_arg_10 = 5536_i64; let __barry_arg_11 = 8096_i64; let __barry_arg_12 = 8160_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 64_i64; let __barry_arg_5 = 64_i64; let __barry_arg_6 = 10_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 8224_i64; let __barry_arg_10 = 8800_i64; let __barry_arg_11 = 12896_i64; let __barry_arg_12 = 12960_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        // Top-down fusion projects each saved scale to 24 channels, upsamples
        // the deeper map and adds it before the next separable refinement.
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1145600_i64; let __barry_arg_3 = 64_i64; let __barry_arg_4 = 10_i64; let __barry_arg_5 = 15088_i64; let __barry_arg_6 = 16624_i64; let __barry_arg_7 = 16648_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1126400_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 40_i64; let __barry_arg_4 = 20_i64; let __barry_arg_5 = 14080_i64; let __barry_arg_6 = 15040_i64; let __barry_arg_7 = 15064_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 10_i64; let __barry_arg_4 = 20_i64; let __barry_arg_5 = deadline; cnn_upsample_add(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1299200_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 1145600_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 20_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 16672_i64; let __barry_arg_10 = 16888_i64; let __barry_arg_11 = 17464_i64; let __barry_arg_12 = 17488_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1075200_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 40_i64; let __barry_arg_5 = 13456_i64; let __barry_arg_6 = 14032_i64; let __barry_arg_7 = 14056_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 20_i64; let __barry_arg_4 = 40_i64; let __barry_arg_5 = deadline; cnn_upsample_add(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1299200_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 1145600_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 40_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 17512_i64; let __barry_arg_10 = 17728_i64; let __barry_arg_11 = 18304_i64; let __barry_arg_12 = 18328_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 921600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 16_i64; let __barry_arg_4 = 80_i64; let __barry_arg_5 = 13024_i64; let __barry_arg_6 = 13408_i64; let __barry_arg_7 = 13432_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 40_i64; let __barry_arg_4 = 80_i64; let __barry_arg_5 = deadline; cnn_upsample_add(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1299200_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 1145600_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 18352_i64; let __barry_arg_10 = 18568_i64; let __barry_arg_11 = 19144_i64; let __barry_arg_12 = 19168_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 19192_i64; let __barry_arg_10 = 19408_i64; let __barry_arg_11 = 19984_i64; let __barry_arg_12 = 20008_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1452800_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 1_i64; let __barry_arg_5 = 80_i64; let __barry_arg_6 = 20032_i64; let __barry_arg_7 = 20056_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 20057_i64; let __barry_arg_10 = 20273_i64; let __barry_arg_11 = 20849_i64; let __barry_arg_12 = 20873_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1459200_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 2_i64; let __barry_arg_5 = 80_i64; let __barry_arg_6 = 20897_i64; let __barry_arg_7 = 20945_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 20947_i64; let __barry_arg_10 = 21163_i64; let __barry_arg_11 = 21739_i64; let __barry_arg_12 = 21763_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1472000_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 4_i64; let __barry_arg_5 = 80_i64; let __barry_arg_6 = 21787_i64; let __barry_arg_7 = 21883_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1472000_i64; let __barry_arg_2 = 25600_i64; let __barry_arg_3 = deadline; cnn_softplus(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 21887_i64; let __barry_arg_10 = 22103_i64; let __barry_arg_11 = 22679_i64; let __barry_arg_12 = 22703_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1497600_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 8_i64; let __barry_arg_5 = 80_i64; let __barry_arg_6 = 22727_i64; let __barry_arg_7 = 22919_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 12_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 22927_i64; let __barry_arg_10 = 23143_i64; let __barry_arg_11 = 23431_i64; let __barry_arg_12 = 23443_i64; let __barry_arg_13 = true; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        return { let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1548800_i64; let __barry_arg_3 = 12_i64; let __barry_arg_4 = 1_i64; let __barry_arg_5 = 80_i64; let __barry_arg_6 = 23455_i64; let __barry_arg_7 = 23467_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) };
    }

    /// Execute the independent fine backbone, pyramid and heads with its own parameter offsets.
    /// Reads the prepared input image, not coarse predictions; work/saved banks
    /// are overwritten. False on expiry leaves scratch unsuitable for publication.
    pub fn run_fine(&mut self, deadline: f64) -> bool {
        // Fine inference restarts at the input bank with a distinct wider
        // backbone and parameter block; no coarse feature-map dependency.
        if !{ let __barry_arg_1 = 0_i64; let __barry_arg_2 = 102400_i64; let __barry_arg_3 = 16_i64; let __barry_arg_4 = 23468_i64; let __barry_arg_5 = deadline; cnn_stem(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 16_i64; let __barry_arg_3 = 160_i64; let __barry_arg_4 = 23612_i64; let __barry_arg_5 = 23628_i64; let __barry_arg_6 = deadline; cnn_groupnorm_relu(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 16_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 160_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 5_i64; let __barry_arg_9 = 23644_i64; let __barry_arg_10 = 24044_i64; let __barry_arg_11 = 24428_i64; let __barry_arg_12 = 24452_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 24476_i64; let __barry_arg_10 = 24692_i64; let __barry_arg_11 = 25268_i64; let __barry_arg_12 = 25292_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 921600_i64; let __barry_arg_3 = 153600_i64; let __barry_arg_4 = deadline; cnn_copy(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 32_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 5_i64; let __barry_arg_9 = 25316_i64; let __barry_arg_10 = 25916_i64; let __barry_arg_11 = 26684_i64; let __barry_arg_12 = 26716_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 32_i64; let __barry_arg_5 = 32_i64; let __barry_arg_6 = 40_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 26748_i64; let __barry_arg_10 = 27036_i64; let __barry_arg_11 = 28060_i64; let __barry_arg_12 = 28092_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1075200_i64; let __barry_arg_3 = 51200_i64; let __barry_arg_4 = deadline; cnn_copy(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 32_i64; let __barry_arg_5 = 48_i64; let __barry_arg_6 = 40_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 5_i64; let __barry_arg_9 = 28124_i64; let __barry_arg_10 = 28924_i64; let __barry_arg_11 = 30460_i64; let __barry_arg_12 = 30508_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 48_i64; let __barry_arg_5 = 48_i64; let __barry_arg_6 = 20_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 30556_i64; let __barry_arg_10 = 30988_i64; let __barry_arg_11 = 33292_i64; let __barry_arg_12 = 33340_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1126400_i64; let __barry_arg_3 = 19200_i64; let __barry_arg_4 = deadline; cnn_copy(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 48_i64; let __barry_arg_5 = 64_i64; let __barry_arg_6 = 20_i64; let __barry_arg_7 = 2_i64; let __barry_arg_8 = 5_i64; let __barry_arg_9 = 33388_i64; let __barry_arg_10 = 34588_i64; let __barry_arg_11 = 37660_i64; let __barry_arg_12 = 37724_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 102400_i64; let __barry_arg_4 = 64_i64; let __barry_arg_5 = 64_i64; let __barry_arg_6 = 10_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 5_i64; let __barry_arg_9 = 37788_i64; let __barry_arg_10 = 39388_i64; let __barry_arg_11 = 43484_i64; let __barry_arg_12 = 43548_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 102400_i64; let __barry_arg_2 = 1145600_i64; let __barry_arg_3 = 64_i64; let __barry_arg_4 = 10_i64; let __barry_arg_5 = 46252_i64; let __barry_arg_6 = 47788_i64; let __barry_arg_7 = 47812_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1126400_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 48_i64; let __barry_arg_4 = 20_i64; let __barry_arg_5 = 45052_i64; let __barry_arg_6 = 46204_i64; let __barry_arg_7 = 46228_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 10_i64; let __barry_arg_4 = 20_i64; let __barry_arg_5 = deadline; cnn_upsample_add(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1299200_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 1145600_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 20_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 47836_i64; let __barry_arg_10 = 48052_i64; let __barry_arg_11 = 48628_i64; let __barry_arg_12 = 48652_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1075200_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 32_i64; let __barry_arg_4 = 40_i64; let __barry_arg_5 = 44236_i64; let __barry_arg_6 = 45004_i64; let __barry_arg_7 = 45028_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 20_i64; let __barry_arg_4 = 40_i64; let __barry_arg_5 = deadline; cnn_upsample_add(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1299200_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 1145600_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 40_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 48676_i64; let __barry_arg_10 = 48892_i64; let __barry_arg_11 = 49468_i64; let __barry_arg_12 = 49492_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 921600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 80_i64; let __barry_arg_5 = 43612_i64; let __barry_arg_6 = 44188_i64; let __barry_arg_7 = 44212_i64; let __barry_arg_8 = deadline; cnn_lateral(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1299200_i64; let __barry_arg_3 = 40_i64; let __barry_arg_4 = 80_i64; let __barry_arg_5 = deadline; cnn_upsample_add(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1299200_i64; let __barry_arg_2 = 512000_i64; let __barry_arg_3 = 1145600_i64; let __barry_arg_4 = 24_i64; let __barry_arg_5 = 24_i64; let __barry_arg_6 = 80_i64; let __barry_arg_7 = 1_i64; let __barry_arg_8 = 3_i64; let __barry_arg_9 = 49516_i64; let __barry_arg_10 = 49732_i64; let __barry_arg_11 = 50308_i64; let __barry_arg_12 = 50332_i64; let __barry_arg_13 = false; let __barry_arg_14 = deadline; cnn_separable(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) } {
            return false;
        }
        if !{ let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1555200_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 4_i64; let __barry_arg_5 = 80_i64; let __barry_arg_6 = 50356_i64; let __barry_arg_7 = 50452_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            return false;
        }
        return { let __barry_arg_1 = 1145600_i64; let __barry_arg_2 = 1580800_i64; let __barry_arg_3 = 24_i64; let __barry_arg_4 = 8_i64; let __barry_arg_5 = 80_i64; let __barry_arg_6 = 50456_i64; let __barry_arg_7 = 50648_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut self.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) };
    }
}
