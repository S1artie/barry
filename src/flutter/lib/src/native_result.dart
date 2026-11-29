// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:ffi';
import 'dart:typed_data';

import 'ffi.g.dart';
import 'model.dart';

int nativeSymbologyId(Symbology value) => switch (value) {
  Symbology.code128 => BARRY_CODE_128,
  Symbology.code39 => BARRY_CODE_39,
  Symbology.code93 => BARRY_CODE_93,
  Symbology.qrCode => BARRY_QR_CODE,
  Symbology.dataMatrix => BARRY_DATA_MATRIX,
  Symbology.pdf417 => BARRY_PDF417,
  Symbology.aztec => BARRY_AZTEC,
  Symbology.maxicode => BARRY_MAXICODE,
  Symbology.gs1DataBar => BARRY_GS1_DATABAR,
  Symbology.dotCode => BARRY_DOTCODE,
  Symbology.eanUpc => BARRY_EAN_UPC,
  Symbology.itf => BARRY_ITF,
  Symbology.hanXin => BARRY_HAN_XIN,
};

Barcode readBarcode(Pointer<BarryBarcode> pointer) {
  if (pointer == nullptr) _bad('missing barcode record');
  final record = pointer.ref;
  final id = record.symbology;
  final symbology = switch (id) {
    BARRY_CODE_128 => Symbology.code128,
    BARRY_CODE_39 => Symbology.code39,
    BARRY_CODE_93 => Symbology.code93,
    BARRY_QR_CODE => Symbology.qrCode,
    BARRY_DATA_MATRIX => Symbology.dataMatrix,
    BARRY_PDF417 => Symbology.pdf417,
    BARRY_AZTEC => Symbology.aztec,
    BARRY_MAXICODE => Symbology.maxicode,
    BARRY_GS1_DATABAR => Symbology.gs1DataBar,
    BARRY_DOTCODE => Symbology.dotCode,
    BARRY_EAN_UPC => Symbology.eanUpc,
    BARRY_ITF => Symbology.itf,
    BARRY_HAN_XIN => Symbology.hanXin,
    _ => _bad('barcode symbology $id'),
  };
  final corners = _corners(
    record.corners,
    record.left,
    record.top,
    record.right,
    record.bottom,
  );
  final votes = record.votes;
  final scanlines = record.scanlines;
  final fitError = record.fit_error;
  final linear = switch (symbology) {
    Symbology.code128 ||
    Symbology.code39 ||
    Symbology.code93 ||
    Symbology.gs1DataBar ||
    Symbology.eanUpc ||
    Symbology.itf => true,
    _ => false,
  };
  if (!fitError.isFinite ||
      fitError < 0 ||
      (linear
          ? votes < 2 || votes > scanlines || scanlines > 21
          : votes != 1 || scanlines != 0)) {
    _bad('barcode recognition evidence');
  }
  final hanXin = id == BARRY_HAN_XIN ? barry_barcode_han_xin(pointer) : null;
  if (hanXin == nullptr) _bad('Han Xin evidence');
  final textLength = _count(
    record.text_length,
    hanXin == null ? 8192 : 13056,
    'barcode text length',
  );
  final text = _text(record.text, textLength);

  // The union's type comes from the record tag, not from any sentinel in an
  // inactive arm. The exported accessors also validate their counted evidence.
  final BarcodeDetails? details = switch (id) {
    BARRY_QR_CODE => _qr(record.qr_info),
    BARRY_DATA_MATRIX => _dataMatrix(record),
    BARRY_PDF417 => _pdf(record.unnamed.pdf417_info),
    BARRY_AZTEC => _aztec(record.unnamed.aztec_info),
    BARRY_MAXICODE => _maxiCode(record.unnamed.maxicode_info, textLength),
    BARRY_GS1_DATABAR => _dataBar(pointer),
    BARRY_DOTCODE => _dotCode(pointer),
    BARRY_EAN_UPC => _eanUpc(pointer, text),
    BARRY_ITF => _itf(pointer),
    BARRY_HAN_XIN => _hanXin(hanXin!.ref),
    _ => null,
  };
  final hasText = details is! BinaryDetails || details.hasText;
  if (!hasText && textLength != 0) _bad('text declared unavailable');
  return Barcode(
    corners: corners,
    left: record.left,
    top: record.top,
    right: record.right,
    bottom: record.bottom,
    symbology: symbology,
    text: hasText ? text : null,
    votes: votes,
    scanlines: scanlines,
    fitError: fitError,
    details: details,
  );
}

Region readRegion(BarryRegion record) => Region(
  corners: _corners(
    record.corners,
    record.left,
    record.top,
    record.right,
    record.bottom,
  ),
  left: record.left,
  top: record.top,
  right: record.right,
  bottom: record.bottom,
);

ExecutionInfo readExecution(BarryExecutionInfo info) {
  final available = info.available_cpus;
  final limit = info.participant_limit;
  final helpers = info.pool_helpers;
  final used = info.participants_used;
  final peak = info.peak_participants;
  if (limit < 1 ||
      limit > available ||
      limit > helpers + 1 ||
      helpers >= available ||
      peak > used ||
      used > limit ||
      (peak == 0) != (used == 0)) {
    _bad('execution counters');
  }
  return ExecutionInfo(
    availableCpus: available,
    participantLimit: limit,
    poolHelpers: helpers,
    participantsUsed: used,
    peakParticipants: peak,
  );
}

Float64List _corners(
  Array<Double> source,
  int left,
  int top,
  int right,
  int bottom,
) {
  if (left >= right || top >= bottom || right > 65535 || bottom > 65535) {
    _bad('clipped bounds');
  }
  final points = source.elements;
  try {
    validateCorners(points);
  } on BarryException {
    _bad('region corners');
  }
  final x = points[0], y = points[1];
  for (var i = 2; i < 8; i += 2) {
    if (points[i + 1] < y || (points[i + 1] == y && points[i] < x)) {
      _bad('region corner origin');
    }
  }
  if ((points[2] - x) * (points[5] - points[3]) <=
      (points[3] - y) * (points[4] - points[2])) {
    _bad('region corner winding');
  }
  return points;
}

QrInfo _qr(BarryQRInfo info) {
  final subtype = switch (info.subtype) {
    BARRY_QR_MODEL_1 => QrSubtype.model1,
    BARRY_QR_MODEL_2 => QrSubtype.model2,
    BARRY_QR_MICRO_QR => QrSubtype.microQr,
    _ => _bad('QR subtype'),
  };
  final level = switch (info.level) {
    0 => QrErrorCorrection.l,
    1 => QrErrorCorrection.m,
    2 => QrErrorCorrection.q,
    3 => QrErrorCorrection.h,
    4 => QrErrorCorrection.detectionOnly,
    _ => _bad('QR error correction'),
  };
  final maxVersion = switch (subtype) {
    QrSubtype.model1 => 14,
    QrSubtype.model2 => 40,
    QrSubtype.microQr => 4,
  };
  final micro = subtype == QrSubtype.microQr;
  final count = info.sequence_count;
  final parity = info.sequence_parity;
  if (!_inRange(info.version, 1, maxVersion) ||
      !_inRange(info.mask, 0, micro ? 3 : 7) ||
      !_inRange(info.corrected_codewords, 0, 3706) ||
      (level == QrErrorCorrection.detectionOnly) !=
          (micro && info.version == 1) ||
      !_inRange(info.fnc1, 0, 2) ||
      (subtype != QrSubtype.model2 && info.fnc1 != 0) ||
      (info.fnc1 == 2
          ? !(_inRange(info.application_indicator, 0, 99) ||
                _inRange(info.application_indicator, 165, 190) ||
                _inRange(info.application_indicator, 197, 222))
          : info.application_indicator != -1) ||
      !_zeroBasedSequence(info.sequence_index, count, 1, micro ? 0 : 16) ||
      (count == 0 ? parity != -1 : !_inRange(parity, 0, 255))) {
    _bad('QR evidence');
  }
  return QrInfo(
    subtype: subtype,
    version: info.version,
    errorCorrection: level,
    mask: info.mask,
    correctedCodewords: info.corrected_codewords,
    fnc1: info.fnc1,
    applicationIndicator: info.application_indicator,
    sequenceIndex: info.sequence_index,
    sequenceCount: count,
    sequenceParity: parity,
  );
}

DataMatrixInfo _dataMatrix(BarryBarcode record) {
  final info = record.dm_info;
  final length = _count(
    record.dm_payload_length,
    4096,
    'Data Matrix payload length',
  );
  final count = info.sequence_count;
  final gs1 = _flag(info.gs1, 'Data Matrix GS1');
  if (!_inRange(info.rows, 8, 144) ||
      !_inRange(info.columns, 8, 144) ||
      !_inRange(info.eci, -1, 999999) ||
      !_inRange(info.corrected_codewords, 0, 2178) ||
      (info.macro != 0 && info.macro != 5 && info.macro != 6) ||
      !_inRange(info.fnc1_position, 0, 2) ||
      gs1 != (info.fnc1_position == 1) ||
      (info.fnc1_position == 2
          ? !(_inRange(info.application_indicator, 66, 91) ||
                _inRange(info.application_indicator, 98, 123) ||
                _inRange(info.application_indicator, 130, 229))
          : info.application_indicator != -1) ||
      !_zeroBasedSequence(info.sequence_index, count, 2, 16) ||
      (count == 0
          ? info.sequence_file_id != -1
          : !_inRange(info.sequence_file_id, 1, 64516))) {
    _bad('Data Matrix evidence');
  }
  return DataMatrixInfo(
    payloadBytes: _prefix(record.dm_payload, length),
    hasText: _flag(info.has_text, 'Data Matrix text'),
    rows: info.rows,
    columns: info.columns,
    eci: info.eci,
    gs1: gs1,
    correctedCodewords: info.corrected_codewords,
    macroKind: info.macro,
    sequenceIndex: info.sequence_index,
    sequenceCount: count,
    sequenceFileId: info.sequence_file_id,
    readerProgramming: _flag(
      info.reader_programming,
      'Data Matrix reader programming',
    ),
    fnc1Position: info.fnc1_position,
    applicationIndicator: info.application_indicator,
  );
}

Pdf417Info _pdf(BarryPdf417Info info) {
  final length = _count(info.payload_length, 4096, 'PDF417 payload length');
  final count = _count(info.eci_control_count, 928, 'PDF417 ECI count');
  final variant = switch (info.variant) {
    1 => Pdf417Variant.full,
    2 => Pdf417Variant.compact,
    3 => Pdf417Variant.micro,
    _ => _bad('PDF417 variant'),
  };
  final micro = variant == Pdf417Variant.micro;
  final level = info.error_correction_level;
  final parity = info.error_correction_codewords;
  final hasText = _flag(info.has_text, 'PDF417 text');
  if (!_inRange(info.corrected_codewords, 0, parity) ||
      parity <= 0 ||
      (micro
          ? level != -1 ||
                !_inRange(info.rows, 4, 44) ||
                !_inRange(info.columns, 1, 4)
          : !_inRange(level, 0, 8) ||
                parity != 2 << level ||
                !_inRange(info.rows, 3, 90) ||
                !_inRange(info.columns, 1, 30) ||
                !_inRange(info.rows * info.columns, parity + 2, 928))) {
    _bad('PDF417 layout');
  }
  return Pdf417Info(
    payloadBytes: _prefix(info.payload, length),
    hasText: hasText,
    variant: variant,
    subtype: micro ? Pdf417Subtype.microPdf417 : Pdf417Subtype.standard,
    rows: info.rows,
    columns: info.columns,
    errorCorrectionLevel: micro ? null : level,
    errorCorrectionCodewords: parity,
    correctedCodewords: info.corrected_codewords,
    eci: info.eci == -1 ? null : info.eci,
    eciControls: _pdfControls(
      info.eci_controls,
      count,
      length,
      info.eci,
      hasText,
    ),
    readerInitialization: _flag(
      info.reader_initialization,
      'PDF417 reader initialization',
    ),
    macroInfo: _pdfMacro(info),
  );
}

Iterable<Pdf417Eci> _pdfControls(
  Array<BarryPdf417ECI> controls,
  int count,
  int length,
  int charset,
  bool hasText,
) sync* {
  var previous = 0;
  var lastCharset = -1;
  for (var i = 0; i < count; i++) {
    final item = controls[i];
    final offset = item.offset;
    final assignment = item.assignment;
    final control = switch (item.control) {
      927 when assignment <= 899 => Pdf417EciControl.charset,
      926 when _inRange(assignment, 900, 810899) =>
        Pdf417EciControl.generalPurpose,
      925 when _inRange(assignment, 810900, 811799) =>
        Pdf417EciControl.userDefined,
      _ => _bad('PDF417 ECI control'),
    };
    if (!_inRange(offset, previous, length) ||
        (hasText &&
            (control != Pdf417EciControl.charset ||
                (assignment != 3 && assignment != 26)))) {
      _bad('PDF417 ECI transition');
    }
    previous = offset;
    if (control == Pdf417EciControl.charset) lastCharset = assignment;
    yield Pdf417Eci(offset: offset, assignment: assignment, control: control);
  }
  if (lastCharset != charset) _bad('PDF417 final charset');
}

Pdf417MacroInfo? _pdfMacro(BarryPdf417Info info) {
  final length = _count(
    info.macro_file_id_length,
    2784,
    'PDF417 Macro file ID length',
  );
  final count = _count(
    info.macro_optional_count,
    928,
    'PDF417 Macro optional count',
  );
  final index = info.macro_segment_index;
  final last = _flag(info.macro_last_segment, 'PDF417 Macro last segment');
  if (index == -1) {
    if (length != 0 || count != 0 || last) _bad('absent PDF417 Macro');
    return null;
  }
  if (!_inRange(index, 0, 99998) || length < 3 || length % 3 != 0) {
    _bad('PDF417 Macro segment');
  }
  final bytes = info.macro_file_id.elements;
  for (var i = 0; i < length; i++) {
    if (!_inRange(bytes[i], 48, i % 3 == 0 ? 56 : 57)) {
      _bad('PDF417 Macro file ID');
    }
  }
  final fields = Uint16List.sublistView(
    info.macro_optional_fields.elements,
    0,
    count,
  );
  if (fields.any((value) => value > 928)) _bad('PDF417 Macro codeword');
  return Pdf417MacroInfo(
    segmentIndex: index,
    fileId: String.fromCharCodes(bytes, 0, length),
    lastSegment: last,
    optionalFields: fields,
  );
}

AztecInfo _aztec(BarryAztecInfo info) {
  final length = _count(info.payload_length, 8192, 'Aztec payload length');
  final idLength = _count(
    info.sequence_id_length,
    8192 - length,
    'Aztec append ID length',
  );
  final count = _count(info.eci_count, 1664, 'Aztec ECI count');
  final compact = _flag(info.compact, 'Aztec compactness');
  final sequenceCount = info.sequence_count;
  if (!_inRange(info.layers, 1, compact ? 4 : 32) ||
      !_zeroBasedSequence(info.sequence_index, sequenceCount, 2, 26) ||
      (sequenceCount == 0 && idLength != 0)) {
    _bad('Aztec evidence');
  }
  final controls = info.eci_controls;
  // Payload and append ID occupy separate prefixes in one counted bank.
  final bytes = info.payload.elements;
  return AztecInfo(
    payloadBytes: Uint8List.sublistView(bytes, 0, length),
    hasText: _flag(info.has_text, 'Aztec text'),
    compact: compact,
    layers: info.layers,
    dataCodewords: info.data_codewords,
    correctedCodewords: info.corrected_codewords,
    modeCorrectedCodewords: info.mode_corrected_codewords,
    eciControls: _charsetControls(count, length, 999999, (i) {
      final item = controls[i];
      return (item.offset, item.assignment);
    }),
    gs1: _flag(info.gs1, 'Aztec GS1'),
    readerInitialization: _flag(
      info.reader_initialization,
      'Aztec reader initialization',
    ),
    sequenceIndex: info.sequence_index,
    sequenceCount: sequenceCount,
    sequenceIdBytes: Uint8List.sublistView(bytes, length, length + idLength),
  );
}

MaxiCodeInfo _maxiCode(BarryMaxiCodeInfo info, int textLength) {
  final length = _count(info.payload_length, 144, 'MaxiCode payload length');
  final count = _count(info.eci_count, 144, 'MaxiCode ECI count');
  final mode = info.mode;
  final postalLength = info.postal_code_length;
  final sequenceCount = info.sequence_count;
  final hasText = _flag(info.has_text, 'MaxiCode text');
  if (!_inRange(mode, 2, 6) ||
      textLength > 288 ||
      info.primary_corrected_codewords > 10 ||
      info.secondary_corrected_codewords > (mode == 5 ? 56 : 40) ||
      !_zeroBasedSequence(info.sequence_index, sequenceCount, 2, 8) ||
      (mode == 2
          ? !_inRange(postalLength, 1, 9)
          : postalLength != (mode == 3 ? 6 : 0))) {
    _bad('MaxiCode evidence');
  }
  String? postalCode, countryCode, serviceClass;
  if (mode <= 3) {
    final postal = _prefix(info.postal_code, postalLength);
    final country = info.country_code.elements;
    final service = info.service_class.elements;
    if (!(mode == 2 ? postal.every(_isDigit) : postal.every(_isMaxiPostcode)) ||
        !country.every(_isDigit) ||
        !service.every(_isDigit)) {
      _bad('MaxiCode carrier fields');
    }
    postalCode = String.fromCharCodes(postal);
    countryCode = String.fromCharCodes(country);
    serviceClass = String.fromCharCodes(service);
  }
  final controls = info.eci_controls;
  return MaxiCodeInfo(
    payloadBytes: _prefix(info.payload, length),
    hasText: hasText,
    mode: mode,
    postalCode: postalCode,
    countryCode: countryCode,
    serviceClass: serviceClass,
    primaryCorrectedCodewords: info.primary_corrected_codewords,
    secondaryCorrectedCodewords: info.secondary_corrected_codewords,
    eciControls: _charsetControls(count, length, 999999, (i) {
      final item = controls[i];
      final assignment = item.assignment;
      if (hasText && assignment != 3 && assignment != 26) {
        _bad('MaxiCode text ECI');
      }
      return (item.offset, assignment);
    }),
    sequenceIndex: info.sequence_index,
    sequenceCount: sequenceCount,
  );
}

DataBarInfo _dataBar(Pointer<BarryBarcode> record) {
  final checked = barry_barcode_data_bar(record);
  if (checked == nullptr) _bad('DataBar evidence');
  final info = checked.ref;
  final layout = switch (info.layout) {
    BARRY_DATABAR_OMNIDIRECTIONAL_OR_TRUNCATED =>
      DataBarLayout.omnidirectionalOrTruncated,
    BARRY_DATABAR_STACKED => DataBarLayout.stacked,
    BARRY_DATABAR_STACKED_OMNIDIRECTIONAL =>
      DataBarLayout.stackedOmnidirectional,
    BARRY_DATABAR_LIMITED => DataBarLayout.limited,
    BARRY_DATABAR_EXPANDED => DataBarLayout.expanded,
    BARRY_DATABAR_EXPANDED_STACKED => DataBarLayout.expandedStacked,
    BARRY_DATABAR_STACKED_UNSPECIFIED => DataBarLayout.stackedUnspecified,
    _ => _bad('DataBar layout'),
  };
  final linkage = switch (info.linkage) {
    BARRY_DATABAR_STANDALONE => DataBarLinkage.standalone,
    BARRY_DATABAR_LINKED_UNREAD => DataBarLinkage.linkedUnread,
    BARRY_DATABAR_CC_A => DataBarLinkage.ccA,
    BARRY_DATABAR_CC_B => DataBarLinkage.ccB,
    _ => _bad('DataBar linkage'),
  };
  final secondary = info.secondary_offset;
  return DataBarInfo(
    layout: layout,
    dataRows: info.data_rows,
    linkage: linkage,
    primaryLength: info.primary_length,
    // A verified empty secondary has a real offset at the end of the text.
    secondaryOffset: secondary == 0 ? null : secondary,
    extraPackets: _dataBarPackets(info),
  );
}

Iterable<DataBarPacket> _dataBarPackets(BarryDataBarInfo info) sync* {
  // The native validator checked each span against its counted byte bank.
  final count = info.packet_count;
  final spans = info.packets;
  final bytes = info.packet_bytes.elements;
  for (var i = 0; i < count; i++) {
    final span = spans[i];
    final offset = span.offset;
    yield DataBarPacket(
      identifier: switch (span.identifier) {
        BARRY_DATABAR_PACKET_E1 => DataBarPacketIdentifier.e1,
        BARRY_DATABAR_PACKET_E2 => DataBarPacketIdentifier.e2,
        _ => _bad('DataBar packet identifier'),
      },
      bytes: Uint8List.sublistView(bytes, offset, offset + span.length),
    );
  }
}

DotCodeInfo _dotCode(Pointer<BarryBarcode> record) {
  final checked = barry_barcode_dotcode(record);
  if (checked == nullptr) _bad('DotCode evidence');
  final info = checked.ref;
  final length = info.payload_length;
  final macro = info.macro_format.elements;
  final controls = info.eci_controls;
  final count = info.sequence_count;
  return DotCodeInfo(
    payloadBytes: _prefix(info.payload, length),
    hasText: info.has_text == 1,
    rows: info.rows,
    columns: info.columns,
    mask: info.mask,
    correctedCodewords: info.corrected_codewords,
    gs1: info.gs1 == 1,
    readerProgramming: info.reader_programming == 1,
    macroFormat: macro[0] == 0 ? null : String.fromCharCodes(macro),
    eciControls: Iterable.generate(info.eci_count, (i) {
      final item = controls[i];
      return EciTransition(offset: item.offset, assignment: item.assignment);
    }),
    // DotCode's present part number is one-based, unlike the other families.
    sequenceIndex: count == 0 ? null : info.sequence_index,
    sequenceCount: count == 0 ? null : count,
  );
}

HanXinInfo _hanXin(BarryHanXinInfo info) {
  final controls = info.eci_controls;
  return HanXinInfo(
    payloadBytes: _prefix(info.payload, info.payload_length),
    hasText: info.has_text == 1,
    version: info.version,
    level: info.level,
    mask: info.mask,
    correctedCodewords: info.corrected_codewords,
    gs1: info.gs1 == 1,
    eciControls: Iterable.generate(info.eci_count, (i) {
      final item = controls[i];
      return EciTransition(offset: item.offset, assignment: item.assignment);
    }),
  );
}

EanUpcInfo _eanUpc(Pointer<BarryBarcode> record, String text) {
  final checked = barry_barcode_ean_upc(record);
  if (checked == nullptr) _bad('EAN/UPC evidence');
  final info = checked.ref;
  final length = info.supplement_length;
  return EanUpcInfo(
    subtype: switch (info.subtype) {
      BARRY_EAN_UPC_EAN_13 => EanUpcSubtype.ean13,
      BARRY_EAN_UPC_EAN_8 => EanUpcSubtype.ean8,
      BARRY_EAN_UPC_UPC_A => EanUpcSubtype.upcA,
      BARRY_EAN_UPC_UPC_E => EanUpcSubtype.upcE,
      _ => _bad('EAN/UPC subtype'),
    },
    // The validated text is ASCII digits, so byte and string offsets coincide.
    supplement: length == 0 ? null : text.substring(text.length - length),
  );
}

ItfInfo _itf(Pointer<BarryBarcode> record) {
  final checked = barry_barcode_itf(record);
  if (checked == nullptr) _bad('ITF evidence');
  return ItfInfo(
    subtype: switch (checked.ref.subtype) {
      BARRY_ITF_STANDARD => ItfSubtype.standard,
      BARRY_ITF_IATA_2_OF_5 => ItfSubtype.iata2Of5,
      BARRY_ITF_ITF_14 => ItfSubtype.itf14,
      _ => _bad('ITF subtype'),
    },
  );
}

Iterable<EciTransition> _charsetControls(
  int count,
  int length,
  int maxAssignment,
  (int, int) Function(int) read,
) sync* {
  var previous = 0;
  for (var i = 0; i < count; i++) {
    final (offset, assignment) = read(i);
    if (!_inRange(offset, previous, length) || assignment > maxAssignment) {
      _bad('charset ECI transition');
    }
    previous = offset;
    yield EciTransition(offset: offset, assignment: assignment);
  }
}

// Borrow for conversion only; the model constructors detach all lists/bytes.
Uint8List _prefix(Array<Uint8> source, int count) =>
    Uint8List.sublistView(source.elements, 0, count);

String _text(Array<Uint8> source, int count) {
  if (count == 0) return '';
  final bytes = source.elements;
  try {
    final text = const Utf8Decoder().convert(bytes, 0, count);
    // The count includes NULs and a leading BOM, which Dart's decoder strips.
    return count >= 3 &&
            bytes[0] == 0xef &&
            bytes[1] == 0xbb &&
            bytes[2] == 0xbf
        ? '\ufeff$text'
        : text;
  } on FormatException {
    _bad('barcode UTF-8');
  }
}

bool _inRange(int value, int min, int max) => value >= min && value <= max;
bool _isDigit(int value) => _inRange(value, 48, 57);
bool _isMaxiPostcode(int value) =>
    value == 32 || _inRange(value, 34, 58) || _inRange(value, 65, 90);

bool _zeroBasedSequence(int index, int count, int min, int max) => count == 0
    ? index == -1
    : _inRange(count, min, max) && _inRange(index, 0, count - 1);

int _count(int value, int max, String field) {
  if (!_inRange(value, 0, max)) _bad(field);
  return value;
}

bool _flag(int value, String field) => switch (value) {
  0 => false,
  1 => true,
  _ => _bad(field),
};

Never _bad(String field) =>
    throw BarryException(BarryErrorCode.ownerFailed, 'Invalid native $field');
