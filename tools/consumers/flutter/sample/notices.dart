// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'notice_hashes.dart';

const _flutter = 'Flutter and packages';

// The standard web LicensePage reads NOTICES with cache: false at first
// opening. Keep that exact aggregate too, independent of Flutter's cache.
Future<Map<String, String>> preloadNotices(AssetBundle bundle, {bool web = kIsWeb}) async {
  final documents = <String, String>{};
  for (final file in noticeHashes.keys) {
    final path = 'packages/barry/$file';
    try {
      final bytes = Uint8List.sublistView(await bundle.load(path));
      if (sha256.convert(bytes).toString() != noticeHashes[file]) {
        throw const FormatException('wrong SHA-256');
      }
      documents[file] = utf8.decode(bytes);
    } catch (error) {
      throw FormatException('Could not prepare $path: $error');
    }
  }
  if (web) {
    try {
      final text = await bundle.loadString('NOTICES', cache: false);
      if (text.trimLeft().isEmpty || text.trimLeft().startsWith('<')) {
        throw const FormatException('expected Flutter notices');
      }
      documents[_flutter] = text;
    } catch (error) {
      throw FormatException('Could not prepare NOTICES: $error');
    }
  }
  return documents;
}

class NoticeButtons extends StatelessWidget {
  const NoticeButtons(this.documents, {super.key});

  final Map<String, String> documents;

  @override
  Widget build(BuildContext context) => Wrap(
    children: [
      for (final entry in documents.entries)
        TextButton(
          onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (_) => Scaffold(
              appBar: AppBar(title: Text(entry.key)),
              body: entry.key == _flutter
                  ? _FlutterAggregate(entry.value)
                  : SingleChildScrollView(
                      padding: const EdgeInsets.all(16),
                      child: SelectionArea(child: Text(entry.value)),
                    ),
            ),
          )),
          child: Text(entry.key),
        ),
      if (!documents.containsKey(_flutter))
        TextButton(
          onPressed: () => showLicensePage(context: context),
          child: const Text(_flutter),
        ),
    ],
  );
}

// Keep Flutter's much larger web aggregate scrollable without laying out the
// entire file at once. Each section retains its original line terminators.
class _FlutterAggregate extends StatelessWidget {
  const _FlutterAggregate(this.text);
  final String text;

  @override
  Widget build(BuildContext context) {
    final starts = [0, ...RegExp(r'\n-{80}\n').allMatches(text).map((m) => m.end), text.length];
    return ListView.builder(
      padding: const EdgeInsets.all(16),
      itemCount: starts.length - 1,
      itemBuilder: (_, i) => SelectionArea(child: Text(text.substring(starts[i], starts[i + 1]))),
    );
  }
}
