// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:barry/barry.dart';
import 'package:barry_scan/notices.dart';
import 'package:barry_scan/scans.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

// A fresh, removable asset tree lets us test the first opening *after* the
// documents become unreachable, including Flutter's uncompressed web file.
class _Site extends CachingAssetBundle {
  _Site(this.root);
  final Directory root;

  @override
  Future<ByteData> load(String key) async =>
      ByteData.sublistView(await File('${root.path}/$key').readAsBytes());
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('raw fixture, then distinct images on one scanner, including a bad file', () async {
    expect(await firstScan(), 'Code 39: BARRY');
    final sources = exampleImages().toList();
    sources.insert(1, (name: 'broken.png', read: () async => Uint8List(0)));
    final reports = await scanImages(sources, onlyQr: false).toList();
    final invalid = reports.removeAt(1);
    expect(invalid.invalid, isTrue);
    expect(invalid.text, startsWith('Invalid image "broken.png"'));
    final frames = reports.map((report) => jsonDecode(report.text)).toList();
    expect(frames.map((f) => f['name']), ['other.png', 'multiple.png', 'binary.png', 'blank.png']);
    expect(frames.map((f) => f['width']), [256, 661, 256, 256]);
    expect(frames.map((f) => f['complete']), everyElement(true));
    expect(frames[0]['barcodes'].single['text'], 'DM');
    expect((frames[1]['barcodes'] as List).map((b) => b['text']), unorderedEquals(['DM', 'BARRY']));
    final binary = frames[2]['barcodes'].single;
    expect(binary['text'], isNull);
    expect(binary['bytes'], [0, 255]);
    expect(frames[3]['barcodes'], isEmpty);
    final filtered = await scanImages(exampleImages().take(1), onlyQr: true).single;
    expect(jsonDecode(filtered.text)['barcodes'], isEmpty);
  });

  test('partial stop retains empty text, unclipped corners and exclusive bounds', () {
    const corners = [-1.0, 0.0, 8.0, 0.0, 8.0, 4.0, -1.0, 4.0];
    final read = Barcode(
      corners: corners, left: 0, top: 0, right: 8, bottom: 4,
      symbology: Symbology.qrCode, text: '', votes: 1, scanlines: 0, fitError: 0, details: null,
    );
    final result = DecodingResult(
      barcodes: [read], stopReason: LocalizationStop.deadline,
      elapsedMs: 2000, localizationMs: 1999,
      execution: const ExecutionInfo(availableCpus: 1, participantLimit: 1,
          poolHelpers: 0, participantsUsed: 1, peakParticipants: 1),
    );
    final frame = GrayFrame(Uint8List(32), width: 8, height: 4, stride: 8);
    final report = jsonDecode(describeFrame('partial', frame, result));
    expect(report['complete'], isFalse);
    expect(report['stopReason'], 'deadline');
    expect(report['barcodes'].single, {
      'symbology': 'qrCode', 'text': '', 'bytes': null,
      'corners': corners, 'bounds': [0, 0, 8, 4],
    });
  });

  testWidgets('exact terms and Flutter aggregate survive loss of a no-cache origin', (tester) async {
    final expected = <String, String>{};
    final documents = await tester.runAsync(() async {
      final site = _Site(await Directory.systemTemp.createTemp('Barry site '));
      try {
        final package = await Directory('${site.root.path}/packages/barry').create(recursive: true);
        for (final name in ['LICENSE', 'THIRD-PARTY-NOTICES.txt']) {
          final data = Uint8List.sublistView(await rootBundle.load('packages/barry/$name'));
          expected[name] = await File('../flutter/$name').readAsString();
          expect(utf8.decode(data), expected[name]);
          await File('${package.path}/$name').writeAsBytes(data);
        }
        final compressed = Uint8List.sublistView(await rootBundle.load('NOTICES.Z'));
        await File('${site.root.path}/NOTICES').writeAsBytes(gzip.decode(compressed));
        final retained = await preloadNotices(site, web: true);
        expect(retained['Flutter and packages'], contains('Flutter Authors'));
        final notice = File('${package.path}/THIRD-PARTY-NOTICES.txt');
        await notice.writeAsString('changed', mode: FileMode.append);
        await expectLater(preloadNotices(site, web: true), throwsA(
            isA<FormatException>().having((e) => e.message, 'error', contains('SHA-256'))));
        await notice.delete();
        await expectLater(preloadNotices(site, web: true), throwsA(
            isA<FormatException>().having((e) => e.message, 'error', contains('THIRD-PARTY-NOTICES.txt'))));
        return retained;
      } finally {
        site.clear();
        await site.root.delete(recursive: true);
      }
    });
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: NoticeButtons(documents!))));
    for (final entry in expected.entries) {
      await tester.tap(find.text(entry.key));
      await tester.pumpAndSettle();
      expect(find.descendant(of: find.byType(SelectionArea), matching: find.text(entry.value)), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
    }
    await tester.tap(find.text('Flutter and packages'));
    await tester.pumpAndSettle();
    final sections = find.descendant(of: find.byType(SelectionArea), matching: find.byType(Text));
    final first = tester.widget<Text>(sections.first).data!;
    expect(first, isNotEmpty);
    expect(documents['Flutter and packages'], startsWith(first));
  });
}
