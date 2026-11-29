// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:material_ui/material_ui.dart';

import 'workbench_screen.dart';

void main() => runApp(const BarryWorkbenchApp());

class BarryWorkbenchApp extends StatelessWidget {
  const BarryWorkbenchApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Barry Workbench',
    theme: barryAppTheme(Brightness.light),
    darkTheme: barryAppTheme(Brightness.dark),
    home: const WorkbenchScreen(),
  );
}
