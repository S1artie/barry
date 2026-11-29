# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Lossless common notice trees for Java and Android, bound to native receipts."""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path, PurePosixPath
import re
from urllib.parse import quote, unquote, urlsplit


PREFIX = "META-INF/barry/notices/"
INDEX = PREFIX + "index.json"
README = PREFIX + "README.md"
LICENSE = "META-INF/LICENSE"
CATEGORIES = {"barry": "Barry data", "crates": "Cargo dependencies", "rust": "Rust runtime",
              "toolchains": "Toolchains"}


def _facts(data):
    return {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate notice JSON key: {key}")
        result[key] = value
    return result


def _parts(path):
    if not isinstance(path, str) or re.search(r"[\\:\x00-\x1f\x7f]", path):
        raise ValueError(f"unsafe notice path: {path!r}")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"unsafe notice path: {path!r}")
    return parts


def _original_parts(path):
    parts = _parts(path)
    if len(parts) < 3 or parts[0] != "notices" or parts[1] not in CATEGORIES:
        raise ValueError(f"invalid native notice origin: {path}")
    return parts


def receipt_origins(receipts):
    """Project exact notice facts keyed by (platform, receipt-relative path)."""
    origins = {}
    for platform, receipt in receipts.items():
        inventory = receipt.get("inventory")
        if not isinstance(inventory, dict):
            raise ValueError(f"native notice inventory missing: {platform}")
        notices = {path: fact for path, fact in inventory.items() if path.startswith("notices/")}
        if "notices/barry/LICENSE" not in notices:
            raise ValueError(f"native MIT notice missing: {platform}")
        for path, fact in notices.items():
            _original_parts(path)
            if (not isinstance(fact, dict) or set(fact) != {"sha256", "size"}
                    or not isinstance(fact["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", fact["sha256"])
                    or type(fact["size"]) is not int or fact["size"] < 0):
                raise ValueError(f"invalid native notice facts: {platform}/{path}")
            origins[platform, path] = fact
    return origins


class _References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.base = None

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if value is None or key not in ("href", "src", "xlink:href"):
                continue
            if tag == "base" and key == "href":
                if self.base is None:
                    self.base = value
            else:
                self.links.append(value)


def _local_link(directory, value, *, remote_base=False):
    value = value.strip()
    uri = urlsplit(value)
    if uri.scheme == "file" or re.match(r"^[A-Za-z]:[/\\]", value):
        raise ValueError(f"escaping local notice reference: {value}")
    if remote_base or uri.scheme or uri.netloc:
        return None, False
    path = unquote(uri.path, errors="strict")
    if path.startswith("/") or re.search(r"[\\:\x00-\x1f\x7f]", path):
        raise ValueError(f"escaping local notice reference: {value}")
    if not path:
        return "", False
    parts = list(directory)
    for part in path.split("/"):
        if part == "..":
            if len(parts) <= 1:  # never leave notices/
                raise ValueError(f"escaping local notice reference: {value}")
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts), path.split("/")[-1] in ("", ".", "..")


def _links(path, data):
    if PurePosixPath(path).suffix.lower() not in (".htm", ".html", ".svg"):
        return
    parser = _References()
    parser.feed(data.decode("utf-8"))
    parser.close()
    directory = _original_parts(path)[:-1]
    remote_base = False
    if parser.base is not None:
        base, is_dir = _local_link(directory, parser.base)
        remote_base = base is None
        if base:
            path = "" if is_dir else base
            directory = base.split("/") if is_dir else base.split("/")[:-1]
    for value in parser.links:
        linked, is_dir = _local_link(directory, value, remote_base=remote_base)
        if linked is None:
            continue
        if is_dir or not (linked or path):
            raise ValueError(f"local notice reference is not a file: {value}")
        yield linked or path


def _groups(originals):
    """Group overlapping link closures once per platform, without moving any member."""
    neighbors = {origin: set() for origin in originals}
    for (platform, path), data in originals.items():
        for linked in _links(path, data):
            origin, other = (platform, path), (platform, linked)
            if other not in neighbors:
                raise ValueError(f"missing linked notice: {platform}/{path} -> {linked}")
            if origin != other:
                neighbors[origin].add(other)
                neighbors[other].add(origin)
    seen = set()
    for origin in neighbors:
        if origin in seen or not neighbors[origin]:
            continue
        pending, component = [origin], set()
        while pending:
            current = pending.pop()
            if current not in component:
                component.add(current)
                pending.extend(neighbors[current] - component)
        seen.update(component)
        yield sorted(component)


def render(originals, license_bytes):
    """Return logical archive member bytes, leaving original files unchanged."""
    origins = sorted(originals, key=lambda origin: (origin[1], origin[0]))
    facts = {origin: _facts(originals[origin]) for origin in origins}
    for platform, path in origins:
        _original_parts(path)
        if path == "notices/barry/LICENSE" and originals[platform, path] != license_bytes:
            raise ValueError(f"native Barry MIT grant differs from canonical LICENSE: {platform}")
    paths, payloads = {}, {LICENSE: license_bytes}

    def attach(origin, path):
        data = originals[origin]
        if path in payloads and payloads[path] != data:
            raise ValueError(f"byte-distinct notice content shares a SHA256 path: {path}")
        payloads[path] = data
        paths[origin] = path

    for group in _groups(originals):
        layout = {path.removeprefix("notices/"): facts[platform, path] for platform, path in group}
        digest = hashlib.sha256(_canonical(layout)).hexdigest()
        for origin in group:
            if originals[origin] == license_bytes:
                raise ValueError(f"linked notice would duplicate the canonical Barry MIT grant: {origin}")
            attach(origin, PREFIX + f"groups/{digest}/" + origin[1].removeprefix("notices/"))

    singletons = {}
    for origin in origins:
        if origin in paths:
            continue
        if originals[origin] == license_bytes:
            attach(origin, LICENSE)
        else:
            digest = facts[origin]["sha256"]
            path = singletons.setdefault(digest, PREFIX + f"documents/{digest}/" + origin[1].rsplit("/", 1)[-1])
            attach(origin, path)

    document_origins = {}
    summary = {category: {} for category in CATEGORIES}
    for origin in origins:
        platform, original = origin
        path = paths[origin]
        document_origins.setdefault(path, origin)
        summary[_original_parts(original)[1]].setdefault((original, path), []).append(platform)
    documents = [{"path": path, **facts[origin]} for path, origin in sorted(
        document_origins.items(), key=lambda item: (item[1][1], facts[item[1]]["sha256"], item[0]))]
    index = {"schema_version": 1, "documents": documents,
             "origins": [{"platform": platform, "original_path": original, "document": paths[platform, original]}
                         for platform, original in origins]}
    lines = ["# Barry native redistribution notices", "",
             "`index.json` maps every authenticated native receipt notice to its exact packaged bytes.",
             "The canonical Barry MIT grant is the package's `LICENSE` (`META-INF/LICENSE` in a JAR)."]
    for category, title in CATEGORIES.items():
        lines.extend(("", f"## {title}", ""))
        for (original, document), platforms in summary[category].items():
            target = "canonical MIT grant" if document == LICENSE else f"[document]({quote(document.removeprefix(PREFIX))})"
            lines.append(f"- `{original}` — {target} ({', '.join(platforms)})")
        if not summary[category]:
            lines.append("No notices in this category.")
    payloads[INDEX] = _canonical(index) + b"\n"
    payloads[README] = ("\n".join(lines) + "\n").encode("utf-8")
    return payloads


def aar_path(logical):
    """Translate only fixed, confined notice paths into their AAR placement."""
    if logical == LICENSE:
        return "LICENSE"
    if not isinstance(logical, str) or not logical.startswith(PREFIX):
        raise ValueError(f"unexpected notice document path: {logical!r}")
    suffix = logical.removeprefix(PREFIX)
    _parts(suffix)
    return "notices/" + suffix


def _logical_path(member):
    return LICENSE if member == "LICENSE" else PREFIX + member.removeprefix("notices/")


def read_aar(archive):
    """Read regular indexed notice entries with their logical (JAR) names."""
    members = {}
    seen = set()
    for info in archive.infolist():
        member = info.filename
        if member != "LICENSE" and not member.startswith("notices/"):
            continue
        if member != info.orig_filename:
            raise ValueError(f"ambiguous AAR notice member: {member}")
        if member in seen:
            raise ValueError(f"duplicate AAR notice member: {member}")
        seen.add(member)
        kind = (info.external_attr >> 16) & 0o170000
        if kind not in (0, 0o040000 if info.is_dir() else 0o100000):
            raise ValueError(f"non-regular AAR notice member: {member}")
        if info.is_dir():
            _parts(member.removesuffix("/"))
            continue
        logical = _logical_path(member)
        if aar_path(logical) != member:
            raise ValueError(f"unexpected AAR notice member: {member}")
        members[logical] = archive.read(info)
    return members


def tree_files(directory):
    """Enumerate regular members, never traversing a notice symlink."""
    if not directory.is_dir() or any(p.is_symlink() for p in (directory, *directory.parents)):
        raise ValueError(f"required regular notice directory missing or symlinked: {directory}")
    for path in directory.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"non-regular notice member: {path}")
        if path.is_file():
            yield path


def read_prepared_aar(directory: Path):
    """Read the AAR notice projection produced by the private mobile preparer."""
    paths = tuple(tree_files(directory / "notices"))
    license_path = directory / "LICENSE"
    if license_path.is_symlink() or not license_path.is_file():
        raise ValueError(f"required regular notice file missing: {license_path}")
    members = {LICENSE: license_path.read_bytes()}
    for path in paths:
        logical = _logical_path(path.relative_to(directory).as_posix())
        aar_path(logical)
        members[logical] = path.read_bytes()
    return members


def resolve(members, expected):
    """Validate the complete indexed projection against authenticated receipt facts."""
    if not {INDEX, LICENSE, README} <= members.keys():
        raise ValueError("incomplete indexed native notice resources")
    index = json.loads(members[INDEX], object_pairs_hook=_unique_object)
    if (not isinstance(index, dict) or set(index) != {"schema_version", "documents", "origins"}
            or type(index["schema_version"]) is not int or index["schema_version"] != 1
            or not isinstance(index["documents"], list) or not isinstance(index["origins"], list)):
        raise ValueError("invalid native notice index schema")
    documents = {}
    for row in index["documents"]:
        if not isinstance(row, dict) or set(row) != {"path", "sha256", "size"}:
            raise ValueError("invalid indexed native notice document")
        path = row["path"]
        aar_path(path)
        if path in documents or path in (INDEX, README) or path not in members:
            raise ValueError(f"missing, reserved or duplicate indexed native notice document: {path}")
        fact = _facts(members[path])
        if type(row["size"]) is not int or row["size"] != fact["size"] or row["sha256"] != fact["sha256"]:
            raise ValueError(f"indexed native notice hash/size drift: {path}")
        documents[path] = fact
    if set(members) != set(documents) | {INDEX, README}:
        raise ValueError("orphan native notice payload or missing MIT origin")
    paths = {}
    for row in index["origins"]:
        if (not isinstance(row, dict) or set(row) != {"platform", "original_path", "document"}
                or any(not isinstance(value, str) for value in row.values())):
            raise ValueError("invalid indexed native notice origin")
        origin, document = (row["platform"], row["original_path"]), row["document"]
        if origin in paths or origin not in expected or document not in documents:
            raise ValueError(f"unknown or duplicate indexed native notice origin: {origin}")
        if expected[origin] != documents[document]:
            raise ValueError(f"native notice receipt/document hash/size mismatch: {origin}")
        paths[origin] = document
    if set(paths) != set(expected) or set(paths.values()) != set(documents):
        raise ValueError("missing indexed native notice origin or orphan indexed document")
    canonical = render({origin: members[path] for origin, path in paths.items()}, members[LICENSE])
    if index != json.loads(canonical[INDEX]):
        raise ValueError("indexed native notice layout, deduplication or order differs from original closure")
    if members[README] != canonical[README]:
        raise ValueError("indexed native notice README differs from original closure")
    return paths
