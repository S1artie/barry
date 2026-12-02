// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart' show CameraDeadlineSlider;
import 'package:barry_flutter_mobile/mobile_camera.dart';
import 'package:barry_flutter_mobile/mobile_session.dart';
import 'package:barry_flutter_mobile/mobile_settings.dart';
import 'package:barry_flutter_mobile/scanner_app.dart';
import 'package:camera/camera.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _execution = ExecutionInfo(
  availableCpus: 4, participantLimit: 4, poolHelpers: 3, participantsUsed: 1, peakParticipants: 1,
);

DecodingResult _result(List<Barcode> barcodes, {LocalizationStop stop = LocalizationStop.complete}) => DecodingResult(
  barcodes: barcodes, stopReason: stop, elapsedMs: 17, localizationMs: 13, execution: _execution,
);

Barcode _code(String text, {int left = 0}) => Barcode(
  corners: [left.toDouble(), 0, left + 1.0, 0, left + 1.0, 1, left.toDouble(), 1],
  left: left, top: 0, right: left + 1, bottom: 1,
  symbology: Symbology.code128, text: text, votes: 1, scanlines: 1, fitError: 0, details: null,
);

Barcode _binary(List<int> bytes) => Barcode(
  corners: const [0, 0, 1, 0, 1, 1, 0, 1], left: 0, top: 0, right: 1, bottom: 1,
  symbology: Symbology.dotCode, text: null, votes: 1, scanlines: 0, fitError: 0,
  details: DotCodeInfo(
    payloadBytes: bytes, hasText: false, rows: 10, columns: 13, mask: 0, correctedCodewords: 0,
    gs1: false, readerProgramming: false, macroFormat: null, eciControls: const [],
    sequenceIndex: null, sequenceCount: null,
  ),
);

GrayFrame _frame() => GrayFrame(Uint8List.fromList([1, 2, 3, 4, 5, 6]), width: 3, height: 2, stride: 3);

final class _FakeCamera implements MobileCamera {
  _FakeCamera(this.callbacks);

  final CameraCallbacks callbacks;
  var conversions = 0;
  var closed = false;
  Offset? focus;
  final torch = Completer<void>();

  void offer({GrayFrame Function()? read, int turns = 0, DateTime? captured}) {
    callbacks.onFrame(() {
      conversions++;
      return read == null ? _frame() : read();
    }, turns, captured ?? DateTime.now());
  }

  @override
  Widget get preview => const ColoredBox(color: Colors.blue);
  @override
  Size get orientedPreviewSize => const Size(3, 4);
  @override
  bool get focusPointSupported => true;
  @override
  void focusAt(Offset point) => focus = point;
  @override
  void resetFocus() => focus = null;
  @override
  Future<void> setTorch(bool enabled) => torch.future;
  @override
  Future<void> close() async {
    closed = true;
  }
}

final class _Call {
  _Call(this.frame, this.options);
  final GrayFrame frame;
  final ScanOptions options;
  final reply = Completer<DecodingResult>();
}

final class _Rig {
  _Rig({OpenMobileCamera? openCamera}) {
    session = MobileSession(
      deviceCpus: 4,
      isIos: false,
      monotonicNow: () => time,
      haptic: () async { haptics++; },
      openCamera: openCamera ?? (callbacks) async {
        final camera = _FakeCamera(callbacks);
        cameras.add(camera);
        return camera;
      },
      openReader: (participants) async {
        readerEvents.add('open $participants');
        final active = <Future<DecodingResult>>[];
        return (
          scan: (frame, {required options}) {
            final call = _Call(frame, options);
            active.add(call.reply.future);
            calls.add(call);
            return call.reply.future;
          },
          close: () async {
            readerEvents.add('close $participants requested');
            await Future.wait(active);
            readerEvents.add('closed $participants');
          },
        );
      },
    );
  }

  late final MobileSession session;
  Duration time = Duration.zero;
  int haptics = 0;
  final cameras = <_FakeCamera>[];
  final calls = <_Call>[];
  final readerEvents = <String>[];
  _FakeCamera get camera => cameras.last;
  _Call get call => calls.last;

  Future<void> start(WidgetTester tester) async {
    session.setScannerVisible(true);
    session.setLifecycle(AppLifecycleState.resumed);
    await tester.pump();
    expect(session.readerReady, isTrue);
  }

  Future<void> stop(WidgetTester tester) async {
    session.dispose();
    await tester.pump();
    await session.released;
  }

  Future<void> emit(WidgetTester tester, List<Barcode> barcodes, {int ms = 0}) async {
    time += Duration(milliseconds: ms);
    if (ms != 0) await tester.pump(Duration(milliseconds: ms));
    final previous = calls.length;
    camera.offer();
    expect(calls, hasLength(previous + 1));
    call.reply.complete(_result(barcodes));
    await tester.pump();
  }
}

// Independently make EAN-13 bars for 4006381333931, with a full quiet zone.
// This input exists only in tests and enters the production frame/reader path.
GrayFrame _eanControl() {
  const digits = '4006381333931';
  const l = ['0001101', '0011001', '0010011', '0111101', '0100011',
    '0110001', '0101111', '0111011', '0110111', '0001011'];
  const g = ['0100111', '0110011', '0011011', '0100001', '0011101',
    '0111001', '0000101', '0010001', '0001001', '0010111'];
  const parity = 'LGLLGG'; // The leading digit 4 is encoded by this parity.
  final modules = StringBuffer('101');
  for (var i = 1; i <= 6; i++) {
    modules.write((parity[i - 1] == 'L' ? l : g)[int.parse(digits[i])]);
  }
  modules.write('01010');
  for (var i = 7; i <= 12; i++) {
    for (final bit in l[int.parse(digits[i])].codeUnits) {
      modules.writeCharCode(bit == 48 ? 49 : 48);
    }
  }
  modules.write('101');
  const width = 640, height = 384, moduleWidth = 4;
  final pattern = modules.toString().codeUnits;
  final left = (width - pattern.length * moduleWidth) ~/ 2;
  final bytes = Uint8List(width * height)..fillRange(0, width * height, 255);
  for (var y = 112; y < 272; y++) {
    for (var i = 0; i < pattern.length; i++) {
      if (pattern[i] == 49) {
        final x = y * width + left + i * moduleWidth;
        bytes.fillRange(x, x + moduleWidth, 0);
      }
    }
  }
  return GrayFrame(bytes, width: width, height: height, stride: width);
}

// The public Flutter consumer's independently encoded binary DotCode witness.
// Draw its antialiased dots here rather than requiring a private fixture file.
GrayFrame _dotCodeControl() {
  const matrix = [
    '10100000101000001', '01010000010101000', '10001010001010101', '01010100000000000',
    '10001010000000001', '00010000000101010', '10000010101010000', '01000101000101000',
    '10101010101010100', '01010001010100010', '00100000000010001', '00000001000100010',
    '00000000001000100', '01010101000001010', '00101010101010100', '00010101010100010',
    '10001000100000101', '01000101010001010', '10000010100000001', '01010000000001010',
  ];
  const pitch = 6, quiet = 24, width = 17 * pitch + 2 * quiet, height = 20 * pitch + 2 * quiet;
  final bytes = Uint8List(width * height)..fillRange(0, width * height, 255);
  for (final (row, line) in matrix.indexed) {
    for (var column = 0; column < line.length; column++) {
      if (line[column] == '0') continue;
      for (var y = 0; y < pitch; y++) {
        for (var x = 0; x < pitch; x++) {
          final dx = x + 0.5 - pitch / 2, dy = y + 0.5 - pitch / 2;
          final coverage = (0.4 * pitch + 0.5 - math.sqrt(dx * dx + dy * dy)).clamp(0.0, 1.0);
          bytes[(quiet + pitch * row + y) * width + quiet + pitch * column + x] =
              (255 * (1 - coverage)).round();
        }
      }
    }
  }
  return GrayFrame(bytes, width: width, height: height, stride: width);
}

Future<void> _waitFor(MobileSession session, bool Function() ready) async {
  if (ready()) return;
  final signal = Completer<void>();
  void listen() {
    if (!signal.isCompleted && ready()) signal.complete();
  }
  session.addListener(listen);
  try {
    await signal.future.timeout(const Duration(seconds: 8));
  } finally {
    session.removeListener(listen);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => SharedPreferences.setMockInitialValues({}));

  test('Android Y and iOS BGRA honor plane offsets, pitch and tight final rows', () {
    final android = Uint8List.fromList([99, 1, 90, 2, 91, 92, 3, 93, 4, 99]);
    final y = grayFromCameraPlane(Uint8List.sublistView(android, 1, 9), isIos: false,
      format: ImageFormatGroup.yuv420, planeCount: 3, width: 2, height: 2, rowStride: 5, pixelStride: 2);
    android[1] = 50;
    expect(y.stride, 2);
    expect(y.bytes, [1, 2, 3, 4]);
    final apple = Uint8List.fromList([99, 0, 0, 255, 255, 11, 12, 255, 0, 0, 255, 99]);
    final bgra = grayFromCameraPlane(Uint8List.sublistView(apple, 1, 11), isIos: true,
      format: ImageFormatGroup.bgra8888, planeCount: 1, width: 1, height: 2, rowStride: 6, pixelStride: null);
    expect(bgra.bytes, [76, 29]);
    expect(() => grayFromCameraPlane(Uint8List.sublistView(apple, 1, 10), isIos: true,
      format: ImageFormatGroup.bgra8888, planeCount: 1, width: 1, height: 2, rowStride: 6, pixelStride: null), throwsA(anything));
    expect(() => grayFromCameraPlane(apple, isIos: false, format: ImageFormatGroup.jpeg,
      planeCount: 1, width: 1, height: 1, rowStride: 1, pixelStride: 1), throwsFormatException);
  });

  test('focus cover crop and per-platform snapshot orientation', () {
    expect(previewFocusPoint(const Offset(0, 100), const Size(100, 200), const Size(160, 120)), const Offset(0.3125, 0.5));
    expect(previewFocusPoint(const Offset(100, 0), const Size(200, 100), const Size(120, 160)), const Offset(0.5, 0.3125));
    expect(rearFrameQuarterTurns(isIos: false, sensorOrientation: 90, deviceOrientation: DeviceOrientation.portraitUp), 1);
    expect(rearFrameQuarterTurns(isIos: false, sensorOrientation: 90, deviceOrientation: DeviceOrientation.landscapeRight), 2);
    expect(rearFrameQuarterTurns(isIos: true, sensorOrientation: 90, deviceOrientation: DeviceOrientation.portraitUp), 0);
  });

  test('preferences keep disabled parent children, explicit empty sets, and ITF zero', () async {
    const store = MobileSettingsStore();
    final original = MobileSettings(
      formats: SymbologySelection(
        enabled: {},
        eanUpc: EanUpcOptions(subtypes: {EanUpcSubtype.upcE}, supplement: SupplementPolicy.require5),
        itf: ItfOptions(subtypes: {}, maxLength: 0),
        qrSubtypes: {QrSubtype.microQr},
        pdf417Subtypes: {},
        dataBarSubtypes: {DataBarSubtype.expandedStacked},
        dataBarReadLinkedComponent: false,
      ),
      budgetMs: 1000, maxRegions: 128, participants: 3, haptics: false,
    );
    final legacy = jsonDecode(original.encode()) as Map<String, dynamic>;
    legacy.remove('dataBarReadLinkedComponent');
    SharedPreferences.setMockInitialValues({
      'de.firehead.barry.flutter.mobile.settings.v1': jsonEncode(legacy),
    });
    final migrated = await store.load(4);
    expect(migrated.formats.dataBarReadLinkedComponent, isTrue);
    expect(migrated.formats.dataBarSubtypes, {DataBarSubtype.expandedStacked});

    await store.save(original);
    await (await SharedPreferences.getInstance()).reload();
    final settings = await store.load(4);
    expect(settings.encode(), original.encode());
    expect(settings.formats.enabled, isEmpty);
    expect(settings.formats.itf!.maxLength, 0);
    expect(settings.formats.itf!.subtypes, isEmpty);
    expect(settings.formats.pdf417Subtypes, isEmpty);
    expect(settings.formats.eanUpc!.subtypes, {EanUpcSubtype.upcE});
    expect(settings.formats.dataBarSubtypes, {DataBarSubtype.expandedStacked});
    expect(settings.formats.dataBarReadLinkedComponent, isFalse);
    expect((await store.load(2)).participants, 0);
    expect(MobileSettings().formats.itf!.maxLength, isNull);
    expect(MobileSettings().formats.dataBarReadLinkedComponent, isTrue);
    for (final malformed in [null, 0, 'false']) {
      legacy['dataBarReadLinkedComponent'] = malformed;
      expect(() => MobileSettings.decode(jsonEncode(legacy), deviceCpus: 4),
        throwsA(isA<TypeError>()));
    }
  });

  test('saved explicit pre-Han Xin formats stay exact while fresh settings include Han Xin', () {
    final oldFamilies = Symbology.values.where((family) => family != Symbology.hanXin).toSet();
    final legacy = MobileSettings(formats: SymbologySelection(enabled: oldFamilies));
    final restored = MobileSettings.decode(legacy.encode(), deviceCpus: 4);
    expect(restored.formats.enabled, oldFamilies);
    expect(MobileSettings().formats.enabled, contains(Symbology.hanXin));
  });

  testWidgets('camera deadline and linked-component draft are used only after Done', (tester) async {
    const store = MobileSettingsStore();
    final malformed = jsonDecode(MobileSettings().encode()) as Map<String, dynamic>;
    malformed['dataBarReadLinkedComponent'] = 'false';
    SharedPreferences.setMockInitialValues({
      'de.firehead.barry.flutter.mobile.settings.v1': jsonEncode(malformed),
    });
    final rig = _Rig();
    await tester.pumpWidget(BarryMobileApp(createSession: () => rig.session));
    await tester.pumpAndSettle();

    final settings = find.byTooltip('Settings');
    final slider = find.descendant(
      of: find.byType(CameraDeadlineSlider), matching: find.byType(Slider),
    );
    final linked = find.widgetWithText(CheckboxListTile, 'Read linked component');
    bool? readsLinked() => tester.widget<CheckboxListTile>(linked).value;
    Future<void> tapVisible(Finder control) async {
      await tester.ensureVisible(control);
      await tester.pumpAndSettle();
      await tester.tap(control);
      await tester.pumpAndSettle();
    }
    Future<void> setDeadline() async {
      await tester.tap(settings);
      await tester.pumpAndSettle();
      expect(find.text('Saved scanner settings could not be read. Using defaults.'), findsOneWidget);
      expect(find.text('Camera deadline: 200 ms'), findsOneWidget);
      await tester.ensureVisible(slider);
      await tester.tapAt(tester.getCenter(slider));
      await tester.pumpAndSettle();
      expect(find.text('Camera deadline: 550 ms'), findsOneWidget);
      expect(find.text('Maximum regions: 32'), findsOneWidget);
      expect(find.text('Participants: Automatic'), findsOneWidget);
      expect(readsLinked(), isTrue);
      await tapVisible(linked);
      expect(readsLinked(), isFalse);
    }

    await setDeadline();
    await tester.pageBack();
    await tester.pumpAndSettle();
    await rig.emit(tester, []);
    expect(rig.call.options.budgetMs, 200);
    expect(rig.call.options.symbologies!.dataBarReadLinkedComponent, isTrue);

    await setDeadline();
    await tester.tap(find.text('Done'));
    await tester.pumpAndSettle();
    await rig.emit(tester, []);
    expect(rig.call.options.budgetMs, 550);
    expect(rig.call.options.maxRegions, 32);
    expect((await store.load(4)).budgetMs, 550);
    expect(rig.call.options.symbologies!.dataBarReadLinkedComponent, isFalse);
    expect((await store.load(4)).formats.dataBarReadLinkedComponent, isFalse);
    await tester.tap(settings);
    await tester.pumpAndSettle();
    expect(readsLinked(), isFalse);
    await tapVisible(find.text('Reset defaults'));
    expect(readsLinked(), isTrue);
    await tester.pageBack();
    await tester.pumpAndSettle();
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    await rig.session.released;
  });

  test('production Barry owner scans EAN-13 and binary DotCode through test-only ingress', () async {
    late _FakeCamera camera;
    final session = MobileSession(
      openCamera: (callbacks) async => camera = _FakeCamera(callbacks),
      haptic: () async {},
    );
    try {
      session.setScannerVisible(true);
      session.setLifecycle(AppLifecycleState.resumed);
      await _waitFor(session, () => session.readerReady || session.recognitionError != null);
      expect(session.recognitionError, isNull);
      session.applySettings(session.settings.copyWith(
        formats: SymbologySelection(enabled: {Symbology.eanUpc}),
        budgetMs: 1000,
        haptics: false,
      ));
      camera.offer(read: _eanControl);
      await _waitFor(session, () => session.historyCount == 1 || session.recognitionError != null);
      expect(session.recognitionError, isNull);
      expect(session.history.single.barcode.text, '4006381333931');
      camera.offer(read: _eanControl);
      await _waitFor(session, () => session.history.single.frames == 2 || session.recognitionError != null);
      expect(session.recognitionError, isNull);
      expect(session.history.single.frames, 2);
      session.applySettings(session.settings.copyWith(
        formats: SymbologySelection(enabled: {Symbology.dotCode}),
      ));
      camera.offer(read: _dotCodeControl);
      await _waitFor(session, () => session.historyCount == 2 || session.recognitionError != null);
      expect(session.recognitionError, isNull);
      final binary = session.history.singleWhere((entry) => entry.barcode.symbology == Symbology.dotCode);
      expect(binary.barcode.text, isNull);
      expect(binary.barcode.payloadBytes, [0, 255, 65, 0]);
    } finally {
      session.dispose();
      await session.released;
    }
    expect(camera.closed, isTrue);
  });

  testWidgets('admission discards excess frames; duplicate poses count once on their exact held frame', (tester) async {
    final rig = _Rig();
    await rig.start(tester);
    final pixels = _frame();
    final captured = DateTime(2026, 2, 3, 4, 5);
    rig.camera.offer(read: () => pixels, turns: 3, captured: captured);
    rig.camera.offer(read: () => throw StateError('must not convert'));
    expect(rig.camera.conversions, 1);
    expect(rig.calls, hasLength(1));
    expect(rig.call.options.budgetMs, 200);
    expect(rig.call.options.maxRegions, 32);
    rig.call.reply.complete(_result([_code('duplicate'), _code('duplicate', left: 1)], stop: LocalizationStop.deadline));
    await tester.pump();
    expect(rig.session.historyCount, 1);
    expect(rig.session.history.single.frames, 1);
    expect(rig.session.history.single.firstSeen, captured);
    expect(rig.session.history.single.scan.stop, LocalizationStop.deadline);
    expect(rig.session.history.single.scan.execution, _execution);
    expect(rig.session.hold!.frame, same(pixels));
    expect(rig.session.hold!.quarterTurns, 3);
    expect(rig.session.hold!.barcodes, hasLength(2));
    expect(rig.haptics, 1);
    await tester.pump(const Duration(milliseconds: 250));
    expect(rig.session.hold, isNull);
    rig.camera.offer(captured: captured.add(const Duration(seconds: 1)));
    rig.call.reply.complete(_result([_code('duplicate')]));
    await tester.pump();
    expect(rig.session.history.single.frames, 2);
    expect(rig.session.history.single.firstSeen, captured);
    expect(rig.session.history.single.lastSeen, captured.add(const Duration(seconds: 1)));
    await rig.stop(tester);
  });

  testWidgets('batch suppression handles continuing, returning and empty keys', (tester) async {
    final rig = _Rig();
    await rig.start(tester);
    final a = _code('A'), b = _code('B'), c = _code('C'), d = _code('D');
    await rig.emit(tester, [a, b, c, d]);
    expect(rig.session.banner!.barcodes, [a, b, c]);
    expect(rig.session.banner!.remaining, 1);
    expect(rig.haptics, 1);
    await rig.emit(tester, [a, b, c, d], ms: 300);
    expect(rig.session.hold, isNull);
    await rig.emit(tester, [], ms: 700);
    await rig.emit(tester, [a, b, c, d]);
    expect(rig.haptics, 1);
    expect(rig.session.hold, isNotNull);
    await rig.emit(tester, [b], ms: 100);
    await rig.emit(tester, [a, b]);
    expect(rig.session.banner!.barcodes, [a]);
    expect(rig.haptics, 2);
    await rig.emit(tester, [a, b], ms: 2000);
    expect(rig.session.banner!.barcodes, [b]);
    expect(rig.haptics, 3);
    await tester.pump(const Duration(seconds: 2));
    expect(rig.session.banner, isNull);
    await rig.stop(tester);
  });

  testWidgets('clear and rotation exclude late results; empty formats avoid conversion', (tester) async {
    final rig = _Rig();
    await rig.start(tester);
    await rig.emit(tester, [_code('previous')]);
    rig.camera.offer();
    rig.session.clearHistory();
    rig.call.reply.complete(_result([_code('pre-clear')]));
    await tester.pump();
    expect(rig.session.history, isEmpty);
    expect(rig.session.hold, isNull);
    rig.camera.offer();
    rig.camera.callbacks.onOrientation();
    rig.call.reply.complete(_result([_code('old orientation')]));
    await tester.pump();
    expect(rig.session.history, isEmpty);
    final converted = rig.camera.conversions;
    rig.session.applySettings(rig.session.settings.copyWith(formats: SymbologySelection(enabled: {})));
    rig.camera.offer();
    expect(rig.camera.conversions, converted);
    expect(rig.session.camera, same(rig.camera));
    await rig.stop(tester);
  });

  testWidgets('participant changes drain old owner and retain options without history on restart', (tester) async {
    final rig = _Rig();
    await rig.start(tester);
    await rig.emit(tester, [_code('retained')]);
    rig.camera.offer();
    rig.session.applySettings(rig.session.settings.copyWith(participants: 2, budgetMs: 250, haptics: false));
    await tester.pump();
    expect(rig.readerEvents, ['open 0', 'close 0 requested']);
    rig.call.reply.complete(_result([_code('must not publish')]));
    await tester.pump();
    expect(rig.readerEvents, ['open 0', 'close 0 requested', 'closed 0', 'open 2']);
    expect(rig.session.historyCount, 1);
    rig.camera.offer();
    expect(rig.call.options.budgetMs, 250);
    rig.call.reply.complete(_result([]));
    await tester.pump();
    await rig.stop(tester);

    final restarted = _Rig();
    await restarted.start(tester);
    expect(restarted.readerEvents, ['open 2']);
    expect(restarted.session.settings.budgetMs, 250);
    expect(restarted.session.settings.haptics, isFalse);
    expect(restarted.session.history, isEmpty);
    await restarted.stop(tester);
  });

  testWidgets('superseded camera initialization is released, then the new camera takes over', (tester) async {
    final first = Completer<MobileCamera?>();
    final openings = <_FakeCamera>[];
    final rig = _Rig(openCamera: (callbacks) async {
      final camera = _FakeCamera(callbacks);
      openings.add(camera);
      return openings.length == 1 ? first.future : camera;
    });
    rig.session.setScannerVisible(true);
    rig.session.setLifecycle(AppLifecycleState.resumed);
    await tester.pump();
    expect(openings, hasLength(1));
    rig.session.setLifecycle(AppLifecycleState.paused);
    rig.session.setLifecycle(AppLifecycleState.resumed);
    await tester.pump();
    expect(openings, hasLength(1));
    first.complete(openings.first);
    await tester.pump();
    expect(openings.first.closed, isTrue);
    expect(openings, hasLength(2));
    expect(rig.session.camera, same(openings.last));
    openings.first.offer();
    expect(openings.first.conversions, 0);
    await rig.stop(tester);
    expect(openings.last.closed, isTrue);
  });

  testWidgets('torch capability and rejected buffers do not disable recognition', (tester) async {
    final rig = _Rig();
    await rig.start(tester);
    final toggling = rig.session.toggleTorch();
    expect(rig.session.torchOn, isFalse);
    expect(rig.session.torchBusy, isTrue);
    rig.camera.torch.completeError(const TorchFailure('No flash unit', unsupported: true));
    await tester.pump();
    await toggling;
    expect(rig.session.showTorch, isFalse);
    expect(rig.session.controlStatus, contains('No flash unit'));
    rig.camera.offer(read: () => throw const FormatException('short plane'));
    expect(rig.session.captureError, contains('short plane'));
    expect(rig.session.recognitionError, isNull);
    await rig.emit(tester, [_code('still scanning')]);
    expect(rig.session.captureError, isNull);
    expect(rig.session.historyCount, 1);
    await rig.stop(tester);
  });

  testWidgets('permission denial keeps navigation and requires an explicit Android retry', (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(320, 640);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    late _FakeCamera camera;
    var attempts = 0;
    final rig = _Rig(openCamera: (callbacks) async {
      attempts++;
      if (attempts == 1) throw CameraException('CameraAccessDenied', 'Denied');
      return camera = _FakeCamera(callbacks);
    });
    await tester.pumpWidget(BarryMobileApp(createSession: () => rig.session));
    await tester.pumpAndSettle();
    expect(find.text('Camera access denied'), findsOneWidget);
    expect(find.textContaining('system settings'), findsOneWidget);
    for (final size in [const Size(320, 640), const Size(640, 220)]) {
      tester.view.physicalSize = size;
      await tester.pumpAndSettle();
      final history = find.text('History · 0');
      final settings = find.byTooltip('Settings');
      final retry = find.text('Retry camera');
      expect(tester.getSize(find.widgetWithText(FilledButton, 'History · 0')).height, greaterThanOrEqualTo(48));
      expect(tester.getSize(settings).height, greaterThanOrEqualTo(48));
      await tester.ensureVisible(retry);
      await tester.pumpAndSettle();
      expect(retry.hitTestable(), findsOneWidget);
      await tester.tap(history);
      await tester.pumpAndSettle();
      expect(find.text('No detections yet'), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tester.tap(settings);
      await tester.pumpAndSettle();
      final recognition = find.text('Camera deadline: 200 ms');
      await tester.ensureVisible(recognition);
      await tester.pumpAndSettle();
      expect(recognition.hitTestable(), findsOneWidget);
      await tester.tap(find.text('Done'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }
    expect(attempts, 1);
    await tester.ensureVisible(find.text('Retry camera'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Retry camera'));
    await tester.pumpAndSettle();
    expect(attempts, 2);
    expect(find.text('Scanning · Point at a barcode'), findsOneWidget);
    await tester.tapAt(const Offset(320, 105));
    await tester.pump();
    final focus = camera.focus;
    expect(focus, isNotNull);
    camera.offer();
    rig.call.reply.complete(_result([_code('hold')]));
    await tester.pump();
    expect(rig.session.hold, isNotNull);
    await tester.tapAt(const Offset(200, 105));
    await tester.pump();
    expect(camera.focus, focus);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    await rig.session.released;
  });

  testWidgets('phone clear confirmation rejects a late scan and cancel preserves counts', (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(420, 800);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    final rig = _Rig();
    await tester.pumpWidget(BarryMobileApp(createSession: () => rig.session));
    await tester.pumpAndSettle();
    await rig.emit(tester, [_code('stored')]);
    await tester.pumpAndSettle();
    rig.camera.offer();
    await tester.tap(find.text('History · 1'));
    await tester.pumpAndSettle();
    expect(rig.camera.closed, isTrue);
    await tester.tap(find.byTooltip('Clear history'));
    await tester.pumpAndSettle();
    expect(find.text('Clear history?'), findsOneWidget);
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(find.text('stored'), findsOneWidget);
    await tester.tap(find.byTooltip('Clear history'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Clear'));
    await tester.pumpAndSettle();
    rig.call.reply.complete(_result([_code('stale')]));
    await tester.pumpAndSettle();
    expect(find.textContaining('No detections'), findsOneWidget);
    expect(find.text('stale'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    await rig.session.released;
  });

  testWidgets('tablet details keep binary identity separate and disable Copy Text only for null', (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1024, 780);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    final copied = <String>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') copied.add((call.arguments as Map)['text'] as String);
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));
    final rig = _Rig();
    await tester.pumpWidget(BarryMobileApp(createSession: () => rig.session));
    await tester.pumpAndSettle();
    await rig.emit(tester, [_binary([0, 255, 65, 0]), _binary([0, 254, 65, 0]), _code('')]);
    await tester.pumpAndSettle();
    await tester.tap(find.text('History · 3'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Binary: 00ff4100'));
    await tester.pumpAndSettle();
    final copyText = find.widgetWithText(TextButton, 'Copy Text');
    expect(tester.widget<TextButton>(copyText).onPressed, isNull);
    expect(find.text('Scanner-supplied bytes (4)'), findsOneWidget);
    expect(find.text('00ff4100'), findsOneWidget);
    await tester.tap(find.text('Copy Hex (scanner bytes)'));
    await tester.pumpAndSettle();
    final empty = find.widgetWithText(ListTile, '(Empty text)');
    await tester.tap(empty);
    await tester.pumpAndSettle();
    expect(tester.widget<TextButton>(copyText).onPressed, isNotNull);
    await tester.tap(copyText);
    await tester.pumpAndSettle();
    expect(copied, ['00ff4100', '']);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    await rig.session.released;
  });
}
