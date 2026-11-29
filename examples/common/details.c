// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
/* Presentation extracted from tools/consumers/c/barry_consumer.c, without its
 * protocol, fixtures, assertions or validation machinery. */
#include "details.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static const char *const symbologies[] = {
    [BARRY_CODE_128] = "CODE_128", [BARRY_CODE_39] = "CODE_39", [BARRY_CODE_93] = "CODE_93",
    [BARRY_ITF] = "ITF", [BARRY_QR_CODE] = "QR_CODE",
    [BARRY_DATA_MATRIX] = "DATA_MATRIX", [BARRY_PDF417] = "PDF417",
    [BARRY_AZTEC] = "AZTEC", [BARRY_MAXICODE] = "MAXICODE", [BARRY_GS1_DATABAR] = "GS1_DATABAR",
    [BARRY_DOTCODE] = "DOTCODE", [BARRY_EAN_UPC] = "EAN_UPC", [BARRY_HAN_XIN] = "HAN_XIN"
};
static const char *const retail_subtypes[] = {
    [BARRY_EAN_UPC_EAN_13] = "EAN_13", [BARRY_EAN_UPC_EAN_8] = "EAN_8",
    [BARRY_EAN_UPC_UPC_A] = "UPC_A", [BARRY_EAN_UPC_UPC_E] = "UPC_E"
};
static const char *const itf_subtypes[] = {
    [BARRY_ITF_STANDARD] = "STANDARD", [BARRY_ITF_IATA_2_OF_5] = "IATA_2_OF_5",
    [BARRY_ITF_ITF_14] = "ITF_14"
};
static const char *const stops[] = {"complete", "deadline", "region_limit", "work_limit"};

/* Counted UTF-8: embedded NUL/control characters remain visible and reversible. */
static void text(const char *value, size_t length) {
    putchar('"');
    for (size_t i = 0; i < length; ++i) {
        unsigned char c = (unsigned char)value[i];
        if (c == '"') fputs("\\\"", stdout);
        else if (c == '\\') fputs("\\\\", stdout);
        else if (c < 32 || c == 127) printf("\\u%04x", (unsigned)c);
        else putchar(c);
    }
    putchar('"');
}
static void optional(int32_t value) {
    if (value < 0) fputs("null", stdout);
    else printf("%" PRId32, value);
}
static void bytes(const uint8_t *value, size_t length) {
    putchar('[');
    for (size_t i = 0; i < length; ++i) printf(i ? ",%u" : "%u", (unsigned)value[i]);
    putchar(']');
}

static void qr_info(const BarryBarcode *b) {
    fputs(",\"qr_info\":", stdout);
    if (b->symbology != BARRY_QR_CODE) { fputs("null", stdout); return; }
    const BarryQRInfo *q = &b->qr_info;
    static const char *const subtypes[] = {
        [BARRY_QR_MODEL_1] = "MODEL_1", [BARRY_QR_MODEL_2] = "MODEL_2", [BARRY_QR_MICRO_QR] = "MICRO_QR"
    };
    static const char *const levels[] = {"L", "M", "Q", "H", "DETECTION_ONLY"};
    printf("{\"subtype\":\"%s\",\"version\":%" PRId32 ",\"level\":%" PRId32
        ",\"error_correction\":\"%s\",\"mask\":%" PRId32
        ",\"corrected_codewords\":%" PRId32 ",\"fnc1\":%" PRId32 ",\"application_indicator\":",
        subtypes[q->subtype], q->version, q->level, levels[q->level], q->mask, q->corrected_codewords, q->fnc1);
    optional(q->application_indicator);
    fputs(",\"sequence_index\":", stdout); optional(q->sequence_index);
    printf(",\"sequence_count\":%" PRId32 ",\"sequence_parity\":", q->sequence_count);
    optional(q->sequence_parity);
    putchar('}');
}
static void dm_info(const BarryBarcode *b) {
    fputs(",\"data_matrix_info\":", stdout);
    if (b->symbology != BARRY_DATA_MATRIX) { fputs("null", stdout); return; }
    const BarryDataMatrixInfo *d = &b->dm_info;
    printf("{\"payload_length\":%" PRIu32 ",\"payload_bytes\":", b->dm_payload_length);
    bytes(b->dm_payload, b->dm_payload_length);
    printf(",\"has_text\":%s,\"rows\":%" PRId32 ",\"columns\":%" PRId32 ",\"eci\":",
        d->has_text ? "true" : "false", d->rows, d->columns);
    optional(d->eci);
    printf(",\"gs1\":%s,\"corrected_codewords\":%" PRId32 ",\"macro\":%" PRId32 ",\"sequence_index\":",
        d->gs1 ? "true" : "false", d->corrected_codewords, d->macro);
    optional(d->sequence_index);
    printf(",\"sequence_count\":%" PRId32 ",\"sequence_file_id\":", d->sequence_count);
    optional(d->sequence_file_id);
    printf(",\"reader_programming\":%s,\"fnc1_position\":%" PRId32 ",\"application_indicator\":",
        d->reader_programming ? "true" : "false", d->fnc1_position);
    optional(d->application_indicator);
    putchar('}');
}
static void pdf_info(const BarryBarcode *b) {
    fputs(",\"pdf417_info\":", stdout);
    if (b->symbology != BARRY_PDF417) { fputs("null", stdout); return; }
    const BarryPdf417Info *p = &b->pdf417_info;
    printf("{\"payload_length\":%" PRIu32 ",\"payload_bytes\":", p->payload_length);
    bytes(p->payload, p->payload_length);
    printf(",\"has_text\":%s,\"variant\":\"%s\",\"rows\":%" PRId32 ",\"columns\":%" PRId32 ",\"error_correction_level\":",
        p->has_text ? "true" : "false", p->variant == 1 ? "full" : p->variant == 2 ? "compact" : "micro", p->rows, p->columns);
    optional(p->error_correction_level);
    printf(",\"error_correction_codewords\":%" PRId32 ",\"corrected_codewords\":%" PRId32 ",\"eci\":",
        p->error_correction_codewords, p->corrected_codewords);
    optional(p->eci);
    printf(",\"eci_control_count\":%" PRIu32 ",\"eci_controls\":[", p->eci_control_count);
    for (size_t i = 0; i < p->eci_control_count; ++i) {
        const BarryPdf417ECI *e = &p->eci_controls[i];
        printf("%s{\"offset\":%" PRIu32 ",\"control\":%" PRIu32 ",\"assignment\":%" PRIu32 "}",
            i ? "," : "", e->offset, e->control, e->assignment);
    }
    printf("],\"reader_initialization\":%s,\"macro_info\":", p->reader_initialization ? "true" : "false");
    if (p->macro_segment_index < 0) fputs("null", stdout);
    else {
        printf("{\"segment_index\":%" PRId32 ",\"last_segment\":%s,\"file_id_length\":%" PRIu32 ",\"file_id\":",
            p->macro_segment_index, p->macro_last_segment ? "true" : "false", p->macro_file_id_length);
        text(p->macro_file_id, p->macro_file_id_length);
        printf(",\"optional_count\":%" PRIu32 ",\"optional_fields\":[", p->macro_optional_count);
        for (size_t i = 0; i < p->macro_optional_count; ++i)
            printf(i ? ",%u" : "%u", (unsigned)p->macro_optional_fields[i]);
        fputs("]}", stdout);
    }
    putchar('}');
}

static void aztec_info(const BarryBarcode *b) {
    fputs(",\"aztec_info\":", stdout);
    const BarryAztecInfo *a = barry_barcode_aztec(b);
    if (!a) { fputs("null", stdout); return; }
    fputs("{\"payload_bytes\":", stdout);
    bytes(a->payload, a->payload_length);
    printf(",\"has_text\":%s,\"compact\":%s,\"layers\":%" PRIu32
        ",\"data_codewords\":%" PRIu32 ",\"corrected_codewords\":%" PRIu32
        ",\"mode_corrected_codewords\":%" PRIu32 ",\"eci_controls\":[",
        a->has_text ? "true" : "false", a->compact ? "true" : "false",
        a->layers, a->data_codewords, a->corrected_codewords, a->mode_corrected_codewords);
    for (size_t i = 0; i < a->eci_count; ++i)
        printf("%s[%" PRIu32 ",%" PRIu32 "]", i ? "," : "",
            a->eci_controls[i].offset, a->eci_controls[i].assignment);
    printf("],\"gs1\":%s,\"reader_initialization\":%s,\"sequence_index\":%" PRId32
        ",\"sequence_count\":%" PRIu32 ",\"sequence_id_bytes\":",
        a->gs1 ? "true" : "false", a->reader_initialization ? "true" : "false",
        a->sequence_index, a->sequence_count);
    bytes(a->payload + a->payload_length, a->sequence_id_length);
    putchar('}');
}

static void maxicode_info(const BarryMaxiCodeInfo *m) {
    fputs(",\"maxicode_info\":", stdout);
    if (!m) { fputs("null", stdout); return; }
    fputs("{\"payload_bytes\":", stdout);
    bytes(m->payload, m->payload_length);
    printf(",\"has_text\":%s,\"mode\":%" PRIu32 ",\"mode_label\":\"%s\",\"postal_code\":",
        m->has_text ? "true" : "false", m->mode, m->mode == 6 ? "Scanner-programming data" : "Message");
    if (m->mode <= 3) {
        text((const char *)m->postal_code, m->postal_code_length);
        fputs(",\"country_code\":", stdout);
        text((const char *)m->country_code, 3);
        fputs(",\"service_class\":", stdout);
        text((const char *)m->service_class, 3);
    } else fputs("null,\"country_code\":null,\"service_class\":null", stdout);
    printf(",\"primary_corrected_codewords\":%" PRIu32 ",\"secondary_corrected_codewords\":%" PRIu32
        ",\"sequence_index\":%" PRId32 ",\"sequence_count\":%" PRIu32 ",\"eci_controls\":[",
        m->primary_corrected_codewords, m->secondary_corrected_codewords, m->sequence_index, m->sequence_count);
    for (size_t i = 0; i < m->eci_count; ++i)
        printf("%s[%" PRIu32 ",%" PRIu32 "]", i ? "," : "", m->eci_controls[i].offset,
            m->eci_controls[i].assignment);
    putchar(']');
    if (!m->has_text) {
        fputs(",\"presentation\":\"hex:", stdout);
        for (size_t i = 0; i < m->payload_length; ++i) printf("%02x", (unsigned)m->payload[i]);
        putchar('"');
    }
    putchar('}');
}

static void databar_info(const BarryDataBarInfo *info) {
    static const char *const layouts[] = {NULL, "OMNIDIRECTIONAL_OR_TRUNCATED", "STACKED",
        "STACKED_OMNIDIRECTIONAL", "LIMITED", "EXPANDED", "EXPANDED_STACKED", "STACKED_UNSPECIFIED"};
    static const char *const linkages[] = {"STANDALONE", "LINKED_UNREAD", "CC_A", "CC_B"};
    fputs(",\"data_bar_info\":", stdout);
    if (!info) { fputs("null", stdout); return; }
    printf("{\"layout\":\"%s\",\"data_rows\":%u,\"linkage\":\"%s\",\"primary_length\":%u,\"secondary_offset\":",
        layouts[info->layout], (unsigned)info->data_rows, linkages[info->linkage], (unsigned)info->primary_length);
    optional(info->secondary_offset ? info->secondary_offset : -1);
    if (info->linkage == BARRY_DATABAR_LINKED_UNREAD)
        fputs(",\"presentation\":\"Linked component unread — primary only\"", stdout);
    fputs(",\"extra_packets\":[", stdout);
    for (size_t i = 0; i < info->packet_count; ++i) {
        const BarryDataBarPacketSpan *p = &info->packets[i];
        printf("%s{\"identifier\":\"]e%u\",\"bytes\":", i ? "," : "", (unsigned)p->identifier);
        bytes(info->packet_bytes + p->offset, p->length);
        putchar('}');
    }
    fputs("]}", stdout);
}

static void dotcode_info(const BarryDotCodeInfo *d) {
    fputs(",\"dotcode_info\":", stdout);
    if (!d) { fputs("null", stdout); return; }
    fputs("{\"payload_bytes\":", stdout);
    bytes(d->payload, d->payload_length);
    printf(",\"has_text\":%s,\"rows\":%" PRIu32 ",\"columns\":%" PRIu32
        ",\"mask\":%" PRIu32 ",\"corrected_codewords\":%" PRIu32
        ",\"gs1\":%s,\"reader_programming\":%s,\"macro_format\":",
        d->has_text ? "true" : "false", d->rows, d->columns, d->mask, d->corrected_codewords,
        d->gs1 ? "true" : "false", d->reader_programming ? "true" : "false");
    if (d->macro_format[0]) text((const char *)d->macro_format, 2); else fputs("null", stdout);
    fputs(",\"sequence_index\":", stdout);
    optional(d->sequence_index ? (int32_t)d->sequence_index : -1);
    fputs(",\"sequence_count\":", stdout);
    optional(d->sequence_count ? (int32_t)d->sequence_count : -1);
    fputs(",\"eci_controls\":[", stdout);
    for (size_t i = 0; i < d->eci_count; ++i)
        printf("%s[%" PRIu32 ",%" PRIu32 "]", i ? "," : "", d->eci_controls[i].offset,
            d->eci_controls[i].assignment);
    putchar(']');
    if (!d->has_text) {
        fputs(",\"presentation\":\"hex:", stdout);
        for (size_t i = 0; i < d->payload_length; ++i) printf("%02x", (unsigned)d->payload[i]);
        putchar('"');
    }
    putchar('}');
}

static void han_xin_info(const BarryHanXinInfo *h) {
    fputs(",\"han_xin_info\":", stdout);
    if (!h) { fputs("null", stdout); return; }
    fputs("{\"payload_bytes\":", stdout);
    bytes(h->payload, h->payload_length);
    printf(",\"has_text\":%s,\"version\":%" PRIu32 ",\"level\":%" PRIu32
        ",\"mask\":%" PRIu32 ",\"corrected_codewords\":%" PRIu32 ",\"gs1\":%s,\"eci_controls\":[",
        h->has_text ? "true" : "false", h->version, h->level, h->mask, h->corrected_codewords,
        h->gs1 ? "true" : "false");
    for (size_t i = 0; i < h->eci_count; ++i)
        printf("%s[%u,%" PRIu32 "]", i ? "," : "", (unsigned)h->eci_controls[i].offset,
            h->eci_controls[i].assignment);
    putchar(']');
    if (!h->has_text) {
        fputs(",\"presentation\":\"hex:", stdout);
        for (size_t i = 0; i < h->payload_length; ++i) printf("%02x", (unsigned)h->payload[i]);
        putchar('"');
    }
    putchar('}');
}

static void ean_upc_info(const BarryBarcode *b, const BarryEanUpcInfo *info) {
    fputs(",\"ean_upc_info\":", stdout);
    if (!info) { fputs("null", stdout); return; }
    printf("{\"subtype\":\"%s\",\"supplement\":", retail_subtypes[info->subtype]);
    if (info->supplement_length) {
        text(b->text + b->text_length - info->supplement_length, info->supplement_length);
    } else fputs("null", stdout);
    putchar('}');
}

int example_print_result(uint32_t width, uint32_t height, const BarryBarcode *records,
    size_t count, uint8_t complete, uint32_t stop, double elapsed_ms,
    double localization_ms, const BarryExecutionInfo *e) {
    printf("{\n  \"width\":%" PRIu32 ",\"height\":%" PRIu32 ",\"count\":%zu,\n  \"barcodes\":[", width, height, count);
    for (size_t i = 0; i < count; ++i) {
        const BarryBarcode *b = &records[i];
        const BarryMaxiCodeInfo *m = barry_barcode_maxicode(b);
        const BarryDataBarInfo *d = barry_barcode_data_bar(b);
        const BarryDotCodeInfo *dot = barry_barcode_dotcode(b);
        const BarryEanUpcInfo *retail = barry_barcode_ean_upc(b);
        const BarryItfInfo *itf = barry_barcode_itf(b);
        const BarryHanXinInfo *han = barry_barcode_han_xin(b);
        if (b->symbology >= sizeof symbologies / sizeof *symbologies
            || !symbologies[b->symbology] || (b->symbology == BARRY_MAXICODE && !m)
            || (b->symbology == BARRY_GS1_DATABAR && !d)
            || (b->symbology == BARRY_DOTCODE && !dot)
            || (b->symbology == BARRY_EAN_UPC && !retail)
            || (b->symbology == BARRY_HAN_XIN && !han)
            || (b->symbology == BARRY_ITF && !itf)) return 0;
        if (b->symbology == BARRY_QR_CODE &&
            (b->qr_info.subtype < BARRY_QR_MODEL_1 || b->qr_info.subtype > BARRY_QR_MICRO_QR
             || b->qr_info.level < 0 || b->qr_info.level > 4)) return 0;
        int has_text = b->symbology == BARRY_DATA_MATRIX ? b->dm_info.has_text
            : b->symbology == BARRY_AZTEC ? b->aztec_info.has_text != 0
            : m ? m->has_text != 0
            : dot ? dot->has_text != 0
            : han ? han->has_text != 0
            : b->symbology == BARRY_PDF417 ? b->pdf417_info.has_text : 1;
        printf("%s\n    {\"text\":", i ? "," : "");
        if (has_text) text(b->text, b->text_length); else fputs("null", stdout);
        printf(",\"has_text\":%s,\"text_length\":%" PRIu32 ",\"symbology\":\"%s\",\"symbology_id\":%" PRIu32
            ",\"left\":%" PRIu32 ",\"top\":%" PRIu32 ",\"right\":%" PRIu32 ",\"bottom\":%" PRIu32
            ",\"votes\":%" PRIu32 ",\"scanlines\":%" PRIu32 ",\"fit_error\":%.17g,\"corners\":[",
            has_text ? "true" : "false", b->text_length, symbologies[b->symbology], b->symbology,
            b->left, b->top, b->right, b->bottom, b->votes, b->scanlines, b->fit_error);
        for (size_t k = 0; k < 8; ++k) printf(k ? ",%.17g" : "%.17g", b->corners[k]);
        putchar(']');
        qr_info(b); dm_info(b); pdf_info(b); aztec_info(b); maxicode_info(m);
        databar_info(d);
        dotcode_info(dot);
        ean_upc_info(b, retail);
        fputs(",\"itf_info\":", stdout);
        if (itf) printf("{\"subtype\":\"%s\"}", itf_subtypes[itf->subtype]);
        else fputs("null", stdout);
        han_xin_info(han);
        putchar('}');
    }
    printf("\n  ],\n  \"complete\":%s,\"stop_reason\":\"%s\",\"stop_reason_id\":%" PRIu32
        ",\"elapsed_ms\":%.17g,\"localization_ms\":%.17g,\n  \"execution\":{\"available_cpus\":%" PRIu32
        ",\"participant_limit\":%" PRIu32 ",\"pool_helpers\":%" PRIu32 ",\"participants_used\":%" PRIu32
        ",\"peak_participants\":%" PRIu32 "}\n}\n", complete ? "true" : "false", stops[stop], stop,
        elapsed_ms, localization_ms, e->available_cpus, e->participant_limit, e->pool_helpers,
        e->participants_used, e->peak_participants);
    return fflush(stdout) == 0 && !ferror(stdout);
}

const char *example_status_message(int32_t status) {
    switch (status) {
        case BARRY_INVALID_ARGUMENT: return "Native scan rejected the image/options; rebuild against the selected ABI16 product.";
        case BARRY_OUTPUT_TOO_SMALL: return "Native output capacity mismatch; rebuild against the selected ABI16 product (no rescan performed).";
        case BARRY_INTERNAL_ERROR: return "Native scan failed internally; the scanner has been retired.";
        case BARRY_UNSUPPORTED_SYMBOLOGY: return "Native library lacks requested families; select the full ABI16 product.";
        default: return "Unexpected native scan status; check the selected Barry product.";
    }
}
