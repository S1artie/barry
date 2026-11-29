// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

Barcode dot(String? text, {String? macro, Region? geometry}) => Barcode(
  corners: geometry?.corners ?? const [0, 0, 12, 0, 12, 8, 0, 8],
  left: geometry?.left ?? 0, top: geometry?.top ?? 0,
  right: geometry?.right ?? 12, bottom: geometry?.bottom ?? 8,
  symbology: Symbology.dotCode, text: text,
  votes: 1, scanlines: 0, fitError: 0,
  details: DotCodeInfo(payloadBytes: const [0, 255, 65, 0], hasText: text != null,
    rows: 11, columns: 12, mask: 1, correctedCodewords: 0, gs1: false,
    readerProgramming: false, macroFormat: macro, eciControls: const [],
    sequenceIndex: null, sequenceCount: null));

void main() {
  testWidgets('offline notices read the selected component and copy its full Unicode text', (tester) async {
    const grapheme = '👩🏽‍💻e\u0301';
    final first = '${'x' * 1023}$grapheme${'y' * 1300}\r\nSecond line\nfinal © text';
    const brand = 'Barry artwork has separate terms.\r\nPreserve final line.\n';
    const sdkSection = 'A locked package grant\n';
    final bundle = _RecordingBundle();
    final code = bundle.document(first);
    final artwork = bundle.document(brand);
    final plugin = bundle.document(sdkSection);
    bundle.index([
      ('Barry Barcode Scanner', [('Code grant', code), ('Brand artwork', artwork)]),
      ('Flutter and packages', [('Plugin grant', plugin)]),
    ]);
    String? copied;
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (method) async {
      if (method.method == 'Clipboard.setData') copied = (method.arguments as Map)['text'] as String;
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));

    await _mountNotices(tester, bundle);
    expect(bundle.reads, isEmpty);
    await _tapNotice(tester, 'Open notices');
    expect(bundle.reads, [_noticeIndex]);
    expect(find.text('Offline licenses'), findsOneWidget);
    await _tapNotice(tester, 'Barry Barcode Scanner');
    expect(bundle.reads, [_noticeIndex, code, artwork]);
    final blocks = tester.widgetList<SelectableText>(find.byType(SelectableText)).map((widget) => widget.data);
    expect(blocks, contains('${'x' * 1023}👩🏽‍💻'));
    expect(blocks, isNot(contains(first)));
    await tester.tap(find.text('Copy notice'));
    expect(copied, 'Barry Barcode Scanner\n\nCode grant\n\n$first\n\nBrand artwork\n\n$brand');
    await _tapNotice(tester, 'Back', tooltip: true);
    expect(find.text('Offline licenses'), findsOneWidget);
    await _tapNotice(tester, 'Back', tooltip: true);
    expect(find.text('Open notices'), findsOneWidget);
  });

  testWidgets('unreadable documents and malformed indexes can be reopened', (tester) async {
    const text = 'Real table notice.\n';
    final bundle = _RecordingBundle();
    final table = bundle.document(text);
    final plugin = bundle.document('Package grant');
    bundle.index([
      ('ZXing barcode tables', [('Tables', table)]),
      ('Flutter and packages', [('Package', plugin)]),
    ]);
    bundle.files.remove(table);
    await _mountNotices(tester, bundle);
    await _tapNotice(tester, 'Open notices');
    await _tapNotice(tester, 'ZXing barcode tables');
    expect(find.textContaining('Could not read notice: Tables'), findsOneWidget);
    expect(find.text('Copy notice'), findsNothing);
    await _tapNotice(tester, 'Back', tooltip: true);

    bundle.files[table] = utf8.encode('Well-formed UTF-8, wrong grant');
    await _tapNotice(tester, 'ZXing barcode tables');
    expect(find.textContaining('Could not read notice: Tables'), findsOneWidget);
    await _tapNotice(tester, 'Back', tooltip: true);
    bundle.files[table] = utf8.encode(text);
    await _tapNotice(tester, 'ZXing barcode tables');
    expect(find.text(text), findsOneWidget);
    await _tapNotice(tester, 'Back', tooltip: true);
    await _tapNotice(tester, 'Back', tooltip: true);

    bundle.index([('ZXing barcode tables', [('Tables', '../outside.txt')])]);
    await _tapNotice(tester, 'Open notices');
    expect(find.textContaining('Malformed or duplicate offline notice section'), findsOneWidget);
    expect(find.textContaining('tools/flutter_app_notices.py'), findsOneWidget);
    expect(find.text('Flutter and packages'), findsOneWidget);
    expect(bundle.reads, isNot(contains('../outside.txt')));
  });

  testWidgets('missing IDE index keeps raw SDK notices reachable and gzip failures retry', (tester) async {
    const aggregate = 'Copyright 2013 The Flutter Authors\n\n'
        'Redistribution under the original terms.\r\nFinal condition 中文.';
    final bundle = _RecordingBundle()..files['NOTICES.Z'] = utf8.encode(aggregate);
    String? copied;
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (method) async {
      if (method.method == 'Clipboard.setData') copied = (method.arguments as Map)['text'] as String;
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));
    await _mountNotices(tester, bundle);
    await _tapNotice(tester, 'Open notices');
    expect(bundle.reads, [_noticeIndex]);
    expect(find.textContaining('tools/flutter_app_notices.py'), findsOneWidget);

    await tester.tap(find.text('Flutter and packages'));
    await _waitForNotice(tester, find.textContaining('Could not read the bundled Flutter SDK aggregate'));
    expect(find.text('Copy notice'), findsNothing);
    expect(bundle.reads, [_noticeIndex, 'NOTICES.Z']);
    await _tapNotice(tester, 'Back', tooltip: true);
    bundle.files['NOTICES.Z'] = gzip.encode(utf8.encode(aggregate));
    await tester.tap(find.text('Flutter and packages'));
    await _waitForNotice(tester, find.text('Copy notice'));
    expect(find.text(aggregate), findsOneWidget);
    await tester.tap(find.text('Copy notice'));
    expect(copied, 'Flutter and packages\n\nFlutter SDK aggregate\n\n$aggregate');
    expect(bundle.reads, [_noticeIndex, 'NOTICES.Z', 'NOTICES.Z']);
  });

  test('Y view owns exactly the declared pitched window, packs spaced Y', () {
    final storage = Uint8List.fromList([99, 1, 2, 77, 3, 4, 98]);
    final view = Uint8List.sublistView(storage, 1, 6);
    final frame = grayFromY(view, width: 2, height: 2, rowStride: 3);
    storage[1] = 0;
    expect(frame.bytes, [1, 2, 77, 3, 4]);
    expect(frame.stride, 3);
    final packed = grayFromY(Uint8List.fromList([1, 9, 2, 9, 9, 3, 9, 4]),
        width: 2, height: 2, rowStride: 5, pixelStride: 2);
    expect(packed.bytes, [1, 2, 3, 4]);
    expect(packed.stride, 2);
    expect(grayFromY(Uint8List.fromList([42]), width: 1, height: 1,
        rowStride: 16, pixelStride: 2).bytes, [42]);
    expect(() => grayFromY(view, width: 2, height: 2, rowStride: 4), throwsFormatException);
  });

  test('pitched BGRA offset, rounded alpha matte, minimal last row', () {
    final storage = Uint8List.fromList([99, 0, 0, 255, 255, 20, 40, 60, 0,
      170, 171, 255, 0, 0, 128, 0, 255, 0, 255, 98]);
    final frame = grayFromBgra(Uint8List.sublistView(storage, 1, 19),
        width: 2, height: 2, rowStride: 10);
    expect(frame.bytes, [76, 255, 142, 150]);
    expect(() => grayFromBgra(Uint8List.sublistView(storage, 1, 18),
        width: 2, height: 2, rowStride: 10), throwsFormatException);
  });

  testWidgets('individual formats and retained subtypes can be re-enabled', (tester) async {
    late SymbologySelection changed;
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(
      child: FormatEditor(initial: defaultFormats(), onChanged: (value) => changed = value),
    ))));
    Future<void> tap(String label) async {
      final control = find.text(label);
      await tester.ensureVisible(control);
      await tester.pumpAndSettle();
      await tester.tap(control);
      await tester.pumpAndSettle();
    }

    CheckboxListTile linkedComponent() => tester.widget<CheckboxListTile>(
      find.widgetWithText(CheckboxListTile, 'Read linked component'));
    expect(linkedComponent().value, isTrue);
    await tap('Read linked component');
    expect(changed.dataBarReadLinkedComponent, isFalse);
    expect(changed.dataBarSubtypes, DataBarSubtype.values.toSet());

    await tap('Deselect all');
    expect(changed.enabled, isEmpty);
    expect(linkedComponent().onChanged, isNull);
    expect(linkedComponent().value, isFalse);
    await tap('DotCode');
    expect(changed.enabled, {Symbology.dotCode});
    await tap('EAN/UPC');
    expect(changed.enabled, {Symbology.dotCode, Symbology.eanUpc});
    await tap('EAN-13');
    expect(changed.eanUpc!.subtypes, isNot(contains(EanUpcSubtype.ean13)));
    await tap('EAN-13');
    expect(changed.eanUpc!.subtypes, contains(EanUpcSubtype.ean13));
    await tap('GS1 DataBar');
    expect(linkedComponent().onChanged, isNotNull);
    expect(changed.dataBarReadLinkedComponent, isFalse);
    await tap('Limited');
    expect(changed.dataBarSubtypes, isNot(contains(DataBarSubtype.limited)));
    await tap('Read linked component');
    expect(changed.dataBarSubtypes, isNot(contains(DataBarSubtype.limited)));
    expect(changed.dataBarReadLinkedComponent, isTrue);
  });

  testWidgets('binary bytes, unavailable text and present empty text stay distinct', (tester) async {
    Future<void> show(Barcode barcode) => tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SingleChildScrollView(child: BarcodeDetailsView(barcode: barcode)))));
    final result = dot(null);
    await show(result);
    expect(find.text('00ff4100'), findsOneWidget);
    final copy = find.widgetWithText(TextButton, 'Copy Text');
    expect(tester.widget<TextButton>(copy).onPressed, isNull);
    await show(dot(''));
    expect(find.text('(Empty text)'), findsOneWidget);
    expect(tester.widget<TextButton>(copy).onPressed, isNotNull);
    expect(displayText('a\u001db\u0000'), r'a<GS>b\u{00}');
    expect(barcodeIdentity(result), isNot(barcodeIdentity(dot(null, macro: '05'))));

    final hanXin = Barcode(
      corners: result.corners, left: result.left, top: result.top,
      right: result.right, bottom: result.bottom, symbology: Symbology.hanXin,
      text: null, votes: 1, scanlines: 0, fitError: 0,
      details: HanXinInfo(payloadBytes: const [0, 255, 29], hasText: false,
        version: 3, level: 3, mask: 2, correctedCodewords: 0, gs1: false,
        eciControls: const [EciTransition(offset: 3, assignment: 26)]));
    await show(hanXin);
    expect(find.text('Family: Han Xin Code'), findsOneWidget);
    expect(find.text('00ff1d'), findsOneWidget);
    expect(find.text('ECI control 1: Byte 3: 26'), findsOneWidget);
    expect(tester.widget<TextButton>(copy).onPressed, isNull);
  });

  testWidgets('rotation and reflection move the image marker and its polygon together', (tester) async {
    const key = Key('surface');
    final pixels = Uint8List(48 * 32);
    for (var y = 5; y < 13; y++) {
      pixels.fillRange(y * 48 + 3, y * 48 + 14, 255);
    }
    final frame = GrayFrame(pixels, width: 48, height: 32, stride: 48);
    final region = dot('marker', geometry: Region(corners: const [3, 5, 14, 5, 14, 13, 3, 13],
      left: 3, top: 5, right: 14, bottom: 13));
    await tester.pumpWidget(MaterialApp(home: Center(child: RepaintBoundary(key: key,
      child: SizedBox(width: 64, height: 96, child: GrayFrameView(frame: frame,
        regions: [region], quarterTurns: 1, mirrored: true))))));
    final raster = await tester.runAsync(() async {
      // Let the engine finish the asynchronously uploaded image before rendering.
      for (var i = 0; i < 30 && find.byType(RawImage).evaluate().isEmpty; i++) {
        await Future<void>.delayed(const Duration(milliseconds: 10));
        await tester.pump();
      }
      final boundary = tester.renderObject<RenderRepaintBoundary>(find.byKey(key));
      final image = await boundary.toImage();
      try {
        return (await image.toByteData(format: ui.ImageByteFormat.rawRgba))!;
      } finally {
        image.dispose();
      }
    });
    expect(find.byType(RawImage), findsOneWidget);
    List<int> rgb(int x, int y) => [for (var c = 0; c < 3; c++) raster!.getUint8(4 * (y * 64 + x) + c)];
    // clockwise followed by horizontal reflection: (x, y) -> (y, x), scale 2.
    expect(rgb(18, 16), [255, 255, 255]);
    expect(rgb(46, 16), [0, 0, 0]);
    final polygon = rgb(10, 16);
    expect(polygon[0], greaterThan(230));
    expect(polygon[2], lessThan(130));
  });

  testWidgets('overlay modes are exclusive and keep logical stroke widths across scales', (tester) async {
    const key = Key('display-space surface');
    const width = 80, height = 40, gray = 32;
    final frame = GrayFrame(Uint8List(width * height)..fillRange(0, width * height, gray),
      width: width, height: height, stride: width);
    final image = (await tester.runAsync(() => rasterizeGrayFrame(frame)))!;
    addTearDown(image.dispose);
    final regions = [
      dot('marker', geometry: Region(corners: const [20, 14, 60, 14, 60, 28, 20, 28],
        left: 12, top: 6, right: 68, bottom: 34)),
      Region(corners: const [3, 25, 8, 25, 8, 34, 3, 34],
        left: 2, top: 2, right: 9, bottom: 36),
    ];
    const samples = [
      (name: 'Fit at 50%', viewport: Size(40, 30), actualSize: false,
        origin: Offset(0, 5), scale: 0.5),
      (name: 'Fit at 200%', viewport: Size(180, 80), actualSize: false,
        origin: Offset(10, 0), scale: 2.0),
      (name: 'Actual size', viewport: Size(100, 60), actualSize: true,
        origin: Offset.zero, scale: 1.0),
    ];
    final measuredWidths = <(String, bool), double>{};
    for (final (sample, overlay) in [
      for (final sample in samples)
        for (final overlay in BarcodeOverlay.values) (sample, overlay),
    ]) {
      await tester.pumpWidget(MaterialApp(home: Center(child: RepaintBoundary(key: key,
        child: SizedBox.fromSize(size: sample.viewport, child: GrayRasterView(
          image: image, regions: regions, displaySpace: true, actualSize: sample.actualSize,
          overlay: overlay, showNumbers: true,
        )),
      ))));
      final boundary = tester.renderObject<RenderRepaintBoundary>(find.byKey(key));
      final pixels = (await tester.runAsync(() async {
        final rendered = await boundary.toImage(pixelRatio: 1);
        try {
          return await rendered.toByteData(format: ui.ImageByteFormat.rawRgba);
        } finally {
          rendered.dispose();
        }
      }))!;
      final rowWidth = sample.viewport.width.toInt();
      int x(int sourceX) => (sample.origin.dx + sourceX * sample.scale).round();
      int y(int sourceY) => (sample.origin.dy + sourceY * sample.scale).round();

      void expectStroke(String label, int channel, double strokeWidth,
          {required bool horizontal, required int along, required int edge}) {
        // Sum coverage and locate its center, rather than counting lit pixels:
        // a 1 px stroke can cover halves of two adjacent pixel rows/columns.
        var coverage = 0.0;
        var moment = 0.0;
        for (var i = edge - 2; i < edge + 2; i++) {
          final index = horizontal ? i * rowWidth + along : along * rowWidth + i;
          final amount = (pixels.getUint8(index * 4 + channel) - gray) / (255 - gray);
          coverage += amount;
          moment += (i + 0.5) * amount;
        }
        final reason = '${sample.name}: $label ${horizontal ? 'top' : 'right'} edge';
        expect(coverage, closeTo(strokeWidth, 0.4), reason: '$reason width');
        final baseline = measuredWidths.putIfAbsent((label, horizontal), () => coverage);
        expect(coverage, closeTo(baseline, 0.35), reason: '$reason width across scales');
        expect(moment / coverage, closeTo(edge, 0.25), reason: '$reason position');
      }

      void expectGray(int left, int top, int right, int bottom) {
        for (var row = y(top); row < y(bottom); row++) {
          for (var column = x(left); column < x(right); column++) {
            final offset = (row * rowWidth + column) * 4;
            final rgb = pixels.getUint32(offset) >> 8;
            if (rgb != 0x202020) {
              fail('${sample.name}: $overlay painted ${rgb.toRadixString(16)} at ($column, $row)');
            }
          }
        }
      }

      // Isolated edges away from corners, intersections and the number label.
      switch (overlay) {
        case BarcodeOverlay.none:
          expectGray(0, 0, width, height);
        case BarcodeOverlay.bounds:
          expectStroke('bounds', 2, 1, horizontal: true, along: x(40), edge: y(6));
          expectStroke('bounds', 2, 1, horizontal: false, along: y(22), edge: x(68));
          expectStroke('localized bounds', 2, 1, horizontal: true, along: x(6), edge: y(36));
          expectGray(48, 12, 54, 16);
        case BarcodeOverlay.decodes:
          expectStroke('polygon', 0, 2, horizontal: true, along: x(40), edge: y(14));
          expectStroke('polygon', 0, 2, horizontal: false, along: y(22), edge: x(60));
          expectGray(48, 4, 54, 8);
          expectGray(0, 30, 10, 40);
      }
    }
  });
}

const _noticeIndex = 'assets/offline_notices.json';

class _RecordingBundle extends CachingAssetBundle {
  final files = <String, List<int>>{};
  final reads = <String>[];

  String document(String text) {
    final data = utf8.encode(text);
    final key = 'assets/offline-notice-${sha256.convert(data)}.txt';
    files[key] = data;
    return key;
  }

  void index(List<(String, List<(String, String)>)> sections) {
    files[_noticeIndex] = utf8.encode(jsonEncode({
      'coverage': 'Local notices only.',
      'components': [
        for (final (title, rows) in sections)
          {'title': title, 'sections': [for (final (label, key) in rows) {'label': label, 'asset': key}]},
      ],
    }));
  }

  @override
  Future<ByteData> load(String key) async {
    reads.add(key);
    final data = files[key];
    if (data == null) throw ArgumentError.value(key, 'key', 'Missing test asset');
    return ByteData.sublistView(Uint8List.fromList(data));
  }
}

Future<void> _mountNotices(WidgetTester tester, AssetBundle bundle) async {
  await tester.pumpWidget(MaterialApp(home: DefaultAssetBundle(
    bundle: bundle,
    child: Builder(builder: (context) => Scaffold(
      body: TextButton(
        onPressed: () => showBarryLicenses(context),
        child: const Text('Open notices'),
      ),
    )),
  )));
}

Future<void> _tapNotice(WidgetTester tester, String label, {bool tooltip = false}) async {
  await tester.tap(tooltip ? find.byTooltip(label) : find.text(label));
  await tester.pumpAndSettle();
}

Future<void> _waitForNotice(WidgetTester tester, Finder result) async {
  // gzip runs on a real isolate, outside the widget test's fake clock.
  await tester.pump();
  for (var i = 0; i < 100 && result.evaluate().isEmpty; i++) {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 10)));
    await tester.pump(const Duration(milliseconds: 25));
  }
  expect(result, findsOneWidget);
  await tester.pumpAndSettle();
}
