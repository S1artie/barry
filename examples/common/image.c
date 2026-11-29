// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "image.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STB_IMAGE_IMPLEMENTATION
#include "stb_image.h"

static int fail(char *error, size_t capacity, const char *message) {
    if (error && capacity) snprintf(error, capacity, "%s", message);
    return 0;
}

/* Every metadata read is bounded by both its container and the real file. */
static int read_at(FILE *file, uint64_t offset, uint64_t end, void *out, size_t length) {
    if (offset > end || length > end - offset || offset > INT64_MAX) return 0;
    return fseeko(file, (off_t)offset, SEEK_SET) == 0 && fread(out, 1, length, file) == length;
}
static uint16_t u16(const uint8_t *p, int little) {
    return little ? (uint16_t)(p[0] | (uint16_t)p[1] << 8) : (uint16_t)((uint16_t)p[0] << 8 | p[1]);
}
static uint32_t u32(const uint8_t *p, int little) {
    return little ? (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24
                  : (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

/* Only inline SHORT orientation in classic TIFF IFD0, as in ImageNormalizer. */
static int tiff_orientation(FILE *file, uint64_t base, uint64_t end, int *orientation) {
    uint8_t header[8], count_bytes[2], entry[12];
    if (!read_at(file, base, end, header, sizeof header)) return 0;
    int little = header[0] == 'I' && header[1] == 'I';
    if (!little && !(header[0] == 'M' && header[1] == 'M')) return 0;
    if (u16(header + 2, little) != 42) return 0;
    uint32_t offset = u32(header + 4, little);
    if (offset < 8 || offset > end - base) return 0;
    uint64_t directory = base + offset;
    if (!read_at(file, directory, end, count_bytes, 2)) return 0;
    uint16_t count = u16(count_bytes, little);
    directory += 2;
    if ((uint64_t)count * 12 > end - directory) return 0;
    for (uint16_t i = 0; i < count; ++i) {
        if (!read_at(file, directory + (uint64_t)i * 12, end, entry, sizeof entry)) return 0;
        if (u16(entry, little) == 0x112) {
            if (u16(entry + 2, little) != 3 || u32(entry + 4, little) != 1) return 0;
            int value = u16(entry + 8, little);
            if (value < 1 || value > 8) return 0;
            *orientation = value;
            return 1;
        }
    }
    return 1;
}

static int orientation(FILE *file, uint64_t size, int *value) {
    uint8_t bytes[8];
    *value = 1;
    if (!read_at(file, 0, size, bytes, 2)) return 0;
    if (bytes[0] == 0xff && bytes[1] == 0xd8) {
        uint64_t at = 2;
        while (at < size) {
            if (!read_at(file, at++, size, bytes, 1) || bytes[0] != 0xff) return 0;
            do {
                if (!read_at(file, at++, size, bytes, 1)) return 0;
            } while (bytes[0] == 0xff);
            unsigned marker = bytes[0];
            if (marker == 0xda || marker == 0xd9) return 1;
            if (marker == 1 || (marker >= 0xd0 && marker <= 0xd7)) continue;
            if (marker == 0 || !read_at(file, at, size, bytes, 2)) return 0;
            uint16_t length = u16(bytes, 0);
            at += 2;
            if (length < 2 || (uint64_t)(length - 2) > size - at) return 0;
            uint64_t end = at + length - 2;
            if (marker == 0xe1 && length >= 6) {
                if (!read_at(file, at, end, bytes, 4)) return 0;
                if (!memcmp(bytes, "Exif", 4)) {
                    if (length < 8 || !read_at(file, at + 4, end, bytes, 2) || bytes[0] || bytes[1]) return 0;
                    return tiff_orientation(file, at + 6, end, value);
                }
            }
            at = end;
        }
        return 0;
    }
    if (!read_at(file, 0, size, bytes, 8) || memcmp(bytes, "\x89PNG\r\n\x1a\n", 8)) return 0;
    uint64_t at = 8;
    while (at < size) {
        if (!read_at(file, at, size, bytes, 8)) return 0;
        uint32_t length = u32(bytes, 0);
        at += 8;
        if (length > INT32_MAX || size - at < 4 || length > size - at - 4) return 0;
        if (!memcmp(bytes + 4, "eXIf", 4)) return tiff_orientation(file, at, at + length, value);
        if (!memcmp(bytes + 4, "IDAT", 4) || !memcmp(bytes + 4, "IEND", 4)) return 1;
        at += length + 4;
    }
    return 0;
}

static int valid_size(int width, int height) {
    return width >= 1 && height >= 1 && width <= 65535 && height <= 65535
        && (uint64_t)width * (uint64_t)height <= 100000000;
}
static unsigned white(unsigned channel, unsigned alpha) {
    return (channel * alpha + 255 * (255 - alpha) + 127) / 255;
}

int example_image_load(const char *path, ExampleImage *out, char *error, size_t capacity) {
    memset(out, 0, sizeof *out);
    FILE *file = fopen(path, "rb");
    if (!file) return fail(error, capacity, "Cannot open IMAGE; check its path and read permissions.");
    uint8_t *rgba = NULL, *gray = NULL;
    const char *message = "Cannot read IMAGE file.";
    int width, height, channels, transform;
    if (fseeko(file, 0, SEEK_END) != 0) goto failed;
    off_t size = ftello(file);
    if (size < 0) goto failed;
    if (!orientation(file, (uint64_t)size, &transform)) {
        message = "Invalid PNG/JPEG container or malformed/truncated EXIF orientation metadata.";
        goto failed;
    }
    if (fseeko(file, 0, SEEK_SET) != 0) goto failed;
    if (!stbi_info_from_file(file, &width, &height, &channels)) {
        message = stbi_failure_reason();
        goto failed;
    }
    if (!valid_size(width, height)) {
        message = "IMAGE exceeds limits: 1..65535 per axis and at most 100 million pixels.";
        goto failed;
    }
    int expected_width = width, expected_height = height;
    if (fseeko(file, 0, SEEK_SET) != 0) goto failed;
    rgba = stbi_load_from_file(file, &width, &height, &channels, 4);
    if (!rgba) { message = stbi_failure_reason(); goto failed; }
    if (!valid_size(width, height) || width != expected_width || height != expected_height) {
        message = "Decoded IMAGE dimensions changed or exceed the native limits.";
        goto failed;
    }
    if (fclose(file) != 0) { file = NULL; goto failed; }
    file = NULL;
    gray = malloc((size_t)width * (size_t)height);
    if (!gray) { message = "Cannot allocate normalized IMAGE grayscale pixels."; goto failed; }
    uint32_t output_width = (uint32_t)(transform >= 5 ? height : width);
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            const uint8_t *p = rgba + ((size_t)y * (size_t)width + (size_t)x) * 4;
            unsigned r = white(p[0], p[3]), g = white(p[1], p[3]), b = white(p[2], p[3]);
            int dx = x, dy = y;
            switch (transform) {
                case 2: dx = width - 1 - x; break;
                case 3: dx = width - 1 - x; dy = height - 1 - y; break;
                case 4: dy = height - 1 - y; break;
                case 5: dx = y; dy = x; break;
                case 6: dx = height - 1 - y; dy = x; break;
                case 7: dx = height - 1 - y; dy = width - 1 - x; break;
                case 8: dx = y; dy = width - 1 - x; break;
            }
            gray[(size_t)dy * output_width + (size_t)dx] = (uint8_t)((299 * r + 587 * g + 114 * b + 500) / 1000);
        }
    }
    stbi_image_free(rgba);
    out->pixels = gray;
    out->width = output_width;
    out->height = (uint32_t)(transform >= 5 ? width : height);
    return 1;
failed:
    if (file) fclose(file);
    stbi_image_free(rgba);
    free(gray);
    return fail(error, capacity, message ? message : "PNG/JPEG decoding failed; convert IMAGE to a supported file.");
}

void example_image_free(ExampleImage *image) {
    free(image->pixels);
    memset(image, 0, sizeof *image);
}
