// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:isolate';
import 'dart:typed_data';

import 'still_codec.dart';

Future<StillRaster> normalizeRaster(Uint8List encoded, int generation) =>
    Isolate.run(() => decodeStillGray(encoded), debugName: 'barry-still');
