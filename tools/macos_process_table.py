#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Read macOS PID/parent/birth identities without executing setuid ps.

The explicit Darwin-only dev prerequisite psutil includes unreaped processes.
Direct proc_listpids omitted an actual exited/unreaped child and was rejected.
Callers retain their original absolute subprocess timeout and PID-birth guards.
No package installation, utility copying, SDK payload or decoder occurs here.
"""
from __future__ import annotations

import importlib.metadata
import json
import math
import os
from pathlib import Path
import sys

PSUTIL_VERSION = "7.2.2"


def _psutil():
    """Require the pinned PID observer; missing or different versions fail closed."""
    try:
        import psutil
    except ImportError as error:
        raise RuntimeError("macOS browser ownership requires psutil 7.2.2; explicitly install .[dev] in the selected interpreter") from error
    if psutil.__version__ != PSUTIL_VERSION:
        raise RuntimeError("macOS browser ownership requires explicitly installed psutil 7.2.2")
    return psutil


def runtime_files() -> tuple[Path, ...]:
    """Return actual package code/native bytes and BSD grant for prepared custody."""
    psutil = _psutil()
    package = Path(psutil.__file__).resolve(strict=True).parent
    files = {path for path in package.rglob("*") if path.is_file()
             and "__pycache__" not in path.relative_to(package).parts and path.suffix != ".pyc"}
    distribution = importlib.metadata.distribution("psutil")
    licenses = {Path(distribution.locate_file(entry)).resolve(strict=True)
                for entry in distribution.files or ()
                if Path(entry).name == "LICENSE" and ".dist-info" in str(entry)}
    if not licenses:
        raise RuntimeError("psutil BSD redistribution notice missing from installed distribution")
    if sys.prefix != sys.base_prefix:
        files.add((Path(sys.prefix) / "pyvenv.cfg").resolve(strict=True))
    return tuple(sorted(files | licenses))


def snapshot() -> list[dict[str, int | str]]:
    """Return fresh identities, including unreaped processes; never cache births."""
    if sys.platform != "darwin":
        raise RuntimeError("macOS process observer required")
    psutil = _psutil()
    rows = []
    seen = set()
    for pid in psutil.pids():
        if pid <= 0:
            continue
        try:
            process = psutil.Process(pid)
            parent = process.ppid()
            born = process.create_time()
        except psutil.ZombieProcess as error:
            raise RuntimeError("unreaped process birth could not be observed") from error
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if pid in seen or parent < 0 or not math.isfinite(born) or born <= 0:
            raise RuntimeError("inconsistent actual process birth identity")
        seen.add(pid)
        rows.append({"pid": pid, "parent": parent, "started": born.hex()})
    if os.getpid() not in seen:
        raise RuntimeError("actual process table omitted its observer")
    return sorted(rows, key=lambda row: row["pid"])


if __name__ == "__main__":
    print(json.dumps(snapshot(), separators=(",", ":")))
