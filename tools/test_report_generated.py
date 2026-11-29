# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Project native generated evidence without replaying it or retaining successful payloads."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import shlex
from typing import NamedTuple

from generated_evidence import valid_duration

_SMOKE = ("Generated smoke",)
_QUALITY = ("Quality",)
_SMOKE_RESULTS = "generated-smoke/results.json"
_SMOKE_NAMED = "generated-smoke/special-cases/outcomes.jsonl"
_QUALITY_ORDINARY = "outcomes.jsonl"
_QUALITY_NAMED = "special-cases/outcomes.jsonl"
_MISSING = "Detail unavailable/incomplete"
_PER_GROUP = 10
_PER_PAGE = 200
_EXCERPT_BYTES = 4096
_OTHER = "Other recorded checks"
_NO_MISMATCH = "Structured mismatch not recorded."


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return value if isinstance(value, (list, tuple)) else ()


def _bounded(text, limit=_EXCERPT_BYTES):
    if len(text) <= limit // 4:
        return text
    data = text.encode("utf-8", errors="replace")
    if len(data) <= limit:
        return text
    gap = "\n[… truncated …]\n"
    keep = (limit - len(gap.encode("utf-8"))) // 2
    return data[:keep].decode("utf-8", errors="ignore") + gap + data[-keep:].decode("utf-8", errors="ignore")


def _detail(row, location, *, assertion=None, smoke=False):
    parts = [location]
    if assertion:
        parts.append(f"Original assertion: {_bounded(assertion)}")
    options = row.get("options", row.get("request_options"))
    if isinstance(options, dict) and options:
        parts.append("Options: " + json.dumps(options, sort_keys=True, ensure_ascii=False))
    result = _mapping(row.get("result"))
    for key, label in (("elapsed_ms", "Scanner-reported time"),
                       ("outer_elapsed_ms", "Public API wall time"),
                       ("transport_wall_ms", "Transport wall time")):
        value = result.get(key)
        if valid_duration(value):
            parts.append(f"{label}: {format(value, '.6g') if type(value) is float else value} ms")
    command = row.get("command")
    if isinstance(command, list) and all(isinstance(arg, str) for arg in command):
        parts.append("Original command: " + shlex.join(command))
    if not smoke:
        for name in ("stderr", "stdout"):
            if isinstance(row.get(name), str) and row[name]:
                parts.append(f"{name}:\n{_bounded(row[name])}")
    return _bounded("\n".join(parts))


def _recorded_verdict(value):
    if value is True:
        return "passed"
    if value is False:
        return "failed"
    return "unknown"


def _focus(scope, *, named=False, family=None, smoke=True):
    result = {"target": scope[0], "named": named} if smoke and scope and scope[0] != "inputs" else {}
    if isinstance(family, str) and family:
        result["family"] = family
    return result or None


class _Journal:
    def __init__(self, path):
        self.path = path
        self.incomplete = False

    def __iter__(self):
        try:
            with self.path.open("rb") as stream:
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        break
                    yield row
                else:
                    return
        except (OSError, UnicodeError, ValueError):
            pass
        self.incomplete = True


class _Example(NamedTuple):
    label: str
    status: str
    reason: str
    location: str
    row: dict
    focus: dict | None = None
    elapsed_ms: int | float | None = None
    mismatch: dict | None = None
    purpose_path: tuple | None = None


class _Misses:
    """Keep the first ten by evidence identity, not journal arrival order."""

    def __init__(self, path, filename, total=0):
        self.path, self.filename, self.total = path, filename, total
        self.rows = {}
        self.incomplete = False

    def accepts(self, key):
        return key not in self.rows and (len(self.rows) < _PER_GROUP or key < max(self.rows))

    def add(self, key, example):
        if len(self.rows) == _PER_GROUP:
            del self.rows[max(self.rows)]
        self.rows[key] = example

    def first_reason(self):
        item = self.rows[min(self.rows)]
        return _bounded(f"{item.label}: {item.reason}", 320)

    @property
    def smoke(self):
        return self.filename in (_SMOKE_RESULTS, _SMOKE_NAMED)

    def label(self, key, labels):
        label = self.rows[key].label
        return f"{label} (record {key})" if labels[label] > 1 else label

    def headline(self):
        key = min(self.rows)
        item = self.rows[key]
        labels = Counter(example.label for example in self.rows.values())
        fields = {"reason": _bounded(f"{item.label}: {_example_reason(item)}", 320),
                  "detail": item.location, "focus": item.focus,
                  "example_path": (*self.path, self.label(key, labels))}
        if item.mismatch:
            fields["mismatch"] = item.mismatch
        else:
            fields["detail"] = _bounded(f"{item.location}\n{_NO_MISMATCH}")
        if item.purpose_path:
            fields["purpose_path"] = item.purpose_path
        return fields


def _example_reason(item):
    return item.mismatch["assertion"] if item.mismatch else item.reason


def _emit_misses(group, groups):
    # Allocate one detail to each nonempty group before allocating any second details.
    candidates = [(misses, sorted(misses.rows)) for misses in groups if misses.total]
    shown = [0] * len(candidates)
    budget = _PER_PAGE
    for slot in range(_PER_GROUP):
        for index, (_, keys) in enumerate(candidates):
            if budget and len(keys) > slot:
                shown[index] += 1
                budget -= 1
        if not budget:
            break
    for (misses, keys), count in zip(candidates, shown, strict=True):
        group((*misses.path, "Miss examples"), "partial" if misses.incomplete else "observed",
              reason=f"Showing {count:,} of {misses.total:,} misses. Evidence: {misses.filename}."
                     + (f" {_MISSING}." if misses.incomplete else ""))
        labels = Counter(misses.rows[key].label for key in (keys if misses.smoke else keys[:count]))
        for key in keys[:count]:
            item = misses.rows[key]
            fields = {}
            if item.mismatch:
                fields["mismatch"] = item.mismatch
            if item.purpose_path:
                fields["purpose_path"] = item.purpose_path
            detail = _detail(item.row, item.location, assertion=item.reason if item.mismatch else None,
                             smoke=misses.smoke)
            if misses.smoke and not item.mismatch and item.status == "failed":
                detail = _bounded(f"{_NO_MISMATCH}\n{detail}")
            group((*misses.path, misses.label(key, labels)), item.status, elapsed_ms=item.elapsed_ms,
                  reason=_bounded(_example_reason(item)), detail=detail, focus=item.focus, example=True, **fields)


class _Diagnostics:
    def __init__(self):
        self.counts = Counter()
        self.first = {}

    def add(self, path, status, reason, location=None, *, mismatch=None):
        key = path, status, reason
        self.counts[key] += 1
        if location:
            self.first.setdefault(key, (location, mismatch))

    def emit(self, group, *, focus=None):
        ordinals = Counter()
        for (path, status, reason), count in self.counts.items():
            ordinals[path] += 1
            label = {"not_run": "Blocked", "error": "Infrastructure error"}[status]
            location, mismatch = self.first.get((path, status, reason), ("", None))
            fields = {"mismatch": mismatch} if mismatch else {}
            group((*path, f"{label} {ordinals[path]}"), status,
                  count=f"{count:,} records" if count > 1 else None,
                  reason=_bounded(mismatch["assertion"] if mismatch else reason or _MISSING), detail=location,
                  focus=focus(path) if focus else None, **fields)


def _counts_text(counts, labels=None):
    return "; ".join(f"{count:,} {(labels or {}).get(status, status.replace('_', ' '))}"
                     for status, count in sorted(counts.items()) if type(count) is int and count > 0)


def _read_smoke_clocks(summary):
    owners = defaultdict(list)
    prefixes = {"ordinary owner": "ordinary", "named owner": "named"}
    for step in _rows(_mapping(summary.get("timing")).get("steps")):
        name, duration = step.get("name"), step.get("elapsed_ms")
        if not isinstance(name, str) or not valid_duration(duration):
            continue
        prefix, _, key = name.partition(": ")
        section = prefixes.get(prefix)
        if section:
            target, _, rest = key.partition("/")
            operation, _, shard = rest.partition("/")
            if target and operation:
                owners[section, target, operation].append((shard, duration))
    return owners


def _emit_owner_clocks(group, path, observations):
    for shard, duration in observations:
        label = f"Owner wall time · {shard}" if shard else "Owner wall time"
        group((*path, label), "observed", elapsed_ms=duration)


def _named_key(row):
    key = tuple(row.get(field) for field in ("target", "operation", "symbology", "case_id", "selection"))
    if not all(isinstance(part, str) and part for part in key[:4]):
        return None
    if key[4] is not None and not isinstance(key[4], str):
        return None
    return key


def _mismatch(value):
    value = _mapping(value)
    assertion = value.get("assertion")
    if not isinstance(assertion, str) or not assertion.strip() or not {"expected", "observed"} <= value.keys():
        return None
    result = {key: value[key] for key in ("assertion", "expected", "observed")}
    try:
        size = len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        return None
    return result if size <= _EXCERPT_BYTES else None


def _ordinary_presentation(presentation):
    notes, details = {}, {}
    titles = Counter()
    for check, meta in _mapping(presentation.get("ordinary_groups")).items():
        title = _mapping(meta).get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 160:
            continue
        for operation, description in _mapping(meta.get("descriptions")).items():
            if isinstance(description, str) and description.strip():
                notes[operation, check] = (title, _bounded(description))
                titles[operation, title] += 1
    for (operation, check), (title, description) in notes.items():
        if titles[operation, title] > 1 or title == _OTHER:
            notes[operation, check] = (f"{title} · {check}", description)
    for row in _rows(presentation.get("ordinary_details")):
        ordinal, status = _mapping(row).get("ordinal"), _mapping(row).get("status")
        if type(ordinal) is int and ordinal > 0 and status in ("failed", "error"):
            details.setdefault(ordinal, (status, _mismatch(row.get("mismatch"))))
    return notes, details


class _NamedPresentation:
    """Keep case prose once; associate only recorded variants with it."""

    def __init__(self, presentation):
        self.path = (*_SMOKE, "Named control designs")
        self.cases, self.mismatches = {}, {}
        self.variants = defaultdict(dict)
        for item in _rows(presentation.get("named_cases")):
            row = _mapping(item)
            family, case, title, design = (row.get(field) for field in ("symbology", "case_id", "title", "design"))
            if all(isinstance(part, str) and part.strip() for part in (family, case, title, design)):
                expectations = {key: value for key, value in _mapping(row.get("expectations")).items()
                                if isinstance(key, str) and isinstance(value, str) and value.strip()}
                self.cases.setdefault((family, case), (
                    (*self.path, family, f"{_bounded(title, 256)} · {case}"), _bounded(design), expectations))
        for item in _rows(presentation.get("named_details")):
            key = _named_key(_mapping(item))
            if key is not None and (mismatch := _mismatch(item.get("mismatch"))):
                self.mismatches.setdefault(key, mismatch)

    def record(self, key, status):
        case = key[2:4]
        if case in self.cases:
            self.variants[case].setdefault((key[0], key[1], key[4]), status)

    def purpose_path(self, key):
        case = self.cases.get(key[2:4])
        return case[0] if case else None

    def emit(self, group):
        if not self.cases:
            return
        group(self.path, "observed",
              count=f"{len(self.cases):,} control design{'s' if len(self.cases) != 1 else ''}")
        for family in dict.fromkeys(family for family, _ in self.cases):
            group((*self.path, family), "observed")
        for case, (path, design, expectations) in self.cases.items():
            variants = self.variants.get(case, {})
            purpose = {"Design": design}
            if expectations:
                purpose["Pass means"] = _bounded("\n".join(f"{key}: {value}" for key, value in expectations.items()))
            by_variant, by_targets = defaultdict(list), defaultdict(list)
            for (target, operation, selection), status in variants.items():
                by_variant[operation, selection, status].append(target)
            for (operation, selection, status), targets in by_variant.items():
                by_targets[tuple(sorted(targets)), operation, status].append(selection)
            purpose["Recorded variants"] = _bounded("\n".join(
                f"{', '.join(targets)} / {operation} "
                f"[{', '.join(selection if selection is not None else 'no selection recorded' for selection in selections)}]"
                f" — {('passed' if status == 'success' else status.replace('_', ' '))}"
                for (targets, operation, status), selections in by_targets.items()
            )) if by_targets else "None recorded."
            group(path, "observed", purpose=purpose)


def _named_status(counts, *, incomplete, lifecycle=False):
    if lifecycle or counts["error"]:
        return "error"
    if counts["failed"]:
        return "failed"
    if counts["not_run"]:
        return "partial" if counts["success"] else "not_run"
    return "passed" if counts["success"] and not incomplete else "partial"


def _project_named(run, path, summary, group, misses, *, smoke, owners=None, presentation=None):
    filename = _SMOKE_NAMED if smoke else _QUALITY_NAMED
    has_summary = isinstance(summary, dict)
    summary = _mapping(summary)
    counts = defaultdict(Counter)
    scopes = {tuple(call): None for call in _rows(summary.get("expected_calls"))
              if isinstance(call, (tuple, list)) and len(call) == 2}
    groups, seen = {}, set()
    lifecycle = set()
    diagnostics = _Diagnostics()
    journal = _Journal(run / filename)
    malformed = False
    if owners:
        for section, target, operation in owners:
            if section == "named":
                scopes.setdefault((target, operation), None)

    def named_diagnostic(out, row, key):
        if row.get("kind") == "lifecycle-error":
            scope = row.get("target", "Unknown target"), row.get("operation", "Unknown operation")
            lifecycle.add(scope)
            out.add((*path, *scope), "error", row.get("error", ""), filename)
        elif key and row.get("status") in ("error", "not_run"):
            target, operation, family, case, selection = key
            label = f"{case} [{selection}]" if selection is not None else case
            out.add((*path, target, operation), row["status"], row.get("error", ""),
                    _bounded(f"{filename} · first recorded location: {family}/{label}"))

    for row in journal:
        if row.get("kind") == "lifecycle-error":
            named_diagnostic(diagnostics, row, None)
            continue
        key = _named_key(row)
        status = row.get("status")
        if key is None or key in seen or status not in ("success", "failed", "error", "not_run"):
            malformed = True
            continue
        seen.add(key)
        if presentation is not None:
            presentation.record(key, status)
        target, operation, family, case, selection = key
        scope = target, operation
        scopes.setdefault(scope, None)
        family_path = (*path, *scope, family)
        for prefix in (path, (*path, target), (*path, *scope), family_path):
            counts[prefix][status] += 1
        if status == "failed":
            examples = groups.get(family_path)
            if examples is None:
                groups[family_path] = examples = _Misses(family_path, filename)
                misses.append(examples)
            examples.total += 1
            if examples.total <= _PER_GROUP:
                label = f"{case} [{selection}]" if selection is not None else case
                examples.add(examples.total, _Example(label, "failed", row.get("error") or "Named check missed.",
                    f"{filename} · {target}/{operation}/{family}/{label}", row,
                    _focus(scope, named=True, family=family, smoke=smoke),
                    mismatch=presentation.mismatches.get(key) if presentation is not None else None,
                    purpose_path=presentation.purpose_path(key) if presentation is not None else None))
        elif status != "success":
            named_diagnostic(diagnostics, row, key)

    scheduled, completed = summary.get("scheduled"), summary.get("completed")
    count = (f"{completed:,}/{scheduled:,} named checks completed"
             if type(scheduled) is int and type(completed) is int else None)
    incomplete = journal.incomplete or malformed or (type(scheduled) is int and len(seen) != scheduled)
    if incomplete:
        # The producer's summary mirrors these diagnostics. Use it when rows are unavailable,
        # but do not double count errors already seen in the surviving journal prefix.
        fallback = _Diagnostics()
        for row in _rows(summary.get("errors")):
            key = _named_key(row)
            named_diagnostic(fallback, row, key)
            if presentation is not None and key and row.get("status") in ("error", "not_run"):
                presentation.record(key, row["status"])
        diagnostics.counts |= fallback.counts
        for key, location in fallback.first.items():
            diagnostics.first.setdefault(key, location)
        for examples in groups.values():
            examples.incomplete = True
        for family, facts in _mapping(summary.get("per_type")).items():
            scheduled_family, completed_family, passed = (facts.get(key) for key in ("scheduled", "completed", "passed"))
            if type(scheduled_family) is int and type(completed_family) is int:
                status = "observed" if completed_family else "partial"
                group((*path, "Coverage recorded in summary", family), status,
                      count=f"{completed_family:,}/{scheduled_family:,} named checks completed",
                      detail=f"{passed:,} passed" if type(passed) is int else "")
        group((*path, "Journal detail"), "partial", reason=f"{_MISSING}: {filename}.")

    if summary.get("complete") is True:
        status = _recorded_verdict(summary.get("passed"))
    elif any(key[1] == "error" for key in diagnostics.counts):
        status = "error"
    elif not completed and any(key[1] == "not_run" for key in diagnostics.counts):
        status = "not_run"
    else:
        status = "partial"
    reason = {"failed": "" if groups else "One or more named checks missed; case detail was not recorded.",
              "not_run": "Scheduled named checks were blocked.",
              "partial": "Named coverage did not complete." if has_summary else
                         f"{_MISSING}: no named summary was produced."}.get(status, "")
    group(path, status, count=count, reason=reason, detail=_counts_text(counts[path], {"success": "passed"}))
    lifecycle_targets = {target for target, _ in lifecycle}
    for target in dict.fromkeys(target for target, _ in scopes):
        target_path = (*path, target)
        totals = counts[target_path]
        group(target_path, _named_status(totals, incomplete=incomplete, lifecycle=target in lifecycle_targets),
              count=_counts_text(totals, {"success": "passed"}))
    family_paths = defaultdict(list)
    for family_path in counts:
        if len(family_path) == len(path) + 3:
            family_paths[family_path[:-1]].append(family_path)
    for scope in scopes:
        scope_path = (*path, *scope)
        totals = counts[scope_path]
        group(scope_path, _named_status(totals, incomplete=incomplete, lifecycle=scope in lifecycle),
              count=_counts_text(totals, {"success": "passed"}))
        if owners is not None:
            _emit_owner_clocks(group, scope_path, owners.get(("named", *scope), ()))
        for family_path in family_paths[scope_path]:
            example = groups.get(family_path)
            totals = counts[family_path]
            if example and smoke:
                fields = example.headline()
            else:
                fields = {"reason": example.first_reason() if example else "",
                          "focus": _focus(scope, named=True, family=family_path[-1], smoke=smoke) if example else None}
            group(family_path, _named_status(totals, incomplete=incomplete),
                  count=_counts_text(totals, {"success": "passed"}), **fields)
    diagnostics.emit(group, focus=lambda p: _focus(p[len(path):], named=True, smoke=smoke))
    return completed if type(completed) is int else counts[path]["success"] + counts[path]["failed"] or None


def _ordinary_status(counts, *, lifecycle=False):
    if lifecycle or counts["error"]:
        return "error"
    if counts["failed"]:
        return "failed"
    if counts["unrecorded"] or counts["unknown"] or not counts["passed"]:
        return "partial"
    return "passed"


def _ordinary_count(counts, planned):
    observed = counts["passed"] + counts["failed"] + counts["error"]
    if planned is not None:
        return f"{observed:,}/{planned:,} ordinary checks observed"
    return f"{observed:,} ordinary checks observed" if observed else None


def _project_smoke_ordinary(summary, group, misses, owners, presentation):
    notes, details = _ordinary_presentation(presentation)
    plan, planned_targets, planned_behaviors = Counter(), Counter(), Counter()
    operations = defaultdict(lambda: defaultdict(Counter))
    purposes, rejections, failures = {}, {}, {}
    fallback_labels = defaultdict(Counter)
    diagnostics = _Diagnostics()
    error_scopes, error_targets = set(), set()

    def behavior(scope, row):
        check = _mapping(row).get("check")
        note = notes.get((scope[1], check)) if isinstance(check, str) else None
        title, purpose = note if note else (_OTHER, None)
        path = (*_SMOKE, *scope, title)
        if purpose:
            purposes[path] = purpose
        return path, operations[scope][path]

    for row in _rows(summary.get("ordinary_plan")):
        target, operation = _mapping(row).get("target"), _mapping(row).get("operation")
        if isinstance(target, str) and isinstance(operation, str):
            scope = target, operation
            cases = _rows(row.get("cases"))
            operations[scope]
            plan[scope] += len(cases)
            planned_targets[target] += len(cases)
            for case in cases:
                path, _ = behavior(scope, case)
                planned_behaviors[path] += 1
    for section, target, operation in owners:
        if section == "ordinary":
            operations[target, operation]

    for ordinal, item in enumerate(_rows(summary.get("outcomes")), 1):
        row = _mapping(item)
        target, operation = row.get("target"), row.get("operation")
        scope = (target if isinstance(target, str) else "Unknown target",
                 operation if isinstance(operation, str) else "Unknown operation")
        path, stats = behavior(scope, row)
        check = row.get("check")
        if path[-1] == _OTHER and isinstance(check, str) and check:
            fallback_labels[path][check] += 1
        status = _recorded_verdict(row.get("passed"))
        mismatch = None
        # Optional details can distinguish failed assertions from errored calls, not award a verdict.
        if status == "failed":
            status, mismatch = details.get(ordinal, ("failed", None))
        stats[status] += 1
        if status in ("failed", "error"):
            label = f"{row.get('control', 'Unknown control')}/{row.get('check', 'Unknown check')}"
            location = _bounded(f"{_SMOKE_RESULTS} · outcomes entry {ordinal} · {label}")
            reason = row.get("error")
            if status == "error":
                reason = reason if isinstance(reason, str) else "Ordinary check errored."
                evidence = _detail(row, location, assertion=reason, smoke=True) if mismatch else location
                diagnostics.add(path, "error", reason, evidence, mismatch=mismatch)
            else:
                examples = failures.get(path)
                if examples is None:
                    failures[path] = examples = _Misses(path, _SMOKE_RESULTS)
                    misses.append(examples)
                examples.total += 1
                if examples.total <= _PER_GROUP:
                    examples.add(ordinal, _Example(label, "failed",
                        reason if isinstance(reason, str) and reason else "Smoke check did not pass.",
                        location, row, _focus(scope, family=row.get("symbology")), mismatch=mismatch))
        elif status == "passed" and row.get("rejected") is True:
            if path in rejections:
                rejections[path][0] += 1
            else:
                rejections[path] = [1, ordinal, row]

    for item in _rows(summary.get("errors")):
        row = _mapping(item)
        target, operation, stage = (row.get(key) for key in ("target", "operation", "stage"))
        if isinstance(target, str) and target:
            error_targets.add(target)
            if isinstance(operation, str) and operation:
                operations[target, operation]
                error_scopes.add((target, operation))
        diagnostic_path = (*_SMOKE, "Lifecycle and authentication",
                           *(part for part in (target, operation, stage) if isinstance(part, str) and part))
        reason = row.get("error")
        diagnostics.add(diagnostic_path, "error", reason if isinstance(reason, str) else "", _SMOKE_RESULTS)

    counts, targets = defaultdict(Counter), defaultdict(Counter)
    for scope, behaviors in operations.items():
        for path, stats in behaviors.items():
            # A plan without a verdict does not prove that the owner never started the check.
            missing = planned_behaviors[path] - stats.total()
            if missing > 0:
                stats["unrecorded"] = missing
            counts[scope].update(stats)
        targets[scope[0]].update(counts[scope])
    for target, stats in targets.items():
        group((*_SMOKE, target), _ordinary_status(stats, lifecycle=target in error_targets),
              count=_ordinary_count(stats, planned_targets.get(target)))
    for scope, behaviors in operations.items():
        path = (*_SMOKE, *scope)
        stats = counts[scope]
        status = _ordinary_status(stats, lifecycle=scope in error_scopes)
        group(path, status, count=_ordinary_count(stats, plan.get(scope)), detail=_counts_text(stats),
              reason=_MISSING if status == "partial" else "")
        _emit_owner_clocks(group, path, owners.get(("ordinary", *scope), ()))
        for behavior_path, stats in behaviors.items():
            status = _ordinary_status(stats)
            fields = {}
            if example := failures.get(behavior_path):
                fields = example.headline()
            elif status == "partial":
                fields["reason"] = _MISSING
            if purpose := purposes.get(behavior_path):
                fields["purpose"] = purpose
            if rejection := rejections.get(behavior_path):
                rejected, ordinal, row = rejection
                label = f"{row.get('control', 'Unknown control')}/{row.get('check', 'Unknown check')}"
                unit = "rejection" if rejected == 1 else "rejections"
                note = f"{rejected:,} expected option {unit}; no call duration was recorded."
                evidence = _detail(row, f"{_SMOKE_RESULTS} · example: outcomes entry {ordinal} · {label}", smoke=True)
                fields["detail"] = _bounded("\n".join(filter(None, (fields.get("detail"), note, evidence))))
            if labels := fallback_labels.get(behavior_path):
                recorded = "Recorded check labels: " + "; ".join(
                    f"{_bounded(label, 128)} ({count:,})" for label, count in sorted(labels.items()))
                fields["detail"] = _bounded("\n".join(filter(None, (fields.get("detail"), recorded))))
            group(behavior_path, status, count=_counts_text(stats), **fields)

    def diagnostic_focus(path):
        if path[1] == "Lifecycle and authentication":
            return _focus(path[2:3]) if path[2:3] and path[2] in error_targets else None
        return _focus(path[1:3])

    diagnostics.emit(group, focus=diagnostic_focus)
    if not operations:
        if summary.get("special_only") is True:
            group((*_SMOKE, "Ordinary checks"), "not_run", reason="Not selected (--special-only).")
        else:
            group((*_SMOKE, "Ordinary checks"), "partial", reason=f"{_MISSING}: no ordinary checks were recorded.")
    return sum(totals["passed"] + totals["failed"] + totals["error"] for totals in targets.values())


def _project_probes(summary, group, misses):
    count = 0
    wire = "raw11" if "raw11" in summary else "raw10"
    for collection, name in (("cpp_witnesses", "C++ ABI selection"), (wire, "Malformed-wire recovery"),
                             ("browser_selftests", "Browser public API self-test")):
        rows = _rows(summary.get(collection))
        if not rows:
            continue
        counts = defaultdict(Counter)
        examples = {}
        for ordinal, row in enumerate(rows, 1):
            scope = (row.get("target", "Unknown target"),)
            status = _recorded_verdict(row.get("passed"))
            counts[scope][status] += 1
            count += status != "unknown"
            path = (*_SMOKE, "Witness probes", name, *scope)
            label = f"Probe {ordinal}" + (f" · {row['control']}" if row.get("control") else "")
            duration = row.get("elapsed_ms")
            elapsed_ms = duration if valid_duration(duration) else None
            if status != "failed":
                group((*path, label), status, elapsed_ms=elapsed_ms)
                continue
            if scope not in examples:
                examples[scope] = _Misses(path, _SMOKE_RESULTS)
                misses.append(examples[scope])
            examples[scope].total += 1
            if examples[scope].total <= _PER_GROUP:
                examples[scope].add(ordinal, _Example(label, "error", row.get("error") or "Witness probe failed.",
                    f"{_SMOKE_RESULTS} · {collection} entry {ordinal}", row, _focus(scope), elapsed_ms))
        for scope, totals in counts.items():
            example = examples.get(scope)
            status = "error" if example else _ordinary_status(totals)
            group((*_SMOKE, "Witness probes", name, *scope), status, count=f"{totals.total():,} probes",
                  reason=example.first_reason() if example else "", detail=_counts_text(totals),
                  focus=_focus(scope) if example else None)
    return count


def project_smoke(run, summary, group):
    """Emit generated-smoke branches from the native summary and fixed named journal."""
    if not isinstance(summary, dict):
        group((*_SMOKE, "Evidence"), "partial", reason=f"{_MISSING}: {_SMOKE_RESULTS} was not produced.")
        return "Smoke check count not recorded"
    misses = []
    owners = _read_smoke_clocks(summary)
    presentation = _mapping(summary.get("presentation"))
    if type(presentation.get("schema_version")) is not int or presentation["schema_version"] != 1:
        presentation = {}
    ordinary = _project_smoke_ordinary(summary, group, misses, owners, presentation)
    probes = _project_probes(summary, group, misses)
    named_presentation = _NamedPresentation(presentation) if presentation else None
    named = _project_named(run, (*_SMOKE, "Named coverage"), summary.get("special_cases"), group, misses,
                           smoke=True, owners=owners, presentation=named_presentation)
    if named_presentation is not None:
        named_presentation.emit(group)
    _emit_misses(group, misses)
    count = ordinary + probes + (named or 0)
    return f"{count:,} smoke check" + ("s" if count != 1 else "") if count else "Smoke check count not recorded"


_STRATA = {
    "by_subtype": "", "by_variant": "Variant", "by_mode": "Mode",
    "by_shape_and_linkage": "Shape/linkage", "by_subtype_and_supplement_length": "Subtype/supplement length",
    "by_supplement_presence": "Supplement", "by_stratum": "Stratum",
}


def _quality_strata(data, coordinates=()):
    for key, item in data.items():
        if not isinstance(item, dict):
            continue
        path = (*coordinates, key)
        if {"scheduled", "successes"} <= item.keys():
            yield path, item
        else:
            yield from _quality_strata(item, path)


def _quality_memberships(row):
    for field in ("family_strata", "itf_strata"):
        subtype = _mapping(row.get(field)).get("subtype")
        if subtype is not None:
            yield "by_subtype", (subtype,)
    for field, axis in (("aztec_variant", "by_variant"), ("maxicode_mode", "by_mode")):
        if field in row:
            yield axis, (str(row[field]),)
    if "databar_shape" in row and "databar_linkage" in row:
        yield "by_shape_and_linkage", (row["databar_shape"], row["databar_linkage"])
    retail = _mapping(row.get("retail_strata"))
    if "supplement_length" in retail:
        length = retail["supplement_length"]
        yield "by_subtype_and_supplement_length", (retail.get("subtype"), str(length))
        yield "by_supplement_presence", ("bare" if length == 0 else "supplemented",)
    dotcode = _mapping(row.get("dotcode_strata"))
    for field in ("writer_mask", "primed", "fold", "length", "shape", "role", "byte_length", "category", "scene_slot"):
        if field in dotcode:
            yield "by_stratum", (field, str(dotcode[field]).lower())
    if "rows" in dotcode and "columns" in dotcode:
        yield "by_stratum", ("dimensions", f"{dotcode['rows']}x{dotcode['columns']}")
    if all(field in dotcode for field in ("writer_mask", "fold", "length", "shape")):
        design = "/".join(str(dotcode[field]) for field in ("writer_mask", "fold", "length", "shape"))
        yield "by_stratum", ("physical_design", design)


def _quality_gate(group, path, facts, *, family, complete, subgate=False):
    scheduled, successes, required = (facts.get(key) for key in ("scheduled", "successes", "required"))
    counts = _mapping(facts.get("counts_by_status"))
    classified = type(facts.get("passed")) is bool
    status = _recorded_verdict(facts.get("passed")) if classified else "observed"
    observed = sum(count for key, count in counts.items() if key != "not_run" and type(count) is int)
    if type(successes) is int:
        observed = max(observed, successes)
    reason = ""
    if not complete and type(scheduled) is int and observed < scheduled:
        status = "partial" if observed else "not_run"
        noun = "gate" if classified else "stratum"
        reason = f"{observed:,}/{scheduled:,} samples observed; the {noun} did not complete."
    detail = _counts_text(counts)
    deadline_stops = facts.get("deadline_stops")
    if type(deadline_stops) is int:
        detail = f"{detail + '. ' if detail else ''}Deadline stops: {deadline_stops:,} (including passes)."
    if type(required) is int:
        floor = f"{required:,} required"
        if status == "failed" and type(successes) is int and type(scheduled) is int:
            reason = f"{successes}/{scheduled} succeeded; {floor}."
            if not subgate and successes >= required:
                reason += " A required subgate failed despite the pooled count meeting its floor."
        else:
            detail = f"{floor}. {detail}".rstrip()
    group(path, status, count=f"{successes}/{scheduled} successful samples"
          if type(successes) is int and type(scheduled) is int else None,
          reason=reason, detail=detail, focus=_focus(None, family=family, smoke=False) if status == "failed" else None)
    miss_count = sum(count for key, count in counts.items() if key not in ("success", "not_run") and type(count) is int)
    if not counts and type(scheduled) is int and type(successes) is int and complete:
        miss_count = max(0, scheduled - successes)
    return status in ("passed", "failed"), miss_count if status == "failed" else 0


def _quality_examples(run, group, by_family, *, check_partial):
    if not by_family and not check_partial:
        return
    journal = _Journal(run / _QUALITY_ORDINARY)
    for row in journal:
        family, index, status = (row.get(key) for key in ("symbology", "index", "status"))
        groups = by_family.get(family)
        if groups is None or type(index) is not int or status in (None, "success", "not_run"):
            continue
        coordinates = ((None, ()),)
        if len(groups) != 1 or (None, ()) not in groups:
            coordinates = (*coordinates, *_quality_memberships(row))
        for coordinate in coordinates:
            examples = groups.get(coordinate)
            if examples is None or not examples.accepts(index):
                continue
            ordinal = row.get("ordinal")
            location = f"{_QUALITY_ORDINARY} · {family} index {index}"
            if type(ordinal) is int:
                location += f" · ordinal {ordinal}"
            reason = str(status).replace("_", " ")
            if row.get("error"):
                reason += f": {row['error']}"
            examples.add(index, _Example(f"Sample {index}", "observed", reason, location, row))
    for groups in by_family.values():
        for examples in groups.values():
            examples.incomplete = journal.incomplete or len(examples.rows) < min(examples.total, _PER_GROUP)
    if journal.incomplete:
        group((*_QUALITY, "Ordinary journal detail"), "partial", reason=f"{_MISSING}: {_QUALITY_ORDINARY}.")


def project_quality(run, report, group):
    """Project ordinary family and subgate verdicts separately from named coverage."""
    settings = _mapping(report.get("settings"))
    facts_by_family = _mapping(report.get("per_type"))
    complete = report.get("complete") is True
    misses = []
    by_family = defaultdict(dict)
    gates = 0
    for family in _rows(settings.get("selected_types")):
        path = (*_QUALITY, family)
        facts = facts_by_family.get(family)
        if not isinstance(facts, dict):
            group(path, "not_run", reason=f"{_MISSING}: no family results were produced.")
            continue
        classified, miss_count = _quality_gate(group, path, facts, family=family, complete=complete)
        gates += classified
        if miss_count:
            examples = _Misses(path, _QUALITY_ORDINARY, miss_count)
            by_family[family][None, ()] = examples
            misses.append(examples)
        for field, caption in _STRATA.items():
            for coordinates, stratum in _quality_strata(_mapping(facts.get(field))):
                name = "/".join(coordinates)
                subpath = (*path, f"{caption}: {name}" if caption else name)
                classified, miss_count = _quality_gate(group, subpath, stratum, family=family,
                                                        complete=complete, subgate=True)
                gates += classified
                if miss_count:
                    examples = _Misses(subpath, _QUALITY_ORDINARY, miss_count)
                    by_family[family][field, coordinates] = examples
                    misses.append(examples)
    _quality_examples(run, group, by_family, check_partial=not complete and bool(facts_by_family))
    special = report.get("special")
    _project_named(run, (*_QUALITY, "Named gate"), special, group, misses, smoke=False)
    gates += isinstance(special, dict) and special.get("complete") is True and type(special.get("passed")) is bool
    diagnostics = _Diagnostics()
    for error in _rows(report.get("errors")):
        if isinstance(error, str):
            diagnostics.add((*_QUALITY, "Lifecycle and authentication"), "error", error, "results.json")
    diagnostics.emit(group)
    _emit_misses(group, misses)
    return f"{gates:,} quality gate" + ("s" if gates != 1 else "") if gates else "Quality gate count not recorded"
