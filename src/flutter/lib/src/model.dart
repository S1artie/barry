// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';

/// Stable recovery categories shared by the native and browser owners.
enum BarryErrorCode {
  /// The input frame, geometry or options are invalid.
  invalidArgument,

  /// A request is already running and another is waiting; drop or defer work.
  queueFull,

  /// The scanner is closing or has closed.
  closed,

  /// The requested backend could not start.
  initializationFailed,

  /// The backend failed during operation; this scanner cannot be reused.
  ownerFailed,
}

/// A scanner failure with a stable [code] and a human-readable [message].
final class BarryException implements Exception {
  /// Creates a failure with its recovery category and diagnostic text.
  const BarryException(this.code, this.message);

  /// The category to use when deciding how to recover.
  final BarryErrorCode code;

  /// Diagnostic text, not a machine-readable identifier.
  final String message;

  @override
  String toString() => 'BarryException(${code.name}): $message';
}

Never invalidArgument(String message) =>
    throw BarryException(BarryErrorCode.invalidArgument, message);

/// Checked borrowed grayscale bytes in row-major order; no image codec is used.
final class GrayFrame {
  /// Wraps [bytes] without copying and validates the dimensions and stride.
  ///
  /// The last row need not include trailing padding. Accepted scanner calls
  /// take their own snapshot before yielding to the caller.
  GrayFrame(
    this.bytes, {
    required this.width,
    required this.height,
    required this.stride,
  }) {
    if (width < 1 ||
        height < 1 ||
        width > 65535 ||
        height > 65535 ||
        width * height > 100000000 ||
        stride < width ||
        stride > 0xffffffff) {
      invalidArgument('Invalid grayscale dimensions or row stride');
    }
    // The last row need not include padding. Test before multiplying a large pitch.
    final limit = bytes.length < 0xffffffff ? bytes.length : 0xffffffff;
    if (limit < width ||
        (height > 1 && stride > (limit - width) ~/ (height - 1))) {
      invalidArgument(
        'Grayscale view is shorter than the required pixel window',
      );
    }
  }

  /// Grayscale samples, with 0 for black and 255 for white.
  final Uint8List bytes;

  /// Number of active pixels in a row.
  final int width;

  /// Number of rows.
  final int height;

  /// Byte distance between the starts of consecutive rows.
  final int stride;

  /// Byte length through the last active pixel, excluding final-row padding.
  int get requiredBytes => (height - 1) * stride + width;
}

/// Barcode families supported by Barry. Use subtype options for finer filters.
enum Symbology {
  code128,
  code39,
  code93,
  qrCode,
  dataMatrix,
  pdf417,
  aztec,
  maxicode,
  gs1DataBar,
  dotCode,
  eanUpc,
  itf,
  hanXin,
}

/// Physical EAN and UPC formats, independent of any attached supplement.
enum EanUpcSubtype { ean13, ean8, upcA, upcE }

/// Which verified EAN/UPC add-on lengths to accept or require during decoding.
enum SupplementPolicy { ignore, readIfFound, require2, require5, require2Or5 }

/// Physical types in Barry's two-of-five family, including IATA and ITF-14.
enum ItfSubtype { standard, iata2Of5, itf14 }

/// Physical QR formats supported by Barry.
enum QrSubtype { model1, model2, microQr }

/// Selection categories for PDF417. Standard admits both Full and Compact.
enum Pdf417Subtype { standard, microPdf417 }

/// Physical PDF417 variant observed in a decoded result.
enum Pdf417Variant { full, compact, micro }

/// Selectable GS1 DataBar primary layouts, independent of linkage.
enum DataBarSubtype {
  omnidirectional,
  truncated,
  stacked,
  stackedOmnidirectional,
  limited,
  expanded,
  expandedStacked,
}

/// Observed GS1 DataBar primary layout; ambiguous layouts are not relabeled.
enum DataBarLayout {
  omnidirectionalOrTruncated,
  stacked,
  stackedOmnidirectional,
  limited,
  expanded,
  expandedStacked,
  stackedUnspecified,
}

/// Whether a DataBar primary is linked and which component, if any, was read.
enum DataBarLinkage { standalone, linkedUnread, ccA, ccB }

/// Identifier of a separate GS1 Composite transmission, `]e1` or `]e2`.
enum DataBarPacketIdentifier { e1, e2 }

/// QR error-correction class, or detection only for Micro QR M1.
enum QrErrorCorrection { l, m, q, h, detectionOnly }

/// Kind of an Extended Channel Interpretation control in PDF417.
enum Pdf417EciControl { charset, generalPurpose, userDefined }

/// Why a scanner call stopped. An early stop can still return finished records.
enum LocalizationStop {
  /// The configured work finished; this does not prove exhaustive coverage.
  complete,

  /// The call's time budget was reached.
  deadline,

  /// More distinct results were found than the requested region limit allows.
  regionLimit,

  /// The engine reached its bounded work limit.
  workLimit,
}

/// Per-call EAN/UPC subtype and supplement policy.
final class EanUpcOptions {
  /// Selects subtypes and the handling of attached two- or five-digit add-ons.
  EanUpcOptions({
    Set<EanUpcSubtype>? subtypes,
    this.supplement = SupplementPolicy.ignore,
  }) : subtypes = _freeze(subtypes);

  /// Allowed subtypes; `null` allows all and an empty set allows none.
  final Set<EanUpcSubtype>? subtypes;

  /// Add-on policy for decoding; it does not affect geometry-only calls.
  final SupplementPolicy supplement;
}

/// Per-call physical subtype and digit-count limits for ITF.
final class ItfOptions {
  /// Selects subtypes and inclusive digit limits for decode operations.
  ItfOptions({Set<ItfSubtype>? subtypes, this.minLength = 0, this.maxLength})
    : subtypes = _freeze(subtypes);

  /// Allowed subtypes; `null` allows all and an empty set allows none.
  final Set<ItfSubtype>? subtypes;

  /// Inclusive minimum digit count; zero imposes no extra lower bound.
  final int minLength;

  /// Inclusive maximum digit count, or `null` for no extra upper bound.
  final int? maxLength;
}

Set<T>? _freeze<T>(Set<T>? items) =>
    items == null ? null : Set<T>.unmodifiable(items);

/// Explicit families and optional physical subtype filters for a call.
///
/// Null subtype sets admit every physical subtype; empty sets admit none.
/// A subtype filter never enables a family absent from [enabled].
final class SymbologySelection {
  /// Copies the requested family and subtype sets into immutable selections.
  SymbologySelection({
    required Set<Symbology> enabled,
    this.eanUpc,
    this.itf,
    Set<QrSubtype>? qrSubtypes,
    Set<Pdf417Subtype>? pdf417Subtypes,
    Set<DataBarSubtype>? dataBarSubtypes,
    this.dataBarReadLinkedComponent = true,
  }) : enabled = Set<Symbology>.unmodifiable(enabled),
       qrSubtypes = _freeze(qrSubtypes),
       pdf417Subtypes = _freeze(pdf417Subtypes),
       dataBarSubtypes = _freeze(dataBarSubtypes);

  /// Families to search; an empty set searches none.
  final Set<Symbology> enabled;

  /// EAN/UPC filters, or `null` for all subtypes and no supplement reading.
  final EanUpcOptions? eanUpc;

  /// ITF filters, or `null` for all subtypes with no extra digit-count limit.
  final ItfOptions? itf;

  /// Allowed QR subtypes, or `null` for all QR subtypes.
  final Set<QrSubtype>? qrSubtypes;

  /// Allowed PDF417 subtypes, or `null` for all PDF417 subtypes.
  final Set<Pdf417Subtype>? pdf417Subtypes;

  /// Allowed DataBar subtypes, or `null` for all DataBar subtypes.
  final Set<DataBarSubtype>? dataBarSubtypes;

  /// Whether decode operations read the linked component after the DataBar primary.
  final bool dataBarReadLinkedComponent;
}

/// Zero is Unlimited; an omitted selection enables all families and subtypes.
sealed class ScanControls {
  const ScanControls({this.budgetMs = 0, this.symbologies});

  /// Whole-call budget in milliseconds; zero means unlimited time.
  final int budgetMs;

  /// Per-call format selection, or `null` to enable all families and subtypes.
  final SymbologySelection? symbologies;
}

/// Options for decoding at already known pixel coordinates.
final class DecodeOptions extends ScanControls {
  /// Creates supplied-region options with optional time and format limits.
  const DecodeOptions({super.budgetMs, super.symbologies});
}

/// Options for scanning or finding regions in a whole frame.
final class ScanOptions extends ScanControls {
  /// Creates whole-frame options; by default up to 32 records can be returned.
  const ScanOptions({super.budgetMs, super.symbologies, this.maxRegions = 32});

  /// Maximum number of returned records, from 1 to 128 inclusive.
  final int maxRegions;
}

/// A convex unclipped perimeter; either winding is accepted for decoding.
sealed class RegionInput {
  /// Copies and validates eight finite `x, y` coordinates in perimeter order.
  factory RegionInput(Iterable<double> corners) {
    final result = _Input(List<double>.unmodifiable(corners));
    validateCorners(result.corners);
    return result;
  }
  const RegionInput._(this.corners);

  /// Immutable flattened `x, y` pairs in image coordinates, in perimeter order.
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
    final cross =
        (p[j] - p[i]) * (p[k + 1] - p[j + 1]) -
        (p[j + 1] - p[i + 1]) * (p[k] - p[j]);
    if (!cross.isFinite ||
        cross == 0 ||
        (i != 0 && cross.isNegative != firstCross.isNegative)) {
      invalidArgument('A region must be a strictly convex perimeter');
    }
    if (i == 0) firstCross = cross;
    doubleArea +=
        (p[i] - p[0]) * (p[j + 1] - p[1]) - (p[i + 1] - p[1]) * (p[j] - p[0]);
  }
  if (!doubleArea.isFinite || doubleArea.abs() <= 2e-9) {
    invalidArgument('A region must have area above 1e-9 pixel²');
  }
}

/// Unclipped corners and clipped bounds with exclusive right and bottom edges.
final class Region extends RegionInput {
  /// Creates a geometry record with a copy of the supplied corners.
  Region({
    required Iterable<double> corners,
    required this.left,
    required this.top,
    required this.right,
    required this.bottom,
  }) : super._(List<double>.unmodifiable(corners));

  /// Inclusive, image-clipped left edge.
  final int left;

  /// Inclusive, image-clipped top edge.
  final int top;

  /// Exclusive, image-clipped right edge.
  final int right;

  /// Exclusive, image-clipped bottom edge.
  final int bottom;
}

/// Available capacity and actual participation for a scanner request.
final class ExecutionInfo {
  /// Creates a snapshot of the backend's execution counters.
  const ExecutionInfo({
    required this.availableCpus,
    required this.participantLimit,
    required this.poolHelpers,
    required this.participantsUsed,
    required this.peakParticipants,
  });

  /// Logical CPU capacity observed by the backend.
  final int availableCpus;

  /// The caller-inclusive participant limit for this owner.
  final int participantLimit;

  /// Initialized helper capacity available to the backend.
  final int poolHelpers;

  /// Number of distinct participants that computed work for this request.
  final int participantsUsed;

  /// Maximum simultaneous participation during the request.
  final int peakParticipants;
}

/// Format-specific metadata attached to a [Barcode].
sealed class BarcodeDetails {
  const BarcodeDetails();
}

/// Formats with exact scanner bytes, which may not have a strict text projection.
sealed class BinaryDetails extends BarcodeDetails {
  BinaryDetails({required List<int> payloadBytes, required this.hasText})
    : payloadBytes = _bytes(payloadBytes);

  /// The exact payload bytes, independent of any text representation.
  final Uint8List payloadBytes;

  /// Whether the barcode also has a strict text representation.
  final bool hasText;
}

Uint8List _bytes(List<int> bytes) =>
    Uint8List.fromList(bytes).asUnmodifiableView();

/// QR symbol parameters, FNC1 and structured-append metadata.
///
/// [Barcode.text] represents the decoded segments as text, not their original
/// bytes. Structured-append parts are returned separately.
final class QrInfo extends BarcodeDetails {
  /// Creates QR metadata for a single symbol.
  const QrInfo({
    required this.subtype,
    required this.version,
    required this.errorCorrection,
    required this.mask,
    required this.correctedCodewords,
    required this.fnc1,
    required this.applicationIndicator,
    required this.sequenceIndex,
    required this.sequenceCount,
    required this.sequenceParity,
  });

  /// Physical QR format, including Micro QR.
  final QrSubtype subtype;

  /// Version number within [subtype]; for Micro QR, 1–4 mean M1–M4.
  final int version;

  /// Observed mask: 0–7 for Model 1 or 2, 0–3 for Micro QR.
  final int mask;

  /// Number of codewords repaired by error correction.
  final int correctedCodewords;

  /// FNC1 position (1 or 2), or zero when absent.
  final int fnc1;

  /// Second-position FNC1 application indicator, or −1 when absent.
  final int applicationIndicator;

  /// Zero-based structured-append index, or −1 when absent.
  final int sequenceIndex;

  /// Number of parts in the structured-append sequence, or zero when absent.
  final int sequenceCount;

  /// Structured-append parity byte, or −1 when absent.
  final int sequenceParity;

  /// Observed correction class for this symbol.
  final QrErrorCorrection errorCorrection;
}

/// ECC200 Data Matrix layout, correction and payload metadata.
final class DataMatrixInfo extends BinaryDetails {
  /// Creates metadata and an independent snapshot of the Data Matrix bytes.
  DataMatrixInfo({
    required super.payloadBytes,
    required super.hasText,
    required this.rows,
    required this.columns,
    required this.eci,
    required this.gs1,
    required this.correctedCodewords,
    required this.macroKind,
    required this.sequenceIndex,
    required this.sequenceCount,
    required this.sequenceFileId,
    required this.readerProgramming,
    required this.fnc1Position,
    required this.applicationIndicator,
  });

  /// Symbol height in modules, including borders and excluding quiet zones.
  final int rows;

  /// Symbol width in modules, including borders and excluding quiet zones.
  final int columns;

  /// Declared character-set assignment, or −1 when absent.
  final int eci;

  /// Number of codewords repaired by error correction.
  final int correctedCodewords;

  /// Macro kind (5 or 6), or zero when no macro was present.
  final int macroKind;

  /// Zero-based structured-append index, or −1 when absent.
  final int sequenceIndex;

  /// Number of parts in the structured-append sequence, or zero when absent.
  final int sequenceCount;

  /// Structured-append file ID, or −1 when absent.
  final int sequenceFileId;

  /// FNC1 position (1 or 2), or zero when absent.
  final int fnc1Position;

  /// Second-position FNC1 application indicator, or −1 when absent.
  final int applicationIndicator;

  /// Whether first-position FNC1 marks the payload as GS1.
  final bool gs1;

  /// Whether a reader-programming marker was present; it is not executed.
  final bool readerProgramming;
}

/// Encounter-order ECI change at an exact payload byte offset.
base class EciTransition {
  /// Creates a control at the byte offset where its assignment takes effect.
  const EciTransition({required this.offset, required this.assignment});

  /// Zero-based payload byte offset of the control.
  final int offset;

  /// Numeric ECI assignment, not a decoded character or byte count.
  final int assignment;
}

/// A PDF417 ECI control and its type.
final class Pdf417Eci extends EciTransition {
  /// Creates a typed PDF417 ECI observation at a payload byte offset.
  const Pdf417Eci({
    required super.offset,
    required super.assignment,
    required this.control,
  });

  /// Which kind of ECI control was present.
  final Pdf417EciControl control;
}

/// Macro PDF417 metadata for one segment; segments are not reassembled.
final class Pdf417MacroInfo {
  /// Creates one segment record, copying the optional codewords.
  Pdf417MacroInfo({
    required this.segmentIndex,
    required this.fileId,
    required this.lastSegment,
    required Iterable<int> optionalFields,
  }) : optionalFields = List<int>.unmodifiable(optionalFields);

  /// Zero-based index of this segment in the file.
  final int segmentIndex;

  /// Encoded file identifier, preserving leading zeros.
  final String fileId;

  /// Whether the segment carries the last-segment marker.
  final bool lastSegment;

  /// Immutable optional Macro field codewords in encounter order.
  final List<int> optionalFields;
}

/// Physical PDF417 layout and payload metadata for Full, Compact, and Micro.
final class Pdf417Info extends BinaryDetails {
  /// Creates PDF417 metadata and copies the payload and ordered ECI controls.
  Pdf417Info({
    required super.payloadBytes,
    required super.hasText,
    required this.variant,
    required this.subtype,
    required this.rows,
    required this.columns,
    required this.errorCorrectionLevel,
    required this.errorCorrectionCodewords,
    required this.correctedCodewords,
    required this.eci,
    required Iterable<Pdf417Eci> eciControls,
    required this.readerInitialization,
    required this.macroInfo,
  }) : eciControls = List<Pdf417Eci>.unmodifiable(eciControls);

  /// Observed physical layout, not merely the requested selection category.
  final Pdf417Variant variant;

  /// Selection category corresponding to [variant].
  final Pdf417Subtype subtype;

  /// Number of symbol rows.
  final int rows;

  /// Number of codeword columns.
  final int columns;

  /// Number of parity codewords in the symbol layout.
  final int errorCorrectionCodewords;

  /// Number of codewords repaired by error correction.
  final int correctedCodewords;

  /// Error-correction level, or `null` for MicroPDF417's catalogued layout.
  final int? errorCorrectionLevel;

  /// Last character-set ECI assignment, or `null` if none was declared.
  final int? eci;

  /// All ECI controls in encounter order, with payload byte offsets.
  final List<Pdf417Eci> eciControls;

  /// Whether the symbol carries a reader-initialization marker.
  final bool readerInitialization;

  /// Macro segment metadata, or `null` for an ordinary symbol.
  final Pdf417MacroInfo? macroInfo;
}

/// Aztec layout, payload and error-correction metadata for one symbol.
final class AztecInfo extends BinaryDetails {
  /// Creates Aztec metadata and copies the byte and control sequences.
  AztecInfo({
    required super.payloadBytes,
    required super.hasText,
    required this.compact,
    required this.layers,
    required this.dataCodewords,
    required this.correctedCodewords,
    required this.modeCorrectedCodewords,
    required Iterable<EciTransition> eciControls,
    required this.gs1,
    required this.readerInitialization,
    required this.sequenceIndex,
    required this.sequenceCount,
    required List<int> sequenceIdBytes,
  }) : eciControls = List<EciTransition>.unmodifiable(eciControls),
       sequenceIdBytes = _bytes(sequenceIdBytes);

  /// Whether the symbol uses the compact rather than full-range layout.
  final bool compact;

  /// Whether the payload is marked as GS1 data.
  final bool gs1;

  /// Whether the symbol carries a reader-initialization marker.
  final bool readerInitialization;

  /// Number of Aztec data layers.
  final int layers;

  /// Number of data codewords declared by the symbol.
  final int dataCodewords;

  /// Number of corrected payload codewords.
  final int correctedCodewords;

  /// Number of corrected codewords in the mode message.
  final int modeCorrectedCodewords;

  /// Zero-based structured-append part index, or −1 when absent.
  final int sequenceIndex;

  /// Structured-append part count, or zero when absent.
  final int sequenceCount;

  /// ECI changes in encounter order, with payload byte offsets.
  final List<EciTransition> eciControls;

  /// Exact structured-append identifier bytes, or empty when no ID is present.
  final Uint8List sequenceIdBytes;
}

/// MaxiCode carrier, correction, and message metadata for modes 2–6.
///
/// Modes 2 and 3 expose their carrier fields separately from the secondary
/// message bytes; modes 4–6 expose the complete message bytes.
final class MaxiCodeInfo extends BinaryDetails {
  /// Creates MaxiCode metadata and copies the message and ECI controls.
  MaxiCodeInfo({
    required super.payloadBytes,
    required super.hasText,
    required this.mode,
    required this.postalCode,
    required this.countryCode,
    required this.serviceClass,
    required this.primaryCorrectedCodewords,
    required this.secondaryCorrectedCodewords,
    required Iterable<EciTransition> eciControls,
    required this.sequenceIndex,
    required this.sequenceCount,
  }) : eciControls = List<EciTransition>.unmodifiable(eciControls);

  /// Observed mode; mode 6 is scanner-programming data and is not executed.
  final int mode;

  /// Number of corrected codewords in the primary message.
  final int primaryCorrectedCodewords;

  /// Number of corrected codewords in the secondary message.
  final int secondaryCorrectedCodewords;

  /// Zero-based structured-append part index, or −1 when absent.
  final int sequenceIndex;

  /// Structured-append part count, or zero when absent.
  final int sequenceCount;

  /// Carrier postal code for modes 2 and 3, or `null` otherwise.
  final String? postalCode;

  /// Carrier country code for modes 2 and 3, or `null` otherwise.
  final String? countryCode;

  /// Carrier service class for modes 2 and 3, or `null` otherwise.
  final String? serviceClass;

  /// ECI changes in encounter order, indexed by message byte offset.
  final List<EciTransition> eciControls;
}

/// A GS1 Composite transmission kept separate from ordinary barcode text.
final class DataBarPacket {
  /// Creates a packet with an immutable copy of its bytes.
  DataBarPacket({required this.identifier, required List<int> bytes})
    : bytes = _bytes(bytes);

  /// The transmission's scanner identifier.
  final DataBarPacketIdentifier identifier;

  /// Exact packet bytes without the identifier.
  final Uint8List bytes;
}

/// GS1 DataBar primary layout and optional linked Composite result.
final class DataBarInfo extends BarcodeDetails {
  /// Creates DataBar metadata and copies the list of separate transmissions.
  DataBarInfo({
    required this.layout,
    required this.dataRows,
    required this.linkage,
    required this.primaryLength,
    required this.secondaryOffset,
    required Iterable<DataBarPacket> extraPackets,
  }) : extraPackets = List<DataBarPacket>.unmodifiable(extraPackets);

  /// Primary layout observed in the image.
  final DataBarLayout layout;

  /// Number of data rows in the primary, excluding the linked component.
  final int dataRows;

  /// Byte length of the primary text prefix, including any GS characters.
  final int primaryLength;

  /// Whether the primary is standalone, unread-linked, or read with CC-A/CC-B.
  final DataBarLinkage linkage;

  /// UTF-8 byte offset of the linked text, or `null` if no component was read.
  final int? secondaryOffset;

  /// Separate transmissions, not part of [Barcode.text].
  final List<DataBarPacket> extraPackets;
}

/// DotCode grid, correction and payload metadata for one symbol.
final class DotCodeInfo extends BinaryDetails {
  /// Creates DotCode metadata and copies the payload and ECI controls.
  DotCodeInfo({
    required super.payloadBytes,
    required super.hasText,
    required this.rows,
    required this.columns,
    required this.mask,
    required this.correctedCodewords,
    required this.gs1,
    required this.readerProgramming,
    required this.macroFormat,
    required Iterable<EciTransition> eciControls,
    required this.sequenceIndex,
    required this.sequenceCount,
  }) : eciControls = List<EciTransition>.unmodifiable(eciControls);

  /// Canonical grid height, an odd number of rows.
  final int rows;

  /// Canonical grid width, an even number of columns.
  final int columns;

  /// Observed data mask.
  final int mask;

  /// Number of codewords repaired by error correction.
  final int correctedCodewords;

  /// Whether the payload is marked as GS1 data.
  final bool gs1;

  /// Whether a reader-programming marker was present; it is not executed.
  final bool readerProgramming;

  /// Observed macro format, or `null` for an ordinary symbol.
  final String? macroFormat;

  /// ECI changes in encounter order, with payload byte offsets.
  final List<EciTransition> eciControls;

  /// One-based structured-append part number, or `null` when absent.
  final int? sequenceIndex;

  /// Number of structured-append parts, or `null` when absent.
  final int? sequenceCount;
}

/// Han Xin Code physical version, correction and exact payload metadata.
final class HanXinInfo extends BinaryDetails {
  /// Creates metadata and copies the payload and ordered ECI controls.
  HanXinInfo({
    required super.payloadBytes,
    required super.hasText,
    required this.version,
    required this.level,
    required this.mask,
    required this.correctedCodewords,
    required this.gs1,
    required Iterable<EciTransition> eciControls,
  }) : eciControls = List<EciTransition>.unmodifiable(eciControls);

  /// Physical symbol version, from 1 to 84.
  final int version;

  /// Observed error-correction level, from 1 to 4.
  final int level;

  /// Observed data mask.
  final int mask;

  /// Number of changed payload-block codewords.
  final int correctedCodewords;

  /// Whether GS1 framing was observed; this does not validate AI data.
  final bool gs1;

  /// ECI changes in encounter order, with counted payload byte offsets.
  final List<EciTransition> eciControls;
}

/// Observed EAN/UPC subtype and any verified add-on.
final class EanUpcInfo extends BarcodeDetails {
  /// Creates EAN/UPC metadata for the primary and optional supplement.
  const EanUpcInfo({required this.subtype, required this.supplement});

  /// Physical format of the primary symbol.
  final EanUpcSubtype subtype;

  /// The exact two or five add-on digits, or `null` if none was read.
  final String? supplement;
}

/// Observed physical subtype of a two-of-five symbol.
final class ItfInfo extends BarcodeDetails {
  /// Creates metadata for the observed [subtype].
  const ItfInfo({required this.subtype});

  /// Physical subtype, independent of the requested filters.
  final ItfSubtype subtype;
}

/// An independent decoded result: payload, fitted geometry and read evidence.
final class Barcode extends Region {
  /// Creates a decoded record with an independent copy of the corners.
  Barcode({
    required super.corners,
    required super.left,
    required super.top,
    required super.right,
    required super.bottom,
    required this.symbology,
    required this.text,
    required this.votes,
    required this.scanlines,
    required this.fitError,
    required this.details,
  });

  /// Observed barcode family.
  final Symbology symbology;

  /// Null for unavailable strict text, distinct from the available empty string.
  final String? text;

  /// Number of supporting physical lines for linear formats; one for matrices.
  final int votes;

  /// Number of tested physical lines for linear formats; zero for matrices.
  final int scanlines;

  /// Nonnegative, dimensionless recognition residual; not a confidence score.
  final double fitError;

  /// Format-specific details, or `null` for formats with no extra metadata.
  final BarcodeDetails? details;

  /// Exact bytes for formats exposing them, or `null`; not text re-encoded.
  Uint8List? get payloadBytes => switch (details) {
    BinaryDetails value => value.payloadBytes,
    _ => null,
  };

  /// QR details, or `null` for another family.
  QrInfo? get qrInfo => _detail<QrInfo>();

  /// Data Matrix details, or `null` for another family.
  DataMatrixInfo? get dataMatrixInfo => _detail<DataMatrixInfo>();

  /// PDF417 details, or `null` for another family.
  Pdf417Info? get pdf417Info => _detail<Pdf417Info>();

  /// Aztec details, or `null` for another family.
  AztecInfo? get aztecInfo => _detail<AztecInfo>();

  /// MaxiCode details, or `null` for another family.
  MaxiCodeInfo? get maxicodeInfo => _detail<MaxiCodeInfo>();

  /// GS1 DataBar details, or `null` for another family.
  DataBarInfo? get dataBarInfo => _detail<DataBarInfo>();

  /// DotCode details, or `null` for another family.
  DotCodeInfo? get dotcodeInfo => _detail<DotCodeInfo>();

  /// Han Xin Code details, or `null` for another family.
  HanXinInfo? get hanXinInfo => _detail<HanXinInfo>();

  /// EAN/UPC details, or `null` for another family.
  EanUpcInfo? get eanUpcInfo => _detail<EanUpcInfo>();

  /// ITF details, or `null` for another family.
  ItfInfo? get itfInfo => _detail<ItfInfo>();
  T? _detail<T extends BarcodeDetails>() {
    final value = details;
    return value is T ? value : null;
  }
}

sealed class ScanResult {
  const ScanResult({
    required this.stopReason,
    required this.elapsedMs,
    required this.execution,
  });

  /// Why the call stopped, independently of whether it returned records.
  final LocalizationStop stopReason;

  /// Elapsed milliseconds from call entry through result finalization.
  final double elapsedMs;

  /// Capacity and actual participation reported for this call.
  final ExecutionInfo execution;

  /// Whether the configured work finished, not proof of exhaustive coverage.
  bool get complete => stopReason == LocalizationStop.complete;
}

/// Finished barcode reads and the timings of a scan or supplied decode.
///
/// Read the returned records even when [complete] is false.
final class DecodingResult extends ScanResult {
  /// Creates a result with an immutable list of the finished reads.
  DecodingResult({
    required Iterable<Barcode> barcodes,
    required LocalizationStop stopReason,
    required double elapsedMs,
    required double localizationMs,
    required ExecutionInfo execution,
  }) : this._(
         List<Barcode>.unmodifiable(barcodes),
         localizationMs,
         stopReason: stopReason,
         elapsedMs: elapsedMs,
         execution: execution,
       );
  const DecodingResult._(
    this.barcodes,
    this.localizationMs, {
    required super.stopReason,
    required super.elapsedMs,
    required super.execution,
  });

  /// Finished reads, including any that were committed before an early stop.
  final List<Barcode> barcodes;

  /// Milliseconds spent in active localization; zero for supplied decoding.
  final double localizationMs;
}

/// A geometry-only result; candidate regions are not verified payload reads.
final class LocalizationResult extends ScanResult {
  /// Creates a result with an immutable list of the finished regions.
  LocalizationResult({
    required Iterable<Region> regions,
    required LocalizationStop stopReason,
    required double elapsedMs,
    required ExecutionInfo execution,
  }) : this._(
         List<Region>.unmodifiable(regions),
         stopReason: stopReason,
         elapsedMs: elapsedMs,
         execution: execution,
       );
  const LocalizationResult._(
    this.regions, {
    required super.stopReason,
    required super.elapsedMs,
    required super.execution,
  });

  /// Finished candidate regions, including any committed before an early stop.
  final List<Region> regions;
}

LocalizationStop finalStop(
  LocalizationStop stop,
  double elapsedMs,
  int budgetMs,
) => budgetMs != 0 && elapsedMs >= budgetMs ? LocalizationStop.deadline : stop;

DecodingResult finishDecoding(
  Iterable<Barcode> records,
  LocalizationStop stop,
  double localizationMs,
  ExecutionInfo execution,
  int budgetMs,
  double Function() elapsedSinceEntry,
) {
  final snapshot = List<Barcode>.unmodifiable(records);
  final elapsed = elapsedSinceEntry();
  return DecodingResult._(
    snapshot,
    localizationMs,
    stopReason: finalStop(stop, elapsed, budgetMs),
    elapsedMs: elapsed,
    execution: execution,
  );
}

LocalizationResult finishLocalization(
  Iterable<Region> records,
  LocalizationStop stop,
  ExecutionInfo execution,
  int budgetMs,
  double Function() elapsedSinceEntry,
) {
  final snapshot = List<Region>.unmodifiable(records);
  final elapsed = elapsedSinceEntry();
  return LocalizationResult._(
    snapshot,
    stopReason: finalStop(stop, elapsed, budgetMs),
    elapsedMs: elapsed,
    execution: execution,
  );
}
