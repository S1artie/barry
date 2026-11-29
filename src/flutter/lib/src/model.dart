// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';

/// Stable recovery categories shared by the native and browser owners.
enum BarryErrorCode { invalidArgument, queueFull, closed, initializationFailed, ownerFailed }

final class BarryException implements Exception {
  const BarryException(this.code, this.message);

  final BarryErrorCode code;
  final String message;

  @override
  String toString() => 'BarryException(${code.name}): $message';
}

Never invalidArgument(String message) => throw BarryException(BarryErrorCode.invalidArgument, message);

/// Checked borrowed grayscale bytes in row-major order; no image codec is used.
final class GrayFrame {
  GrayFrame(this.bytes, {required this.width, required this.height, required this.stride}) {
    if (width < 1 || height < 1 || width > 65535 || height > 65535 || width * height > 100000000 ||
        stride < width || stride > 0xffffffff) {
      invalidArgument('Invalid grayscale dimensions or row stride');
    }
    // The last row need not include padding. Test before multiplying a large pitch.
    final limit = bytes.length < 0xffffffff ? bytes.length : 0xffffffff;
    if (limit < width || (height > 1 && stride > (limit - width) ~/ (height - 1))) {
      invalidArgument('Grayscale view is shorter than the required pixel window');
    }
  }

  final Uint8List bytes;
  final int width;
  final int height;
  final int stride;
  int get requiredBytes => (height - 1) * stride + width;
}

enum Symbology { code128, code39, code93, qrCode, dataMatrix, pdf417, aztec, maxicode, gs1DataBar, dotCode, eanUpc, itf }
enum EanUpcSubtype { ean13, ean8, upcA, upcE }
enum SupplementPolicy { ignore, readIfFound, require2, require5, require2Or5 }
enum ItfSubtype { standard, iata2Of5, itf14 }
enum QrSubtype { model1, model2, microQr }
enum Pdf417Subtype { standard, microPdf417 }
enum Pdf417Variant { full, compact, micro }
enum DataBarSubtype { omnidirectional, truncated, stacked, stackedOmnidirectional, limited, expanded, expandedStacked }
enum DataBarLayout { omnidirectionalOrTruncated, stacked, stackedOmnidirectional, limited, expanded, expandedStacked, stackedUnspecified }
enum DataBarLinkage { standalone, linkedUnread, ccA, ccB }
enum DataBarPacketIdentifier { e1, e2 }
enum QrErrorCorrection { l, m, q, h, detectionOnly }
enum Pdf417EciControl { charset, generalPurpose, userDefined }
enum LocalizationStop { complete, deadline, regionLimit, workLimit }

final class EanUpcOptions {
  EanUpcOptions({Set<EanUpcSubtype>? subtypes, this.supplement = SupplementPolicy.ignore})
      : subtypes = _freeze(subtypes);
  final Set<EanUpcSubtype>? subtypes;
  final SupplementPolicy supplement;
}

final class ItfOptions {
  ItfOptions({Set<ItfSubtype>? subtypes, this.minLength = 0, this.maxLength}) : subtypes = _freeze(subtypes);
  final Set<ItfSubtype>? subtypes;
  final int minLength;
  final int? maxLength;
}

Set<T>? _freeze<T>(Set<T>? items) => items == null ? null : Set<T>.unmodifiable(items);

/// Null subtype sets admit every physical subtype; empty sets admit none.
final class SymbologySelection {
  SymbologySelection({required Set<Symbology> enabled, this.eanUpc, this.itf,
      Set<QrSubtype>? qrSubtypes, Set<Pdf417Subtype>? pdf417Subtypes,
      Set<DataBarSubtype>? dataBarSubtypes, this.dataBarReadLinkedComponent = true})
      : enabled = Set<Symbology>.unmodifiable(enabled),
        qrSubtypes = _freeze(qrSubtypes), pdf417Subtypes = _freeze(pdf417Subtypes), dataBarSubtypes = _freeze(dataBarSubtypes);
  final Set<Symbology> enabled;
  final EanUpcOptions? eanUpc;
  final ItfOptions? itf;
  final Set<QrSubtype>? qrSubtypes;
  final Set<Pdf417Subtype>? pdf417Subtypes;
  final Set<DataBarSubtype>? dataBarSubtypes;

  /// Whether decode operations read the linked component after the DataBar primary.
  final bool dataBarReadLinkedComponent;
}

/// Zero is Unlimited; an omitted selection enables all families and subtypes.
sealed class ScanControls {
  const ScanControls({this.budgetMs = 0, this.symbologies});
  final int budgetMs;
  final SymbologySelection? symbologies;
}

final class DecodeOptions extends ScanControls {
  const DecodeOptions({super.budgetMs, super.symbologies});
}

final class ScanOptions extends ScanControls {
  const ScanOptions({super.budgetMs, super.symbologies, this.maxRegions = 32});
  final int maxRegions;
}
/// A convex unclipped perimeter; either winding is accepted for decoding.
sealed class RegionInput {
  factory RegionInput(Iterable<double> corners) {
    final result = _Input(List<double>.unmodifiable(corners));
    validateCorners(result.corners);
    return result;
  }
  const RegionInput._(this.corners);
  final List<double> corners;
}

final class _Input extends RegionInput {
  const _Input(List<double> corners) : super._(corners);
}

void validateCorners(List<double> p) {
  if (p.length != 8 || p.any((value) => !value.isFinite)) {
    invalidArgument('A region requires four finite perimeter pairs');
  }
  double firstCross = 0;
  double doubleArea = 0;
  for (var i = 0; i < 8; i += 2) {
    final j = (i + 2) % 8;
    final k = (i + 4) % 8;
    final cross = (p[j] - p[i]) * (p[k + 1] - p[j + 1]) - (p[j + 1] - p[i + 1]) * (p[k] - p[j]);
    if (!cross.isFinite || cross == 0 || (i != 0 && cross.isNegative != firstCross.isNegative)) {
      invalidArgument('A region must be a strictly convex perimeter');
    }
    if (i == 0) firstCross = cross;
    doubleArea += (p[i] - p[0]) * (p[j + 1] - p[1]) - (p[i + 1] - p[1]) * (p[j] - p[0]);
  }
  if (!doubleArea.isFinite || doubleArea.abs() <= 2e-9) invalidArgument('A region must have area above 1e-9 pixel²');
}

/// Unclipped corners and clipped bounds with exclusive right and bottom edges.
final class Region extends RegionInput {
  Region({required Iterable<double> corners, required this.left, required this.top,
      required this.right, required this.bottom}) : super._(List<double>.unmodifiable(corners));
  final int left, top, right, bottom;
}

final class ExecutionInfo {
  const ExecutionInfo({required this.availableCpus, required this.participantLimit,
      required this.poolHelpers, required this.participantsUsed, required this.peakParticipants});
  final int availableCpus, participantLimit, poolHelpers, participantsUsed, peakParticipants;
}

sealed class BarcodeDetails {
  const BarcodeDetails();
}

/// Formats with exact scanner bytes, which may not have a strict text projection.
sealed class BinaryDetails extends BarcodeDetails {
  BinaryDetails({required List<int> payloadBytes, required this.hasText}) : payloadBytes = _bytes(payloadBytes);
  final Uint8List payloadBytes;
  final bool hasText;
}

Uint8List _bytes(List<int> bytes) => Uint8List.fromList(bytes).asUnmodifiableView();

final class QrInfo extends BarcodeDetails {
  const QrInfo({required this.subtype, required this.version, required this.errorCorrection,
      required this.mask, required this.correctedCodewords, required this.fnc1, required this.applicationIndicator,
      required this.sequenceIndex, required this.sequenceCount, required this.sequenceParity});
  final QrSubtype subtype;
  final int version, mask, correctedCodewords, fnc1, applicationIndicator, sequenceIndex, sequenceCount, sequenceParity;
  final QrErrorCorrection errorCorrection;
}

final class DataMatrixInfo extends BinaryDetails {
  DataMatrixInfo({required super.payloadBytes, required super.hasText, required this.rows, required this.columns,
      required this.eci, required this.gs1, required this.correctedCodewords, required this.macroKind,
      required this.sequenceIndex, required this.sequenceCount, required this.sequenceFileId,
      required this.readerProgramming, required this.fnc1Position, required this.applicationIndicator});
  final int rows, columns, eci, correctedCodewords, macroKind, sequenceIndex, sequenceCount, sequenceFileId, fnc1Position, applicationIndicator;
  final bool gs1, readerProgramming;
}

/// Encounter-order ECI change at an exact payload byte offset.
base class EciTransition {
  const EciTransition({required this.offset, required this.assignment});
  final int offset, assignment;
}

final class Pdf417Eci extends EciTransition {
  const Pdf417Eci({required super.offset, required super.assignment, required this.control});
  final Pdf417EciControl control;
}

final class Pdf417MacroInfo {
  Pdf417MacroInfo({required this.segmentIndex, required this.fileId, required this.lastSegment,
      required Iterable<int> optionalFields}) : optionalFields = List<int>.unmodifiable(optionalFields);
  final int segmentIndex;
  final String fileId;
  final bool lastSegment;
  final List<int> optionalFields;
}

final class Pdf417Info extends BinaryDetails {
  Pdf417Info({required super.payloadBytes, required super.hasText, required this.variant, required this.subtype,
      required this.rows, required this.columns, required this.errorCorrectionLevel, required this.errorCorrectionCodewords,
      required this.correctedCodewords, required this.eci, required Iterable<Pdf417Eci> eciControls,
      required this.readerInitialization, required this.macroInfo}) : eciControls = List<Pdf417Eci>.unmodifiable(eciControls);
  final Pdf417Variant variant;
  final Pdf417Subtype subtype;
  final int rows, columns, errorCorrectionCodewords, correctedCodewords;
  final int? errorCorrectionLevel, eci;
  final List<Pdf417Eci> eciControls;
  final bool readerInitialization;
  final Pdf417MacroInfo? macroInfo;
}

final class AztecInfo extends BinaryDetails {
  AztecInfo({required super.payloadBytes, required super.hasText, required this.compact, required this.layers,
      required this.dataCodewords, required this.correctedCodewords, required this.modeCorrectedCodewords,
      required Iterable<EciTransition> eciControls, required this.gs1, required this.readerInitialization,
      required this.sequenceIndex, required this.sequenceCount, required List<int> sequenceIdBytes})
      : eciControls = List<EciTransition>.unmodifiable(eciControls), sequenceIdBytes = _bytes(sequenceIdBytes);
  final bool compact, gs1, readerInitialization;
  final int layers, dataCodewords, correctedCodewords, modeCorrectedCodewords, sequenceIndex, sequenceCount;
  final List<EciTransition> eciControls;
  final Uint8List sequenceIdBytes;
}

final class MaxiCodeInfo extends BinaryDetails {
  MaxiCodeInfo({required super.payloadBytes, required super.hasText, required this.mode,
      required this.postalCode, required this.countryCode, required this.serviceClass,
      required this.primaryCorrectedCodewords, required this.secondaryCorrectedCodewords,
      required Iterable<EciTransition> eciControls, required this.sequenceIndex, required this.sequenceCount})
      : eciControls = List<EciTransition>.unmodifiable(eciControls);
  final int mode, primaryCorrectedCodewords, secondaryCorrectedCodewords, sequenceIndex, sequenceCount;
  final String? postalCode, countryCode, serviceClass;
  final List<EciTransition> eciControls;
}

final class DataBarPacket {
  DataBarPacket({required this.identifier, required List<int> bytes}) : bytes = _bytes(bytes);
  final DataBarPacketIdentifier identifier;
  final Uint8List bytes;
}

final class DataBarInfo extends BarcodeDetails {
  DataBarInfo({required this.layout, required this.dataRows, required this.linkage, required this.primaryLength,
      required this.secondaryOffset, required Iterable<DataBarPacket> extraPackets})
      : extraPackets = List<DataBarPacket>.unmodifiable(extraPackets);
  final DataBarLayout layout;
  final int dataRows, primaryLength;
  final DataBarLinkage linkage;
  final int? secondaryOffset;
  final List<DataBarPacket> extraPackets;
}

final class DotCodeInfo extends BinaryDetails {
  DotCodeInfo({required super.payloadBytes, required super.hasText, required this.rows, required this.columns,
      required this.mask, required this.correctedCodewords, required this.gs1, required this.readerProgramming,
      required this.macroFormat, required Iterable<EciTransition> eciControls, required this.sequenceIndex,
      required this.sequenceCount}) : eciControls = List<EciTransition>.unmodifiable(eciControls);
  final int rows, columns, mask, correctedCodewords;
  final bool gs1, readerProgramming;
  final String? macroFormat;
  final List<EciTransition> eciControls;
  final int? sequenceIndex, sequenceCount;
}

final class EanUpcInfo extends BarcodeDetails {
  const EanUpcInfo({required this.subtype, required this.supplement});
  final EanUpcSubtype subtype;
  final String? supplement;
}

final class ItfInfo extends BarcodeDetails {
  const ItfInfo({required this.subtype});
  final ItfSubtype subtype;
}

final class Barcode extends Region {
  Barcode({required super.corners, required super.left, required super.top, required super.right, required super.bottom,
      required this.symbology, required this.text, required this.votes, required this.scanlines, required this.fitError,
      required this.details});
  final Symbology symbology;
  /// Null for unavailable strict text, distinct from the available empty string.
  final String? text;
  final int votes, scanlines;
  final double fitError;
  final BarcodeDetails? details;

  Uint8List? get payloadBytes => switch (details) { BinaryDetails value => value.payloadBytes, _ => null };
  QrInfo? get qrInfo => _detail<QrInfo>();
  DataMatrixInfo? get dataMatrixInfo => _detail<DataMatrixInfo>();
  Pdf417Info? get pdf417Info => _detail<Pdf417Info>();
  AztecInfo? get aztecInfo => _detail<AztecInfo>();
  MaxiCodeInfo? get maxicodeInfo => _detail<MaxiCodeInfo>();
  DataBarInfo? get dataBarInfo => _detail<DataBarInfo>();
  DotCodeInfo? get dotcodeInfo => _detail<DotCodeInfo>();
  EanUpcInfo? get eanUpcInfo => _detail<EanUpcInfo>();
  ItfInfo? get itfInfo => _detail<ItfInfo>();
  T? _detail<T extends BarcodeDetails>() {
    final value = details;
    return value is T ? value : null;
  }
}

sealed class ScanResult {
  const ScanResult({required this.stopReason, required this.elapsedMs, required this.execution});
  final LocalizationStop stopReason;
  final double elapsedMs;
  final ExecutionInfo execution;
  bool get complete => stopReason == LocalizationStop.complete;
}

final class DecodingResult extends ScanResult {
  DecodingResult({required Iterable<Barcode> barcodes, required LocalizationStop stopReason,
      required double elapsedMs, required double localizationMs, required ExecutionInfo execution})
      : this._(List<Barcode>.unmodifiable(barcodes), localizationMs,
          stopReason: stopReason, elapsedMs: elapsedMs, execution: execution);
  const DecodingResult._(this.barcodes, this.localizationMs,
      {required super.stopReason, required super.elapsedMs, required super.execution});
  final List<Barcode> barcodes;
  final double localizationMs;
}

final class LocalizationResult extends ScanResult {
  LocalizationResult({required Iterable<Region> regions, required LocalizationStop stopReason,
      required double elapsedMs, required ExecutionInfo execution})
      : this._(List<Region>.unmodifiable(regions),
          stopReason: stopReason, elapsedMs: elapsedMs, execution: execution);
  const LocalizationResult._(this.regions,
      {required super.stopReason, required super.elapsedMs, required super.execution});
  final List<Region> regions;
}

LocalizationStop finalStop(LocalizationStop stop, double elapsedMs, int budgetMs) =>
    budgetMs != 0 && elapsedMs >= budgetMs ? LocalizationStop.deadline : stop;

DecodingResult finishDecoding(Iterable<Barcode> records, LocalizationStop stop, double localizationMs,
    ExecutionInfo execution, int budgetMs, double Function() elapsedSinceEntry) {
  final snapshot = List<Barcode>.unmodifiable(records);
  final elapsed = elapsedSinceEntry();
  return DecodingResult._(snapshot, localizationMs,
      stopReason: finalStop(stop, elapsed, budgetMs), elapsedMs: elapsed, execution: execution);
}

LocalizationResult finishLocalization(Iterable<Region> records, LocalizationStop stop,
    ExecutionInfo execution, int budgetMs, double Function() elapsedSinceEntry) {
  final snapshot = List<Region>.unmodifiable(records);
  final elapsed = elapsedSinceEntry();
  return LocalizationResult._(snapshot,
      stopReason: finalStop(stop, elapsed, budgetMs), elapsedMs: elapsed, execution: execution);
}
