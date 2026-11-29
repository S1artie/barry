// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

Future<String> decodeNativeNotices(Uint8List bytes) => compute(_decode, bytes);

String _decode(Uint8List bytes) {
  if (bytes.length < 18 || bytes[0] != 0x1f || bytes[1] != 0x8b || bytes[2] != 8) {
    throw const FormatException('Expected a gzip-compressed Flutter notice aggregate');
  }
  return utf8.decode(gzip.decode(bytes));
}
