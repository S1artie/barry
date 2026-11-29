// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';
import 'dart:ui_web' as ui_web;

import 'backend.dart';
import 'model.dart';
import 'web_asset.g.dart';
import 'web_result.dart';

@JS('document.baseURI')
external String get _documentBase;

extension type _Entry(JSObject _) implements JSObject {
  external int get optionsContractVersion;
  external int get workerProtocolVersion;
  external JSPromise<_Worker> createWorkerScanner(_ExecutionOptions options);
  external String? classifyBarryError(JSAny? error);
}

extension type _Worker(JSObject _) implements JSObject {
  external JSPromise<JSAny?> close();
}

extension type _WorkerClient(JSObject _) implements JSObject {
  external double flutterInvocationNow();
  external JSPromise<WebResult> submitFlutterRequest(
    _Worker owner,
    double entry,
    String operation,
    JSUint8Array bytes,
    int width,
    int height,
    int stride,
    JSObject optionsOrRegions, [
    _Options? decodeOptions,
  ]);
}

extension type _ExecutionOptions._(JSObject _) implements JSObject {
  external factory _ExecutionOptions({
    required String execution,
    required int maxParticipants,
  });
}

extension type _Options._(JSObject _) implements JSObject {
  external factory _Options({required int budgetMs});
  external set symbologies(_Selection value);
  external set maxRegions(int value);
}

extension type _Selection._(JSObject _) implements JSObject {
  external factory _Selection({required JSArray<JSString> enabled});
  external set eanUpc(_EanUpc value);
  external set itf(_Itf value);
  external set qr(_Subtypes value);
  external set pdf417(_Subtypes value);
  external set dataBar(_DataBar value);
}

extension type _EanUpc._(JSObject _) implements JSObject {
  external factory _EanUpc({required String supplement});
  external set subtypes(JSArray<JSString> value);
}

extension type _Itf._(JSObject _) implements JSObject {
  external factory _Itf({required int minLength});
  external set maxLength(int value);
  external set subtypes(JSArray<JSString> value);
}

extension type _DataBar._(JSObject _) implements JSObject {
  external factory _DataBar({required bool readLinkedComponent});
  external set subtypes(JSArray<JSString> value);
}

extension type _Subtypes._(JSObject _) implements JSObject {
  external factory _Subtypes({required JSArray<JSString> subtypes});
}

extension type _Quad._(JSObject _) implements JSObject {
  external factory _Quad({required JSArray<JSNumber> corners});
}

const _familyNames = [
  'CODE_128',
  'CODE_39',
  'CODE_93',
  'QR_CODE',
  'DATA_MATRIX',
  'PDF417',
  'AZTEC',
  'MAXICODE',
  'GS1_DATABAR',
  'DOTCODE',
  'EAN_UPC',
  'ITF',
  'HAN_XIN',
];
const _retailNames = ['EAN_13', 'EAN_8', 'UPC_A', 'UPC_E'];
const _supplements = [
  'IGNORE',
  'READ_IF_FOUND',
  'REQUIRE_2',
  'REQUIRE_5',
  'REQUIRE_2_OR_5',
];
const _itfNames = ['STANDARD', 'IATA_2_OF_5', 'ITF_14'];
const _qrNames = ['MODEL_1', 'MODEL_2', 'MICRO_QR'];
const _pdfNames = ['STANDARD', 'MICROPDF417'];
const _dataBarNames = [
  'OMNIDIRECTIONAL',
  'TRUNCATED',
  'STACKED',
  'STACKED_OMNIDIRECTIONAL',
  'LIMITED',
  'EXPANDED',
  'EXPANDED_STACKED',
];

JSArray<JSString> _names(Set<Enum> values, List<String> names) =>
    [for (final value in values) names[value.index].toJS].toJS;

_Selection? _selection(SymbologySelection? value) {
  if (value == null) return null;
  _Subtypes? subtypes(Set<Enum>? set, List<String> names) =>
      set == null ? null : _Subtypes(subtypes: _names(set, names));
  final ean = value.eanUpc;
  final itf = value.itf;
  // The worker distinguishes absent keys from keys set to null. Avoid emitting
  // any optional property unless its corresponding Dart value is present.
  final result = _Selection(enabled: _names(value.enabled, _familyNames));
  if (ean != null) {
    final nested = _EanUpc(supplement: _supplements[ean.supplement.index]);
    if (ean.subtypes case final set?) {
      nested.subtypes = _names(set, _retailNames);
    }
    result.eanUpc = nested;
  }
  if (itf != null) {
    final nested = _Itf(minLength: itf.minLength);
    if (itf.maxLength case final maximum?) nested.maxLength = maximum;
    if (itf.subtypes case final set?) nested.subtypes = _names(set, _itfNames);
    result.itf = nested;
  }
  if (subtypes(value.qrSubtypes, _qrNames) case final nested?) {
    result.qr = nested;
  }
  if (subtypes(value.pdf417Subtypes, _pdfNames) case final nested?) {
    result.pdf417 = nested;
  }
  final dataBar = _DataBar(
    readLinkedComponent: value.dataBarReadLinkedComponent,
  );
  if (value.dataBarSubtypes case final set?) {
    dataBar.subtypes = _names(set, _dataBarNames);
  }
  result.dataBar = dataBar;
  return result;
}

Future<(_Entry, _WorkerClient)>? _modules;

Future<(_Entry, _WorkerClient)> _load() async {
  final key = ui_web.assetManager.getAssetUrl('packages/barry/$barryWebEntry');
  final entryUrl = Uri.parse(_documentBase).resolve(key);
  final (entry, client) = await (
    importModule(entryUrl.toString().toJS).toDart,
    importModule(entryUrl.resolve('worker-client.mjs').toString().toJS).toDart,
  ).wait;
  return (_Entry(entry), _WorkerClient(client));
}

Future<ScannerBackend> openBackend({
  required int maxParticipants,
  required bool threadedWeb,
}) async {
  final (entry, client) = await (_modules ??= _load());
  if (entry.optionsContractVersion != 6 || entry.workerProtocolVersion != 13) {
    throw const BarryException(
      BarryErrorCode.initializationFailed,
      'Incompatible Barry browser options or worker version',
    );
  }
  final owner = await _awaitJs(
    entry.createWorkerScanner(
      _ExecutionOptions(
        execution: threadedWeb ? 'threads' : 'serial',
        maxParticipants: maxParticipants,
      ),
    ),
    entry,
    BarryErrorCode.initializationFailed,
  );
  return _WebBackend(owner, entry, client);
}

extension type _Promise(JSObject _) implements JSObject {
  external void then(JSFunction success, JSFunction failure);
}

Future<T> _awaitJs<T extends JSAny?>(
  JSPromise<T> promise,
  _Entry entry,
  BarryErrorCode otherwise,
) {
  final done = Completer<T>();
  _Promise(promise).then(
    ((JSAny? value) {
      done.complete(value as T);
    }).toJS,
    ((JSAny? error) {
      final code = entry.classifyBarryError(error);
      done.completeError(
        BarryException(switch (code) {
          'INVALID_ARGUMENT' => BarryErrorCode.invalidArgument,
          'QUEUE_FULL' => BarryErrorCode.queueFull,
          'CLOSED' => BarryErrorCode.closed,
          'INITIALIZATION_FAILED' => BarryErrorCode.initializationFailed,
          'OWNER_FAILED' => BarryErrorCode.ownerFailed,
          _ => otherwise,
        }, '${error as Object?}'),
      );
    }).toJS,
  );
  return done.future;
}

final class _WebBackend implements ScannerBackend {
  const _WebBackend(this._owner, this._entry, this._client);
  final _Worker _owner;
  final _Entry _entry;
  final _WorkerClient _client;

  @override
  double now() => _client.flutterInvocationNow();

  @override
  Future<ScanResult> submit(
    Operation operation,
    GrayFrame frame,
    ScanControls controls,
    List<RegionInput>? regions,
    double entry,
  ) async {
    final opts = _Options(budgetMs: controls.budgetMs);
    if (controls is ScanOptions) opts.maxRegions = controls.maxRegions;
    if (_selection(controls.symbologies) case final selection?) {
      opts.symbologies = selection;
    }
    // JS worker admission snapshots synchronously. For Dart2Wasm convert
    // only the view, not the surrounding backing buffer or final-row padding.
    final bytes = Uint8List.sublistView(
      frame.bytes,
      0,
      frame.requiredBytes,
    ).toJS;
    final args = regions == null
        ? opts
        : [
            for (final region in regions)
              _Quad(
                corners: [for (final value in region.corners) value.toJS].toJS,
              ),
          ].toJS;
    final request = regions == null
        ? _client.submitFlutterRequest(
            _owner,
            entry,
            operation.name,
            bytes,
            frame.width,
            frame.height,
            frame.stride,
            args,
          )
        : _client.submitFlutterRequest(
            _owner,
            entry,
            operation.name,
            bytes,
            frame.width,
            frame.height,
            frame.stride,
            args,
            opts,
          );
    final result = await _awaitJs(request, _entry, BarryErrorCode.ownerFailed);
    double elapsed() => now() - entry;
    return operation == Operation.findRegionsGray
        ? readWebLocalization(result, controls.budgetMs, elapsed)
        : readWebDecoding(result, controls.budgetMs, elapsed);
  }

  @override
  Future<void> close() async {
    await _awaitJs(_owner.close(), _entry, BarryErrorCode.ownerFailed);
  }
}
