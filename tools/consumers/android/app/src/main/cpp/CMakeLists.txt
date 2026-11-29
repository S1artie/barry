# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
cmake_minimum_required(VERSION 3.22.1)
project(barry_android_smoke LANGUAGES CXX)
find_package(barry REQUIRED CONFIG)
add_library(barry_smoke SHARED smoke.cpp)
target_compile_features(barry_smoke PRIVATE cxx_std_17)
target_link_libraries(barry_smoke PRIVATE barry::barry)
# max-page-size aligns LOADs; common-page-size also pads RELRO for16KiB loaders.
target_link_options(barry_smoke PRIVATE
    "-Wl,-z,max-page-size=16384" "-Wl,-z,common-page-size=16384")
