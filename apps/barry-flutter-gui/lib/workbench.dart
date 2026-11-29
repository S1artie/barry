// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:collection';
import 'dart:typed_data';

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:file_selector/file_selector.dart';
import 'package:flutter/foundation.dart' show ChangeNotifier, visibleForTesting;

import 'capture.dart';
import 'still.dart';

enum WorkbenchSource { none, image, live, freezing, frozen }

enum WorkbenchMode { scanner, history }

enum WorkbenchOperation {
  detect('Detect'),
  findRegions('Find Regions'),
  decodeRegions('Decode found regions');

  const WorkbenchOperation(this.label);
  final String label;
}

/// Null uses the source default. Zero explicitly selects Unlimited.
typedef ScanLimits = ({int? budgetMs, int maxRegions});
const defaultScanLimits = (budgetMs: null, maxRegions: 32);

typedef CameraOpener = Future<CameraFeed> Function(
  String? deviceId, {
  required void Function(GrayFrame Function() read) onFrame,
  required void Function(Object) onError,
});

typedef AnalysisReply = ({DecodingResult? decoded, LocalizationResult? localized});

/// A submission captures immutable options and the exact owned pixels.
class AnalysisRequest {
  const AnalysisRequest._({
    required this.operation,
    required this.frame,
    required this.cameraFrame,
    required this.formats,
    required this.budgetMs,
    required this.maxRegions,
    required this.suppliedRegions,
  });

  final WorkbenchOperation operation;
  final GrayFrame frame;
  final int? cameraFrame;
  final SymbologySelection formats;
  final int budgetMs;
  final int? maxRegions;
  final List<Region> suppliedRegions;
}

class AnalyzedFrame {
  const AnalyzedFrame._(this.operation, this.frame, this.reply, this.cameraFrame);

  final WorkbenchOperation operation;
  final GrayFrame frame;
  final AnalysisReply reply;
  final int? cameraFrame;

  List<Region> get regions => reply.localized?.regions ?? reply.decoded!.barcodes;

  String get status {
    final decoded = reply.decoded;
    if (decoded != null) {
      return resultStatus(
        stop: decoded.stopReason,
        elapsedMs: decoded.elapsedMs,
        execution: decoded.execution,
        localizationMs: operation == WorkbenchOperation.detect
            ? decoded.localizationMs
            : null,
      );
    }
    final localized = reply.localized!;
    return resultStatus(
      stop: localized.stopReason,
      elapsedMs: localized.elapsedMs,
      execution: localized.execution,
    );
  }
}

typedef WorkbenchHistoryEntry = ({Barcode barcode, int analyses});
typedef WorkbenchInspectionResult = ({
  String status,
  List<Barcode>? barcodes,
  List<Region> regions,
  int? cameraFrame,
});

/// The renderer observes this state; it never receives data directly from a
/// pending file, camera initialization, or scanner call.
class Workbench extends ChangeNotifier {
  Workbench({
    this._normalize = normalizeStill,
    this._enumerate = cameraDevices,
    this._connect = openCamera,
    @visibleForTesting Future<AnalysisReply> Function(AnalysisRequest)? analyze,
  }) : _analyzeForTest = analyze;

  final Future<GrayFrame> Function(Uint8List, int) _normalize;
  final Future<List<CameraDevice>> Function() _enumerate;
  final CameraOpener _connect;
  final Future<AnalysisReply> Function(AnalysisRequest)? _analyzeForTest;

  WorkbenchMode _mode = WorkbenchMode.scanner;
  ({WorkbenchOperation? continuous, AnalysisRequest? still})? _suspended;
  bool get _inScanner => !_closed && _mode == WorkbenchMode.scanner;

  WorkbenchSource _source = WorkbenchSource.none;
  GrayFrame? _sourceFrame;
  List<XFile> _files = const [];
  int _fileIndex = 0;
  int _pickerGeneration = 0;
  int _fileGeneration = 0;
  bool _loadingImage = false;
  String? _fileError;

  List<CameraDevice> _devices = const [];
  String? _cameraId;
  CameraFeed? _feed;
  int _cameraGeneration = 0;
  int _enumerationGeneration = 0;
  bool _openingCamera = false;
  bool _refreshingCameras = false;
  String? _cameraError;
  String? _cameraListError;
  Future<void> _cameraTask = Future<void>.value();

  SymbologySelection _formats = defaultFormats();
  int _liveBudgetMs = CameraDeadlineSlider.defaultMs;
  int _stillBudgetMs = CameraDeadlineSlider.maxMs;
  int _detectMaxRegions = 32;
  ScanLimits _findLimits = defaultScanLimits;
  int? _decodeBudgetMs;
  BarryScanner? _scanner;
  WorkbenchOperation? _continuous;
  AnalysisRequest? _pending;
  Future<void>? _analysisTask;
  int _analysisGeneration = 0;
  int? _runningGeneration;
  AnalysisRequest? _runningRequest;
  int _cameraFrameNumber = 0;
  String? _analysisError;
  AnalyzedFrame? _analyzed;
  ({GrayFrame frame, LocalizationResult result})? _localization;

  bool _keepHistory = true;
  int _historyGeneration = 0;
  final _historyIndex = <String, int>{};
  final _history = <WorkbenchHistoryEntry>[];
  late final List<WorkbenchHistoryEntry> history = UnmodifiableListView(_history);

  bool get keepHistory => _keepHistory;

  void setKeepHistory(bool enabled) {
    if (_closed || enabled == _keepHistory) return;
    _keepHistory = enabled;
    ++_historyGeneration;
    _emit();
  }

  void clearHistory() {
    if (_closed) return;
    _resetHistory();
    _emit();
  }

  void _resetHistory() {
    ++_historyGeneration;
    _historyIndex.clear();
    _history.clear();
  }

  void _recordHistory(List<Barcode> barcodes) {
    // Multiple poses in one reply are distinct on the current frame, but not
    // distinct sightings in history.
    final seen = barcodes.length > 1 ? <String>{} : null;
    for (final barcode in barcodes) {
      final key = barcodeIdentity(barcode);
      if (seen != null && !seen.add(key)) continue;
      final index = _historyIndex.putIfAbsent(key, () => _history.length);
      if (index == _history.length) {
        _history.add((barcode: barcode, analyses: 1));
      } else {
        _history[index] = (barcode: barcode, analyses: _history[index].analyses + 1);
      }
    }
  }

  bool _closed = false;
  Future<void>? _closing;

  WorkbenchMode get mode => _mode;

  /// Retire pending publications immediately. A submitted call drains while
  /// History is open; only the previously selected operation may resume.
  void showHistory() {
    if (!_inScanner) return;
    final running = _activeRequest;
    _suspended = (
      continuous: _continuous,
      still: _pending ?? (running?.cameraFrame == null ? running : null),
    );
    _mode = WorkbenchMode.history;
    ++_pickerGeneration;
    _retireAnalysis();
    if (cameraSelected) unawaited(_replaceCamera(open: false));
    _emit();
  }

  void showScanner() {
    if (_closed || _mode != WorkbenchMode.history) return;
    final suspended = _suspended!;
    _suspended = null;
    _mode = WorkbenchMode.scanner;
    _continuous = suspended.continuous;
    _pending = suspended.still;
    if (_source == WorkbenchSource.live || _source == WorkbenchSource.freezing) {
      unawaited(_replaceCamera(open: true));
    }
    if (!_pumpPending()) _emit();
  }

  WorkbenchInspectionResult? get inspectionResult {
    final analysis = _analyzed;
    if (_mode != WorkbenchMode.history || analysis == null) return null;
    return (
      status: analysis.status,
      barcodes: analysis.reply.decoded?.barcodes,
      regions: analysis.regions,
      cameraFrame: analysis.cameraFrame,
    );
  }

  WorkbenchSource get source => _source;
  GrayFrame? get sourceFrame => _inScanner ? _sourceFrame : null;
  int get fileCount => _files.length;
  int get fileIndex => _fileIndex;
  String? get fileName => _files.isEmpty ? null : _files[_fileIndex].name;
  bool get loadingImage => _loadingImage;
  String? get fileError => _fileError;

  List<CameraDevice> get devices => _devices;
  String? get cameraId => _cameraId;
  CameraFeed? get feed => _inScanner ? _feed : null;
  bool get openingCamera => _openingCamera;
  bool get refreshingCameras => _refreshingCameras;
  bool get cameraSelected => switch (_source) {
    WorkbenchSource.live || WorkbenchSource.freezing || WorkbenchSource.frozen => true,
    _ => false,
  };
  String? get cameraError => _cameraError;
  String? get cameraListError => _cameraListError;

  SymbologySelection get formats => _formats;
  int get liveBudgetMs => _liveBudgetMs;
  int get stillBudgetMs => _stillBudgetMs;
  int get detectMaxRegions => _detectMaxRegions;
  ScanLimits get findLimits => _findLimits;
  int? get decodeBudgetMs => _decodeBudgetMs;
  bool get hasFormats => _formats.enabled.any((family) => switch (family) {
    Symbology.eanUpc => _formats.eanUpc?.subtypes?.isNotEmpty ?? true,
    Symbology.itf => _formats.itf?.subtypes?.isNotEmpty ?? true,
    Symbology.qrCode => _formats.qrSubtypes?.isNotEmpty ?? true,
    Symbology.pdf417 => _formats.pdf417Subtypes?.isNotEmpty ?? true,
    Symbology.gs1DataBar => _formats.dataBarSubtypes?.isNotEmpty ?? true,
    _ => true,
  });
  bool get canAnalyze => _inScanner && hasFormats &&
      (_sourceFrame != null || (_source == WorkbenchSource.live && _feed != null));
  bool get canDecode => _inScanner && hasFormats && _localization != null &&
      identical(_localization!.frame, _sourceFrame) &&
      _localization!.result.regions.isNotEmpty;
  bool get canCancel => _inScanner && (_continuous != null || _pending != null ||
      _runningGeneration == _analysisGeneration);
  AnalysisRequest? get _activeRequest =>
      _runningGeneration == _analysisGeneration ? _runningRequest : null;
  WorkbenchOperation? get runningOperation => _activeRequest?.operation;
  int? get runningCameraFrame => _activeRequest?.cameraFrame;
  WorkbenchOperation? get waitingOperation => _pending?.operation ?? _continuous;
  String? get analysisError => _analysisError;
  AnalyzedFrame? get analyzed => _inScanner ? _analyzed : null;

  void _emit() {
    if (!_closed) notifyListeners();
  }

  /// A dismissed picker does not affect the source or its running operation.
  Future<void> openImages(Future<List<XFile>> Function() pick) async {
    if (!_inScanner) return;
    final generation = ++_pickerGeneration;
    final List<XFile> picked;
    try {
      picked = await pick();
    } catch (error) {
      if (_inScanner && generation == _pickerGeneration) {
        _fileError = 'Could not open the image picker: $error';
        _emit();
      }
      return;
    }
    if (!_inScanner || generation != _pickerGeneration || picked.isEmpty) return;
    if (cameraSelected) unawaited(_replaceCamera(open: false));
    _files = List.unmodifiable(picked);
    await _loadImage(0);
  }

  Future<void> moveImage(int offset) async {
    final index = _fileIndex + offset;
    if (!_inScanner || index < 0 || index >= _files.length || offset == 0) return;
    ++_pickerGeneration;
    await _loadImage(index);
  }

  Future<void> _loadImage(int index) async {
    final generation = ++_fileGeneration;
    final file = _files[index];
    _fileIndex = index;
    _source = WorkbenchSource.image;
    _sourceFrame = null;
    _fileError = null;
    _loadingImage = true;
    _invalidateAnalysis();
    _emit();
    try {
      final bytes = await file.readAsBytes();
      if (_closed || generation != _fileGeneration) return;
      final frame = await _normalize(bytes, generation);
      if (_closed || generation != _fileGeneration) return;
      _sourceFrame = frame;
    } catch (error) {
      if (_closed || generation != _fileGeneration) return;
      _fileError = 'Could not read ${file.name}: $error';
    }
    _loadingImage = false;
    _emit();
  }

  Future<void> refreshCameras() async {
    if (_closed) return;
    final generation = ++_enumerationGeneration;
    _refreshingCameras = true;
    _cameraListError = null;
    _emit();
    try {
      final devices = await _enumerate();
      if (_closed || generation != _enumerationGeneration) return;
      _devices = List.unmodifiable(devices);
      if (!cameraSelected && !_devices.any((device) => device.id == _cameraId)) {
        _cameraId = null;
      }
    } catch (error) {
      if (_closed || generation != _enumerationGeneration) return;
      _cameraListError = 'Could not list cameras: $error';
    }
    _refreshingCameras = false;
    _emit();
  }

  void selectCamera(String? deviceId) {
    if (!_inScanner || _cameraId == deviceId) return;
    _cameraId = deviceId;
    if (cameraSelected) {
      unawaited(stopCamera());
    } else {
      _emit();
    }
  }

  Future<void> startCamera() {
    if (!_inScanner || cameraSelected) return Future<void>.value();
    ++_pickerGeneration;
    ++_fileGeneration;
    _files = const [];
    _fileIndex = 0;
    _loadingImage = false;
    _source = WorkbenchSource.live;
    _cameraFrameNumber = 0;
    _sourceFrame = null;
    _cameraError = null;
    _invalidateAnalysis();
    if (hasFormats) _continuous = WorkbenchOperation.detect;
    final task = _replaceCamera(open: true);
    _emit();
    return task;
  }

  Future<void> stopCamera() {
    if (!_inScanner || !cameraSelected) return _cameraTask;
    ++_pickerGeneration;
    _endCameraSource();
    final task = _replaceCamera(open: false);
    _emit();
    return task;
  }

  void _endCameraSource() {
    _source = WorkbenchSource.none;
    _sourceFrame = null;
    _invalidateAnalysis();
  }

  /// Detach and invalidate synchronously, then release serially, even when a
  /// previous connection has not finished asking for permission yet.
  Future<void> _replaceCamera({required bool open}) {
    final generation = ++_cameraGeneration;
    final previous = _feed;
    final deviceId = _cameraId;
    _feed = null;
    _openingCamera = open;
    return _cameraTask = _cameraTask.then((_) async {
      try {
        if (previous != null) await previous.close();
        if (!open || !_ownsCamera(generation)) return;
        final feed = await _connect(
          deviceId,
          onFrame: (read) => _offerFrame(generation, read),
          onError: (error) => _cameraFailed(generation, error),
        );
        if (!_ownsCamera(generation)) {
          await feed.close();
          return;
        }
        _feed = feed;
        _openingCamera = false;
        _emit();
        // In browsers the device labels are typically unlocked by permission.
        unawaited(refreshCameras());
      } catch (error) {
        if (!_ownsCamera(generation)) return;
        if (open) {
          _cameraFailed(generation, error);
        } else {
          _cameraError = 'Could not release the camera: $error';
          _emit();
        }
      }
    });
  }

  bool _ownsCamera(int generation) => _inScanner && generation == _cameraGeneration;

  void _cameraFailed(int generation, Object error) {
    if (!_ownsCamera(generation)) return;
    _cameraError = 'Camera unavailable: $error';
    _endCameraSource();
    unawaited(_replaceCamera(open: false));
    _emit();
  }

  void freeze() {
    if (!_inScanner || _source != WorkbenchSource.live || _feed == null) return;
    _invalidateAnalysis();
    _source = WorkbenchSource.freezing;
    _emit();
  }

  void resume() {
    if (!_inScanner || (_source != WorkbenchSource.frozen &&
        _source != WorkbenchSource.freezing)) {
      return;
    }
    _invalidateAnalysis();
    _source = WorkbenchSource.live;
    _sourceFrame = null;
    if (_feed == null && !_openingCamera) unawaited(_replaceCamera(open: true));
    _emit();
  }

  void _offerFrame(int generation, GrayFrame Function() read) {
    if (!_ownsCamera(generation) || _feed == null || _analysisTask != null) return;
    final freezing = _source == WorkbenchSource.freezing;
    final operation = _source == WorkbenchSource.live ? _continuous : null;
    if (!freezing && operation == null) return;
    try {
      // The adapter's plane/canvas is borrowed only in this callback. Reject
      // busy offers above, and convert to an owned GrayFrame synchronously.
      final frame = read();
      if (freezing) {
        _sourceFrame = frame;
        _source = WorkbenchSource.frozen;
        _emit();
      } else {
        _submit(_request(operation!, frame, cameraFrame: ++_cameraFrameNumber));
      }
    } catch (error) {
      _cameraFailed(generation, error);
    }
  }

  void configure({
    required SymbologySelection formats,
    required int liveBudgetMs,
    required int stillBudgetMs,
    required int detectMaxRegions,
    required ScanLimits findLimits,
    required int? decodeBudgetMs,
  }) {
    if (!_inScanner || (identical(_formats, formats) && _liveBudgetMs == liveBudgetMs &&
        _stillBudgetMs == stillBudgetMs && _detectMaxRegions == detectMaxRegions &&
        _findLimits == findLimits && _decodeBudgetMs == decodeBudgetMs)) {
      return;
    }
    _formats = formats;
    _liveBudgetMs = liveBudgetMs;
    _stillBudgetMs = stillBudgetMs;
    _detectMaxRegions = detectMaxRegions;
    _findLimits = findLimits;
    _decodeBudgetMs = decodeBudgetMs;
    _invalidateAnalysis();
    _emit();
  }

  void detect() => _startOperation(WorkbenchOperation.detect);
  void findRegions() => _startOperation(WorkbenchOperation.findRegions);
  void decodeFoundRegions() => _startOperation(WorkbenchOperation.decodeRegions);

  void _startOperation(WorkbenchOperation operation) {
    final supplied = operation == WorkbenchOperation.decodeRegions;
    if (!(supplied ? canDecode : canAnalyze)) return;
    _invalidateAnalysis(keepLocalization: supplied);
    if (_source == WorkbenchSource.live) {
      _continuous = operation;
    } else {
      _pending = _request(operation, _sourceFrame!);
    }
    if (!_pumpPending()) _emit();
  }

  AnalysisRequest _request(WorkbenchOperation operation, GrayFrame frame, {int? cameraFrame}) {
    final limits = switch (operation) {
      WorkbenchOperation.detect => (budgetMs: null, maxRegions: _detectMaxRegions),
      WorkbenchOperation.findRegions => _findLimits,
      WorkbenchOperation.decodeRegions => (
        budgetMs: _decodeBudgetMs,
        maxRegions: null, // DecodeOptions uses the supplied list, not a cap.
      ),
    };
    return AnalysisRequest._(
      operation: operation,
      frame: frame,
      cameraFrame: cameraFrame,
      formats: _formats,
      budgetMs: limits.budgetMs ?? (cameraFrame == null ? _stillBudgetMs : _liveBudgetMs),
      maxRegions: limits.maxRegions,
      suppliedRegions: operation == WorkbenchOperation.decodeRegions
          ? _localization!.result.regions
          : const [],
    );
  }

  /// Barry does not abort a submitted call. This drops publication authority
  /// immediately, without waiting on Unlimited or disconnecting the camera.
  void cancel() {
    if (!_inScanner) return;
    _invalidateAnalysis();
    _emit();
  }

  void _retireAnalysis() {
    ++_analysisGeneration;
    _continuous = null;
    _pending = null;
  }

  void _invalidateAnalysis({bool keepLocalization = false}) {
    _retireAnalysis();
    _analysisError = null;
    _analyzed = null;
    if (!keepLocalization) _localization = null;
  }

  bool _pumpPending() {
    final pending = _pending;
    if (!_inScanner || pending == null || _analysisTask != null) return false;
    _pending = null;
    _submit(pending);
    return true;
  }

  void _submit(AnalysisRequest request) {
    final generation = _analysisGeneration;
    _runningGeneration = generation;
    _runningRequest = request;
    final historyGeneration = _keepHistory ? _historyGeneration : null;
    _analysisTask = Future<void>.microtask(() => _run(request, generation, historyGeneration));
    _emit();
  }

  bool _ownsAnalysis(int generation) => _inScanner && generation == _analysisGeneration;

  Future<void> _run(AnalysisRequest request, int generation, int? historyGeneration) async {
    try {
      if (!_ownsAnalysis(generation)) return;
      final analyze = _analyzeForTest;
      final reply = analyze == null
          ? await _runBarry(request, generation)
          : await analyze(request);
      if (reply == null || !_ownsAnalysis(generation)) return;
      _analyzed = AnalyzedFrame._(request.operation, request.frame, reply, request.cameraFrame);
      final decoded = reply.decoded;
      if (decoded != null && historyGeneration == _historyGeneration) {
        _recordHistory(decoded.barcodes);
      }
      final localized = reply.localized;
      if (localized != null && identical(_sourceFrame, request.frame)) {
        _localization = (frame: request.frame, result: localized);
      }
    } catch (error) {
      if (!_ownsAnalysis(generation)) return;
      _continuous = null;
      _analysisError = '${request.operation.label} failed: $error';
    } finally {
      _runningGeneration = null;
      _runningRequest = null;
      _analysisTask = null;
      if (!_pumpPending()) _emit();
    }
  }

  Future<AnalysisReply?> _runBarry(AnalysisRequest request, int generation) async {
    // One owner for the page. For a deadline, choose a nonzero budget; zero
    // explicitly asks Barry not to stop on time. The adapter supplies Gray8
    // with its own pixel dimensions and row pitch, not preview coordinates.
    final scanner = _scanner ??= await BarryScanner.open();
    if (!_ownsAnalysis(generation)) return null;
    try {
      if (request.operation == WorkbenchOperation.decodeRegions) {
        final decoded = await scanner.decodeRegionsGray(
          request.frame,
          request.suppliedRegions,
          options: DecodeOptions(
            budgetMs: request.budgetMs,
            symbologies: request.formats,
          ),
        );
        return (decoded: decoded, localized: null);
      }
      final options = ScanOptions(
        budgetMs: request.budgetMs,
        maxRegions: request.maxRegions!,
        symbologies: request.formats,
      );
      if (request.operation == WorkbenchOperation.findRegions) {
        final localized = await scanner.findRegionsGray(request.frame, options: options);
        return (decoded: null, localized: localized);
      }
      final decoded = await scanner.scanGray(request.frame, options: options);
      return (decoded: decoded, localized: null);
    } on BarryException catch (error) {
      if (error.code == BarryErrorCode.ownerFailed || error.code == BarryErrorCode.closed) {
        _scanner = null;
        await scanner.close();
      }
      rethrow;
    }
  }

  /// No callback may publish after close, even when an initializer or scan
  /// resolves while the page is going away. Drain asynchronously.
  Future<void> close() {
    final closing = _closing;
    if (closing != null) return closing;
    _closed = true;
    ++_pickerGeneration;
    ++_fileGeneration;
    ++_enumerationGeneration;
    _suspended = null;
    _invalidateAnalysis();
    _resetHistory();
    _source = WorkbenchSource.none;
    _sourceFrame = null;
    _files = const [];
    _fileIndex = 0;
    _loadingImage = false;
    return _closing = Future.wait<void>([
      _replaceCamera(open: false),
      _closeScanner(),
    ]).then((_) {});
  }

  Future<void> _closeScanner() async {
    await _analysisTask;
    await _scanner?.close();
    _scanner = null;
  }

  @override
  void dispose() {
    unawaited(close());
    super.dispose();
  }
}
