// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
/**
 * @file
 * Synchronous ABI16 transport for the native thirteen-family scanner.
 * Include with the default 64-bit platform packing (C11 or C++17). End any
 * reduced packing scope first; do not use /Zp4, -fpack-struct or equivalent.
 * This header checks the layout without changing the caller's packing state.
 * Records contain values, never borrowed pointers. The shared processing contract
 * below defines pointer validity, original-deadline accounting and error clearing;
 * it applies equally to scan, localization and supplied-region decoding.
 */
#ifndef BARRY_H
#define BARRY_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

/** Opaque reusable scratch owner; use and destroy sequentially on its creator thread. */
typedef struct BarryScanner BarryScanner;

/** QR physical subtype IDs; selection uses bit (ID-1). */
enum { BARRY_QR_MODEL_1=1, BARRY_QR_MODEL_2=2, BARRY_QR_MICRO_QR=3 };

/** PDF417 subtype IDs; Full and Compact are both Standard. */
enum { BARRY_PDF417_STANDARD=1, BARRY_PDF417_MICROPDF417=2 };

/** GS1 DataBar selectable physical subtype IDs; distinct from observed layout IDs. */
enum {
    BARRY_DATABAR_SUBTYPE_OMNIDIRECTIONAL=1, BARRY_DATABAR_SUBTYPE_TRUNCATED=2,
    BARRY_DATABAR_SUBTYPE_STACKED=3, BARRY_DATABAR_SUBTYPE_STACKED_OMNIDIRECTIONAL=4,
    BARRY_DATABAR_SUBTYPE_LIMITED=5, BARRY_DATABAR_SUBTYPE_EXPANDED=6,
    BARRY_DATABAR_SUBTYPE_EXPANDED_STACKED=7
};

/** QR evidence; absent values and level encoding are specified below. */
typedef struct BarryQRInfo {
    int32_t version, /**< Version 1..40; zero absent. */
        level, /**< 0=L/1=M/2=Q/3=H/4=detection only; -1 absent. */
        mask, /**< Mask 0..7; -1 absent. */
        corrected_codewords, /**< Corrected codeword count. */
        fnc1; /**< 0 absent, 1 first, 2 second position. */
    int32_t application_indicator, /**< Second-position byte or -1. */
        sequence_index, /**< Zero-based append index or -1. */
        sequence_count, /**< Append count 1..16 or zero. */
        sequence_parity, /**< Append parity byte or -1. */
        subtype; /**< One BARRY_QR_* subtype; zero absent. */
} BarryQRInfo;

/** ECC200 Data Matrix evidence, with independent binary/text availability. */
typedef struct BarryDataMatrixInfo {
    int32_t has_text, /**< Boolean UTF-8 availability, independent of bytes. */
        rows, /**< Symbol rows including border. */
        columns, /**< Symbol columns including border. */
        eci, /**< -1 absent or charset assignment 0..999999. */
        gs1, /**< Boolean first-position FNC1. */
        corrected_codewords, /**< Correction count 0..2178. */
        macro; /**< 0 absent, 5 Macro 05, 6 Macro 06. */
    int32_t sequence_index, /**< Zero-based append index or -1. */
        sequence_count, /**< Append count 2..16 or zero absent. */
        sequence_file_id; /**< Append file ID 1..64516 or -1. */
    int32_t reader_programming, /**< Boolean programming marker. */
        fnc1_position, /**< 0 absent, 1 first, 2 second. */
        application_indicator; /**< Second-position indicator or -1. */
} BarryDataMatrixInfo;

/** One preserved PDF ECI control; controls are ordered by payload byte offset. */
typedef struct BarryPdf417ECI {
    uint32_t offset, /**< Payload byte offset 0..payload_length. */
        control, /**< ECI codeword 925/926/927. */
        assignment; /**< Control-specific assignment range specified below. */
} BarryPdf417ECI;

/** Full/Compact/Micro PDF417 evidence; counted array tails are zero-filled. */
typedef struct BarryPdf417Info {
    int32_t has_text, /**< Boolean UTF-8 availability. */
        variant, /**< 1 full, 2 Compact, 3 Micro; zero absent. */
        rows, /**< Logical row count. */
        columns, /**< Data columns excluding indicators. */
        error_correction_level; /**< Full/Compact 0..8; Micro/absent -1. */
    int32_t error_correction_codewords, /**< Parity count. */
        corrected_codewords, /**< Correction count at most parity count. */
        eci, /**< Last charset assignment or -1. */
        reader_initialization; /**< Boolean initialization marker. */
    uint8_t payload[4096]; /**< Authoritative binary payload; NUL is ordinary data. */
    uint32_t payload_length; /**< Valid payload bytes, 0..4096. */
    BarryPdf417ECI eci_controls[928]; /**< Ordered ECI controls, no pointers. */
    uint32_t eci_control_count; /**< Valid ECI entries, 0..928. */
    int32_t macro_segment_index, /**< Macro index 0..99998 or -1. */
        macro_last_segment; /**< Boolean last-segment flag. */
    char macro_file_id[2785]; /**< Counted ASCII numeric groups, zero-terminated tail. */
    uint32_t macro_file_id_length; /**< Zero absent, otherwise 3..2784 bytes. */
    uint16_t macro_optional_fields[928]; /**< Raw optional Macro codewords 0..928. */
    uint32_t macro_optional_count; /**< Valid optional codewords, 0..928. */
} BarryPdf417Info;

/** One Aztec charset assignment at a counted payload byte offset. */
typedef struct BarryAztecECI {
    uint32_t offset, /**< Payload byte offset 0..payload_length. */
        assignment; /**< Charset assignment 0..999999. */
} BarryAztecECI;

/** Ordinary Compact/Full Aztec evidence; counted array tails are zero-filled. */
typedef struct BarryAztecInfo {
    uint8_t payload[8192]; /**< Exact payload followed immediately by any append ID. */
    uint32_t payload_length, /**< Count of authoritative payload bytes. */
        sequence_id_length, /**< Count of append ID bytes; sum of both counts <=8192. */
        has_text, /**< Boolean UTF-8 availability. */
        compact, /**< Boolean Compact (otherwise Full). */
        layers, /**< Compact 1..4, Full 1..32. */
        data_codewords, /**< Number of data codewords in the symbol. */
        corrected_codewords, /**< Payload-stream correction count. */
        mode_corrected_codewords, /**< Mode-message correction count. */
        eci_count, /**< Number of ordered ECI controls, at most 1664. */
        gs1, /**< Boolean first-position FNC1. */
        reader_initialization; /**< Boolean initialization marker; not a command. */
    int32_t sequence_index; /**< Zero-based structured append index, or -1. */
    uint32_t sequence_count; /**< Structured append count 2..26, or zero. */
    BarryAztecECI eci_controls[1664]; /**< Ordered by nondecreasing offset. */
} BarryAztecInfo;

/** One MaxiCode charset assignment at a counted message byte offset. */
typedef struct BarryMaxiCodeECI {
    uint32_t offset, /**< Message byte offset 0..payload_length. */
        assignment; /**< Charset assignment 0..999999. */
} BarryMaxiCodeECI;

/** Counted MaxiCode data and carrier metadata; unused array tails are zero. */
typedef struct BarryMaxiCodeInfo {
    uint8_t payload[144]; /**< Authoritative message octets, not a C string. */
    uint32_t payload_length, /**< Number of message octets. */
        has_text, /**< Boolean UTF-8 availability (may be empty). */
        mode, /**< Modes 2 through 6; mode 6 data is inert. */
        postal_code_length; /**< Zero outside modes 2 and 3. */
    uint8_t postal_code[9]; /**< Counted ASCII including leading zeroes or spaces. */
    uint8_t country_code[3]; /**< Three ASCII digits when mode is 2 or 3. */
    uint8_t service_class[3]; /**< Three ASCII digits when mode is 2 or 3. */
    uint32_t primary_corrected_codewords, /**< Changed six-bit words in the primary block. */
        secondary_corrected_codewords; /**< Changed words across both secondary blocks. */
    int32_t sequence_index; /**< Zero-based append index, or -1. */
    uint32_t sequence_count, /**< Append count 2..8, or zero. */
        eci_count; /**< Counted ECI entries, at most 144. */
    BarryMaxiCodeECI eci_controls[144]; /**< Ordered by nondecreasing offset. */
} BarryMaxiCodeInfo;

/** Physical GS1 DataBar primary layout, independent of upper type. */
enum {
    BARRY_DATABAR_OMNIDIRECTIONAL_OR_TRUNCATED=1,
    BARRY_DATABAR_STACKED=2,
    BARRY_DATABAR_STACKED_OMNIDIRECTIONAL=3,
    BARRY_DATABAR_LIMITED=4,
    BARRY_DATABAR_EXPANDED=5,
    BARRY_DATABAR_EXPANDED_STACKED=6,
    BARRY_DATABAR_STACKED_UNSPECIFIED=7
};

/** Verified primary linkage states and separate transmission identifiers. */
enum {
    BARRY_DATABAR_STANDALONE=0, BARRY_DATABAR_LINKED_UNREAD=1,
    BARRY_DATABAR_CC_A=2, BARRY_DATABAR_CC_B=3,
    BARRY_DATABAR_PACKET_E1=1, BARRY_DATABAR_PACKET_E2=2,
    BARRY_DATABAR_MAX_PACKETS=54, BARRY_DATABAR_MAX_PACKET_BYTES=384
};

/** Counted range of bytes in the barcode's packed extra-transmission bank. */
typedef struct BarryDataBarPacketSpan {
    uint16_t offset, length; /**< Byte offset and count. */
    uint8_t identifier; /**< BARRY_DATABAR_PACKET_E1 or BARRY_DATABAR_PACKET_E2. */
    uint8_t reserved; /**< Zero. */
} BarryDataBarPacketSpan;

/** GS1 DataBar linkage, primary/secondary text ranges and extra transmissions. */
typedef struct BarryDataBarInfo {
    uint8_t layout, data_rows, linkage, packet_count;
    uint16_t primary_length, secondary_offset; /**< Count and offset in BarryBarcode.text. */
    uint16_t packet_bytes_length, reserved;
    BarryDataBarPacketSpan packets[BARRY_DATABAR_MAX_PACKETS]; /**< Ordered; unused slots zero. */
    uint8_t packet_bytes[BARRY_DATABAR_MAX_PACKET_BYTES]; /**< Exact bytes; unused tail zero. */
} BarryDataBarInfo;

/** One DotCode charset assignment at a counted payload byte offset. */
typedef struct BarryDotCodeECI {
    uint32_t offset, /**< Byte offset 0..payload_length, nondecreasing. */
        assignment; /**< ECI assignment 0..811799. */
} BarryDotCodeECI;

/** Counted AIM DotCode bytes and metadata; unused array tails are zero. */
typedef struct BarryDotCodeInfo {
    uint8_t payload[3685]; /**< Exact message octets, not a C string. */
    uint8_t macro_format[2]; /**< Two ASCII digits, or two zero bytes when absent. */
    uint32_t payload_length, /**< Number of payload bytes. */
        has_text, /**< Boolean strict text availability, even if text is empty. */
        rows, /**< Canonical logical dot grid height, odd, excluding quiet support. */
        columns, /**< Canonical logical dot grid width, even, excluding quiet support. */
        mask, /**< Applied arithmetic mask, 0..3. */
        corrected_codewords, /**< Changed codewords, bounded by the symbol's parity. */
        gs1, /**< Boolean GS1 mode. */
        reader_programming, /**< Boolean programming marker; not a command. */
        sequence_index, /**< One-based structured-append part, or zero when absent. */
        sequence_count, /**< Structured-append count 2..35, or zero when absent. */
        eci_count; /**< Counted ECI entries, at most 735. */
    BarryDotCodeECI eci_controls[735]; /**< Ordered ECI changes; equal offsets permitted. */
} BarryDotCodeInfo;

/** EAN/UPC subtype IDs; the nested subtype mask uses bit (ID-1). */
enum {
    BARRY_EAN_UPC_EAN_13=1,
    BARRY_EAN_UPC_EAN_8=2,
    BARRY_EAN_UPC_UPC_A=3,
    BARRY_EAN_UPC_UPC_E=4
};

/** Supplement policy for all selected EAN/UPC subtypes; decoding only. */
enum {
    BARRY_EAN_UPC_IGNORE=0,
    BARRY_EAN_UPC_READ_IF_FOUND=1,
    BARRY_EAN_UPC_REQUIRE_2=2,
    BARRY_EAN_UPC_REQUIRE_5=3,
    BARRY_EAN_UPC_REQUIRE_2_OR_5=4
};

/** Counted EAN/UPC metadata; the supplement is a suffix of BarryBarcode.text. */
typedef struct BarryEanUpcInfo {
    uint8_t subtype; /**< One BARRY_EAN_UPC_EAN_* or BARRY_EAN_UPC_UPC_* ID. */
    uint8_t supplement_length; /**< Zero absent; otherwise 2 or 5 ASCII digits. */
} BarryEanUpcInfo;

/** ITF subtype IDs; the nested subtype mask uses bit (ID-1). */
enum {
    BARRY_ITF_STANDARD=1,
    BARRY_ITF_IATA_2_OF_5=2,
    BARRY_ITF_ITF_14=3
};

/** Exact physical ITF subtype, independent of selected subtypes and length bounds. */
typedef struct BarryItfInfo {
    uint8_t subtype; /**< One BARRY_ITF_* subtype ID above. */
} BarryItfInfo;

/** ECI assignment at a byte offset; equal and trailing offsets are permitted. */
typedef struct BarryHanXinECI {
    uint16_t offset;
    uint32_t assignment; /**< ECI assignment 0..999999. */
} BarryHanXinECI;

/** Counted Han Xin interoperability-profile evidence; array tails are zero. */
typedef struct BarryHanXinInfo {
    uint8_t payload[7827]; /**< Exact payload octets. */
    uint32_t payload_length,
        has_text, /**< Boolean strict text availability, even for empty text. */
        version, /**< 1..84. */
        level, /**< 1..4. */
        mask, /**< 0..3. */
        corrected_codewords, /**< Number of changed payload-block codewords. */
        gs1, /**< Boolean GS1 framing; no ECI controls in GS1. */
        eci_count; /**< Counted ECI entries, at most 2176. */
    BarryHanXinECI eci_controls[2176];
} BarryHanXinInfo;

/** Independent decoded record. No member aliases scanner scratch or input pixels. */
typedef struct BarryBarcode {
    char text[13057]; /**< Counted UTF-8 plus zero tail; may contain interior NUL. */
    uint32_t text_length; /**< UTF-8 byte count up to 13056 for Han Xin; other family limits are unchanged. */
    uint32_t symbology; /**< Exact BARRY_* format ID, not a format bitmask. */
    uint32_t left, /**< Clipped inclusive left pixel coordinate. */
        top, /**< Clipped inclusive top pixel coordinate. */
        right, /**< Clipped exclusive right pixel coordinate. */
        bottom; /**< Clipped exclusive bottom pixel coordinate. */
    double corners[8]; /**< Unclipped x,y pairs, clockwise from minimum (y,x). */
    uint32_t votes, /**< Physical-line votes; matrix formats use one. */
        scanlines; /**< Tested linear lines up to 21; matrix formats zero. */
    double fit_error; /**< Finite nonnegative dimensionless recognition residual. */
    BarryQRInfo qr_info; /**< QR evidence, otherwise the absent sentinel below. */
    uint8_t dm_payload[4096]; /**< Exact Data Matrix bytes; unused tail zero. */
    uint32_t dm_payload_length; /**< Counted Data Matrix bytes 0..4096. */
    BarryDataMatrixInfo dm_info; /**< Data Matrix evidence or absent sentinel. */
    union {
        BarryPdf417Info pdf417_info; /**< Active for BARRY_PDF417; absent sentinel for IDs 5..7, 10 and 11. */
        BarryAztecInfo aztec_info; /**< Active only for BARRY_AZTEC. */
        BarryMaxiCodeInfo maxicode_info; /**< Active only for BARRY_MAXICODE. */
        BarryDataBarInfo data_bar_info; /**< Active only for BARRY_GS1_DATABAR. */
        BarryDotCodeInfo dotcode_info; /**< Active only for BARRY_DOTCODE. */
        BarryEanUpcInfo ean_upc_info; /**< Active only for BARRY_EAN_UPC. */
        BarryItfInfo itf_info; /**< Active only for BARRY_ITF. */
        BarryHanXinInfo han_xin_info; /**< Active only for BARRY_HAN_XIN. */
    };
} BarryBarcode;

/** Geometry record; supplied decoding reads only corners, never these bounds. */
typedef struct BarryRegion {
    uint32_t left, /**< Output inclusive clipped left pixel coordinate. */
        top, /**< Output inclusive clipped top pixel coordinate. */
        right, /**< Output exclusive clipped right pixel coordinate. */
        bottom; /**< Output exclusive clipped bottom pixel coordinate. */
    double corners[8]; /**< Eight finite x,y values; input must form a convex quad. */
} BarryRegion;

/** Actual shared-pool allocation and participation, not a speed estimate. */
typedef struct BarryExecutionInfo {
    uint32_t available_cpus, /**< Observed available logical CPU capacity. */
        participant_limit, /**< Caller-inclusive owner allocation. */
        pool_helpers; /**< Initialized process-wide helper capacity. */
    uint32_t participants_used, /**< Distinct computation participants this call. */
        peak_participants; /**< Maximum simultaneous participants this call. */
} BarryExecutionInfo;

/** Native format IDs; selection masks use bit (ID-1), not these integers directly. */
enum {
    BARRY_CODE_128=5, /**< Code 128, Latin-1 represented as UTF-8. */
    BARRY_CODE_39=6, /**< Basic Code 39, no Full ASCII expansion. */
    BARRY_CODE_93=7, /**< Code 93 ASCII, including controls. */
    BARRY_QR_CODE=10, /**< QR Model 1, Model 2 and Micro QR. */
    BARRY_DATA_MATRIX=11, /**< ECC200 Data Matrix with binary evidence. */
    BARRY_PDF417=12, /**< Full, Compact and Micro PDF417. ID 13 is retired. */
    BARRY_AZTEC=14, /**< Ordinary Compact and Full Aztec Code, not Runes. */
    BARRY_MAXICODE=15, /**< MaxiCode modes 2..6, including inert scanner-programming data. */
    BARRY_GS1_DATABAR=16, /**< GS1 DataBar and its linked CC-A/CC-B components. */
    BARRY_DOTCODE=17, /**< AIM DotCode, including GS1 mode. */
    BARRY_EAN_UPC=18, /**< EAN-13, EAN-8, UPC-A and UPC-E; see BarryEanUpcInfo. */
    BARRY_ITF=19, /**< Standard ITF, IATA 2 of 5 and ITF-14; see BarryItfInfo. */
    BARRY_HAN_XIN=20 /**< Han Xin Code interoperability profile. */
};

/** By-value request selection. All ten words are validated before processing. */
typedef struct BarrySymbologySelection {
    uint32_t enabled; /**< Family mask. Zero selects no families. */
    uint32_t ean_upc_subtypes; /**< Subtype mask. Zero excludes EAN/UPC work. */
    uint32_t supplement_policy; /**< A BARRY_EAN_UPC_* supplement policy. */
    uint32_t itf_subtypes; /**< Subtype mask. Zero excludes ITF work. */
    int32_t itf_min_length; /**< Inclusive minimum digit count; zero is unrestricted. */
    int32_t itf_max_length; /**< Inclusive maximum digit count; -1 is unbounded. */
    uint32_t qr_subtypes; /**< QR subtype mask. Zero excludes QR work. */
    uint32_t pdf417_subtypes; /**< PDF417 subtype mask. Zero excludes PDF417 work. */
    uint32_t databar_subtypes; /**< DataBar subtype mask. Zero excludes DataBar work. */
    uint32_t databar_read_linked_component; /**< 1 reads linked payloads; 0 keeps the primary only. */
} BarrySymbologySelection;

/* Independent ABI16 constants, not sizes inferred from the current declarations.
 * The runtime probes cannot tell if a caller allocated an undersized array. */
#ifdef __cplusplus
#define BARRY_LAYOUT_ASSERT static_assert
#define BARRY_ALIGNOF alignof
#else
#define BARRY_LAYOUT_ASSERT _Static_assert
#define BARRY_ALIGNOF _Alignof
#endif
#define BARRY_LAYOUT(type, bytes, alignment) \
    BARRY_LAYOUT_ASSERT(sizeof(type) == (bytes) && BARRY_ALIGNOF(type) == (alignment), \
                        "Barry ABI16 layout: " #type " requires default 64-bit packing")
#define BARRY_OFFSET(type, member, bytes) \
    BARRY_LAYOUT_ASSERT(offsetof(type, member) == (bytes), \
                        "Barry ABI16 layout: wrong offset of " #type "." #member)

BARRY_LAYOUT_ASSERT(sizeof(void *) == 8, "Barry ABI16 requires a 64-bit process");
BARRY_LAYOUT(BarryQRInfo, 40, 4);
BARRY_OFFSET(BarryQRInfo, sequence_parity, 32);
BARRY_OFFSET(BarryQRInfo, subtype, 36);
BARRY_LAYOUT(BarryDataMatrixInfo, 52, 4);
BARRY_OFFSET(BarryDataMatrixInfo, has_text, 0);
BARRY_OFFSET(BarryDataMatrixInfo, application_indicator, 48);
BARRY_LAYOUT(BarryPdf417ECI, 12, 4);
BARRY_OFFSET(BarryPdf417ECI, assignment, 8);
BARRY_LAYOUT(BarryPdf417Info, 19936, 4);
BARRY_OFFSET(BarryPdf417Info, payload, 36);
BARRY_OFFSET(BarryPdf417Info, payload_length, 4132);
BARRY_OFFSET(BarryPdf417Info, eci_controls, 4136);
BARRY_OFFSET(BarryPdf417Info, eci_control_count, 15272);
BARRY_OFFSET(BarryPdf417Info, macro_file_id, 15284);
BARRY_OFFSET(BarryPdf417Info, macro_file_id_length, 18072);
BARRY_OFFSET(BarryPdf417Info, macro_optional_fields, 18076);
BARRY_OFFSET(BarryPdf417Info, macro_optional_count, 19932);
BARRY_LAYOUT(BarryAztecECI, 8, 4);
BARRY_OFFSET(BarryAztecECI, assignment, 4);
BARRY_LAYOUT(BarryAztecInfo, 21556, 4);
BARRY_OFFSET(BarryAztecInfo, payload_length, 8192);
BARRY_OFFSET(BarryAztecInfo, sequence_id_length, 8196);
BARRY_OFFSET(BarryAztecInfo, has_text, 8200);
BARRY_OFFSET(BarryAztecInfo, eci_controls, 8244);
BARRY_LAYOUT(BarryMaxiCodeECI, 8, 4);
BARRY_OFFSET(BarryMaxiCodeECI, assignment, 4);
BARRY_LAYOUT(BarryMaxiCodeInfo, 1348, 4);
BARRY_OFFSET(BarryMaxiCodeInfo, payload_length, 144);
BARRY_OFFSET(BarryMaxiCodeInfo, postal_code, 160);
BARRY_OFFSET(BarryMaxiCodeInfo, primary_corrected_codewords, 176);
BARRY_OFFSET(BarryMaxiCodeInfo, eci_controls, 196);
BARRY_LAYOUT(BarryDataBarPacketSpan, 6, 2);
BARRY_OFFSET(BarryDataBarPacketSpan, identifier, 4);
BARRY_LAYOUT(BarryDataBarInfo, 720, 2);
BARRY_OFFSET(BarryDataBarInfo, packets, 12);
BARRY_OFFSET(BarryDataBarInfo, packet_bytes, 336);
BARRY_LAYOUT(BarryDotCodeECI, 8, 4);
BARRY_OFFSET(BarryDotCodeECI, assignment, 4);
BARRY_LAYOUT(BarryDotCodeInfo, 9612, 4);
BARRY_OFFSET(BarryDotCodeInfo, macro_format, 3685);
BARRY_OFFSET(BarryDotCodeInfo, payload_length, 3688);
BARRY_OFFSET(BarryDotCodeInfo, eci_controls, 3732);
BARRY_LAYOUT(BarryEanUpcInfo, 2, 1);
BARRY_OFFSET(BarryEanUpcInfo, supplement_length, 1);
BARRY_LAYOUT(BarryItfInfo, 1, 1);
BARRY_OFFSET(BarryItfInfo, subtype, 0);
BARRY_LAYOUT(BarryHanXinECI, 8, 4);
BARRY_OFFSET(BarryHanXinECI, assignment, 4);
BARRY_LAYOUT(BarryHanXinInfo, 25268, 4);
BARRY_OFFSET(BarryHanXinInfo, payload_length, 7828);
BARRY_OFFSET(BarryHanXinInfo, eci_controls, 7860);

BARRY_LAYOUT(BarryBarcode, 42632, 8);
BARRY_OFFSET(BarryBarcode, text, 0);
BARRY_OFFSET(BarryBarcode, text_length, 13060);
BARRY_OFFSET(BarryBarcode, symbology, 13064);
BARRY_OFFSET(BarryBarcode, left, 13068);
BARRY_OFFSET(BarryBarcode, bottom, 13080);
BARRY_OFFSET(BarryBarcode, corners, 13088);
BARRY_OFFSET(BarryBarcode, votes, 13152);
BARRY_OFFSET(BarryBarcode, fit_error, 13160);
BARRY_OFFSET(BarryBarcode, qr_info, 13168);
BARRY_OFFSET(BarryBarcode, dm_payload, 13208);
BARRY_OFFSET(BarryBarcode, dm_payload_length, 17304);
BARRY_OFFSET(BarryBarcode, dm_info, 17308);
BARRY_OFFSET(BarryBarcode, pdf417_info, 17360);
BARRY_OFFSET(BarryBarcode, aztec_info, 17360);
BARRY_OFFSET(BarryBarcode, maxicode_info, 17360);
BARRY_OFFSET(BarryBarcode, data_bar_info, 17360);
BARRY_OFFSET(BarryBarcode, dotcode_info, 17360);
BARRY_OFFSET(BarryBarcode, ean_upc_info, 17360);
BARRY_OFFSET(BarryBarcode, itf_info, 17360);
BARRY_OFFSET(BarryBarcode, han_xin_info, 17360);
BARRY_LAYOUT(BarryRegion, 80, 8);
BARRY_OFFSET(BarryRegion, corners, 16);
BARRY_LAYOUT(BarryExecutionInfo, 20, 4);
BARRY_OFFSET(BarryExecutionInfo, participants_used, 12);
BARRY_OFFSET(BarryExecutionInfo, peak_participants, 16);
BARRY_LAYOUT(BarrySymbologySelection, 40, 4);
BARRY_OFFSET(BarrySymbologySelection, enabled, 0);
BARRY_OFFSET(BarrySymbologySelection, ean_upc_subtypes, 4);
BARRY_OFFSET(BarrySymbologySelection, supplement_policy, 8);
BARRY_OFFSET(BarrySymbologySelection, itf_subtypes, 12);
BARRY_OFFSET(BarrySymbologySelection, itf_min_length, 16);
BARRY_OFFSET(BarrySymbologySelection, itf_max_length, 20);
BARRY_OFFSET(BarrySymbologySelection, qr_subtypes, 24);
BARRY_OFFSET(BarrySymbologySelection, pdf417_subtypes, 28);
BARRY_OFFSET(BarrySymbologySelection, databar_subtypes, 32);
BARRY_OFFSET(BarrySymbologySelection, databar_read_linked_component, 36);

#undef BARRY_OFFSET
#undef BARRY_LAYOUT
#undef BARRY_ALIGNOF
#undef BARRY_LAYOUT_ASSERT

/** All thirteen families and their subtypes; read linked components; no supplement search or digit bounds. */
static inline BarrySymbologySelection barry_symbology_selection_default(void) {
    const BarrySymbologySelection selection = {0xfee70u, 0xfu, BARRY_EAN_UPC_IGNORE, 0x7u, 0, -1, 0x7u, 0x3u, 0x7fu, 1u};
    return selection;
}

/** Borrow validated Han Xin evidence, or return NULL for a foreign tag or malformed record.
 * Verify the runtime ABI first. Keep the record alive and unchanged while borrowing.
 */
const BarryHanXinInfo *barry_barcode_han_xin(const BarryBarcode *record);

/** Typed selection for consumers that cannot address anonymous union members. */
static inline const BarryPdf417Info *barry_barcode_pdf417(const BarryBarcode *record) {
    return record != NULL && record->symbology == BARRY_PDF417 ? &record->pdf417_info : NULL;
}
/** Borrow the active Aztec detail, or return NULL for NULL or another family.
 * Pass a readable result after verifying the runtime probes. This selects by tag,
 * not by validating payloads. Keep the record alive and unchanged while borrowing;
 * the pointer survives scanner closure but not result-buffer reuse.
 */
static inline const BarryAztecInfo *barry_barcode_aztec(const BarryBarcode *record) {
    return record != NULL && record->symbology == BARRY_AZTEC ? &record->aztec_info : NULL;
}

/** Return the active counted MaxiCode evidence, or NULL for a foreign tag or invalid record.
 * As with the other accessors, callers must verify the runtime probes first.
 */
static inline const BarryMaxiCodeInfo *barry_barcode_maxicode(const BarryBarcode *record) {
    if (record == NULL || record->symbology != BARRY_MAXICODE) return NULL;
    const BarryMaxiCodeInfo *info = &record->maxicode_info;
    if (info->mode < 2 || info->mode > 6 || info->payload_length > sizeof(info->payload)
        || info->eci_count > 144 || info->has_text > 1 || (!info->has_text && record->text_length)
        || record->text_length > 288 || record->votes != 1 || record->scanlines != 0
        || info->primary_corrected_codewords > 10
        || info->secondary_corrected_codewords > (info->mode == 5 ? 56u : 40u)) return NULL;
    if (info->sequence_count == 0) {
        if (info->sequence_index != -1) return NULL;
    } else if (info->sequence_count < 2 || info->sequence_count > 8 || info->sequence_index < 0
               || (uint32_t)info->sequence_index >= info->sequence_count) return NULL;
    if (info->mode <= 3) {
        if (info->mode == 2 ? (info->postal_code_length == 0 || info->postal_code_length > 9)
                            : info->postal_code_length != 6) return NULL;
        for (uint32_t i = 0; i < info->postal_code_length; ++i) {
            uint8_t c = info->postal_code[i];
            if (info->mode == 2 ? (c < '0' || c > '9')
                                : !(c == ' ' || (c >= 34 && c <= 58) || (c >= 'A' && c <= 'Z'))) return NULL;
        }
        for (uint32_t i = 0; i < 3; ++i)
            if (info->country_code[i] < '0' || info->country_code[i] > '9'
                || info->service_class[i] < '0' || info->service_class[i] > '9') return NULL;
    } else if (info->postal_code_length != 0) return NULL;
    uint32_t previous = 0;
    for (uint32_t i = 0; i < info->eci_count; ++i) {
        const BarryMaxiCodeECI *e = &info->eci_controls[i];
        if (e->offset < previous || e->offset > info->payload_length || e->assignment > 999999
            || (info->has_text && e->assignment != 3 && e->assignment != 26)) return NULL;
        previous = e->offset;
    }
    return info;
}

/** Validated pointer to the active DataBar evidence; otherwise NULL.
 * A non-NULL argument must be a readable native record, with initialized DataBar
 * fields and arrays for ID 16. Keep the record immutable and live while using
 * the pointer; it does not alias scanner scratch.
 */
const BarryDataBarInfo *barry_barcode_data_bar(const BarryBarcode *record);

/** Validated pointer to the active DotCode evidence; otherwise NULL.
 * A non-NULL argument must be a readable native record, with initialized DotCode
 * fields and arrays for ID 17. Keep the record immutable and live while using
 * the pointer; it does not alias scanner scratch.
 */
const BarryDotCodeInfo *barry_barcode_dotcode(const BarryBarcode *record);

/** Validated pointer to active EAN/UPC evidence, or NULL for a foreign tag
 * or invalid counted text or metadata. The supplement is the final
 * supplement_length digits of text[0..text_length).
 * A non-NULL argument must be an aligned readable record, with initialized
 * EAN/UPC metadata and counted text for ID 18. Keep the record immutable
 * and live while using the pointer; it does not alias scanner scratch.
 */
const BarryEanUpcInfo *barry_barcode_ean_upc(const BarryBarcode *record);

/** Validated pointer to active ITF evidence, or NULL for a foreign tag or
 * invalid subtype or counted text. A non-NULL argument must be an aligned
 * readable native record with initialized ITF metadata and counted text for
 * ID 19. Keep the record immutable and live while using the pointer; it does
 * not alias scanner scratch.
 */
const BarryItfInfo *barry_barcode_itf(const BarryBarcode *record);

/** Successful-operation stop reasons; only COMPLETE sets out_complete to one. */
enum {
    BARRY_LOCALIZATION_COMPLETE=0, /**< Configured passes finished, not exhaustive coverage. */
    BARRY_LOCALIZATION_DEADLINE=1, /**< Original duration expired; finished records retained. */
    BARRY_LOCALIZATION_REGION_LIMIT=2, /**< Another distinct region exceeds capacity; equality alone does not. */
    BARRY_LOCALIZATION_WORK_LIMIT=3 /**< Internal bounded-work limit reached. */
};
/** Transport status; deadline/region/work stops are OK, not transport failures. */
enum { BARRY_OK=0, /**< Successful operation, possibly partial; inspect stop reason. */
    BARRY_INVALID_ARGUMENT=1, /**< Invalid input; ordinary errors do not poison. */
    BARRY_OUTPUT_TOO_SMALL=2, /**< Preflight capacity failure; no records written. */
    BARRY_INTERNAL_ERROR=3, /**< Contained internal failure; processing poisons owner. */
    BARRY_UNSUPPORTED_SYMBOLOGY=4 /**< Known but unavailable requested format. */
};

/** Check version 16, options6 and supported families before processing.
 * ABI16 extends the record; the by-value options layout is unchanged.
 */
uint32_t barry_abi_version(void);
/** Return options contract 6; probe before interpreting option values. */
uint32_t barry_options_contract_version(void);
/** Return family mask 0xfee70. IDs 1..4, 8..9 and 13 are retired. */
uint32_t barry_supported_symbologies(void);

/** Monotonic seconds in the processing exports' original-entry clock domain. */
double barry_clock_now(void);

/** One live, sequential-use, thread-confined scanner per worker. Construction
 * allocates reusable scratch and registers with the process-wide persistent
 * execution pool outside processing clocks, with no inference or image warmup.
 * max_participants=0 uses min(2, available CPUs). Explicit positive values include
 * the caller and may use all available CPUs, but must not exceed that capacity.
 * NULL indicates invalid allocation or construction failure. Free accepts NULL
 * and consumes the handle; no operation or second free may then use it.
 */
BarryScanner *barry_scanner_new(uint32_t max_participants);
/** Consume scanner, drain/release its ownership; NULL is harmless, double free invalid. */
void barry_scanner_free(BarryScanner *scanner);

/** No inference. Reports actual owner allocation/current-call participation.
 * scanner is live/exclusive; execution is mandatory, aligned, writable and
 * disjoint from the handle. Independently valid execution is cleared on error.
 * Closing one owner does not invalidate another owner's shared-pool lifetime.
 */
int32_t barry_scanner_execution_info(const BarryScanner *scanner,
    BarryExecutionInfo *execution);

/** Shared contracts for all three synchronous operations below:
 *
 * Image: width/height are 1..65535, with at most 100,000,000 pixels; stride is
 * at least width. data_len covers (height-1)*stride+width, overflow-safely.
 * Padding after the final row is not required. Input bytes remain immutable
 * and are borrowed only until return; no image pointer or scratch escapes.
 * budget_ms is uint64 milliseconds: 0 is Unlimited, all positive representable
 * values are finite durations, including values above 1000; never narrowed.
 * Scan/localization max_regions is 1..128.
 * selection.enabled uses family bit (ID-1): 0xfee70 selects all thirteen
 * families, 0 is empty (validate, clear live state, no search). Bits for IDs
 * 1..4, 8..9 and 13 are retired and invalid. selection.ean_upc_subtypes selects
 * retail subtypes (bit (subtype ID-1); 0xf = all), with supplement_policy
 * applying only to decoding. selection.itf_subtypes selects ITF subtypes
 * (bit (subtype ID-1); 0x7 = all); its digit count bounds are inclusive, with
 * a nonnegative minimum and a maximum of -1 or at least the minimum.
 * QR, PDF417 and GS1 DataBar subtype masks use bit (ID-1), with all-subtype
 * masks 0x7, 0x3 and 0x7f respectively. Ambiguous DataBar layouts may match
 * either compatible requested subtype; evidence still reports the observed layout.
 * A disabled family or empty subtype mask excludes that family's work.
 * Unknown bits/policies or invalid bounds return INVALID_ARGUMENT even if
 * the relevant family is disabled. Any known unsupported family returns
 * UNSUPPORTED_SYMBOLOGY for the entire request, without search or poisoning.
 * Selection gates work and hypotheses before conflicts, not just returned
 * records; it never chooses another model/algorithm or relabels subtypes.
 *
 * original_entry_seconds=0 captures C-export entry before all validation.
 * Otherwise it must be finite, positive and no later than that captured entry;
 * it is used unchanged with the original full budget through return. A wrapper
 * correlates its original invocation via barry_clock_now and its own elapsed
 * duration; it must not pass a rounded remaining budget or turn expiry into 0.
 *
 * Memory safety: scanner must be live, exclusive and created by this library.
 * All nonnull pointers must designate correctly aligned, valid allocations
 * covering their stated lengths. The handle, complete data[0..data_len),
 * supplied regions[0..region_count), out[0..out_capacity), and every required
 * scalar/execution output must be mutually nonoverlapping. All scalar outputs
 * and the final BarryExecutionInfo output are mandatory. out may be NULL only
 * at zero capacity. Address/alignment/overflow checks cannot establish that
 * arbitrary addresses are mapped or writable; this remains the caller's duty.
 * Counted byte sizes must also fit isize::MAX on the target; byte-count or
 * address arithmetic overflow is rejected before slices/references are formed.
 *
 * Independently valid scalar/execution outputs are cleared before validation;
 * null, misaligned, overflowing or overlapping outputs are not written.
 * For otherwise valid arguments, insufficient output capacity returns
 * BARRY_OUTPUT_TOO_SMALL, writes the required capacity to out_count, leaves
 * other scalar outputs zero and writes no records. The required capacity is
 * max_regions for scan/localization and region_count for supplied decoding,
 * not a discovered result count. This preflight happens before any search or
 * persistent scratch/state mutation: allocate once, never rescan for growth.
 * Sufficient capacity performs at most one operation and returns actual count.
 * Errors never publish partial records. A processing BARRY_INTERNAL_ERROR
 * poisons the handle for all operations except barry_scanner_free.
 * All successful calls report actual execution: available_cpus is observed
 * available logical CPU capacity, participant_limit is this owner's caller-inclusive allocation,
 * pool_helpers is initialized process-wide helper capacity, participants_used
 * counts actual distinct computation participants, and peak_participants is
 * actual simultaneous participation. Empty/expired calls reset usage, rather
 * than reporting a preceding image's participation. Helpers are shared among
 * owners, not a private extra pool per scanner.
 *
 * Output: records are copied into caller-provided storage and survive scanner
 * reuse/destruction. Bounds are image-clipped, with exclusive right/bottom.
 * Corners remain finite and unclipped, ordered clockwise in x-right/y-down
 * image coordinates starting at minimum (y,x). Pixel centers are (x+.5,y+.5).
 * Barcode text[0..text_length) is counted UTF-8, at most 13056 bytes for Han Xin
 * and at most 8192 for other families; controls and interior NUL are data,
 * and text[text_length..13057) is zero.
 * EAN_UPC text is exactly 13/8/12/8 ASCII primary digits for EAN-13/EAN-8/
 * UPC-A/UPC-E respectively, followed immediately by 0, 2 or 5 supplement
 * digits. The active ean_upc_info supplies subtype and supplement_length.
 * Attached supplements use one combined decoded quad, not a second record.
 * CODE_128 preserves Latin-1 codepoints, leading zeros and all whitespace,
 * with its unchanged maximum of 256 UTF-8 bytes; linear text is nonempty.
 * CODE_39 has 1..64 literal basic-alphabet characters (including spaces and
 * $%/+; no Full ASCII expansion or optional checksum stripping).
 * CODE_93 has 1..120 ASCII bytes, including NUL and controls.
 * ITF text is exact ASCII digits with leading zeros preserved. STANDARD has
 * 2..128 digits in even-length pairs, excluding checksum-valid 14-digit GTINs.
 * IATA_2_OF_5 has 1..81 digits of either parity; ITF_14 has exactly 14 digits
 * and a valid GTIN Mod10 check digit. The active itf_info supplies subtype.
 * Linear votes count supporting physical lines (2<=votes<=scanlines<=21).
 * QR_CODE uses votes=1, scanlines=0 and may carry empty text. QR metadata has
 * a required subtype, with versions 1..14 for Model 1, 1..40 for Model 2,
 * and 1..4 for Micro QR. Level 0=L/1=M/2=Q/3=H; level 4 is detection only.
 * QR masks are 0..7, or 0..3 for Micro QR. Micro QR has no FNC1 or Structured
 * Append and permits detection only (zero corrections) for M1, L or M for
 * M2/M3, and L, M or Q for M4. Model 1 and Model 2 permit L/M/Q/H.
 * Model 1 has no FNC1 and reports at most 396 corrections; Micro M2 reports
 * at most 5/6 corrections (L/M), M3 6/8 (L/M), and M4 8/10/14 (L/M/Q).
 * fnc1 0=absent/1=first/2=second position. application_indicator is 0..99,
 * 165..190 or 197..222 exactly for fnc1=2, otherwise -1. Append is absent as index=-1,
 * count=0, parity=-1, or count 1..16, index 0..count-1 and parity 0..255.
 * Non-QR qr_info is exactly {0,-1,-1,0,0,-1,-1,0,-1,0}.
 * DATA_MATRIX uses votes=1, scanlines=0, absent qr_info, and dm_info.
 * dm_payload[0..dm_payload_length) contains exact counted bytes (0..4096);
 * bytes after the count are zero. has_text=0 means text_length=0, not empty
 * decoded data. For other formats the DM payload/count are zero and dm_info
 * is {0,0,0,-1,0,0,0,-1,0,-1,0,0,-1}.
 * DM text is interpreted only for supported ECI assignments (0..35 except 14
 * and 19, plus 170); absent ECI permits ASCII-only text. Unsupported ECI
 * preserves binary payload but makes text unavailable. Declared encodings are
 * validated rather than replacement-decoded; malformed text can reject a
 * decode. has_text=1 with text_length=0 is valid available empty text.
 * DM layouts include borders and exclude quiet zones: ECC200 squares 10..144
 * modules and rectangles 8x18, 8x32, 12x26, 12x36, 16x36, 16x48 (rows x columns).
 * Its second-position application_indicator is 66..91, 98..123 or 130..229,
 * otherwise -1; gs1 is true exactly for first-position FNC1.
 * PDF417 (Full/Compact/Micro) uses votes=1, scanlines=0, absent QR/DM
 * evidence, and pdf417_info. Its variant is 1=full, 2=compact, 3=micro;
 * payload[0..payload_length) is authoritative counted bytes (0..4096).
 * has_text and reader_initialization are 0/1; has_text=0 requires empty text.
 * Full/Compact rows are 3..90, columns 1..30, total codewords <=928, correction
 * level 0..8 and correction codewords 2<<level (with room for data/descriptor).
 * Micro uses its catalogued row/column/correction-codeword layout and level=-1.
 * corrected_codewords is 0..error_correction_codewords. eci is the last charset
 * assignment or -1. Each counted ECI control has a nondecreasing byte offset
 * 0..payload_length and control/assignment: 927/0..899, 926/900..810899,
 * 925/810900..811799. Available text permits only charset assignments 3 or 26.
 * macro_segment_index=-1 means absent Macro; otherwise 0..99998, file ID is
 * counted ASCII groups of three decimal digits (each 000..899), last_segment
 * is 0/1 and optional fields are counted codewords 0..928. File ID length is
 * 3..2784; no segmentation/reassembly is performed by this transport.
 * All counted PDF array tails are zero, including the extra file-ID terminator.
 * For IDs 5..7, 10 and 11, pdf417_info is entirely zero except
 * error_correction_level=-1, eci=-1 and macro_segment_index=-1.
 * AZTEC uses votes=1, scanlines=0, absent QR/DM evidence, and aztec_info
 * instead of pdf417_info. Never read the inactive union arm. Its payload
 * and optional structured append ID share one counted byte bank; no append
 * is signaled by index=-1 and count/ID length zero. has_text=0 requires empty
 * text, but does not imply empty bytes. Text uses strict ASCII before ECI,
 * and strict ISO-8859-1/UTF-8 for assignments 3/26. Byte evidence is preserved
 * independently of text. Corrections describe payload/mode separately.
 * MAXICODE uses the same 1/0 matrix evidence, with maxicode_info active.
 * Modes 2/3 expose secondary message only and counted carrier fields; modes
 * 4–6 expose the complete message with absent carrier fields. Counted ECI
 * offsets index message octets. Default text is Latin-1, with ECI 3 and strict
 * UTF-8 ECI 26 supported per segment. Use bytes even when text is unavailable.
 * Mode 6 is never executed. Append parts are returned without reassembly.
 * GS1_DATABAR has 2 <= votes <= scanlines <= 21, measured from the primary.
 * data_bar_info.data_rows counts primary data rows only. Text is ordinary scanner
 * data, with any GS byte preserved. primary_length bounds the primary prefix.
 * secondary_offset is zero for standalone or linked-unread; a verified empty
 * secondary has offset equal to text_length. Additional ]e1/]e2 transmissions
 * are separate exact counted bytes; no scanner identifiers occur in text.
 * HAN_XIN uses votes=1, scanlines=0 and absent QR/Data Matrix details.
 * The active han_xin_info retains exact octets even if strict text is absent.
 * GS1 framing is separate from the payload and cannot accompany ECI; data
 * separators are retained as 0x1D, not interpreted as application identifiers.
 * ECI changes are in arrival order, with equal and trailing offsets allowed.
 * fit_error is a finite nonnegative dimensionless source-recognition residual,
 * not a probability or a QR corrected-codeword count.
 *
 * complete is true exactly for BARRY_LOCALIZATION_COMPLETE, meaning configured
 * passes finished, not exhaustive barcode coverage. Deadline/region/work limits
 * retain only finished records. One original monotonic clock includes boundary
 * validation, search and all output copying. elapsed_ms includes finalization;
 * with an explicit timeout, OS scheduling can exceed budget_ms and finalization
 * can mark a deadline. Unlimited calls still report actual elapsed time and
 * retain region/work limits, but never receive an automatic time cutoff.
 * Every admitted image reader drains on normal/error/expiry/unwind before
 * return: callers may immediately release inputs and reuse output storage.
 * A valid 1-ms call validates all inputs, then returns OK with zero records,
 * complete=0 and stop_reason=DEADLINE, without inference or stale output.
 */

/** Measured ordinary-linear localization and independent structural-family search.
 * Defaults are
 * budget_ms=0 (unlimited), selection=barry_symbology_selection_default(),
 * original_entry_seconds=0,
 * max_regions=32. Explicit timeouts reserve the final
 * 3 ms for finalization and leave time for payload validation after ordinary-
 * linear localization. localization_ms measures the union of active localization
 * intervals across participants, not elapsed time from public entry; validation,
 * preflight and inactive waits are excluded. Supplied decoding reports zero.
 */
int32_t barry_scan_gray(BarryScanner *scanner, const uint8_t *data,
    size_t data_len, uint32_t width, uint32_t height, size_t stride,
    uint64_t budget_ms, BarrySymbologySelection selection, double original_entry_seconds,
    uint32_t max_regions, BarryBarcode *out, size_t out_capacity, size_t *out_count,
    uint8_t *out_complete, uint32_t *out_stop_reason,
    double *out_elapsed_ms, double *out_localization_ms, BarryExecutionInfo *execution);

/** Geometry-only fixed composite localization; never decodes. Usual defaults are
 * budget_ms=0 (unlimited), max_regions=32. Explicit timeouts reserve the final
 * 1 ms for output copying.
 */
int32_t barry_find_regions_gray(BarryScanner *scanner, const uint8_t *data,
    size_t data_len, uint32_t width, uint32_t height, size_t stride,
    uint64_t budget_ms, BarrySymbologySelection selection, double original_entry_seconds,
    uint32_t max_regions, BarryRegion *out, size_t out_capacity, size_t *out_count,
    uint8_t *out_complete, uint32_t *out_stop_reason, double *out_elapsed_ms,
    BarryExecutionInfo *execution);

/** Supplied-region decoding uses reusable scanner decoder scratch and never invokes
 * whole-frame localization. Usual budget is 0 (unlimited); explicit timeouts reserve
 * the final 3 ms for copying. out_localization_ms is always zero.
 * region_count is 0..128. regions may be NULL exactly when region_count==0;
 * zero regions is valid. Every input
 * must contain eight finite corners following a strictly convex perimeter with
 * area greater than 1e-9 square pixels;
 * winding/start are canonicalized. Input bounds are ignored, and outside-image
 * corners are accepted without clamping or replacing the supplied geometry.
 */
int32_t barry_decode_regions_gray(BarryScanner *scanner, const uint8_t *data,
    size_t data_len, uint32_t width, uint32_t height, size_t stride,
    const BarryRegion *regions, size_t region_count, uint64_t budget_ms,
    BarrySymbologySelection selection, double original_entry_seconds,
    BarryBarcode *out, size_t out_capacity, size_t *out_count,
    uint8_t *out_complete, uint32_t *out_stop_reason,
    double *out_elapsed_ms, double *out_localization_ms, BarryExecutionInfo *execution);

#ifdef __cplusplus
}
#endif
#endif
