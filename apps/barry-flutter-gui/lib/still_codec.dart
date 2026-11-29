// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';

import 'package:image/image.dart' as image;

const _maxAxis = 65535;
const _maxPixels = 100000000;

typedef StillRaster = ({Uint8List bytes, int width, int height});

/// Decodes only frame zero, producing one owned, tightly packed Gray8 raster.
/// This file is also compiled directly into the browser worker (no dart:ui).
StillRaster decodeStillGray(Uint8List encoded) {
  final png = image.PngDecoder(maxPixels: _maxPixels);
  final image.Decoder decoder;
  final bool isPng;
  if (png.isValidFile(encoded)) {
    decoder = png;
    isPng = true;
  } else if (encoded.length >= 2 &&
      encoded[0] == 0xff &&
      encoded[1] == 0xd8) {
    decoder = image.JpegDecoder(maxPixels: _maxPixels);
    isPng = false;
  } else {
    throw const FormatException('Expected a PNG or JPEG image.');
  }

  final info = decoder.startDecode(encoded);
  if (info == null) throw const FormatException('Invalid PNG or JPEG header.');
  _checkSize(info.width, info.height);
  final raster = decoder.decodeFrame(0);
  if (raster == null) {
    throw const FormatException('Could not decode the first image frame.');
  }

  // The pinned JPEG decoder already maps all eight EXIF orientations while
  // writing its raster and removes the tag. Its PNG decoder ignores eXIf.
  final orientation = isPng ? _pngOrientation(encoded) : 1;
  final w = raster.width;
  final h = raster.height;
  final swapped = orientation >= 5;
  final width = swapped ? h : w;
  final height = swapped ? w : h;

  // Destination index of source (x, y) is start + x * dx + y * dy.
  final (start, dx, dy) = switch (orientation) {
    2 => (w - 1, -1, width),
    3 => (w * h - 1, -1, -width),
    4 => ((h - 1) * width, 1, -width),
    5 => (0, width, 1),
    6 => (h - 1, width, -1),
    7 => (w * h - 1, -width, -1),
    8 => ((w - 1) * width, -width, 1),
    _ => (0, 1, width),
  };
  final bytes = Uint8List(width * height);
  final max = raster.maxChannelValue.toInt();
  final grayscale = !raster.hasPalette && raster.numChannels <= 2;
  final hasAlpha = raster.hasAlpha;
  var column = 0;
  var rowStart = start;
  var index = start;
  for (final pixel in raster) {
    final alpha = hasAlpha ? _channel8(pixel.a, max) : 255;
    final r = _overWhite(_channel8(pixel.r, max), alpha);
    if (grayscale) {
      bytes[index] = r;
    } else {
      final g = _overWhite(_channel8(pixel.g, max), alpha);
      final b = _overWhite(_channel8(pixel.b, max), alpha);
      bytes[index] = (299 * r + 587 * g + 114 * b + 500) ~/ 1000;
    }
    if (++column == w) {
      column = 0;
      rowStart += dy;
      index = rowStart;
    } else {
      index += dx;
    }
  }
  return (bytes: bytes, width: width, height: height);
}

void _checkSize(int width, int height) {
  if (width < 1 ||
      height < 1 ||
      width > _maxAxis ||
      height > _maxAxis ||
      width > _maxPixels ~/ height) {
    throw FormatException(
      'Image dimensions $width×$height exceed Barry’s limits '
      '(positive dimensions, at most $_maxAxis per axis and $_maxPixels pixels).',
    );
  }
}

int _channel8(num channel, int max) =>
    max == 255 ? channel.toInt() : (channel.toInt() * 255 + max ~/ 2) ~/ max;

int _overWhite(int channel, int alpha) => alpha == 255
    ? channel
    : (channel * alpha + 255 * (255 - alpha) + 127) ~/ 255;

int _pngOrientation(Uint8List encoded) {
  final bytes = ByteData.sublistView(encoded);
  for (var chunk = 8; chunk <= bytes.lengthInBytes - 12;) {
    final size = bytes.getUint32(chunk);
    final type = bytes.getUint32(chunk + 4);
    final data = chunk + 8;
    if (size > bytes.lengthInBytes - data - 4) break;
    if (type == 0x65495866) {
      // eXIf contains a standalone TIFF header, with no JPEG Exif prefix.
      return _tiffOrientation(ByteData.sublistView(encoded, data, data + size));
    }
    if (type == 0x49454e44) break; // IEND
    chunk = data + size + 4;
  }
  return 1;
}

// Read only the inline SHORT IFD0 orientation, bounded by its eXIf chunk.
int _tiffOrientation(ByteData bytes) {
  final length = bytes.lengthInBytes;
  if (length < 8) return 1;
  final endian = switch (bytes.getUint16(0)) {
    0x4949 => Endian.little,
    0x4d4d => Endian.big,
    _ => null,
  };
  if (endian == null || bytes.getUint16(2, endian) != 42) return 1;
  final ifd = bytes.getUint32(4, endian);
  if (ifd < 8 || ifd > length - 2) return 1;
  final count = bytes.getUint16(ifd, endian);
  if (count > (length - ifd - 2) ~/ 12) return 1;
  for (var i = 0, entry = ifd + 2; i < count; i++, entry += 12) {
    if (bytes.getUint16(entry, endian) == 0x0112 &&
        bytes.getUint16(entry + 2, endian) == 3 &&
        bytes.getUint32(entry + 4, endian) == 1) {
      final value = bytes.getUint16(entry + 8, endian);
      return value >= 1 && value <= 8 ? value : 1;
    }
  }
  return 1;
}
