// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';

import 'package:barry/barry.dart';

import 'still_native.dart' if (dart.library.js_interop) 'still_web.dart' as platform;

/// Offloads image decoding and returns one frame for display and recognition.
/// The caller checks that [generation] is still current before adopting it.
Future<GrayFrame> normalizeStill(Uint8List encoded, int generation) async {
  final raster = await platform.normalizeRaster(encoded, generation);
  return GrayFrame(
    raster.bytes,
    width: raster.width,
    height: raster.height,
    stride: raster.width,
  );
}
