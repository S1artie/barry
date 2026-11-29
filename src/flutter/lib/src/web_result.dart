// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:js_interop';

import 'model.dart';

extension type WebResult(JSObject _) implements JSObject {
  external JSArray<_Barcode> get barcodes;
  external JSArray<_Region> get regions;
  external int get stopReason;
  external double get localizationMs;
  external _Execution get execution;
}

extension type _Execution(JSObject _) implements JSObject {
  external int get availableCpus;
  external int get participantLimit;
  external int get poolHelpers;
  external int get participantsUsed;
  external int get peakParticipants;
}

extension type _Region(JSObject _) implements JSObject {
  external JSArray<JSNumber> get corners;
  external int get left;
  external int get top;
  external int get right;
  external int get bottom;
}

extension type _Barcode(JSObject _) implements _Region {
  external String get symbology;
  external String get text;
  external int get votes;
  external int get scanlines;
  external double get fitError;
  external _Qr get qrInfo;
  external _Dm get dataMatrixInfo;
  external _Pdf get pdf417Info;
  external _Aztec get aztecInfo;
  external _Maxi get maxicodeInfo;
  external _DataBar get dataBarInfo;
  external _Dot get dotcodeInfo;
  external _EanUpc get eanUpcInfo;
  external _Itf get itfInfo;
  external _HanXin get hanXinInfo;
}

extension type _Binary(JSObject _) implements JSObject {
  external JSUint8Array get payloadBytes;
  external bool get hasText;
}

extension type _Qr(JSObject _) implements JSObject {
  external String get subtype;
  external int get version;
  external String get errorCorrection;
  external int get mask;
  external int get correctedCodewords;
  external int get fnc1;
  external int get applicationIndicator;
  external int get sequenceIndex;
  external int get sequenceCount;
  external int get sequenceParity;
}

extension type _Dm(JSObject _) implements _Binary {
  external int get rows;
  external int get columns;
  external int get eci;
  external bool get gs1;
  external int get correctedCodewords;
  external int get macroKind;
  external int get sequenceIndex;
  external int get sequenceCount;
  external int get sequenceFileId;
  external bool get readerProgramming;
  external int get fnc1Position;
  external int get applicationIndicator;
}

extension type _Eci(JSObject _) implements JSObject {
  external int get offset;
  external int get assignment;
}

extension type _PdfEci(JSObject _) implements _Eci {
  external int get control;
}

extension type _Macro(JSObject _) implements JSObject {
  external int get segmentIndex;
  external String get fileId;
  external bool get lastSegment;
  external JSArray<JSNumber> get optionalFields;
}

extension type _Pdf(JSObject _) implements _Binary {
  external String get variant;
  external String get subtype;
  external int get rows;
  external int get columns;
  external int? get errorCorrectionLevel;
  external int get errorCorrectionCodewords;
  external int get correctedCodewords;
  external int? get eci;
  external JSArray<_PdfEci> get eciControls;
  external bool get readerInitialization;
  external _Macro? get macroInfo;
}

extension type _Aztec(JSObject _) implements _Binary {
  external bool get compact;
  external int get layers;
  external int get dataCodewords;
  external int get correctedCodewords;
  external int get modeCorrectedCodewords;
  external JSArray<_Eci> get eciControls;
  external bool get gs1;
  external bool get readerInitialization;
  external int get sequenceIndex;
  external int get sequenceCount;
  external JSUint8Array get sequenceIdBytes;
}

extension type _Maxi(JSObject _) implements _Binary {
  external int get mode;
  external String? get postalCode;
  external String? get countryCode;
  external String? get serviceClass;
  external int get primaryCorrectedCodewords;
  external int get secondaryCorrectedCodewords;
  external JSArray<_Eci> get eciControls;
  external int get sequenceIndex;
  external int get sequenceCount;
}

extension type _Packet(JSObject _) implements JSObject {
  external String get identifier;
  external JSArray<JSNumber> get bytes;
}

extension type _DataBar(JSObject _) implements JSObject {
  external String get layout;
  external int get dataRows;
  external String get linkage;
  external int get primaryLength;
  external int? get secondaryOffset;
  external JSArray<_Packet> get extraPackets;
}

extension type _Dot(JSObject _) implements _Binary {
  external int get rows;
  external int get columns;
  external int get mask;
  external int get correctedCodewords;
  external bool get gs1;
  external bool get readerProgramming;
  external String? get macroFormat;
  external JSArray<_Eci> get eciControls;
  external int? get sequenceIndex;
  external int? get sequenceCount;
}

extension type _HanXin(JSObject _) implements _Binary {
  external int get version;
  external int get level;
  external int get mask;
  external int get correctedCodewords;
  external bool get gs1;
  external JSArray<_Eci> get eciControls;
}

extension type _EanUpc(JSObject _) implements JSObject {
  external String get subtype;
  external String? get supplement;
}

extension type _Itf(JSObject _) implements JSObject {
  external String get subtype;
}

DecodingResult readWebDecoding(
  WebResult result,
  int budgetMs,
  double Function() elapsed,
) => finishDecoding(
  result.barcodes.toDart.map(_barcode),
  LocalizationStop.values[result.stopReason],
  result.localizationMs,
  _execution(result.execution),
  budgetMs,
  elapsed,
);

LocalizationResult readWebLocalization(
  WebResult result,
  int budgetMs,
  double Function() elapsed,
) => finishLocalization(
  result.regions.toDart.map(_region),
  LocalizationStop.values[result.stopReason],
  _execution(result.execution),
  budgetMs,
  elapsed,
);

ExecutionInfo _execution(_Execution e) => ExecutionInfo(
  availableCpus: e.availableCpus,
  participantLimit: e.participantLimit,
  poolHelpers: e.poolHelpers,
  participantsUsed: e.participantsUsed,
  peakParticipants: e.peakParticipants,
);

Region _region(_Region r) => Region(
  corners: r.corners.toDart.map((x) => x.toDartDouble),
  left: r.left,
  top: r.top,
  right: r.right,
  bottom: r.bottom,
);

Never _unknown(String value) =>
    throw StateError('Unknown Barry browser result tag: $value');

Barcode _barcode(_Barcode b) {
  final family = switch (b.symbology) {
    'CODE_128' => Symbology.code128,
    'CODE_39' => Symbology.code39,
    'CODE_93' => Symbology.code93,
    'QR_CODE' => Symbology.qrCode,
    'DATA_MATRIX' => Symbology.dataMatrix,
    'PDF417' => Symbology.pdf417,
    'AZTEC' => Symbology.aztec,
    'MAXICODE' => Symbology.maxicode,
    'GS1_DATABAR' => Symbology.gs1DataBar,
    'DOTCODE' => Symbology.dotCode,
    'EAN_UPC' => Symbology.eanUpc,
    'ITF' => Symbology.itf,
    'HAN_XIN' => Symbology.hanXin,
    final tag => _unknown(tag),
  };
  final details = switch (family) {
    Symbology.qrCode => _qr(b.qrInfo),
    Symbology.dataMatrix => _dm(b.dataMatrixInfo),
    Symbology.pdf417 => _pdf(b.pdf417Info),
    Symbology.aztec => _aztec(b.aztecInfo),
    Symbology.maxicode => _maxi(b.maxicodeInfo),
    Symbology.gs1DataBar => _dataBar(b.dataBarInfo),
    Symbology.dotCode => _dot(b.dotcodeInfo),
    Symbology.hanXin => _hanXin(b.hanXinInfo),
    Symbology.eanUpc => _ean(b.eanUpcInfo),
    Symbology.itf => ItfInfo(
      subtype: switch (b.itfInfo.subtype) {
        'STANDARD' => ItfSubtype.standard,
        'IATA_2_OF_5' => ItfSubtype.iata2Of5,
        'ITF_14' => ItfSubtype.itf14,
        final tag => _unknown(tag),
      },
    ),
    _ => null,
  };
  return Barcode(
    corners: b.corners.toDart.map((x) => x.toDartDouble),
    left: b.left,
    top: b.top,
    right: b.right,
    bottom: b.bottom,
    symbology: family,
    text: details is BinaryDetails && !details.hasText ? null : b.text,
    votes: b.votes,
    scanlines: b.scanlines,
    fitError: b.fitError,
    details: details,
  );
}

QrInfo _qr(_Qr q) => QrInfo(
  subtype: switch (q.subtype) {
    'MODEL_1' => QrSubtype.model1,
    'MODEL_2' => QrSubtype.model2,
    'MICRO_QR' => QrSubtype.microQr,
    final tag => _unknown(tag),
  },
  version: q.version,
  errorCorrection: switch (q.errorCorrection) {
    'L' => QrErrorCorrection.l,
    'M' => QrErrorCorrection.m,
    'Q' => QrErrorCorrection.q,
    'H' => QrErrorCorrection.h,
    'DETECTION_ONLY' => QrErrorCorrection.detectionOnly,
    final tag => _unknown(tag),
  },
  mask: q.mask,
  correctedCodewords: q.correctedCodewords,
  fnc1: q.fnc1,
  applicationIndicator: q.applicationIndicator,
  sequenceIndex: q.sequenceIndex,
  sequenceCount: q.sequenceCount,
  sequenceParity: q.sequenceParity,
);

DataMatrixInfo _dm(_Dm d) => DataMatrixInfo(
  payloadBytes: d.payloadBytes.toDart,
  hasText: d.hasText,
  rows: d.rows,
  columns: d.columns,
  eci: d.eci,
  gs1: d.gs1,
  correctedCodewords: d.correctedCodewords,
  macroKind: d.macroKind,
  sequenceIndex: d.sequenceIndex,
  sequenceCount: d.sequenceCount,
  sequenceFileId: d.sequenceFileId,
  readerProgramming: d.readerProgramming,
  fnc1Position: d.fnc1Position,
  applicationIndicator: d.applicationIndicator,
);

Pdf417Info _pdf(_Pdf p) {
  final macro = p.macroInfo;
  return Pdf417Info(
    payloadBytes: p.payloadBytes.toDart,
    hasText: p.hasText,
    variant: switch (p.variant) {
      'full' => Pdf417Variant.full,
      'compact' => Pdf417Variant.compact,
      'micro' => Pdf417Variant.micro,
      final tag => _unknown(tag),
    },
    subtype: switch (p.subtype) {
      // Worker restores this non-enumerable getter; copy it explicitly.
      'STANDARD' => Pdf417Subtype.standard,
      'MICROPDF417' => Pdf417Subtype.microPdf417,
      final tag => _unknown(tag),
    },
    rows: p.rows,
    columns: p.columns,
    errorCorrectionLevel: p.errorCorrectionLevel,
    errorCorrectionCodewords: p.errorCorrectionCodewords,
    correctedCodewords: p.correctedCodewords,
    eci: p.eci,
    eciControls: p.eciControls.toDart.map(
      (e) => Pdf417Eci(
        offset: e.offset,
        assignment: e.assignment,
        control: switch (e.control) {
          927 => Pdf417EciControl.charset,
          926 => Pdf417EciControl.generalPurpose,
          925 => Pdf417EciControl.userDefined,
          final tag => _unknown('$tag'),
        },
      ),
    ),
    readerInitialization: p.readerInitialization,
    macroInfo: macro == null
        ? null
        : Pdf417MacroInfo(
            segmentIndex: macro.segmentIndex,
            fileId: macro.fileId,
            lastSegment: macro.lastSegment,
            optionalFields: macro.optionalFields.toDart.map((x) => x.toDartInt),
          ),
  );
}

Iterable<EciTransition> _eci(JSArray<_Eci> entries) => entries.toDart.map(
  (e) => EciTransition(offset: e.offset, assignment: e.assignment),
);

AztecInfo _aztec(_Aztec a) => AztecInfo(
  payloadBytes: a.payloadBytes.toDart,
  hasText: a.hasText,
  compact: a.compact,
  layers: a.layers,
  dataCodewords: a.dataCodewords,
  correctedCodewords: a.correctedCodewords,
  modeCorrectedCodewords: a.modeCorrectedCodewords,
  eciControls: _eci(a.eciControls),
  gs1: a.gs1,
  readerInitialization: a.readerInitialization,
  sequenceIndex: a.sequenceIndex,
  sequenceCount: a.sequenceCount,
  sequenceIdBytes: a.sequenceIdBytes.toDart,
);

MaxiCodeInfo _maxi(_Maxi m) => MaxiCodeInfo(
  payloadBytes: m.payloadBytes.toDart,
  hasText: m.hasText,
  mode: m.mode,
  postalCode: m.postalCode,
  countryCode: m.countryCode,
  serviceClass: m.serviceClass,
  primaryCorrectedCodewords: m.primaryCorrectedCodewords,
  secondaryCorrectedCodewords: m.secondaryCorrectedCodewords,
  eciControls: _eci(m.eciControls),
  sequenceIndex: m.sequenceIndex,
  sequenceCount: m.sequenceCount,
);

DataBarInfo _dataBar(_DataBar d) => DataBarInfo(
  layout: switch (d.layout) {
    'OMNIDIRECTIONAL_OR_TRUNCATED' => DataBarLayout.omnidirectionalOrTruncated,
    'STACKED' => DataBarLayout.stacked,
    'STACKED_OMNIDIRECTIONAL' => DataBarLayout.stackedOmnidirectional,
    'LIMITED' => DataBarLayout.limited,
    'EXPANDED' => DataBarLayout.expanded,
    'EXPANDED_STACKED' => DataBarLayout.expandedStacked,
    'STACKED_UNSPECIFIED' => DataBarLayout.stackedUnspecified,
    final tag => _unknown(tag),
  },
  dataRows: d.dataRows,
  linkage: switch (d.linkage) {
    'STANDALONE' => DataBarLinkage.standalone,
    'LINKED_UNREAD' => DataBarLinkage.linkedUnread,
    'CC_A' => DataBarLinkage.ccA,
    'CC_B' => DataBarLinkage.ccB,
    final tag => _unknown(tag),
  },
  primaryLength: d.primaryLength,
  secondaryOffset: d.secondaryOffset,
  extraPackets: d.extraPackets.toDart.map(
    (p) => DataBarPacket(
      identifier: switch (p.identifier) {
        ']e1' => DataBarPacketIdentifier.e1,
        ']e2' => DataBarPacketIdentifier.e2,
        final tag => _unknown(tag),
      },
      bytes: p.bytes.toDart.map((x) => x.toDartInt).toList(growable: false),
    ),
  ),
);

DotCodeInfo _dot(_Dot d) => DotCodeInfo(
  payloadBytes: d.payloadBytes.toDart,
  hasText: d.hasText,
  rows: d.rows,
  columns: d.columns,
  mask: d.mask,
  correctedCodewords: d.correctedCodewords,
  gs1: d.gs1,
  readerProgramming: d.readerProgramming,
  macroFormat: d.macroFormat,
  eciControls: _eci(d.eciControls),
  sequenceIndex: d.sequenceIndex,
  sequenceCount: d.sequenceCount,
);

HanXinInfo _hanXin(_HanXin h) => HanXinInfo(
  payloadBytes: h.payloadBytes.toDart,
  hasText: h.hasText,
  version: h.version,
  level: h.level,
  mask: h.mask,
  correctedCodewords: h.correctedCodewords,
  gs1: h.gs1,
  eciControls: _eci(h.eciControls),
);

EanUpcInfo _ean(_EanUpc e) => EanUpcInfo(
  subtype: switch (e.subtype) {
    'EAN_13' => EanUpcSubtype.ean13,
    'EAN_8' => EanUpcSubtype.ean8,
    'UPC_A' => EanUpcSubtype.upcA,
    'UPC_E' => EanUpcSubtype.upcE,
    final tag => _unknown(tag),
  },
  supplement: e.supplement,
);
