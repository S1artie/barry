// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:barry_flutter_gui/capture.dart';
import 'package:barry_flutter_gui/workbench.dart';
import 'package:barry_flutter_gui/workbench_screen.dart';
import 'package:file_selector/file_selector.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart'
    show AlertDialog, Checkbox, CheckboxListTile, ExpansionTile, FilledButton,
        IconButton, MaterialApp, OutlinedButton, SelectableText, Slider,
        TextButton, TextFormField;

void main() {
  test('only the latest file appears; opening and dismissing do not scan', () async {
    final delayedFirstImage = Completer<GrayFrame>();
    final second = _frame(2);
    final harness = _Harness(
      normalize: (bytes, generation) async => switch (bytes.single) {
        1 => await delayedFirstImage.future,
        2 => second,
        _ => throw const FormatException('corrupt JPEG'),
      },
    );
    final bench = harness.bench;
    final firstOpen = bench.openImages(() async => [
      _image(1, 'first.png'), _image(2, 'second.png'), _image(3, 'broken.jpg'),
    ]);
    await _turn();
    expect(bench.loadingImage, isTrue);
    expect(bench.analyzed, isNull);
    await bench.moveImage(1);
    delayedFirstImage.complete(_frame(1));
    await firstOpen;
    expect(bench.fileName, 'second.png');
    expect(bench.sourceFrame, same(second));
    expect(harness.calls, isEmpty);

    bench.detect();
    await _turn();
    expect(harness.calls, hasLength(1));
    expect(harness.calls.single.request.budgetMs, 1000);
    await bench.openImages(() async => []);
    expect(bench.runningOperation, WorkbenchOperation.detect);
    final reply = _decoded('4006381333931', stop: LocalizationStop.deadline);
    harness.calls.single.complete(reply);
    await _turn();
    expect(bench.analyzed?.frame, same(second));
    expect(bench.analyzed?.reply.decoded?.barcodes.single.text, '4006381333931');
    expect(bench.analyzed?.status, contains('Partial — deadline reached'));
    expect(bench.analyzed?.status, contains('API 12.00 ms'));
    expect(bench.analyzed?.status, contains('Localization 4.00 ms'));

    await bench.moveImage(1);
    expect(bench.fileError, contains('broken.jpg'));
    expect(bench.sourceFrame, isNull);
    expect(bench.analyzed, isNull);
    expect(bench.canAnalyze, isFalse);
    expect(bench.cameraError, isNull);

    await bench.openImages(() async => [_image(2, 'reopened.png')]);
    expect(bench.fileError, isNull);
    expect(bench.sourceFrame, same(second));
    expect(harness.calls, hasLength(1));
  });

  test('supplied decode reuses exact regions and discards stale replies', () async {
    final first = _frame(1);
    final second = _frame(2);
    final harness = _Harness(normalize: (bytes, _) async => bytes.single == 1 ? first : second);
    final bench = harness.bench;
    bench.configure(
      formats: bench.formats,
      liveBudgetMs: 50,
      stillBudgetMs: 750,
      detectMaxRegions: 4,
      findLimits: (budgetMs: 70, maxRegions: 8),
      decodeBudgetMs: 90,
    );
    await bench.openImages(() async => [_image(1, 'first.png'), _image(2, 'second.png')]);
    bench.findRegions();
    await _turn();
    final find = harness.calls.single;
    expect(find.request.frame, same(first));
    expect(find.request.budgetMs, 70);
    expect(find.request.maxRegions, 8);
    final localized = _localized();
    find.complete(localized);
    await _turn();
    expect(bench.analyzed?.frame, same(first));
    expect(bench.analyzed?.regions, same(localized.localized!.regions));
    expect(bench.analyzed?.reply.decoded, isNull);
    expect(bench.canDecode, isTrue);

    bench.decodeFoundRegions();
    await _turn();
    final decode = harness.calls.last;
    expect(decode.request.operation, WorkbenchOperation.decodeRegions);
    expect(decode.request.frame, same(first));
    expect(decode.request.budgetMs, 90);
    expect(decode.request.maxRegions, isNull);
    expect(decode.request.suppliedRegions, same(localized.localized!.regions));
    await bench.moveImage(1);
    expect(bench.canDecode, isFalse);
    expect(bench.analyzed, isNull);
    bench.detect();
    expect(bench.waitingOperation, WorkbenchOperation.detect);
    expect(harness.calls, hasLength(2));
    decode.complete(_decoded('stale'));
    await _turn();
    expect(bench.analyzed, isNull);
    expect(harness.calls, hasLength(3));
    final detect = harness.calls.last;
    expect(detect.request.frame, same(second));
    expect(detect.request.budgetMs, 750);
    expect(detect.request.maxRegions, 4);

    bench.configure(
      formats: SymbologySelection(enabled: {Symbology.qrCode}, qrSubtypes: {}),
      liveBudgetMs: bench.liveBudgetMs,
      stillBudgetMs: bench.stillBudgetMs,
      detectMaxRegions: bench.detectMaxRegions,
      findLimits: bench.findLimits,
      decodeBudgetMs: bench.decodeBudgetMs,
    );
    detect.complete(_decoded('also stale'));
    await _turn();
    expect(bench.analyzed, isNull);
    expect(bench.sourceFrame, same(second));
    expect(bench.canAnalyze, isFalse);
    bench.detect();
    await _turn();
    expect(harness.calls, hasLength(3));
  });

  test('live admission drops busy offers, operation switches and cancelled results', () async {
    final camera = _Camera();
    final harness = _Harness(connect: camera.open);
    final bench = harness.bench;
    await bench.startCamera();
    final a = _frame(1);
    final b = _frame(2);
    camera.offer(a);
    camera.offer(b);
    await _turn();
    expect(camera.reads, 1);
    expect(harness.calls.single.request.frame, same(a));
    expect(harness.calls.single.request.operation, WorkbenchOperation.detect);
    expect(harness.calls.single.request.budgetMs, 200);
    expect(bench.runningCameraFrame, 1);

    bench.findRegions();
    harness.calls.single.complete(_decoded('old live detect'));
    await _turn();
    expect(bench.analyzed, isNull);
    camera.offer(b);
    await _turn();
    final firstFind = harness.calls.last;
    expect(firstFind.request.operation, WorkbenchOperation.findRegions);
    expect(firstFind.request.frame, same(b));
    expect(firstFind.request.budgetMs, 200);
    firstFind.complete(_localized());
    await _turn();
    expect(bench.analyzed?.frame, same(b));
    expect(bench.analyzed?.cameraFrame, 2);
    expect(bench.canDecode, isFalse);

    camera.offer(a);
    await _turn();
    final nextFind = harness.calls.last;
    expect(nextFind.request.operation, WorkbenchOperation.findRegions);
    expect(nextFind.request.frame, same(a));
    expect(bench.analyzed?.frame, same(b));
    bench.cancel();
    expect(bench.canCancel, isFalse);
    expect(bench.analyzed, isNull);
    expect(bench.feed, same(camera));
    nextFind.complete(_localized());
    await _turn();
    expect(bench.analyzed, isNull);
    camera.offer(b);
    expect(camera.reads, 3);
    expect(camera.closes, 0);
    // A deliberate Unlimited live request is different from the default.
    bench.configure(
      formats: bench.formats,
      liveBudgetMs: bench.liveBudgetMs,
      stillBudgetMs: bench.stillBudgetMs,
      detectMaxRegions: bench.detectMaxRegions,
      findLimits: (budgetMs: 0, maxRegions: 4),
      decodeBudgetMs: bench.decodeBudgetMs,
    );
    bench.findRegions();
    camera.offer(b);
    await _turn();
    expect(harness.calls.last.request.budgetMs, 0);
    expect(harness.calls.last.request.maxRegions, 4);
    harness.calls.last.complete(_localized());
    await _turn();
    await bench.stopCamera();
    expect(bench.feed, isNull);
    expect(camera.closes, 1);
  });

  test('cancel or change settings during permission without rearming on open', () async {
    for (final cancel in [true, false]) {
      final camera = _Camera();
      final permission = Completer<void>();
      final harness = _Harness(
        connect: (id, {required onFrame, required onError}) async {
          final feed = await camera.open(id, onFrame: onFrame, onError: onError);
          await permission.future;
          return feed;
        },
      );
      final bench = harness.bench;
      final starting = bench.startCamera();
      await _turn();
      expect(bench.waitingOperation, WorkbenchOperation.detect);
      camera.offer(_frame(1));
      expect(camera.reads, 0);
      if (cancel) {
        bench.cancel();
      } else {
        bench.configure(
          formats: bench.formats,
          liveBudgetMs: 350,
          stillBudgetMs: bench.stillBudgetMs,
          detectMaxRegions: bench.detectMaxRegions,
          findLimits: bench.findLimits,
          decodeBudgetMs: bench.decodeBudgetMs,
        );
      }
      permission.complete();
      await starting;
      await bench.refreshCameras();
      camera.offer(_frame(2));
      expect(camera.reads, 0);
      expect(harness.calls, isEmpty);
      expect(bench.feed, same(camera));
      expect(bench.canCancel, isFalse);
    }
  });

  test('history records each accepted typed payload once and ignores stale work', () async {
    final camera = _Camera();
    final harness = _Harness(connect: camera.open);
    final bench = harness.bench;
    await bench.startCamera();
    bench.detect();

    Future<_Call> offer() async {
      camera.offer(_frame(1));
      await _turn();
      return harness.calls.last;
    }

    expect(bench.keepHistory, isTrue);
    bench.setKeepHistory(false);
    final off = await offer();
    bench.setKeepHistory(true);
    off.complete(_decoded('submitted before opt-in'));
    await _turn();
    expect(bench.history, isEmpty);

    final partial = await offer();
    partial.complete(_decoded('shared', stop: LocalizationStop.deadline, duplicatePoses: true));
    await _turn();
    expect(bench.analyzed!.regions, hasLength(2));
    expect(bench.history.single.analyses, 1);
    (await offer()).complete(_decoded('shared', symbology: Symbology.code39));
    await _turn();
    (await offer()).complete(_decoded('shared'));
    await _turn();
    expect(bench.history.map((entry) => (entry.barcode.symbology, entry.analyses)),
      [(Symbology.code128, 2), (Symbology.code39, 1)]);

    final beforeClear = await offer();
    bench.clearHistory();
    expect(bench.canCancel, isTrue);
    beforeClear.complete(_decoded('still a current result'));
    await _turn();
    expect(bench.analyzed!.reply.decoded!.barcodes.single.text, 'still a current result');
    expect(bench.history, isEmpty);
    (await offer()).complete(_decoded('next frame'));
    await _turn();
    final beforePause = await offer();
    bench.setKeepHistory(false);
    beforePause.complete(_decoded('interrupted by pause'));
    await _turn();
    (await offer()).complete(_decoded('while paused'));
    await _turn();
    expect(bench.history.single.barcode.text, 'next frame');

    bench.setKeepHistory(true);
    final beforeSourceChange = await offer();
    await bench.openImages(() async => [_image(2, 'next source')]);
    beforeSourceChange.complete(_decoded('stale camera reply'));
    await _turn();
    expect(bench.analyzed, isNull);
    expect(bench.history.single.barcode.text, 'next frame');
    bench.findRegions();
    await _turn();
    harness.calls.last.complete(_localized());
    await _turn();
    expect(bench.history.single.barcode.text, 'next frame');
    bench.decodeFoundRegions();
    await _turn();
    harness.calls.last.complete(_decoded('supplied decode'));
    await _turn();
    expect(bench.history.map((entry) => entry.barcode.text), ['next frame', 'supplied decode']);
  });

  testWidgets('still scan switches between one overlay and image-free History', (tester) async {
    addTearDown(() => tester.binding.setSurfaceSize(null));
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await tester.binding.setSurfaceSize(const Size(1160, 780));
    final uploads = <Completer<ui.Image>>[];
    var calls = 0;
    final barcodes = [
      _barcode('retained payload', Symbology.code128, left: 1),
      Barcode(
        corners: _corners, left: 1, top: 1, right: 5, bottom: 3,
        symbology: Symbology.dotCode, text: null, votes: 1, scanlines: 0, fitError: 0,
        details: DotCodeInfo(
          payloadBytes: const [0, 255, 65, 0], hasText: false, rows: 11,
          columns: 12, mask: 1, correctedCodewords: 0, gs1: false,
          readerProgramming: false, macroFormat: null, eciControls: const [],
          sequenceIndex: null, sequenceCount: null,
        ),
      ),
      _barcode('', Symbology.code128, left: 2),
    ];
    final bench = Workbench(
      normalize: (bytes, _) async => _frame(bytes.single),
      enumerate: () async => const [],
      analyze: (_) async {
        ++calls;
        return _decoded('', barcodes: barcodes);
      },
    );
    await tester.pumpWidget(MaterialApp(home: WorkbenchScreen.withWorkbench(
      () => bench, (_) {
        final upload = Completer<ui.Image>();
        uploads.add(upload);
        return upload.future;
      },
    )));
    final source = find.byKey(const ValueKey('source-viewport'));
    final canvas = find.byKey(const ValueKey('analyzed-viewport'));
    final raster = find.descendant(of: canvas, matching: find.byType(GrayRasterView));
    final clear = find.byWidgetPredicate((widget) => widget is IconButton && widget.tooltip == 'Clear history');
    final bytes = find.byType(BarcodeDetailsView);
    final historyImages = find.descendant(
      of: find.byKey(const ValueKey('result-details-scroll')),
      matching: find.byType(RawImage),
    );
    const libraryVersion = String.fromEnvironment('BARRY_LIBRARY_VERSION');
    final version = find.text('Barry v$libraryVersion');
    final header = [
      find.byType(BarryLogo), find.text('Workbench'), find.text('Scanner'),
      find.text('History'), find.text('Offline licenses'),
      if (libraryVersion.isNotEmpty) version,
    ];
    List<Rect> headerRects() => [for (final item in header) tester.getRect(item)];
    if (libraryVersion.isNotEmpty) {
      expect(tester.getTopLeft(version).dx, greaterThan(tester.getTopRight(find.text('Offline licenses')).dx));
    }

    Future<void> tap(String label) async {
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
    }

    Future<void> publish(int index) async {
      final image = await tester.runAsync(() => rasterizeGrayFrame(_frame(4)));
      uploads[index].complete(image!);
      await tester.pumpAndSettle();
    }

    void expectOverlay(BarcodeOverlay overlay) {
      expect(tester.widget<GrayRasterView>(raster).overlay, overlay);
      expect(find.byType(ExpansionTile), findsNothing);
      final payload = find.text('retained payload');
      expect(payload, findsOneWidget);
      expect(tester.getTopLeft(payload).dx, greaterThan(tester.getRect(canvas).right));
      expect(find.text('1. Code 128'), findsOneWidget);
      expect(find.text('2. DotCode'), findsOneWidget);
      expect(find.text('Text unavailable'), findsOneWidget);
      expect(find.text('(Empty text)'), findsOneWidget);
      expect(find.textContaining('00ff4100'), findsNothing);
      expect(bytes, findsNothing);
      expect(find.byType(SelectableText), findsNothing);
    }

    await bench.openImages(() async => [_image(4, 'sample.png')]);
    await tester.pumpAndSettle();
    await tap('Detect');
    await publish(0);
    expectOverlay(BarcodeOverlay.decodes);
    await tap('Bounds');
    expectOverlay(BarcodeOverlay.bounds);
    await tap('Decodes');
    expectOverlay(BarcodeOverlay.decodes);
    await tap('Decodes');
    expectOverlay(BarcodeOverlay.none);
    await tap('Bounds');
    await tap('Bounds');
    expectOverlay(BarcodeOverlay.none);
    await tap('Bounds');

    // Enter History before a second upload completes.
    await tap('Detect');
    final wideHeader = headerRects();
    await tap('History');
    expect(headerRects(), wideHeader);
    expect(find.text('Decoded barcodes'), findsNothing);
    expect(source, findsNothing);
    expect(canvas, findsNothing);
    expect(find.byType(GrayFrameView), findsNothing);
    expect(historyImages, findsNothing);
    expect(find.text('Detect'), findsNothing);
    expect(tester.widget<Checkbox>(find.byType(Checkbox)).value, isTrue);
    expect(bench.history.map((entry) => entry.analyses), [2, 2, 2]);
    await publish(1);
    expect(historyImages, findsNothing);
    expect(find.byType(GrayRasterView), findsNothing);

    final entry = find.byType(ExpansionTile).first;
    await tester.tap(entry);
    await tester.pumpAndSettle();
    expect(bytes, findsWidgets);
    expect(find.textContaining('retained payload'), findsWidgets);
    final binary = find.byKey(const ValueKey('barcode 1'));
    await tester.ensureVisible(binary);
    await tester.tap(binary);
    await tester.pumpAndSettle();
    expect(find.text('00ff4100'), findsOneWidget);
    await tap('Scanner');
    expect(bytes, findsNothing);
    expect(source, findsOneWidget);
    await publish(2);
    expectOverlay(BarcodeOverlay.bounds);
    expect(calls, 2); // A completed still scan must not be rearmed.

    await tester.binding.setSurfaceSize(const Size(390, 700));
    tester.platformDispatcher.textScaleFactorTestValue = 1.5;
    await tester.pumpAndSettle();
    final narrowHeader = headerRects();
    await tap('History');
    expect(headerRects(), narrowHeader);
    expect(bench.history.map((entry) => entry.analyses), [2, 2, 2]);
    expect(bytes, findsNothing);
    await tap('Keep history');
    await tester.tap(clear);
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(bench.history, isEmpty);
    expect(tester.widget<IconButton>(clear).onPressed, isNull);
    expect(tester.widget<Checkbox>(find.byType(Checkbox)).value, isFalse);
    expect(bench.inspectionResult?.barcodes?.first.text, 'retained payload');
    expect(historyImages, findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('source deadlines and linked-component drafts apply only on Apply', (tester) async {
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.binding.setSurfaceSize(const Size(1280, 960));
    final camera = _Camera();
    final calls = <_Call>[];
    final bench = Workbench(
      normalize: (bytes, _) async => _frame(bytes.single),
      connect: camera.open,
      enumerate: () async => const [],
      analyze: (request) {
        final call = _Call(request);
        calls.add(call);
        return call.result.future;
      },
    );
    await tester.pumpWidget(MaterialApp(home: WorkbenchScreen.withWorkbench(
      () => bench, (_) async => throw StateError('No raster needed'),
    )));
    final formats = find.widgetWithText(TextButton, 'Formats and limits');
    final dialog = find.byType(AlertDialog);
    final slider = find.descendant(of: dialog, matching: find.byType(Slider));
    final linked = find.widgetWithText(CheckboxListTile, 'Read linked component');
    Future<void> open(int valueMs, {int stillMs = 1000}) async {
      await tester.tap(formats);
      await tester.pumpAndSettle();
      expect(find.text('Camera deadline: $valueMs ms'), findsOneWidget);
      expect(find.text('Still image deadline: $stillMs ms'), findsOneWidget);
    }
    Future<void> moveToEndpoint({required bool maximum, bool still = false}) async {
      final rect = tester.getRect(slider.at(still ? 1 : 0));
      await tester.tapAt(Offset(maximum ? rect.right - 1 : rect.left + 1, rect.center.dy));
      await tester.pumpAndSettle();
      expect(find.text('${still ? 'Still image' : 'Camera'} deadline: ${maximum ? 1000 : 50} ms'),
        findsOneWidget);
    }
    Future<void> toggleLinked() async {
      await tester.ensureVisible(linked);
      await tester.pumpAndSettle();
      await tester.tap(linked);
      await tester.pumpAndSettle();
    }
    Future<void> close(String action) async {
      await tester.tap(find.descendant(of: dialog, matching: find.text(action)));
      await tester.pumpAndSettle();
    }

    await open(200);
    await moveToEndpoint(maximum: false);
    await moveToEndpoint(maximum: false, still: true);
    expect(tester.widget<CheckboxListTile>(linked).value, isTrue);
    await toggleLinked();
    await close('Cancel');
    await open(200);
    expect(tester.widget<CheckboxListTile>(linked).value, isTrue);
    await moveToEndpoint(maximum: true);
    await close('Apply');
    await open(1000);
    expect(tester.widget<CheckboxListTile>(linked).value, isTrue);
    await close('Cancel');

    await bench.startCamera();
    camera.offer(_frame(1));
    await tester.pump();
    final detect = calls.single;
    expect(detect.request.budgetMs, 1000);
    expect(detect.request.formats.dataBarReadLinkedComponent, isTrue);
    await open(1000);
    await moveToEndpoint(maximum: false);
    await toggleLinked();
    await close('Apply');
    expect(detect.request.budgetMs, 1000);
    expect(detect.request.formats.dataBarReadLinkedComponent, isTrue);
    detect.complete(_decoded('stale after applying the camera deadline'));
    await tester.pump();
    expect(bench.analyzed, isNull);
    camera.offer(_frame(2));
    await tester.pump();
    expect(calls, hasLength(1));
    expect(camera.reads, 1);

    bench.findRegions();
    camera.offer(_frame(3));
    await tester.pump();
    final findRegions = calls.last;
    expect(findRegions.request.operation, WorkbenchOperation.findRegions);
    expect(findRegions.request.budgetMs, 50);
    expect(findRegions.request.formats.dataBarReadLinkedComponent, isFalse);
    bench.cancel();
    findRegions.complete(_localized());
    await tester.pump();

    await bench.openImages(() async => [_image(5, 'still.png')]);
    await tester.pump();
    await open(50);
    await moveToEndpoint(maximum: false, still: true);
    await close('Apply');
    bench.detect();
    await tester.pump();
    expect(calls.last.request.budgetMs, 50);
    calls.last.complete(_decoded('still at the applied deadline'));
    await tester.pump();
    await bench.startCamera();
    camera.offer(_frame(6));
    await tester.pump();
    expect(calls.last.request.cameraFrame, 1);
    expect(calls.last.request.budgetMs, 50);
    calls.last.complete(_decoded('live deadline unchanged'));
    await tester.pumpWidget(const SizedBox.shrink());
    await bench.close();
  });

  testWidgets('collapsed expert drafts validate and preserve inherited versus Unlimited budgets', (tester) async {
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.binding.setSurfaceSize(const Size(1280, 960));
    final requests = <AnalysisRequest>[];
    final bench = Workbench(
      normalize: (bytes, _) async => _frame(bytes.single),
      enumerate: () async => const [],
      analyze: (request) async {
        requests.add(request);
        return request.operation == WorkbenchOperation.findRegions ? _localized() : _decoded('read');
      },
    );
    await tester.pumpWidget(MaterialApp(home: WorkbenchScreen.withWorkbench(
      () => bench, (_) async => throw StateError('No raster needed'),
    )));
    await bench.openImages(() async => [_image(5, 'expert.png')]);
    await tester.pump();

    final dialog = find.byType(AlertDialog);
    final expert = find.text('Expert Configuration');
    final apply = find.descendant(of: dialog, matching: find.text('Apply'));
    Finder field(String label) => find.widgetWithText(TextFormField, label);
    final detectCap = field('Detect region cap');
    final findBudget = field('Find Regions budget (ms)');
    final decodeBudget = field('Supplied decode budget (ms)');

    Future<void> open() async {
      await tester.tap(find.widgetWithText(TextButton, 'Formats and limits'));
      await tester.pumpAndSettle();
      expect(expert, findsOneWidget);
      expect(detectCap, findsNothing);
    }

    Future<void> disclose() async {
      await tester.ensureVisible(expert);
      await tester.tap(expert);
      await tester.pumpAndSettle();
    }

    Future<void> enter(Finder target, String text) async {
      await tester.ensureVisible(target);
      await tester.enterText(target, text);
      await tester.pumpAndSettle();
    }

    Future<AnalysisRequest> run(void Function() action) async {
      action();
      await tester.pumpAndSettle();
      return requests.last;
    }

    await open();
    await disclose();
    await enter(detectCap, '129');
    await enter(findBudget, '0');
    await enter(decodeBudget, '2500');
    await disclose();
    expect(detectCap, findsNothing);
    await tester.tap(apply);
    await tester.pumpAndSettle();
    expect(find.text('Enter 1–128.'), findsOneWidget);
    expect(bench.detectMaxRegions, 32);
    expect(bench.findLimits.budgetMs, isNull);
    await enter(detectCap, '17');
    await disclose();
    await tester.tap(apply);
    await tester.pumpAndSettle();
    expect(dialog, findsNothing);

    final detect = await run(bench.detect);
    expect((detect.budgetMs, detect.maxRegions), (1000, 17));
    expect((await run(bench.findRegions)).budgetMs, 0);
    final explicitDecode = await run(bench.decodeFoundRegions);
    expect((explicitDecode.budgetMs, explicitDecode.maxRegions), (2500, null));

    await open();
    await disclose();
    await enter(findBudget, '');
    await enter(decodeBudget, '0');
    await disclose();
    await tester.tap(apply);
    await tester.pumpAndSettle();
    expect((await run(bench.findRegions)).budgetMs, 1000);
    expect((await run(bench.decodeFoundRegions)).budgetMs, 0);

    await open();
    await disclose();
    await enter(decodeBudget, '');
    await tester.tapAt(const Offset(10, 10));
    await tester.pumpAndSettle();
    expect(dialog, findsNothing);
    await run(bench.findRegions);
    expect((await run(bench.decodeFoundRegions)).budgetMs, 0);
  });

  testWidgets('format settings trail the analysis controls at each width', (tester) async {
    addTearDown(() => tester.binding.setSurfaceSize(null));
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await tester.binding.setSurfaceSize(const Size(1280, 960));
    final bench = Workbench(
      normalize: (bytes, _) async => _frame(bytes.single),
      enumerate: () async => const [],
      analyze: (_) async => _localized(),
    );
    await tester.pumpWidget(MaterialApp(home: WorkbenchScreen.withWorkbench(
      () => bench, (_) async => throw StateError('No raster needed'),
    )));
    final canvas = find.byKey(const ValueKey('analyzed-viewport'));
    final formats = find.widgetWithText(TextButton, 'Formats and limits');
    final detect = find.widgetWithText(FilledButton, 'Detect');
    final findRegions = find.widgetWithText(OutlinedButton, 'Find Regions');
    final cancel = find.widgetWithText(OutlinedButton, 'Cancel');
    final decode = find.widgetWithText(OutlinedButton, 'Decode found regions');
    final dialog = find.byType(AlertDialog);

    Future<void> openAndClose() async {
      await tester.ensureVisible(formats);
      await tester.pumpAndSettle();
      await tester.tap(formats);
      await tester.pumpAndSettle();
      expect(find.descendant(of: dialog, matching: find.text('Formats and limits')), findsOneWidget);
      await tester.tap(find.descendant(of: dialog, matching: find.text('Cancel')));
      await tester.pumpAndSettle();
    }

    expect(decode, findsNothing);
    for (final size in [const Size(1280, 960), const Size(1160, 780)]) {
      await tester.binding.setSurfaceSize(size);
      await tester.pump();
      for (final action in [detect, findRegions, cancel]) {
        expect(tester.getCenter(action).dy, tester.getCenter(formats).dy,
          reason: '$size ${[detect, findRegions, cancel, formats, canvas].map(tester.getRect).toList()}');
      }
      expect(tester.getRect(formats).right, closeTo(tester.getRect(canvas).right, .01));
    }
    await openAndClose();
    await bench.openImages(() async => [_image(15, 'settings')]);
    await tester.pump();
    await tester.tap(findRegions);
    await tester.pumpAndSettle();
    expect(decode, findsOneWidget);
    await openAndClose();

    await tester.binding.setSurfaceSize(const Size(390, 700));
    tester.platformDispatcher.textScaleFactorTestValue = 1.5;
    await tester.pumpAndSettle();
    expect(tester.getRect(formats).right, closeTo(tester.getRect(canvas).right, .01));
    expect(tester.getCenter(formats).dy, greaterThan(tester.getCenter(cancel).dy));
    await openAndClose();
    expect(tester.takeException(), isNull);
  });

  testWidgets('fast live scans keep the last rendered pixels and results together', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 960));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    final camera = _Camera();
    final uploads = <({GrayFrame frame, Completer<ui.Image> ready})>[];
    final bench = Workbench(
      connect: camera.open,
      enumerate: () async => const [],
      analyze: (request) async => request.frame.bytes.first == 159
          ? _decoded('', empty: true, stop: LocalizationStop.deadline)
          : _decoded('Frame ${request.frame.bytes.first}'),
    );
    bench.setKeepHistory(false);
    await tester.pumpWidget(MaterialApp(home: WorkbenchScreen.withWorkbench(
      () => bench,
      (frame) {
        final upload = (frame: frame, ready: Completer<ui.Image>());
        uploads.add(upload);
        return upload.ready.future;
      },
    )));
    await bench.startCamera();
    await tester.pump();
    final preview = find.byKey(const ValueKey('test-camera-preview'));
    final previewElement = tester.element(preview);
    final source = find.byKey(const ValueKey('source-viewport'));
    final canvas = find.byKey(const ValueKey('analyzed-viewport'));
    final raster = find.descendant(of: canvas, matching: find.byType(RawImage));
    expect(find.byType(ExpansionTile), findsNothing);

    void expectWide(Size size) {
      final canvasRect = tester.getRect(canvas);
      final sourceRect = tester.getRect(source);
      final page = Offset.zero & size;
      for (final finder in [
        canvas, source, find.text('Open Images'), find.text('Stop camera'),
        find.text('Freeze'), find.text('Detect'), find.text('Find Regions'),
        find.text('Cancel'), find.text('History'),
      ]) {
        final rect = tester.getRect(finder);
        expect(page.intersect(rect), rect, reason: '$finder fits without scrolling');
      }
      expect(sourceRect.left - canvasRect.right, 16);
      expect(sourceRect.height, lessThanOrEqualTo(160));
      expect(canvasRect.width * canvasRect.height,
        greaterThanOrEqualTo(2 * sourceRect.width * sourceRect.height));
      final image = tester.getRect(raster);
      expect(canvasRect.intersect(image), image, reason: 'Fit shows the full raster');
      expect(image.width / image.height, closeTo(1.5, 0.01));
    }

    expect(find.text('Waiting for the first analyzed frame…'), findsOneWidget);

    Future<void> offer(int value) async {
      camera.offer(_frame(value));
      await tester.pump();
    }

    Future<void> publish(int index) async {
      final upload = uploads[index];
      final image = await tester.runAsync(() => rasterizeGrayFrame(upload.frame));
      upload.ready.complete(image!);
      await tester.pumpAndSettle();
    }

    Future<void> expectPresented(int value) async {
      final view = tester.widget<RawImage>(raster);
      final pixels = await tester.runAsync(() => view.image!.toByteData());
      expect(pixels!.getUint8(0), value);
      expect(find.text('Frame $value'), findsOneWidget);
      expect(find.text('1. Code 128'), findsOneWidget);
      expect(find.byType(BarcodeDetailsView), findsNothing);
      expect(find.textContaining('1 barcode in camera frame #'), findsOneWidget);
    }

    await offer(31);
    await offer(63);
    await offer(95);
    expect(uploads.map((u) => u.frame.bytes.first), [31]);
    await publish(0);
    await expectPresented(31);
    expect(find.text('Frame 95'), findsNothing);
    expect(find.text('1 barcode in camera frame #1'), findsOneWidget);
    expect(uploads.map((u) => u.frame.bytes.first), [31, 95]);
    await publish(1);
    await expectPresented(95);
    expect(find.text('Frame 31'), findsNothing);
    expect(find.text('1 barcode in camera frame #3'), findsOneWidget);
    expectWide(const Size(1280, 960));
    await tester.binding.setSurfaceSize(const Size(1160, 780));
    await tester.pump();
    expectWide(const Size(1160, 780));

    await offer(127);
    await expectPresented(95);
    await tester.tap(find.text('Cancel'));
    await tester.pump();
    expect(raster, findsNothing);
    expect(find.text('Frame 95'), findsNothing);
    await publish(2);
    expect(raster, findsNothing);
    expect(find.text('Frame 127'), findsNothing);

    await tester.tap(find.text('Detect'));
    await tester.pump();
    await offer(143);
    await publish(3);
    expect(find.byType(ExpansionTile), findsNothing);
    expect(find.text('Frame 143'), findsOneWidget);

    await tester.binding.setSurfaceSize(const Size(390, 700));
    tester.platformDispatcher.textScaleFactorTestValue = 1.5;
    await tester.pump();
    expect(find.byType(ExpansionTile), findsNothing);
    expect(tester.element(preview), same(previewElement));
    for (final label in ['Open Images', 'Stop camera', 'Freeze', 'Detect', 'Find Regions', 'Cancel']) {
      final control = find.text(label);
      await tester.ensureVisible(control);
      await tester.pumpAndSettle();
      expect(control.hitTestable(), findsOneWidget);
    }
    await offer(159);
    await publish(4);
    final zero = find.text('0 barcodes in camera frame #6');
    await tester.ensureVisible(zero);
    await tester.pumpAndSettle();
    expect(zero.hitTestable(), findsOneWidget);
    expect(find.text('Decoded barcodes'), findsNothing);
    expect(find.text('Frame 143'), findsNothing);
    expect(find.textContaining('Partial — deadline reached'), findsOneWidget);

    await tester.binding.setSurfaceSize(const Size(1160, 780));
    tester.platformDispatcher.clearTextScaleFactorTestValue();
    await tester.pumpAndSettle();
    expect(tester.element(preview), same(previewElement));
    expect(bench.feed, same(camera));
    expect(camera.opens, 1);
    await offer(191);
    await publish(5);
    await expectPresented(191);
    expect(find.text('1 barcode in camera frame #7'), findsOneWidget);

    await tester.tap(find.text('Freeze'));
    await tester.pump();
    await offer(207);
    expect(find.text('Frozen source'), findsOneWidget);
    expect(tester.element(preview), same(previewElement));
    expect(raster, findsNothing);
    await tester.tap(find.text('Resume'));
    await tester.pumpAndSettle();
    expect(tester.element(preview), same(previewElement));
    expect(camera.opens, 1);
    await tester.tap(find.text('Detect'));
    await tester.pump();
    await offer(223);
    await publish(6);
    await expectPresented(223);
    expect(tester.takeException(), isNull);
    expect(camera.closes, 0);

    await tester.tap(find.text('History'));
    await tester.pumpAndSettle();
    expect(preview, findsNothing);
    expect(canvas, findsNothing);
    expect(find.descendant(
      of: find.byKey(const ValueKey('result-details-scroll')),
      matching: find.byType(RawImage),
    ), findsNothing);
    expect(camera.closes, 1);
    final reads = camera.reads;
    await offer(239);
    expect(camera.reads, reads);
    await tester.tap(find.byType(ExpansionTile).first);
    await tester.pumpAndSettle();
    expect(find.byType(BarcodeDetailsView), findsOneWidget);
    await tester.tap(find.text('Scanner'));
    await tester.pumpAndSettle();
    expect(find.byType(BarcodeDetailsView), findsNothing);
    expect(preview, findsOneWidget);
    expect(camera.opens, 2);
    await offer(247);
    // On remount, the last accepted frame may upload before the new one.
    for (var index = 7; index < uploads.length; index++) {
      await publish(index);
    }
    await expectPresented(247);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('100% inspection follows the still, not the analysis or raster upload', (tester) async {
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.binding.setSurfaceSize(const Size(1280, 960));
    const width = 1500, height = 1000;
    final uploads = <({GrayFrame frame, Completer<ui.Image> ready})>[];
    final bench = Workbench(
      normalize: (bytes, _) async => GrayFrame(
        Uint8List(width * height)..fillRange(0, width * height, bytes.single),
        width: width, height: height, stride: width,
      ),
      enumerate: () async => const [],
      analyze: (request) async => switch (request.frame.bytes.first) {
        1 => _decoded('', barcodes: [
          _positionedBarcode('first', 760, 520),
          _positionedBarcode('second', 75, 90),
        ]),
        2 => _decoded('', barcodes: [_positionedBarcode('edge', 1450, 960)]),
        _ => _decoded('', empty: true),
      },
    );
    await tester.pumpWidget(MaterialApp(home: WorkbenchScreen.withWorkbench(
      () => bench,
      (frame) {
        final ready = Completer<ui.Image>();
        uploads.add((frame: frame, ready: ready));
        return ready.future;
      },
    )));
    await bench.openImages(() async => [
      _image(1, 'first.png'), _image(2, 'edge.png'), _image(3, 'empty.png'),
    ]);
    await tester.pumpAndSettle();
    final stage = find.byKey(const ValueKey('analyzed-viewport'));
    final raster = find.descendant(of: stage, matching: find.byType(RawImage));
    final viewer = find.descendant(of: stage, matching: find.byType(InteractiveViewer));
    Offset pan() {
      final matrix = tester.widget<InteractiveViewer>(viewer).transformationController!.value;
      return Offset(-matrix.entry(0, 3), -matrix.entry(1, 3));
    }

    Future<void> detect() async {
      await tester.tap(find.text('Detect'));
      await tester.pumpAndSettle();
      expect(raster, findsNothing);
    }

    Future<void> publish(int index) async {
      final upload = uploads[index];
      final image = await tester.runAsync(() => rasterizeGrayFrame(upload.frame));
      upload.ready.complete(image!);
      await tester.pumpAndSettle();
    }

    await detect();
    await publish(0);
    await tester.tap(find.text('100%'));
    await tester.pumpAndSettle();
    final inner = tester.getSize(viewer);
    expect(pan(), Offset(780 - inner.width / 2, 535 - inner.height / 2));
    await tester.timedDrag(viewer, const Offset(-80, -50), const Duration(milliseconds: 450));
    await tester.pumpAndSettle();
    final dragged = pan();
    expect(dragged.dx, greaterThan(780 - inner.width / 2));
    expect(dragged.dy, greaterThan(535 - inner.height / 2));
    await detect();
    await publish(1);
    expect(pan(), dragged);
    await tester.tap(find.text('Fit'));
    await tester.pumpAndSettle();
    expect(viewer, findsNothing);
    await tester.tap(find.text('100%'));
    await tester.pumpAndSettle();
    expect(pan(), dragged);

    await bench.moveImage(1);
    await tester.pumpAndSettle();
    await detect();
    await publish(2);
    expect(pan(), Offset(width - inner.width, height - inner.height));
    await tester.binding.setSurfaceSize(const Size(1280, 1500));
    await tester.pumpAndSettle();
    expect(pan(), Offset(width - tester.getSize(viewer).width, 0));
    await tester.timedDrag(viewer, const Offset(750, -50), const Duration(milliseconds: 450));
    await tester.pumpAndSettle();
    final origin = pan();
    expect(origin.distance, lessThan(1e-8));
    await detect();
    await publish(3);
    expect(pan(), origin, reason: 'a deliberate origin is an inspection position');

    await detect();
    await bench.moveImage(1);
    await tester.pumpAndSettle();
    await detect();
    await publish(4);
    expect(raster, findsNothing, reason: 'the old upload cannot publish after navigation');
    await publish(5);
    expect(pan().distance, 0, reason: 'the new empty result starts at origin');
    expect(find.text('0 barcodes'), findsOneWidget);
  });

  test('freeze pins new pixels and resume drops reusable regions', () async {
    final camera = _Camera();
    final harness = _Harness(connect: camera.open);
    final bench = harness.bench;
    await bench.startCamera();
    final live = _frame(1);
    final frozen = _frame(2);
    camera.offer(live);
    await _turn();
    bench.freeze();
    camera.offer(live);
    expect(camera.reads, 1);
    expect(bench.source, WorkbenchSource.freezing);
    harness.calls.single.complete(_decoded('outstanding live detection'));
    await _turn();
    expect(bench.analyzed, isNull);
    camera.offer(frozen);
    expect(bench.source, WorkbenchSource.frozen);
    expect(bench.sourceFrame, same(frozen));
    camera.offer(live);
    expect(camera.reads, 2);
    expect(harness.calls, hasLength(1));

    bench.findRegions();
    await _turn();
    final find = harness.calls.last;
    expect(find.request.budgetMs, 1000);
    expect(find.request.frame, same(frozen));
    final regions = _localized();
    find.complete(regions);
    await _turn();
    bench.decodeFoundRegions();
    await _turn();
    final decode = harness.calls.last;
    expect(decode.request.frame, same(frozen));
    expect(decode.request.budgetMs, 1000);
    expect(decode.request.suppliedRegions, same(regions.localized!.regions));
    decode.complete(_decoded('accepted from frozen pixels'));
    await _turn();
    expect(bench.analyzed?.frame, same(frozen));
    expect(bench.analyzed?.reply.decoded?.barcodes.single.text, 'accepted from frozen pixels');
    expect(bench.analyzed?.status, isNot(contains('Localization')));
    bench.decodeFoundRegions();
    await _turn();
    final lateDecode = harness.calls.last;
    bench.resume();
    expect(bench.source, WorkbenchSource.live);
    expect(bench.sourceFrame, isNull);
    expect(bench.canDecode, isFalse);
    lateDecode.complete(_decoded('resumed while decoding'));
    await _turn();
    camera.offer(live);
    expect(bench.analyzed, isNull);
    expect(camera.reads, 2);
    expect(harness.calls, hasLength(4));
  });

  test('a superseded camera initializer closes without replacing the preview', () async {
    final oldCamera = _Camera();
    final newCamera = _Camera();
    final lateFeed = Completer<CameraFeed>();
    final opened = <String?>[];
    final harness = _Harness(
      connect: (id, {required onFrame, required onError}) async {
        opened.add(id);
        if (id == 'new') return newCamera.open(id, onFrame: onFrame, onError: onError);
        await oldCamera.open(id, onFrame: onFrame, onError: onError);
        return lateFeed.future;
      },
    );
    addTearDown(() {
      if (!lateFeed.isCompleted) lateFeed.complete(oldCamera);
    });
    final bench = harness.bench;
    final starting = bench.startCamera();
    await _turn();
    expect(bench.openingCamera, isTrue);
    oldCamera.offer(_frame(1));
    expect(oldCamera.reads, 0);
    final stopping = bench.stopCamera();
    bench.selectCamera('new');
    final restarting = bench.startCamera();
    expect(bench.feed, isNull);
    expect(opened, [null]);
    lateFeed.complete(oldCamera);
    await Future.wait([starting, stopping, restarting]);
    expect(opened, [null, 'new']);
    expect(oldCamera.closes, 1);
    expect(bench.feed, same(newCamera));
    oldCamera.offer(_frame(1));
    expect(oldCamera.reads, 0);
    final newFrame = _frame(2);
    newCamera.offer(newFrame);
    await _turn();
    expect(harness.calls.single.request.frame, same(newFrame));
    final closing = bench.close();
    harness.calls.single.complete(_decoded('while closed'));
    await closing;
    expect(newCamera.closes, 1);
    expect(bench.analyzed, isNull);
  });

  test('a permission error does not prevent file recovery or camera retry', () async {
    final camera = _Camera();
    var deny = true;
    final harness = _Harness(
      connect: (id, {required onFrame, required onError}) async {
        if (deny) throw StateError('camera permission denied');
        return camera.open(id, onFrame: onFrame, onError: onError);
      },
    );
    final bench = harness.bench;
    await bench.startCamera();
    expect(bench.cameraError, contains('permission denied'));
    expect(bench.cameraSelected, isFalse);
    await bench.openImages(() async => [_image(1, 'usable.png')]);
    expect(bench.sourceFrame, isNotNull);
    expect(bench.fileError, isNull);
    deny = false;
    await bench.startCamera();
    expect(bench.feed, same(camera));
    expect(bench.cameraError, isNull);
    expect(harness.calls, isEmpty);
  });

  test('History retires live camera callbacks and restores only the active operation', () async {
    final opening = Completer<CameraFeed>();
    final oldCamera = _Camera();
    final newCamera = _Camera();
    var opens = 0;
    final harness = _Harness(connect: (id, {required onFrame, required onError}) async {
      final camera = opens++ == 0 ? oldCamera : newCamera;
      await camera.open(id, onFrame: onFrame, onError: onError);
      return identical(camera, oldCamera) ? opening.future : camera;
    });
    final bench = harness.bench;
    final starting = bench.startCamera();
    await _turn();
    bench.showHistory();
    expect(bench.mode, WorkbenchMode.history);
    bench.showScanner();
    bench.showHistory();
    opening.complete(oldCamera);
    await starting;
    await _turn();
    oldCamera.offer(_frame(1));
    expect(oldCamera.reads, 0);
    expect(oldCamera.closes, 1);
    expect(bench.feed, isNull);
    expect(opens, 1);
    expect(harness.calls, isEmpty);

    bench.showScanner();
    await _turn();
    expect(bench.feed, same(newCamera));
    newCamera.offer(_frame(2));
    await _turn();
    harness.calls.single.complete(_decoded('retained'));
    await _turn();
    newCamera.offer(_frame(3));
    await _turn();
    bench.showHistory();
    harness.calls.last.complete(_decoded('retired reply'));
    newCamera.offer(_frame(4));
    await _turn();
    expect(newCamera.reads, 2);
    expect(bench.analyzed, isNull);
    expect(bench.inspectionResult?.barcodes?.single.text, 'retained');
    expect(bench.history.single.barcode.text, 'retained');

    bench.showScanner();
    await _turn();
    bench.cancel();
    bench.showHistory();
    bench.showScanner();
    await _turn();
    newCamera.offer(_frame(5));
    await _turn();
    expect(bench.canCancel, isFalse);
    expect(harness.calls, hasLength(2));
    expect(bench.history.single.analyses, 1);
    await bench.close();
  });

  test('History retires the picker and keeps pending file pixels private', () async {
    final normalization = Completer<GrayFrame>();
    final picker = Completer<List<XFile>>();
    final harness = _Harness(normalize: (_, _) => normalization.future);
    final bench = harness.bench;
    final load = bench.openImages(() async => [_image(1, 'chosen.png')]);
    await _turn();
    expect(bench.loadingImage, isTrue);
    final picking = bench.openImages(() => picker.future);
    bench.showHistory();
    final frame = _frame(1);
    normalization.complete(frame);
    await load;
    expect(bench.sourceFrame, isNull);
    bench.showScanner();
    picker.complete([_image(2, 'retired.png')]);
    await picking;
    expect(bench.sourceFrame, same(frame));
    expect(bench.fileName, 'chosen.png');
    expect(harness.calls, isEmpty);
  });

  for (final frozen in [false, true]) {
    test('History suspends and resumes the exact ${frozen ? 'frozen' : 'file'} request', () async {
      final camera = _Camera();
      final frame = _frame(1);
      final harness = _Harness(connect: camera.open, normalize: (_, _) async => frame);
      final bench = harness.bench;
      if (frozen) {
        await bench.startCamera();
        bench.freeze();
        camera.offer(frame);
      } else {
        await bench.openImages(() async => [_image(1, 'sample.png')]);
      }
      bench.findRegions();
      await _turn();
      final found = _localized();
      harness.calls.single.complete(found);
      await _turn();
      bench.decodeFoundRegions();
      await _turn();
      final first = harness.calls.last;
      bench.showHistory();
      expect(bench.sourceFrame, isNull);
      expect(bench.feed, isNull);
      expect(bench.canAnalyze, isFalse);
      expect(bench.canDecode, isFalse);
      bench.detect();
      bench.findRegions();
      bench.decodeFoundRegions();
      bench.showScanner();
      bench.showHistory();
      first.complete(_decoded('retired'));
      await _turn();
      expect(bench.history, isEmpty);
      expect(harness.calls, hasLength(2));

      bench.showScanner();
      await _turn();
      expect(bench.sourceFrame, same(frame));
      final resumed = harness.calls.last;
      expect(harness.calls, hasLength(3));
      expect(resumed.request.frame, same(frame));
      expect(resumed.request.operation, WorkbenchOperation.decodeRegions);
      expect(resumed.request.suppliedRegions, same(found.localized!.regions));
      resumed.complete(_decoded('resumed'));
      await _turn();
      bench.showHistory();
      expect(bench.inspectionResult?.barcodes?.single.text, 'resumed');
      expect(bench.history.single.barcode.text, 'resumed');
      bench.showScanner();
      await _turn();
      expect(harness.calls, hasLength(3));
      if (frozen) {
        expect(camera.opens, 1, reason: 'frozen pixels do not need a connected camera');
        expect(bench.feed, isNull);
        bench.resume();
        await _turn();
        expect(camera.opens, 2);
        camera.offer(_frame(2));
        await _turn();
        expect(harness.calls, hasLength(3), reason: 'Resume only reconnects the preview');
      }
      await bench.close();
    });
  }
}

Future<void> _turn() => Future<void>.delayed(Duration.zero);

GrayFrame _frame(int value) => GrayFrame(
  Uint8List(27)..fillRange(0, 27, value),
  width: 6,
  height: 4,
  stride: 7,
);

XFile _image(int value, String name) =>
    XFile.fromData(Uint8List.fromList([value]), name: name, path: name);

const _corners = [1.0, 1.0, 5.0, 1.0, 5.0, 3.0, 1.0, 3.0];
const _execution = ExecutionInfo(
  availableCpus: 2, participantLimit: 1, poolHelpers: 0, participantsUsed: 1, peakParticipants: 1,
);

AnalysisReply _localized() => (decoded: null, localized: LocalizationResult(
  regions: [Region(corners: _corners, left: 1, top: 1, right: 5, bottom: 3)],
  stopReason: LocalizationStop.regionLimit,
  elapsedMs: 5,
  execution: _execution,
));

AnalysisReply _decoded(String text, {
  LocalizationStop stop = LocalizationStop.complete, bool empty = false,
  Symbology symbology = Symbology.code128, bool duplicatePoses = false,
  List<Barcode>? barcodes,
}) => (
  localized: null,
  decoded: DecodingResult(
    barcodes: barcodes ?? [
      if (!empty) _barcode(text, symbology, left: 1),
      if (duplicatePoses) _barcode(text, symbology, left: 2),
    ],
    stopReason: stop,
    elapsedMs: 12,
    localizationMs: 4,
    execution: _execution,
  ),
);

Barcode _barcode(String text, Symbology symbology, {required int left}) => Barcode(
  corners: [left.toDouble(), 1, 5, 1, 5, 3, left.toDouble(), 3],
  left: left, top: 1, right: 5, bottom: 3, symbology: symbology, text: text,
  votes: 1, scanlines: 1, fitError: 0, details: null,
);

Barcode _positionedBarcode(String text, int x, int y) => Barcode(
  corners: [x.toDouble(), y.toDouble(), x + 40.0, y.toDouble(),
    x + 40.0, y + 30.0, x.toDouble(), y + 30.0],
  left: x, top: y, right: x + 40, bottom: y + 30, symbology: Symbology.code128,
  text: text, votes: 1, scanlines: 1, fitError: 0, details: null,
);

class _Call {
  _Call(this.request);
  final AnalysisRequest request;
  final result = Completer<AnalysisReply>();
  void complete(AnalysisReply reply) => result.complete(reply);
}

class _Harness {
  _Harness({CameraOpener? connect, Future<GrayFrame> Function(Uint8List, int)? normalize}) {
    bench = Workbench(
      normalize: normalize ?? (bytes, _) async => _frame(bytes.single),
      connect: connect ?? _Camera().open,
      enumerate: () async => const [CameraDevice('new', 'Camera two')],
      analyze: (request) {
        final call = _Call(request);
        calls.add(call);
        return call.result.future;
      },
    );
    addTearDown(() async {
      final closing = bench.close();
      for (final call in calls) {
        if (!call.result.isCompleted) call.complete(_decoded('discarded during teardown'));
      }
      await closing;
      bench.dispose();
    });
  }

  final calls = <_Call>[];
  late final Workbench bench;
}

class _Camera implements CameraFeed {
  CameraFrameCallback? _onFrame;
  int reads = 0;
  int opens = 0;
  int closes = 0;

  Future<CameraFeed> open(
    String? id, {
    required CameraFrameCallback onFrame,
    required void Function(Object) onError,
  }) async {
    opens++;
    _onFrame = onFrame;
    return this;
  }

  void offer(GrayFrame frame) {
    var offering = true;
    _onFrame!(() {
      expect(offering, isTrue, reason: 'the source is borrowed only inside onFrame');
      reads++;
      return frame;
    });
    offering = false;
  }

  @override
  Widget get preview => const SizedBox(key: ValueKey('test-camera-preview'), width: 120, height: 90);

  @override
  Future<void> close() async {
    closes++;
  }
}
