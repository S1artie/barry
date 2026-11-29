// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'model.dart';

enum Operation { scanGray, findRegionsGray, decodeRegionsGray }

abstract interface class ScannerBackend {
  /// Sample the underlying original-entry clock. The unit is backend-specific.
  double now();

  /// Validate/serialize and snapshot exactly the accepted input before returning.
  /// Complete only after copying the result and checking the final Dart deadline.
  Future<ScanResult> submit(
    Operation operation,
    GrayFrame frame,
    ScanControls options,
    List<RegionInput>? regions,
    double entry,
  );

  /// Stop admission, drain queued work and release the backend exactly once.
  Future<void> close();
}
