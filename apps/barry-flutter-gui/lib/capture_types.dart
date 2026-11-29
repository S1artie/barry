// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:barry/barry.dart';
import 'package:flutter/widgets.dart';

final class CameraDevice {
  const CameraDevice(this.id, this.label);

  final String id;
  final String label;
}

/// Admits a frame by calling `read` synchronously, only inside the callback.
/// Not calling it skips pixel conversion (and canvas readback on web).
/// The returned GrayFrame owns the pixels; it can outlive this callback.
typedef CameraFrameCallback = void Function(GrayFrame Function() read);

abstract interface class CameraFeed {
  /// The unannotated live source, not the coordinate space for scan results.
  Widget get preview;

  /// Stops capture and releases the device; safe to call again.
  Future<void> close();
}
