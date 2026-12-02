// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:barry/barry.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

String symbologyLabel(Symbology value) => switch (value) {
  Symbology.code128 => 'Code 128', Symbology.code39 => 'Code 39',
  Symbology.code93 => 'Code 93', Symbology.qrCode => 'QR Code',
  Symbology.dataMatrix => 'Data Matrix', Symbology.pdf417 => 'PDF417',
  Symbology.aztec => 'Aztec Code', Symbology.maxicode => 'MaxiCode',
  Symbology.gs1DataBar => 'GS1 DataBar', Symbology.dotCode => 'DotCode',
  Symbology.eanUpc => 'EAN/UPC', Symbology.itf => 'ITF',
  Symbology.hanXin => 'Han Xin Code',
};

String subtypeLabel(Enum value) => switch (value) {
  EanUpcSubtype.ean13 => 'EAN-13', EanUpcSubtype.ean8 => 'EAN-8',
  EanUpcSubtype.upcA => 'UPC-A', EanUpcSubtype.upcE => 'UPC-E',
  ItfSubtype.standard => 'Standard ITF', ItfSubtype.iata2Of5 => 'IATA 2 of 5',
  ItfSubtype.itf14 => 'ITF-14', QrSubtype.model1 => 'Model 1',
  QrSubtype.model2 => 'Model 2', QrSubtype.microQr => 'Micro QR',
  Pdf417Subtype.standard => 'Standard PDF417 (Full and Compact)',
  Pdf417Subtype.microPdf417 => 'MicroPDF417',
  DataBarSubtype.omnidirectional => 'Omnidirectional', DataBarSubtype.truncated => 'Truncated',
  DataBarSubtype.stacked => 'Stacked', DataBarSubtype.stackedOmnidirectional => 'Stacked Omnidirectional',
  DataBarSubtype.limited => 'Limited', DataBarSubtype.expanded => 'Expanded',
  DataBarSubtype.expandedStacked => 'Expanded Stacked',
  SupplementPolicy.ignore => 'Ignore', SupplementPolicy.readIfFound => 'Read if found',
  SupplementPolicy.require2 => 'Require 2 digits', SupplementPolicy.require5 => 'Require 5 digits',
  SupplementPolicy.require2Or5 => 'Require 2 or 5 digits',
  _ => value.name,
};

/// Fresh options for all current families and subtypes.
SymbologySelection defaultFormats() => SymbologySelection(
  enabled: Symbology.values.toSet(),
  eanUpc: EanUpcOptions(subtypes: EanUpcSubtype.values.toSet()),
  itf: ItfOptions(subtypes: ItfSubtype.values.toSet()),
  qrSubtypes: QrSubtype.values.toSet(), pdf417Subtypes: Pdf417Subtype.values.toSet(),
  dataBarSubtypes: DataBarSubtype.values.toSet());

/// Edit typed options without conflating null (all subtypes) and empty (none).
class FormatEditor extends StatefulWidget {
  const FormatEditor({super.key, required this.initial, required this.onChanged,
    this.onValidityChanged});
  final SymbologySelection initial;
  final ValueChanged<SymbologySelection> onChanged;
  final ValueChanged<bool>? onValidityChanged;

  @override
  State<FormatEditor> createState() => _FormatEditorState();
}

class _FormatEditorState extends State<FormatEditor> {
  late SymbologySelection _value;
  final _minimum = TextEditingController();
  final _maximum = TextEditingController();
  String? _lengthError;

  @override
  void initState() {
    super.initState();
    _reset(widget.initial);
  }

  @override
  void didUpdateWidget(covariant FormatEditor oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.initial, widget.initial) &&
        !identical(widget.initial, _value)) {
      _reset(widget.initial);
    }
  }

  void _reset(SymbologySelection value) {
    _value = value;
    final min = value.itf?.minLength ?? 0;
    _minimum.text = min == 0 ? '' : '$min';
    _maximum.text = value.itf?.maxLength?.toString() ?? '';
    _lengthError = null;
  }

  @override
  void dispose() {
    _minimum.dispose();
    _maximum.dispose();
    super.dispose();
  }

  void _change({Set<Symbology>? enabled, EanUpcOptions? retail, ItfOptions? itf,
    Set<QrSubtype>? qr, Set<Pdf417Subtype>? pdf, Set<DataBarSubtype>? dataBar,
    bool? dataBarReadLinkedComponent}) {
    setState(() => _value = SymbologySelection(enabled: enabled ?? _value.enabled,
      eanUpc: retail ?? _value.eanUpc, itf: itf ?? _value.itf,
      qrSubtypes: qr ?? _value.qrSubtypes, pdf417Subtypes: pdf ?? _value.pdf417Subtypes,
      dataBarSubtypes: dataBar ?? _value.dataBarSubtypes,
      dataBarReadLinkedComponent: dataBarReadLinkedComponent ?? _value.dataBarReadLinkedComponent));
    widget.onChanged(_value);
    widget.onValidityChanged?.call(_lengthError == null || !_value.enabled.contains(Symbology.itf));
  }

  static Set<T> _toggle<T>(Set<T> source, T value, bool selected) =>
      selected ? {...source, value} : ({...source}..remove(value));

  void _lengths() {
    final min = _minimum.text.isEmpty ? 0 : int.tryParse(_minimum.text);
    final max = _maximum.text.isEmpty ? null : int.tryParse(_maximum.text);
    if (min == null || min > 0x7fffffff ||
        (_maximum.text.isNotEmpty && (max == null || max > 0x7fffffff || max < min))) {
      setState(() => _lengthError = 'Enter an inclusive range (maximum ≥ minimum).');
      widget.onValidityChanged?.call(false);
      return;
    }
    setState(() => _lengthError = null);
    _change(itf: ItfOptions(subtypes: _value.itf?.subtypes, minLength: min, maxLength: max));
  }

  Iterable<Widget> _children<T extends Enum>(List<T> choices, Set<T>? configured,
      bool enabled, ValueChanged<Set<T>> onChanged) sync* {
    final set = configured ?? choices.toSet();
    for (final value in choices) {
      yield CheckboxListTile(dense: true, title: Text(subtypeLabel(value)),
        value: set.contains(value), onChanged: enabled
            ? (checked) => onChanged(_toggle(set, value, checked!)) : null);
    }
  }

  List<Widget> _options(Symbology family, bool enabled) => switch (family) {
    Symbology.eanUpc => [
      ..._children(EanUpcSubtype.values, _value.eanUpc?.subtypes, enabled,
        (choices) => _change(retail: EanUpcOptions(subtypes: choices,
            supplement: _value.eanUpc?.supplement ?? SupplementPolicy.ignore))),
      ListTile(title: const Text('Supplements (decode only)'), subtitle: DropdownButton<SupplementPolicy>(
        isExpanded: true, value: _value.eanUpc?.supplement ?? SupplementPolicy.ignore,
        items: [for (final value in SupplementPolicy.values)
          DropdownMenuItem(value: value, child: Text(subtypeLabel(value)))],
        onChanged: enabled ? (value) => _change(retail: EanUpcOptions(
          subtypes: _value.eanUpc?.subtypes, supplement: value!)) : null)),
    ],
    Symbology.itf => [
      ..._children(ItfSubtype.values, _value.itf?.subtypes, enabled, (choices) =>
        _change(itf: ItfOptions(subtypes: choices, minLength: _value.itf?.minLength ?? 0,
          maxLength: _value.itf?.maxLength))),
      Padding(padding: const EdgeInsets.symmetric(horizontal: 16), child: Column(children: [
        TextField(controller: _minimum, enabled: enabled, keyboardType: TextInputType.number,
          inputFormatters: [FilteringTextInputFormatter.digitsOnly], onChanged: (_) => _lengths(),
          decoration: const InputDecoration(labelText: 'Minimum digits', hintText: '0')),
        TextField(controller: _maximum, enabled: enabled, keyboardType: TextInputType.number,
          inputFormatters: [FilteringTextInputFormatter.digitsOnly], onChanged: (_) => _lengths(),
          decoration: InputDecoration(labelText: 'Maximum digits', hintText: 'No limit',
            errorText: enabled ? _lengthError : null)),
      ])),
    ],
    Symbology.qrCode => _children(QrSubtype.values, _value.qrSubtypes, enabled,
      (choices) => _change(qr: choices)).toList(),
    Symbology.pdf417 => _children(Pdf417Subtype.values, _value.pdf417Subtypes, enabled,
      (choices) => _change(pdf: choices)).toList(),
    Symbology.gs1DataBar => [
      ..._children(DataBarSubtype.values, _value.dataBarSubtypes, enabled,
        (choices) => _change(dataBar: choices)),
      CheckboxListTile(dense: true, title: const Text('Read linked component'),
        value: _value.dataBarReadLinkedComponent,
        onChanged: enabled ? (checked) => _change(dataBarReadLinkedComponent: checked!) : null),
      const ListTile(dense: true, subtitle: Text('Single-row choices both admit an ambiguous single row; '
        'stacked choices both admit an unspecified stacked-14 read.')),
    ],
    _ => const [],
  };

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
    Wrap(children: [
      TextButton(onPressed: () => _change(enabled: Symbology.values.toSet()), child: const Text('Select all families')),
      TextButton(onPressed: () => _change(enabled: {}), child: const Text('Deselect all')),
    ]),
    for (final family in Symbology.values) ...[
      CheckboxListTile(title: Text(symbologyLabel(family)), value: _value.enabled.contains(family),
        onChanged: (selected) => _change(enabled: _toggle(_value.enabled, family, selected!))),
      Padding(padding: const EdgeInsetsDirectional.only(start: 22),
        child: Column(children: _options(family, _value.enabled.contains(family)))),
    ],
  ]);
}
