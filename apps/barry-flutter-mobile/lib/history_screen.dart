// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:material_ui/material_ui.dart';

import 'mobile_session.dart';

class HistoryScreen extends StatefulWidget {
  const HistoryScreen({super.key, required this.session});

  final MobileSession session;

  @override
  State<HistoryScreen> createState() => _HistoryScreenState();
}

class _HistoryScreenState extends State<HistoryScreen> {
  String? _selected;

  Future<void> _confirmClear() async {
    final confirmed = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
      title: const Text('Clear history?'),
      content: const Text('Remove all detections from this session. Your scanner settings will not change.'),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(false), child: const Text('Cancel')),
        FilledButton(onPressed: () => Navigator.of(context).pop(true), child: const Text('Clear')),
      ],
    ));
    if (confirmed != true || !mounted) return;
    widget.session.clearHistory();
    setState(() => _selected = null);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.session,
    builder: (context, _) {
      final entries = widget.session.history;
      final theme = Theme.of(context);
      final secondary = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
      return Scaffold(
        appBar: AppBar(title: const Text('History'), actions: [
          IconButton(
            tooltip: 'Clear history',
            onPressed: entries.isEmpty ? null : _confirmClear,
            icon: const Icon(Icons.delete_outline),
          ),
        ]),
        body: SafeArea(child: entries.isEmpty
          ? Center(child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.history, size: 40, color: theme.colorScheme.onSurfaceVariant),
                const SizedBox(height: 16),
                Semantics(header: true, child: Text('No detections yet', style: theme.textTheme.titleLarge)),
                const SizedBox(height: 8),
                Text(
                  'Barcodes appear here after a scan. History is kept only for this session.',
                  style: secondary,
                  textAlign: TextAlign.center,
                ),
              ]),
            ))
          : LayoutBuilder(builder: (context, constraints) {
              final split = constraints.maxWidth >= 760;
              var selected = entries.first;
              if (split && _selected != null) {
                for (final entry in entries) {
                  if (entry.identity == _selected) {
                    selected = entry;
                    break;
                  }
                }
              }
              final list = ListView.separated(
                separatorBuilder: (context, index) => const Divider(height: 1, indent: 16, endIndent: 16),
                itemCount: entries.length,
                itemBuilder: (context, index) {
                  final entry = entries[index];
                  return ListTile(
                    selected: split && selected.identity == entry.identity,
                    minVerticalPadding: 8,
                    title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(symbologyLabel(entry.barcode.symbology), style: secondary),
                      Text(
                        barcodeText(entry.barcode),
                        style: theme.textTheme.titleMedium,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ]),
                    subtitle: Text('Frames detected: ${entry.frames}', style: secondary),
                    trailing: split ? null : const Icon(Icons.chevron_right),
                    onTap: () {
                      if (split) {
                        setState(() => _selected = entry.identity);
                      } else {
                        Navigator.of(context).push<void>(MaterialPageRoute(builder: (context) => Scaffold(
                          appBar: AppBar(title: const Text('Barcode details')),
                          body: SafeArea(child: _HistoryDetails(entry: entry)),
                        )));
                      }
                    },
                  );
                },
              );
              if (!split) return list;
              return Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                SizedBox(width: constraints.maxWidth * 0.36, child: list),
                const VerticalDivider(width: 1),
                Expanded(child: _HistoryDetails(key: ValueKey(selected.identity), entry: selected)),
              ]);
            })),
      );
    },
  );
}

class _HistoryDetails extends StatelessWidget {
  const _HistoryDetails({super.key, required this.entry});

  final HistoryEntry entry;

  String _date(BuildContext context, DateTime timestamp) {
    final localizations = MaterialLocalizations.of(context);
    final date = localizations.formatMediumDate(timestamp);
    final time = localizations.formatTimeOfDay(TimeOfDay.fromDateTime(timestamp),
      alwaysUse24HourFormat: MediaQuery.alwaysUse24HourFormatOf(context));
    return '$date, $time';
  }

  @override
  Widget build(BuildContext context) {
    final evidence = entry.scan;
    final settings = entry.settings;
    final theme = Theme.of(context).textTheme;
    return ListView(padding: const EdgeInsets.all(20), children: [
      Text(symbologyLabel(entry.barcode.symbology), style: theme.headlineSmall),
      const SizedBox(height: 12),
      BarcodeDetailsView(barcode: entry.barcode),
      const Divider(height: 32),
      Text('Session', style: theme.titleMedium),
      Text('Frames detected: ${entry.frames}'),
      Text('First seen: ${_date(context, entry.firstSeen)}'),
      Text('Last seen: ${_date(context, entry.lastSeen)}'),
      const SizedBox(height: 12),
      Text('Latest analyzed frame', style: theme.titleMedium),
      Text('${entry.frameWidth} × ${entry.frameHeight} pixels · ${entry.frameStride} bytes per row'),
      Text('Scan budget: ${settings.budgetMs} ms · Region cap: ${settings.maxRegions}'),
      Text(resultStatus(
        stop: evidence.stop,
        elapsedMs: evidence.elapsedMs,
        localizationMs: evidence.localizationMs,
        execution: evidence.execution,
      )),
    ]);
  }
}
