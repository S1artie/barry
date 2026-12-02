# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Process-local CPU topology and bounded functional owner admission."""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from math import ceil
import multiprocessing
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import threading
import time
from typing import Callable


def positive_workers(value):
    count = int(value)
    if count < 1:
        raise ValueError("functional workers must be positive")
    return count


def _read_cpu_mask(path, allowed):
    """Parse kernel CPU list notation without expanding unadmitted ranges."""
    cpus = set()
    for item in path.read_text(encoding="ascii").strip().split(","):
        if re.fullmatch(r"[0-9]+(?:-[0-9]+)?", item) is None:
            raise ValueError(f"malformed CPU list: {path}")
        first, _, last = item.partition("-")
        lo, hi = int(first), int(last or first)
        if lo > hi:
            raise ValueError(f"reversed CPU range: {path}")
        cpus.update(cpu for cpu in allowed if lo <= cpu <= hi)
    return frozenset(cpus)


def linux_core_groups(allowed, cpu_root):
    """Partition only admitted logical CPUs into symmetric physical siblings."""
    if not allowed:
        raise ValueError("empty CPU affinity")
    members = {}
    for cpu in allowed:
        path = cpu_root / f"cpu{cpu}/topology/thread_siblings_list"
        siblings = _read_cpu_mask(path, allowed)
        if cpu not in siblings:
            raise ValueError(f"CPU missing from its own sibling list: {path}")
        members[cpu] = siblings
    if any(members[sibling] != group for group in members.values() for sibling in group):
        raise ValueError("CPU sibling lists do not partition the allowed CPUs")
    return tuple(dict.fromkeys(members[cpu] for cpu in sorted(members)))


def darwin_physical_cores(key):
    return int(subprocess.check_output(("/usr/sbin/sysctl", "-n", key), stderr=subprocess.PIPE))


def _linux_tier(allowed, cpu_root, pmu_root):
    try:
        groups = linux_core_groups(allowed, cpu_root)
    except (OSError, ValueError):
        return len(allowed), "sched_getaffinity (logical)"

    try:
        capacities = []
        for group in groups:
            values = {int((cpu_root / f"cpu{cpu}/cpu_capacity").read_text(encoding="ascii"))
                      for cpu in group}
            if len(values) != 1 or min(values) <= 0:
                raise ValueError("incomplete CPU capacity tier")
            capacities.append(values.pop())
        if len(set(capacities)) > 1:
            return capacities.count(max(capacities)), "sysfs cpu_capacity (fastest physical tier)"
    except (OSError, ValueError):
        pass

    try:
        fast = _read_cpu_mask(pmu_root / "cpu_core/cpus", allowed)
        slow = _read_cpu_mask(pmu_root / "cpu_atom/cpus", allowed)
        if (fast and not fast & slow and fast | slow == allowed
                and all(group <= fast or group <= slow for group in groups)):
            return sum(group <= fast for group in groups), "sysfs cpu_core/cpus (physical Core tier)"
    except (OSError, ValueError):
        pass
    return len(groups), "sysfs thread_siblings_list (physical)"


def _mount_path(field):
    # proc mountinfo escapes space, tab, newline and literal backslash in paths.
    return PurePosixPath(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), field))


def linux_cpu_quota(proc_root):
    """Return (smallest visible positive ratio, saw bandwidth data)."""
    memberships = {}
    try:
        cgroup = (proc_root / "cgroup").read_text()
        mounts = (proc_root / "mountinfo").read_text()
    except (OSError, ValueError):
        return None, False
    for line in cgroup.splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3:
            continue
        hierarchy, controllers, name = fields
        path = PurePosixPath(name)
        if not path.is_absolute() or ".." in path.parts:
            continue
        if hierarchy == "0" and controllers == "":
            memberships["cgroup2"] = path
        elif "cpu" in controllers.split(","):
            memberships["cgroup"] = path

    # Usually membership includes the mount's root. A cgroup namespace can
    # instead present membership relative to that root (including just `/`).
    locations = {}
    for line in mounts.splitlines():
        before, sep, after = line.partition(" - ")
        fields, filesystem = before.split(), after.split()
        if not sep or len(fields) < 6 or len(filesystem) < 3:
            continue
        kind = filesystem[0]
        if kind not in memberships or (kind == "cgroup" and "cpu" not in filesystem[2].split(",")):
            continue
        mounted_root, mountpoint = (_mount_path(field) for field in fields[3:5])
        if any(not path.is_absolute() or ".." in path.parts for path in (mounted_root, mountpoint)):
            continue
        membership = memberships[kind]
        direct = membership.is_relative_to(mounted_root)
        relative = membership.relative_to(mounted_root if direct else "/")
        locations.setdefault(kind, []).append((direct, Path(mountpoint), relative))

    quotas = []
    observed = False
    for kind, mounts in locations.items():
        has_direct = any(direct for direct, _, _ in mounts)
        for direct, mountpoint, relative in mounts:
            if has_direct and not direct:
                continue
            level = mountpoint / relative
            if not level.is_dir():
                continue
            while True:
                try:
                    if kind == "cgroup2":
                        amount, period = (level / "cpu.max").read_text(encoding="ascii").split()
                        amount = -1 if amount == "max" else positive_workers(amount)
                    else:
                        amount = int((level / "cpu.cfs_quota_us").read_text(encoding="ascii"))
                        period = (level / "cpu.cfs_period_us").read_text(encoding="ascii")
                    period = int(period)
                    if period > 0 and (amount == -1 or amount > 0):
                        observed = True
                        if amount > 0:
                            quotas.append(Fraction(amount, period))
                except (OSError, ValueError):
                    pass
                if level == mountpoint:
                    break
                level = level.parent
    return min(quotas, default=None), observed


def _process_cpus():
    try:
        count = getattr(os, "process_cpu_count", os.cpu_count)()
    except OSError:
        count = None
    return count if type(count) is int and count > 0 else None


def process_capacity():
    """Count executing-process CPUs, flooring fractional Linux CPU quotas."""
    count = _process_cpus() or 1
    if sys.platform == "linux":
        try:
            count = min(count, len(os.sched_getaffinity(0)) or 1)
        except (AttributeError, OSError):
            pass
        quota, _ = linux_cpu_quota(Path("/proc/self"))
        if quota is not None:
            count = min(count, max(1, int(quota)))
    return count


def resolve_workers(*, cpu_root=Path("/sys/devices/system/cpu"),
                    pmu_root=Path("/sys/bus/event_source/devices"), proc_root=Path("/proc/self")):
    """Resolve once where tests execute; optional topology does not imply zero CPUs."""
    affinity = quota = None
    quota_observed = False
    count = None
    if sys.platform == "linux":
        try:
            affinity = sorted(os.sched_getaffinity(0)) or None
        except (OSError, AttributeError):
            pass
        if affinity is not None:
            count, source = _linux_tier(set(affinity), cpu_root, pmu_root)
        quota, quota_observed = linux_cpu_quota(proc_root)
    elif sys.platform == "darwin":
        for key in ("hw.perflevel0.physicalcpu", "hw.physicalcpu"):
            try:
                physical = darwin_physical_cores(key)
                if physical > 0:
                    count, source = physical, f"sysctl {key}"
                    break
            except (OSError, ValueError, subprocess.CalledProcessError):
                pass
    visible = len(affinity) if affinity is not None else _process_cpus()
    if count is None:
        count, source = (visible, "process-visible logical CPUs") if visible else (1, "last resort")
    return {"workers": min(count, ceil(quota)) if quota is not None else count,
            "smoke_workers": min(count, max(1, int(quota))) if quota is not None else count,
            "tier_source": source, "tier_cpus": count, "affinity": affinity, "visible_cpus": visible,
            "quota": str(quota) if quota is not None else "unlimited" if quota_observed else "unknown"}


def session_shard_count(groups, workers, participants):
    """Fit independent groups into whole scanner allocations; preserve one owner on small hosts."""
    return min(groups, max(1, workers // participants))


@dataclass(frozen=True)
class Job:
    key: str
    work: Callable
    weight: int = 1
    resources: tuple[str, ...] = ()
    exclusive: bool = False


def _observe(job, label, credits, progress=None):
    if progress is None:
        print(f"functional {label} start {job.key} (credits={credits})", flush=True)
    else:
        progress(f"[{job.key}] {label} ...")
    started = time.monotonic_ns()
    try:
        result, error = job.work(), None
    except BaseException as failure:
        result, error = None, failure
    finished = time.monotonic_ns()
    try:
        if progress is None:
            print(f"functional {label} finish {job.key} (credits={credits})", flush=True)
        else:
            status = "failed" if error is not None else "ok"
            progress(f"[{job.key}] {label} {status} ({(finished - started) / 1e6:.1f} ms)")
    except BaseException as failure:
        result, error = None, failure
    return started, finished, result, error


def _schedule(jobs, workers, label, executor, on_cancel=None, progress=None, on_timing=None):
    jobs = list(jobs)
    if (type(workers) is not int or workers < 1 or len({job.key for job in jobs}) != len(jobs)
            or any(type(job.weight) is not int or job.weight < 1 for job in jobs)):
        raise ValueError(f"invalid functional job plan: {label}")
    started = time.monotonic()
    events = []
    results = [None] * len(jobs)
    active = {}
    pending = list(enumerate(jobs))
    free = workers
    held = set()

    def weight(job):
        return workers if job.exclusive else job.weight

    def observe(key, begin, end):
        events.extend(((begin, 1), (max(begin + 1, end), -1)))
        if on_timing is not None:
            on_timing(key, (end - begin) / 1e6)

    def record(key, observation):
        begin, end, result, error = observation
        observe(key, begin, end)
        if error is not None:
            raise error
        return result

    try:
        if executor is None:
            for index, job in pending:
                results[index] = record(job.key, _observe(job, label, weight(job), progress))
            return results
        while pending or active:
            for index, job in tuple(pending):
                credits = weight(job)
                # A preserved scanner allocation may exceed a small worker
                # quota. Admit it only alone, without charging fictitious credits.
                if (active and credits > free) or held.intersection(job.resources):
                    if job.exclusive:
                        break
                    continue
                future = executor.submit(_observe, job, label, credits, progress)
                active[future] = (index, job, credits)
                pending.remove((index, job))
                free -= credits
                held.update(job.resources)
                if free <= 0:
                    break
            finished, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in finished:
                index, job, credits = active.pop(future)
                free += credits
                held.difference_update(job.resources)
                results[index] = record(job.key, future.result())
        return results
    except BaseException:
        if on_cancel is not None:
            on_cancel()
        for future in active:
            future.cancel()
        raise
    finally:
        if active:
            wait(active)
            for future, (_, job, _) in active.items():
                if not future.cancelled() and future.exception() is None:
                    begin, end, _, _ = future.result()
                    observe(job.key, begin, end)
        peak = running = 0
        for _, change in sorted(events):
            running += change
            peak = max(peak, running)
        timing = f"peak_jobs={peak} wall_ms={(time.monotonic() - started) * 1000:.1f}"
        if progress is None:
            print(f"functional {label} {timing}", flush=True)
        else:
            progress(f"{label}: {timing}")


def run_jobs(jobs, workers, *, label, on_cancel=None, progress=None, on_timing=None):
    """Reserve credits/resources until exit; report finished work on the coordinator."""
    if workers == 1:
        return _schedule(jobs, workers, label, None, on_cancel, progress, on_timing)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="functional") as executor:
        return _schedule(jobs, workers, label, executor, on_cancel, progress, on_timing)


def ordered_spawn(function, items, workers, *, label):
    """Bound independent CPU render jobs, returning their metadata in plan order."""
    jobs = [Job(str(index), partial(function, item)) for index, item in enumerate(items)]
    if workers == 1 or len(jobs) < 2:
        return _schedule(jobs, workers, label, None)
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs)),
                             mp_context=multiprocessing.get_context("spawn")) as executor:
        return _schedule(jobs, workers, label, executor)


class AdmissionCancelled(RuntimeError):
    """New work rejected during scheduler shutdown."""


class SharedGate:
    """Writer-preferring finite/lifecycle gate; cancellation never prevents cleanup."""

    def __init__(self):
        self._changed = threading.Condition()
        self._readers = self._writers_waiting = 0
        self._writing = self._cancelled = False

    def cancel(self):
        with self._changed:
            self._cancelled = True
            self._changed.notify_all()

    @contextmanager
    def hold(self, exclusive=False, *, cleanup=False):
        with self._changed:
            self._writers_waiting += int(exclusive)
            if exclusive:
                self._changed.notify_all()
            try:
                self._changed.wait_for(lambda: (self._cancelled and not cleanup) or (
                    not self._writing and (not self._readers if exclusive else not self._writers_waiting)))
                if self._cancelled and not cleanup:
                    raise AdmissionCancelled("functional execution cancelled")
                if exclusive:
                    self._writing = True
                else:
                    self._readers += 1
            finally:
                self._writers_waiting -= int(exclusive)
                self._changed.notify_all()
        try:
            yield
        finally:
            with self._changed:
                if exclusive:
                    self._writing = False
                else:
                    self._readers -= 1
                self._changed.notify_all()
