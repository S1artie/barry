// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:typed_data';

import 'package:barry/barry.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'process_abi.dart' if (dart.library.js_interop) 'process_abi_web.dart';

const _retailText = '4006381333931';
const _dart2wasm = bool.fromEnvironment('dart.tool.dart2wasm');
final _retail = SymbologySelection(enabled: {Symbology.eanUpc});
final _dotcode = SymbologySelection(enabled: {Symbology.dotCode});

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(MaterialApp(home: Scaffold(body: Center(child: FutureBuilder<String>(
    future: _observedSmoke(),
    builder: (_, snapshot) => Text(snapshot.data ?? 'Running Barry smoke'),
  )))));
}

Future<String> _observedSmoke() async {
  final arguments = Uri.base.queryParameters;
  final threads = arguments['threads'] == '1';
  final expectInitFailure = arguments['failure'] == '1';
  List<String>? dataBarLinkage;
  try {
    if (expectInitFailure) {
      await _reject(BarryScanner.open(threadedWeb: threads), BarryErrorCode.initializationFailed);
    } else {
      dataBarLinkage = await _smoke(threads);
    }
    final loadedAssets = loadedAndroidAssets();
    final facts = jsonEncode({'abi': processAbi(), 'dart2wasm': _dart2wasm,
      'threads': threads, 'initializationFailure': expectInitFailure,
      if (loadedAssets != null) 'loadedAssets': loadedAssets,
      if (dataBarLinkage != null) ...{'ean': _retailText, 'dotcode': '00ff4100', 'dataBarLinkage': dataBarLinkage}});
    emitResult('BARRY_FLUTTER_PASS $facts');
    return 'PASS: $facts';
  } catch (error, stack) {
    emitResult('BARRY_FLUTTER_FAIL $error\n$stack');
    return 'FAIL: $error';
  }
}

Future<List<String>> _smoke(bool threads) async {
  final fixtureManifest = jsonDecode(await rootBundle.loadString('fixtures/index.json')) as Map<String, dynamic>;
  final (retail, retailBody) = await _frame(fixtureManifest, 'ean');
  final (dots, dotsBody) = await _frame(fixtureManifest, 'dotcode');
  if (processAbi() != 'web') {
    await _reject(BarryScanner.open(maxParticipants: 0xffffffff), BarryErrorCode.initializationFailed);
  }
  final scanner = await BarryScanner.open(threadedWeb: threads);
  late Uint8List retained;
  late List<String> dataBarLinkage;
  try {
    _expectRetail(await scanner.scanGray(retail));
    final locations = await scanner.findRegionsGray(retail, options: ScanOptions(symbologies: _retail));
    _check(locations.complete && locations.regions.isNotEmpty && locations.regions.every((r) => r is! Barcode), 'localization geometry');
    final supplied = await scanner.decodeRegionsGray(retail, locations.regions, options: DecodeOptions(symbologies: _retail));
    _expectRetail(supplied);
    _check(supplied.localizationMs == 0, 'supplied localization time');
    _check(supplied.elapsedMs.isFinite && supplied.execution.participantLimit >= 1, 'time and execution');
    if (processAbi() == 'web' && !threads) _check(supplied.execution.participantLimit == 1, 'serial worker');

    final binary = _one(await scanner.scanGray(dots, options: ScanOptions(symbologies: _dotcode)), Symbology.dotCode);
    final info = binary.dotcodeInfo!;
    retained = info.payloadBytes;
    _expectBinary(binary);
    final decodedDots = await scanner.decodeRegionsGray(dots, [dotsBody], options: DecodeOptions(symbologies: _dotcode));
    _expectBinary(_one(decodedDots, Symbology.dotCode));
    _check(!identical(retained, decodedDots.barcodes.single.payloadBytes) && decodedDots.localizationMs == 0, 'owned binary result');
    _check(_rejectsMutation(() => retained[1] = 0), 'immutable owned payload');

    final empty = await scanner.scanGray(retail, options: ScanOptions(symbologies: SymbologySelection(enabled: {})));
    _check(empty.complete && empty.barcodes.isEmpty && empty.execution.participantsUsed == 0, 'explicit empty family selection');
    final noRetail = SymbologySelection(enabled: {Symbology.eanUpc}, eanUpc: EanUpcOptions(subtypes: {}));
    final noSubtypes = await scanner.scanGray(retail, options: ScanOptions(symbologies: noRetail));
    _check(noSubtypes.complete && noSubtypes.barcodes.isEmpty, 'explicit empty subtype selection');
    final partial = await scanner.scanGray(retail, options: ScanOptions(budgetMs: 1, symbologies: _retail));
    _check(!partial.complete && partial.stopReason == LocalizationStop.deadline, 'one original finite deadline');
    _expectRetail(await scanner.scanGray(retail, options: ScanOptions(symbologies: _retail)));
    await _reject(scanner.scanGray(retail, options: ScanOptions(symbologies: SymbologySelection(
      enabled: {}, itf: ItfOptions(minLength: 9, maxLength: 8)))), BarryErrorCode.invalidArgument);
    dataBarLinkage = await _project(scanner, fixtureManifest);

    final first = scanner.scanGray(retail, options: ScanOptions(symbologies: _retail));
    final second = scanner.decodeRegionsGray(retail, [retailBody], options: DecodeOptions(symbologies: _retail));
    retail.bytes.fillRange(0, retail.bytes.length, 255);
    await _reject(scanner.scanGray(retail), BarryErrorCode.queueFull);
    final closing = scanner.close();
    _check(identical(closing, scanner.close()), 'idempotent close');
    await _reject(scanner.scanGray(retail), BarryErrorCode.closed);
    _expectRetail(await first);
    _expectRetail(await second);
    await closing;
  } finally {
    await scanner.close();
  }
  _check(_hex(retained) == '00ff4100', 'exact retained binary bytes after growth and close');
  return dataBarLinkage;
}

Future<List<String>> _project(BarryScanner scanner, Map<String, dynamic> manifest) async {
  final (micro, microBody) = await _frame(manifest, 'micropdf417');
  final pdf = _one(await scanner.decodeRegionsGray(micro, [microBody], options: DecodeOptions(symbologies:
      SymbologySelection(enabled: {Symbology.pdf417}, pdf417Subtypes: {Pdf417Subtype.microPdf417}))), Symbology.pdf417);
  _check(pdf.text == 'BARRY-417' && pdf.pdf417Info?.variant == Pdf417Variant.micro &&
      pdf.pdf417Info?.subtype == Pdf417Subtype.microPdf417 && pdf.pdf417Info!.errorCorrectionLevel == null &&
      pdf.pdf417Info!.rows == 8 && pdf.pdf417Info!.columns == 2, 'MicroPDF417 projected subtype');
  final (qrFrame, qrBody) = await _frame(manifest, 'qr');
  final qr = _one(await scanner.decodeRegionsGray(qrFrame, [qrBody], options: DecodeOptions(symbologies:
      SymbologySelection(enabled: {Symbology.qrCode}))), Symbology.qrCode);
  _check(qr.text == '12345' && qr.payloadBytes == null && qr.qrInfo?.subtype == QrSubtype.model2 &&
      qr.qrInfo?.mask == 2 && qr.qrInfo?.errorCorrection == QrErrorCorrection.m, 'QR text and subtype');
  for (final (name, text) in [('qr-empty', ''), ('qr-nul', '\x00A\x00')]) {
    final (frame, region) = await _frame(manifest, name);
    final record = _one(await scanner.decodeRegionsGray(frame, [region], options: DecodeOptions(
      symbologies: SymbologySelection(enabled: {Symbology.qrCode}))), Symbology.qrCode);
    _check(record.text == text && record.payloadBytes == null, 'counted QR text: $name');
  }
  final (data, body) = await _frame(manifest, 'databar');
  Future<Barcode> readDataBar(SymbologySelection formats) async =>
      _one(await scanner.decodeRegionsGray(data, [body], options: DecodeOptions(symbologies: formats)), Symbology.gs1DataBar);
  const dataBar = {Symbology.gs1DataBar};
  const limited = {DataBarSubtype.limited};
  final defaultRead = await readDataBar(SymbologySelection(enabled: dataBar, dataBarSubtypes: limited));
  final primaryOnly = await readDataBar(SymbologySelection(enabled: dataBar, dataBarReadLinkedComponent: false));
  final enabledAgain = await readDataBar(SymbologySelection(enabled: dataBar, dataBarSubtypes: limited,
    dataBarReadLinkedComponent: true));
  final primary = primaryOnly.dataBarInfo!;
  for (final bar in [defaultRead, enabledAgain]) {
    final info = bar.dataBarInfo!;
    _check(bar.text == '0113112345678906' && bar.payloadBytes == null && info.layout == DataBarLayout.limited &&
        info.linkage == DataBarLinkage.ccA && info.primaryLength == 16 && info.secondaryOffset == 16 &&
        info.extraPackets.length == 1 && info.extraPackets.single.identifier == DataBarPacketIdentifier.e1 &&
        _hex(info.extraPackets.single.bytes) == '32313132', 'DataBar packet is not merged into ordinary text');
    _check(primaryOnly.text == bar.text && primaryOnly.payloadBytes == null && primary.layout == info.layout &&
        primary.dataRows == info.dataRows && primary.primaryLength == info.primaryLength &&
        primary.linkage == DataBarLinkage.linkedUnread && primary.secondaryOffset == null &&
        primary.extraPackets.isEmpty, 'primary-only DataBar clears the offset and packets, not the primary evidence');
  }
  return [defaultRead.dataBarInfo!.linkage.name, primary.linkage.name, enabledAgain.dataBarInfo!.linkage.name];
}

Future<(GrayFrame, RegionInput)> _frame(Map<String, dynamic> manifest, String name) async {
  final row = manifest[name] as Map<String, dynamic>;
  final width = row['width'] as int, height = row['height'] as int;
  final raw = await rootBundle.load('fixtures/$name.gray');
  final pixels = Uint8List.sublistView(raw);
  final stride = width + 5;
  final view = Uint8List.sublistView(Uint8List(17 + (height - 1) * stride + width), 17);
  for (var y = 0; y < height; y++) {
    view.setRange(y * stride, y * stride + width, pixels, y * width);
  }
  final quad = RegionInput((row['corners'] as List<dynamic>).map((p) => (p as num).toDouble()));
  return (GrayFrame(view, width: width, height: height, stride: stride), quad);
}

Barcode _one(DecodingResult result, Symbology symbology) {
  _check(result.complete && result.barcodes.length == 1, 'exactly one complete $symbology read, got ${result.barcodes.length} (${result.stopReason})');
  final barcode = result.barcodes.single;
  _check(barcode.symbology == symbology && barcode.corners.length == 8, 'family and geometry of $symbology');
  return barcode;
}

void _expectRetail(DecodingResult result) {
  final barcode = _one(result, Symbology.eanUpc);
  _check(barcode.eanUpcInfo?.subtype == EanUpcSubtype.ean13 && barcode.text == _retailText &&
      barcode.payloadBytes == null, 'exact EAN-upc subtype and text');
}

void _expectBinary(Barcode barcode) {
  final info = barcode.dotcodeInfo!;
  _check(barcode.text == null && !info.hasText && _hex(info.payloadBytes) == '00ff4100' &&
      info.eciControls.length == 1 && info.eciControls.single.offset == 0 &&
      info.eciControls.single.assignment == 899 && info.mask == 3, 'exact DotCode bytes, text absence and ECI');
}

String _hex(Iterable<int> bytes) => bytes.map((byte) => byte.toRadixString(16).padLeft(2, '0')).join();

Future<void> _reject(Future<Object?> future, BarryErrorCode code) async {
  try {
    await future;
  } on BarryException catch (error) {
    _check(error.code == code, 'expected $code, got $error');
    return;
  }
  throw StateError('Expected $code');
}

bool _rejectsMutation(void Function() change) {
  try {
    change();
    return false;
  } on UnsupportedError {
    return true;
  }
}

void _check(bool condition, String label) {
  if (!condition) throw StateError(label);
}
