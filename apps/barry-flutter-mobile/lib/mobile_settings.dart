// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Only options are persisted, under an app-specific key; never the scan history.
final class MobileSettings {
  MobileSettings({
    SymbologySelection? formats,
    this.budgetMs = CameraDeadlineSlider.defaultMs,
    this.maxRegions = 32,
    this.participants = 0,
    this.haptics = true,
  }) : formats = formats ?? defaultFormats();

  final SymbologySelection formats;
  final int budgetMs, maxRegions, participants;
  final bool haptics;

  MobileSettings copyWith({
    SymbologySelection? formats,
    int? budgetMs,
    int? maxRegions,
    int? participants,
    bool? haptics,
  }) => MobileSettings(
    formats: formats ?? this.formats,
    budgetMs: budgetMs ?? this.budgetMs,
    maxRegions: maxRegions ?? this.maxRegions,
    participants: participants ?? this.participants,
    haptics: haptics ?? this.haptics,
  );

  ScanOptions get scanOptions => ScanOptions(
    symbologies: formats,
    budgetMs: budgetMs,
    maxRegions: maxRegions,
  );

  String encode() => jsonEncode({
    'formats': formats.enabled.map((family) => family.name).toList(),
    'retail': _names(formats.eanUpc?.subtypes ?? EanUpcSubtype.values),
    'supplement': (formats.eanUpc?.supplement ?? SupplementPolicy.ignore).name,
    'itf': _names(formats.itf?.subtypes ?? ItfSubtype.values),
    'minLength': formats.itf?.minLength ?? 0,
    'maxLength': formats.itf?.maxLength,
    'qr': _names(formats.qrSubtypes ?? QrSubtype.values),
    'pdf417': _names(formats.pdf417Subtypes ?? Pdf417Subtype.values),
    'dataBar': _names(formats.dataBarSubtypes ?? DataBarSubtype.values),
    'dataBarReadLinkedComponent': formats.dataBarReadLinkedComponent,
    'budgetMs': budgetMs,
    'maxRegions': maxRegions,
    'participants': participants,
    'haptics': haptics,
  });

  static List<String> _names(Iterable<Enum> values) =>
      values.map((value) => value.name).toList();

  static MobileSettings decode(String source, {required int deviceCpus}) {
    final data = jsonDecode(source) as Map<String, dynamic>;
    Set<T> selection<T extends Enum>(List<T> choices, String key) =>
        (data[key] as List<dynamic>)
            .map((name) => choices.byName(name as String))
            .toSet();

    final minimum = data['minLength'] as int;
    final maximum = data['maxLength'] as int?;
    final budget = data['budgetMs'] as int;
    final regions = data['maxRegions'] as int;
    final participants = data['participants'] as int;
    if (minimum < 0 ||
        minimum > 0x7fffffff ||
        (maximum != null && (maximum < minimum || maximum > 0x7fffffff)) ||
        budget < CameraDeadlineSlider.minMs ||
        budget > CameraDeadlineSlider.maxMs ||
        budget % CameraDeadlineSlider.stepMs != 0 ||
        regions < 1 ||
        regions > 128 ||
        participants < 0) {
      throw const FormatException('Saved scanner options are out of range.');
    }
    return MobileSettings(
      formats: SymbologySelection(
        enabled: selection(Symbology.values, 'formats'),
        eanUpc: EanUpcOptions(
          subtypes: selection(EanUpcSubtype.values, 'retail'),
          supplement: SupplementPolicy.values.byName(data['supplement'] as String),
        ),
        itf: ItfOptions(
          subtypes: selection(ItfSubtype.values, 'itf'),
          minLength: minimum,
          maxLength: maximum,
        ),
        qrSubtypes: selection(QrSubtype.values, 'qr'),
        pdf417Subtypes: selection(Pdf417Subtype.values, 'pdf417'),
        dataBarSubtypes: selection(DataBarSubtype.values, 'dataBar'),
        dataBarReadLinkedComponent: data.containsKey('dataBarReadLinkedComponent')
            ? data['dataBarReadLinkedComponent'] as bool
            : true,
      ),
      budgetMs: budget,
      maxRegions: regions,
      // A device may expose fewer CPUs than one that supplied a settings backup.
      participants: participants <= deviceCpus ? participants : 0,
      haptics: data['haptics'] as bool,
    );
  }
}

final class MobileSettingsStore {
  const MobileSettingsStore();

  static const _key = 'de.firehead.barry.flutter.mobile.settings.v1';

  Future<MobileSettings> load(int deviceCpus) async {
    final preferences = await SharedPreferences.getInstance();
    final source = preferences.getString(_key);
    return source == null
        ? MobileSettings()
        : MobileSettings.decode(source, deviceCpus: deviceCpus);
  }

  Future<void> save(MobileSettings settings) async {
    final preferences = await SharedPreferences.getInstance();
    if (!await preferences.setString(_key, settings.encode())) {
      throw StateError('The device did not save the scanner options.');
    }
  }
}
