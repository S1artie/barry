// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:js_interop';
import 'dart:typed_data';

import 'package:web/web.dart' as web;

import 'still_codec.dart';
import 'still_protocol.dart';

@JS()
extension type _TransferBytes._(JSUint8Array _) implements JSUint8Array {
  external _TransferBytes slice();
  external JSArrayBuffer get buffer;
}

Future<StillRaster> normalizeRaster(Uint8List encoded, int generation) async {
  final url = Uri.parse(web.document.baseURI).resolve('still_worker.js');
  final worker = web.Worker(url.toString().toJS);
  final result = Completer<StillRaster>();
  try {
    worker.onmessage = ((web.MessageEvent event) {
      if (result.isCompleted) return;
      try {
        final reply = event.data as StillReply;
        if (reply.generation != generation) {
          throw StateError('Image worker returned a mismatched generation.');
        }
        final error = reply.error;
        if (error != null) throw FormatException(error);
        result.complete((
          bytes: reply.bytes.toDart.asUint8List(),
          width: reply.width,
          height: reply.height,
        ));
      } catch (error, stack) {
        result.completeError(error, stack);
      }
    }).toJS;
    worker.onerror = ((web.Event event) {
      if (!result.isCompleted) {
        result.completeError(StateError(
          'Could not load or run the local image worker at $url. '
          'Prepare the worker before building or running the web app.',
        ));
      }
    }).toJS;
    worker.onmessageerror = ((web.Event event) {
      if (!result.isCompleted) {
        result.completeError(StateError('Could not read the local image worker reply.'));
      }
    }).toJS;

    // Transfer just this view's contents, without detaching the caller's bytes.
    final buffer = (encoded.toJS as _TransferBytes).slice().buffer;
    worker.postMessage(
      StillRequest(generation: generation, bytes: buffer),
      [buffer].toJS,
    );
    return await result.future;
  } finally {
    worker.terminate();
  }
}
