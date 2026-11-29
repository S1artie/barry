// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart' show CharacterRange;
import 'package:material_ui/material_ui.dart';

import 'license_aggregate_web.dart'
    if (dart.library.io) 'license_aggregate_io.dart';

const _indexAsset = 'assets/offline_notices.json';
const _flutterTitle = 'Flutter and packages';
const _flutterAggregate = 'Flutter SDK aggregate';
const _stagingHint = 'Stage the app’s offline notices with '
    'python tools/flutter_app_notices.py (see the app README), then reopen.';
final _generatedAsset = RegExp(r'^assets/offline-notice-([0-9a-f]{64})\.txt$');
final _packageAsset = RegExp(r'^packages/barry/assets/barry/[0-9a-f]{64}/.+$');
final _unsafeAssetChar = RegExp(r'[\x00-\x1f\x7f\\:%?#]');

typedef _Section = ({String label, String asset});
typedef _Component = ({String title, List<_Section> sections});
typedef _Pack = ({String coverage, List<_Component> components});
typedef _Block = ({String text, bool heading});
typedef _Body = ({String label, String text});

const _sdkOnly = (title: _flutterTitle, sections: <_Section>[]);

bool _validAsset(String key) =>
    !_unsafeAssetChar.hasMatch(key) &&
    (_generatedAsset.hasMatch(key) || _packageAsset.hasMatch(key)) &&
    !key.split('/').any((part) => part.isEmpty || part == '.' || part == '..');

Future<_Pack> _loadPack(AssetBundle bundle) async {
  final String raw;
  try {
    raw = await bundle.loadString(_indexAsset, cache: false);
  } catch (_) {
    throw const FormatException('No readable staged offline notice index.');
  }
  final json = jsonDecode(raw);
  if (json case {'coverage': final String coverage, 'components': final List<Object?> rows}) {
    final titles = <String>{};
    final components = <_Component>[];
    for (final row in rows) {
      if (row case {'title': final String title, 'sections': final List<Object?> entries}
          when title.trim().isNotEmpty && titles.add(title) && entries.isNotEmpty) {
        final assets = <String>{};
        final sections = <_Section>[];
        for (final entry in entries) {
          if (entry case {'label': final String label, 'asset': final String asset}
              when label.trim().isNotEmpty && _validAsset(asset) && assets.add(asset)) {
            sections.add((label: label, asset: asset));
          } else {
            throw const FormatException('Malformed or duplicate offline notice section.');
          }
        }
        components.add((title: title, sections: sections));
      } else {
        throw const FormatException('Malformed or duplicate offline notice component.');
      }
    }
    if (titles.contains(_flutterTitle)) return (coverage: coverage, components: components);
  }
  throw const FormatException('Malformed offline notice index.');
}

/// Opens the staged offline index; document reads begin only after a selection.
Future<void> showBarryLicenses(BuildContext context) async {
  final bundle = DefaultAssetBundle.of(context);
  await Navigator.of(context).push<void>(MaterialPageRoute<void>(
    builder: (_) => _Menu(bundle: bundle),
  ));
}

class _Menu extends StatefulWidget {
  const _Menu({required this.bundle});

  final AssetBundle bundle;

  @override
  State<_Menu> createState() => _MenuState();
}

class _MenuState extends State<_Menu> {
  late final Future<_Pack> _pack = _loadPack(widget.bundle);

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Offline licenses')),
    body: FutureBuilder<_Pack>(
      future: _pack,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) return const _Loading();
        final data = snapshot.data;
        final components = data?.components ?? const [_sdkOnly];
        return ListView(
          children: [
            if (snapshot.hasError)
              Padding(
                padding: const EdgeInsets.all(16),
                child: Text('${_errorText(snapshot.error!)}\n$_stagingHint'),
              ),
            for (final component in components)
              ListTile(
                title: Text(component.title),
                trailing: const Icon(Icons.chevron_right),
                onTap: () {
                  Navigator.of(context).push<void>(MaterialPageRoute<void>(
                    builder: (_) => _DocumentScreen(bundle: widget.bundle, component: component),
                  ));
                },
              ),
            if (data != null)
              Padding(
                padding: const EdgeInsets.all(16),
                child: Text(data.coverage),
              ),
          ],
        );
      },
    ),
  );
}

Future<_Document> _loadDocument(AssetBundle bundle, _Component component) async {
  final bodies = <_Body>[];
  for (final section in component.sections) {
    try {
      final digest = _generatedAsset.firstMatch(section.asset)?[1];
      final String text;
      if (digest == null) {
        text = await bundle.loadString(section.asset, cache: false);
      } else {
        final data = Uint8List.sublistView(await bundle.load(section.asset));
        final request = (data: data, digest: digest);
        text = data.length < 64 * 1024 ? _decodeGenerated(request) : await compute(_decodeGenerated, request);
      }
      if (text.trim().isEmpty) throw const FormatException('Empty notice');
      bodies.add((label: section.label, text: text));
    } catch (_) {
      throw FormatException('Could not read notice: ${section.label}');
    }
  }
  if (component.title == _flutterTitle) {
    try {
      final String text;
      if (kIsWeb) {
        text = await bundle.loadString('NOTICES', cache: false);
      } else {
        final data = await bundle.load('NOTICES.Z');
        text = await decodeNativeNotices(Uint8List.sublistView(data));
      }
      if (text.trim().isEmpty) throw const FormatException('Empty Flutter notice');
      bodies.add((label: _flutterAggregate, text: text));
    } catch (_) {
      throw const FormatException('Could not read the bundled Flutter SDK aggregate.');
    }
  }
  return _Document(component.title, bodies);
}

String _decodeGenerated(({Uint8List data, String digest}) input) {
  if (sha256.convert(input.data).toString() != input.digest) {
    throw const FormatException('Changed notice bytes');
  }
  return utf8.decode(input.data);
}

String _errorText(Object error) => error is FormatException ? error.message : error.toString();

class _Document {
  _Document(this.title, this.bodies) : blocks = [
    for (final body in bodies) ...[
      for (final part in _textBlocks(body.label)) (text: part, heading: true),
      for (final part in _textBlocks(body.text)) (text: part, heading: false),
    ],
  ];

  final String title;
  final List<_Body> bodies;
  final List<_Block> blocks;

  String forClipboard() {
    final text = StringBuffer(title);
    for (final body in bodies) {
      text..write('\n\n')..write(body.label)..write('\n\n')..write(body.text);
    }
    return text.toString();
  }
}

Iterable<String> _textBlocks(String text) sync* {
  const limit = 1024;
  for (var start = 0; start < text.length;) {
    final boundary = start + limit;
    if (boundary >= text.length) {
      yield text.substring(start);
      return;
    }
    var end = boundary;
    while (end > start && text.codeUnitAt(end - 1) != 0x0a) {
      end--;
    }
    if (end > start) {
      yield text.substring(start, end);
      start = end;
    } else {
      final range = CharacterRange.at(text, start, boundary);
      yield range.current;
      start = text.length - range.stringAfterLength;
    }
  }
}

class _Loading extends StatelessWidget {
  const _Loading();

  @override
  Widget build(BuildContext context) => const Center(child: CircularProgressIndicator());
}

class _DocumentScreen extends StatefulWidget {
  const _DocumentScreen({required this.bundle, required this.component});

  final AssetBundle bundle;
  final _Component component;

  @override
  State<_DocumentScreen> createState() => _DocumentScreenState();
}

class _DocumentScreenState extends State<_DocumentScreen> {
  late final Future<_Document> _document = _loadDocument(widget.bundle, widget.component);

  @override
  Widget build(BuildContext context) => FutureBuilder<_Document>(
    future: _document,
    builder: (context, snapshot) {
      final data = snapshot.data;
      return Scaffold(
        appBar: AppBar(
          title: Text(widget.component.title),
          actions: [
            if (data != null)
              TextButton(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: data.forClipboard()));
                },
                child: const Text('Copy notice'),
              ),
          ],
        ),
        body: snapshot.hasError
            ? Padding(
                padding: const EdgeInsets.all(16),
                child: Text('${_errorText(snapshot.error!)} Go back and reopen the notice.'),
              )
            : data == null
                ? const _Loading()
                : ListView.builder(
                    padding: const EdgeInsets.all(16),
                    itemCount: data.blocks.length,
                    itemBuilder: (context, index) {
                      final block = data.blocks[index];
                      return Padding(
                        padding: block.heading ? const EdgeInsets.only(top: 8, bottom: 4) : EdgeInsets.zero,
                        child: SelectableText(
                          block.text,
                          style: block.heading ? Theme.of(context).textTheme.titleSmall : null,
                        ),
                      );
                    },
                  ),
      );
    },
  );
}
