# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Public preparation receipts; no private adapter, compiler or decoder."""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from pathlib import Path
import shutil
from unittest.mock import patch

import prepare_consumers as preparation
from test_rust_build_proof import owned_build_receipt
from rust_build_proof import rust_variant_roles


def rust_publication_fixture(fixture, stack, *, process_key="windows-x86_64"):
    """Reuse real Rust receipt authentication; fake only the outer installed selection."""
    from native_tools import targets
    from test import publication_products

    fixture.consumer = fixture.products / process_key / rust_variant_roles(process_key)["rust_consumer"]
    native = fixture.project_root / "dist/native"
    shutil.copytree(fixture.native, native)
    publication = fixture.put(fixture.project_root / "dist/publication.json", b'{"fixture":"Rust publication"}')
    target_names = targets()

    def authenticate(path, *, required_products):
        if path != publication or tuple(required_products) != ("rust",):
            return publication_products(path, required_products=required_products)
        auth = fixture.authenticate()
        native_artifacts = {}
        for key in fixture.rust_keys:
            names = {"c_shared": target_names[key]["output"],
                     "c_static": "barry-static.lib" if key.startswith("windows-") else "libbarry.a"}
            roles = {}
            for role, name in names.items():
                installed, staged = native / key / name, fixture.native / key / name
                roles[role] = preparation.identity(installed)
                if roles[role]["sha256"] != preparation.identity(staged)["sha256"]:
                    raise ValueError("selected native sibling copy changed")
            native_artifacts[key] = roles
        return {"rust": fixture.path}, {"rust": {**auth, "native_artifacts": native_artifacts,
                                              "proof_file": preparation.identity(fixture.path)}}

    stack.enter_context(patch("test.publication_products", side_effect=authenticate))
    stack.enter_context(patch("barry.native.platform_key", return_value=process_key))
    return publication


HARDWARE = {"system": "Darwin", "machine": "arm64", "release": "fixture-release",
            "version": "fixture-version", "cpu_count": 8, "process_cpu_count": None,
            "affinity": None}


@contextmanager
def preparation_fixture(root, *, target="rust", participants=0):
    """Build and independently authenticate real-file public fixture receipts."""
    with owned_build_receipt(root, target) as fixture, ExitStack() as stack:
        public = fixture.project_root
        source = preparation.ROOT
        paths = set(preparation._EXECUTION_SOURCES)
        paths.update((source / "src/python/src/barry").glob("*.py"))
        paths.update((source / "tests/barry_testdata").glob("*.py"))
        paths.update(source / name for name in (
            "tests/fixtures.py", "tests/linear_fixtures.py",
            "tests/barry_testdata/default-profile.json"))
        for path in sorted(paths):
            destination = public / path.relative_to(source)
            if not destination.exists():
                fixture.put(destination, path.read_bytes())
        stack.enter_context(patch.object(preparation, "ROOT", public))
        stack.enter_context(patch.object(preparation, "_IMPORT_SOURCE_IDENTITIES", {}))
        stack.enter_context(patch.object(preparation, "_EXECUTION_SOURCES",
                                         tuple(public / path.relative_to(source)
                                               for path in preparation._EXECUTION_SOURCES)))
        stack.enter_context(patch.object(preparation, "hardware_profile", return_value=deepcopy(HARDWARE)))
        stack.enter_context(patch.object(preparation, "java_runtime_identity",
                                         side_effect=AssertionError("unrelated Java discovery forbidden")))
        if target == "rust":
            rust_publication_fixture(fixture, stack)
        output = Path(root).resolve() / "commands.json"
        preparation.prepare_commands(fixture.path, output, target=target, participants=participants)
        preparation.authenticate_inputs(output, fixture.path, required_targets=(target,))
        yield fixture, output


@contextmanager
def rust_preparation_fixture(root):
    with preparation_fixture(root) as (fixture, output):
        yield fixture.path, output
