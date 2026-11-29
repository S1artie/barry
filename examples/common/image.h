// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifndef BARRY_EXAMPLE_IMAGE_H
#define BARRY_EXAMPLE_IMAGE_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

typedef struct { uint8_t *pixels; uint32_t width, height; } ExampleImage;

/* First PNG/JPEG frame, EXIF-oriented, white-composited integer grayscale.
 * Failure frees intermediates and leaves *out zeroed. error may be NULL. */
int example_image_load(const char *path, ExampleImage *out, char *error, size_t error_capacity);
void example_image_free(ExampleImage *image);

#ifdef __cplusplus
}
#endif
#endif
