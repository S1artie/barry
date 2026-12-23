// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Compile as Objective-C with ARC and Clang modules.
#include "Images.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { capacity = 32 };

static BOOL scanFile(NSString *path, BarryScanner *owner, BarryBarcode *out,
                     BarrySymbologySelection selection, uint64_t budget) {
    double submitted = barry_clock_now();
    uint32_t width, height;
    __attribute__((objc_precise_lifetime)) NSData *image = readGrayImage(path, &width, &height);
    if (!image) {
        fprintf(stderr, "Invalid image: %s\n", path.fileSystemRepresentation);
        return NO;
    }
    size_t count;
    uint8_t complete;
    uint32_t stop;
    double elapsed, localization;
    BarryExecutionInfo execution;
    int status = barry_scan_gray(owner, image.bytes, image.length, width, height, width,
        budget, selection, submitted, capacity, out, capacity, &count, &complete, &stop,
        &elapsed, &localization, &execution);
    if (status != BARRY_OK) {
        fprintf(stderr, "Scan error %d: %s\n", status, path.fileSystemRepresentation);
        return NO;
    }
    NSMutableArray *records = [NSMutableArray arrayWithCapacity:count];
    for (size_t i = 0; i < count; ++i) [records addObject:copyRead(&out[i])];
    NSDictionary *report = @{@"frame": path, @"width": @(width), @"height": @(height),
                             @"complete": @((BOOL)complete), @"stop": @(stop), @"records": records};
    NSData *json = [NSJSONSerialization dataWithJSONObject:report options:0 error:NULL];
    if (!json || fwrite(json.bytes, 1, json.length, stdout) != json.length ||
            putchar('\n') == EOF || fflush(stdout) == EOF) {
        fputs("Could not write result\n", stderr);
        return NO;
    }
    return YES;
}

int main(int argc, char **argv) {
    BarrySymbologySelection selection = barry_symbology_selection_default();
    if (barry_abi_version() != 16 || barry_options_contract_version() != 6 ||
            barry_supported_symbologies() != selection.enabled ||
            sizeof selection != 40 || sizeof(BarryBarcode) != 42632) {
        fputs("Incompatible Barry runtime or header\n", stderr);
        return 2;
    }
    int index = 1;
    uint64_t budget = 5000;
    if (index < argc && !strcmp(argv[index], "--deadline-ms")) {
        if (++index == argc) goto usage;
        const char *value = argv[index++];
        if (!*value || strspn(value, "0123456789") != strlen(value)) goto usage;
        errno = 0;
        budget = strtoull(value, NULL, 10);
        if (errno || !budget) goto usage;
    }
    if (index < argc && !strcmp(argv[index], "--qr-only")) {
        selection.enabled = 1u << (BARRY_QR_CODE - 1);
        ++index;
    }
    if (index == argc || !strncmp(argv[index], "--", 2)) goto usage;
    BarryScanner *scanner = barry_scanner_new(0);
    BarryBarcode *records = malloc(capacity * sizeof *records);
    BOOL ok = scanner && records;
    if (!ok) fputs("Scanner or heap storage unavailable\n", stderr);
    for (; ok && index < argc; ++index) {
        @autoreleasepool {
            NSString *path = [NSString stringWithUTF8String:argv[index]];
            if (!path) fputs("Invalid UTF-8 path\n", stderr);
            ok = path && scanFile(path, scanner, records, selection, budget);
        }
    }
    free(records);
    barry_scanner_free(scanner);
    return ok ? 0 : 2;
usage:
    fputs("ImagesObjC [--deadline-ms positive_integer] [--qr-only] image ...\n", stderr);
    return 2;
}
