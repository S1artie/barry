# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
cmake_minimum_required(VERSION 3.20)
project(BarryCppImageExample LANGUAGES C CXX)
include("${CMAKE_CURRENT_LIST_DIR}/../common/BarryExample.cmake")
barry_image_example(barry-cpp-example "${CMAKE_CURRENT_LIST_DIR}/barry_scan.cpp")
target_compile_features(barry-cpp-example PRIVATE cxx_std_17)
set_target_properties(barry-cpp-example PROPERTIES CXX_EXTENSIONS OFF)
