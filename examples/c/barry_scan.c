// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include "details.h"
#include "image.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc != 2) { fprintf(stderr, "Usage: %s IMAGE\n", argv[0]); return 2; }
    if (barry_abi_version() != 16 || barry_options_contract_version() != 6
        || barry_supported_symbologies() != 0xfee70u) {
        fputs("Barry ABI16/options6 with all thirteen families required; select a compatible BARRY_DIST and rebuild.\n", stderr);
        return 1;
    }
    const BarrySymbologySelection selection = barry_symbology_selection_default();
    ExampleImage image;
    char error[256];
    if (!example_image_load(argv[1], &image, error, sizeof error)) {
        fprintf(stderr, "%s: %s\n", argv[1], error); return 1;
    }
    int result = 1;
    BarryScanner *scanner = NULL;
    BarryBarcode *records = NULL;
    records = malloc(32 * sizeof *records);
    if (!records) { fputs("Cannot allocate 32 native output records.\n", stderr); goto done; }
    scanner = barry_scanner_new(0);
    if (!scanner) { fputs("Cannot create the native scanner; check native resources.\n", stderr); goto done; }
    size_t count = 0;
    uint8_t complete = 0;
    uint32_t stop = 0;
    double elapsed = 0, localization = 0;
    BarryExecutionInfo execution;
    int32_t status = barry_scan_gray(scanner, image.pixels, (size_t)image.width * image.height,
        image.width, image.height, image.width, 0, selection, 0, 32, records, 32,
        &count, &complete, &stop, &elapsed, &localization, &execution);
    if (status != BARRY_OK) { fprintf(stderr, "%s\n", example_status_message(status)); goto done; }
    if (!example_print_result(image.width, image.height, records, count, complete, stop, elapsed, localization, &execution)) {
        fputs("Cannot write scan details to stdout.\n", stderr); goto done;
    }
    result = 0;
done:
    barry_scanner_free(scanner);
    free(records);
    example_image_free(&image);
    return result;
}
