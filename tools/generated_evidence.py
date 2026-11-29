# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exclusive durable generated evidence and authenticated source snapshots."""
from __future__ import annotations
import base64
import hashlib
import math
import os
import time
from contextlib import contextmanager
from pathlib import Path
import test_support


def valid_duration(value):
    return type(value) in (int, float) and value >= 0 and (
        type(value) is int or math.isfinite(value))


def validate_timing(timing):
    if (type(timing) is not dict or not valid_duration(timing.get("elapsed_ms"))
            or type(timing.get("steps")) is not list
            or any(type(step) is not dict or not isinstance(step.get("name"), str)
                   or not step["name"] or not valid_duration(step.get("elapsed_ms"))
                   for step in timing["steps"])):
        raise ValueError("invalid native test timing")


class Timing:
    def __init__(self):
        self.started = time.monotonic()
        self.steps = []

    def observe(self, name, elapsed_ms):
        self.steps.append({"name": name, "elapsed_ms": elapsed_ms})

    @contextmanager
    def step(self, name):
        started = time.monotonic()
        try:
            yield
        finally:
            self.observe(name, (time.monotonic() - started) * 1000)

    def snapshot(self):
        return {"elapsed_ms": (time.monotonic() - self.started) * 1000,
                "steps": self.steps.copy()}


def check_output_path(path):
    """Refuse symlinks within the writer boundary, not unrelated host aliases such as macOS /var."""
    path = Path(path)
    ancestors = (path, *path.parents)
    campaign = next((part for part in ancestors
                     if part.name.startswith('campaign-') and part.name[9:].isdigit()), None)
    owned = []
    for part in ancestors:
        owned.append(part)
        if campaign is None or part == campaign:
            break
    for part in owned:
        if part.is_symlink():
            raise ValueError(f'symlink writer path: {part}')


def safe_directory(path, *, fresh=True):
    path = Path(path)
    check_output_path(path)
    if fresh:
        path.mkdir(parents=True, exist_ok=False)
    elif not path.is_dir():
        raise ValueError(f'missing output directory: {path}')
    return path


def atomic_json(path, value):
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f'symlink output: {path}')
    temporary = path.with_name(path.name + '.tmp')
    stream = temporary.open('xb')
    try:
        with stream:
            stream.write(test_support.canonical(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


class DurableRows:
    def __init__(self, path):
        self.stream = Path(path).open('xb')
        self.count = 0
    def append(self, row):
        self.stream.write(test_support.canonical(row))
        self.stream.flush()
        self.count += 1
        if self.count % 50 == 0:
            os.fsync(self.stream.fileno())
    def close(self):
        if not self.stream.closed:
            self.stream.flush()
            os.fsync(self.stream.fileno())
            self.stream.close()
    def __enter__(self):
        return self
    def __exit__(self, *unused):
        self.close()


def prepare_campaign_input(task):
    """Apply qualification-only dimension bounds after neutral authentication."""
    image, ref = test_support.prepare_input(task)
    if not (768 <= min(image.size) <= 1536 and 1024 <= max(image.size) <= 2048):
        image.close()
        raise ValueError('image dimensions outside campaign bounds')
    return image, ref


def freeze_sources(path, sources, *, root, hash_only=()) -> dict:
    """Freeze authenticated text, keeping models and selected policy hash-only."""
    import prepare_consumers
    root = Path(root)
    hash_only_paths = {(root / name).resolve() for name in hash_only}
    files, models, nonexecution = {}, {}, {}
    for name, facts in sources.items():
        source = root / name
        if source.resolve() in hash_only_paths or name.endswith(".pt"):
            if test_support.file_hash(source) != facts["sha256"]:
                raise ValueError("source/model drift during snapshot: " + name)
            (models if name.endswith(".pt") else nonexecution)[name] = facts
            continue
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != facts["sha256"]:
            raise ValueError("source drift during snapshot: " + name)
        files[name] = {**facts, "encoding": "base64", "content": base64.b64encode(data).decode("ascii")}
    prepare_consumers.publish(path, {"schema_version": 2, "files": files, "models": models,
                                    "hash_only_nonexecution": nonexecution})
    return prepare_consumers.identity(path)


