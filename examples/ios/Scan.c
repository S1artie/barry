// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifdef __OBJC__
@import Barry;
@import Foundation;
#else
#include "barry.h"
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Keep creation, synchronous calls and destruction together on a single thread.
static int scan(const uint8_t *pixels, size_t length) {
    enum { capacity = 32 };
    const BarrySymbologySelection selection = barry_symbology_selection_default();
    if (barry_abi_version() != 16 || barry_options_contract_version() != 6 ||
            barry_supported_symbologies() != selection.enabled ||
            sizeof selection != 40 || sizeof(BarryBarcode) != 42632) {
        fputs("Incompatible Barry runtime or header\n", stderr);
        return 2;
    }
    BarryScanner *scanner = barry_scanner_new(0);
    BarryBarcode *out = malloc(capacity * sizeof *out);
    if (!scanner || !out) {
        barry_scanner_free(scanner);
        free(out);
        fputs("Scanner or heap storage unavailable\n", stderr);
        return 2;
    }
    size_t count;
    uint8_t complete;
    uint32_t stop;
    double elapsed, localization;
    BarryExecutionInfo execution;
    int status = barry_scan_gray(scanner, pixels, length, 405, 100, 405,
        0, selection, 0, capacity, out, capacity, &count, &complete, &stop,
        &elapsed, &localization, &execution);
    barry_scanner_free(scanner); // Committed records are independently owned.
    if (status != BARRY_OK || count > capacity) {
        fprintf(stderr, "Scan error: %d\n", status);
        free(out);
        return 2;
    }
    if (!complete) printf("Partial scan: stop=%u, committed=%zu\n", stop, count);
    int matched = 0;
    for (size_t i = 0; i < count; ++i) {
        if (out[i].symbology != BARRY_CODE_39) continue;
        size_t n = out[i].text_length;
        if (n > sizeof out[i].text - 1) {
            free(out);
            return 2;
        }
        fputs("Code 39: ", stdout);
        fwrite(out[i].text, 1, n, stdout);
        putchar('\n');
        if (n == 5 && memcmp(out[i].text, "BARRY", n) == 0) matched = 1;
    }
    free(out);
    if (!count) puts(complete ? "Completed empty scan" : "No committed records yet");
    else if (!matched) puts("Unexpected symbology or payload");
    return matched ? 0 : 1;
}

int main(int argc, char **argv) {
    enum { length = 405 * 100 };
    if (argc == 2) {
#ifdef __OBJC__
        @autoreleasepool {
            NSData *pixels = [NSData dataWithContentsOfFile:[NSString stringWithUTF8String:argv[1]]];
            if (pixels.length == length) return scan(pixels.bytes, pixels.length);
        }
#else
        FILE *input = fopen(argv[1], "rb");
        if (input) {
            uint8_t *pixels = malloc(length);
            int valid = pixels && fread(pixels, 1, length, input) == length &&
                        fgetc(input) == EOF && !ferror(input);
            fclose(input);
            if (valid) {
                int result = scan(pixels, length);
                free(pixels);
                return result;
            }
            free(pixels);
        }
#endif
    }
    fputs("Pass a readable 405 x 100 Gray8 file (405-byte stride)\n", stderr);
    return 2;
}
