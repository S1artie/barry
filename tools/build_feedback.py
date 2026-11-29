# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Concise stderr feedback for explicit build and provisioning work."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import partial
import shlex
import sys
from threading import Lock


_LANE = ContextVar("build_feedback_lane", default=None)
_PROGRESS_LOCK = Lock()


@contextmanager
def lane(name):
    """Label nested progress from one concurrent product owner."""
    token = _LANE.set(name)
    try:
        yield
    finally:
        _LANE.reset(token)


def _progress(message, *, end="\n"):
    with _PROGRESS_LOCK:
        print(message, end=end, file=sys.stderr, flush=True)


@contextmanager
def step(description, *, live=False):
    """Announce work before waiting; never report success on an exception."""
    name = _LANE.get()
    if name is not None:
        description = f"[{name}] {description}"
    _progress(description + " ...", end="\n" if live or name is not None else "")
    completion = description if name is not None else ""
    try:
        yield
    except BaseException:
        _progress(completion + " failed!")
        raise
    else:
        _progress(completion + " ok!")


def command(args, *, live=False):
    """Display replayable argv without changing how the child is executed."""
    return step("  $ " + shlex.join(str(arg) for arg in args), live=live)


def product_checks(check, items, *, workers, label):
    """Run independent product checks, returning results in selection order."""
    items = list(items)
    if min(workers, len(items)) < 2:
        return [check(item) for _, item in items]
    from functional_workers import Job, run_jobs

    jobs = [Job(name, partial(check, item)) for name, item in items]
    return run_jobs(jobs, min(workers, len(jobs)), label=label, progress=_progress)
