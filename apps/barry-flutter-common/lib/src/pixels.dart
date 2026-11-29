// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';

import 'package:barry/barry.dart';

void _checkPlane(Uint8List bytes, int width, int height, int rowStride,
    int pixelStride, int channels) {
  if (width < 1 || height < 1 || width > 65535 || height > 65535 ||
      width * height > 100000000 || pixelStride < channels ||
      pixelStride > 0xffffffff || rowStride > 0xffffffff) {
    throw const FormatException('Unsupported camera dimensions or pixel stride');
  }
  final last = (width - 1) * pixelStride + channels;
  if (rowStride < last || last > bytes.length ||
      (height > 1 && rowStride > (bytes.length - last) ~/ (height - 1))) {
    throw const FormatException('Camera plane is shorter than its declared pixel window');
  }
}

/// Retain a Y plane independently of the camera callback. Respect view offsets
/// and keep unit-stride pitch; non-unit pixel spacing requires packing.
GrayFrame grayFromY(Uint8List bytes, {required int width, required int height,
    required int rowStride, int pixelStride = 1}) {
  _checkPlane(bytes, width, height, rowStride, pixelStride, 1);
  if (pixelStride == 1) {
    final end = (height - 1) * rowStride + width;
    return GrayFrame(Uint8List(end)..setRange(0, end, bytes), width: width,
        height: height, stride: rowStride);
  }
  final gray = Uint8List(width * height);
  for (var y = 0, i = 0; y < height; y++) {
    for (var x = 0, source = y * rowStride; x < width; x++, source += pixelStride) {
      gray[i++] = bytes[source];
    }
  }
  return GrayFrame(gray, width: width, height: height, stride: width);
}

/// Convert pitched BGRA camera pixels to independently owned, packed Gray8.
GrayFrame grayFromBgra(Uint8List bytes, {required int width, required int height,
    required int rowStride}) => _color(bytes, width, height, rowStride, 2);

/// Convert pitched browser RGBA pixels to independently owned, packed Gray8.
GrayFrame grayFromRgba(Uint8List bytes, {required int width, required int height,
    required int rowStride}) => _color(bytes, width, height, rowStride, 0);

GrayFrame _color(Uint8List bytes, int width, int height, int stride, int red) {
  _checkPlane(bytes, width, height, stride, 4, 4);
  final gray = Uint8List(width * height);
  for (var y = 0, i = 0; y < height; y++) {
    for (var x = 0, source = y * stride; x < width; x++, source += 4) {
      final a = bytes[source + 3];
      int matte(int c) => a == 255 ? c : (c * a + 255 * (255 - a) + 127) ~/ 255;
      final r = matte(bytes[source + red]);
      final g = matte(bytes[source + 1]);
      final b = matte(bytes[source + 2 - red]);
      gray[i++] = (299 * r + 587 * g + 114 * b + 500) ~/ 1000;
    }
  }
  return GrayFrame(gray, width: width, height: height, stride: width);
}
