# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Detached C/C++ consumers and the separate standalone C++ control input."""
import json
from pathlib import Path
import re
import shlex


# Same EAN-13, pitch, quiet zones and raster as generated_controls.py, without
# requiring a checkout, imaging library or writer to run the standalone control.
EAN_FIXTURE = r'''# EAN-13 4006381333931: guards, LGLLGG left digits, right digits.
bits = ("101" "0001101" "0100111" "0101111" "0111101" "0001001" "0110011"
        "01010" "1000010" "1000010" "1000010" "1110100" "1000010" "1100110" "101")
white = b"\xff" * 640
bars = b"".join((b"\0" if bit == "1" else b"\xff") * 3 for bit in bits)
left = (640 - (11 + len(bits) + 7) * 3) // 2 + 11 * 3
row = white[:left] + bars + white[left + len(bars):]
with open("ean-independent.gray", "xb") as output:
    output.write(white * 160)
    output.write(row * 160)
    output.write(white * 160)'''

_HEADER = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifndef BARRY_EXAMPLE_H
#define BARRY_EXAMPLE_H
#include <barry.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { capacity = 32 };

static inline int compatible(void) {
    return barry_abi_version() == @ABI@ && barry_options_contract_version() == @OPTIONS@ &&
           barry_supported_symbologies() == @MASK@u;
}

typedef struct {
    uint32_t width, height;
    size_t stride, length;
} Raster;

typedef struct {
    BarryBarcode records[capacity];
    size_t count;
    uint8_t complete;
    uint32_t stop;
} Results;

static inline int32_t scan_frame(BarryScanner *scanner, const uint8_t *pixels, Raster image,
                                 uint64_t ms, BarrySymbologySelection selection, double submitted,
                                 uint32_t limit, Results *out) {
    double elapsed, localization;
    BarryExecutionInfo execution;
    return barry_scan_gray(scanner, pixels, image.length, image.width, image.height, image.stride,
        ms, selection, submitted, limit, out->records, capacity, &out->count, &out->complete,
        &out->stop, &elapsed, &localization, &execution);
}
#endif
'''

_FIXTURE = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifndef BARRY_FIXTURE_H
#define BARRY_FIXTURE_H
#include "scan.h"

enum { width = 405, height = 100, stride = 405, frame_bytes = stride * height };

static int prepare(int argc, char **argv, uint8_t *pixels, uint64_t *budget_ms) {
    if (argc != 2 && argc != 3) {
        fprintf(stderr, "usage: %s barry.gray [milliseconds]\n", argv[0]);
        return 0;
    }
    *budget_ms = 0;
    if (argc == 3) {
        errno = 0;
        *budget_ms = strtoull(argv[2], NULL, 10);
        if (errno || !*argv[2] || argv[2][strspn(argv[2], "0123456789")]) {
            fputs("expected unsigned milliseconds\n", stderr);
            return 0;
        }
    }
    if (!compatible()) {
        fputs("Barry ABI, options or family mask mismatch; check the loaded library\n", stderr);
        return 0;
    }
    FILE *file = fopen(argv[1], "rb");
    if (!file) {
        perror(argv[1]);
        return 0;
    }
    int valid = fread(pixels, 1, frame_bytes, file) == frame_bytes &&
                fgetc(file) == EOF && !ferror(file);
    fclose(file);
    if (!valid) fputs("expected exactly 40500 raw grayscale bytes\n", stderr);
    return valid;
}

static int report(int32_t status, const BarryBarcode *records, size_t count,
                  uint8_t complete, uint32_t stop) {
    if (status != BARRY_OK) {
        fprintf(stderr, "scan failed: status %d\n", (int)status);
        return 2;
    }
    for (size_t i = 0; i < count; ++i) {
        const BarryBarcode *record = &records[i];
        if (record->symbology == BARRY_CODE_39) {
            fputs("CODE_39: ", stdout);
            fwrite(record->text, 1, record->text_length, stdout);
            putchar('\n');
        } else {
            // Do not assume another family's payload is text.
            printf("other family: %u\n", (unsigned)record->symbology);
        }
    }
    if (!complete) {
        fprintf(stderr, "partial: %s (%u), %zu committed\n",
                stop == BARRY_LOCALIZATION_DEADLINE ? "deadline" : "limit", (unsigned)stop, count);
        return 3;
    }
    if (!count) {
        fputs("complete: no reads\n", stderr);
        return 4;
    }
    // Only check the known answer after processing all committed records.
    if (count != 1 || records[0].symbology != BARRY_CODE_39 ||
        records[0].text_length != 5 || memcmp(records[0].text, "BARRY", 5)) {
        fputs("unexpected fixture result\n", stderr);
        return 5;
    }
    return 0;
}
#endif
'''

_C = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include "fixture.h"

int main(int argc, char **argv) {
    uint8_t pixels[frame_bytes];
    uint64_t budget_ms;
    if (!prepare(argc, argv, pixels, &budget_ms)) return 1;

    BarryBarcode *records = malloc(capacity * sizeof *records);
    if (!records) {
        fputs("cannot allocate scan results\n", stderr);
        return 1;
    }
    BarryScanner *scanner = barry_scanner_new(0);
    if (!scanner) {
        fputs("cannot create scanner\n", stderr);
        free(records);
        return 1;
    }
    size_t count;
    uint8_t complete;
    uint32_t stop;
    double elapsed, localization;
    BarryExecutionInfo execution;
    int32_t status = barry_scan_gray(scanner, pixels, frame_bytes, width, height, stride,
        budget_ms, barry_symbology_selection_default(), 0, capacity, records, capacity,
        &count, &complete, &stop, &elapsed, &localization, &execution);
    barry_scanner_free(scanner);
    int result = report(status, records, count, complete, stop);
    free(records);
    return result;
}
'''

_CPP = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include "fixture.h"
#include <memory>
#include <new>

int main(int argc, char **argv) {
    uint8_t pixels[frame_bytes];
    uint64_t budget_ms;
    if (!prepare(argc, argv, pixels, &budget_ms)) return 1;

    std::unique_ptr<BarryBarcode[]> records(new (std::nothrow) BarryBarcode[capacity]);
    if (!records) {
        fputs("cannot allocate scan results\n", stderr);
        return 1;
    }
    using Owner = std::unique_ptr<BarryScanner, decltype(&barry_scanner_free)>;
    Owner scanner(barry_scanner_new(0), barry_scanner_free);
    if (!scanner) {
        fputs("cannot create scanner\n", stderr);
        return 1;
    }
    size_t count;
    uint8_t complete;
    uint32_t stop;
    double elapsed, localization;
    BarryExecutionInfo execution;
    const auto status = barry_scan_gray(scanner.get(), pixels, frame_bytes, width, height, stride,
        budget_ms, barry_symbology_selection_default(), 0, capacity, records.get(), capacity,
        &count, &complete, &stop, &elapsed, &localization, &execution);
    scanner.reset();  // Records are ours, even after the last operation.
    return report(status, records.get(), count, complete, stop);
}
'''

_SCANNER = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifndef BARRY_EXAMPLE_SCANNER_HPP
#define BARRY_EXAMPLE_SCANNER_HPP
#include "scan.h"
#include <memory>
#include <stdexcept>
#include <string>

// Example only. Construct, use and destroy on a single thread, even on failure.
class Scanner {
    std::unique_ptr<BarryScanner, decltype(&barry_scanner_free)> owner;

public:
    Scanner() : owner(nullptr, barry_scanner_free) {
        if (!compatible()) throw std::runtime_error("Barry ABI, options or family mask mismatch");
        owner.reset(barry_scanner_new(0));
        if (!owner) throw std::runtime_error("cannot create scanner");
    }
    Scanner(const Scanner&) = delete;
    Scanner& operator=(const Scanner&) = delete;

    // out belongs to the caller. Keep the whole buffer or copy individual values
    // before submitting another frame to the same buffer.
    void scan(const uint8_t *pixels, Raster image, uint64_t ms, BarrySymbologySelection selection,
              double submitted, uint32_t limit, Results& out) {
        auto status = scan_frame(owner.get(), pixels, image, ms, selection, submitted, limit, &out);
        if (status != BARRY_OK) throw std::runtime_error("scan failed: " + std::to_string(status));
    }
};
#endif
'''

_IMAGES = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifndef BARRY_EXAMPLE_IMAGES_H
#define BARRY_EXAMPLE_IMAGES_H
#include "scan.h"
#include <ctype.h>

// Indexed by the public format ID, not by a bit mask.
static const char *const families[] = {
    NULL, NULL, NULL, NULL, NULL, "CODE_128", "CODE_39", "CODE_93", NULL, NULL,
    "QR_CODE", "DATA_MATRIX", "PDF417", NULL, "AZTEC", "MAXICODE", "GS1_DATABAR",
    "DOTCODE", "EAN_UPC", "ITF", "HAN_XIN"
};

typedef struct {
    Raster raw;  // A zero width requests P5 instead.
    BarrySymbologySelection selection;
    uint64_t ms;
    uint32_t limit;
} Options;

static int number(const char *arg, uint64_t *value) {
    if (!*arg || arg[strspn(arg, "0123456789")]) return 0;
    errno = 0;
    *value = strtoull(arg, NULL, 10);
    return !errno;
}

static int raster(Raster *image, uint64_t width, uint64_t height, uint64_t stride) {
    if (!width || !height || width > 65535 || height > 65535 || width * height > 100000000 ||
        stride < width || stride > PTRDIFF_MAX || height - 1 > (PTRDIFF_MAX - width) / stride)
        return 0;
    image->width = (uint32_t)width;
    image->height = (uint32_t)height;
    image->stride = (size_t)stride;
    image->length = (size_t)((height - 1) * stride + width);
    return 1;
}

// Return the first input index, or zero on a malformed command.
static int parse(int argc, char **argv, Options *options) {
    options->raw.width = 0;
    options->selection = barry_symbology_selection_default();
    options->ms = 5000;
    options->limit = capacity;
    uint32_t mask = 0;
    int i = 1;
    while (i < argc && argv[i][0] == '-') {
        const char *flag = argv[i++];
        if (!strcmp(flag, "--")) break;
        if (i == argc) return 0;
        if (!strcmp(flag, "--raw")) {
            uint64_t width, height, stride;
            if (argc - i < 3 || !number(argv[i], &width) || !number(argv[i + 1], &height) ||
                !number(argv[i + 2], &stride) || !raster(&options->raw, width, height, stride))
                return 0;
            i += 3;
        } else if (!strcmp(flag, "--ms")) {
            if (!number(argv[i++], &options->ms)) return 0;
        } else if (!strcmp(flag, "--limit")) {
            uint64_t limit;
            if (!number(argv[i++], &limit) || !limit || limit > capacity) return 0;
            options->limit = (uint32_t)limit;
        } else if (!strcmp(flag, "--family")) {
            size_t id = 1, end = sizeof families / sizeof families[0];
            while (id < end && (!families[id] || strcmp(families[id], argv[i]))) ++id;
            if (id == end) return 0;
            mask |= 1u << (id - 1);
            ++i;
        } else return 0;
    }
    if (mask) options->selection.enabled = mask;
    return i < argc ? i : 0;
}

static int usage(const char *program) {
    fprintf(stderr, "usage: %s [--ms N] [--limit 1..32] [--family NAME]... "
            "[--raw WIDTH HEIGHT STRIDE] [--] FILE...\n", program);
    return 1;
}

// Skip comments only between tokens, never in the binary raster. Consume one
// separator after the last digit; otherwise a first pixel of 10 or 32 is lost.
static int pgm_number(FILE *file, uint32_t *value) {
    int c = fgetc(file);
    for (;;) {
        while (isspace(c)) c = fgetc(file);
        if (c != '#') break;
        do c = fgetc(file); while (c != EOF && c != '\n' && c != '\r');
    }
    if (!isdigit(c)) return 0;
    uint32_t n = 0;
    do {
        n = n * 10 + (uint32_t)(c - '0');
        if (n > 65535) return 0;
        c = fgetc(file);
    } while (isdigit(c));
    if (!isspace(c)) return 0;
    if (c == '\r') {
        c = fgetc(file);
        if (c != '\n' && c != EOF && ungetc(c, file) == EOF) return 0;
    }
    *value = n;
    return 1;
}

static int pgm(FILE *file, Raster *image) {
    uint32_t width, height, maxval;
    return fgetc(file) == 'P' && fgetc(file) == '5' && isspace(fgetc(file)) &&
           pgm_number(file, &width) && pgm_number(file, &height) && pgm_number(file, &maxval) &&
           maxval == 255 && raster(image, width, height, width);
}

// Require one seekable image. Check the measured span before allocating, then
// read only through the last pixel. Windows long is 32 bits even on Win64.
#ifdef _WIN32
#define image_tell _ftelli64
#define image_seek _fseeki64
#else
#define image_tell ftell
#define image_seek fseek
#endif
static int fits(FILE *file, const Raster *image) {
    int64_t start = image_tell(file);
    if (start < 0 || image_seek(file, 0, SEEK_END)) return 0;
    int64_t end = image_tell(file);
    if (end < start || image_seek(file, start, SEEK_SET)) return 0;
    size_t bytes = (size_t)(end - start);
    return bytes >= image->length && bytes - image->length <= image->stride - image->width;
}
#undef image_tell
#undef image_seek

static int load(const char *path, const Options *options, Raster *image, uint8_t **pixels) {
    FILE *file = fopen(path, "rb");
    if (!file) {
        perror(path);
        return 1;
    }
    int status = 0;
    if (options->raw.width) *image = options->raw;
    else if (!pgm(file, image)) status = 1;
    if (status || !fits(file, image)) {
        fprintf(stderr, "%s: invalid header, dimensions or raster length\n", path);
        status = 1;
    } else {
        *pixels = (uint8_t *)malloc(image->length);
        if (!*pixels) {
            fputs("cannot allocate pixels\n", stderr);
            status = 2;
        } else if (fread(*pixels, 1, image->length, file) != image->length) {
            fprintf(stderr, "%s: short raster read\n", path);
            free(*pixels);
            status = 1;
        }
    }
    fclose(file);
    return status;
}

static void text_json(const char *text, uint32_t length) {
    putchar('"');
    for (uint32_t i = 0; i < length; ++i) {
        unsigned c = (unsigned char)text[i];
        if (c < 32 || c == 127) printf("\\u%04x", c);
        else {
            if (c == '"' || c == '\\') putchar('\\');
            putchar((int)c);
        }
    }
    putchar('"');
}

static void hex_json(const uint8_t *data, uint32_t length) {
    putchar('"');
    for (uint32_t i = 0; i < length; ++i) printf("%02x", (unsigned)data[i]);
    putchar('"');
}

static void record_json(const BarryBarcode *record) {
    const uint8_t *bytes = NULL;
    uint32_t length = 0;
    int has_text = 1;
    switch (record->symbology) {
    case BARRY_DATA_MATRIX:
        bytes = record->dm_payload;
        length = record->dm_payload_length;
        has_text = record->dm_info.has_text;
        break;
    case BARRY_PDF417:
        bytes = record->pdf417_info.payload;
        length = record->pdf417_info.payload_length;
        has_text = record->pdf417_info.has_text;
        break;
    case BARRY_AZTEC:
        bytes = record->aztec_info.payload;
        length = record->aztec_info.payload_length;
        has_text = record->aztec_info.has_text;
        break;
    case BARRY_MAXICODE:
        bytes = record->maxicode_info.payload;
        length = record->maxicode_info.payload_length;
        has_text = record->maxicode_info.has_text;
        break;
    case BARRY_DOTCODE:
        bytes = record->dotcode_info.payload;
        length = record->dotcode_info.payload_length;
        has_text = record->dotcode_info.has_text;
        break;
    case BARRY_HAN_XIN:
        bytes = record->han_xin_info.payload;
        length = record->han_xin_info.payload_length;
        has_text = record->han_xin_info.has_text;
        break;
    }
    printf("{\"family\":\"%s\",\"text\":", families[record->symbology]);
    if (has_text) text_json(record->text, record->text_length);
    else fputs("null", stdout);
    fputs(",\"bytes\":", stdout);
    if (bytes) hex_json(bytes, length);
    else fputs("null", stdout);
    if (record->symbology == BARRY_GS1_DATABAR) {
        const BarryDataBarInfo *info = &record->data_bar_info;
        fputs(",\"packets\":[", stdout);
        for (unsigned i = 0; i < info->packet_count; ++i) {
            const BarryDataBarPacketSpan *span = &info->packets[i];
            if (i) putchar(',');
            printf("{\"identifier\":%u,\"bytes\":", (unsigned)span->identifier);
            hex_json(info->packet_bytes + span->offset, span->length);
            putchar('}');
        }
        putchar(']');
    }
    printf(",\"bounds\":[%u,%u,%u,%u],\"corners\":[", (unsigned)record->left,
           (unsigned)record->top, (unsigned)record->right, (unsigned)record->bottom);
    for (unsigned i = 0; i < 8; ++i) printf("%s%.17g", i ? "," : "", record->corners[i]);
    fputs("]}", stdout);
}

// Serialize every committed value before either buffer can be reused.
static int write_frame(int frame, Raster image, const Results *out) {
    static const char *const stops[] = {"complete", "deadline", "region_limit", "work_limit"};
    printf("{\"frame\":%d,\"width\":%u,\"height\":%u,\"complete\":%s,\"stop\":\"%s\",\"records\":[",
           frame, (unsigned)image.width, (unsigned)image.height,
           out->complete ? "true" : "false", stops[out->stop]);
    for (size_t i = 0; i < out->count; ++i) {
        if (i) putchar(',');
        record_json(&out->records[i]);
    }
    puts("]}");
    if (fflush(stdout) || ferror(stdout)) {
        fputs("cannot write scan results\n", stderr);
        return 0;
    }
    return 1;
}
#endif
'''

_IMAGES_C = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include "images.h"

int main(int argc, char **argv) {
    Options options;
    int first = parse(argc, argv, &options);
    if (!first) return usage(argv[0]);
    if (!compatible()) {
        fputs("Barry ABI, options or family mask mismatch\n", stderr);
        return 2;
    }
    Results *out = malloc(sizeof *out);
    BarryScanner *scanner = barry_scanner_new(0);
    int status = 0, partial = 0;
    if (!out || !scanner) {
        fputs("cannot allocate scanner or output\n", stderr);
        status = 2;
    }
    for (int i = first; !status && i < argc; ++i) {
        double submitted = barry_clock_now();
        Raster image;
        uint8_t *pixels;
        status = load(argv[i], &options, &image, &pixels);
        if (status) break;
        int32_t code = scan_frame(scanner, pixels, image, options.ms, options.selection,
                                  submitted, options.limit, out);
        free(pixels);
        if (code != BARRY_OK) {
            fprintf(stderr, "scan failed: %d\n", (int)code);
            status = 2;
            break;
        }
        if (!write_frame(i - first + 1, image, out)) status = 2;
        if (!out->complete) partial = 1;
    }
    barry_scanner_free(scanner);
    free(out);
    return status ? status : (partial ? 3 : 0);
}
'''

_IMAGES_CPP = r'''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include "images.h"
#include "scanner.hpp"

int main(int argc, char **argv) {
    Options options;
    int first = parse(argc, argv, &options);
    if (!first) return usage(argv[0]);
    try {
        Scanner scanner;
        std::unique_ptr<Results> out(new Results);
        bool partial = false;
        for (int i = first; i < argc; ++i) {
            double submitted = barry_clock_now();
            Raster image;
            uint8_t *data;
            int status = load(argv[i], &options, &image, &data);
            if (status) return status;
            std::unique_ptr<uint8_t, decltype(&free)> pixels(data, free);
            scanner.scan(pixels.get(), image, options.ms, options.selection, submitted,
                         options.limit, *out);
            if (!write_frame(i - first + 1, image, out.get())) return 2;
            if (!out->complete) partial = true;
        }
        return partial ? 3 : 0;
    } catch (const std::exception& error) {
        fprintf(stderr, "%s\n", error.what());
        return 2;
    }
}
'''

_CONFIG = r'''# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
cmake_minimum_required(VERSION 3.20)
include(CheckSourceCompiles)

function(_barry_import)
    if(CMAKE_SYSTEM_NAME STREQUAL "Darwin")
        set(os macos)
        set(shared libbarry.dylib)
        list(LENGTH CMAKE_OSX_ARCHITECTURES arch_count)
        if(arch_count GREATER 1)
            message(FATAL_ERROR "Select a single macOS process architecture per build tree")
        endif()
    elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
        set(os linux)
        set(shared libbarry.so)
    elseif(CMAKE_SYSTEM_NAME STREQUAL "Windows")
        set(os windows)
        set(shared barry.dll)
    else()
        message(FATAL_ERROR "Unsupported Barry desktop system: ${CMAKE_SYSTEM_NAME}")
    endif()
    if(Barry_TARGET STREQUAL "${os}-x86_64")
        set(arch "defined(__x86_64__) || defined(_M_X64)")
    elseif(Barry_TARGET STREQUAL "${os}-arm64")
        set(arch "defined(__aarch64__) || defined(_M_ARM64)")
    else()
        message(FATAL_ERROR "Set Barry_TARGET to ${os}-x86_64 or ${os}-arm64 for the consuming process")
    endif()
    # The compiler target can differ from CMAKE_HOST_SYSTEM_PROCESSOR under translation.
    set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
    foreach(lang IN ITEMS C CXX)
        if(CMAKE_${lang}_COMPILER_LOADED)
            string(MAKE_C_IDENTIFIER "Barry_${lang}_${Barry_TARGET}_compatible" check)
            check_source_compiles(${lang} "
                #if !(${arch}) || defined(_M_ARM64EC)
                #error wrong CPU
                #endif
                #ifdef __linux__
                #include <features.h>
                #if !__GLIBC_PREREQ(@GLIBC@)
                #error glibc target does not meet the library minimum
                #endif
                #endif
                int main(void) { return 0; }" ${check})
            if(NOT ${check} OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
                message(FATAL_ERROR "${lang} compiler target or libc incompatible with ${Barry_TARGET}")
            endif()
        endif()
    endforeach()
    get_filename_component(dir "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../native/${Barry_TARGET}" ABSOLUTE)
    if(TARGET Barry::shared)
        get_target_property(existing Barry::shared IMPORTED_LOCATION)
        if(NOT existing STREQUAL "${dir}/${shared}")
            message(FATAL_ERROR "Cannot mix Barry SDKs or process targets")
        endif()
        return()
    endif()
    add_library(Barry::shared SHARED IMPORTED)
    set_target_properties(Barry::shared PROPERTIES IMPORTED_LOCATION "${dir}/${shared}"
                          INTERFACE_INCLUDE_DIRECTORIES "${dir}")
    if(WIN32)
        set(implib barry.lib)
        if(MINGW AND EXISTS "${dir}/libbarry.dll.a")
            set(implib libbarry.dll.a)
        endif()
        set_property(TARGET Barry::shared PROPERTY IMPORTED_IMPLIB "${dir}/${implib}")
        if(NOT MINGW OR NOT (CMAKE_C_COMPILER_ID STREQUAL "Clang" OR CMAKE_CXX_COMPILER_ID STREQUAL "Clang"))
            return() # MSVC ABI consumers use the DLL, not the gnullvm archive.
        endif()
        set(archive barry-static.lib)
    else()
        set(archive libbarry.a)
    endif()
    add_library(Barry::static STATIC IMPORTED)
    set_target_properties(Barry::static PROPERTIES IMPORTED_LOCATION "${dir}/${archive}"
                          INTERFACE_INCLUDE_DIRECTORIES "${dir}")
    # One linker group after the archive preserves the recorded order and repetitions.
    file(STRINGS "${dir}/barry-static.rsp" libs)
    list(JOIN libs "," ordered)
    target_link_libraries(Barry::static INTERFACE "-Wl,${ordered}")
    if(WIN32)
        target_link_options(Barry::static INTERFACE -static)
    endif()
endfunction()
_barry_import()
'''

_PROJECT = r'''# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
cmake_minimum_required(VERSION 3.20)
project(BarryExamples LANGUAGES C CXX)
option(BARRY_STATIC "Link the implementation instead of the shared library" OFF)
find_package(Barry CONFIG REQUIRED PATHS "${CMAKE_CURRENT_LIST_DIR}/../cmake" NO_DEFAULT_PATH)
foreach(sample IN ITEMS scan images)
    add_executable(${sample}-c ${sample}.c)
    add_executable(${sample}-cpp ${sample}.cpp)
    target_compile_features(${sample}-c PRIVATE c_std_11)
    target_compile_features(${sample}-cpp PRIVATE cxx_std_17)
endforeach()
if(NOT BARRY_STATIC)
    # All programs live in the same output directory. Stage the runtime once,
    # even with a parallel build, and also when building only one program.
    # CMP0112 (NEW in CMake 3.19) lets us read the output directory without
    # making staging depend on the executable it must precede.
    add_custom_target(stage-barry COMMAND "${CMAKE_COMMAND}" -E copy_if_different
                      "$<TARGET_FILE:Barry::shared>" "$<TARGET_FILE_DIR:scan-c>" VERBATIM)
endif()
foreach(app IN ITEMS scan-c scan-cpp images-c images-cpp)
    if(BARRY_STATIC)
        if(NOT TARGET Barry::static)
            message(FATAL_ERROR "Use LLVM-MinGW for Barry static linking on Windows or select the DLL")
        endif()
        target_link_libraries(${app} PRIVATE Barry::static)
    else()
        target_link_libraries(${app} PRIVATE Barry::shared)
        if(APPLE)
            set(loader "@loader_path")
        elseif(UNIX)
            set(loader "$ORIGIN")
        endif()
        set_target_properties(${app} PROPERTIES BUILD_WITH_INSTALL_RPATH YES INSTALL_RPATH "${loader}")
        add_dependencies(${app} stage-barry)
    endif()
endforeach()
'''

_GUIDE = r'''# Scan with C or C++

Library release: `@VERSION@`.

Run commands from the **extracted root**. Use the architecture of the program you
will run, not the producer or physical CPU. An x86_64 application under translation
needs x86_64. Pick one directory under `native/`:

| Target | Minimum | Toolchain for compiling the examples |
| --- | --- | --- |
| `linux-x86_64`, `linux-arm64` | glibc @LINUX@, **not musl** | GCC or Clang with matching glibc development files and libgcc |
| `macos-x86_64`, `macos-arm64` | macOS @MACOS@ | Xcode Command Line Tools with a matching macOS SDK |
| `windows-x86_64`, `windows-arm64` | Windows @WINDOWS@, UCRT | VS 2022 C++ tools and Windows SDK for DLL imports, or LLVM-MinGW UCRT |

Install these prerequisites before going offline; no JVM, image decoder or Barry
installation is needed. Use C11 or C++17. Your compiler, C++ runtime, application
and sysroot may require newer systems than the library. Rebuild FFI declarations
and result buffers with **this target's** `barry.h`; do not reuse old layouts.
Include it with the platform's default packing: pop any reduced `#pragma pack`
first and remove `/Zp4` or `-fpack-struct`. A layout diagnostic is a build error,
not something a runtime version probe can fix. `BarryBarcode` needs 8-byte
alignment and a 42,632-byte stride; the by-value selection needs 40 bytes and
4-byte alignment. The header does not change the packing of surrounding code.

The first scan should print `CODE_39: BARRY`. Then [scan your own files](#scan-your-files).
No CMake? Use the [direct compiler commands](#direct-commands-without-cmake).

## No compiler: check shared loading

Use the matching row above. On Linux set `target=linux-arm64` instead for ARM;
on macOS use `target=macos-arm64` or `target=macos-x86_64` and `lib=libbarry.dylib`.

```sh
target=linux-x86_64
lib=libbarry.so
d="$PWD/native/$target"
"$d/barry-c-shared" --library "$d/$lib" --self-test
```

In PowerShell (change `x86_64` to `arm64` for ARM64):

```powershell
$target = 'windows-x86_64'
$d = (Resolve-Path "native/$target").Path
& "$d/barry-c-shared.exe" --library "$d/barry.dll" --self-test
```

Expect exit 0 and `{"self_test":true}`. Use an **absolute** library path. A loader
failure means check the architecture, OS/runtime, file permissions and actual
library location, not the input pixels. Static regression programs are standalone
build controls, not part of this download.

## First scan with CMake

Install CMake 3.20+ and Ninja. With `target` set as above, choose a fresh build
directory per target and toolchain. On macOS explicitly set the output architecture:

```sh
if [ "${target%%-*}" = macos ]; then
  export CMAKE_OSX_ARCHITECTURES="${target#macos-}"
  export MACOSX_DEPLOYMENT_TARGET=@MACOS@
fi
cmake -S examples -B build -G Ninja -DBarry_TARGET="$target" -DCMAKE_OSX_ARCHITECTURES="${CMAKE_OSX_ARCHITECTURES:-}"
cmake --build build
./build/scan-c examples/barry.gray
./build/scan-cpp examples/barry.gray
```

For static linking use the same commands with `build-static` as the build
directory, adding `-DBARRY_STATIC=ON` to configure. On Windows, use a matching
x64 or ARM64 Developer PowerShell for VS 2022 (MSVC or clang-cl, DLL only):

```powershell
cmake -S examples -B build -G Ninja "-DBarry_TARGET=$target"
cmake --build build
.\build\scan-c.exe examples/barry.gray
.\build\scan-cpp.exe examples/barry.gray
```

For Windows static builds use a native PowerShell with LLVM-MinGW UCRT's `bin`
on PATH. Set `$cpu` to `aarch64` for `windows-arm64`, `x86_64` otherwise:

```powershell
$cpu = if ($target -eq 'windows-arm64') { 'aarch64' } else { 'x86_64' }
$cc = "$cpu-w64-mingw32-clang"
$cxx = "$cpu-w64-mingw32-clang++"
cmake -S examples -B build-static -G Ninja "-DBarry_TARGET=$target" -DBARRY_STATIC=ON "-DCMAKE_C_COMPILER=$cc" "-DCMAKE_CXX_COMPILER=$cxx"
cmake --build build-static
.\build-static\scan-c.exe examples/barry.gray
.\build-static\scan-cpp.exe examples/barry.gray
```

The [sample project](CMakeLists.txt) copies the shared runtime beside each shared
executable. To use the [imports](../cmake/BarryConfig.cmake) in another project,
pass `-DBarry_DIR="/absolute path/to/extracted root/cmake"` and the same
`-DBarry_TARGET` at configure time. After defining your executable `app`:

```cmake
find_package(Barry CONFIG REQUIRED)
target_link_libraries(app PRIVATE Barry::shared) # or Barry::static, not both
```

Keep the SDK tree together and configure afresh after moving it. Imports supply
headers and link dependencies, not runtime deployment. For `Barry::shared`, copy
`$<TARGET_FILE:Barry::shared>` and set the loader path as in the sample. Windows
MSVC and clang-cl get `barry.lib` as the import library; GNU-style drivers use
`libbarry.dll.a` when available. Both require `barry.dll` at runtime.

## Scan your files

The same build produces [images-c](images.c) and [images-cpp](images.cpp).
Unlike the first scan these never compare a result with an expected answer.
Try the supplied [P5 image](barry.pgm), then substitute your own paths.
For a static build replace `build` with `build-static` throughout.

```sh
./build/images-c examples/barry.pgm
./build/images-cpp --ms 5000 --raw 405 100 405 examples/barry.gray examples/barry.gray
./build/images-c --family CODE_39 --family QR_CODE --ms 250 examples/barry.pgm
```

```powershell
.\build\images-c.exe examples/barry.pgm
.\build\images-cpp.exe --ms 5000 --raw 405 100 405 examples/barry.gray examples/barry.gray
.\build\images-c.exe --family CODE_39 --family QR_CODE --ms 250 examples/barry.pgm
```

- Give one or more seekable files, in order. Quote paths containing spaces.
  Put options before the paths; `--` ends options. Each file is a new top-down
  8-bit grayscale frame, black 0 to white 255, already oriented by the caller.
- Default: one binary PGM (`P5`, maxval 255) per file. Dimensions can vary.
  Use one whitespace separator (LF or CRLF for a line break) after `255`;
  everything following is raster data. No PNG/JPEG decoder is linked.
- `--raw WIDTH HEIGHT STRIDE` uses the same dimensions for every file. Stride
  is the byte distance between row starts, at least the width. Include the
  padding between rows; the final row needs only its pixels. Accepted length:
  `(HEIGHT - 1) * STRIDE + WIDTH` through `HEIGHT * STRIDE`. Both formats
  require dimensions 1–65535 and at most 100,000,000 pixels. The [reader](images.h)
  checks the span before allocating pixels and rejects short or extra rasters.
- Omit `--family` for all families or repeat it with exact public names from
  `barry.h` minus `BARRY_` (for example `DATA_MATRIX`). The filter sets bit
  `ID - 1` before search, without altering the default subtype policies.
  `--limit N` bounds regions per frame (1–32, default 32).
- `--ms N` is a fresh per-file budget (default 5000; 0 unlimited). Both loops
  sample `barry_clock_now()` before reading each file and pass that timestamp
  and the full duration once. No queue, replay or reset after I/O. This is not
  a hard interruption of a slow file read. Try `--ms 1` for an incomplete frame.

Read one UTF-8 JSON object per line. `frame` is the one-based input position.
Use `width`, `height`, `bounds` (clipped left/top/right/bottom, exclusive
right/bottom) and `corners` (four unclipped x,y pairs) **only on that frame**.
`records` includes every committed read even when `complete` is false and
`stop` is `deadline`, `region_limit` or `work_limit`. An empty list with
`stop: complete` means no reads in the configured passes, not proof of absence.
An incomplete empty list means no read committed before the stop. A partial
frame does not cancel later frames.

`text` is counted UTF-8, including escaped controls and interior NUL; `null`
means unavailable, `""` means available but empty. `bytes` is lowercase hex
of the independent payload where supplied, otherwise `null`. DataBar extra
transmissions appear separately in `packets`. Never use decoded data as commands.
Exit 0 means every frame completed, 3 means at least one partial, 1 means
invalid arguments/input, 2 means setup, scan or output failure. On an error
the loop stops; earlier frames already written remain valid.

Both loops allocate output on the heap, serialize it before reuse, and release
the scanner on its creator thread. The sample-only [C++17 owner](scanner.hpp)
cannot be copied or moved; exceptions unwind it and the pixel/output buffers.
To retain records in memory, use a separate heap `Results` per retained frame,
or copy just the committed `BarryBarcode` values before overwriting the buffer.
`barry_barcode_aztec()` returns null for null or non-Aztec input. A returned
pointer borrows the active detail from the record, not the scanner. Keep that
record alive and unchanged, and reacquire from a retained copy when needed.

## Direct commands without CMake

Use `d`, `target` and `lib` from the Unix self-test. Use a native matching
compiler on Linux. On macOS pass `-arch` even under translation. The response file
contains the selected `link-settings.json` system arguments in order. Keep it
after the archive; static Barry still needs platform runtime libraries.

```sh
mkdir direct
case "$target" in
  macos-*) set -- -arch "${target#macos-}" -mmacosx-version-min=@MACOS@; loader=@loader_path ;;
  linux-*) set --; loader='$ORIGIN' ;;
esac
cc "$@" -std=c11 -I"$d" examples/scan.c "$d/libbarry.a" "@$d/barry-static.rsp" -o direct/c-static
c++ "$@" -std=c++17 -I"$d" examples/scan.cpp "$d/libbarry.a" "@$d/barry-static.rsp" -o direct/cpp-static
cp "$d/$lib" direct/
cc "$@" -std=c11 -I"$d" examples/scan.c "$d/$lib" "-Wl,-rpath,$loader" -o direct/c-shared
c++ "$@" -std=c++17 -I"$d" examples/scan.cpp "$d/$lib" "-Wl,-rpath,$loader" -o direct/cpp-shared
for app in direct/c-static direct/cpp-static direct/c-shared direct/cpp-shared; do
  "$app" examples/barry.gray || exit 1
done
```

The live-input programs take the same compiler and linker flags. For example,
with the shell variables and copied library above:

```sh
cc "$@" -std=c11 -I"$d" examples/images.c "$d/$lib" "-Wl,-rpath,$loader" -o direct/images-c
c++ "$@" -std=c++17 -I"$d" examples/images.cpp "$d/libbarry.a" "@$d/barry-static.rsp" -o direct/images-cpp
direct/images-c examples/barry.pgm
direct/images-cpp --raw 405 100 405 examples/barry.gray
```

Linux searches relative to the executable via literal `$ORIGIN` for `libbarry.so`;
macOS resolves `@rpath/libbarry.dylib` via the executable's `@loader_path`.
Keep the library in that directory. Do not rely on the current working directory
or a globally installed Barry. Check for path overrides if the contract differs.

In Developer PowerShell, with `$d` from the Windows self-test:

```powershell
New-Item -ItemType Directory direct
Copy-Item "$d/barry.dll" direct/
cl /nologo /std:c11 "/I$d" examples/scan.c "$d/barry.lib" /Fodirect/c.obj /Fedirect/c-shared.exe
cl /nologo /std:c++17 /EHsc "/I$d" examples/scan.cpp "$d/barry.lib" /Fodirect/cpp.obj /Fedirect/cpp-shared.exe
.\direct\c-shared.exe examples/barry.gray
.\direct\cpp-shared.exe examples/barry.gray
cl /nologo /std:c11 "/I$d" examples/images.c "$d/barry.lib" /Fodirect/images-c.obj /Fedirect/images-c.exe
cl /nologo /std:c++17 /EHsc "/I$d" examples/images.cpp "$d/barry.lib" /Fodirect/images-cpp.obj /Fedirect/images-cpp.exe
.\direct\images-c.exe examples/barry.pgm
.\direct\images-cpp.exe --raw 405 100 405 examples/barry.gray
```

For LLVM-MinGW in PowerShell, set `$d`, `$cc` and `$cxx` as above. Only
`barry-static.lib` is the static implementation. To use the DLL instead, replace
`"$d/barry-static.lib" "@$d/barry-static.rsp"` with `"$d/libbarry.dll.a"` when
provided (otherwise `"$d/barry.lib"`) and copy `barry.dll` beside the executables.

```powershell
& $cc -static -std=c11 "-I$d" examples/scan.c "$d/barry-static.lib" "@$d/barry-static.rsp" -o c-static.exe
& $cxx -static -std=c++17 "-I$d" examples/scan.cpp "$d/barry-static.lib" "@$d/barry-static.rsp" -o cpp-static.exe
.\c-static.exe examples/barry.gray
.\cpp-static.exe examples/barry.gray
& $cc -static -std=c11 "-I$d" examples/images.c "$d/barry-static.lib" "@$d/barry-static.rsp" -o images-c.exe
& $cxx -static -std=c++17 "-I$d" examples/images.cpp "$d/barry-static.lib" "@$d/barry-static.rsp" -o images-cpp.exe
.\images-c.exe examples/barry.pgm
.\images-cpp.exe --raw 405 100 405 examples/barry.gray
```

## Results and ownership

Both [C](scan.c) and [C++](scan.cpp) should print `CODE_39: BARRY` and exit 0.
They read [barry.gray](barry.gray), exactly 405 × 100 top-down 8-bit grayscale
pixels, stride 405 bytes, black 0 and white 255. [barry.png](barry.png) is a
preview, **not** raw input. The [common code](scan.h) probes the ABI, options
contract and family mask before scanning; [fixture.h](fixture.h) checks the result only afterwards.
Exit 1 is setup or input failure; 2 is a scan error. Exit 3 means a partial scan:
keep committed records and check the stop reason. Try appending `1` for a 1 ms
deadline. Omitted or zero milliseconds means unlimited; a wrapper should preserve
the original monotonic entry time and full budget, not restart a timer. Exit 4
is a complete scan with no reads, not proof of absence. Exit 5 means a different
result than the fixture. A successful sample does not qualify other inputs.

In a loop reuse one scanner sequentially on its creator thread, then free it there.
Allocate `max_regions` records on the heap before scanning, not a large stack
array or a speculative scan to size the output. Keep pixels immutable through
return. Results survive scanner reuse and closure; preserve them before overwriting
the array. Use `text_length`, never `strlen`; interior NUL and whitespace are data.
For other families consult the header: text may be unavailable even when exact
counted binary payloads are present. Read only the active detail member. Pair
geometry with the analyzed frame: corners are unclipped; clipped bounds have
exclusive right and bottom edges. See the [root guide](../README.md) for notices
and redistribution restrictions before sharing anything.
'''


def _response(path: Path, target: str, triple: str) -> bytes:
    settings = json.loads(path.read_bytes())
    if settings.get('target') != target or settings.get('triple') != triple:
        raise ValueError(f'{path}: wrong static link target or triple for {target}')
    # Only ordinary system libraries may enter both the compiler response file
    # and CMake's comma-separated -Wl argument. Never inject paths or options.
    value = settings.get('native_static_libs')
    flags = shlex.split(value) if isinstance(value, str) else []
    if not flags or any(not re.fullmatch(r'-l[A-Za-z0-9_+.-]+', flag) for flag in flags):
        raise ValueError(f'{path}: unsupported desktop native_static_libs')
    return ('\n'.join(flags) + '\n').encode('ascii')


def files(version: str, dist: Path) -> dict[str, bytes]:
    """Render imports and examples from the authenticated desktop selection."""
    from native_tools import DESKTOP_PLATFORMS, MANIFEST, targets
    from release_version import validate_version
    from sdk_fixture import first_gray

    definitions = targets()
    contract = json.loads(MANIFEST.read_bytes())
    header = (_HEADER.replace('@ABI@', str(contract['abi']))
              .replace('@OPTIONS@', str(contract['options_contract']))
              .replace('@MASK@', hex(contract['supported_symbologies'])))
    guide = _GUIDE.replace('@VERSION@', validate_version(version))
    config = _CONFIG.replace('@GLIBC@', definitions['linux-x86_64']['minimum'].replace('.', ', '))
    for os_name in ('linux', 'macos', 'windows'):
        minimum = definitions[f'{os_name}-x86_64']['minimum']
        if minimum != definitions[f'{os_name}-arm64']['minimum']:
            raise ValueError(f'{os_name}: desktop guide requires a common floor for both architectures')
        guide = guide.replace(f'@{os_name.upper()}@', minimum)
    result = {'examples/README.md': guide.encode(), 'examples/scan.h': header.encode(),
              'examples/scan.c': _C.encode(), 'examples/scan.cpp': _CPP.encode(),
              'examples/fixture.h': _FIXTURE.encode(), 'examples/scanner.hpp': _SCANNER.encode(),
              'examples/images.h': _IMAGES.encode(), 'examples/images.c': _IMAGES_C.encode(),
              'examples/images.cpp': _IMAGES_CPP.encode(),
              'examples/barry.pgm': b'P5\n405 100\n255\n' + first_gray(),
              'examples/CMakeLists.txt': _PROJECT.encode(), 'cmake/BarryConfig.cmake': config.encode()}
    for key in DESKTOP_PLATFORMS:
        directory = f'native/{key}'
        result[f'{directory}/barry-static.rsp'] = _response(
            dist / directory / 'link-settings.json', key, definitions[key]['triple'])
    return result
