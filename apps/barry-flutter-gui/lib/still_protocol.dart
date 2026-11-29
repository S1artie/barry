// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:js_interop';

@JS()
extension type StillRequest._(JSObject _) implements JSObject {
  external factory StillRequest({required int generation, required JSArrayBuffer bytes});
  external int get generation;
  external JSArrayBuffer get bytes;
}

@JS()
extension type StillReply._(JSObject _) implements JSObject {
  external factory StillReply({
    required int generation,
    int width,
    int height,
    JSArrayBuffer bytes,
    String error,
  });
  external int get generation;
  external int get width;
  external int get height;
  external JSArrayBuffer get bytes;
  external String? get error;
}
