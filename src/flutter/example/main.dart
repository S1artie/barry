// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';

import 'package:barry/barry.dart';
import 'package:flutter/material.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(
    MaterialApp(
      home: Scaffold(
        appBar: AppBar(title: const Text('Barry scan example')),
        body: Center(
          child: FutureBuilder<String>(
            future: _scanExample(),
            builder: (context, snapshot) {
              if (snapshot.hasError) {
                return Text('Scan failed: ${snapshot.error}');
              }
              return Text(snapshot.data ?? 'Scanning…');
            },
          ),
        ),
      ),
    ),
  );
}

Future<String> _scanExample() async {
  final scanner = await BarryScanner.open();
  try {
    final result = await scanner.scanGray(_code39Frame());
    final reads = result.barcodes.map((barcode) {
      final name = barcode.symbology == Symbology.code39
          ? 'Code 39'
          : barcode.symbology.name;
      return '$name: ${barcode.text ?? barcode.payloadBytes}';
    });
    return [
      if (result.complete && result.barcodes.isEmpty) 'No barcode read.',
      ...reads,
      if (!result.complete) 'Stopped early: ${result.stopReason.name}',
    ].join('\n');
  } finally {
    await scanner.close();
  }
}

// A fixed Code 39 *BARRY* symbol. Each word starts with a black bar;
// 1 and 3 denote narrow and wide runs, with one narrow space between words.
GrayFrame _code39Frame() {
  const words = [
    '131131311', // Start
    '113113113', // B
    '311113113', // A
    '311111331', // R
    '311111331', // R
    '331131111', // Y
    '131131311', // Stop
  ];
  const module = 3;
  const quiet = 12 * module;
  const height = 100;
  const margin = 12;
  final width = (words.length * 15 + words.length - 1) * module + 2 * quiet;
  final row = Uint8List(width)..fillRange(0, width, 255);
  var x = quiet;
  for (final word in words) {
    for (var i = 0; i < word.length; i++) {
      final end = x + (word.codeUnitAt(i) - 0x30) * module;
      if (i.isEven) row.fillRange(x, end, 0);
      x = end;
    }
    x += module;
  }

  final pixels = Uint8List(width * height)..fillRange(0, width * height, 255);
  for (var y = margin; y < height - margin; y++) {
    pixels.setRange(y * width, (y + 1) * width, row);
  }
  return GrayFrame(pixels, width: width, height: height, stride: width);
}
