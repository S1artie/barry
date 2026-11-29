// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:material_ui/material_ui.dart';

/// Edits a source deadline in milliseconds; the parent owns the draft value.
class CameraDeadlineSlider extends StatelessWidget {
  const CameraDeadlineSlider({
    super.key,
    required this.valueMs,
    required this.onChanged,
    this.label = 'Camera deadline',
  });

  static const int minMs = 50;
  static const int maxMs = 1000;
  static const int stepMs = 50;
  static const int defaultMs = 200;

  final int valueMs;
  final ValueChanged<int> onChanged;
  final String label;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text('$label: $valueMs ms'),
      Slider(
        value: valueMs.toDouble(),
        min: minMs.toDouble(),
        max: maxMs.toDouble(),
        divisions: (maxMs - minMs) ~/ stepMs,
        label: '$valueMs ms',
        semanticFormatterCallback: (value) => '$label: ${value.round()} milliseconds',
        onChanged: (value) => onChanged(value.round()),
      ),
    ],
  );
}
