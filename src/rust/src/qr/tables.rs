// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! QR block-layout, finite-field and character-set lookup facts. Accessors preserve the original table bytes and return sentinel values for invalid indices; text conversion uses these mappings only after validating encoded byte ranges.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Return packed EC/blocks/short-block/data counts for (version-1)*4 + level; index outside 0–159 returns -1.
pub fn qr_block_layout(index: i64) -> i64 {
    if (index < 0_i64) || (index >= 160_i64) {
        return -1_i64;
    }
    if index < 80_i64 {
        if index < 40_i64 {
            if index < 20_i64 {
                if index < 10_i64 {
                    if index < 5_i64 {
                        if index < 2_i64 {
                            if index < 1_i64 {
                                return 9965607_i64;
                            } else {
                                return 8392746_i64;
                            }
                        } else if index < 3_i64 {
                            return 6819885_i64;
                        } else if index < 4_i64 {
                            return 4722737_i64;
                        } else {
                            return 17829930_i64;
                        }
                    } else if index < 7_i64 {
                        if index < 6_i64 {
                            return 14684208_i64;
                        } else {
                            return 11538486_i64;
                        }
                    } else if index < 8_i64 {
                        return 8392764_i64;
                    } else if index < 9_i64 {
                        return 28839983_i64;
                    } else {
                        return 23072826_i64;
                    }
                } else if index < 15_i64 {
                    if index < 12_i64 {
                        if index < 11_i64 {
                            return 8921170_i64;
                        } else {
                            return 6824022_i64;
                        }
                    } else if index < 13_i64 {
                        return 41947188_i64;
                    } else if index < 14_i64 {
                        return 16785490_i64;
                    } else {
                        return 12591194_i64;
                    }
                } else if index < 17_i64 {
                    if index < 16_i64 {
                        return 4735120_i64;
                    } else {
                        return 56627258_i64;
                    }
                } else if index < 18_i64 {
                    return 22552664_i64;
                } else if index < 19_i64 {
                    return 7872658_i64;
                } else {
                    return 5775510_i64;
                }
            } else if index < 30_i64 {
                if index < 25_i64 {
                    if index < 22_i64 {
                        if index < 21_i64 {
                            return 35659858_i64;
                        } else {
                            return 14172304_i64;
                        }
                    } else if index < 23_i64 {
                        return 9978008_i64;
                    } else if index < 24_i64 {
                        return 7880860_i64;
                    } else {
                        return 40902740_i64;
                    }
                } else if index < 27_i64 {
                    if index < 26_i64 {
                        return 16269458_i64;
                    } else {
                        return 7348434_i64;
                    }
                } else if index < 28_i64 {
                    return 6832314_i64;
                } else if index < 29_i64 {
                    return 50864216_i64;
                } else {
                    return 19931286_i64;
                }
            } else if index < 35_i64 {
                if index < 32_i64 {
                    if index < 31_i64 {
                        return 9453782_i64;
                    } else {
                        return 7356634_i64;
                    }
                } else if index < 33_i64 {
                    return 60825694_i64;
                } else if index < 34_i64 {
                    return 18886838_i64;
                } else {
                    return 8405268_i64;
                }
            } else if index < 37_i64 {
                if index < 36_i64 {
                    return 6308120_i64;
                } else {
                    return 35659922_i64;
                }
            } else if index < 38_i64 {
                return 22560954_i64;
            } else if index < 39_i64 {
                return 9986328_i64;
            } else {
                return 7889180_i64;
            }
        } else if index < 60_i64 {
            if index < 50_i64 {
                if index < 45_i64 {
                    if index < 42_i64 {
                        if index < 41_i64 {
                            return 42483860_i64;
                        } else {
                            return 26218686_i64;
                        }
                    } else if index < 43_i64 {
                        return 11551004_i64;
                    } else if index < 44_i64 {
                        return 6304120_i64;
                    } else {
                        return 48242840_i64;
                    }
                } else if index < 47_i64 {
                    if index < 46_i64 {
                        return 18899222_i64;
                    } else {
                        return 10502490_i64;
                    }
                } else if index < 48_i64 {
                    return 7369084_i64;
                } else if index < 49_i64 {
                    return 56115354_i64;
                } else {
                    return 19431734_i64;
                }
            } else if index < 55_i64 {
                if index < 52_i64 {
                    if index < 51_i64 {
                        return 10518936_i64;
                    } else {
                        return 5816854_i64;
                    }
                } else if index < 53_i64 {
                    return 60305566_i64;
                } else if index < 54_i64 {
                    return 20988216_i64;
                } else {
                    return 8434196_i64;
                }
            } else if index < 57_i64 {
                if index < 56_i64 {
                    return 6337048_i64;
                } else {
                    return 45633750_i64;
                }
            } else if index < 58_i64 {
                return 21516632_i64;
            } else if index < 59_i64 {
                return 12603806_i64;
            } else {
                return 6337112_i64;
            }
        } else if index < 70_i64 {
            if index < 65_i64 {
                if index < 62_i64 {
                    if index < 61_i64 {
                        return 51400920_i64;
                    } else {
                        return 23621980_i64;
                    }
                } else if index < 63_i64 {
                    return 10023480_i64;
                } else if index < 64_i64 {
                    return 7877150_i64;
                } else {
                    return 56103132_i64;
                }
            } else if index < 67_i64 {
                if index < 66_i64 {
                    return 24158588_i64;
                } else {
                    return 11538972_i64;
                }
            } else if index < 68_i64 {
                return 7348860_i64;
            } else if index < 69_i64 {
                return 62935262_i64;
            } else {
                return 22581690_i64;
            }
        } else if index < 75_i64 {
            if index < 72_i64 {
                if index < 71_i64 {
                    return 11604572_i64;
                } else {
                    return 7348924_i64;
                }
            } else if index < 73_i64 {
                return 59257084_i64;
            } else if index < 74_i64 {
                return 23081434_i64;
            } else {
                return 11080378_i64;
            }
        } else if index < 77_i64 {
            if index < 76_i64 {
                return 6853434_i64;
            } else {
                return 56111388_i64;
            }
        } else if index < 78_i64 {
            return 21508634_i64;
        } else if index < 79_i64 {
            return 12645022_i64;
        } else {
            return 7926588_i64;
        }
    } else if index < 120_i64 {
        if index < 100_i64 {
            if index < 90_i64 {
                if index < 85_i64 {
                    if index < 82_i64 {
                        if index < 81_i64 {
                            return 60834076_i64;
                        } else {
                            return 22090298_i64;
                        }
                    } else if index < 83_i64 {
                        return 11604732_i64;
                    } else if index < 84_i64 {
                        return 8467262_i64;
                    } else {
                        return 58204476_i64;
                    }
                } else if index < 87_i64 {
                    if index < 86_i64 {
                        return 24187452_i64;
                    } else {
                        return 12612350_i64;
                    }
                } else if index < 88_i64 {
                    return 6956120_i64;
                } else if index < 89_i64 {
                    return 63455550_i64;
                } else {
                    return 24658524_i64;
                }
            } else if index < 95_i64 {
                if index < 92_i64 {
                    if index < 91_i64 {
                        return 12628798_i64;
                    } else {
                        return 7930846_i64;
                    }
                } else if index < 93_i64 {
                    return 61366622_i64;
                } else if index < 94_i64 {
                    return 23618204_i64;
                } else {
                    return 12628862_i64;
                }
            } else if index < 97_i64 {
                if index < 96_i64 {
                    return 8512542_i64;
                } else {
                    return 55607706_i64;
                }
            } else if index < 98_i64 {
                return 24675004_i64;
            } else if index < 99_i64 {
                return 12612542_i64;
            } else {
                return 7955582_i64;
            }
        } else if index < 110_i64 {
            if index < 105_i64 {
                if index < 102_i64 {
                    if index < 101_i64 {
                        return 59810204_i64;
                    } else {
                        return 24195836_i64;
                    }
                } else if index < 103_i64 {
                    return 11650140_i64;
                } else if index < 104_i64 {
                    return 8524990_i64;
                } else {
                    return 63996318_i64;
                }
            } else if index < 107_i64 {
                if index < 106_i64 {
                    return 23683900_i64;
                } else {
                    return 12092510_i64;
                }
            } else if index < 108_i64 {
                return 7914782_i64;
            } else if index < 109_i64 {
                return 61354430_i64;
            } else {
                return 23606108_i64;
            }
        } else if index < 115_i64 {
            if index < 112_i64 {
                if index < 111_i64 {
                    return 12600446_i64;
                } else {
                    return 7910750_i64;
                }
            } else if index < 113_i64 {
                return 60846558_i64;
            } else if index < 114_i64 {
                return 23679900_i64;
            } else {
                return 12063966_i64;
            }
        } else if index < 117_i64 {
            if index < 116_i64 {
                return 7943614_i64;
            } else {
                return 60314110_i64;
            }
        } else if index < 118_i64 {
            return 24720316_i64;
        } else if index < 119_i64 {
            return 12645662_i64;
        } else {
            return 7960094_i64;
        }
    } else if index < 140_i64 {
        if index < 130_i64 {
            if index < 125_i64 {
                if index < 122_i64 {
                    if index < 121_i64 {
                        return 60346910_i64;
                    } else {
                        return 24126460_i64;
                    }
                } else if index < 123_i64 {
                    return 12756350_i64;
                } else if index < 124_i64 {
                    return 7960190_i64;
                } else {
                    return 60363326_i64;
                }
            } else if index < 127_i64 {
                if index < 126_i64 {
                    return 24159292_i64;
                } else {
                    return 12625342_i64;
                }
            } else if index < 128_i64 {
                return 7943902_i64;
            } else if index < 129_i64 {
                return 60363358_i64;
            } else {
                return 24175740_i64;
            }
        } else if index < 135_i64 {
            if index < 132_i64 {
                if index < 131_i64 {
                    return 12703262_i64;
                } else {
                    return 7911230_i64;
                }
            } else if index < 133_i64 {
                return 60347006_i64;
            } else if index < 134_i64 {
                return 24175804_i64;
            } else {
                return 12764798_i64;
            }
        } else if index < 137_i64 {
            if index < 136_i64 {
                return 8632222_i64;
            } else {
                return 63488638_i64;
            }
        } else if index < 138_i64 {
            return 24691932_i64;
        } else if index < 139_i64 {
            return 12744382_i64;
        } else {
            return 7956478_i64;
        }
    } else if index < 150_i64 {
        if index < 145_i64 {
            if index < 142_i64 {
                if index < 141_i64 {
                    return 63464094_i64;
                } else {
                    return 24667420_i64;
                }
            } else if index < 143_i64 {
                return 12773150_i64;
            } else if index < 144_i64 {
                return 7874654_i64;
            } else {
                return 64033470_i64;
            }
        } else if index < 147_i64 {
            if index < 146_i64 {
                return 24237436_i64;
            } else {
                return 12785534_i64;
            }
        } else if index < 148_i64 {
            return 7964894_i64;
        } else if index < 149_i64 {
            return 63980254_i64;
        } else {
            return 24171964_i64;
        }
    } else if index < 155_i64 {
        if index < 152_i64 {
            if index < 151_i64 {
                return 12781534_i64;
            } else {
                return 8038750_i64;
            }
        } else if index < 153_i64 {
            return 61424414_i64;
        } else if index < 154_i64 {
            return 24806908_i64;
        } else {
            return 12761150_i64;
        }
    } else if index < 157_i64 {
        if index < 156_i64 {
            return 7907774_i64;
        } else {
            return 61944638_i64;
        }
    } else if index < 158_i64 {
        return 24716860_i64;
    } else if index < 159_i64 {
        return 12724382_i64;
    } else {
        return 7948862_i64;
    }
}

/// Return the GF(256) power-table entry at index 0–254, or -1 outside the table.
pub fn qr_gf_exp(index: i64) -> i64 {
    if (index < 0_i64) || (index >= 255_i64) {
        return -1_i64;
    }
    if index < 127_i64 {
        if index < 63_i64 {
            if index < 31_i64 {
                if index < 15_i64 {
                    if index < 7_i64 {
                        if index < 3_i64 {
                            if index < 1_i64 {
                                return 1_i64;
                            } else if index < 2_i64 {
                                return 2_i64;
                            } else {
                                return 4_i64;
                            }
                        } else if index < 5_i64 {
                            if index < 4_i64 {
                                return 8_i64;
                            } else {
                                return 16_i64;
                            }
                        } else if index < 6_i64 {
                            return 32_i64;
                        } else {
                            return 64_i64;
                        }
                    } else if index < 11_i64 {
                        if index < 9_i64 {
                            if index < 8_i64 {
                                return 128_i64;
                            } else {
                                return 29_i64;
                            }
                        } else if index < 10_i64 {
                            return 58_i64;
                        } else {
                            return 116_i64;
                        }
                    } else if index < 13_i64 {
                        if index < 12_i64 {
                            return 232_i64;
                        } else {
                            return 205_i64;
                        }
                    } else if index < 14_i64 {
                        return 135_i64;
                    } else {
                        return 19_i64;
                    }
                } else if index < 23_i64 {
                    if index < 19_i64 {
                        if index < 17_i64 {
                            if index < 16_i64 {
                                return 38_i64;
                            } else {
                                return 76_i64;
                            }
                        } else if index < 18_i64 {
                            return 152_i64;
                        } else {
                            return 45_i64;
                        }
                    } else if index < 21_i64 {
                        if index < 20_i64 {
                            return 90_i64;
                        } else {
                            return 180_i64;
                        }
                    } else if index < 22_i64 {
                        return 117_i64;
                    } else {
                        return 234_i64;
                    }
                } else if index < 27_i64 {
                    if index < 25_i64 {
                        if index < 24_i64 {
                            return 201_i64;
                        } else {
                            return 143_i64;
                        }
                    } else if index < 26_i64 {
                        return 3_i64;
                    } else {
                        return 6_i64;
                    }
                } else if index < 29_i64 {
                    if index < 28_i64 {
                        return 12_i64;
                    } else {
                        return 24_i64;
                    }
                } else if index < 30_i64 {
                    return 48_i64;
                } else {
                    return 96_i64;
                }
            } else if index < 47_i64 {
                if index < 39_i64 {
                    if index < 35_i64 {
                        if index < 33_i64 {
                            if index < 32_i64 {
                                return 192_i64;
                            } else {
                                return 157_i64;
                            }
                        } else if index < 34_i64 {
                            return 39_i64;
                        } else {
                            return 78_i64;
                        }
                    } else if index < 37_i64 {
                        if index < 36_i64 {
                            return 156_i64;
                        } else {
                            return 37_i64;
                        }
                    } else if index < 38_i64 {
                        return 74_i64;
                    } else {
                        return 148_i64;
                    }
                } else if index < 43_i64 {
                    if index < 41_i64 {
                        if index < 40_i64 {
                            return 53_i64;
                        } else {
                            return 106_i64;
                        }
                    } else if index < 42_i64 {
                        return 212_i64;
                    } else {
                        return 181_i64;
                    }
                } else if index < 45_i64 {
                    if index < 44_i64 {
                        return 119_i64;
                    } else {
                        return 238_i64;
                    }
                } else if index < 46_i64 {
                    return 193_i64;
                } else {
                    return 159_i64;
                }
            } else if index < 55_i64 {
                if index < 51_i64 {
                    if index < 49_i64 {
                        if index < 48_i64 {
                            return 35_i64;
                        } else {
                            return 70_i64;
                        }
                    } else if index < 50_i64 {
                        return 140_i64;
                    } else {
                        return 5_i64;
                    }
                } else if index < 53_i64 {
                    if index < 52_i64 {
                        return 10_i64;
                    } else {
                        return 20_i64;
                    }
                } else if index < 54_i64 {
                    return 40_i64;
                } else {
                    return 80_i64;
                }
            } else if index < 59_i64 {
                if index < 57_i64 {
                    if index < 56_i64 {
                        return 160_i64;
                    } else {
                        return 93_i64;
                    }
                } else if index < 58_i64 {
                    return 186_i64;
                } else {
                    return 105_i64;
                }
            } else if index < 61_i64 {
                if index < 60_i64 {
                    return 210_i64;
                } else {
                    return 185_i64;
                }
            } else if index < 62_i64 {
                return 111_i64;
            } else {
                return 222_i64;
            }
        } else if index < 95_i64 {
            if index < 79_i64 {
                if index < 71_i64 {
                    if index < 67_i64 {
                        if index < 65_i64 {
                            if index < 64_i64 {
                                return 161_i64;
                            } else {
                                return 95_i64;
                            }
                        } else if index < 66_i64 {
                            return 190_i64;
                        } else {
                            return 97_i64;
                        }
                    } else if index < 69_i64 {
                        if index < 68_i64 {
                            return 194_i64;
                        } else {
                            return 153_i64;
                        }
                    } else if index < 70_i64 {
                        return 47_i64;
                    } else {
                        return 94_i64;
                    }
                } else if index < 75_i64 {
                    if index < 73_i64 {
                        if index < 72_i64 {
                            return 188_i64;
                        } else {
                            return 101_i64;
                        }
                    } else if index < 74_i64 {
                        return 202_i64;
                    } else {
                        return 137_i64;
                    }
                } else if index < 77_i64 {
                    if index < 76_i64 {
                        return 15_i64;
                    } else {
                        return 30_i64;
                    }
                } else if index < 78_i64 {
                    return 60_i64;
                } else {
                    return 120_i64;
                }
            } else if index < 87_i64 {
                if index < 83_i64 {
                    if index < 81_i64 {
                        if index < 80_i64 {
                            return 240_i64;
                        } else {
                            return 253_i64;
                        }
                    } else if index < 82_i64 {
                        return 231_i64;
                    } else {
                        return 211_i64;
                    }
                } else if index < 85_i64 {
                    if index < 84_i64 {
                        return 187_i64;
                    } else {
                        return 107_i64;
                    }
                } else if index < 86_i64 {
                    return 214_i64;
                } else {
                    return 177_i64;
                }
            } else if index < 91_i64 {
                if index < 89_i64 {
                    if index < 88_i64 {
                        return 127_i64;
                    } else {
                        return 254_i64;
                    }
                } else if index < 90_i64 {
                    return 225_i64;
                } else {
                    return 223_i64;
                }
            } else if index < 93_i64 {
                if index < 92_i64 {
                    return 163_i64;
                } else {
                    return 91_i64;
                }
            } else if index < 94_i64 {
                return 182_i64;
            } else {
                return 113_i64;
            }
        } else if index < 111_i64 {
            if index < 103_i64 {
                if index < 99_i64 {
                    if index < 97_i64 {
                        if index < 96_i64 {
                            return 226_i64;
                        } else {
                            return 217_i64;
                        }
                    } else if index < 98_i64 {
                        return 175_i64;
                    } else {
                        return 67_i64;
                    }
                } else if index < 101_i64 {
                    if index < 100_i64 {
                        return 134_i64;
                    } else {
                        return 17_i64;
                    }
                } else if index < 102_i64 {
                    return 34_i64;
                } else {
                    return 68_i64;
                }
            } else if index < 107_i64 {
                if index < 105_i64 {
                    if index < 104_i64 {
                        return 136_i64;
                    } else {
                        return 13_i64;
                    }
                } else if index < 106_i64 {
                    return 26_i64;
                } else {
                    return 52_i64;
                }
            } else if index < 109_i64 {
                if index < 108_i64 {
                    return 104_i64;
                } else {
                    return 208_i64;
                }
            } else if index < 110_i64 {
                return 189_i64;
            } else {
                return 103_i64;
            }
        } else if index < 119_i64 {
            if index < 115_i64 {
                if index < 113_i64 {
                    if index < 112_i64 {
                        return 206_i64;
                    } else {
                        return 129_i64;
                    }
                } else if index < 114_i64 {
                    return 31_i64;
                } else {
                    return 62_i64;
                }
            } else if index < 117_i64 {
                if index < 116_i64 {
                    return 124_i64;
                } else {
                    return 248_i64;
                }
            } else if index < 118_i64 {
                return 237_i64;
            } else {
                return 199_i64;
            }
        } else if index < 123_i64 {
            if index < 121_i64 {
                if index < 120_i64 {
                    return 147_i64;
                } else {
                    return 59_i64;
                }
            } else if index < 122_i64 {
                return 118_i64;
            } else {
                return 236_i64;
            }
        } else if index < 125_i64 {
            if index < 124_i64 {
                return 197_i64;
            } else {
                return 151_i64;
            }
        } else if index < 126_i64 {
            return 51_i64;
        } else {
            return 102_i64;
        }
    } else if index < 191_i64 {
        if index < 159_i64 {
            if index < 143_i64 {
                if index < 135_i64 {
                    if index < 131_i64 {
                        if index < 129_i64 {
                            if index < 128_i64 {
                                return 204_i64;
                            } else {
                                return 133_i64;
                            }
                        } else if index < 130_i64 {
                            return 23_i64;
                        } else {
                            return 46_i64;
                        }
                    } else if index < 133_i64 {
                        if index < 132_i64 {
                            return 92_i64;
                        } else {
                            return 184_i64;
                        }
                    } else if index < 134_i64 {
                        return 109_i64;
                    } else {
                        return 218_i64;
                    }
                } else if index < 139_i64 {
                    if index < 137_i64 {
                        if index < 136_i64 {
                            return 169_i64;
                        } else {
                            return 79_i64;
                        }
                    } else if index < 138_i64 {
                        return 158_i64;
                    } else {
                        return 33_i64;
                    }
                } else if index < 141_i64 {
                    if index < 140_i64 {
                        return 66_i64;
                    } else {
                        return 132_i64;
                    }
                } else if index < 142_i64 {
                    return 21_i64;
                } else {
                    return 42_i64;
                }
            } else if index < 151_i64 {
                if index < 147_i64 {
                    if index < 145_i64 {
                        if index < 144_i64 {
                            return 84_i64;
                        } else {
                            return 168_i64;
                        }
                    } else if index < 146_i64 {
                        return 77_i64;
                    } else {
                        return 154_i64;
                    }
                } else if index < 149_i64 {
                    if index < 148_i64 {
                        return 41_i64;
                    } else {
                        return 82_i64;
                    }
                } else if index < 150_i64 {
                    return 164_i64;
                } else {
                    return 85_i64;
                }
            } else if index < 155_i64 {
                if index < 153_i64 {
                    if index < 152_i64 {
                        return 170_i64;
                    } else {
                        return 73_i64;
                    }
                } else if index < 154_i64 {
                    return 146_i64;
                } else {
                    return 57_i64;
                }
            } else if index < 157_i64 {
                if index < 156_i64 {
                    return 114_i64;
                } else {
                    return 228_i64;
                }
            } else if index < 158_i64 {
                return 213_i64;
            } else {
                return 183_i64;
            }
        } else if index < 175_i64 {
            if index < 167_i64 {
                if index < 163_i64 {
                    if index < 161_i64 {
                        if index < 160_i64 {
                            return 115_i64;
                        } else {
                            return 230_i64;
                        }
                    } else if index < 162_i64 {
                        return 209_i64;
                    } else {
                        return 191_i64;
                    }
                } else if index < 165_i64 {
                    if index < 164_i64 {
                        return 99_i64;
                    } else {
                        return 198_i64;
                    }
                } else if index < 166_i64 {
                    return 145_i64;
                } else {
                    return 63_i64;
                }
            } else if index < 171_i64 {
                if index < 169_i64 {
                    if index < 168_i64 {
                        return 126_i64;
                    } else {
                        return 252_i64;
                    }
                } else if index < 170_i64 {
                    return 229_i64;
                } else {
                    return 215_i64;
                }
            } else if index < 173_i64 {
                if index < 172_i64 {
                    return 179_i64;
                } else {
                    return 123_i64;
                }
            } else if index < 174_i64 {
                return 246_i64;
            } else {
                return 241_i64;
            }
        } else if index < 183_i64 {
            if index < 179_i64 {
                if index < 177_i64 {
                    if index < 176_i64 {
                        return 255_i64;
                    } else {
                        return 227_i64;
                    }
                } else if index < 178_i64 {
                    return 219_i64;
                } else {
                    return 171_i64;
                }
            } else if index < 181_i64 {
                if index < 180_i64 {
                    return 75_i64;
                } else {
                    return 150_i64;
                }
            } else if index < 182_i64 {
                return 49_i64;
            } else {
                return 98_i64;
            }
        } else if index < 187_i64 {
            if index < 185_i64 {
                if index < 184_i64 {
                    return 196_i64;
                } else {
                    return 149_i64;
                }
            } else if index < 186_i64 {
                return 55_i64;
            } else {
                return 110_i64;
            }
        } else if index < 189_i64 {
            if index < 188_i64 {
                return 220_i64;
            } else {
                return 165_i64;
            }
        } else if index < 190_i64 {
            return 87_i64;
        } else {
            return 174_i64;
        }
    } else if index < 223_i64 {
        if index < 207_i64 {
            if index < 199_i64 {
                if index < 195_i64 {
                    if index < 193_i64 {
                        if index < 192_i64 {
                            return 65_i64;
                        } else {
                            return 130_i64;
                        }
                    } else if index < 194_i64 {
                        return 25_i64;
                    } else {
                        return 50_i64;
                    }
                } else if index < 197_i64 {
                    if index < 196_i64 {
                        return 100_i64;
                    } else {
                        return 200_i64;
                    }
                } else if index < 198_i64 {
                    return 141_i64;
                } else {
                    return 7_i64;
                }
            } else if index < 203_i64 {
                if index < 201_i64 {
                    if index < 200_i64 {
                        return 14_i64;
                    } else {
                        return 28_i64;
                    }
                } else if index < 202_i64 {
                    return 56_i64;
                } else {
                    return 112_i64;
                }
            } else if index < 205_i64 {
                if index < 204_i64 {
                    return 224_i64;
                } else {
                    return 221_i64;
                }
            } else if index < 206_i64 {
                return 167_i64;
            } else {
                return 83_i64;
            }
        } else if index < 215_i64 {
            if index < 211_i64 {
                if index < 209_i64 {
                    if index < 208_i64 {
                        return 166_i64;
                    } else {
                        return 81_i64;
                    }
                } else if index < 210_i64 {
                    return 162_i64;
                } else {
                    return 89_i64;
                }
            } else if index < 213_i64 {
                if index < 212_i64 {
                    return 178_i64;
                } else {
                    return 121_i64;
                }
            } else if index < 214_i64 {
                return 242_i64;
            } else {
                return 249_i64;
            }
        } else if index < 219_i64 {
            if index < 217_i64 {
                if index < 216_i64 {
                    return 239_i64;
                } else {
                    return 195_i64;
                }
            } else if index < 218_i64 {
                return 155_i64;
            } else {
                return 43_i64;
            }
        } else if index < 221_i64 {
            if index < 220_i64 {
                return 86_i64;
            } else {
                return 172_i64;
            }
        } else if index < 222_i64 {
            return 69_i64;
        } else {
            return 138_i64;
        }
    } else if index < 239_i64 {
        if index < 231_i64 {
            if index < 227_i64 {
                if index < 225_i64 {
                    if index < 224_i64 {
                        return 9_i64;
                    } else {
                        return 18_i64;
                    }
                } else if index < 226_i64 {
                    return 36_i64;
                } else {
                    return 72_i64;
                }
            } else if index < 229_i64 {
                if index < 228_i64 {
                    return 144_i64;
                } else {
                    return 61_i64;
                }
            } else if index < 230_i64 {
                return 122_i64;
            } else {
                return 244_i64;
            }
        } else if index < 235_i64 {
            if index < 233_i64 {
                if index < 232_i64 {
                    return 245_i64;
                } else {
                    return 247_i64;
                }
            } else if index < 234_i64 {
                return 243_i64;
            } else {
                return 251_i64;
            }
        } else if index < 237_i64 {
            if index < 236_i64 {
                return 235_i64;
            } else {
                return 203_i64;
            }
        } else if index < 238_i64 {
            return 139_i64;
        } else {
            return 11_i64;
        }
    } else if index < 247_i64 {
        if index < 243_i64 {
            if index < 241_i64 {
                if index < 240_i64 {
                    return 22_i64;
                } else {
                    return 44_i64;
                }
            } else if index < 242_i64 {
                return 88_i64;
            } else {
                return 176_i64;
            }
        } else if index < 245_i64 {
            if index < 244_i64 {
                return 125_i64;
            } else {
                return 250_i64;
            }
        } else if index < 246_i64 {
            return 233_i64;
        } else {
            return 207_i64;
        }
    } else if index < 251_i64 {
        if index < 249_i64 {
            if index < 248_i64 {
                return 131_i64;
            } else {
                return 27_i64;
            }
        } else if index < 250_i64 {
            return 54_i64;
        } else {
            return 108_i64;
        }
    } else if index < 253_i64 {
        if index < 252_i64 {
            return 216_i64;
        } else {
            return 173_i64;
        }
    } else if index < 254_i64 {
        return 71_i64;
    } else {
        return 142_i64;
    }
}

/// Return the GF(256) logarithm table entry for a byte index 0–255, or -1 outside the table.
pub fn qr_gf_log(index: i64) -> i64 {
    if (index < 0_i64) || (index >= 256_i64) {
        return -1_i64;
    }
    if index < 128_i64 {
        if index < 64_i64 {
            if index < 32_i64 {
                if index < 16_i64 {
                    if index < 8_i64 {
                        if index < 4_i64 {
                            if index < 2_i64 {
                                if index < 1_i64 {
                                    return -1_i64;
                                } else {
                                    return 0_i64;
                                }
                            } else if index < 3_i64 {
                                return 1_i64;
                            } else {
                                return 25_i64;
                            }
                        } else if index < 6_i64 {
                            if index < 5_i64 {
                                return 2_i64;
                            } else {
                                return 50_i64;
                            }
                        } else if index < 7_i64 {
                            return 26_i64;
                        } else {
                            return 198_i64;
                        }
                    } else if index < 12_i64 {
                        if index < 10_i64 {
                            if index < 9_i64 {
                                return 3_i64;
                            } else {
                                return 223_i64;
                            }
                        } else if index < 11_i64 {
                            return 51_i64;
                        } else {
                            return 238_i64;
                        }
                    } else if index < 14_i64 {
                        if index < 13_i64 {
                            return 27_i64;
                        } else {
                            return 104_i64;
                        }
                    } else if index < 15_i64 {
                        return 199_i64;
                    } else {
                        return 75_i64;
                    }
                } else if index < 24_i64 {
                    if index < 20_i64 {
                        if index < 18_i64 {
                            if index < 17_i64 {
                                return 4_i64;
                            } else {
                                return 100_i64;
                            }
                        } else if index < 19_i64 {
                            return 224_i64;
                        } else {
                            return 14_i64;
                        }
                    } else if index < 22_i64 {
                        if index < 21_i64 {
                            return 52_i64;
                        } else {
                            return 141_i64;
                        }
                    } else if index < 23_i64 {
                        return 239_i64;
                    } else {
                        return 129_i64;
                    }
                } else if index < 28_i64 {
                    if index < 26_i64 {
                        if index < 25_i64 {
                            return 28_i64;
                        } else {
                            return 193_i64;
                        }
                    } else if index < 27_i64 {
                        return 105_i64;
                    } else {
                        return 248_i64;
                    }
                } else if index < 30_i64 {
                    if index < 29_i64 {
                        return 200_i64;
                    } else {
                        return 8_i64;
                    }
                } else if index < 31_i64 {
                    return 76_i64;
                } else {
                    return 113_i64;
                }
            } else if index < 48_i64 {
                if index < 40_i64 {
                    if index < 36_i64 {
                        if index < 34_i64 {
                            if index < 33_i64 {
                                return 5_i64;
                            } else {
                                return 138_i64;
                            }
                        } else if index < 35_i64 {
                            return 101_i64;
                        } else {
                            return 47_i64;
                        }
                    } else if index < 38_i64 {
                        if index < 37_i64 {
                            return 225_i64;
                        } else {
                            return 36_i64;
                        }
                    } else if index < 39_i64 {
                        return 15_i64;
                    } else {
                        return 33_i64;
                    }
                } else if index < 44_i64 {
                    if index < 42_i64 {
                        if index < 41_i64 {
                            return 53_i64;
                        } else {
                            return 147_i64;
                        }
                    } else if index < 43_i64 {
                        return 142_i64;
                    } else {
                        return 218_i64;
                    }
                } else if index < 46_i64 {
                    if index < 45_i64 {
                        return 240_i64;
                    } else {
                        return 18_i64;
                    }
                } else if index < 47_i64 {
                    return 130_i64;
                } else {
                    return 69_i64;
                }
            } else if index < 56_i64 {
                if index < 52_i64 {
                    if index < 50_i64 {
                        if index < 49_i64 {
                            return 29_i64;
                        } else {
                            return 181_i64;
                        }
                    } else if index < 51_i64 {
                        return 194_i64;
                    } else {
                        return 125_i64;
                    }
                } else if index < 54_i64 {
                    if index < 53_i64 {
                        return 106_i64;
                    } else {
                        return 39_i64;
                    }
                } else if index < 55_i64 {
                    return 249_i64;
                } else {
                    return 185_i64;
                }
            } else if index < 60_i64 {
                if index < 58_i64 {
                    if index < 57_i64 {
                        return 201_i64;
                    } else {
                        return 154_i64;
                    }
                } else if index < 59_i64 {
                    return 9_i64;
                } else {
                    return 120_i64;
                }
            } else if index < 62_i64 {
                if index < 61_i64 {
                    return 77_i64;
                } else {
                    return 228_i64;
                }
            } else if index < 63_i64 {
                return 114_i64;
            } else {
                return 166_i64;
            }
        } else if index < 96_i64 {
            if index < 80_i64 {
                if index < 72_i64 {
                    if index < 68_i64 {
                        if index < 66_i64 {
                            if index < 65_i64 {
                                return 6_i64;
                            } else {
                                return 191_i64;
                            }
                        } else if index < 67_i64 {
                            return 139_i64;
                        } else {
                            return 98_i64;
                        }
                    } else if index < 70_i64 {
                        if index < 69_i64 {
                            return 102_i64;
                        } else {
                            return 221_i64;
                        }
                    } else if index < 71_i64 {
                        return 48_i64;
                    } else {
                        return 253_i64;
                    }
                } else if index < 76_i64 {
                    if index < 74_i64 {
                        if index < 73_i64 {
                            return 226_i64;
                        } else {
                            return 152_i64;
                        }
                    } else if index < 75_i64 {
                        return 37_i64;
                    } else {
                        return 179_i64;
                    }
                } else if index < 78_i64 {
                    if index < 77_i64 {
                        return 16_i64;
                    } else {
                        return 145_i64;
                    }
                } else if index < 79_i64 {
                    return 34_i64;
                } else {
                    return 136_i64;
                }
            } else if index < 88_i64 {
                if index < 84_i64 {
                    if index < 82_i64 {
                        if index < 81_i64 {
                            return 54_i64;
                        } else {
                            return 208_i64;
                        }
                    } else if index < 83_i64 {
                        return 148_i64;
                    } else {
                        return 206_i64;
                    }
                } else if index < 86_i64 {
                    if index < 85_i64 {
                        return 143_i64;
                    } else {
                        return 150_i64;
                    }
                } else if index < 87_i64 {
                    return 219_i64;
                } else {
                    return 189_i64;
                }
            } else if index < 92_i64 {
                if index < 90_i64 {
                    if index < 89_i64 {
                        return 241_i64;
                    } else {
                        return 210_i64;
                    }
                } else if index < 91_i64 {
                    return 19_i64;
                } else {
                    return 92_i64;
                }
            } else if index < 94_i64 {
                if index < 93_i64 {
                    return 131_i64;
                } else {
                    return 56_i64;
                }
            } else if index < 95_i64 {
                return 70_i64;
            } else {
                return 64_i64;
            }
        } else if index < 112_i64 {
            if index < 104_i64 {
                if index < 100_i64 {
                    if index < 98_i64 {
                        if index < 97_i64 {
                            return 30_i64;
                        } else {
                            return 66_i64;
                        }
                    } else if index < 99_i64 {
                        return 182_i64;
                    } else {
                        return 163_i64;
                    }
                } else if index < 102_i64 {
                    if index < 101_i64 {
                        return 195_i64;
                    } else {
                        return 72_i64;
                    }
                } else if index < 103_i64 {
                    return 126_i64;
                } else {
                    return 110_i64;
                }
            } else if index < 108_i64 {
                if index < 106_i64 {
                    if index < 105_i64 {
                        return 107_i64;
                    } else {
                        return 58_i64;
                    }
                } else if index < 107_i64 {
                    return 40_i64;
                } else {
                    return 84_i64;
                }
            } else if index < 110_i64 {
                if index < 109_i64 {
                    return 250_i64;
                } else {
                    return 133_i64;
                }
            } else if index < 111_i64 {
                return 186_i64;
            } else {
                return 61_i64;
            }
        } else if index < 120_i64 {
            if index < 116_i64 {
                if index < 114_i64 {
                    if index < 113_i64 {
                        return 202_i64;
                    } else {
                        return 94_i64;
                    }
                } else if index < 115_i64 {
                    return 155_i64;
                } else {
                    return 159_i64;
                }
            } else if index < 118_i64 {
                if index < 117_i64 {
                    return 10_i64;
                } else {
                    return 21_i64;
                }
            } else if index < 119_i64 {
                return 121_i64;
            } else {
                return 43_i64;
            }
        } else if index < 124_i64 {
            if index < 122_i64 {
                if index < 121_i64 {
                    return 78_i64;
                } else {
                    return 212_i64;
                }
            } else if index < 123_i64 {
                return 229_i64;
            } else {
                return 172_i64;
            }
        } else if index < 126_i64 {
            if index < 125_i64 {
                return 115_i64;
            } else {
                return 243_i64;
            }
        } else if index < 127_i64 {
            return 167_i64;
        } else {
            return 87_i64;
        }
    } else if index < 192_i64 {
        if index < 160_i64 {
            if index < 144_i64 {
                if index < 136_i64 {
                    if index < 132_i64 {
                        if index < 130_i64 {
                            if index < 129_i64 {
                                return 7_i64;
                            } else {
                                return 112_i64;
                            }
                        } else if index < 131_i64 {
                            return 192_i64;
                        } else {
                            return 247_i64;
                        }
                    } else if index < 134_i64 {
                        if index < 133_i64 {
                            return 140_i64;
                        } else {
                            return 128_i64;
                        }
                    } else if index < 135_i64 {
                        return 99_i64;
                    } else {
                        return 13_i64;
                    }
                } else if index < 140_i64 {
                    if index < 138_i64 {
                        if index < 137_i64 {
                            return 103_i64;
                        } else {
                            return 74_i64;
                        }
                    } else if index < 139_i64 {
                        return 222_i64;
                    } else {
                        return 237_i64;
                    }
                } else if index < 142_i64 {
                    if index < 141_i64 {
                        return 49_i64;
                    } else {
                        return 197_i64;
                    }
                } else if index < 143_i64 {
                    return 254_i64;
                } else {
                    return 24_i64;
                }
            } else if index < 152_i64 {
                if index < 148_i64 {
                    if index < 146_i64 {
                        if index < 145_i64 {
                            return 227_i64;
                        } else {
                            return 165_i64;
                        }
                    } else if index < 147_i64 {
                        return 153_i64;
                    } else {
                        return 119_i64;
                    }
                } else if index < 150_i64 {
                    if index < 149_i64 {
                        return 38_i64;
                    } else {
                        return 184_i64;
                    }
                } else if index < 151_i64 {
                    return 180_i64;
                } else {
                    return 124_i64;
                }
            } else if index < 156_i64 {
                if index < 154_i64 {
                    if index < 153_i64 {
                        return 17_i64;
                    } else {
                        return 68_i64;
                    }
                } else if index < 155_i64 {
                    return 146_i64;
                } else {
                    return 217_i64;
                }
            } else if index < 158_i64 {
                if index < 157_i64 {
                    return 35_i64;
                } else {
                    return 32_i64;
                }
            } else if index < 159_i64 {
                return 137_i64;
            } else {
                return 46_i64;
            }
        } else if index < 176_i64 {
            if index < 168_i64 {
                if index < 164_i64 {
                    if index < 162_i64 {
                        if index < 161_i64 {
                            return 55_i64;
                        } else {
                            return 63_i64;
                        }
                    } else if index < 163_i64 {
                        return 209_i64;
                    } else {
                        return 91_i64;
                    }
                } else if index < 166_i64 {
                    if index < 165_i64 {
                        return 149_i64;
                    } else {
                        return 188_i64;
                    }
                } else if index < 167_i64 {
                    return 207_i64;
                } else {
                    return 205_i64;
                }
            } else if index < 172_i64 {
                if index < 170_i64 {
                    if index < 169_i64 {
                        return 144_i64;
                    } else {
                        return 135_i64;
                    }
                } else if index < 171_i64 {
                    return 151_i64;
                } else {
                    return 178_i64;
                }
            } else if index < 174_i64 {
                if index < 173_i64 {
                    return 220_i64;
                } else {
                    return 252_i64;
                }
            } else if index < 175_i64 {
                return 190_i64;
            } else {
                return 97_i64;
            }
        } else if index < 184_i64 {
            if index < 180_i64 {
                if index < 178_i64 {
                    if index < 177_i64 {
                        return 242_i64;
                    } else {
                        return 86_i64;
                    }
                } else if index < 179_i64 {
                    return 211_i64;
                } else {
                    return 171_i64;
                }
            } else if index < 182_i64 {
                if index < 181_i64 {
                    return 20_i64;
                } else {
                    return 42_i64;
                }
            } else if index < 183_i64 {
                return 93_i64;
            } else {
                return 158_i64;
            }
        } else if index < 188_i64 {
            if index < 186_i64 {
                if index < 185_i64 {
                    return 132_i64;
                } else {
                    return 60_i64;
                }
            } else if index < 187_i64 {
                return 57_i64;
            } else {
                return 83_i64;
            }
        } else if index < 190_i64 {
            if index < 189_i64 {
                return 71_i64;
            } else {
                return 109_i64;
            }
        } else if index < 191_i64 {
            return 65_i64;
        } else {
            return 162_i64;
        }
    } else if index < 224_i64 {
        if index < 208_i64 {
            if index < 200_i64 {
                if index < 196_i64 {
                    if index < 194_i64 {
                        if index < 193_i64 {
                            return 31_i64;
                        } else {
                            return 45_i64;
                        }
                    } else if index < 195_i64 {
                        return 67_i64;
                    } else {
                        return 216_i64;
                    }
                } else if index < 198_i64 {
                    if index < 197_i64 {
                        return 183_i64;
                    } else {
                        return 123_i64;
                    }
                } else if index < 199_i64 {
                    return 164_i64;
                } else {
                    return 118_i64;
                }
            } else if index < 204_i64 {
                if index < 202_i64 {
                    if index < 201_i64 {
                        return 196_i64;
                    } else {
                        return 23_i64;
                    }
                } else if index < 203_i64 {
                    return 73_i64;
                } else {
                    return 236_i64;
                }
            } else if index < 206_i64 {
                if index < 205_i64 {
                    return 127_i64;
                } else {
                    return 12_i64;
                }
            } else if index < 207_i64 {
                return 111_i64;
            } else {
                return 246_i64;
            }
        } else if index < 216_i64 {
            if index < 212_i64 {
                if index < 210_i64 {
                    if index < 209_i64 {
                        return 108_i64;
                    } else {
                        return 161_i64;
                    }
                } else if index < 211_i64 {
                    return 59_i64;
                } else {
                    return 82_i64;
                }
            } else if index < 214_i64 {
                if index < 213_i64 {
                    return 41_i64;
                } else {
                    return 157_i64;
                }
            } else if index < 215_i64 {
                return 85_i64;
            } else {
                return 170_i64;
            }
        } else if index < 220_i64 {
            if index < 218_i64 {
                if index < 217_i64 {
                    return 251_i64;
                } else {
                    return 96_i64;
                }
            } else if index < 219_i64 {
                return 134_i64;
            } else {
                return 177_i64;
            }
        } else if index < 222_i64 {
            if index < 221_i64 {
                return 187_i64;
            } else {
                return 204_i64;
            }
        } else if index < 223_i64 {
            return 62_i64;
        } else {
            return 90_i64;
        }
    } else if index < 240_i64 {
        if index < 232_i64 {
            if index < 228_i64 {
                if index < 226_i64 {
                    if index < 225_i64 {
                        return 203_i64;
                    } else {
                        return 89_i64;
                    }
                } else if index < 227_i64 {
                    return 95_i64;
                } else {
                    return 176_i64;
                }
            } else if index < 230_i64 {
                if index < 229_i64 {
                    return 156_i64;
                } else {
                    return 169_i64;
                }
            } else if index < 231_i64 {
                return 160_i64;
            } else {
                return 81_i64;
            }
        } else if index < 236_i64 {
            if index < 234_i64 {
                if index < 233_i64 {
                    return 11_i64;
                } else {
                    return 245_i64;
                }
            } else if index < 235_i64 {
                return 22_i64;
            } else {
                return 235_i64;
            }
        } else if index < 238_i64 {
            if index < 237_i64 {
                return 122_i64;
            } else {
                return 117_i64;
            }
        } else if index < 239_i64 {
            return 44_i64;
        } else {
            return 215_i64;
        }
    } else if index < 248_i64 {
        if index < 244_i64 {
            if index < 242_i64 {
                if index < 241_i64 {
                    return 79_i64;
                } else {
                    return 174_i64;
                }
            } else if index < 243_i64 {
                return 213_i64;
            } else {
                return 233_i64;
            }
        } else if index < 246_i64 {
            if index < 245_i64 {
                return 230_i64;
            } else {
                return 231_i64;
            }
        } else if index < 247_i64 {
            return 173_i64;
        } else {
            return 232_i64;
        }
    } else if index < 252_i64 {
        if index < 250_i64 {
            if index < 249_i64 {
                return 116_i64;
            } else {
                return 214_i64;
            }
        } else if index < 251_i64 {
            return 244_i64;
        } else {
            return 234_i64;
        }
    } else if index < 254_i64 {
        if index < 253_i64 {
            return 168_i64;
        } else {
            return 80_i64;
        }
    } else if index < 255_i64 {
        return 88_i64;
    } else {
        return 175_i64;
    }
}

/// Map a flattened Shift-JIS lookup index 0–8882 to its stored Unicode value; out-of-range indices return -1.
pub fn qr_sjis(index: i64) -> i64 {
    if (index < 0_i64) || (index >= 8883_i64) {
        return -1_i64;
    }
    let value: i64 = (asset_get_QR_SJIS_PACKED({ let __barry_left: i64 = index; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) >> (({ let __barry_left: i64 = index; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 21_i64)) & 2097151_i64;
    if value == 2097151_i64 {
        return -1_i64;
    }
    return value;
}

/// Map a flattened GB2312 lookup index 0–8177 to its stored Unicode value; out-of-range indices return -1.
pub fn qr_gb2312(index: i64) -> i64 {
    if (index < 0_i64) || (index >= 8178_i64) {
        return -1_i64;
    }
    let value: i64 = (asset_get_QR_GB2312_PACKED({ let __barry_left: i64 = index; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) >> (({ let __barry_left: i64 = index; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 21_i64)) & 2097151_i64;
    if value == 2097151_i64 {
        return -1_i64;
    }
    return value;
}
