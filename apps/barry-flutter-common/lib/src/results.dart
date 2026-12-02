// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';

import 'package:barry/barry.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'formats.dart';

String bytesHex(List<int> bytes) {
  const digits = '0123456789abcdef';
  final out = StringBuffer();
  for (final byte in bytes) {
    out..writeCharCode(digits.codeUnitAt(byte >> 4))
       ..writeCharCode(digits.codeUnitAt(byte & 15));
  }
  return out.toString();
}

/// Display escapes never replace the original clipboard or identity value.
String displayText(String text) {
  final out = StringBuffer();
  for (final code in text.runes) {
    if (code == 29) {
      out.write('<GS>');
    } else if (code < 32 || (code >= 127 && code <= 159) ||
        (code >= 0x202a && code <= 0x202e) || (code >= 0x2066 && code <= 0x2069) ||
        code == 0x200e || code == 0x200f || code == 0x061c || code == 0x2028 || code == 0x2029) {
      out.write(r'\u{');
      out.write(code.toRadixString(16).padLeft(2, '0'));
      out.write('}');
    } else if (code == 92) {
      out.write(r'\\');
    } else {
      out.writeCharCode(code);
    }
  }
  return out.toString();
}

String barcodeText(Barcode barcode) {
  final text = barcode.text;
  if (text == null) {
    final bytes = barcode.payloadBytes;
    return bytes == null ? 'Text unavailable' : 'Binary: ${bytesHex(bytes)}';
  }
  return text.isEmpty ? '(Empty text)' : displayText(text);
}

/// Exact typed content, independent of fitted pose, frame and correction count.
/// A structured encoding separates delimiters and null values from literal data.
String barcodeIdentity(Barcode barcode) {
  final bar = barcode.dataBarInfo;
  final dot = barcode.dotcodeInfo;
  final hanXin = barcode.hanXinInfo;
  final bytes = barcode.payloadBytes;
  return jsonEncode([
    barcode.symbology.name, bytes == null ? barcode.text : bytesHex(bytes),
    barcode.eanUpcInfo?.subtype.name, barcode.itfInfo?.subtype.name,
    barcode.qrInfo?.subtype.name, barcode.pdf417Info?.subtype.name,
    if (bar != null) [bar.linkage.name, bar.primaryLength, bar.secondaryOffset,
      for (final packet in bar.extraPackets) [packet.identifier.name, bytesHex(packet.bytes)]],
    if (dot != null) [dot.gs1, dot.readerProgramming, dot.macroFormat,
      dot.sequenceIndex, dot.sequenceCount,
      for (final eci in dot.eciControls) [eci.offset, eci.assignment]],
    if (hanXin != null) [hanXin.gs1, hanXin.hasText,
      for (final eci in hanXin.eciControls) [eci.offset, eci.assignment]],
  ]);
}

String resultStatus({required LocalizationStop stop, required double elapsedMs,
    required ExecutionInfo execution, double? localizationMs}) {
  final reason = switch (stop) {
    LocalizationStop.complete => 'Complete',
    LocalizationStop.deadline => 'Partial — deadline reached',
    LocalizationStop.regionLimit => 'Partial — region limit',
    LocalizationStop.workLimit => 'Partial — work limit',
  };
  return '$reason · API ${elapsedMs.toStringAsFixed(2)} ms'
      '${localizationMs == null ? '' : ' · Localization ${localizationMs.toStringAsFixed(2)} ms'}'
      '\nParticipants ${execution.participantsUsed} used, ${execution.peakParticipants} peak, '
      'limit ${execution.participantLimit} · ${execution.availableCpus} available CPUs · ${execution.poolHelpers} helpers';
}

String _eci(EciTransition eci) =>
    'Byte ${eci.offset}: ${eci.assignment}${eci is Pdf417Eci ? ' (${eci.control.name})' : ''}';

/// Format-specific metadata; no sequence assembly or command interpretation.
Map<String, Object?> barcodeDetails(Barcode barcode) {
  final data = <String, Object?>{
    'Family': symbologyLabel(barcode.symbology), 'Votes': barcode.votes,
    'Scanlines': barcode.scanlines, 'Fit error': barcode.fitError,
    'Bounds (right/bottom exclusive)': '${barcode.left}, ${barcode.top} — ${barcode.right}, ${barcode.bottom}',
    'Fitted corners': barcode.corners.map((v) => v.toStringAsFixed(2)).join(', '),
  };
  if (barcode.eanUpcInfo case final x?) {
    data.addAll({'Subtype': subtypeLabel(x.subtype), 'Supplement': x.supplement});
  }
  if (barcode.itfInfo case final x?) data['Subtype'] = subtypeLabel(x.subtype);
  if (barcode.qrInfo case final x?) {
    data.addAll({'Model': subtypeLabel(x.subtype), 'Version': x.version,
      'Error correction': x.errorCorrection.name, 'Mask': x.mask,
      'Corrected codewords': x.correctedCodewords, 'FNC1': x.fnc1,
      'Application indicator': x.applicationIndicator, 'Append index': x.sequenceIndex,
      'Append count': x.sequenceCount, 'Append parity': x.sequenceParity});
  }
  if (barcode.dataMatrixInfo case final x?) {
    data.addAll({'Rows × columns': '${x.rows} × ${x.columns}', 'ECI': x.eci,
      'GS1': x.gs1, 'Corrected codewords': x.correctedCodewords, 'Macro': x.macroKind,
      'Append index': x.sequenceIndex, 'Append count': x.sequenceCount,
      'Append file ID': x.sequenceFileId, 'Reader programming data': x.readerProgramming,
      'FNC1 position': x.fnc1Position, 'Application indicator': x.applicationIndicator});
  }
  if (barcode.pdf417Info case final x?) {
    data.addAll({'Variant': switch (x.variant) {
        Pdf417Variant.full => 'Full PDF417', Pdf417Variant.compact => 'Compact PDF417',
        Pdf417Variant.micro => 'MicroPDF417',
      }, 'Rows × columns': '${x.rows} × ${x.columns}',
      'Error correction level': x.errorCorrectionLevel,
      'Error correction codewords': x.errorCorrectionCodewords,
      'Corrected codewords': x.correctedCodewords, 'ECI': x.eci,
      'Reader initialization data': x.readerInitialization});
    for (final (index, control) in x.eciControls.indexed) {
      data['ECI control ${index + 1}'] = _eci(control);
    }
    if (x.macroInfo case final macro?) {
      data.addAll({'Macro segment index': macro.segmentIndex, 'Macro file ID': displayText(macro.fileId),
        'Macro last segment': macro.lastSegment, 'Macro optional fields': macro.optionalFields.join(', ')});
    }
  }
  if (barcode.aztecInfo case final x?) {
    data.addAll({'Compact': x.compact, 'Layers': x.layers, 'Data codewords': x.dataCodewords,
      'Corrected codewords': x.correctedCodewords, 'Mode corrected codewords': x.modeCorrectedCodewords,
      'GS1': x.gs1, 'Reader initialization data': x.readerInitialization,
      'Append index': x.sequenceIndex, 'Append count': x.sequenceCount,
      'Append ID (${x.sequenceIdBytes.length} bytes)': bytesHex(x.sequenceIdBytes)});
    for (final (index, control) in x.eciControls.indexed) {
      data['ECI control ${index + 1}'] = _eci(control);
    }
  }
  if (barcode.maxicodeInfo case final x?) {
    data.addAll({'Mode': x.mode == 6 ? '6 — Scanner programming data' : x.mode,
      'Postal code': x.postalCode == null ? null : '[${displayText(x.postalCode!)}]',
      'Country code': x.countryCode, 'Service class': x.serviceClass,
      'Primary corrected codewords': x.primaryCorrectedCodewords,
      'Secondary corrected codewords': x.secondaryCorrectedCodewords,
      'Append index (zero-based)': x.sequenceIndex, 'Append count': x.sequenceCount});
    for (final (index, control) in x.eciControls.indexed) {
      data['ECI control ${index + 1}'] = _eci(control);
    }
  }
  if (barcode.dataBarInfo case final x?) {
    data.addAll({'Layout': switch (x.layout) {
      DataBarLayout.omnidirectionalOrTruncated => 'Omnidirectional or Truncated',
      DataBarLayout.stackedUnspecified => 'Stacked unspecified',
      DataBarLayout.stacked => 'Stacked',
      DataBarLayout.stackedOmnidirectional => 'Stacked Omnidirectional',
      DataBarLayout.limited => 'Limited', DataBarLayout.expanded => 'Expanded',
      DataBarLayout.expandedStacked => 'Expanded Stacked',
    }, 'Primary data rows': x.dataRows, 'Linkage': switch (x.linkage) {
      DataBarLinkage.standalone => 'Standalone',
      DataBarLinkage.linkedUnread => 'Linked component unread — primary only',
      DataBarLinkage.ccA => 'CC-A', DataBarLinkage.ccB => 'CC-B',
    }, 'Primary length (bytes)': x.primaryLength, 'Secondary offset (bytes)': x.secondaryOffset});
    for (final (index, packet) in x.extraPackets.indexed) {
      final identifier = packet.identifier == DataBarPacketIdentifier.e1 ? ']e1' : ']e2';
      data['Packet ${index + 1} ($identifier, ${packet.bytes.length} bytes)'] = bytesHex(packet.bytes);
    }
  }
  if (barcode.dotcodeInfo case final x?) {
    data.addAll({'Rows × columns': '${x.rows} × ${x.columns}', 'Mask': x.mask,
      'Corrected codewords': x.correctedCodewords, 'GS1': x.gs1,
      'Reader programming data': x.readerProgramming, 'Macro': x.macroFormat,
      'Append index (one-based)': x.sequenceIndex, 'Append count': x.sequenceCount});
    for (final (index, control) in x.eciControls.indexed) {
      data['ECI control ${index + 1}'] = _eci(control);
    }
  }
  if (barcode.hanXinInfo case final x?) {
    data.addAll({'Version': x.version, 'Error correction level': x.level,
      'Mask': x.mask, 'Corrected codewords': x.correctedCodewords, 'GS1': x.gs1});
    for (final (index, control) in x.eciControls.indexed) {
      data['ECI control ${index + 1}'] = _eci(control);
    }
  }
  return data;
}

class BarcodeDetailsView extends StatelessWidget {
  const BarcodeDetailsView({super.key, required this.barcode});
  final Barcode barcode;

  @override
  Widget build(BuildContext context) {
    final text = barcode.text;
    final bytes = barcode.payloadBytes;
    final hexBytes = bytes ?? (text == null ? null : utf8.encode(text));
    final hex = hexBytes == null ? null : bytesHex(hexBytes);
    final fields = barcodeDetails(barcode);
    final title = Theme.of(context).textTheme.titleSmall;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('Text', style: title),
      SelectableText(text == null ? 'Unavailable' : text.isEmpty ? '(Empty text)' : displayText(text)),
      const SizedBox(height: 8),
      if (hex != null) ...[
        Text(bytes == null ? 'UTF-8 text representation (${hexBytes!.length} bytes; not scanner bytes)'
          : 'Scanner-supplied bytes (${bytes.length})', style: title),
        SelectableText(hex.isEmpty ? '(Zero bytes)' : hex),
      ],
      Wrap(spacing: 8, children: [
        TextButton(onPressed: text == null ? null : () => Clipboard.setData(ClipboardData(text: text)),
          child: const Text('Copy Text')),
        TextButton(onPressed: hex == null ? null : () => Clipboard.setData(ClipboardData(text: hex)),
          child: Text(bytes == null ? 'Copy Hex (UTF-8 text)' : 'Copy Hex (scanner bytes)')),
        TextButton(onPressed: () => Clipboard.setData(ClipboardData(text:
          fields.entries.map((e) => '${e.key}: ${e.value ?? 'Not present'}').join('\n'))),
          child: const Text('Copy Details')),
      ]),
      const SizedBox(height: 8),
      for (final field in fields.entries) SelectableText('${field.key}: ${field.value ?? 'Not present'}'),
    ]);
  }
}
