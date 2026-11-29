// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:material_ui/material_ui.dart';

// The source logo's opaque background is exact sRGB white.
const _logoBackground = Color(0xffffffff);

class BarryLogo extends StatelessWidget {
  const BarryLogo({super.key, required this.height});

  final double height;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: BoxDecoration(
      color: _logoBackground,
      borderRadius: BorderRadius.circular(8),
    ),
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Image.asset(
        'assets/barry-logo.png',
        package: 'barry_flutter_common',
        height: height,
        width: height * 600 / 396,
        fit: BoxFit.contain,
        excludeFromSemantics: true,
      ),
    ),
  );
}

ThemeData barryAppTheme(Brightness brightness) {
  final colors = ColorScheme.fromSeed(
    seedColor: const Color(0xffdc6300),
    brightness: brightness,
  );
  final appColors = brightness == Brightness.light
      ? colors.copyWith(surface: _logoBackground)
      : colors;
  return ThemeData(
    colorScheme: appColors,
    scaffoldBackgroundColor: appColors.surface,
    dividerTheme: DividerThemeData(color: appColors.outlineVariant, thickness: 1),
    cardTheme: CardThemeData(
      color: appColors.surfaceContainerLow,
      elevation: 0,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
  );
}
