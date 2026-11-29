// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:js_interop';

import 'package:barry_flutter_gui/still_codec.dart';
import 'package:barry_flutter_gui/still_protocol.dart';
import 'package:web/web.dart' as web;


void main() {
  final worker = globalContext as web.DedicatedWorkerGlobalScope;
  worker.onmessage = ((web.MessageEvent event) {
    final request = event.data as StillRequest;
    final generation = request.generation;
    try {
      final raster = decodeStillGray(request.bytes.toDart.asUint8List());
      final buffer = raster.bytes.buffer.toJS;
      worker.postMessage(
        StillReply(
          generation: generation,
          width: raster.width,
          height: raster.height,
          bytes: buffer,
        ),
        [buffer].toJS,
      );
    } catch (error) {
      worker.postMessage(StillReply(generation: generation, error: '$error'));
    }
  }).toJS;
}
