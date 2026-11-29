// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:material_ui/material_ui.dart';

import 'mobile_session.dart';
import 'mobile_settings.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.session});

  final MobileSession session;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  MobileSettings? _draft;
  int _formatEditorRevision = 0;
  bool _formatsValid = true;

  Widget _heading(String title) => Semantics(
    header: true,
    child: Text(title, style: Theme.of(context).textTheme.titleLarge),
  );

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.session,
    builder: (context, _) {
      final session = widget.session;
      final draft = session.settingsReady ? _draft ??= session.settings : null;
      return Scaffold(
        appBar: AppBar(title: const Text('Settings'), actions: [
          TextButton(
            onPressed: draft == null || !_formatsValid ? null : () {
              session.applySettings(draft);
              Navigator.of(context).pop();
            },
            child: const Text('Done'),
          ),
        ]),
        body: SafeArea(child: Center(child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.info_outline),
              title: const Text('About Barry'),
              subtitle: const Text('Privacy and offline licenses'),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => const _AboutBarry())),
            ),
            const Divider(height: 17),
            if (session.settingsError case final error?)
              Semantics(liveRegion: true, child: Text(error)),
            if (draft == null)
              const Text('Loading saved settings…')
            else ...[
              _heading('Recognition'),
              const SizedBox(height: 8),
              CameraDeadlineSlider(
                valueMs: draft.budgetMs,
                onChanged: (valueMs) => setState(() => _draft = draft.copyWith(budgetMs: valueMs)),
              ),
              const Text('Each camera scan has a finite budget. A longer budget can slow feedback.'),
              const SizedBox(height: 16),
              Text('Maximum regions: ${draft.maxRegions}'),
              Slider(
                value: draft.maxRegions.toDouble(),
                min: 1,
                max: 128,
                divisions: 127,
                label: '${draft.maxRegions}',
                semanticFormatterCallback: (value) => 'Maximum regions: ${value.round()}',
                onChanged: (value) => setState(() => _draft = draft.copyWith(maxRegions: value.round())),
              ),
              const SizedBox(height: 8),
              Text('Participants: ${draft.participants == 0 ? 'Automatic' : draft.participants}'),
              Slider(
                value: draft.participants.toDouble(),
                max: session.deviceCpus.toDouble(),
                divisions: session.deviceCpus,
                label: draft.participants == 0 ? 'Automatic' : '${draft.participants}',
                semanticFormatterCallback: (value) => value == 0 ? 'Automatic participants' : '${value.round()} participants',
                onChanged: (value) => setState(() => _draft = draft.copyWith(participants: value.round())),
              ),
              Text('Counts the caller; this device reports ${session.deviceCpus} logical CPUs.'),
              const Divider(height: 25),
              _heading('Feedback'),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Haptic feedback'),
                subtitle: const Text('One light tap for a new detection batch'),
                value: draft.haptics,
                onChanged: (value) => setState(() => _draft = draft.copyWith(haptics: value)),
              ),
              const Divider(height: 25),
              _heading('Formats'),
              const SizedBox(height: 8),
              const Text('Deselect all formats to pause scanning without closing the camera.'),
              FormatEditor(
                key: ValueKey(_formatEditorRevision),
                initial: draft.formats,
                onChanged: (formats) => setState(() => _draft = (_draft ?? draft).copyWith(formats: formats)),
                onValidityChanged: (valid) {
                  if (_formatsValid != valid) setState(() => _formatsValid = valid);
                },
              ),
              const SizedBox(height: 8),
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: OutlinedButton(
                  onPressed: () => setState(() {
                    _draft = MobileSettings();
                    _formatsValid = true;
                    _formatEditorRevision++;
                  }),
                  child: const Text('Reset defaults'),
                ),
              ),
              const SizedBox(height: 8),
              const Text('Done applies changes. Resetting settings does not clear session history.'),
            ],
          ]),
          ),
        ))),
      );
    },
  );
}

class _AboutBarry extends StatelessWidget {
  const _AboutBarry();

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('About Barry')),
    body: SafeArea(child: Center(child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 640),
      child: ListView(padding: const EdgeInsets.all(24), children: [
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: Semantics(
            header: true,
            label: 'Barry Barcode Scanner',
            child: const BarryLogo(height: 88),
          ),
        ),
        const SizedBox(height: 16),
        const Text('This Flutter example uses the rear camera to look for barcodes on the scanner screen. '
          'Camera access is optional for History and Settings; it never requests the microphone.'),
        const SizedBox(height: 12),
        const Text('Recognition runs offline on this device. The app does not save camera images, upload data, '
          'open links from barcodes, or run instructions found in them.'),
        const SizedBox(height: 12),
        const Text('Scanner settings survive app restarts. Detection history stays in memory and disappears '
          'when this app session ends or you clear it. Explicit Copy actions put data on the system clipboard.'),
        const SizedBox(height: 12),
        const Text('If camera access is denied, allow access in system settings and return to the scanner. '
          'Use Retry camera if the camera does not reopen.'),
        const SizedBox(height: 16),
        Align(alignment: AlignmentDirectional.centerStart, child: OutlinedButton(
          onPressed: () => showBarryLicenses(context),
          child: const Text('Licenses and notices'),
        )),
      ]),
    ))),
  );
}
