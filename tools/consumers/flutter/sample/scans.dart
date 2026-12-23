// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:typed_data';

import 'package:barry/barry.dart';
import 'package:flutter/services.dart';

import 'still_codec.dart';

const _threaded = bool.fromEnvironment('BARRY_THREADS');

Future<String> firstScan() async {
  final pixels = Uint8List.sublistView(await rootBundle.load('barry.gray'));
  final frame = GrayFrame(pixels, width: 405, height: 100, stride: 405);
  final scanner = await BarryScanner.open(threadedWeb: _threaded);
  try {
    final result = await scanner.scanGray(frame);
    return [
      if (!result.complete) 'Partial: ${result.stopReason.name}',
      if (result.complete && result.barcodes.isEmpty) 'Completed without a read',
      for (final read in result.barcodes)
        '${read.symbology == Symbology.code39 ? 'Code 39' : read.symbology.name}: '
            '${read.text ?? read.payloadBytes}',
    ].join('\n');
  } finally {
    await scanner.close();
  }
}

// Read one file at a time, including on web where paths are not local paths.
typedef Input = ({String name, Future<Uint8List> Function() read});
typedef FrameReport = ({String text, bool invalid});

Iterable<Input> exampleImages() sync* {
  for (final name in ['other.png', 'multiple.png', 'binary.png', 'blank.png']) {
    yield (
      name: name,
      read: () async => Uint8List.sublistView(await rootBundle.load('cases/$name')),
    );
  }
}

String describeFrame(String name, GrayFrame frame, DecodingResult result) =>
    jsonEncode({
      'name': name,
      'width': frame.width,
      'height': frame.height,
      'complete': result.complete,
      'stopReason': result.stopReason.name,
      'barcodes': [
        for (final read in result.barcodes)
          {
            'symbology': read.symbology.name,
            'text': read.text,
            'bytes': read.payloadBytes,
            'corners': read.corners,
            'bounds': [read.left, read.top, read.right, read.bottom],
          },
      ],
    });

Stream<FrameReport> scanImages(Iterable<Input> inputs, {required bool onlyQr}) async* {
  final options = ScanOptions(
    budgetMs: 2000,
    symbologies: onlyQr ? SymbologySelection(enabled: {Symbology.qrCode}) : null,
  );
  final scanner = await BarryScanner.open(threadedWeb: _threaded);
  try {
    for (final input in inputs) {
      // An unavailable file/asset is an I/O failure, not a bad raster.
      final data = await input.read();
      final StillRaster pixels;
      try {
        pixels = decodeStillGray(data);
      } catch (error) {
        yield (text: 'Invalid image ${jsonEncode(input.name)}: $error', invalid: true);
        continue;
      }
      final frame = GrayFrame(pixels.bytes,
          width: pixels.width, height: pixels.height, stride: pixels.width);
      // A single monotonic deadline starts at each submission. Don't retry a
      // partial stop. Drain and serialize this frame before reading another.
      final result = await scanner.scanGray(frame, options: options);
      yield (text: describeFrame(input.name, frame, result), invalid: false);
    }
  } finally {
    await scanner.close();
  }
}
