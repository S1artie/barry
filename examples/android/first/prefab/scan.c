// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include <barry.h>
#include "contract.h"
#include <jni.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { capacity = 32 };
typedef struct {
    BarryScanner *scanner;
    BarryBarcode reads[capacity];
} Owner;

static void fail(JNIEnv *env, const char *type, const char *message) {
    jclass exception = (*env)->FindClass(env, type);
    if (exception) (*env)->ThrowNew(env, exception, message);
}

JNIEXPORT jlong JNICALL Java_example_Scan_open(JNIEnv *env, jclass type) {
    (void) type;
    if (barry_abi_version() != EXPECTED_ABI
            || barry_options_contract_version() != EXPECTED_OPTIONS_CONTRACT
            || barry_supported_symbologies() != EXPECTED_SUPPORTED_SYMBOLOGIES) {
        fail(env, "java/lang/IllegalStateException", "Rebuild against the matching Barry header");
        return 0;
    }
    Owner *owner = malloc(sizeof *owner);
    if (owner) {
        owner->scanner = barry_scanner_new(0);
        if (owner->scanner) return (jlong)(intptr_t)owner;
        free(owner);
    }
    fail(env, "java/lang/IllegalStateException", "Cannot allocate Barry scan resources");
    return 0;
}

JNIEXPORT void JNICALL Java_example_Scan_release(JNIEnv *env, jclass type, jlong handle) {
    (void) env;
    (void) type;
    Owner *owner = (Owner *)(intptr_t)handle;
    barry_scanner_free(owner->scanner);
    free(owner);
}

// Read only the active detail. QR segment bytes cannot be recovered from display text.
static void describe(FILE *out, const BarryBarcode *read, int fixture) {
    static const char *const families[] = {
        [BARRY_CODE_128] = "CODE_128", [BARRY_CODE_39] = "CODE_39", [BARRY_CODE_93] = "CODE_93",
        [BARRY_QR_CODE] = "QR_CODE", [BARRY_DATA_MATRIX] = "DATA_MATRIX", [BARRY_PDF417] = "PDF417",
        [BARRY_AZTEC] = "AZTEC", [BARRY_MAXICODE] = "MAXICODE", [BARRY_GS1_DATABAR] = "GS1_DATABAR",
        [BARRY_DOTCODE] = "DOTCODE", [BARRY_EAN_UPC] = "EAN_UPC", [BARRY_ITF] = "ITF",
        [BARRY_HAN_XIN] = "HAN_XIN"
    };
    const uint8_t *bytes = NULL;
    uint32_t length = 0;
    int text = 1;
    switch (read->symbology) {
    case BARRY_DATA_MATRIX:
        text = read->dm_info.has_text;
        bytes = read->dm_payload;
        length = read->dm_payload_length;
        break;
    case BARRY_PDF417:
        text = read->pdf417_info.has_text;
        bytes = read->pdf417_info.payload;
        length = read->pdf417_info.payload_length;
        break;
    case BARRY_AZTEC:
        text = read->aztec_info.has_text;
        bytes = read->aztec_info.payload;
        length = read->aztec_info.payload_length;
        break;
    case BARRY_MAXICODE:
        text = read->maxicode_info.has_text;
        bytes = read->maxicode_info.payload;
        length = read->maxicode_info.payload_length;
        break;
    case BARRY_DOTCODE:
        text = read->dotcode_info.has_text;
        bytes = read->dotcode_info.payload;
        length = read->dotcode_info.payload_length;
        break;
    case BARRY_HAN_XIN:
        text = read->han_xin_info.has_text;
        bytes = read->han_xin_info.payload;
        length = read->han_xin_info.payload_length;
        break;
    }
    fprintf(out, "%s: ", families[read->symbology]);
    if (!text) {
        fputs("<unavailable>", out);
    } else {
        if (!fixture) fputc('"', out);
        for (uint32_t i = 0; i < read->text_length; ++i) {
            const unsigned char c = read->text[i];
            if (c < 32 || c == 127) fprintf(out, "\\u%04x", (unsigned)c);
            else {
                if (c == '"' || c == '\\') fputc('\\', out);
                fputc(c, out);
            }
        }
        if (!fixture) fputc('"', out);
    }
    if (bytes) {
        fprintf(out, "\n%u bytes:", length);
        for (uint32_t i = 0; i < length; ++i) fprintf(out, " %02x", (unsigned)bytes[i]);
    }
    fprintf(out, "\nbounds=[%u, %u, %u, %u] corners=[", read->left, read->top, read->right, read->bottom);
    for (int i = 0; i < 8; ++i) fprintf(out, "%s%.17g", i ? ", " : "", read->corners[i]);
    fputs("]\n", out);
}

JNIEXPORT jbyteArray JNICALL Java_example_Scan_scan(JNIEnv *env, jclass type, jlong handle,
        jbyteArray gray, jint width, jint height, jlong budget, jboolean code39, jboolean fixture) {
    (void) type;
    const double started = barry_clock_now();
    Owner *owner = (Owner *)(intptr_t)handle;
    BarrySymbologySelection selection = barry_symbology_selection_default();
    if (code39) selection.enabled = 1u << (BARRY_CODE_39 - 1);
    const jsize length = (*env)->GetArrayLength(env, gray);
    jbyte *pixels = (*env)->GetByteArrayElements(env, gray, NULL);
    if (!pixels) return NULL; // JVM allocation exception pending
    size_t count;
    uint8_t complete;
    uint32_t stop;
    double elapsed, localization;
    BarryExecutionInfo execution;
    const int32_t status = barry_scan_gray(owner->scanner, (const uint8_t *)pixels,
        length, width, height, width, budget, selection, started, capacity, owner->reads,
        capacity, &count, &complete, &stop, &elapsed, &localization, &execution);
    (*env)->ReleaseByteArrayElements(env, gray, pixels, JNI_ABORT);
    if (status != BARRY_OK) {
        if (status == BARRY_INVALID_ARGUMENT) fail(env, "java/lang/IllegalArgumentException", "Invalid frame");
        else fail(env, "java/lang/IllegalStateException", "Barry scan failed");
        return NULL;
    }
    // Detach counted UTF-8 before reusing the output array. NewStringUTF expects modified UTF-8.
    static const char *const reasons[] = {"COMPLETE", "DEADLINE", "REGION_LIMIT", "WORK_LIMIT"};
    char *message = NULL;
    size_t size = 0;
    FILE *out = open_memstream(&message, &size);
    if (out) {
        for (size_t i = 0; i < count; ++i) describe(out, owner->reads + i, fixture);
        if (!count) fputs(complete ? "No read this run\n" : "No read before stop\n", out);
        fprintf(out, "%s: %s", complete ? "Complete" : "Partial", reasons[stop]);
        if (fixture) {
            const BarryBarcode *first = owner->reads;
            const int matched = count == 1 && first->symbology == BARRY_CODE_39
                && first->text_length == 5 && !memcmp(first->text, "BARRY", 5);
            fprintf(out, "\nFixture %s", matched ? "matched" : "mismatch");
        }
        const int failed = ferror(out);
        if (!fclose(out) && !failed) {
            jbyteArray result = (*env)->NewByteArray(env, (jsize)size);
            if (result) (*env)->SetByteArrayRegion(env, result, 0, (jsize)size, (const jbyte *)message);
            free(message);
            return result;
        }
        free(message);
    }
    fail(env, "java/lang/IllegalStateException", "Cannot render results");
    return NULL;
}
