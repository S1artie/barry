# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Resolve Homebrew package ownership and license records for host tools."""

from __future__ import annotations

import json
from pathlib import Path
import re


_CELLARS = (Path("/opt/homebrew/Cellar"), Path("/usr/local/Cellar"))
_NOTICE = re.compile(r"^(?:licen[cs]es?|copying|copyrights?|notices?|authors?|acknowledg(?:e)?ments?|contributors?)(?:[._-].*)?$", re.I)


def _unique(pairs):
    """Reject duplicate JSON keys rather than accepting ambiguous evidence."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate field in desktop notice manifest: {key}")
        result[key] = value
    return result


def _json(path: Path) -> dict:
    """Read a JSON object whose bytes are subsequently included in evidence."""
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream, object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError(f"desktop notice metadata must be a JSON object: {path}")
    return value


def _regular(path: Path) -> Path:
    """Resolve aliases once, requiring an existing ordinary source file."""
    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"desktop notice input is not a regular file: {path}")
    return resolved


def _inside(path: Path, root: Path) -> Path:
    """Keep package metadata and notices within their actual Cellar owner."""
    resolved = _regular(path)
    if not resolved.is_relative_to(root):
        raise ValueError(f"Homebrew notice/configuration escapes package {root}: {path}")
    return resolved


def _owner(source: Path, *, cellars=_CELLARS):
    """Recognize an actual Cellar formula/version after resolving opt aliases."""
    for cellar in cellars:
        if source.is_relative_to(cellar):
            parts = source.relative_to(cellar).parts
            if len(parts) < 3:
                raise ValueError(f"invalid Homebrew native source path: {source}")
            formula, version = parts[:2]
            root = cellar / formula / version
            if root.resolve(strict=True) != root or not source.is_relative_to(root):
                raise ValueError(f"invalid resolved Homebrew package root: {root}")
            return formula, version, root
    return None


def _notices(root: Path, required: tuple[str, ...]) -> list[Path]:
    """Collect notice files, not broad documentation or dependency directories."""
    selected = {root / item for item in required}
    # Include package-level acknowledgements and copyright-bearing README files;
    # README is deliberately included whole, not a potentially lossy excerpt.
    for child in root.iterdir():
        if child.is_file() and (_NOTICE.fullmatch(child.name) or child.name.lower().startswith("readme")):
            selected.add(child)
    for directory in (root / "share/doc", root / "LICENSES", root / "licenses"):
        if directory.exists():
            if directory.is_symlink() or not directory.is_dir():
                raise ValueError(f"invalid Homebrew notice directory: {directory}")
            for child in directory.rglob("*"):
                if child.is_symlink() and not child.resolve(strict=True).is_relative_to(root):
                    raise ValueError(f"escaping Homebrew notice symlink: {child}")
                if child.is_file() and (_NOTICE.fullmatch(child.name) or directory.name.lower() == "licenses"):
                    selected.add(child)
    for path in selected:
        _inside(path, root)
    return sorted(selected)
