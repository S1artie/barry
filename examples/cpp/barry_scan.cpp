// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include "details.h"
#include "image.h"
#include <cstdio>
#include <exception>
#include <memory>
#include <stdexcept>

namespace {
struct Image {
    ExampleImage value{};
    Image() = default;
    Image(const Image &) = delete;
    Image &operator=(const Image &) = delete;
    ~Image() { example_image_free(&value); }
};
}

int main(int argc, char **argv) {
    if (argc != 2) { std::fprintf(stderr, "Usage: %s IMAGE\n", argv[0]); return 2; }
    try {
        if (barry_abi_version() != 16 || barry_options_contract_version() != 6
            || barry_supported_symbologies() != 0xfee70u)
            throw std::runtime_error("Barry ABI16/options6 with all thirteen families required; select a compatible BARRY_DIST and rebuild.");
        const auto selection = barry_symbology_selection_default();
        Image image;
        char error[256];
        if (!example_image_load(argv[1], &image.value, error, sizeof error)) throw std::runtime_error(error);
        std::unique_ptr<BarryBarcode[]> records(new BarryBarcode[32]);
        const std::unique_ptr<BarryScanner, decltype(&barry_scanner_free)> scanner(barry_scanner_new(0), &barry_scanner_free);
        if (!scanner) throw std::runtime_error("Cannot create the native scanner; check native resources.");
        size_t count = 0;
        uint8_t complete = 0;
        uint32_t stop = 0;
        double elapsed = 0, localization = 0;
        BarryExecutionInfo execution;
        const auto &frame = image.value;
        const int32_t status = barry_scan_gray(scanner.get(), frame.pixels, static_cast<size_t>(frame.width) * frame.height,
            frame.width, frame.height, frame.width, 0, selection, 0, 32, records.get(), 32,
            &count, &complete, &stop, &elapsed, &localization, &execution);
        if (status != BARRY_OK) throw std::runtime_error(example_status_message(status));
        if (!example_print_result(frame.width, frame.height, records.get(), count, complete, stop, elapsed, localization, &execution))
            throw std::runtime_error("Cannot write scan details to stdout.");
        return 0;
    } catch (const std::exception &error) {
        std::fprintf(stderr, "%s: %s\n", argv[1], error.what());
        return 1;
    }
}
