// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifndef BARRY_EXAMPLE_DETAILS_H
#define BARRY_EXAMPLE_DETAILS_H
#include "barry.h"
#ifdef __cplusplus
extern "C" {
#endif
/* Print every returned record and execution field. Returns zero on output I/O error. */
int example_print_result(uint32_t width, uint32_t height, const BarryBarcode *records,
    size_t count, uint8_t complete, uint32_t stop, double elapsed_ms,
    double localization_ms, const BarryExecutionInfo *execution);
const char *example_status_message(int32_t status);
#ifdef __cplusplus
}
#endif
#endif
