// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:file_selector/file_selector.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'notices.dart';
import 'process_abi_web.dart' if (dart.library.io) 'process_abi.dart';
import 'scans.dart';

const _check = bool.fromEnvironment('BARRY_CHECK');
const _images = XTypeGroup(
  label: 'PNG and JPEG images',
  extensions: ['png', 'jpg', 'jpeg'],
  mimeTypes: ['image/png', 'image/jpeg'],
  uniformTypeIdentifiers: ['public.png', 'public.jpeg'],
);

void main() => runApp(const MaterialApp(home: ScanPage()));

class ScanPage extends StatefulWidget {
  const ScanPage({super.key});

  @override
  State<ScanPage> createState() => _ScanPageState();
}

class _ScanPageState extends State<ScanPage> {
  String _fixture = 'Scanning barry.gray…';
  String _status = 'Preparing offline notices…';
  Map<String, String>? _notices;
  bool _busy = true;
  bool _onlyQr = false;
  final _results = <String>[];

  @override
  void initState() {
    super.initState();
    _prepare();
  }

  Future<void> _prepare() async {
    Map<String, String>? documents;
    String status;
    try {
      documents = await preloadNotices(rootBundle);
      status = 'Offline notices ready';
    } catch (error) {
      status = 'Notice preparation failed: $error';
    }
    if (!mounted) return;
    String fixture;
    try {
      fixture = await firstScan();
    } catch (error) {
      fixture = 'Scanner setup or scan failed: $error';
    }
    if (!mounted) return;
    setState(() {
      _fixture = fixture;
      _notices = documents;
      _status = status;
      _busy = false;
    });
    if (_check) {
      print('BARRY_ABI ${processAbi()}');
      print(_status);
      print(_fixture);
      final ok = _notices != null && _fixture == 'Code 39: BARRY' && await _scan(examples: true);
      print(ok ? 'BARRY_CHECK_DONE' : 'BARRY_CHECK_FAILED');
    }
  }

  Future<bool> _scan({required bool examples}) async {
    setState(() {
      _busy = true;
      _results.clear();
    });
    var valid = true;
    try {
      final Iterable<Input> inputs;
      if (examples) {
        inputs = exampleImages();
      } else {
        final files = await openFiles(acceptedTypeGroups: [_images]);
        if (files.isEmpty || !mounted) return false;
        inputs = files.map((file) => (name: file.name, read: file.readAsBytes));
      }
      await for (final report in scanImages(inputs, onlyQr: _onlyQr)) {
        if (!mounted) return false;
        if (_check && examples) print('BARRY_FRAME ${report.text}');
        if (report.invalid) valid = false;
        setState(() => _results.add(report.text));
      }
    } catch (error) {
      final message = 'Picker, setup or scan failed: $error';
      if (_check) print(message);
      if (mounted) setState(() => _results.add(message));
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    return valid;
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Barry scan')),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        SelectableText(_fixture),
        Text(_status),
        if (_notices case final documents?) NoticeButtons(documents),
        SwitchListTile(
          title: const Text('QR only (off: all families)'),
          value: _onlyQr,
          onChanged: _busy ? null : (value) => setState(() => _onlyQr = value),
        ),
        Wrap(children: [
          TextButton(
            onPressed: _busy ? null : () => _scan(examples: false),
            child: const Text('Choose images'),
          ),
          TextButton(
            onPressed: _busy ? null : () => _scan(examples: true),
            child: const Text('Scan examples'),
          ),
        ]),
        if (_busy) const LinearProgressIndicator(),
        for (final report in _results)
          Padding(padding: const EdgeInsets.only(top: 12), child: SelectableText(report)),
      ],
    ),
  );
}
