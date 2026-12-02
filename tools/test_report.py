# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""An offline human view of an already decided public test attempt."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shlex
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from container_test_reports import REPORT_MEMBERS
from generated_evidence import check_output_path, valid_duration
from test import FUNCTIONAL_PHASES
from test_report_commands import quality_family_argv
from test_report_generated import project_quality, project_smoke

_STYLE = """
:root { color-scheme: light dark; --text: #19242d; --bg: #f7f8fa; --panel: #fff;
  --muted: #4b5c69; --line: #cbd4db; --link: #174e9e; --good: #156044; --bad: #a32329;
  --warn: #7d4a0b; font: 16px/1.5 system-ui, sans-serif; font-variant-numeric: tabular-nums; }
@media (prefers-color-scheme: dark) { :root { --text: #ecf1f5; --bg: #151a1f;
  --panel: #1d242b; --muted: #b7c3cc; --line: #495762; --link: #a4c9ff;
  --good: #88dbb6; --bad: #ffabaa; --warn: #ffd298; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); overflow-wrap: anywhere; }
main { max-width: 76rem; margin: auto; padding: clamp(.85rem, 3vw, 2.5rem); }
header { border-bottom: 1px solid var(--line); padding-bottom: .85rem; }
h1, h2, h3, p { margin: 0 0 .45rem; }
h1 { font-size: clamp(1.7rem, 5vw, 2.5rem); line-height: 1.15; }
h2 { font-size: 1.22rem; margin-bottom: .65rem; }
h3 { font-size: 1.02rem; }
section { margin: 1.3rem 0; }
a { color: var(--link); }
:focus-visible { outline: 2px solid var(--link); outline-offset: 3px; }
.eyebrow, dt, .muted, footer { color: var(--muted); }
.eyebrow { letter-spacing: .08em; text-transform: uppercase; font-weight: 650; font-size: .79rem; }
.meta { display: flex; flex-wrap: wrap; gap: .55rem 1.4rem; margin: .85rem 0 0; }
.meta > div { min-width: 0; } dt { font-size: .82rem; } dd { margin: 0; }
.badge { display: inline-block; font-size: .8rem; font-weight: 750; line-height: 1.25;
  border: 1px solid; border-radius: .25rem; padding: .12em .36em; color: var(--muted); }
h1 .badge { font-size: .75em; }
.passed { color: var(--good); } .failed, .error, .unexpected_success,
.subtest_failure, .subtest_error, .cancelled { color: var(--bad); }
.partial, .blocked { color: var(--warn); }
.overview { list-style: none; margin: 0; padding: 0; }
.overview li { display: grid; grid-template-columns: minmax(0, 1fr) repeat(3, minmax(7rem, auto));
  gap: .4rem .8rem; align-items: baseline; padding: .35rem .65rem; border-bottom: 1px solid var(--line); }
.overview li > :nth-child(n+2) { justify-self: start; }
ul, ol { padding-inline-start: 1.5rem; }
article { background: var(--panel); border: 1px solid var(--line); border-inline-start: 3px solid var(--bad);
  border-radius: .35rem; padding: .65rem .8rem; margin: .55rem 0; }
article:target, details:target, .leaf:target { outline: 2px solid var(--link); outline-offset: 2px; }
details { padding: .3rem .55rem; margin: .25rem 0; border-inline-start: 1px solid var(--line); }
summary { cursor: pointer; } summary > span { margin-inline-end: .5em; }
.tree > details, .extras { background: var(--panel); border: 1px solid var(--line); border-radius: .35rem; }
.leaf { padding: .2rem .55rem; } .leaf > span { margin-inline-end: .5em; }
.coverage-purpose { margin: .25rem .55rem .45rem; color: var(--muted); }
.case-purpose { margin: .45rem 0; }
.case-purpose dd { margin-bottom: .35rem; white-space: pre-line; }
.mismatch { border-collapse: collapse; width: 100%; margin: .45rem 0; table-layout: fixed; }
.mismatch caption { text-align: left; font-weight: 650; }
.mismatch th, .mismatch td { border-bottom: 1px solid var(--line); padding: .3rem .5rem;
  text-align: left; vertical-align: top; white-space: pre-wrap; }
pre { margin: .4rem 0; padding: .5rem .65rem; border: 1px solid var(--line); border-radius: .25rem;
  background: var(--bg); white-space: pre-wrap; overflow-wrap: anywhere; tab-size: 4; }
code { font: .9em/1.45 ui-monospace, monospace; }
.command { background: var(--panel); border: 1px solid var(--line); border-radius: .35rem; padding: .7rem .8rem; }
button { color: var(--text); background: var(--bg); border: 1px solid var(--line); border-radius: .25rem;
  font: inherit; padding: .17em .55em; cursor: pointer; }
button[hidden] { display: none; } output { padding-inline-start: .55em; }
footer { margin-top: 1.5rem; border-top: 1px solid var(--line); padding-top: .75rem; font-size: .88rem; }
@media (max-width: 44rem) { .overview li { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  details { padding-inline: .35rem; } }
"""
_SCRIPT = """
(() => {
  function reveal() {
    const id = location.hash.slice(1);
    if (!/^r[0-9]+$/.test(id)) return;
    const target = document.getElementById(id);
    if (!target) return;
    for (let item = target; item; item = item.parentElement)
      if (item.tagName === 'DETAILS') item.open = true;
    target.focus({preventScroll: true});
    target.scrollIntoView({block: 'nearest'});
  }
  reveal();
  window.addEventListener('hashchange', reveal);
  for (const button of document.querySelectorAll('button.copy')) {
    const command = button.parentElement.querySelector('code');
    const status = button.parentElement.querySelector('output');
    button.hidden = false;
    button.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(command.textContent);
        status.textContent = 'Copied';
      } catch {
        const range = document.createRange();
        range.selectNodeContents(command);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        status.textContent = 'Selected. Copy manually.';
      }
    });
  }
})();
"""
_LABELS = {"rust": "Rust", "python": "Python", "node": "Node", "smoke": "Generated smoke",
           "developer": "Developer"}
_VERDICT = {0: "passed", 1: "failed", 2: "error"}
_BAD = frozenset(("failed", "error", "cancelled", "unexpected_success", "subtest_failure", "subtest_error"))
_SHELL_LIMIT = 4096


def _text(value):
    return escape(str(value), quote=True)


def _object(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return (row for row in value if isinstance(row, dict)) if isinstance(value, list) else ()


def _duration(value):
    if not valid_duration(value):
        return "Not recorded"
    if value < 1000:
        return f"{value:.0f} ms" if not 0 < value < 1 else "<1 ms"
    if value < 60_000:
        return f"{value / 1000:.2f} s"
    seconds = (value + 500) // 1000 if type(value) is int else round(value / 1000)
    if seconds >= 3600:
        hours, minutes = divmod((seconds + 30) // 60, 60)
        return f"{hours} h {minutes:02} min"
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes} min {seconds:02} s"


def _count(number, unit):
    return f"{number:,} {unit}{'' if number == 1 else 's'}"


def _bounded(text, limit=4096):
    data = str(text).encode('utf-8', 'replace')
    if len(data) <= limit:
        return data.decode('utf-8')
    marker = b'\n[excerpt truncated]\n'
    left = (limit - len(marker)) // 2
    right = limit - left - len(marker)
    return (data[:left].decode('utf-8', 'ignore') + marker.decode('ascii')
            + data[-right:].decode('utf-8', 'ignore'))


def _reason(trace, fallback):
    lines = str(trace or '').strip().splitlines()
    # libtest may print a note after the panic, unlike Python tracebacks.
    for index, line in enumerate(lines):
        if 'panicked at ' in line:
            message = next((part.strip() for part in lines[index + 1:] if part.strip()), line)
            return _bounded(line.strip() if message.startswith('note:') else message, 420)
    return _bounded(next((line.strip() for line in reversed(lines) if line.strip()), fallback), 420)


def _argv_text(argv):
    return shlex.join(argv) if isinstance(argv, (tuple, list)) and all(
        isinstance(arg, str) for arg in argv) else ''


def _clock(row):
    return _object(row.get('timing')).get('elapsed_ms', row.get('elapsed_ms'))


def _status(code):
    return _VERDICT.get(code, 'error') if type(code) is int else 'unknown'


def _badge(status, *, overall=False):
    label = 'ERROR / INCOMPLETE' if overall and status == 'error' else status.replace('_', ' ').upper()
    return f'<span class="badge {_text(status)}">{_text(label)}</span>'


@dataclass
class _Entry:
    path: tuple
    ident: int
    status: str = 'unknown'
    count: str | None = None
    elapsed_ms: int | float | None = None
    reason: str = ''
    detail: str = ''
    command: str = ''
    focus: dict | None = None
    limit: str = ''
    example: bool = False
    purpose: str | dict | None = None
    mismatch: dict | None = None
    purpose_path: tuple | None = None
    example_path: tuple | None = None
    children: list = field(default_factory=list)

    @property
    def anchor(self):
        return f'r{self.ident}'


class _View:
    def __init__(self):
        self.entries = {}
        self.roots = []
        self.time_steps = []

    def group(self, path, status, *, count=None, elapsed_ms=None, reason='', detail='', command=None,
              focus=None, limit='', example=False, purpose=None, mismatch=None, purpose_path=None,
              example_path=None):
        row = self.entries.get(path)
        if row is None:
            parent = self.entries.get(path[:-1])
            if parent is None and len(path) > 1:
                parent = self.group(path[:-1], 'unknown')
            row = _Entry(path, len(self.entries) + 1)
            self.entries[path] = row
            (self.roots if parent is None else parent.children).append(row)
        row.status, row.count, row.elapsed_ms = status, count, elapsed_ms
        row.reason, row.detail = reason or '', detail or ''
        row.command, row.focus, row.limit, row.example = command or '', focus, limit, example
        row.purpose, row.mismatch = purpose, mismatch
        row.purpose_path, row.example_path = purpose_path, example_path
        return row

    def timings(self, prefix, source):
        for item in _rows(_object(source.get('timing')).get('steps')):
            if isinstance(item.get('name'), str) and valid_duration(item.get('elapsed_ms')):
                self.time_steps.append((f'{prefix}{item["name"]}', item['elapsed_ms']))


def _leaf_status(case):
    status = case.get('status')
    return status if status in _BAD or status in ('passed', 'skipped', 'expected_failure', 'ignored',
                                                    'todo', 'blocked', 'not_run') else 'unknown'


def _count_child(phase, child):
    if phase == 'node':
        counts = _object(child.get('counts'))
        return counts.get('tests') if child.get('state') == 'completed' else None
    if child.get('cases') or (child.get('state') == 'completed' and 'cases' in child):
        return sum(case.get('fixture') is None for case in _rows(child['cases']))
    return None


def _shards(view, parent, phase, detail):
    for key, name in (('enumeration', 'Rust test enumeration'), ('discovery', 'Python discovery and plan')):
        if stage := _object(detail.get(key)):
            code = stage.get('returncode')
            view.group((*parent, name), _status(code) if code is not None else 'observed',
                       elapsed_ms=stage.get('elapsed_ms'), reason=stage.get('error', ''),
                       detail=stage.get('excerpt', ''),
                       command=_argv_text(stage.get('argv')))
    children = {row.get('key'): row for row in _rows(detail.get('children'))}
    observed_counts = []
    for plan in _rows(detail.get('planned')):
        key = plan.get('key', 'Shard')
        child = children.get(key, {})
        state = child.get('state', 'not_run')
        status = {'not_run': 'not_run', 'running': 'partial', 'error': 'error'}.get(
            state, _status(child.get('verdict')))
        path = (*parent, key)
        count = _count_child(phase, child)
        if count is not None:
            observed_counts.append(count)
        cases = list(_rows(child.get('cases')))
        fixtures = list(_rows(child.get('fixtures')))
        detail_text = child.get('excerpt', '')
        stream_note = f'Actual process exit: {child["returncode"]}' if child.get('returncode') is not None else ''
        has_failure = any(_leaf_status(case) in _BAD for case in (*cases, *fixtures))
        shard_reason = child.get('error') or ('Shard failed; individual failure detail unavailable'
                                              if status == 'failed' and not has_failure else '')
        if phase == 'node' and status == 'failed' and not any(
                _leaf_status(case) in _BAD and case.get('file') and not case.get('wrapper') for case in cases):
            focus = {'phase': phase, 'plan': plan, 'file': None}
        else:
            focus = None
        view.group(path, status, count=_count(count, 'test') if count is not None else None,
                   elapsed_ms=child.get('elapsed_ms'), reason=shard_reason,
                   detail='\n\n'.join(filter(None, (stream_note, detail_text))),
                   command=_argv_text(child.get('argv')), focus=focus)
        blocked = {}
        for case in cases:
            if fixture := case.get('fixture'):
                blocked.setdefault(fixture, []).append(case)
        for fixture in fixtures:
            ident = fixture['id']
            trace = fixture.get('reason')
            affected = blocked.pop(ident, [])
            fixture_path = (*path, ident)
            view.group(fixture_path, _leaf_status(fixture),
                       count=_count(len(affected), 'blocked method') if affected else None,
                       reason=_reason(trace, 'Fixture did not complete'), detail=trace,
                       focus={'phase': 'python', 'plan': plan, 'id': None})
            for case in affected:
                view.group((*fixture_path, case['id']), _leaf_status(case))
        repeated = Counter()
        for case in cases:
            if case.get('fixture') and case['fixture'] not in blocked:
                continue
            ident = case.get('id', 'Unidentified test')
            status = _leaf_status(case)
            file = case.get('file') if phase == 'node' and not case.get('wrapper') else None
            case_parent = path
            if file or phase == 'node':
                case_parent = (*path, file or 'Unattributed terminal events')
                if case_parent not in view.entries:
                    view.group(case_parent, 'observed' if file else 'unknown')
            title = ident
            repeated[case_parent, title] += 1
            while (*case_parent, title) in view.entries:
                repeated[case_parent, ident] += 1
                title = f'{ident} ({repeated[case_parent, ident]})'
            subtests = list(_rows(case.get('subtests')))
            traces = [case.get('reason'), case.get('stack')]
            for subtest in subtests:
                traces.append(f'{subtest.get("id", "Subtest")} [{subtest.get("status", "unknown")}]\n'
                              f'{subtest.get("reason", "")}')
            trace = '\n\n'.join(filter(None, traces))
            brief = case.get('reason') or next((sub.get('reason') for sub in subtests if _leaf_status(sub) in _BAD), '')
            label = 'Run did not produce an expected failure' if status == 'unexpected_success' else 'No diagnostic recorded'
            view.group((*case_parent, title), status, elapsed_ms=case.get('elapsed_ms'),
                       reason=_reason(brief, label) if status in _BAD else '', detail=trace,
                       focus=({'phase': phase, 'plan': plan, 'id': ident, 'file': file} if status in _BAD else None))
        if child.get('detail_error'):
            view.group((*path, 'Detail unavailable/incomplete'), 'unknown', reason=child['detail_error'])
        if (not cases and state in ('not_run', 'running', 'error')) or blocked:
            if state == 'not_run':
                for ident in plan.get('members', ()):
                    view.group((*path, ident), 'not_run')
            else:
                view.group((*path, 'Detail unavailable/incomplete'), 'unknown')
    return _count(sum(observed_counts), 'test') if observed_counts else None


def _smoke_summary(run):
    try:
        with (run / 'generated-smoke/results.json').open(encoding='utf-8') as stream:
            return _object(json.load(stream))
    except (OSError, ValueError):
        return {}


def _functional(view, run, report, suite, exit_code):
    phases = FUNCTIONAL_PHASES.get(suite, ())
    commands = list(_rows(report.get('commands')))
    explicit = {row['phase']: row for row in commands if 'phase' in row}
    for index, phase in enumerate(phases):
        row = explicit.get(phase, {}) if explicit else commands[index] if index < len(commands) else {}
        parent = (_LABELS[phase],)
        detail = _object(row.get('detail'))
        code = row.get('returncode')
        status = _status(code) if row else 'not_run'
        if (report.get('schema_version') == 1 and type(code) is int and code > 0
                and not row.get('error') and not (exit_code == 2 and index == len(commands) - 1)):
            status = 'failed'
        if row.get('error') or row.get('detail_error') or detail.get('error') or detail.get('returncode') == 2:
            status = 'error'
        reason = row.get('detail_error') or row.get('error') or ''
        elapsed = row.get('elapsed_ms')
        trace = row.get('excerpt', '')
        if row and not detail and phase != 'smoke' and status in _BAD and not reason:
            assertion = next((line for line in reversed(trace.splitlines())
                              if line.partition(':')[0].endswith(('Error', 'Exception'))), '')
            reason = _reason(assertion or trace, f'Command exited {code}; individual results not recorded')
        view.group(parent, status, elapsed_ms=elapsed, reason=reason, detail=trace,
                   command=_argv_text(row.get('argv')))
        if phase == 'smoke':
            smoke = _smoke_summary(run)
            if smoke:
                if not row:
                    view.entries[parent].status = 'partial'
                count = project_smoke(run, smoke, view.group)
                view.timings('Smoke · ', smoke)
                if not valid_duration(elapsed):
                    view.entries[parent].elapsed_ms = _clock(smoke)
                view.entries[parent].count = count
            elif row:
                view.group((*parent, 'Detail unavailable/incomplete'), 'unknown')
        elif detail:
            view.entries[parent].count = _shards(view, parent, phase, detail)
            if detail.get('error') and not any(
                    entry.status in _BAD and entry.reason for entry in view.entries.values()
                    if len(entry.path) > 1 and entry.path[0] == parent[0]):
                view.entries[parent].reason = detail['error']
        if row and code is not None:
            # Native argv is diagnostic text, deliberately not a rerun action.
            view.entries[parent].detail = '\n\n'.join(filter(None, (f'Actual process exit: {code}', trace)))
    # The caller's final status can invalidate otherwise good child observations.
    if exit_code == 2 and report.get('command_error'):
        command_error = report['command_error']
        if not any(row.reason and row.reason in command_error for row in view.entries.values()):
            view.group(('Runner error',), 'error', reason=command_error)


def _log_tail(run):
    try:
        with (run / 'runner.log').open('rb') as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - 8192))
            return stream.read(8192).decode('utf-8', 'replace')
    except OSError:
        return ''


def _projection(run, report, selectors, exit_code, error, timing):
    view = _View()
    native = report is not None
    report = _object(report)
    selector = selectors[0] if selectors else ''
    suite = report.get('suite') or ('quality' if selector.startswith('quality') else selector)
    view.timings('', report if native else {'timing': timing})
    if suite == 'quality':
        view.group(('Quality',), _status(exit_code) if native else 'not_run', elapsed_ms=_clock(report))
        if native:
            view.entries[('Quality',)].count = project_quality(run, report, view.group)
    else:
        _functional(view, run, report, suite, exit_code)
    if not native:
        view.group(('Runner evidence',), 'error', reason='No native test results were produced',
                   detail=_log_tail(run))
    if exit_code == 2:
        terminal = error or report.get('error')
        known = [row.reason for row in view.entries.values() if row.status in _BAD and row.reason]
        if terminal and not any(terminal == reason or terminal.endswith(f': {reason}') for reason in known):
            view.group(('Final runner diagnostic',), 'error', reason=terminal)
        elif native and not known:
            view.group(('Final runner diagnostic',), 'error', reason='Detail unavailable/incomplete')
    return view, suite


def _purpose(row, entries):
    if isinstance(row.purpose, str):
        body = f'<p class="coverage-purpose">{_text(_bounded(row.purpose, 1024))}</p>'
    elif row.purpose:
        terms = ''.join(f'<dt>{_text(name)}</dt><dd>{_text(_bounded(value, 2048))}</dd>'
                        for name, value in row.purpose.items())
        body = f'<dl class="case-purpose">{terms}</dl>'
    else:
        body = ''
    return body + _entry_link(entries, row.purpose_path, 'Read case design and pass criteria')


def _entry_link(entries, path, title):
    target = entries.get(path)
    return f'<p><a href="#{target.anchor}">{title}</a></p>' if target else ''


def _comparison(mismatch):
    if not mismatch:
        return ''

    def value(key):
        item = mismatch[key]
        text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False, sort_keys=True)
        return _text(_bounded(text, 1024))

    return (f'<table class="mismatch"><caption>{_text(_bounded(mismatch["assertion"], 512))}</caption>'
            '<thead><tr><th scope="col">Expected</th><th scope="col">Observed</th></tr></thead>'
            f'<tbody><tr><td><code>{value("expected")}</code></td>'
            f'<td><code>{value("observed")}</code></td></tr></tbody></table>')


def _check_evidence(row, rerun):
    evidence = f'<pre><code>{_text(_bounded(row.detail))}</code></pre>' if row.detail else ''
    return f'<details><summary>Evidence and rerun</summary>{evidence}{rerun}</details>'



def _details(row):
    if not (row.detail or row.command):
        return ''
    log_excerpt = row.path == ('Runner evidence',)
    detail = row.detail if log_excerpt else _bounded(row.detail)
    diagnostic = f'<pre><code>{_text(detail)}</code></pre>' if detail else ''
    command = (f'<p class="muted">Original command · evidence only</p>'
               f'<pre><code>{_text(_bounded(row.command, _SHELL_LIMIT))}</code></pre>') if row.command else ''
    label = ('Last 8 KiB of runner.log' if log_excerpt else
             'Diagnostic and original command' if command else 'Diagnostic')
    return f'<details><summary>{label}</summary>{diagnostic}{command}</details>'


def _command(command, label, note=''):
    return (f'<div class="command"><h3>{_text(label)}</h3><p class="muted">From the project root. '
            f'{_text(note)}</p><pre tabindex="0"><code>{_text(command)}</code></pre>'
            '<button type="button" class="copy" hidden>Copy command</button>'
            '<output aria-live="polite"></output></div>')


def _action(row, focused, argv, selectors, engine):
    focus = row.focus or {}
    family = focus.get('family')
    if family and row.path[0] == 'Quality':
        narrowed = quality_family_argv(argv, selectors, family) if argv else None
        if narrowed:
            label = 'Fresh build + this family' if engine else 'Rerun this quality family'
            return _command(_argv_text(narrowed), label, 'Selects this cohort only; retains the original mask mode and options.')
    if focused and focus:
        phase = focus.get('phase')
        if phase in ('rust', 'python', 'node'):
            result = getattr(focused, phase)(focus.get('file' if phase == 'node' else 'id'), focus['plan'])
        elif target := focus.get('target'):
            result = focused.smoke(target, named=focus.get('named', False), family=family)
        else:
            result = None
        if result is not None:
            if result.command:
                label = 'Rerun proof-target group' if focus.get('target') else 'Focused diagnostic'
                if label == 'Rerun proof-target group' and focus.get('named'):
                    label = f'Rerun named checks for {family}' if family else 'Rerun named checks'
                return _command(result.command, label, result.note)
            if result.note:
                return _fallback(argv, result.note)
    note = row.limit
    if not note and row.path[0] == 'Generated smoke':
        note = 'There is no individual smoke-check selector.'
    if engine:
        note = (note + ' A check against the currently installed publication would not replay this generation.').lstrip()
    return _fallback(argv, note)


def _fallback(argv, note):
    action = '<a href="#rerun">Use the suite rerun</a>.' if argv else 'No runnable command recorded.'
    return f'<p class="muted">{action} {_text(note)}</p>'


def _render_entry(row, opened, indexed, promoted, entries, rerun):
    has_clock = not row.purpose or valid_duration(row.elapsed_ms)
    observations = ' · '.join(filter(None, (row.count, _duration(row.elapsed_ms) if has_clock else '')))
    summary = f'<span>{_text(row.path[-1])}</span>{_badge(row.status)}'
    if observations:
        summary += f' <span class="muted">{_text(observations)}</span>'
    anchor = f'id="{row.anchor}" tabindex="-1"'
    if not (row.children or row.reason or row.detail or row.command or row.purpose or row.mismatch or row.purpose_path):
        return f'<p class="leaf" {anchor}>{summary}</p>'
    if isinstance(row.purpose, str) and not (row.children or row.reason or row.command or row.mismatch):
        return f'<div class="leaf" {anchor}><p>{summary}</p>{_purpose(row, entries)}{_details(row)}</div>'
    flag = ' open' if row.path in opened else ''
    if row.ident in indexed:
        body = _purpose(row, entries) + f'<p><a href="#failure-{row.ident}">Read failure diagnostic</a></p>'
    elif row.ident in promoted:
        body = f'<p><a href="#failure-{promoted[row.ident]}">Read this check’s diagnostic</a></p>'
    else:
        comparison = _comparison(row.mismatch)
        reason = f'<p>{_text(_bounded(row.reason))}</p>' if row.reason and not comparison else ''
        if row.example and row.path[0] == 'Generated smoke':
            evidence = _check_evidence(row, rerun(row))
        else:
            evidence = _details(row)
        body = reason + comparison + _purpose(row, entries) + evidence
    children = ''.join(_render_entry(child, opened, indexed, promoted, entries, rerun) for child in row.children)
    return f'<details {anchor}{flag}><summary>{summary}</summary>{body}{children}</details>'


def _digest(text):
    return base64.b64encode(hashlib.sha256(text.encode('utf-8')).digest()).decode('ascii')


def _html(view, *, run, report, exit_code, selectors, suite, host, engine, serial, rerun_argv, elapsed_ms,
          focused, publication_sha256):
    verdict = _status(exit_code)
    status = _badge(verdict, overall=True)
    argv = _argv_text(rerun_argv)
    suite_text = ', '.join(selectors) or (suite or 'Not recorded')
    if suite == 'all':
        suite_text += ' (unit + generated + integration)'
    elif suite == 'all-small':
        suite_text += ' (unit + generated + integration-small)'
    publication = publication_sha256 or report.get('publication_sha256') or _object(report.get('publication')).get('sha256')
    if engine and serial:
        host += ' · serial build requested'
    meta = [('Selected suite', suite_text), ('Test-process wall time' if engine else 'Test-run wall time',
                                             _duration(elapsed_ms)), ('Run ID', run.name), ('Execution', host)]
    if publication:
        meta.append(('Publication fingerprint', publication))
    facts = ''.join(f'<div><dt>{_text(name)}</dt><dd>{_text(value)}</dd></div>' for name, value in meta)
    overview = ''.join(f'<li><a href="#{row.anchor}">{_text(row.path[0])}</a>{_badge(row.status)}'
                       f'<span>{_text(_duration(row.elapsed_ms))}</span>'
                       f'<span>{_text(row.count or "—")}</span></li>' for row in view.roots
                       if row.path[0] in (*_LABELS.values(), 'Quality'))
    failures = [row for row in view.entries.values()
                if row.status in _BAD and (row.reason or row.example_path) and not row.example]
    first = (failures[0].example_path or failures[0].path) if failures else ()
    opened = {first[:index] for index in range(1, len(first) + 1)}
    indexed = {row.ident for row in failures}
    promoted = {}

    def rerun(row):
        return _action(row, focused, rerun_argv, selectors, engine)

    if failures:
        index = []
        diagnostics = []
        shown_designs = set()
        for row in failures:
            name = _text(' › '.join(row.path))
            index.append(f'<li><a href="#failure-{row.ident}">{name}</a></li>')
            sample = view.entries.get(row.example_path)
            if sample and sample.example:
                promoted[sample.ident] = row.ident
                comparison = _comparison(sample.mismatch)
                reason = '' if comparison else f'<p>{_text(_bounded(sample.reason))}</p>'
                counts = f'<p class="muted">{_text(row.count)}</p>' if row.count else ''
                design_card = view.entries.get(sample.purpose_path)
                design = _object(design_card.purpose).get('Design') if design_card else None
                context = ''
                if design and sample.purpose_path not in shown_designs:
                    shown_designs.add(sample.purpose_path)
                    context = f'<p><strong>Why this case exists:</strong> {_text(_bounded(design, 512))}</p>'
                diagnostics.append(f'<article id="failure-{row.ident}"><h3>{name}</h3>{reason}{comparison}{counts}'
                                   f'<p><strong>Check:</strong> {_text(sample.path[-1])}</p>'
                                   f'{context}{_purpose(sample, view.entries)}'
                                   f'{_check_evidence(sample, rerun(sample))}'
                                   f'{_entry_link(view.entries, sample.path, "Show check in evidence tree")}</article>')
                continue
            original = ''
            if not row.command and row.focus and row.focus.get('phase') in ('python', 'rust', 'node'):
                shard = view.entries[row.path[:2]]
                if shard.command:
                    original = f'<p><a href="#{shard.anchor}">Original shard command</a></p>'
            comparison = _comparison(row.mismatch) if row.example_path is None else ''
            diagnostics.append(f'<article id="failure-{row.ident}"><h3>{name}</h3>'
                               f'<p>{_text(_bounded(row.reason))}</p>'
                               f'{comparison}{_purpose(row, view.entries)}{rerun(row)}'
                               f'{_details(row)}{original}<p><a href="#{row.anchor}">Find in evidence tree</a></p></article>')
        links = f'<ol>{"".join(index[:5])}</ol>'
        if len(index) > 5:
            links += f'<details><summary>{len(index) - 5} more locations</summary><ol start="6">{"".join(index[5:])}</ol></details>'
        callout = f'<section><h2>Failures and errors</h2>{links}{"".join(diagnostics)}</section>'
    else:
        observed = [(row.path[0], row.elapsed_ms) for row in view.roots if valid_duration(row.elapsed_ms)]
        phase_names = {f'{phase.capitalize()} subprocess' for phase in _LABELS}
        observed.extend(step for step in view.time_steps if step[0] not in phase_names)
        slow = sorted(observed, key=lambda item: item[1], reverse=True)[:5]
        rows = ''.join(f'<li>{_text(name)} · {_text(_duration(value))}</li>' for name, value in slow)
        callout = (f'<section><h2>Slowest measured steps</h2><ul>{rows}</ul>'
                   '<p class="muted">Intervals may overlap; do not add them to estimate wall time.</p></section>') if rows else ''
    command = (_command(argv, 'Fresh build + same suite' if engine else 'Rerun same suite',
                        'Keeps the original engine, suite order and serial option; builds a new generation.' if engine
                        else 'Keeps the original public options and creates fresh evidence.') if argv
               else '<p class="muted">No runnable command recorded.</p>')
    tree = ''.join(_render_entry(row, opened, indexed, promoted, view.entries, rerun) for row in view.roots)
    steps = ''.join(f'<li>{_text(name)} · {_text(_duration(value))}</li>' for name, value in view.time_steps)
    timing = (f'<details class="extras"><summary>Measured steps in recorded order</summary><ol>{steps}</ol>'
              '<p class="muted">Intervals may overlap.</p></details>') if steps else ''
    artifacts = ', '.join(f'<code>{name}</code>' for name in (*REPORT_MEMBERS, 'runner.log'))
    csp = ("default-src 'none'; base-uri 'none'; form-action 'none'; "
           f"style-src 'sha256-{_digest(_STYLE)}'; script-src 'sha256-{_digest(_SCRIPT)}'")
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="{_text(csp)}">'
            f'<title>Barry tests · {_text(verdict.upper())}</title><style>{_STYLE}</style></head>'
            f'<body><main><header><p class="eyebrow">Barry · Test results</p><h1>{status} '
            f'<span class="muted">(exit {_text(exit_code)})</span></h1><dl class="meta">{facts}</dl></header>'
            f'<section aria-label="Phase overview"><h2>Overview</h2><ul class="overview">{overview}</ul></section>'
            f'{callout}<section id="rerun"><h2>Rerun</h2>{command}</section>'
            f'<section class="tree"><h2>Explore evidence</h2>{tree}{timing}</section>'
            f'<footer>This view explains the recorded exit; it is not replay or qualification evidence. '
            f'Adjacent raw evidence, when produced: {artifacts}.</footer></main><script>{_SCRIPT}</script></body></html>\n')


def write_report(destination, *, run, report, exit_code, selectors, host, engine, serial, rerun_argv,
                 elapsed_ms, error=None, focused=None, publication_sha256=None, timing=None):
    """Project one owned attempt; atomically publish a new file without replacement."""
    run, destination = Path(run), Path(destination)
    check_output_path(destination)
    if os.path.lexists(destination):
        raise FileExistsError(f'HTML report already exists: {destination}')
    view, suite = _projection(run, report, selectors, exit_code, error, timing)
    native = _object(report)
    if not valid_duration(elapsed_ms):
        elapsed_ms = _clock(native) if report is not None else _object(timing).get('elapsed_ms')
    document = _html(view, run=run, report=native, exit_code=exit_code, selectors=selectors,
                     suite=suite, host=host, engine=engine, serial=serial, rerun_argv=rerun_argv,
                     elapsed_ms=elapsed_ms, focused=focused, publication_sha256=publication_sha256)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n',
                                     prefix=f'.{destination.name}.', dir=destination.parent,
                                     delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(document)
            stream.close()
            os.link(temporary, destination)
        finally:
            temporary.unlink()


def write_container_report(destination, *, run, report, attempt, engine, serial):
    """Render the portable view from one validated container attempt."""
    argv = ["python3", "tools/build.py", f"--{engine}"]
    if serial:
        argv.append("--serial")
    selectors = attempt["suites"]
    for selector in selectors:
        argv.extend(("--suite", selector))
    write_report(destination, run=run, report=report, exit_code=attempt["exit_code"], selectors=selectors,
                 host=f"{engine.capitalize()} container ({attempt['host']})", engine=engine, serial=serial,
                 rerun_argv=argv, elapsed_ms=attempt.get("elapsed_ms"), publication_sha256=attempt["publication_sha256"])
