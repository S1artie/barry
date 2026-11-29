# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Measure installed qualification runtimes without importing decoders or ML packages.

Only authoritative installed files are bound: Python bytecode caches are deliberately
excluded because ordinary imports create them. No measurement result is cached.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
from pathlib import Path

import runtime_identity




def package_runtime_identity():
    """Bind resolved import origins to complete installed distribution inventories.

    Editable/metadata-only installations without a recorded package origin fail
    closed; distribution versions alone are not evidence of installed code.
    """
    result = {}
    for distribution_name, module_name in (("Pillow", "PIL"), ("numpy", "numpy")):
        try:
            distribution = importlib.metadata.distribution(distribution_name)
            spec = importlib.util.find_spec(module_name)
        except (ImportError, ValueError) as exc:
            raise ValueError(f"cannot resolve installed {distribution_name}: {exc}") from exc
        if spec is None or not spec.origin or not spec.submodule_search_locations:
            raise ValueError(f"{distribution_name} requires a concrete installed package origin")
        origin = runtime_identity._resolved(spec.origin)
        roots = sorted({runtime_identity._resolved(item) for item in spec.submodule_search_locations}, key=str)
        if len(roots) != 1 or origin.parent != roots[0]:
            raise ValueError(f"foreign or ambiguous {distribution_name} module origin: {origin}")
        listed = distribution.files
        if not listed:
            raise ValueError(f"{distribution_name} has no installed distribution file inventory")
        files = set()
        for item in listed:
            if not runtime_identity._cache(Path(str(item))):
                files.add(runtime_identity._resolved(distribution.locate_file(item)))
        if origin not in files:
            raise ValueError(f"{distribution_name} import origin is not owned by its distribution: {origin}")
        # Include unrecorded additions as well as RECORD-listed native/data/metadata
        # files (including sibling native-library directories installed by wheels).
        files.update(runtime_identity._tree(roots[0]))
        metadata_roots = {path.parent for path in files
                          if path.name == "METADATA" and path.parent.name.endswith(".dist-info")}
        if len(metadata_roots) != 1:
            raise ValueError(f"{distribution_name} requires one installed dist-info metadata directory")
        files.update(runtime_identity._tree(next(iter(metadata_roots))))
        native_roots = {parent for path in files for parent in path.parents
                        if parent.name.endswith((".libs", ".dylibs"))}
        for native_root in sorted(native_roots, key=str):
            files.update(runtime_identity._tree(native_root))
        version = distribution.version
        if not isinstance(version, str) or not version:
            raise ValueError(f"{distribution_name} has no installed version")
        result[distribution_name] = {"version": version, "origin": str(origin),
                                     "root": str(roots[0]), "files": runtime_identity._measure(files)}
    return result


