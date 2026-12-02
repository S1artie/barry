// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

/// Scan, localize, and decode barcodes from grayscale frames on native Flutter
/// and the web. Open a [BarryScanner], submit [GrayFrame]s, and close the
/// scanner when no further frames will be submitted.
library;

import 'dart:async';

import 'src/backend.dart';
import 'src/model.dart';
import 'src/native_backend.dart'
    if (dart.library.js_interop) 'src/web_backend.dart'
    as platform;

export 'src/model.dart'
    show
        AztecInfo,
        Barcode,
        BarcodeDetails,
        BarryErrorCode,
        BarryException,
        BinaryDetails,
        DataBarInfo,
        DataBarLayout,
        DataBarLinkage,
        DataBarPacket,
        DataBarPacketIdentifier,
        DataBarSubtype,
        DataMatrixInfo,
        DecodeOptions,
        DecodingResult,
        DotCodeInfo,
        EanUpcInfo,
        EanUpcOptions,
        EanUpcSubtype,
        EciTransition,
        ExecutionInfo,
        GrayFrame,
        HanXinInfo,
        ItfInfo,
        ItfOptions,
        ItfSubtype,
        LocalizationResult,
        LocalizationStop,
        MaxiCodeInfo,
        Pdf417Eci,
        Pdf417EciControl,
        Pdf417Info,
        Pdf417MacroInfo,
        Pdf417Subtype,
        Pdf417Variant,
        QrErrorCorrection,
        QrInfo,
        QrSubtype,
        Region,
        RegionInput,
        ScanOptions,
        SupplementPolicy,
        Symbology,
        SymbologySelection;

/// An asynchronous grayscale scanner. Reuse one owner and close it explicitly.
final class BarryScanner {
  BarryScanner._(this._backend);

  final ScannerBackend _backend;
  int _outstanding = 0;
  bool _submitting = false;
  bool _closingBackend = false;
  Completer<void>? _closing;
  Completer<void>? _idle;

  /// Opens a scanner without running recognition.
  ///
  /// [maxParticipants] includes the owner; zero selects the backend default.
  /// On web, [threadedWeb] opts into cross-origin-isolated worker execution.
  /// If that mode cannot start, opening fails rather than falling back.
  static Future<BarryScanner> open({
    int maxParticipants = 0,
    bool threadedWeb = false,
  }) async {
    if (maxParticipants < 0 || maxParticipants > 0xffffffff) {
      invalidArgument('Invalid caller-inclusive participant limit');
    }
    try {
      return BarryScanner._(
        await platform.openBackend(
          maxParticipants: maxParticipants,
          threadedWeb: threadedWeb,
        ),
      );
    } on BarryException {
      rethrow;
    } catch (error) {
      throw BarryException(BarryErrorCode.initializationFailed, '$error');
    }
  }

  /// Finds and decodes barcodes in [frame].
  ///
  /// Accepted calls snapshot the required pixel bytes at submission. One call
  /// can run while one waits; further submissions fail with
  /// [BarryErrorCode.queueFull]. Always inspect [DecodingResult.barcodes],
  /// including when the result is partial.
  Future<DecodingResult> scanGray(
    GrayFrame frame, {
    ScanOptions options = const ScanOptions(),
  }) => _run<DecodingResult>(Operation.scanGray, frame, options, null);

  /// Finds candidate geometry in [frame] without decoding payloads.
  Future<LocalizationResult> findRegionsGray(
    GrayFrame frame, {
    ScanOptions options = const ScanOptions(),
  }) =>
      _run<LocalizationResult>(Operation.findRegionsGray, frame, options, null);

  /// Tries to decode the supplied [regions] without first finding regions.
  ///
  /// Provide at most 128 convex quadrilaterals in [frame]'s pixel coordinates.
  Future<DecodingResult> decodeRegionsGray(
    GrayFrame frame,
    List<RegionInput> regions, {
    DecodeOptions options = const DecodeOptions(),
  }) => _run<DecodingResult>(
    Operation.decodeRegionsGray,
    frame,
    options,
    regions,
  );

  Future<T> _run<T extends ScanResult>(
    Operation operation,
    GrayFrame frame,
    ScanControls options,
    List<RegionInput>? regions,
  ) async {
    if (_closing != null) {
      throw const BarryException(
        BarryErrorCode.closed,
        'Scanner is closing or closed',
      );
    }
    final entry = _backend.now();
    if (_outstanding >= 2 || _submitting) {
      throw const BarryException(
        BarryErrorCode.queueFull,
        'Scanner allows one running and one pending request',
      );
    }
    _outstanding++;
    try {
      final Future<ScanResult> result;
      _submitting = true;
      try {
        _validateOptions(options);
        if (regions != null) {
          if (regions.length > 128) {
            invalidArgument('At most 128 supplied regions are supported');
          }
          for (final region in regions) {
            validateCorners(region.corners);
          }
        }
        result = _backend.submit(operation, frame, options, regions, entry);
      } finally {
        _submitting = false;
        _startClose();
      }
      return await result as T;
    } on BarryException catch (error) {
      if (error.code == BarryErrorCode.ownerFailed) close().ignore();
      rethrow;
    } catch (error) {
      close().ignore();
      throw BarryException(BarryErrorCode.ownerFailed, '$error');
    } finally {
      if (--_outstanding == 0) _idle?.complete();
    }
  }

  /// Rejects new submissions immediately and drains previously accepted calls.
  ///
  /// Repeated calls return the same future, which completes after resources
  /// have been released.
  Future<void> close() {
    final done = _closing ??= Completer<void>();
    _startClose();
    return done.future;
  }

  void _startClose() {
    final done = _closing;
    if (done == null || _submitting || _closingBackend) return;
    _closingBackend = true;
    if (_outstanding != 0) _idle = Completer<void>();
    done.complete(_drain());
  }

  Future<void> _drain() async {
    try {
      await _backend.close();
    } finally {
      await _idle?.future;
    }
  }
}

void _validateOptions(ScanControls options) {
  if (options.budgetMs < 0 || options.budgetMs > 9007199254740991) {
    invalidArgument(
      'Budget must be a safe nonnegative integer in milliseconds',
    );
  }
  if (options is ScanOptions &&
      (options.maxRegions < 1 || options.maxRegions > 128)) {
    invalidArgument('Region cap must be between 1 and 128');
  }
  final itf = options.symbologies?.itf;
  if (itf != null) {
    final max = itf.maxLength;
    if (itf.minLength < 0 ||
        itf.minLength > 0x7fffffff ||
        (max != null && (max < itf.minLength || max > 0x7fffffff))) {
      invalidArgument('Invalid inclusive ITF digit bounds');
    }
  }
}
