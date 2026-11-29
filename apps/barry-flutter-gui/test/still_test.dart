// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';

import 'package:barry_flutter_gui/still.dart';
import 'package:barry_flutter_gui/still_codec.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:image/image.dart' as image;

void main() {
  test('white matte precedes rounded luma on a nonzero-offset PNG view', () {
    final raster = image.Image(width: 3, height: 2, numChannels: 4)
      ..setPixelRgba(0, 0, 255, 0, 0, 255)
      ..setPixelRgba(1, 0, 0, 255, 0, 255)
      ..setPixelRgba(2, 0, 0, 0, 255, 255)
      ..setPixelRgba(0, 1, 0, 0, 0, 0)
      ..setPixelRgba(1, 1, 255, 0, 0, 128)
      ..setPixelRgba(2, 1, 91, 91, 91, 255);
    final png = image.encodePng(raster);
    final padded = Uint8List(png.length + 7)..setRange(4, png.length + 4, png);
    final result = decodeStillGray(Uint8List.sublistView(padded, 4, png.length + 4));
    expect((result.width, result.height), (3, 2));
    expect(result.bytes, [76, 150, 29, 255, 165, 91]);
  });

  test('16-bit grayscale PNG is rounded to full-range Gray8', () {
    final raster = image.Image(
      width: 3,
      height: 1,
      format: image.Format.uint16,
      numChannels: 1,
    )
      ..setPixelRgb(0, 0, 0, 0, 0)
      ..setPixelRgb(1, 0, 32768, 32768, 32768)
      ..setPixelRgb(2, 0, 65535, 65535, 65535);
    expect(decodeStillGray(image.encodePng(raster)).bytes, [0, 128, 255]);
  });

  test('PNG frame zero is selected even when the file is animated', () {
    final first = _grayFixture();
    first.addFrame(image.Image(width: 3, height: 2));
    final animated = image.encodePng(first);
    expect(image.PngDecoder().startDecode(animated)?.numFrames, 2);
    expect(decodeStillGray(animated).bytes, _source);
  });

  test('PNG eXIf normalizes all eight asymmetric orientations', () {
    final encoded = image.encodePng(_grayFixture());
    for (var orientation = 1; orientation <= 8; orientation++) {
      final fixture = _withPngOrientation(encoded, orientation);
      final result = decodeStillGray(fixture);
      expect((result.width, result.height), orientation >= 5 ? (2, 3) : (3, 2));
      expect(result.bytes, [for (final i in _orientations[orientation - 1]) _source[i]],
          reason: 'PNG orientation $orientation');
    }
  });

  test('JPEG decoder-normalized rotations and reflections are not repeated', () {
    final raster = _grayFixture();
    final baseline = decodeStillGray(image.encodeJpg(raster)).bytes;
    for (var orientation = 1; orientation <= 8; orientation++) {
      raster.exif.imageIfd.orientation = orientation;
      final result = decodeStillGray(image.encodeJpg(raster));
      expect((result.width, result.height), orientation >= 5 ? (2, 3) : (3, 2));
      expect(result.bytes, [for (final i in _orientations[orientation - 1]) baseline[i]],
          reason: 'JPEG orientation $orientation');
    }
  });

  test('oversized PNGs fail from the header without raster allocation', () {
    final axis = _pngWithSize(65536, 1);
    final area = _pngWithSize(10001, 10000);
    expect(() => decodeStillGray(axis), throwsA(isA<FormatException>()));
    expect(
      () => decodeStillGray(area),
      throwsA(predicate((Object e) => '$e'.contains('100000000'))),
    );
  });

  test('corrupt or unsupported input does not poison the next decode', () {
    final good = image.encodePng(_grayFixture());
    final corrupt = Uint8List.fromList(good)..[29] ^= 1; // IHDR checksum
    expect(() => decodeStillGray(Uint8List.fromList([1, 2, 3])),
        throwsA(isA<FormatException>()));
    expect(() => decodeStillGray(corrupt), throwsA(isA<image.ImageException>()));
    expect(decodeStillGray(good).bytes, _source);
  });

  test('native still service returns packed owned pixels', () async {
    final encoded = _withPngOrientation(image.encodePng(_grayFixture()), 6);
    final frame = await normalizeStill(encoded, 19);
    expect((frame.width, frame.height, frame.stride), (2, 3, 2));
    expect(frame.bytes, [90, 5, 130, 25, 240, 65]);
  }, skip: const bool.fromEnvironment('dart.library.js_interop'));
}

const _source = [5, 25, 65, 90, 130, 240];
const _orientations = [
  [0, 1, 2, 3, 4, 5],
  [2, 1, 0, 5, 4, 3],
  [5, 4, 3, 2, 1, 0],
  [3, 4, 5, 0, 1, 2],
  [0, 3, 1, 4, 2, 5],
  [3, 0, 4, 1, 5, 2],
  [5, 2, 4, 1, 3, 0],
  [2, 5, 1, 4, 0, 3],
];

image.Image _grayFixture() {
  final fixture = image.Image(width: 3, height: 2);
  for (var i = 0; i < _source.length; i++) {
    final v = _source[i];
    fixture.setPixelRgb(i % 3, i ~/ 3, v, v, v);
  }
  return fixture;
}

Uint8List _withPngOrientation(Uint8List png, int orientation) {
  const tiffLength = 26;
  final endian = orientation.isEven ? Endian.big : Endian.little;
  final chunk = ByteData(tiffLength + 12)
    ..setUint32(0, tiffLength)
    ..setUint32(4, 0x65495866)
    ..setUint16(8, endian == Endian.big ? 0x4d4d : 0x4949)
    ..setUint16(10, 42, endian)
    ..setUint32(12, 8, endian)
    ..setUint16(16, 1, endian)
    ..setUint16(18, 0x0112, endian)
    ..setUint16(20, 3, endian)
    ..setUint32(22, 1, endian)
    ..setUint16(26, orientation, endian);
  final bytes = chunk.buffer.asUint8List();
  chunk.setUint32(8 + tiffLength, _crc(bytes, 4, 8 + tiffLength));
  return (BytesBuilder(copy: false)
        ..add(Uint8List.sublistView(png, 0, 33))
        ..add(bytes)
        ..add(Uint8List.sublistView(png, 33)))
      .takeBytes();
}

Uint8List _pngWithSize(int width, int height) {
  final png = image.encodePng(_grayFixture());
  ByteData.sublistView(png)
    ..setUint32(16, width)
    ..setUint32(20, height)
    ..setUint32(29, _crc(png, 12, 29));
  return png;
}

int _crc(Uint8List bytes, int start, int end) {
  var crc = 0xffffffff;
  for (var i = start; i < end; i++) {
    crc ^= bytes[i];
    for (var bit = 0; bit < 8; bit++) {
      crc = (crc >>> 1) ^ (crc.isOdd ? 0xedb88320 : 0);
    }
  }
  return crc ^ 0xffffffff;
}
