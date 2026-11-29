# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
cmake_minimum_required(VERSION 3.20)
project(BarryCImageExample LANGUAGES C)
include("${CMAKE_CURRENT_LIST_DIR}/../common/BarryExample.cmake")
barry_image_example(barry-c-example "${CMAKE_CURRENT_LIST_DIR}/barry_scan.c")
