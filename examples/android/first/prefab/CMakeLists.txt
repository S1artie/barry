# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
cmake_minimum_required(VERSION 3.22)
project(first_scan LANGUAGES C)
find_package(barry REQUIRED CONFIG)
add_library(first_scan SHARED scan.c)
target_include_directories(first_scan PRIVATE "${CONTRACT_DIR}")
target_link_libraries(first_scan PRIVATE barry::barry)
target_link_options(first_scan PRIVATE -Wl,-z,max-page-size=16384 -Wl,-z,common-page-size=16384)
