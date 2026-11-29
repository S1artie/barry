# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Real filesystem regressions for publication and bounded build cleanup."""
import hashlib
import importlib.util
from concurrent.futures import wait
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import sys
import shutil
import stat
import subprocess
import tarfile
import tempfile
from threading import Barrier, Event, Lock
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parents[1] / "tools"
CHECKOUT_LICENSE = TOOLS.parent / "LICENSE"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("barry_build_transaction", TOOLS / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
import build_clean
import release_version
from native_tools import DESKTOP_PLATFORMS, targets
from package_python import WHEEL_TAGS, assemble
from test_package_python import write_native, write_template


def python_fixtures(products, version, native, *, embedded=None):
    """Produce real wheel layouts while isolating these version transaction tests from native compilation."""
    roles = build.proof.artifact_roles("python", version=version)
    sdist = products / roles["python_sdist"]
    sdist.parent.mkdir(parents=True, exist_ok=True)
    wheel = products / roles["python_wheel_macos-arm64"]
    if not wheel.exists():
        headers = f"Metadata-Version: 2.4\nName: barry-scanner\nVersion: {version}\n\n".encode()
        with tarfile.open(sdist, "w:gz") as archive:
            member = tarfile.TarInfo(f"barry_scanner-{version}/PKG-INFO")
            member.size = len(headers)
            archive.addfile(member, BytesIO(headers))
        with tempfile.TemporaryDirectory() as directory:
            assemble(write_template(Path(directory), version), native, sdist.parent, version)
    if embedded is not None and embedded != version:
        modified = BytesIO()
        with ZipFile(wheel) as original, ZipFile(modified, "w") as archive:
            for info in original.infolist():
                data = original.read(info)
                if info.filename.endswith(".dist-info/METADATA"):
                    data = data.replace(f"Version: {version}\n".encode(), f"Version: {embedded}\n".encode())
                archive.writestr(info, data)
        wheel.write_bytes(modified.getvalue())
    return roles


def python_native_fixture(generation, version):
    native = generation / "native/products/native"
    write_native(native)
    manifest = native / "native-manifest.json"
    manifest.write_text(json.dumps({"library_version": version, "target_scope": list(WHEEL_TAGS)}))
    return manifest


class PublicationRetirementTests(unittest.TestCase):
    """Use real file copies/renames; mock only unrelated product authentication."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.release = self.root / "build/releases/new"
        self.dist = self.root / "dist"
        self.dist.mkdir()
        shutil.copyfile(CHECKOUT_LICENSE, self.root / "LICENSE")
        self.enterContext(patch.object(build, "ROOT", self.root))
        self.enterContext(patch.object(build.proof, "ROOT", self.root))
        self.authenticate = self.enterContext(patch.object(build.proof, "authenticate_producer"))
        self.version = "1.0.0"
        self.enterContext(patch.object(build, "check_versions", return_value=self.version))

    def file(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def selection(self, scope, members):
        self.previous = json.dumps({
            "schema_version": 2, "target_scope": scope, "proofs": ["old/build.json"],
            "products": [{"canonical": "dist/" + member.name,
                          "files": build.proof.published_inventory(member, member.name)} for member in members],
        }).encode()
        self.file(self.dist / "publication.json", self.previous)

    def builder(self, target="java"):
        builder = build.Build(self.release)
        builder.library_version = self.version
        builder.selected_targets = (target,)
        name = "barry-consumers.jar" if target == "java" else "barry-python-gui.tar.gz"
        self.file(self.release / target / "products" / name, b"new product")
        receipt = self.file(self.release / target / "build.json", b"{}")
        self.authenticate.return_value = {"target": target, "artifact_inventory": {}, "library_version": self.version}
        return builder, receipt

    def test_non_wasm_product_preflight_never_discovers_node(self):
        import native_tools
        import browser_runtime
        versions = {"PyInstaller": "6.16.0", "PySide6": "6.12.0", "Pillow": "13.0.0"}
        with patch.object(browser_runtime, "resolve_node", side_effect=AssertionError("unrelated Node discovery")), \
                patch.object(browser_runtime, "_node_path", side_effect=AssertionError("unrelated Node discovery")), \
                patch.object(build.Build, "tools"), patch.object(build.Build, "capture"), \
                patch.object(native_tools, "locked_lipo"), \
                patch.object(build, "host_key", return_value="macos-arm64"), \
                patch.object(build.importlib.metadata, "version", side_effect=versions.__getitem__), \
                patch.dict(os.environ, {"BARRY_NATIVE_RELEASE": ""}):
            for target in ("rust", "python", "native", "ios", "desktop"):
                with self.subTest(target=target):
                    build.Build(self.release).preflight((target,), native_keys=("macos-arm64",))


    def test_host_only_refuses_an_explicit_broader_native_release(self):
        from native_tools import DESKTOP_PLATFORMS

        supplied = self.root / "dist/native"
        self.file(supplied / "native-manifest.json", json.dumps({
            "schema_version": 3, "library_version": self.version,
            "target_scope": list(DESKTOP_PLATFORMS),
        }).encode())
        builder = build.Build(self.release)
        with patch.dict(os.environ, {"BARRY_NATIVE_RELEASE": str(supplied)}), \
                patch.object(build, "host_key", return_value="macos-arm64"), \
                patch.object(builder, "tools", side_effect=AssertionError("compiler lookup before scope validation")), \
                self.assertRaisesRegex(ValueError, "scope must exactly match"):
            builder.preflight(("rust",), rust_host_only=True)
        self.assertFalse((self.release / "native").exists())

    def test_android_compatibility_failure_preserves_publication_and_maintained_inputs(self):
        import android_host
        self.file(self.root / "tools/native-provision.json", b"{}")
        old = self.file(self.dist / "barry-android.aar", b"prior authenticated Android publication")
        self.selection(["android"], [old])
        before = {str(path.relative_to(self.root)): path.read_bytes()
                  for path in self.root.rglob("*") if path.is_file()}
        builder = build.Build(self.release)
        with patch.dict(os.environ, {"BARRY_NATIVE_RELEASE": ""}), \
                patch.object(android_host, "inspect", side_effect=ValueError("missing Android host compatibility")), \
                patch.object(builder, "tools", side_effect=AssertionError("must fail before compiler discovery")), \
                self.assertRaisesRegex(ValueError, "compatibility"):
            builder.preflight(("android",))
        after = {str(path.relative_to(self.root)): path.read_bytes()
                 for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)
        self.assertFalse((self.root / ".tools").exists())
        self.assertEqual((self.dist / "publication.json").read_bytes(), self.previous)

    def test_wrong_version_native_reuse_is_rejected_before_tooling(self):
        source = self.root / "supplied"
        self.file(source / "native-manifest.json",
                  b'{"schema_version": 3, "library_version": "8.4.2", "target_scope": ["macos-arm64"]}')
        builder = build.Build(self.release)
        with patch.dict(os.environ, {"BARRY_NATIVE_RELEASE": str(source)}), \
                patch.object(builder, "tools", side_effect=AssertionError("admission reached tooling")), \
                patch.object(build, "host_key", return_value="macos-arm64"), \
                self.assertRaisesRegex(ValueError, r"native-manifest\.json: library_version must be 1\.0\.0"):
            builder.preflight(("desktop",))

    def test_legacy_output_is_retained_but_not_selected(self):
        obsolete = self.file(self.dist / "barry-examples.jar", b"old consumer")
        self.selection(["java"], [obsolete])
        builder, receipt = self.builder()
        builder.publish([receipt])
        self.assertFalse(obsolete.exists())
        self.assertEqual(b"old consumer", (builder.transaction_root / "prior-dist/barry-examples.jar").read_bytes())
        self.assertEqual(b"new product", (self.dist / "java/barry-consumers.jar").read_bytes())
        selection = json.loads((self.dist / "publication.json").read_bytes())
        self.assertEqual((3, self.version), (selection["schema_version"], selection["library_version"]))
        overview = (self.dist / "README.md").read_text()
        self.assertIn(f"Library release: `{self.version}`.", overview)
        self.assertIn("Barry source code and Barry binaries are licensed under the [MIT License](LICENSE).", overview)
        self.assertIn("Bundled third-party components remain subject to their respective licenses", overview)
        self.assertNotIn("](publication.json)", overview)
        self.assertEqual((self.release / "README.md").read_bytes(), (self.dist / "README.md").read_bytes())
        grant = CHECKOUT_LICENSE.read_bytes()
        self.assertEqual(grant, (self.dist / "LICENSE").read_bytes())
        self.assertEqual(grant, (self.release / "LICENSE").read_bytes())
        selected = {row["canonical"]: row for row in selection["products"]}
        self.assertEqual({"dist/README.md", "dist/LICENSE", "dist/java"}, set(selected))
        self.assertEqual("build/releases/new/LICENSE", selected["dist/LICENSE"]["source"])
        self.assertEqual(hashlib.sha256(grant).hexdigest(), selected["dist/LICENSE"]["files"]["sha256"])

    def test_missing_or_symlinked_checkout_grant_preserves_previous_selection(self):
        prior = self.file(self.dist / "LICENSE", b"prior grant")
        self.selection(["java"], [prior])
        source = self.root / "LICENSE"
        source.unlink()
        for state in ("missing", "symlink"):
            with self.subTest(state=state):
                self.release = self.release.with_name(state)
                if state == "symlink":
                    source.symlink_to(CHECKOUT_LICENSE)
                builder, receipt = self.builder()
                with self.assertRaisesRegex(RuntimeError, "required regular build input/output missing:.*LICENSE"):
                    builder.publish([receipt])
                self.assertEqual(self.previous, (self.dist / "publication.json").read_bytes())
                self.assertEqual(b"prior grant", prior.read_bytes())
                self.assertFalse((self.dist / "java").exists())

    def test_java_stages_only_public_consumer_artifacts(self):
        builder = build.Build(self.release)
        builder.library_version = self.version
        variants = builder.work_root / "java/variants"
        roles = build.proof.artifact_roles("java", version=self.version)
        library_names = {name for role, name in roles.items() if not role.startswith("java_consumer")}
        library_names.update(f"{variant}/pom.xml" for variant in ("all", "android", "linux", "macos", "windows"))
        for name in library_names:
            self.file(variants / name, name.encode())
        for name in ("publish-central.sh", "publish_central.py"):
            self.file(self.root / "tools" / name, b"legacy publisher must not ship")
        self.file(builder.work_root / f"java/maven/tools/consumers/java/barry-consumers-{self.version}.jar",
                  b"compiled consumer")
        with patch.object(builder, "java_library", return_value=variants), patch.object(builder, "maven"), \
                patch.object(builder, "seal"):
            builder.java()
        inventory = build.proof.published_inventory(self.release / "java/products", "java")
        self.assertEqual(library_names | {roles["java_consumer_jar"], roles["java_consumer_library"]},
                         set(inventory))

    def test_retires_edited_and_unrecorded_legacy_outputs_but_not_unrelated_files(self):
        edited = self.file(self.dist / "barry-examples.jar", b"original")
        unrecorded = self.file(self.dist / "barry.jar", b"old runtime")
        unrelated = self.file(self.dist / "custom.jar", b"unrelated")
        self.selection(["java"], [edited])
        edited.write_bytes(b"edited consumer")
        builder, receipt = self.builder()
        builder.publish([receipt])
        for obsolete, contents in ((edited, b"edited consumer"), (unrecorded, b"old runtime")):
            self.assertFalse(obsolete.exists())
            self.assertEqual(contents, (builder.transaction_root / "prior-dist" / obsolete.name).read_bytes())
        self.assertEqual(b"unrelated", unrelated.read_bytes())
        self.assertEqual(b"new product", (self.dist / "java/barry-consumers.jar").read_bytes())

    def test_replacement_failure_rolls_back_retirement_and_prior_product(self):
        obsolete = self.file(self.dist / "barry-examples.jar", b"old consumer")
        current = self.file(self.dist / "java/barry-consumers.jar", b"prior consumer")
        prior_grant = self.file(self.dist / "LICENSE", b"prior grant")
        self.selection(["java"], [obsolete, current.parent, prior_grant])
        builder, receipt = self.builder()
        rename = Path.rename
        failed = False

        def fail_staged(source, destination):
            nonlocal failed
            if source.parent.name == "staged" and destination == current.parent and not failed:
                failed = True
                raise OSError("injected replacement failure")
            return rename(source, destination)

        with patch.object(Path, "rename", fail_staged), self.assertRaisesRegex(OSError, "replacement failure"):
            builder.publish([receipt])
        self.assertEqual(b"old consumer", obsolete.read_bytes())
        self.assertEqual(b"prior consumer", current.read_bytes())
        self.assertEqual(b"prior grant", prior_grant.read_bytes())
        self.assertEqual(self.previous, (self.dist / "publication.json").read_bytes())

    def test_second_retirement_failure_restores_first_without_selecting_products(self):
        old_bundle = self.file(self.dist / "Barry", b"prior bundle")
        old_archive = self.file(self.dist / "Barry.tar.gz", b"prior archive")
        self.selection(["desktop"], [old_bundle, old_archive])
        builder, receipt = self.builder("desktop")
        rename = Path.rename
        failed = False

        def fail_retirement(source, destination):
            nonlocal failed
            if source == old_archive and not failed:
                failed = True
                raise OSError("injected retirement failure")
            return rename(source, destination)

        with patch.object(Path, "rename", fail_retirement), self.assertRaisesRegex(OSError, "retirement failure"):
            builder.publish([receipt])
        self.assertEqual(b"prior bundle", old_bundle.read_bytes())
        self.assertEqual(b"prior archive", old_archive.read_bytes())
        self.assertEqual(self.previous, (self.dist / "publication.json").read_bytes())
        self.assertFalse((self.dist / "desktop").exists())

    def test_java_publication_replaces_unrecorded_java_and_native_products(self):
        java = self.file(self.dist / "java/edited.jar", b"old edited Java output")
        native = self.file(self.dist / "native/old.so", b"old native output")
        flutter = self.file(self.dist / "flutter/pubspec.yaml", b"unrelated product")
        overview = self.file(self.dist / "README.md", b"prior overview")
        self.selection(["flutter"], [flutter.parent, overview])
        overview.write_bytes(b"edited overview")
        builder, receipt = self.builder()
        manifest = {"target_scope": ["macos-arm64"], "library_version": self.version}
        native_receipt = self.file(self.release / "native/products/native/native-manifest.json",
                                   json.dumps(manifest).encode())
        fresh_native = self.file(native_receipt.parent / "macos-arm64/libbarry.dylib", b"new native output")
        with patch("native_build.authenticate_release", return_value=manifest):
            builder.publish([receipt, native_receipt])

        prior = builder.transaction_root / "prior-dist"
        self.assertFalse(java.exists())
        self.assertFalse(native.exists())
        self.assertEqual(b"old edited Java output", (prior / "java/edited.jar").read_bytes())
        self.assertEqual(b"old native output", (prior / "native/old.so").read_bytes())
        self.assertEqual(b"edited overview", (prior / "README.md").read_bytes())
        self.assertEqual(b"new product", (self.dist / "java/barry-consumers.jar").read_bytes())
        self.assertEqual(fresh_native.read_bytes(), (self.dist / "native/macos-arm64/libbarry.dylib").read_bytes())
        self.assertEqual(b"unrelated product", flutter.read_bytes())
        selection = json.loads((self.dist / "publication.json").read_bytes())
        self.assertEqual({"dist/README.md", "dist/LICENSE", "dist/java", "dist/native"},
                         {row["canonical"] for row in selection["products"]})

    def test_replaces_dangling_product_link_and_malformed_index(self):
        java = self.dist / "java"
        missing = self.root / "missing"
        java.symlink_to(missing)
        self.file(self.dist / "publication.json", b"not JSON")
        builder, receipt = self.builder()
        builder.publish([receipt])
        self.assertFalse(missing.exists())
        self.assertFalse(java.is_symlink())
        self.assertEqual(missing, (builder.transaction_root / "prior-dist/java").readlink())
        self.assertEqual(b"new product", (java / "barry-consumers.jar").read_bytes())
        self.assertEqual(["java"], json.loads((self.dist / "publication.json").read_bytes())["target_scope"])

    def test_index_replacement_failure_restores_non_file_index_and_old_product(self):
        old = self.file(self.dist / "java/old.jar", b"old product")
        unexpected = self.file(self.dist / "publication.json/marker", b"old index directory")
        builder, receipt = self.builder()
        with patch.object(Path, "replace", side_effect=OSError("injected index replacement failure")), \
                self.assertRaisesRegex(OSError, "index replacement failure"):
            builder.publish([receipt])
        self.assertEqual(b"old product", old.read_bytes())
        self.assertFalse((self.dist / "java/barry-consumers.jar").exists())
        self.assertEqual(b"old index directory", unexpected.read_bytes())

    def test_ios_release_only_emits_proof_without_touching_existing_dist(self):
        unrelated = self.file(self.dist / "native/user-file", b"user bytes")
        self.selection(["flutter"], [])

        def compile_ios(builder):
            receipt = builder.release / "native/products/native/native-manifest.json"
            return self.file(receipt, b'{"target_scope": ["ios"]}')

        def capture_version(builder, *_, rust_host_only):
            builder.library_version = self.version

        with patch.object(build.proof, "host_triple", return_value="aarch64-apple-darwin"), \
                patch.object(build.Build, "preflight", capture_version), patch.object(build.Build, "ios", compile_ios), \
                patch("native_build.authenticate_release"), \
                patch.object(sys, "argv", ["build.py", "--target", "ios", "--no-publish"]), \
                patch.object(sys, "stdout", StringIO()) as output:
            build.main()

        receipt = Path(json.loads(output.getvalue())["build_proof"])
        self.assertEqual(["ios"], json.loads(receipt.read_bytes())["target_scope"])
        self.assertEqual(b"user bytes", unrelated.read_bytes())
        self.assertEqual(self.previous, (self.dist / "publication.json").read_bytes())
        self.assertFalse((self.dist / "README.md").exists())

    def test_flutter_selection_does_not_replace_stale_native_or_browser_products(self):
        native = self.file(self.dist / "native/previous.so", b"prior native")
        browser = self.file(self.dist / "wasm/index.mjs", b"prior browser")
        self.selection(["native", "wasm"], [native.parent, browser.parent])
        builder = build.Build(self.release)
        builder.library_version = self.version
        builder.selected_targets = ("flutter",)
        package = self.file(self.release / "flutter/products/flutter/pubspec.yaml", b"name: barry\n")
        receipt = self.file(self.release / "flutter/build.json", b"{}")
        self.authenticate.return_value = {"target": "flutter", "artifact_inventory": {}, "library_version": self.version}
        builder.publish([receipt])
        selected = json.loads((self.dist / "publication.json").read_bytes())
        self.assertEqual(["flutter"], selected["target_scope"])
        self.assertEqual([str(receipt.relative_to(self.root))], selected["proofs"])
        self.assertEqual({"dist/README.md", "dist/LICENSE", "dist/flutter"},
                         {row["canonical"] for row in selected["products"]})
        self.assertEqual(package.read_bytes(), (self.dist / "flutter/pubspec.yaml").read_bytes())
        self.assertEqual(b"prior native", native.read_bytes())
        self.assertEqual(b"prior browser", browser.read_bytes())

    def test_intel_mac_rejected_before_locks_inputs_or_output(self):
        self.file(self.root / "tools/native-provision.json", b"{}")
        for target in ("python", "java", "all"):
            with self.subTest(target=target), \
                    patch.object(build.proof.platform, "system", return_value="Darwin"), \
                    patch.object(build.proof.platform, "machine", return_value="x86_64"), \
                    patch.object(build, "build_lock", side_effect=AssertionError("must reject before locking")), \
                    patch.dict(os.environ, {"BARRY_NATIVE_RELEASE": "/test/unavailable"}), \
                    patch.object(sys, "argv", ["build.py", "--target", target]):
                with self.assertRaises(SystemExit) as failure:
                    build.main()
                self.assertEqual(2, failure.exception.code)
                with self.assertRaisesRegex(ValueError, "target/consumer only"):
                    build.Build(self.release).preflight((target,))
        self.assertFalse((self.root / "build").exists())
        self.assertFalse((self.root / ".tools").exists())

    def test_desktop_bundle_link_cannot_escape_to_sibling_product(self):
        output = self.release / "desktop/products"
        sibling = self.file(output / "notices/LICENSE", b"license")
        alias = output / "barry-python-gui.app/alias"
        alias.parent.mkdir()
        alias.symlink_to(Path("..") / sibling.relative_to(output))
        with self.assertRaisesRegex(ValueError, "symlink"):
            build.proof.artifact_paths(output, "desktop")


class ReleaseProductionVersionTests(unittest.TestCase):
    """Isolate offline packaging while exercising the real version/transaction boundaries."""

    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temporary).resolve()
        source_root = build.ROOT
        self.version = release_version.library_version(source_root)
        manifests = (release_version.CARGO, *release_version.CARGO_MEMBERS, "Cargo.lock", "examples/rust/Cargo.lock",
                     "pyproject.toml", release_version.GUI_PYTHON, *release_version.JAVA_POMS, release_version.NPM,
                     release_version.PUBSPEC, *release_version.FLUTTER_LOCKS, release_version.LICENSE_INDEX,
                     "LICENSE", release_version._seal_path(self.version), "tools/native-provision.json")
        for name in manifests:
            destination = self.root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_root / name, destination)
        self.enterContext(patch.object(build, "ROOT", self.root))
        self.enterContext(patch.object(build.proof, "ROOT", self.root))
        self.enterContext(patch.object(build.proof, "source_paths", return_value=(self.root / "pyproject.toml",)))
        self.enterContext(patch.object(build.proof, "tool_paths", return_value=(Path(sys.executable).resolve(),)))
        self.enterContext(patch.object(build.proof, "host_triple", return_value="aarch64-apple-darwin"))
        self.enterContext(patch.object(build.Build, "tools"))
        self.enterContext(patch("native_build.authenticate_release",
                                side_effect=lambda directory, **_: json.loads((directory / "native-manifest.json").read_bytes())))
        old, proofs = self.generation("old")
        old.publish(proofs)
        self.dist = self.root / "dist"
        self.prior = self.publication()

    def publication(self):
        return {path.relative_to(self.dist): path.read_bytes() for path in self.dist.rglob("*") if path.is_file()}

    def generation(self, name, *, embedded=None):
        builder = build.Build(self.root / "build/releases" / name)
        builder.preflight(("python",))
        products = builder.release / "python/products"
        native = python_native_fixture(builder.release, self.version)
        python_fixtures(products, self.version, native.parent, embedded=embedded)
        return builder, [builder.seal("python", builder.release), native]

    def test_wrong_internal_metadata_cannot_seal_or_replace_the_selected_publication(self):
        with self.assertRaisesRegex(ValueError, "METADATA.*Version"):
            self.generation("bad-metadata", embedded="2.10.3")
        self.assertFalse((self.root / "build/releases/bad-metadata/python/build.json").exists())
        self.assertEqual(self.prior, self.publication())

    def test_wrong_internal_metadata_inserted_after_authentication_cannot_be_selected(self):
        builder, proofs = self.generation("changed-package")
        builder.verification_workers = 2
        authenticate = builder._authenticate_products

        def replace_wheel(proofs, **options):
            selected = authenticate(proofs, **options)
            python_fixtures(proofs[0].parent / "products", self.version, proofs[1].parent, embedded="2.10.3")
            return selected

        with patch.object(builder, "_authenticate_products", replace_wheel), \
                self.assertRaisesRegex(ValueError, "product changed during publication copy: python"):
            builder.publish(proofs)
        self.assertFalse((builder.release / "publication.json").exists())
        self.assertEqual(self.prior, self.publication())

    def test_mid_build_source_version_drift_refuses_publication_before_canonical_replacement(self):
        builder, proofs = self.generation("drifted")
        npm = self.root / release_version.NPM
        copytree = shutil.copytree

        def change_projection(source, destination, *args, **options):
            result = copytree(source, destination, *args, **options)
            if destination == builder.transaction_root / "staged/python":
                metadata = json.loads(npm.read_bytes())
                npm.write_text(json.dumps({**metadata, "version": "2.10.3"}))
            return result

        with patch.object(build.shutil, "copytree", change_projection), \
                self.assertRaisesRegex(ValueError, r"src/wasm/package\.json.*version"):
            builder.publish(proofs)
        self.assertFalse((builder.release / "publication.json").exists())
        self.assertEqual(self.prior, self.publication())


    def test_parallel_verification_waits_for_both_proofs_and_keeps_selection_order(self):
        builder, proofs = self.generation("parallel-verification")
        builder.verification_workers = 2
        rendezvous = Barrier(2, timeout=5)
        native_done = Event()
        authenticate = build.proof.authenticate_producer
        projection = build.proof.verify_python_projection

        def native(directory, **_):
            rendezvous.wait()
            native_done.set()
            return json.loads((directory / "native-manifest.json").read_bytes())

        def producer(path, **kwargs):
            rendezvous.wait()
            self.assertTrue(native_done.wait(5))
            self.assertEqual(self.prior, self.publication())
            return authenticate(path, **kwargs)

        def verify_projection(documents, native_directory):
            self.assertEqual(list(documents), ["python", "native"])
            self.assertTrue(native_done.is_set())
            self.assertEqual(self.prior, self.publication())
            projection(documents, native_directory)

        stdout, stderr = StringIO(), StringIO()
        with (patch("native_build.authenticate_release", side_effect=native),
              patch.object(build.proof, "authenticate_producer", side_effect=producer),
              patch.object(build.proof, "verify_python_projection", side_effect=verify_projection),
              redirect_stdout(stdout), redirect_stderr(stderr)):
            builder.publish(proofs)
        self.assertFalse(stdout.getvalue())
        self.assertRegex(stderr.getvalue(), r"\[python\] Authenticating producer proof ok \([\d.]+ ms\)")
        self.assertIn("Authenticating producer proof: peak_jobs=2", stderr.getvalue())
        selected = json.loads((self.dist / "publication.json").read_bytes())
        self.assertEqual(selected["proofs"], [path.relative_to(self.root).as_posix() for path in proofs])

    def test_parallel_verification_failure_drains_checked_peer_without_staging(self):
        builder, proofs = self.generation("failed-parallel-verification")
        builder.verification_workers = 2
        rendezvous = Barrier(2, timeout=5)
        rejected, drained = Event(), Event()

        def native(directory, **_):
            rendezvous.wait()
            self.assertTrue(rejected.wait(5))
            self.assertEqual(self.prior, self.publication())
            drained.set()
            return json.loads((directory / "native-manifest.json").read_bytes())

        def producer(_path, **_):
            rendezvous.wait()
            rejected.set()
            raise ValueError("rejected parallel proof")

        with (patch("native_build.authenticate_release", side_effect=native),
              patch.object(build.proof, "authenticate_producer", side_effect=producer),
              self.assertRaisesRegex(ValueError, "rejected parallel proof")):
            builder.publish(proofs)
        self.assertTrue(drained.is_set())
        self.assertFalse(builder.transaction_root.exists())
        self.assertEqual(self.prior, self.publication())


class ProductSchedulingTests(unittest.TestCase):
    """Drive the public transaction with bounded, deterministic product owners."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.prior = self.root / "dist/publication.json"
        self.prior.parent.mkdir()
        self.prior.write_text("previous distribution")
        self.lock = self.prior.parent / ".rust-first-build.lock"
        self.enterContext(patch.object(build, "ROOT", self.root))
        self.enterContext(patch.object(build.proof, "host_triple", return_value="aarch64-apple-darwin"))
        self.enterContext(patch.object(build.proof, "toolchain_dir", return_value=self.root / "compiler"))
        self.enterContext(patch.object(build.Build, "preflight", autospec=True))
        self.published = self.enterContext(patch.object(build.Build, "publish", autospec=True))
        self.capacity = self.enterContext(patch.object(build, "_build_cpu_capacity", return_value=8))
        self.enterContext(patch.dict(os.environ, CARGO_BUILD_JOBS="3"))
        self.stdout = self.enterContext(redirect_stdout(StringIO()))
        self.stderr = self.enterContext(redirect_stderr(StringIO()))

    def stages(self, stage):
        def bind(target):
            def product(builder, **_options):
                self.assertTrue(self.lock.is_file())
                self.assertEqual(1, build.Build.preflight.call_count)
                stage(builder, target)
                if target == "wasm":
                    return [builder.release / scope / "build.json" for scope in ("wasm", "wasm-threads")]
                return builder.release / target / "build.json"
            return product

        for target in build.ALL_TARGETS:
            self.enterContext(patch.object(build.Build, target.replace("-", "_"), bind(target)))

    def invoke(self, *options):
        with patch.object(sys, "argv", ["build.py", *options]):
            build.main()

    def test_reverse_completion_keeps_dependencies_and_one_ordered_publication(self):
        active, finished, launched = set(), set(), []
        guard = Lock()
        producers = Barrier(2, timeout=5)
        native_release = Event()
        packagers = Barrier(2, timeout=5)

        def observe(futures, **kwargs):
            done, pending = wait(futures, timeout=5, **kwargs)
            self.assertTrue(done, "no product finished")
            if not native_release.is_set():
                completed, = done
                self.assertEqual("wasm", completed.result()[0].parent.name)
                self.assertEqual({"native", "wasm"}, set(launched))
                self.published.assert_not_called()
                native_release.set()
            return done, pending

        required = {
            "rust": {"native"}, "java": {"native"}, "android": {"native"},
            "python": {"native"}, "desktop": {"native"}, "java-gui": {"java"},
            "flutter": {"native", "wasm"},
        }

        def stage(builder, target):
            with guard:
                self.assertNotIn(target, launched)
                self.assertLess(len(active), 2)
                self.assertLessEqual(required.get(target, set()), finished)
                if target in ("java", "java-gui"):
                    self.assertFalse(active)
                self.assertFalse(active & {"java", "java-gui"})
                launched.append(target)
                active.add(target)
            self.assertEqual("3", builder.environment(build.proof.STABLE, self.root)["CARGO_BUILD_JOBS"])
            if target in ("native", "wasm"):
                producers.wait()
            if target == "native":
                self.assertTrue(native_release.wait(5))
            if target in ("android", "python"):
                packagers.wait()
            with guard:
                active.remove(target)
                finished.add(target)

        def publish(_builder, paths):
            self.assertFalse(active)
            self.assertEqual(set(build.ALL_TARGETS), finished)
            self.assertTrue(self.lock.is_file())
            self.assertEqual(
                ["rust", "native", "java", "android", "wasm", "wasm-threads", "python", "desktop", "java-gui", "flutter"],
                [path.parent.name for path in paths])

        self.stages(stage)
        self.published.side_effect = publish
        with patch.object(build, "wait", side_effect=observe):
            self.invoke("--target", "all")
        self.published.assert_called_once()
        self.assertEqual([str(path) for path in self.published.call_args.args[1]],
                         [json.loads(row)["build_proof"] for row in self.stdout.getvalue().splitlines()])
        self.assertIn("[native] Building native", self.stderr.getvalue())
        self.assertIn("[wasm] Building wasm ok!", self.stderr.getvalue())
        self.assertFalse(self.lock.exists())

    def test_failure_drains_native_before_unlock_without_publishing_or_admitting_consumers(self):
        overlap = Barrier(2, timeout=5)
        drain = Event()
        drained = Event()
        active = []

        def observe(futures, **kwargs):
            done, pending = wait(futures, timeout=5, **kwargs)
            self.assertTrue(done, "the failing owner never finished")
            drain.set()
            return done, pending

        def stage(builder, target):
            active.append(target)
            self.assertIn(target, ("native", "wasm"), "admitted product after a failed producer")
            overlap.wait()
            if target == "wasm":
                raise RuntimeError("controlled Wasm failure")
            self.assertTrue(drain.wait(5))
            # A drain must still hold ownership until the final in-flight write.
            self.assertTrue(self.lock.is_file())
            (builder.release / "native-drained").write_text("retained diagnostic")
            drained.set()

        self.stages(stage)
        with patch.object(build, "wait", side_effect=observe), self.assertRaisesRegex(RuntimeError, "controlled Wasm failure"):
            self.invoke()
        self.assertCountEqual(("native", "wasm"), active)
        self.assertTrue(drained.is_set())
        self.published.assert_not_called()
        self.assertEqual("previous distribution", self.prior.read_text())
        self.assertEqual("", self.stdout.getvalue())
        self.assertFalse(self.lock.exists())
        failure, = self.root.glob("build/releases/*/failure.json")
        self.assertEqual("controlled Wasm failure", json.loads(failure.read_text())["error"])
        self.assertTrue(failure.with_name("native-drained").is_file())

    def test_explicit_serial_and_single_cpu_run_in_original_order(self):
        observed = []

        def stage(builder, target):
            jobs = builder.environment(build.proof.STABLE, self.root)["CARGO_BUILD_JOBS"]
            observed.append((target, jobs))

        self.stages(stage)
        order = ("native", "rust", "java", "android", "wasm", "python", "desktop", "java-gui", "flutter")
        with patch.object(build, "ThreadPoolExecutor", side_effect=AssertionError("serial must not create workers")):
            self.invoke("--serial")
            self.assertEqual([(target, "3") for target in order], observed)
            self.capacity.assert_not_called()
            build.Build.preflight.reset_mock()
            observed.clear()
            self.capacity.return_value = 1
            self.invoke()
            self.assertEqual([(target, "1") for target in order], observed)


class ProductEvidenceTests(unittest.TestCase):
    def test_interleaved_compilers_seal_exact_lane_evidence(self):
        import native_build
        from package_flutter import NATIVE_KEYS, verify_commands, verify_shared_inputs
        from native_tools import IOS_SLICES

        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(patch.object(build, "ROOT", root))
        self.enterContext(patch.object(build.proof, "host_triple", return_value="aarch64-apple-darwin"))
        self.enterContext(patch.object(build.proof, "toolchain_dir", return_value=root / "compiler"))
        for method in ("source_paths", "asset_paths", "tool_paths", "artifact_paths"):
            self.enterContext(patch.object(build.proof, method, return_value=()))
        self.enterContext(patch("product_versions.verify_product"))
        builder = build.Build(root / "build/releases/parallel")
        builder.library_version = release_version.library_version(TOOLS.parent)
        builder.cargo_jobs = "2"
        for target in ("wasm", "wasm-threads", "flutter"):
            builder.capture(target)
            (builder.release / target / "products").mkdir(parents=True)

        env = builder.environment(build.proof.STABLE, builder.work_root)
        matrix = targets()

        def compile_(lane):
            recipe = matrix.get(lane)
            cargo = ["cargo", "build"]
            env_compile = env
            if recipe is None:
                triple, package, features = "wasm32-unknown-unknown", "barry-wasm", []
                if lane == "wasm/threads":
                    env_compile = dict(env, RUSTFLAGS=" ".join(build.proof.THREAD_FLAGS))
                    features = ["-Zbuild-std=panic_abort,std", "--features", "threads"]
            else:
                triple, package = recipe["triple"], "barry"
                if recipe["family"] == "zig":
                    triple += "." + recipe["minimum"]
                if recipe["family"] == "zig" or lane.startswith("macos-"):
                    cargo = ["cargo-zigbuild", "zigbuild"]
                elif lane in IOS_SLICES:
                    cargo = ["cargo", "rustc"]
                features = ["--no-default-features", "--features", "c-abi" if lane in IOS_SLICES else "c-abi,jni"]
            builder.run([*cargo, "--release", "--locked", "--offline", "--target", triple,
                         "-p", package, *features, "--target-dir", lane],
                        env_compile, "build.log", lane=lane, purpose="compile")

        def execute(command, **_kwargs):
            if command[-1] == "-vV":
                output = "rustc 1.99.1 nightly fixture\n"
            else:
                paths = ["z", "a"] if command[-1] == "wasm/serial" else [command[-1].replace("/", "-")]
                output = "\n".join(json.dumps({"reason": "compiler-artifact", "manifest_path": str(root / path / "Cargo.toml")})
                                   for path in paths)
            return SimpleNamespace(stdout=output, returncode=0)

        native = object.__new__(native_build.NativeBuild)
        native.builder, native.version, native.destination = builder, builder.library_version, builder.release / "native"
        native.scope, native.inputs, native.identity = (*NATIVE_KEYS, "ios"), {}, "fixture"
        native.link_flags = dict.fromkeys((*NATIVE_KEYS, *IOS_SLICES), "-lSystem")
        native.tools = SimpleNamespace(inventories=dict.fromkeys(native.link_flags, {}),
                                       provisioning=dict.fromkeys(native.link_flags, {}),
                                       inventory={}, current_inventory=dict)
        native_key = NATIVE_KEYS[0]
        shared_native = {}
        for key in (native_key, *IOS_SLICES[:2]):
            product = native.destination / ("ios/slices" if key in IOS_SLICES else "") / key
            product.mkdir(parents=True)
            binary = product / matrix[key]["output"]
            binary.write_text(key)
            shared_native[key] = {"binary": build.proof.facts(binary), "notices": {}, "audit": {}}
            if key in IOS_SLICES:
                settings = product / "link-settings.json"
                settings.write_text("{}")
                shared_native[key]["link_settings"] = build.proof.facts(settings)
        builder.flutter_inputs = {"native": shared_native, "browser": {}}
        self.enterContext(patch.object(native_build, "source_inputs", return_value=(native.inputs, native.identity)))
        self.enterContext(patch.object(native_build, "toolchain_notices", return_value={}))
        self.enterContext(patch.object(native_build, "inspect", return_value={}))
        self.enterContext(patch.object(native_build, "validate_provenance"))

        with patch.object(build.subprocess, "run", side_effect=execute):
            for lane in (native_key, "wasm/serial", *NATIVE_KEYS[1:], IOS_SLICES[-1], "wasm/threads"):
                if lane == "wasm/serial":
                    builder.run(["wasm-bindgen", "--version"], env, "bindgen-version.log", lane="wasm", purpose="tool-version")
                compile_(lane)
                if lane.startswith("wasm/"):
                    builder.run(["wasm-bindgen"], env, "bindgen.log", lane=lane, purpose="package")
            builder.run(["javac"], env, "unrelated.log", lane="java", purpose="compile")
            builder.run(["node", "package_browser.mjs"], env, "package.log", lane="wasm", purpose="package")
            builder.run(["llvm-lipo"], env, "lipo.log", lane="ios", purpose="package")
            browser = json.loads(builder.seal("wasm", builder.work_root).read_text())
            threaded = json.loads(builder.seal("wasm-threads", builder.work_root).read_text())
            flutter = json.loads(builder.seal("flutter", builder.work_root).read_text())
            for target in (native_key, "ios"):
                binary = native.destination / target / (matrix[target]["output"] if target != "ios" else "framework.tar.gz")
                if target == "ios":
                    binary.write_text("fixture archive")
                native.receipt(target, binary, dict.fromkeys(IOS_SLICES, {}) if target == "ios" else {})

        def commands(document):
            return build.proof.command_records(document, builder.release.name)

        jni, ios = (commands(json.loads((native.destination / target / "build.json").read_text()))
                    for target in (native_key, "ios"))
        self.assertEqual([native_key], [row["lane"] for row in jni])
        self.assertEqual([*IOS_SLICES, "ios"], [row["lane"] for row in ios])
        combined = commands(flutter)
        verify_commands(combined)
        verify_shared_inputs({"flutter": flutter, "wasm": browser, "wasm-threads": threaded}, native.destination)
        self.assertEqual([*NATIVE_KEYS, "wasm", "wasm/serial", "wasm/serial", "wasm/threads",
                          "wasm/threads", "wasm", "wasm", "flutter"], [row["lane"] for row in combined])
        self.assertEqual(jni, combined[:1])
        self.assertEqual(ios[:2], combined[len(NATIVE_KEYS) - 2:len(NATIVE_KEYS)])
        self.assertEqual(commands(browser), combined[len(NATIVE_KEYS):-1])
        self.assertEqual(commands(browser), commands(threaded)[:-1])
        self.assertEqual([root / key / "Cargo.toml" for key in ("a", "wasm-threads", "z")],
                         builder.manifests_for("wasm"))
        self.assertEqual([root / native_key / "Cargo.toml"], builder.manifests_for(native_key))
        for row in combined:
            self.assertEqual("2", row["environment"]["CARGO_BUILD_JOBS"])
            self.assertTrue((root / row["log"]).is_file())

    def test_linux_cpu_capacity_respects_affinity_and_fractional_bandwidth(self):
        detector = "process_cpu_count" if hasattr(os, "process_cpu_count") else "cpu_count"
        with (patch.object(sys, "platform", "linux"),
              patch.object(os, detector, return_value=32),
              patch.object(os, "sched_getaffinity", return_value={2, 4, 6}, create=True),
              patch("functional_workers.linux_cpu_quota", return_value=(Fraction(7, 4), True)) as quota):
            self.assertEqual(1, build._build_cpu_capacity())
            quota.return_value = Fraction(8), True
            self.assertEqual(3, build._build_cpu_capacity())


class BuildCleanFixture(unittest.TestCase):
    """Capture real filesystem state without following symbolic links."""

    zero = {"files": 0, "directories": 0, "symlinks": 0, "logical_bytes": 0}

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.outer = Path(temporary.name).resolve()
        self.root = self.outer / "project"
        self.root.mkdir()
        (self.root / "dist").mkdir()

    def file(self, relative, data=b"cache"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def record(self, relative, value):
        return self.file(relative, json.dumps(value).encode())

    def tree(self, root):
        result = {}

        def visit(path):
            info = path.lstat()
            name = path.relative_to(root).as_posix()
            metadata = (stat.S_IMODE(info.st_mode), info.st_dev, info.st_ino,
                        info.st_size, info.st_mtime_ns)
            if stat.S_ISLNK(info.st_mode):
                result[name] = ("symlink", metadata, os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                result[name] = ("directory", metadata, None)
                for child in sorted(path.iterdir()):
                    visit(child)
            elif stat.S_ISREG(info.st_mode):
                result[name] = ("file", metadata, path.read_bytes())
            else:
                result[name] = ("special", metadata, None)

        visit(root)
        return result

    def counts(self, entries):
        counts = dict(self.zero)
        for kind, metadata, _ in entries.values():
            counts[{"file": "files", "directory": "directories",
                    "symlink": "symlinks"}[kind]] += 1
            if kind == "file":
                counts["logical_bytes"] += metadata[3]
        return counts

    def selected_entries(self, roots):
        entries = {}
        for relative in roots:
            for name, value in self.tree(self.root / relative).items():
                entries[relative if name == "." else relative + "/" + name] = value
        return entries

    def assert_report(self, report, *, dry_run=False, planned=None, removed=None):
        self.assertIs(report["dry_run"], dry_run)
        self.assertEqual(sorted(set(report["roots"])), report["roots"])
        self.assertEqual(sorted(set(report["already_absent"])), report["already_absent"])
        for name in report["roots"] + report["already_absent"]:
            self.assertFalse(Path(name).is_absolute())
            self.assertNotIn("..", Path(name).parts)
        for field in ("planned", "removed"):
            self.assertEqual(set(self.zero), set(report[field]))
            self.assertTrue(all(type(count) is int and count >= 0
                                for count in report[field].values()))
        if planned is not None:
            self.assertEqual(planned, report["planned"])
        if removed is not None:
            self.assertEqual(removed, report["removed"])
        json.dumps(report, allow_nan=False)

    def assert_own_lock_released(self):
        self.assertFalse((self.root / "dist/.rust-first-build.lock").exists())

    def assert_refused_without_deletion(self, roots, *, dry_run=False):
        before = {name: self.tree(self.root / name) for name in roots}
        with self.assertRaises(build_clean.CleanError) as caught:
            build_clean.clean(self.root, dry_run=dry_run)
        self.assert_report(caught.exception.report, dry_run=dry_run, removed=self.zero)
        self.assertEqual(before, {name: self.tree(self.root / name) for name in roots})
        self.assert_own_lock_released()
        return caught.exception.report

    def populate(self):
        roots = [
            "target", "src/java/target", "tools/consumers/java/target",
            "apps/barry-java-gui/target", ".tools/pip/cache/http-v2",
            ".tools/npm/cache/_cacache",
        ]
        lanes = (
            "rust", "macos-arm64", "macos-x86_64", "linux-arm64",
            "linux-x86_64", "windows-arm64", "windows-x86_64",
            "android-arm64", "android-x86_64", "ios-device-arm64",
            "ios-simulator-arm64", "ios-simulator-x86_64",
        )
        for generation in ("older", "newer"):
            for lane in lanes:
                for cache in ("cargo", "zig-cache", "zigbuild-cache"):
                    roots.append(f"build/releases/{generation}/work/{lane}/{cache}")
            for variant in ("serial", "threads"):
                roots.append(f"build/releases/{generation}/work/wasm/{variant}/cargo")
        for relative in roots:
            self.file(relative + "/nested/output", relative.encode())
        bytecode = [
            "src/python/src/barry/__pycache__",
            "src/python/__pycache__", "tests/__pycache__",
            "tests/barry_testdata/__pycache__", "tools/__pycache__",
            "tools/developer/barry_developer/__pycache__",
            "tools/pyinstaller_hooks/__pycache__", "examples/python/__pycache__",
            "apps/barry-python-gui/src/barry_gui/__pycache__",
        ]
        for relative in bytecode:
            self.file(relative + "/nested/module.cpython-314.pyc", b"bytecode")
            self.file(relative + "/old.pyo", b"old bytecode")
        roots += bytecode
        for relative in ("src/python/src/barry/flat.pyc", "tools/flat.pyo",
                         "tests/flat.pyc"):
            self.file(relative, b"flat bytecode")
            roots.append(relative)
        return sorted(roots)

    def sentinels(self):
        retained = [
            "dist/library.bin", "dist/build.json",
            "src/rust/src/lib.rs", "src/python/src/barry/runtime.py",
            "src/python/Cargo.lock", "src/java/pom.xml", "cnn/models/model.onnx",
            "build/testdata/input.png", "build/unowned/cache/file",
            ".cache/unowned/file", "target-looking/file",
            ".venv/lib/python/__pycache__/installed.pyc",
            ".tools/cargo/registry/index", ".tools/maven/repository/library.jar",
            ".tools/node/bin/node", ".tools/pip/cache/other/download",
            ".tools/npm/cache/_logs/log", ".tools/native/downloads/tool.tar.gz",
            "examples/rust/target/consumer", "examples/java/target/report.xml",
            "tests/node_modules/package/__pycache__/dependency.pyc",
        ]
        for generation in ("older", "newer"):
            base = f"build/releases/{generation}/"
            retained.extend(base + path for path in (
                "products/native/library.bin", "snapshot/tools/__pycache__/frozen.pyc",
                "prior-dist/old.bin", "failure.json", "build.log",
                "work/rust/bindgen/generated.rs", "work/rust/build.log",
                "work/python/source/__pycache__/packaged.pyc",
                "work/desktop/pyinstaller/Analysis-00.toc",
                "work/unknown/cargo/do-not-discover",
                "work/wasm/serial/bindgen/generated.js",
            ))
        for relative in retained:
            path = self.file(relative, ("retained " + relative).encode())
            path.chmod(0o640)
            os.utime(path, ns=(1_700_000_000_000_000_000, 1_700_000_000_123_456_789))
        outer = self.outer / "target/legacy-output"
        outer.parent.mkdir()
        outer.write_bytes(b"outer output")
        return {path: self.tree(path) for path in
                [self.root / name for name in retained] + [outer]}

    def assert_actual_partial(self, report, before):
        missing = {name: value for name, value in before.items()
                   if not os.path.lexists(self.root / name)}
        self.assert_report(report, planned=self.counts(before), removed=self.counts(missing))
        self.assertGreater(report["removed"]["files"], 0)
        self.assert_own_lock_released()


class BuildCleanTests(BuildCleanFixture):
    """Exercise real files; inject faults only at destructive filesystem calls."""

    def test_exact_allowlist_preview_removal_preservation_and_repeat(self):
        roots = self.populate()
        preserved = self.sentinels()
        expected = self.counts(self.selected_entries(roots))
        before = self.tree(self.outer)
        preview = build_clean.clean(self.root, dry_run=True)
        self.assert_report(preview, dry_run=True, planned=expected, removed=self.zero)
        self.assertEqual(roots, preview["roots"])
        self.assertEqual(before, self.tree(self.outer))
        result = build_clean.clean(self.root)
        self.assert_report(result, planned=expected, removed=expected)
        self.assertEqual(preview["roots"], result["roots"])
        for relative in roots:
            self.assertFalse(os.path.lexists(self.root / relative), relative)
        self.assertEqual(preserved, {path: self.tree(path) for path in preserved})
        self.assert_own_lock_released()
        second = build_clean.clean(self.root)
        self.assert_report(second, planned=self.zero, removed=self.zero)
        self.assertEqual([], second["roots"])
        self.assertIn("target", second["already_absent"])
        self.assertEqual(preserved, {path: self.tree(path) for path in preserved})

    def test_empty_checkout_needs_no_inventory_or_release(self):
        (self.root / "dist").rmdir()
        before = self.tree(self.outer)
        report = build_clean.clean(self.root, dry_run=True)
        self.assert_report(report, dry_run=True, planned=self.zero, removed=self.zero)
        self.assertEqual(before, self.tree(self.outer))
        report = build_clean.clean(self.root)
        self.assert_report(report, planned=self.zero, removed=self.zero)
        self.assertFalse((self.root / "build").exists())
        self.assert_own_lock_released()

    def test_internal_links_are_unlinked_without_touching_targets(self):
        outside = self.outer / "external"
        outside.mkdir()
        (outside / "retained").write_bytes(b"external")
        self.file("target/ordinary", b"ordinary")
        (self.root / "target/directory-link").symlink_to(outside, target_is_directory=True)
        (self.root / "target/file-link").symlink_to(outside / "retained")
        (self.root / "target/dangling-link").symlink_to(outside / "missing")
        before = self.tree(outside)
        expected = self.counts(self.selected_entries(["target"]))
        report = build_clean.clean(self.root)
        self.assert_report(report, planned=expected, removed=expected)
        self.assertEqual(3, report["removed"]["symlinks"])
        self.assertEqual(len(b"ordinary"), report["removed"]["logical_bytes"])
        self.assertFalse((self.root / "target").exists())
        self.assertEqual(before, self.tree(outside))

    def test_symlinked_candidate_root_or_parent_refuses_whole_batch(self):
        for relative, link in (
                ("target", "target"),
                ("tools/consumers/java/target", "tools/consumers"),
                (".tools/pip/cache/http-v2", ".tools/pip/cache"),
                ("build/releases/old/work/rust/cargo", "build/releases/old")):
            with self.subTest(path=relative), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve() / "checkout"
                root.mkdir()
                (root / "dist").mkdir()
                valid = root / "src/java/target/valid"
                valid.parent.mkdir(parents=True)
                valid.write_bytes(b"must survive")
                destination = Path(temporary) / "outside"
                destination.mkdir()
                (destination / "keep").write_bytes(b"outside")
                symlink = root / link
                symlink.parent.mkdir(parents=True, exist_ok=True)
                symlink.symlink_to(destination, target_is_directory=True)
                before = self.tree(destination)
                with self.assertRaises(build_clean.CleanError) as caught:
                    build_clean.clean(root)
                self.assert_report(caught.exception.report, removed=self.zero)
                self.assertEqual(b"must survive", valid.read_bytes())
                self.assertEqual(before, self.tree(destination))
                self.assertTrue(symlink.is_symlink())
                self.assertFalse((root / "dist/.rust-first-build.lock").exists())

    def test_later_git_special_file_or_nonbytecode_candidate_blocks_all(self):
        for kind in ("git-directory", "git-file", "fifo", "nonbytecode"):
            with self.subTest(kind=kind):
                self.file("target/valid", b"must survive")
                later = "tools/consumers/java/target"
                if kind == "git-directory":
                    bad = self.file(later + "/nested/.git/config", b"git metadata")
                    cleanup = bad.parents[1]
                elif kind == "git-file":
                    bad = self.file(later + "/nested/.git", b"gitdir: elsewhere")
                    cleanup = bad.parent
                elif kind == "fifo":
                    bad = self.root / later / "pipe"
                    bad.parent.mkdir(parents=True, exist_ok=True)
                    os.mkfifo(bad)
                    cleanup = bad
                else:
                    bad = self.file("tools/__pycache__/source.py", b"not bytecode")
                    cleanup = bad.parent
                self.assert_refused_without_deletion(
                    ["target", bad.parent.relative_to(self.root).as_posix()])
                if cleanup.is_dir():
                    shutil.rmtree(cleanup)
                else:
                    cleanup.unlink()

    def test_lock_conflicts_leave_foreign_owner_and_candidates_unchanged(self):
        self.file("target/valid", b"cache")
        lock = self.file("dist/.rust-first-build.lock", b"foreign owner\n")
        before = self.tree(self.outer)
        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run), self.assertRaises(build_clean.CleanError) as caught:
                build_clean.clean(self.root, dry_run=dry_run)
            self.assert_report(caught.exception.report, dry_run=dry_run, removed=self.zero)
            self.assertEqual(before, self.tree(self.outer))
            self.assertEqual(b"foreign owner\n", lock.read_bytes())

    def test_shared_lock_releases_only_its_own_identity(self):
        lock = self.root / "dist/.rust-first-build.lock"
        with build_clean.build_lock(self.root, "test owner"):
            self.assertTrue(lock.is_file())
            with self.assertRaises(RuntimeError):
                with build_clean.build_lock(self.root, "second owner"):
                    self.fail("foreign lock was acquired")
        self.assert_own_lock_released()
        with self.assertRaises(OSError):
            with build_clean.build_lock(self.root, "failing owner"):
                raise OSError("caller failure")
        self.assert_own_lock_released()
        with build_clean.build_lock(self.root, "replaced owner"):
            lock.unlink()
            lock.write_bytes(b"replacement owner\n")
        self.assertEqual(b"replacement owner\n", lock.read_bytes())

    def test_symlinked_lock_parent_never_writes_outside_checkout(self):
        outside = self.outer / "outside"
        outside.mkdir()
        (self.root / "dist").rmdir()
        (self.root / "dist").symlink_to(outside, target_is_directory=True)
        self.file("target/keep", b"retained")
        before = self.tree(self.outer)
        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run), self.assertRaises(build_clean.CleanError) as caught:
                build_clean.clean(self.root, dry_run=dry_run)
            self.assert_report(caught.exception.report, dry_run=dry_run, removed=self.zero)
            self.assertEqual(before, self.tree(self.outer))

    def test_symlinked_checkout_root_is_refused_without_any_write(self):
        self.file("target/keep", b"retained")
        alias = self.outer / "checkout-alias"
        alias.symlink_to(self.root, target_is_directory=True)
        before = self.tree(self.outer)
        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run), self.assertRaises(build_clean.CleanError) as caught:
                build_clean.clean(alias, dry_run=dry_run)
            self.assert_report(caught.exception.report, dry_run=dry_run, removed=self.zero)
            self.assertEqual(before, self.tree(self.outer))

    def test_native_receipt_inventories_protect_required_cache_members(self):
        protected = self.file("target/required-tool", b"required tool")
        fact = build.proof.facts(protected)
        base = "build/releases/old/native/products/native"
        product = self.file(base + "/macos-arm64/libbarry.dylib", b"native product")
        self.record(base + "/native-manifest.json", {
            "schema_version": 3, "library_version": "1.0.0", "target_scope": ["macos-arm64"],
            "artifacts": {"macos-arm64": {
                "path": "macos-arm64/libbarry.dylib",
                "receipt": "macos-arm64/build.json",
            }},
            "products": {},
        })
        receipt = {
            "schema_version": 3, "library_version": "1.0.0", "target": "macos-arm64",
            "sources": {}, "assets": {}, "tools": {}, "tool_inventories": {},
            "inventory": {"libbarry.dylib": build.proof.facts(product)},
        }
        for field in ("sources", "assets", "tools", "tool_inventories"):
            with self.subTest(field=field):
                value = dict(receipt)
                inventory = {"target/required-tool": fact}
                value[field] = {"macos-arm64": inventory} if field == "tool_inventories" else inventory
                self.record(base + "/macos-arm64/build.json", value)
                self.assert_refused_without_deletion(["target"])
        self.record(base + "/macos-arm64/build.json", receipt)
        product_before = self.tree(product)
        result = build_clean.clean(self.root)
        self.assertEqual(1, result["removed"]["files"])
        self.assertEqual(product_before, self.tree(product))

    def test_product_and_provisioning_inventory_overlaps_fail_closed(self):
        protected = self.file("target/required.bin", b"required")
        fact = build.proof.facts(protected)
        proof_path = "build/releases/old/rust/build.json"
        self.record(proof_path, {
            "schema_version": 2, "target": "rust", "target_scope": ["rust"],
            "sources": {}, "assets": {}, "toolchains": {"files": {}},
            "artifact_inventory": {}, "build_snapshot": {},
        })
        fixtures = (
            ("dist/publication.json", {
                "schema_version": 2, "target_scope": ["rust"], "proofs": [proof_path],
                "products": [{"canonical": "dist/required.bin", "source": "target/required.bin",
                              "prior_product": None, "files": fact}],
            }),
            (".tools/native/provisioned.json", {
                "schema_version": 1, "files": {"target/required.bin": fact},
            }),
            (".tools/native/provisioned.json", {
                "schema_version": 1, "files": {str(protected): fact},
            }),
            (".tools/native/provisioned-" + "a" * 64 + ".json", {
                "schema_version": 1, "files": {"target/required.bin": fact},
            }),
            ("build/releases/old/rust/build.json", {
                "schema_version": 2, "target": "rust", "target_scope": ["rust"],
                "sources": {"target/required.bin": fact},
                "assets": {}, "toolchains": {"files": {}},
                "artifact_inventory": {}, "build_snapshot": {},
            }),
        )
        for relative, value in fixtures:
            with self.subTest(inventory=relative, value=value):
                inventory = self.record(relative, value)
                self.assert_refused_without_deletion(["target"])
                inventory.unlink()
        cache = self.file(".tools/pip/cache/http-v2/required.whl", b"offline package")
        self.record(".tools/native/provisioned.json", {
            "schema_version": 1,
            "files": {cache.relative_to(self.root).as_posix(): build.proof.facts(cache)},
        })
        self.assert_refused_without_deletion(["target", ".tools/pip/cache/http-v2"])

    def test_new_selection_ownership_protects_outputs_without_source_versions(self):
        product = self.file("dist/rust/barry-consumer", b"preserve")
        proof_path = "build/releases/old/rust/build.json"
        self.record(proof_path, {
            "schema_version": 4, "library_version": "1.0.0", "target": "rust", "target_scope": ["rust"],
            "sources": {}, "assets": {}, "toolchains": {"files": {}},
            "artifact_inventory": {"barry-consumer": build.proof.facts(product)},
        })
        selection = self.record("dist/publication.json", {
            "schema_version": 3, "library_version": "1.0.0", "target_scope": ["rust"], "proofs": [proof_path],
            "products": [{"canonical": "dist/rust", "source": "build/releases/old/rust/products",
                          "prior_product": None, "files": {"barry-consumer": build.proof.facts(product)}}],
        })
        self.file("target/output", b"disposable")
        self.assertEqual(1, build_clean.clean(self.root)["removed"]["files"])
        self.assertEqual(b"preserve", product.read_bytes())
        self.assertTrue(selection.is_file())

    def test_owner_anchored_inventories_and_external_paths_are_not_delete_authority(self):
        self.file("target/disposable", b"cache")
        product = self.file("build/releases/old/rust/products/required.bin", b"product")
        snapshot = self.file("build/releases/old/rust/snapshot/source.py", b"source")
        tool = self.outer / "external-tool"
        tool.write_bytes(b"tool")
        receipt = self.record("build/releases/old/rust/build.json", {
            "schema_version": 2, "target": "rust", "target_scope": ["rust"],
            "sources": {}, "assets": {},
            "toolchains": {"files": {str(tool): build.proof.facts(tool)}},
            "artifact_inventory": {"required.bin": build.proof.facts(product)},
            "build_snapshot": {"source.py": build.proof.facts(snapshot)},
        })
        provisioning = self.record(".tools/native/provisioned.json", {
            "schema_version": 1, "files": {str(tool): build.proof.facts(tool)},
        })
        preserved = {path: self.tree(path)
                     for path in (product, snapshot, tool, receipt, provisioning)}
        result = build_clean.clean(self.root)
        self.assertEqual(1, result["removed"]["files"])
        self.assertEqual(preserved, {path: self.tree(path) for path in preserved})

    def test_malformed_existing_inventories_abort_before_deleting(self):
        self.file("target/keep", b"must survive")
        malformed = (
            b"{", b"[]",
            b'{"schema_version":1,"files":{},"files":{}}',
            b'{"schema_version":1,"files":[]}',
            b'{"schema_version":1,"files":{"../outside":{"sha256":"' +
            b"0" * 64 + b'","size":1}}}',
            b'{"schema_version":1,"files":{"target/keep":{"sha256":"bad","size":1}}}',
        )
        for data in malformed:
            with self.subTest(data=data):
                inventory = self.file(".tools/native/provisioned.json", data)
                self.assert_refused_without_deletion(["target"])
                inventory.unlink()
        self.file("dist/publication.json", b'{"schema_version":2,"products":"invalid"}')
        self.assert_refused_without_deletion(["target"])

    def test_changed_entry_stops_after_actual_first_unlink(self):
        self.file("target/a-first", b"first")
        changed = self.file("target/b-changed", b"original")
        later = self.file("target/c-later", b"later")
        before = self.selected_entries(["target"])
        unlink = os.unlink
        injected = False

        def change_after_first(path, *args, **kwargs):
            nonlocal injected
            result = unlink(path, *args, **kwargs)
            if not injected:
                injected = True
                changed.write_bytes(b"new user bytes")
            return result

        with patch.object(os, "unlink", change_after_first), self.assertRaises(build_clean.CleanError) as caught:
            build_clean.clean(self.root)
        self.assertTrue(injected)
        self.assert_actual_partial(caught.exception.report, before)
        self.assertEqual(b"new user bytes", changed.read_bytes())
        self.assertEqual(b"later", later.read_bytes())

    def test_new_entry_is_not_recursively_deleted_and_stops_later_candidate(self):
        self.file("target/a-first", b"first")
        later = self.file("tools/consumers/java/target/z-later", b"later candidate")
        newcomer = self.root / "target/new-user-file"
        before = self.selected_entries(["target", "tools/consumers/java/target"])
        unlink = os.unlink
        injected = False

        def create_after_first(path, *args, **kwargs):
            nonlocal injected
            result = unlink(path, *args, **kwargs)
            if not injected:
                injected = True
                newcomer.write_bytes(b"new user file")
            return result

        with patch.object(os, "unlink", create_after_first), self.assertRaises(build_clean.CleanError) as caught:
            build_clean.clean(self.root)
        self.assertTrue(injected)
        self.assert_actual_partial(caught.exception.report, before)
        self.assertEqual(b"new user file", newcomer.read_bytes())
        self.assertEqual(b"later candidate", later.read_bytes())

    def test_unlink_io_failure_reports_actual_removals_and_stops(self):
        self.file("target/a-first", b"first")
        failed = self.file("target/b-fail", b"not removed")
        later = self.file("target/c-later", b"not attempted")
        before = self.selected_entries(["target"])
        unlink = os.unlink

        def fail_second(path, *args, **kwargs):
            if Path(path).name == "b-fail":
                raise OSError("injected unlink failure")
            return unlink(path, *args, **kwargs)

        with patch.object(os, "unlink", fail_second), self.assertRaises(build_clean.CleanError) as caught:
            build_clean.clean(self.root)
        self.assert_actual_partial(caught.exception.report, before)
        self.assertEqual(b"not removed", failed.read_bytes())
        self.assertEqual(b"not attempted", later.read_bytes())

    def test_rmdir_io_failure_counts_removed_leaves_without_counting_directory(self):
        self.file("target/a-first", b"first")
        later = self.file("tools/consumers/java/target/z-later", b"later candidate")
        before = self.selected_entries(["target", "tools/consumers/java/target"])
        rmdir = os.rmdir

        def fail_target(path, *args, **kwargs):
            if Path(path).name == "target":
                raise OSError("injected rmdir failure")
            return rmdir(path, *args, **kwargs)

        with patch.object(os, "rmdir", fail_target), self.assertRaises(build_clean.CleanError) as caught:
            build_clean.clean(self.root)
        self.assert_actual_partial(caught.exception.report, before)
        self.assertTrue((self.root / "target").is_dir())
        self.assertEqual(0, caught.exception.report["removed"]["directories"])
        self.assertEqual(b"later candidate", later.read_bytes())


class BuildCleanCliTests(BuildCleanFixture):
    """Run the real public CLI from outside a minimal copied checkout."""

    def setUp(self):
        super().setUp()
        (self.root / "tools").mkdir()
        for name in ("build.py", "rust_build_proof.py", "build_clean.py", "build_feedback.py",
                     "release_version.py", "test.py", "raw_protocol.py"):
            shutil.copy2(TOOLS / name, self.root / "tools" / name)

    def cli(self, *arguments):
        environment = {
            "PATH": "", "HOME": str(self.outer), "PYTHONNOUSERSITE": "1",
        }
        return subprocess.run(
            [sys.executable, str(self.root / "tools/build.py"), *arguments],
            cwd=self.outer, env=environment, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )

    def cli_report(self, *arguments, success=True):
        result = self.cli(*arguments)
        if success:
            self.assertEqual(0, result.returncode, result.stderr)
        else:
            self.assertNotEqual(0, result.returncode)
        return json.loads(result.stdout)

    def test_cli_preview_clean_repeat_preserves_tree_without_bytecode_or_new_release(self):
        roots = self.populate()
        preserved = self.sentinels()
        expected = self.counts(self.selected_entries(roots))
        before = self.tree(self.outer)
        preview = self.cli_report("--target", "clean", "--dry-run")
        self.assert_report(preview, dry_run=True, planned=expected, removed=self.zero)
        self.assertEqual(before, self.tree(self.outer))
        generations = sorted((self.root / "build/releases").iterdir())
        report = self.cli_report("--target", "clean")
        self.assert_report(report, planned=expected, removed=expected)
        self.assertEqual(roots, report["roots"])
        self.assertEqual(preserved, {path: self.tree(path) for path in preserved})
        self.assertEqual(generations, sorted((self.root / "build/releases").iterdir()))
        for relative in roots:
            self.assertFalse(os.path.lexists(self.root / relative), relative)
        second = self.cli_report("--target", "clean")
        self.assert_report(second, planned=self.zero, removed=self.zero)
        self.assertFalse((self.root / "tools/__pycache__").exists())
        self.assertFalse((self.root / "dist/publication.json").exists())
        self.assert_own_lock_released()

    def test_clean_all_purges_both_output_trees_without_following_links(self):
        log = self.file("build/logs/old/build.log")
        self.file("build/releases/old/rust/build.json", b"stale proof")
        self.file("build/testdata/scratch/.hidden")
        attributes = self.file("build/releases/old/python/snapshot/.gitattributes")
        self.addCleanup(lambda: attributes.parent.chmod(0o755) if attributes.parent.exists() else None)
        attributes.parent.chmod(0o555)
        self.file("dist/publication.json", b"stale publication")
        self.file("dist/.unknown/archive.tar")
        # Build tools can hardlink the same artifact into both directories.
        os.link(log, self.root / "dist/linked.log")
        outside = self.outer / "build"
        outside.mkdir()
        (outside / "keep").write_bytes(b"outer build")
        (self.root / "build/external").symlink_to(outside, target_is_directory=True)
        preserved = [outside, self.file("target/keep"), self.file(".tools/cache/keep")]
        preserved = {path: self.tree(path) for path in preserved}
        roots = [self.root / name for name in ("build", "dist")]
        inodes = [path.stat().st_ino for path in roots]
        expected = self.counts(self.selected_entries(["build", "dist"]))
        expected["directories"] -= len(roots)

        before = self.tree(self.outer)
        preview = self.cli_report("--target", "clean-all", "--dry-run")
        self.assertIsNone(preview["planned"])
        self.assertEqual(self.zero, preview["removed"])
        self.assertEqual(["build", "dist"], preview["roots"])
        self.assertEqual(before, self.tree(self.outer))
        purge = self.cli_report("--target", "clean-all")
        self.assertIsNone(purge["planned"])
        self.assertEqual(expected, purge["removed"])
        for path in roots:
            self.assertEqual([], list(path.iterdir()))
        self.assertEqual(inodes, [path.stat().st_ino for path in roots])
        self.assertEqual(preserved, {path: self.tree(path) for path in preserved})
        second = self.cli_report("--target", "clean-all")
        self.assertEqual(self.zero, second["removed"])

    def test_clean_all_checks_descendants_only_during_deletion(self):
        output = self.file("build/logs/remove", b"build output")
        nested = self.file("dist/nested/.git", b"gitdir: elsewhere")
        sibling = self.file("dist/nested/keep", b"checkout data")
        before = self.tree(self.outer)
        preview = self.cli_report("--target", "clean-all", "--dry-run")
        self.assertEqual(["build", "dist"], preview["roots"])
        self.assertIsNone(preview["planned"])
        self.assertEqual(before, self.tree(self.outer))

        result = self.cli_report("--target", "clean-all", success=False)
        self.assertIn("dist/nested/.git", result["error"])
        self.assertEqual(dict(self.zero, files=1, directories=1, logical_bytes=12), result["removed"])
        self.assertFalse(output.exists())
        self.assertEqual(b"gitdir: elsewhere", nested.read_bytes())
        self.assertEqual(b"checkout data", sibling.read_bytes())
        self.assert_own_lock_released()

    def test_clean_all_restores_read_only_directory_mode_on_failure(self):
        snapshot = self.root / "build/snapshot"
        snapshot.mkdir(parents=True)
        os.mkfifo(snapshot / "pipe")
        self.addCleanup(snapshot.chmod, 0o755)
        snapshot.chmod(0o555)
        result = self.cli_report("--target", "clean-all", success=False)
        self.assertIn("build/snapshot/pipe", result["error"])
        self.assertEqual(0o555, stat.S_IMODE(snapshot.stat().st_mode))
        self.assertTrue(stat.S_ISFIFO((snapshot / "pipe").lstat().st_mode))
        self.assert_own_lock_released()

    def test_clean_all_validates_both_roots_before_deleting(self):
        (self.root / "dist").rmdir()
        outside = self.outer / "elsewhere"
        outside.mkdir()
        (self.root / "dist").symlink_to(outside, target_is_directory=True)
        self.file("build/keep", b"build output")
        before = self.tree(self.outer)
        for arguments in (("--dry-run",), ()):
            with self.subTest(arguments=arguments):
                result = self.cli_report("--target", "clean-all", *arguments, success=False)
                self.assertIn("symlinked root or ancestor: dist", result["error"])
                self.assertEqual(self.zero, result["removed"])
                self.assertEqual(before, self.tree(self.outer))

    def test_cli_empty_checkout_and_help_without_installed_build_tools(self):
        (self.root / "dist").rmdir()
        before = self.tree(self.outer)
        help_result = self.cli("--help")
        self.assertEqual(0, help_result.returncode, help_result.stderr)
        self.assertIn("clean", help_result.stdout)
        self.assertEqual(before, self.tree(self.outer))
        report = self.cli_report("--target", "clean")
        self.assert_report(report, planned=self.zero, removed=self.zero)
        self.assertFalse((self.root / "build").exists())
        self.assertFalse((self.root / "tools/__pycache__").exists())

    def test_cli_invalid_flag_combinations_do_not_mutate_checkout(self):
        self.file("target/cache", b"must survive")
        before = self.tree(self.outer)
        for arguments in (
                ("--target", "clean", "--native-targets", "macos-arm64"),
                ("--target", "clean-all", "--native-targets", "macos-arm64"),
                ("--target", "rust", "--dry-run"),
                ("--target", "all", "--rust-host-only"),
                ("--target", "native", "--rust-host-only"),
                ("--target", "clean", "--rust-host-only"),
                ("--target", "clean-all", "--rust-host-only"),
                ("--dry-run",),
                ("--target", "clean", "--unknown-flag")):
            with self.subTest(arguments=arguments):
                result = self.cli(*arguments)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual(before, self.tree(self.outer))
        self.assertFalse((self.root / "build").exists())

    def test_cli_foreign_lock_blocks_clean_preview_and_build_without_releases(self):
        self.file("target/cache", b"must survive")
        lock = self.file("dist/.rust-first-build.lock", b"foreign lock\n")
        before = self.tree(self.outer)
        for arguments in (
                ("--target", "clean"),
                ("--target", "clean", "--dry-run"),
                ("--target", "clean-all"),
                ("--target", "clean-all", "--dry-run"),
                ("--target", "rust")):
            with self.subTest(arguments=arguments):
                result = self.cli(*arguments)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual(before, self.tree(self.outer))
                if arguments[1] in ("clean", "clean-all"):
                    report = json.loads(result.stdout)
                    self.assertIs("--dry-run" in arguments, report["dry_run"])
                    self.assertEqual(self.zero, report["removed"])
        self.assertFalse((self.root / "build").exists())
        self.assertEqual(b"foreign lock\n", lock.read_bytes())

    def test_cli_later_malformed_candidate_returns_zero_deletion_report(self):
        self.file("target/cache", b"must survive")
        self.file("tools/consumers/java/target/nested/.git/config", b"repository")
        before = {name: self.tree(self.root / name)
                  for name in ("target", "tools/consumers/java/target")}
        report = self.cli_report("--target", "clean", success=False)
        self.assert_report(report, removed=self.zero)
        self.assertEqual(before, {name: self.tree(self.root / name) for name in before})
        self.assertFalse((self.root / "build").exists())
        self.assertFalse((self.root / "tools/__pycache__").exists())
        self.assert_own_lock_released()


RUST_C_CONTROL = "rust/linux-x86_64/barry-c-static"


def write_docker_selection(root, *, version="1.0.0", host="linux-x86_64"):
    """Use real publication paths and inventories, with small stand-ins for build outputs."""
    from container_build import ALL_SCOPE, IOS_SLICES, JNI_PLATFORMS

    def file(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def record(path, value):
        return file(path, (json.dumps(value) + "\n").encode())

    generation = root / "build/releases/selected"
    overview = file(generation / "README.md", f"Library release: `{version}`.\n".encode())
    grant = file(generation / "LICENSE", CHECKOUT_LICENSE.read_bytes())
    copies = {"README.md": overview, "LICENSE": grant}
    proofs = []
    for target in (*[key for key in ALL_SCOPE if key != "native"], "wasm-threads"):
        lane = generation / target
        products = lane / "products"
        if target == "rust":
            file(products / "README.md", b"Rust guide\n")
            file(products / "LICENSE", b"Rust product license\n")
            file(products / "notices/rust/LICENSE-MIT", b"toolchain license\n")
            rust_roles = build.proof.artifact_roles("rust", rust_keys=DESKTOP_PLATFORMS)
            for role, name in rust_roles.items():
                regular = role.endswith("/rust_rlib")
                file(products / name, b"standalone rlib" if regular else b"executable product").chmod(
                    0o644 if regular else 0o755)
        elif target in ("wasm", "wasm-threads"):
            file(products / "wasm/index.mjs", b"shared entry point")
            for mode in ("serial", "threads"):
                file(products / "wasm" / mode / "barry_wasm.wasm", mode.encode())
        elif target == "desktop":
            bundle = products / "barry-python-gui"
            file(bundle / "barry-python-gui", b"GUI executable").chmod(0o755)
            file(bundle / "_internal/library.so", b"library bytes").chmod(0o640)
            (bundle / "_internal/library-alias.so").symlink_to("library.so")
            (bundle / "_internal").chmod(0o750)
        else:
            file(build.proof.projected_products(products, target) / "artifact", target.encode())
            if target == "java":
                file(products / "publication.json", b'{"fixture": "nested product data"}\n')
        receipt = {
            "schema_version": 4, "target": target, "target_scope": [target],
            "library_version": version, "artifact_inventory": build.proof.inventory(
                build.proof.artifact_paths(products, target), products),
        }
        if target == "rust":
            rust_path = lane / "build.json"
            rust_receipt = receipt
            receipt["schema_version"] = 5
            receipt["artifacts"] = rust_roles
        else:
            proofs.append(record(lane / "build.json", receipt))
        if target != "wasm-threads":
            copies[target] = build.proof.projected_products(products, target)

    native = generation / "native/products/native"
    native_readme = file(native / "README.md", b"native guide\n")
    native_scope = [*JNI_PLATFORMS, "ios"]
    artifacts = {}
    for key in native_scope:
        product = native / key
        if key == "ios":
            for slice_key in IOS_SLICES:
                file(product / "slices" / slice_key / "libbarry.a", slice_key.encode())
        file(product / "README.md", key.encode())
        receipt = record(product / "build.json", {
            "schema_version": 3, "library_version": version, "target": key, "target_scope": native_scope,
            "inventory": build.proof.inventory(build.proof.files(product), product),
        })
        artifacts[key] = {"receipt": receipt.relative_to(native).as_posix()}
    native_manifest = record(native / "native-manifest.json", {
        "schema_version": 3, "library_version": version, "target_scope": native_scope,
        "artifacts": {key: artifacts[key] for key in JNI_PLATFORMS},
        "products": {"ios": artifacts["ios"]},
        "documentation": {"README.md": build.proof.facts(native_readme)},
    })
    recipes = targets()
    rust_receipt["rust_build_info"] = {
        "producer": recipes[host]["triple"], "scope": "desktop", "targets": list(DESKTOP_PLATFORMS),
        "native_manifest": build.proof.facts(native_manifest),
        "variants": {key: {"triple": recipes[key]["triple"],
                           "native_receipt": build.proof.facts(native / artifacts[key]["receipt"])}
                     for key in DESKTOP_PLATFORMS},
    }
    proofs[:0] = [record(rust_path, rust_receipt)]
    proofs.append(native_manifest)
    copies["native"] = native

    products = []
    (root / "dist").mkdir(exist_ok=True)
    for name, source in sorted(copies.items()):
        canonical = root / "dist" / name
        if source.is_dir():
            shutil.copytree(source, canonical, symlinks=True)
        else:
            shutil.copy2(source, canonical)
        products.append({"canonical": canonical.relative_to(root).as_posix(),
                         "source": source.relative_to(root).as_posix(), "prior_product": None,
                         "files": build.proof.published_inventory(source, name)})
    selection = {
        "schema_version": 3, "library_version": version, "target_scope": list(ALL_SCOPE),
        "products": products, "proofs": [path.relative_to(root).as_posix() for path in proofs],
    }
    record(generation / "publication.json", selection)
    record(root / "dist/publication.json", selection)
    return selection


def docker_archive_names(version):
    """Assert the public naming contract independently of the production naming helper."""
    return f"barry-distribution-{version}.tar.zst", f"barry-distribution-raw-{version}.tar.zst"


FIXTURE_RUN_ID = "20261129T010203Z-0123456789ab"
QUALITY_SELECTORS = ("quality-qrcode-allEnabled", "quality-itf-allEnabled")
CONTAINER_PUBLICATION = "/workspace/project/dist/publication.json"


def report_bytes(value):
    return (json.dumps(value) + "\n").encode()


def file_facts(contents):
    return {"size": len(contents), "sha256": hashlib.sha256(contents).hexdigest()}


def native_reports(suites, publication, publication_hash, exit_code, *, scheduled=False):
    """Small native-shaped reports; neither the fixture nor the installer regrades them."""
    if exit_code == 2:
        return {}
    passed = exit_code == 0
    if set(suites) == set(QUALITY_SELECTORS):
        selected_types = ["QR_CODE", "ITF"]
        ordinary, named = "outcomes.jsonl", "special-cases/outcomes.jsonl"
        rows = [
            *({"ordinal": i, "index": i, "symbology": "QR_CODE", "status": "success"} for i in range(9)),
            {"ordinal": 9, "index": 9, "symbology": "QR_CODE", "status": "no_decode",
             "error": "fixture QR threshold tolerates this miss"},
            {"ordinal": 10, "index": 0, "symbology": "ITF",
             **({"status": "success"} if passed else
                {"status": "payload_mismatch", "error": "fixture ITF threshold miss"})},
        ]
        cases = [
            {"target": "rust", "operation": "scan", "symbology": "ITF",
             "case_id": "itf-fixture-named", "passed": passed,
             **({"status": "success"} if passed else {"status": "failed", "error": "fixture named mismatch"})},
        ]
        reports = {ordinary: b"".join(map(report_bytes, rows)), named: b"".join(map(report_bytes, cases))}
        totals = {
            "QR_CODE": {"passed": True, "scheduled": 10, "completed": 10, "required": 9, "successes": 9,
                        "counts_by_status": {"success": 9, "no_decode": 1}},
            "ITF": {"passed": passed, "scheduled": 1, "completed": 1, "required": 1, "successes": int(passed),
                    "counts_by_status": {"success" if passed else "payload_mismatch": 1}},
        }
        result = {
            "schema_version": 4, "suite": "quality", "qualification": False,
            "publication": {"path": str(publication), "sha256": publication_hash},
            "settings": {"selected_types": selected_types, "all_enabled": True},
            "outcomes": {"path": ordinary, "sha256": file_facts(reports[ordinary])["sha256"]},
            "special": {"complete": True, "passed": passed, "errors": [], "outcomes_path": named,
                        "outcomes_sha256": file_facts(reports[named])["sha256"]},
            "errors": [], "complete": True, "passed": passed, "exit_code": exit_code, "per_type": totals,
        }
        return {**reports, "results.json": report_bytes(result)}

    suite, = suites
    integrated = suite in ("all", "integration")
    rust_only = suite == "rust"
    python = [".venv/bin/python", "-m", "unittest", "-v", "FixturePublicSuite"]
    smoke = [".venv/bin/python", "tools/generated_smoke.py"]
    commands = [(["cargo", "test"], exit_code if rust_only else 0)] if (integrated or rust_only) else []
    if not rust_only:
        commands.append((python, exit_code))
    if suite in ("all", "unit"):
        commands.append((["node", "--test"], 0))
    if integrated:
        commands.append((smoke, exit_code))
    result = {"schema_version": 1, "suite": suite, "qualification": False, "passed": passed,
              "publication": str(publication) if integrated else None,
              "publication_sha256": publication_hash if integrated else None,
              "commands": [{"argv": argv, "returncode": status} for argv, status in commands]}
    if scheduled or rust_only:
        workers = 1 if rust_only else 2
        result.update(schema_version=2, workers=workers)
        phases = ["rust"] if rust_only else (["rust"] if integrated else []) + ["python"]
        if suite in ("all", "unit"):
            phases.append("node")
        if integrated:
            phases.append("smoke")
        for phase, row in zip(phases, result["commands"], strict=True):
            row.update(phase=phase, elapsed_ms=1.25)
            if phase == "smoke":
                continue
            status = row["returncode"]
            child_code = status
            if phase == "rust":
                members = ["fixture::member"]
                argv = (["cargo", "test", "--locked", "--offline", "-p", "barry", "--lib", "--", "--test-threads=1"]
                        if rust_only else ["cargo", "test", "--", "--exact", "--test-threads=2", *members])
                terminal = {"cases": [{"id": members[0], "status": "failed" if status else "passed"}],
                            "counts": {"passed": 1 - status, "failed": status, "ignored": 0, "measured": 0,
                                       "filtered_out": 0}}
                child_code = 101 if status else 0
            elif phase == "python":
                members = ["test_fixture.FixturePublicSuite.test_named_barcode_fixture"]
                argv = [".venv/bin/python", "tools/functional_test_phase.py", "--shard", "fixture-ids.json"]
                terminal = {"cases": [{"id": members[0], "status": "passed" if passed else "failed"}],
                            "fixtures": []}
            else:
                members = ["tests/browser_direct_contract.test.mjs"]
                argv = ["node", "--test", "--test-concurrency=2", *members]
                terminal = {"counts": {"tests": 1, "pass": 1, "fail": 0, "cancelled": 0, "skipped": 0, "todo": 0}}
            row["argv"] = [".venv/bin/python", "tools/functional_test_phase.py", "--phase", phase]
            row["detail"] = {"phase": phase, "suite": suite, "workers": workers, "returncode": status,
                             "planned": [{"key": phase, "members": members}],
                             "children": [{"key": phase, "argv": argv, "returncode": child_code,
                                           "state": "completed", "verdict": status, **terminal}]}
            if phase == "rust" and not rust_only:
                row["detail"]["enumeration"] = {"argv": ["cargo", "test", "--", "--list", "--format", "terse"],
                                                "returncode": 0}
    reports = {"results.json": report_bytes(result)}
    if integrated:
        outcomes = [{"target": "wasm", "operation": "scan", "symbology": "ITF",
                     "control": "itf-smoke-fixture.gray", "passed": passed,
                     **({} if passed else {"error": "fixture smoke control mismatch"})}]
        probes = [] if passed else [{"target": "cpp", "control": "cpp-fixture-control.gray",
                                     "passed": False, "error": "fixture C++ probe mismatch"}]
        cases = [{"target": "rust", "symbology": "ITF", "case_id": "itf-smoke-named",
                  "status": "success" if passed else "not_run", "passed": passed,
                  **({} if passed else {"error": "fixture smoke phase blocked"})}]
        named = "special-cases/outcomes.jsonl"
        reports["generated-smoke/outcomes.jsonl"] = b"".join(map(report_bytes, outcomes))
        reports[f"generated-smoke/{named}"] = b"".join(map(report_bytes, cases))
        report = {
            "schema_version": 1, "kind": "generated-functional-smoke", "qualification": False, "passed": passed,
            "outcomes": outcomes, "cpp_witnesses": probes, "errors": [],
            "special_cases": {"complete": passed, "passed": passed, "outcomes_path": named,
                              "outcomes_sha256": file_facts(reports[f"generated-smoke/{named}"])["sha256"]},
        }
        if scheduled:
            from test_support import canonical

            ordinary = "generated-smoke/outcomes.jsonl"
            reports[ordinary] = b"".join(canonical({"collection": "outcomes", "owner": 1, "ordinal": index, "row": row})
                                         for index, row in enumerate(outcomes))
            reports[f"generated-smoke/{named}"] = canonical({
                **cases[0], "operation": "scan", "status": "success", "passed": True, "error": None,
            })
            report.update(special_only=False, cpp_witnesses=[],
                          ordinary_journal={"path": "outcomes.jsonl", "sha256": file_facts(reports[ordinary])["sha256"]},
                          special_cases={"complete": True, "passed": True, "errors": [], "expected_calls": [["rust", "scan"]],
                                         "scheduled": 1, "completed": 1, "outcomes_path": named,
                                         "outcomes_sha256": file_facts(reports[f"generated-smoke/{named}"])["sha256"]})
        reports["generated-smoke/results.json"] = report_bytes(report)
    return reports


def read_delivery_files(run):
    return {path.relative_to(run).as_posix(): path.read_bytes()
            for path in run.rglob("*") if path.is_file()}


class ContainerArtifactExportTests(unittest.TestCase):
    """Exercise real audited copies and archives, not expensive product builds."""

    def setUp(self):
        import check_release
        import container_build
        self.container = container_build
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.outer = Path(temporary.name).resolve()
        self.root = self.outer / "project"
        self.root.mkdir()
        self.output = self.outer / "delivery"
        for module in (container_build, check_release, container_build.proof):
            self.enterContext(patch.object(module, "ROOT", self.root))
        self.enterContext(patch.object(check_release, "license_index", return_value={
            "LICENSE": {"kind": "license"}, "tools/browser_runtime_pins.json": {"kind": "configuration"}}))
        self.enterContext(patch.object(check_release, "audit_notices"))
        self.enterContext(patch.object(container_build, "_python", return_value=Path(sys.executable)))
        # Product compilation/authentication has its own real-product smoke;
        # these fixtures isolate the filesystem delivery transaction.
        self.enterContext(patch.object(container_build, "_authenticate_staged"))
        self.enterContext(patch.object(container_build, "_compatibility_evidence"))
        self.host = "linux-x86_64"
        self.enterContext(patch.object(container_build, "_producer_host", side_effect=lambda _: self.host))
        self.header = ("# " + check_release.SENTENCE + "\n# SPDX-License-Identifier: MIT\n"
                       "# " + check_release.COPYRIGHT + "\n").encode()
        self.file("tools/example.py", self.header + b"print('public source')\n")
        self.file("Dockerfile", check_release.DOCKERFILE_SYNTAX.encode() + b"\n" + self.header + b"FROM scratch\n")
        self.file(".dockerignore", self.header + b"**/build\n")
        self.file("LICENSE", CHECKOUT_LICENSE.read_bytes())
        self.file("tools/browser_runtime_pins.json", b'{"schema_version":3}\n')
        self.file(".tools/browser-runtime/receipt.json", b"actual fixture live receipt\n")
        custody = self.file(container_build.LIPO_CUSTODY, b'{"version":"23.1.5"}\n')
        self.record(container_build.NATIVE_LOCK, {
            "host": "fixture", "packaging_source": {"provenance": container_build.proof.facts(custody)}})
        self.file(".tools/native/bin/compiler", b"must not ship")
        self.file(".venv/bin/python", b"must not ship")
        self.file("target/cache", b"must not ship")
        self.release = "build/releases/selected"
        self.selection = write_docker_selection(self.root)
        self.product = self.root / self.release / "rust/products/linux-x86_64/barry-c-static"
        self.file(self.release + "/rust/snapshot/tools/example.py", self.header)
        self.file(self.release + "/rust/unselected.json", b"must not ship")
        self.file(self.release + "/rust/rustc-version.log", b"must not ship")
        self.file(self.release + "/work/rust/build.log", b"must not ship")
        self.file(self.release + "/prior-dist/old", b"must not ship")
        self.file(self.release + "/failed-publication/old", b"must not ship")
        self.file(self.release + "/failure.json", b"must not ship")
        self.file("build/releases/retired/README.md", b"must not ship")
        self.file("build/work/selected/rust/cache/object", b"must not ship")
        self.file("build/logs/selected/rust/build.log", b"must not ship")
        self.file("build/transactions/selected/prior-dist/old", b"must not ship")
        self.file(self.release + "/desktop/outside-proof.txt", b"must not ship")
        self.file("dist/stale-flat-product", b"must not ship")
        self.enterContext(patch.object(container_build, "_selection",
                                      side_effect=lambda _workers: (self.selection, {}, {})))
        self.file("build/offline-fence.json", b'{"unix_ipc":true,"loopback_tcp":true}\n')
        self.record(container_build.SOURCE_STATE, check_release.source_state())

    def file(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def record(self, relative, value):
        return self.file(relative, (json.dumps(value) + "\n").encode())

    def extract(self, *, raw=False):
        from docker_distribution import zstd_reader

        product, closure = docker_archive_names(self.selection["library_version"])
        archive = self.output / (closure if raw else product)
        with archive.open("rb") as stream:
            self.assertEqual(b"\x28\xb5\x2f\xfd", stream.read(4))
        destination = self.outer / (self.output.name + "-unpacked") / ("raw" if raw else "products")
        destination.mkdir(parents=True)

        def retained_permissions(member, path):
            # Match tar --same-permissions while retaining data-filter confinement.
            filtered = tarfile.data_filter(member, path)
            if filtered is not None and (filtered.isfile() or filtered.isdir()):
                filtered.mode = member.mode & 0o777
            return filtered
        with zstd_reader(archive) as stream, tarfile.open(fileobj=stream, mode="r|") as source:
            source.extractall(destination, filter=retained_permissions)
        return destination

    def test_debian_notice_names_survive_windows_safe_archive_export(self):
        from desktop_linux_licenses import collect
        from docker_distribution import _read_archive, write_archive

        library = self.file("libexample.so", b"runtime")
        first = self.file("dpkg/libexample:arm64.list", b"dpkg record")
        second = self.file("dpkg/libexample%3Aarm64.list", b"distinct record")
        notice = self.file("copyright", b"notice")
        identity = "libexample:arm64"
        packages = {identity: {"binary_package": "libexample", "binary_identity": identity,
                               "source_package": "example", "source_version": "1.0"}}
        target = self.root / "notices"
        with patch("desktop_linux_licenses._manifest", return_value=({}, {}, None)), \
                patch("desktop_linux_licenses._debian_inventory", return_value=({str(library): {identity}}, packages)), \
                patch("desktop_linux_licenses.debian_notices", return_value=[notice]), \
                patch("desktop_linux_licenses.debian_control_files", return_value=[first, second]), \
                patch("desktop_linux_licenses._run", return_value="installed metadata"):
            evidence = collect([library], target)
        archive = self.outer / "notices.tar.zst"
        write_archive(archive, target, target.rglob("*"))
        members = _read_archive(archive)
        records = {row["path"]: row for row in evidence["packages"][identity]["files"]}
        for source, ending in ((first, "libexample%3Aarm64.list"), (second, "libexample%253Aarm64.list")):
            row = records[str(source)]
            name = row["copied"]
            self.assertEqual(name.split("/")[0], "libexample%3Aarm64")
            self.assertEqual(name.rsplit("/", 1)[1], ending)
            self.assertEqual(members[name][2:], (source.stat().st_size, hashlib.sha256(source.read_bytes()).hexdigest()))

    def test_archive_retains_selected_product_permissions(self):
        receipt = "native/linux-x86_64/build.json"
        (self.root / "dist" / receipt).chmod(0o444)
        (self.root / "dist/README.md").chmod(0o600)
        self.container.export_release(self.output, suites=())
        for extracted in (self.extract(), self.extract(raw=True) / "dist"):
            self.assertEqual(0o444, stat.S_IMODE((extracted / receipt).stat().st_mode))
            self.assertEqual(0o600, stat.S_IMODE((extracted / "README.md").stat().st_mode))

    def assert_selected_dist(self, extracted, *, raw, root_report=False):
        source = self.root / "dist"
        selected = {"publication.json"} if raw else set()
        for row in self.selection["products"]:
            relative = Path(row["canonical"]).relative_to("dist")
            selected.add(relative.as_posix())
            selected.update(path.relative_to(source).as_posix() for path in (source / relative).rglob("*"))
        self.assertEqual(selected | ({"test-results.html"} if root_report else set()),
                         {path.relative_to(extracted).as_posix() for path in extracted.rglob("*")})
        for relative in selected:
            member = source / relative
            restored = extracted / relative
            self.assertEqual(stat.S_IMODE(member.lstat().st_mode),
                             stat.S_IMODE(restored.lstat().st_mode), relative)
            if member.is_symlink():
                self.assertTrue(restored.is_symlink(), relative)
                self.assertEqual(os.readlink(member), os.readlink(restored))
            elif member.is_dir():
                self.assertTrue(restored.is_dir() and not restored.is_symlink(), relative)
            else:
                self.assertTrue(restored.is_file() and not restored.is_symlink(), relative)
                self.assertEqual(member.read_bytes(), restored.read_bytes(), relative)

    def assert_delivery(self, *, suites=(), attempt=None, engine="docker", serial=False):
        expected = set(docker_archive_names(self.selection["library_version"]))
        if suites:
            expected.add("tests")
        self.assertEqual(expected, {path.name for path in self.output.iterdir()})
        extracted, raw = self.extract(), self.extract(raw=True)
        self.assert_selected_dist(extracted, raw=False, root_report=bool(suites))
        if suites:
            html = (extracted / "test-results.html").read_text(encoding="utf-8")
            self.assertIn("<title>Barry tests · PASSED</title>", html)
            self.assertIn(attempt.parent.name, html)
            command = f"python3 tools/build.py --{engine}" + (" --serial" if serial else "")
            self.assertIn(command + "".join(f" --suite {suite}" for suite in suites), html)
        self.assert_selected_dist(raw / "dist", raw=True)
        self.assertFalse((extracted / "publication.json").exists())
        for dist in (extracted, raw / "dist"):
            self.assertEqual(CHECKOUT_LICENSE.read_bytes(), (dist / "LICENSE").read_bytes())
            self.assertTrue((dist / "java/publication.json").is_file())
            self.assertTrue((dist / "native/native-manifest.json").is_file())
            self.assertTrue((dist / "native/linux-x86_64/build.json").is_file())
            self.assertEqual(0o755, stat.S_IMODE((dist / RUST_C_CONTROL).stat().st_mode))
            self.assertEqual(0o755, stat.S_IMODE((dist / "rust/windows-arm64/barry-consumer.exe").stat().st_mode))
            self.assertEqual(0o644, stat.S_IMODE((dist / "rust/windows-arm64/libbarry.rlib").stat().st_mode))
            link = dist / "desktop/barry-python-gui/_internal/library-alias.so"
            self.assertTrue(link.is_symlink())
            self.assertEqual("library.so", os.readlink(link))
            self.assertEqual(b"library bytes", link.read_bytes())

        self.assertEqual({"dist", "build"}, {path.name for path in raw.iterdir()})
        self.assertEqual({"releases", "container-build.json"}, {path.name for path in (raw / "build").iterdir()})
        self.assertEqual({"selected"}, {path.name for path in (raw / "build/releases").iterdir()})
        generation = raw / self.release
        publication = raw / "dist/publication.json"
        self.assertEqual(publication.read_bytes(), (generation / "publication.json").read_bytes())
        self.assertEqual(CHECKOUT_LICENSE.read_bytes(), (generation / "LICENSE").read_bytes())
        expected = {"README.md", "LICENSE", "publication.json"}
        for receipt in self.selection["proofs"]:
            proof_path = Path(receipt).relative_to(self.release)
            expected.add(proof_path.as_posix())
            expected.update(parent.as_posix() for parent in proof_path.parents if parent != Path("."))
            products = proof_path.parent if proof_path.name == "native-manifest.json" else proof_path.parent / "products"
            expected.add(products.as_posix())
            expected.update(path.relative_to(self.root / self.release).as_posix()
                            for path in (self.root / self.release / products).rglob("*"))
        self.assertEqual(expected, {path.relative_to(generation).as_posix() for path in generation.rglob("*")})
        for target in ("wasm", "wasm-threads"):
            package = generation / target / "products/wasm"
            for mode in ("serial", "threads"):
                self.assertEqual(mode.encode(), (package / mode / "barry_wasm.wasm").read_bytes())
        receipt = json.loads((raw / "build/container-build.json").read_bytes())
        self.assertEqual({
            "schema_version": 2, "host": self.host, "suites": list(suites), "qualification": False,
            "attempt_sha256": file_facts(attempt.read_bytes())["sha256"] if attempt else None,
            "publication_sha256": self.container.proof.facts(publication)["sha256"],
        }, receipt)

    def test_dist_delivery_has_exact_selected_products_for_both_producers(self):
        for host in ("linux-x86_64", "linux-arm64"):
            with self.subTest(host=host):
                self.host = host
                rust_receipt = self.root / self.release / "rust/build.json"
                rust = json.loads(rust_receipt.read_bytes())
                architecture = "aarch64" if host == "linux-arm64" else "x86_64"
                rust["rust_build_info"]["producer"] = f"{architecture}-unknown-linux-gnu"
                rust_receipt.write_text(json.dumps(rust))
                self.output = self.outer / ("delivery-" + host)
                self.container.export_release(self.output, suites=())
                self.assert_delivery()
                (self.root / "build/container-build.json").unlink(missing_ok=True)

    def test_archive_names_use_the_selected_release_version(self):
        shutil.rmtree(self.root / self.release)
        shutil.rmtree(self.root / "dist")
        self.selection = write_docker_selection(self.root, version="7.4.12")
        self.container.export_release(self.output, suites=())
        self.assert_delivery()

    def write_test_runner(self, suites, exit_code, *, after="", scheduled=False):
        publication = self.root / "dist/publication.json"
        publication_hash = file_facts(publication.read_bytes())["sha256"]
        reports = native_reports(suites, publication, publication_hash, exit_code, scheduled=scheduled)
        self.file("tools/test.py", self.header + f"""
import argparse
from pathlib import Path
import sys
import unittest

parser = argparse.ArgumentParser()
parser.add_argument("--suite", nargs="+", required=True)
parser.add_argument("--publication", type=Path, required=True)
parser.add_argument("--run-id", required=True)
args = parser.parse_args()
assert tuple(args.suite) == {suites!r}
assert args.publication == Path({str(publication)!r})
assert Path.cwd() == args.publication.parent.parent
print("fixture runner started", flush=True)
if {exit_code} == 2:
    {after or "pass"}
    parser.exit(2, "public test preflight/authentication: missing fixture dependency\\n")

class FixturePublicSuite(unittest.TestCase):
    def test_named_barcode_fixture(self):
        self.assertNotEqual({exit_code}, 1, "fixture decoder rejected the named sample")

if args.suite[0] == "all":
    assert Path("build/compiled").read_text() == "fresh product"
if args.suite[0] == "all" or args.suite == ["unit"]:
    verdict = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(FixturePublicSuite))
    assert verdict.wasSuccessful() == ({exit_code} == 0)
run = Path("build/test-runs") / args.run_id
run.mkdir(parents=True, exist_ok=False)
for name, data in {reports!r}.items():
    path = run / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
for name in ("preparation/commands.json", "generated-smoke/controls/input.gray",
             "generated-smoke/special-cases/input.gray", "unselected.log"):
    path = run / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"private runner input")
{after}
sys.exit({exit_code})
""".encode())
        self.record(self.container.SOURCE_STATE, self.container.check_release.source_state())
        return reports, publication_hash

    def invoke_runner(self, suites, exit_code, *, scheduled=False, engine="docker", serial=False, snapshot=False):
        reports, publication_hash = self.write_test_runner(suites, exit_code, scheduled=scheduled)
        # A prior run must never be used as this invocation's report.
        self.file("build/test-runs/previous/results.json", b"unselected report")
        stdout = BytesIO()
        with TextIOWrapper(stdout, encoding="utf-8", write_through=True) as forwarded, redirect_stdout(forwarded):
            args = ["container_build.py", "build-and-export", "--suites-json", json.dumps(suites),
                    "--output", str(self.output), "--engine", engine, *(("--serial",) if serial else ()),
                    *(("--snapshot",) if snapshot else ())]
            with (patch.object(sys, "argv", args),
                  patch.object(self.container, "build", side_effect=lambda *, serial: self.file("build/compiled", b"fresh product"))):
                self.container.main()
            forwarded.flush()
            visible = stdout.getvalue().decode()
        run, = (self.output / "tests").iterdir()
        self.assertRegex(run.name, r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
        attempt = run / "attempt.json"
        recorded = json.loads(attempt.read_bytes())
        delivered = read_delivery_files(run)
        del delivered["attempt.json"]
        log = delivered.pop("runner.log")
        self.assertIn(b"fixture runner started", log)
        self.assertEqual(reports, delivered)
        elapsed_ms = recorded.pop("elapsed_ms")
        self.assertIn(type(elapsed_ms), (int, float))
        self.assertGreaterEqual(elapsed_ms, 0)
        self.assertLess(elapsed_ms, float("inf"))
        self.assertEqual({
            "schema_version": 2, "run_id": run.name, "host": self.host,
            "library_version": self.selection["library_version"], "publication_sha256": publication_hash,
            "suites": list(suites), "exit_code": exit_code, "status": ("passed", "failed", "error")[exit_code],
            "qualification": False, "files": {"runner.log": file_facts(log),
                                               **{name: file_facts(data) for name, data in reports.items()}},
        }, recorded)
        self.assertIn(f"dist/tests/{run.name}", visible)
        self.assertIn(recorded["status"], visible)
        for selector in suites:
            self.assertIn(selector, visible)
        return attempt, log.decode(), visible

    def test_guest_serial_option_reaches_offline_build_before_export(self):
        operations = []
        for serial in (False, True):
            args = ["container_build.py", "build-and-export", "--output", str(self.output)]
            if serial:
                args.append("--serial")
            with (patch.object(sys, "argv", args),
                  patch.object(self.container, "_public_identity"),
                  patch.object(self.container, "_source_unchanged"),
                  patch.object(self.container, "_offline_fence"),
                  patch.object(self.container, "_run", side_effect=lambda argv, **_: operations.append(argv[1:])),
                  patch.object(self.container, "export_release", side_effect=lambda _, **options: operations.append(options))):
                self.container.main()
        self.assertEqual([["tools/build.py", "--target", "all"],
                          {"suites": (), "serial": False, "engine": "docker", "snapshot": False},
                          ["tools/build.py", "--target", "all", "--serial"],
                          {"suites": (), "serial": True, "engine": "docker", "snapshot": False}], operations)

    def test_pass_archives_only_the_html_at_the_consumer_root(self):
        suites = ("all",)
        attempt, log, visible = self.invoke_runner(suites, 0)
        self.assertIn("test_named_barcode_fixture", log)
        self.assertIn("test_named_barcode_fixture", visible)
        self.assertIn("commands=4 passed=4 nonzero=0; exit=0", visible)
        self.assert_delivery(suites=suites, attempt=attempt)

    def test_rust_only_suite_reports_rust_without_generated_smoke(self):
        suites = ("rust",)
        attempt, _, visible = self.invoke_runner(suites, 0)
        self.assertIn("commands=1 passed=1 nonzero=0; exit=0", visible)
        self.assert_delivery(suites=suites, attempt=attempt)
        html = (self.outer / (self.output.name + "-unpacked") / "products/test-results.html").read_text(encoding="utf-8")
        self.assertIn(">Rust</a>", html)
        self.assertNotIn("Generated smoke", html)

    def test_failed_suite_keeps_native_test_names_smoke_misses_and_only_diagnostics(self):
        _, log, visible = self.invoke_runner(("all",), 1)
        for message in ("test_named_barcode_fixture", "fixture decoder rejected the named sample"):
            self.assertIn(message, visible)
            self.assertIn(message, log)
        self.assertIn("commands=4 passed=2 nonzero=2; exit=1", visible)
        self.assertIn('Failed command: {"argv": [".venv/bin/python", "-m", "unittest"', visible)
        for message in ("itf-smoke-fixture.gray", "fixture smoke control mismatch",
                        "cpp-fixture-control.gray", "fixture C++ probe mismatch", "itf-smoke-named", "not_run"):
            self.assertIn(message, visible)
        self.assertEqual({"tests"}, {path.name for path in self.output.iterdir()})
        self.assertFalse((self.root / "build/container-build.json").exists())

    def test_failed_snapshot_exports_the_verified_pair_with_its_failed_report(self):
        attempt, _, _ = self.invoke_runner(("all",), 1, snapshot=True)
        extracted, raw = self.extract(), self.extract(raw=True)
        self.assert_selected_dist(extracted, raw=False, root_report=True)
        self.assert_selected_dist(raw / "dist", raw=True)
        html = (extracted / "test-results.html").read_text()
        self.assertIn("<title>Barry tests · FAILED</title>", html)
        self.assertIn(attempt.parent.name, html)
        receipt = json.loads((raw / "build/container-build.json").read_bytes())
        self.assertEqual(file_facts(attempt.read_bytes())["sha256"], receipt["attempt_sha256"])

    def test_scheduled_suite_retains_child_failures_and_prints_ordinary_error_once(self):
        _, log, visible = self.invoke_runner(("all",), 1, scheduled=True)
        self.assertIn("fixture decoder rejected the named sample", log)
        self.assertIn('Functional case: {"id": "test_fixture.FixturePublicSuite.test_named_barcode_fixture"', visible)
        self.assertEqual(visible.count("fixture smoke control mismatch"), 1)
        self.assertEqual({"tests"}, {path.name for path in self.output.iterdir()})

    def test_preflight_error_before_native_report_keeps_actual_exit_and_log(self):
        _, log, visible = self.invoke_runner(("unit",), 2, snapshot=True)
        for stream in (log, visible):
            self.assertIn("public test preflight/authentication: missing fixture dependency", stream)
            self.assertNotIn("test_named_barcode_fixture", stream)
        self.assertIn("no native results.json", visible)
        self.assertIn("exit=2", visible)
        self.assertEqual({"tests"}, {path.name for path in self.output.iterdir()})

    def test_quality_output_lists_misses_without_changing_native_gates(self):
        for status in (0, 1):
            with self.subTest(status=status):
                self.output = self.outer / f"quality-{status}"
                attempt, _, visible = self.invoke_runner(QUALITY_SELECTORS, status, engine="podman", serial=True)
                self.assertIn("QR_CODE=9/10 required=9 passed", visible)
                self.assertIn("fixture QR threshold tolerates this miss", visible)
                if status == 0:
                    self.assertIn("ITF=1/1 required=1 passed", visible)
                    self.assert_delivery(suites=QUALITY_SELECTORS, attempt=attempt, engine="podman", serial=True)
                else:
                    self.assertIn("ITF=0/1 required=1 failed", visible)
                    self.assertIn("fixture ITF threshold miss", visible)
                    self.assertIn("itf-fixture-named", visible)
                    self.assertIn("fixture named mismatch", visible)
                    self.assertEqual({"tests"}, {path.name for path in self.output.iterdir()})

    def test_runner_failure_without_authentic_native_result_is_not_a_completed_attempt(self):
        suites = ("unit",)
        self.write_test_runner(suites, 1, after="(run / 'results.json').unlink()")
        with self.assertRaisesRegex(ValueError, "native report"):
            self.container.export_release(self.output, suites=suites)
        self.assertFalse(self.output.exists())

    def test_publication_edit_during_failed_tests_is_not_a_test_delivery(self):
        suites = ("unit",)
        self.write_test_runner(suites, 2, after="args.publication.write_bytes(b'changed during test')")
        with self.assertRaisesRegex(ValueError, "publication"):
            self.container.export_release(self.output, suites=suites)
        self.assertFalse(self.output.exists())

    def test_only_developer_adds_ml_dependencies_at_online_provisioning(self):
        for suites in ((), ("developer",), ("all",), ("unit",), QUALITY_SELECTORS):
            with (self.subTest(suites=suites),
                  patch.object(sys, "argv", ["container_build.py", "provision", "--suites-json", json.dumps(suites)]),
                  patch.object(self.container, "_public_identity"),
                  patch.object(self.container, "_run") as process, patch.object(self.container, "refresh") as refresh):
                self.container.main()
            pip, native = (call.args[0] for call in process.call_args_list)
            self.assertEqual([Path(sys.executable), "-m", "pip", "install"], pip[:4])
            expected = ["-e", ".[dev]", "-e", "./apps/barry-python-gui"]
            if suites == ("developer",):
                expected = ["--only-binary=zint-bindings", "-e", ".[dev,ml]",
                            "-e", "./apps/barry-python-gui", "zxing-cpp"]
            self.assertEqual(expected, pip[4:])
            self.assertEqual([Path(sys.executable), "tools/provision_native.py", "--scope", "all"], native)
            refresh.assert_called_once_with()

    def test_existing_and_symlinked_outputs_preserve_sentinels(self):
        sentinel = self.outer / "sentinel"
        sentinel.mkdir()
        (sentinel / "keep").write_bytes(b"user data")
        variants = [sentinel, self.root / "build/output", self.outer / "relative/../bad"]
        alias = self.outer / "alias"
        alias.symlink_to(sentinel, target_is_directory=True)
        variants.append(alias)
        parent_alias = self.outer / "parent-alias"
        parent_alias.symlink_to(sentinel, target_is_directory=True)
        variants.append(parent_alias / "new")
        for output in variants:
            with self.subTest(output=output), self.assertRaises(ValueError):
                self.container.export_release(output, suites=("all",))
        self.assertEqual(b"user data", (sentinel / "keep").read_bytes())
        self.assertEqual(["keep"], [path.name for path in sentinel.iterdir()])

    def test_escaping_proofs_and_links_between_desktop_siblings_prevent_selection(self):
        sentinel = self.file("dist/desktop/elsewhere", b"bundle-external sentinel")
        proofs = self.selection["proofs"]
        self.selection["proofs"] = ["../keep"]
        with self.assertRaises(ValueError):
            self.container.export_release(self.output, suites=())
        self.assertFalse(self.output.exists())
        (self.root / "build/container-build.json").unlink(missing_ok=True)
        self.selection["proofs"] = proofs
        link = self.root / "dist/desktop/barry-python-gui/_internal/library-alias.so"
        link.unlink()
        link.symlink_to("../../elsewhere")
        with self.assertRaises(ValueError):
            self.container.export_release(self.output, suites=())
        self.assertFalse(self.output.exists())
        self.assertEqual(b"bundle-external sentinel", sentinel.read_bytes())

    def test_changed_or_missing_generation_publication_prevents_export(self):
        publication = self.root / self.release / "publication.json"
        for damage in ("changed", "absent"):
            with self.subTest(damage=damage):
                if damage == "changed":
                    # Identical parsed JSON is not enough to bind the exact bytes.
                    publication.write_bytes(publication.read_bytes() + b"\n")
                else:
                    publication.unlink()
                with self.assertRaisesRegex(ValueError, "publication"):
                    self.container.export_release(self.output, suites=())
                self.assertFalse(self.output.exists())
                (self.root / "build/container-build.json").unlink(missing_ok=True)

    def test_changed_lipo_provenance_never_selects_final_archive(self):
        self.file(self.container.LIPO_CUSTODY, b"changed custody")
        with self.assertRaisesRegex(ValueError, "custody differs"):
            self.container.export_release(self.output, suites=())
        self.assertFalse(self.output.exists())

    def test_changed_or_missing_copies_never_select_final_archive(self):
        original = self.container.public_build.copy
        for damage in ("changed", "missing"):
            def damaged_copy(source, destination):
                result = original(source, destination)
                if Path(destination).name == "README.md":
                    if damage == "changed":
                        Path(destination).write_bytes(b"corrupted copy")
                    else:
                        Path(destination).unlink()
                return result
            with self.subTest(damage=damage), patch.object(self.container.public_build, "copy", damaged_copy), \
                    self.assertRaises((ValueError, OSError)):
                self.container.export_release(self.output, suites=())
            self.assertFalse(self.output.exists())
            (self.root / "build/container-build.json").unlink(missing_ok=True)
        self.assertEqual(b"executable product", self.product.read_bytes())


class DockerDistributionInstallTests(BuildCleanFixture):
    """Exercise the real archive streams, host transaction, and public CLI dispatcher."""

    version = "1.0.0"
    generation = Path("build/releases/selected")
    lock = Path("dist/.rust-first-build.lock")
    link = "desktop/barry-python-gui/_internal/library-alias.so"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.make_workspace(Path(temporary.name).resolve())

    def make_workspace(self, outer):
        self.outer = outer
        self.root = outer / 'project, "quoted"'
        (self.root / "dist").mkdir(parents=True)
        self.file("LICENSE", CHECKOUT_LICENSE.read_bytes())
        self.file("dist/publication.json", b"previous selection\n")
        self.file("dist/rust/barry-c-static", b"previous product\n").chmod(0o711)
        self.file("dist/.metadata/keep", b"previous dotfile\n")
        self.file("dist/barry-distribution-0.8.2.tar.zst", b"previous download\n")
        self.outside = self.outer / "user-file"
        self.outside.write_bytes(b"outside data\n")
        (self.root / "dist/old-link").symlink_to(self.outside)
        self.preserved_paths = (
            "build/releases/retired/rust/build.json", "build/logs/old/build.log",
            ".tools/cargo/config.toml", ".tools/native/bin/compiler", ".cargo/config.toml",
        )
        for path in self.preserved_paths:
            self.file(path, path.encode())
        self.dist_inode = (self.root / "dist").stat().st_ino
        self.output = self.outer / "downloads"

    def write_archive(self, destination, *, producer=None, raw=False, transform=None, extras=()):
        from docker_distribution import zstd_writer

        producer = self.producer if producer is None else producer
        dist = producer / "dist"
        roots = (producer / "build", dist) if raw else sorted(
            path for path in dist.iterdir() if path != dist / "publication.json")
        report = producer / "test-results.html"
        if not raw and report.is_file():
            roots.append(report)
        with zstd_writer(destination) as stream, tarfile.open(
                fileobj=stream, mode="w|", format=tarfile.PAX_FORMAT) as archive:
            def filtered(member):
                result = transform(member) if transform is not None else member
                if isinstance(result, bytes):
                    member.size = len(result)
                    archive.addfile(member, BytesIO(result))
                    return None
                return result

            for path in roots:
                archive.add(path, arcname=path.name, filter=filtered)
            for member in extras:
                archive.addfile(member)

    def make_delivery(self, *, host="linux-x86_64", suites=(), exit_code=0, scheduled=False,
                      elapsed_ms=None, engine="docker", serial=False, snapshot=False):
        self.producer = self.outer / "producer"
        write_docker_selection(self.producer, version=self.version, host=host)
        shutil.copyfile(CHECKOUT_LICENSE, self.producer / "LICENSE")
        publication_hash = file_facts((self.producer / "dist/publication.json").read_bytes())["sha256"]
        self.output.mkdir()
        self.product, self.raw = (self.output / name for name in docker_archive_names(self.version))
        attempt_hash = None
        if suites:
            self.run = self.output / "tests" / FIXTURE_RUN_ID
            payload = native_reports(suites, CONTAINER_PUBLICATION, publication_hash, exit_code, scheduled=scheduled)
            payload["runner.log"] = b"fixture native runner diagnostics\n"
            for name, data in payload.items():
                target = self.run / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            self.attempt = {
                "schema_version": 1, "run_id": FIXTURE_RUN_ID, "host": host, "library_version": self.version,
                "publication_sha256": publication_hash, "suites": list(suites), "exit_code": exit_code,
                "status": ("passed", "failed", "error")[exit_code], "qualification": False,
                "files": {name: file_facts(data) for name, data in payload.items()},
            }
            if elapsed_ms is not None:
                self.attempt.update(schema_version=2, elapsed_ms=elapsed_ms)
            attempt_hash = self.write_attempt()
        if exit_code and not (snapshot and exit_code == 1):
            return
        if suites:
            from test_report import write_container_report

            html = self.producer / "test-results.html"
            write_container_report(html, run=self.run, report=json.loads(payload["results.json"]),
                                   attempt=self.attempt, engine=engine, serial=serial)
            html.chmod(0o644)
        self.receipt = {
            "schema_version": 2, "host": host, "publication_sha256": publication_hash,
            "suites": list(suites), "attempt_sha256": attempt_hash, "qualification": False,
        }
        self.write_archive(self.product)
        self.write_raw()

    def write_attempt(self):
        data = report_bytes(self.attempt)
        (self.run / "attempt.json").write_bytes(data)
        return file_facts(data)["sha256"]

    def write_raw(self):
        (self.producer / "build/container-build.json").write_bytes(report_bytes(self.receipt))
        self.raw.unlink(missing_ok=True)
        self.write_archive(self.raw, raw=True)

    def persistent(self):
        return {name: self.tree(self.root / name) for name in self.preserved_paths} | {
            "outside": self.tree(self.outside)}

    def workspace(self):
        state = self.persistent()
        for name in ("dist", "build/releases"):
            entries = self.tree(self.root / name)
            entries.pop(".")  # Lock/staging creation can update parent timestamps.
            # A cross-directory rename can alter directory timestamps, not their identity or modes.
            state[name] = {path: (kind, metadata[:3] if kind == "directory" else metadata, data)
                           for path, (kind, metadata, data) in entries.items()}
        state["build"] = sorted(path.name for path in (self.root / "build").iterdir())
        state["dist_inode"] = (self.root / "dist").stat().st_ino
        return state

    def install(self, *, expected_host="linux-x86_64", suites=(), verifier=None, engine="docker",
                serial=False):
        import docker_distribution
        import test as public_test

        if verifier is None:
            def verifier(_, *, selection_root, workers):
                self.fail("malformed delivery reached host product verification")
        docker_distribution.check_docker_paths(self.root)
        with patch.object(docker_distribution, "check_versions", return_value=self.version), \
                patch.object(public_test, "ROOT", self.root), \
                patch.object(public_test, "publication_products", side_effect=verifier), \
                build_clean.build_lock(self.root, engine):
            return docker_distribution.install_docker_delivery(
                self.root, self.output, expected_host=expected_host, suites=suites, engine=engine,
                serial=serial)

    def assert_refused(self, **options):
        before = self.workspace()
        downloads = self.tree(self.output)
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            self.install(**options)
        self.assertEqual(before, self.workspace())
        self.assertEqual(downloads, self.tree(self.output))
        self.assert_own_lock_released()

    def assert_staged(self, publication, *, selection_root, workers):
        self.assertTrue((self.root / self.lock).is_file())
        self.assertEqual(selection_root / "dist/publication.json", publication)
        self.assertTrue(selection_root.is_relative_to(self.root / "build"))
        self.assertEqual(b"previous selection\n", (self.root / "dist/publication.json").read_bytes())
        self.assertFalse((self.root / self.generation).exists())
        self.assertEqual((self.producer / "dist/publication.json").read_bytes(), publication.read_bytes())
        self.assertEqual(publication.read_bytes(), (selection_root / self.generation / "publication.json").read_bytes())
        self.assertEqual(b"executable product", (selection_root / "dist" / RUST_C_CONTROL).read_bytes())
        self.assertTrue((self.root / "dist/.metadata/keep").exists())
        receipt = selection_root / self.generation / "rust/build.json"
        return {}, {"rust": json.loads(receipt.read_bytes())}

    def assert_installed(self, preserved, downloads, *, runs=()):
        def contents(root):
            return {name: (kind, metadata[0], data) for name, (kind, metadata, data) in self.tree(root).items()
                    if name != "."}

        expected = contents(self.producer / "dist")
        product = self.root / "dist" / self.product.name
        actual = contents(self.root / "dist")
        if runs:
            reports = self.root / "dist/tests"
            self.assertEqual(set(runs), {path.name for path in reports.iterdir()})
            actual = {name: item for name, item in actual.items() if Path(name).parts[0] != "tests"}
        self.assertEqual(self.product.read_bytes(), actual.pop(product.name)[2])
        self.assertEqual(expected, actual)
        self.assertEqual(CHECKOUT_LICENSE.read_bytes(), actual["LICENSE"][2])
        self.assertEqual((self.producer / "dist/publication.json").read_bytes(), actual["publication.json"][2])
        self.assertEqual(contents(self.producer / self.generation), contents(self.root / self.generation))
        self.assertEqual({"retired", "selected"}, {path.name for path in (self.root / "build/releases").iterdir()})
        self.assertEqual({"releases", "logs"}, {path.name for path in (self.root / "build").iterdir()})
        self.assertEqual(preserved, self.persistent())
        self.assertEqual(downloads, self.tree(self.output))
        self.assertEqual(self.dist_inode, (self.root / "dist").stat().st_ino)
        self.assert_own_lock_released()

    def assert_installed_report(self, target, payload, *, engine="docker", suites, serial=False):
        files = read_delivery_files(target)
        html = files.pop("test-results.html").decode()
        self.assertEqual(payload, files)
        command = f"python3 tools/build.py --{engine}" + (" --serial" if serial else "")
        command += "".join(f" --suite {selector}" for selector in suites)
        self.assertIn(command, html)
        self.assertIn(self.attempt["publication_sha256"], html)
        return html

    def test_shared_install_preserves_downloads_and_accepts_requested_test_receipt(self):
        suites = ("all",)
        self.make_delivery(suites=suites, scheduled=True, elapsed_ms=1300.5)
        prior = "20261128T010203Z-111111111111"
        self.file(f"dist/tests/{prior}/runner.log", b"older diagnostic history\n")
        old_report = self.tree(self.root / "dist/tests" / prior)
        preserved, downloads = self.persistent(), self.tree(self.output)
        self.assertEqual(0, self.install(suites=suites, verifier=self.assert_staged))
        self.assert_installed(preserved, downloads, runs=(prior, FIXTURE_RUN_ID))
        self.assertEqual(old_report, self.tree(self.root / "dist/tests" / prior))
        html = self.assert_installed_report(self.root / "dist/tests" / FIXTURE_RUN_ID, read_delivery_files(self.run),
                                            suites=suites)
        self.assertEqual((self.producer / "test-results.html").read_bytes(), html.encode())

    def test_authenticates_and_preserves_staged_report_instead_of_rereading_transport(self):
        import container_test_reports

        suites = ("all",)
        self.make_delivery(suites=suites, exit_code=1)
        smoke_name = "generated-smoke/results.json"
        smoke_path = self.run / smoke_name
        smoke = json.loads(smoke_path.read_bytes())
        failed = next(row for row in smoke["outcomes"] if row["passed"] is False)
        failed["check"] = "exact"
        smoke["presentation"] = {
            "schema_version": 1,
            "ordinary_groups": {failed["check"]: {"title": "Exact decode", "descriptions": {
                failed["operation"]: "Compare scanner output with independent fixture truth."}}},
            "named_cases": [],
            "ordinary_details": [{"ordinal": smoke["outcomes"].index(failed) + 1, "status": "failed",
                                  "mismatch": {"assertion": "Payload bytes", "expected": "fixture",
                                               "observed": "different"}}],
            "named_details": [],
        }
        data = report_bytes(smoke)
        smoke_path.write_bytes(data)
        self.attempt["files"][smoke_name] = file_facts(data)
        self.write_attempt()
        payload = read_delivery_files(self.run)
        validate = container_test_reports.validate_native_report

        def authenticate(run, **scope):
            self.assertTrue(run.is_relative_to(self.root / "build"))
            (self.run / "results.json").write_bytes(b"transport changed after copy\n")
            (self.run / "generated-smoke/results.json").write_bytes(b"transport smoke changed after copy\n")
            return validate(run, **scope)

        with patch.object(container_test_reports, "validate_native_report", side_effect=authenticate) as verifier:
            self.assertEqual(1, self.install(suites=suites))
        verifier.assert_called_once()
        html = self.assert_installed_report(self.root / "dist/tests" / FIXTURE_RUN_ID, payload, suites=suites)
        self.assertIn("fixture smoke control mismatch", html)
        self.assertIn("Payload bytes", html)
        self.assertIn("<code>fixture</code>", html)
        self.assertIn("<code>different</code>", html)
        self.assert_own_lock_released()

    def test_quality_failure_offers_narrower_fresh_build_in_original_mode(self):
        suites = QUALITY_SELECTORS
        self.make_delivery(suites=suites, exit_code=1)
        self.assertEqual(1, self.install(suites=suites, engine="podman", serial=True))
        target = self.root / "dist/tests" / FIXTURE_RUN_ID
        html = self.assert_installed_report(target, read_delivery_files(self.run), suites=suites,
                                            engine="podman", serial=True)
        self.assertIn("Fresh build + this family", html)
        self.assertIn("python3 tools/build.py --podman --serial --suite quality-itf-allEnabled", html)

    def test_refuses_bad_attempt_metadata_unsafe_inventory_and_unauthentic_native_report(self):
        for damage in ("run id", "extra run", "attempt suite", "native suite", "native publication", "native verdict",
                       "version", "producer", "digest", "size", "extra", "guest html", "missing", "symlink",
                       "ancestor symlink", "case alias", "special", "mixed", "unrequested"):
            with self.subTest(damage=damage):
                base = self.outer
                self.make_workspace(base / damage)
                try:
                    suites = ("all",)
                    self.make_delivery(suites=suites, exit_code=1)
                    results = self.run / "results.json"
                    if damage == "run id":
                        self.attempt["run_id"] = "not-a-run-id"
                        self.write_attempt()
                        self.run.rename(self.run.with_name("not-a-run-id"))
                    elif damage == "extra run":
                        (self.run.parent / "20261128T010203Z-111111111111").mkdir()
                    elif damage == "attempt suite":
                        self.attempt["suites"] = ["unit"]
                    elif damage in ("native suite", "native publication", "native verdict"):
                        native = json.loads(results.read_bytes())
                        if damage == "native suite":
                            native["suite"] = "unit"
                        elif damage == "native publication":
                            native["publication_sha256"] = "0" * 64
                        else:
                            native["passed"] = True
                        data = report_bytes(native)
                        results.write_bytes(data)
                        self.attempt["files"]["results.json"] = file_facts(data)
                    elif damage == "version":
                        self.attempt["library_version"] = "7.4.12"
                    elif damage == "producer":
                        self.attempt["host"] = "linux-arm64"
                    elif damage == "digest":
                        self.attempt["files"]["runner.log"]["sha256"] = "0" * 64
                    elif damage == "size":
                        self.attempt["files"]["runner.log"]["size"] += 1
                    elif damage == "extra":
                        (self.run / "controls.gray").write_bytes(b"extra input")
                    elif damage == "guest html":
                        html = b"<p>Guest-supplied verdict</p>\n"
                        (self.run / "test-results.html").write_bytes(html)
                        self.attempt["files"]["test-results.html"] = file_facts(html)
                    elif damage == "missing":
                        results.unlink()
                    elif damage == "symlink":
                        results.rename(self.outer / "foreign-report")
                        results.symlink_to(self.outer / "foreign-report")
                    elif damage == "ancestor symlink":
                        subtree = self.run / "generated-smoke"
                        subtree.rename(self.outer / "foreign-smoke")
                        subtree.symlink_to(self.outer / "foreign-smoke", target_is_directory=True)
                    elif damage == "case alias":
                        # Case-insensitive filesystems may resolve this to the existing sibling;
                        # the exact inventory must still reject the non-canonical spelling.
                        alternate = self.run / "RESULTS.JSON"
                        results.rename(self.run / "temporary")
                        (self.run / "temporary").rename(alternate)
                    elif damage == "special":
                        os.mkfifo(self.run / "pipe")
                    elif damage == "mixed":
                        self.write_archive(self.product)
                        self.write_archive(self.raw, raw=True)
                    elif damage == "unrequested":
                        suites = ()
                    if damage != "run id":
                        self.write_attempt()
                    self.assert_refused(suites=suites)
                finally:
                    self.outer = base

    def test_refuses_missing_extra_or_invalid_container_attempt_clocks(self):
        suites = ("unit",)
        self.make_delivery(suites=suites, exit_code=2)
        legacy = self.attempt.copy()
        for schema, fields in ((2, {}), (1, {"elapsed_ms": 1}),
                               *((2, {"elapsed_ms": value}) for value in (True, -1, "1", float("inf"), float("nan")))):
            with self.subTest(schema=schema, fields=fields):
                self.attempt = {**legacy, "schema_version": schema, **fields}
                self.write_attempt()
                self.assert_refused(suites=suites)

    def test_refuses_invalid_optional_native_durations(self):
        suites = ("all",)
        self.make_delivery(suites=suites, scheduled=True, exit_code=1)
        native_name = "results.json"
        malformed = [
            (native_name, ("timing",), {"elapsed_ms": 7, "steps": [{"name": "Preflight", "elapsed_ms": True}]},
             "timing"),
            (native_name, ("commands", 0, "detail", "enumeration", "elapsed_ms"), -1, "elapsed_ms"),
            (native_name, ("commands", 1, "detail", "discovery"), {"elapsed_ms": False}, "elapsed_ms"),
            (native_name, ("commands", 1, "detail", "children", 0, "elapsed_ms"), None, "elapsed_ms"),
            (native_name, ("commands", 1, "detail", "children", 0, "cases", 0, "elapsed_ms"), "1", "elapsed_ms"),
            ("generated-smoke/results.json", ("cpp_witnesses",), [{"passed": True, "elapsed_ms": False}],
             "elapsed_ms"),
        ]
        for name, path, value, reason in malformed:
            with self.subTest(path=path):
                result = self.run / name
                original = result.read_bytes()
                native = json.loads(original)
                row = native
                for key in path[:-1]:
                    row = row[key]
                row[path[-1]] = value
                data = report_bytes(native)
                result.write_bytes(data)
                self.attempt["files"][name] = file_facts(data)
                self.write_attempt()
                with self.assertRaisesRegex(ValueError, reason):
                    self.install(suites=suites)
                self.assertFalse((self.root / "dist/tests").exists())
                result.write_bytes(original)
                self.attempt["files"][name] = file_facts(original)

    def test_passing_downloads_bind_attempt_and_require_matching_passing_evidence(self):
        base = self.outer
        for damage in ("attempt hash", "publication hash", "no result", "no smoke", "false success", "quality journal"):
            with self.subTest(damage=damage):
                self.make_workspace(base / damage)
                suites = QUALITY_SELECTORS if damage == "quality journal" else ("all",)
                self.make_delivery(suites=suites)
                if damage == "attempt hash":
                    self.receipt["attempt_sha256"] = "0" * 64
                elif damage == "publication hash":
                    self.receipt["publication_sha256"] = "0" * 64
                elif damage in ("no result", "no smoke"):
                    name = "results.json" if damage == "no result" else "generated-smoke/results.json"
                    del self.attempt["files"][name]
                    (self.run / name).unlink()
                    self.receipt["attempt_sha256"] = self.write_attempt()
                else:
                    name = "results.json"
                    result = json.loads((self.run / name).read_bytes())
                    if damage == "false success":
                        result["commands"][1]["returncode"] = 1
                    else:
                        result["special"]["outcomes_sha256"] = "0" * 64
                    data = report_bytes(result)
                    (self.run / name).write_bytes(data)
                    self.attempt["files"][name] = file_facts(data)
                    self.receipt["attempt_sha256"] = self.write_attempt()
                self.write_raw()
                self.assert_refused(suites=suites)

    def test_rejects_incomplete_or_forged_current_phase_and_smoke_evidence(self):
        base = self.outer
        for damage in ("missing shard", "duplicate shard", "duplicate member", "forged success", "journal hash"):
            with self.subTest(damage=damage):
                self.make_workspace(base / damage)
                suites = ("all",)
                self.make_delivery(suites=suites, scheduled=True)
                if damage == "journal hash":
                    name = "generated-smoke/outcomes.jsonl"
                    data = (self.run / name).read_bytes().replace(b"itf-smoke-fixture", b"changed-fixture")
                else:
                    name = "results.json"
                    result = json.loads((self.run / name).read_bytes())
                    detail = result["commands"][1]["detail"]
                    if damage == "missing shard":
                        detail["children"].clear()
                    elif damage == "duplicate shard":
                        detail["children"].extend(detail["children"])
                    elif damage == "duplicate member":
                        detail["planned"].append({**detail["planned"][0], "key": "duplicate"})
                    else:
                        detail["children"][0]["cases"][0]["status"] = "failed"
                    data = report_bytes(result)
                (self.run / name).write_bytes(data)
                self.attempt["files"][name] = file_facts(data)
                self.receipt["attempt_sha256"] = self.write_attempt()
                self.write_raw()
                self.assert_refused(suites=suites)

    def test_refuses_non_directory_history_root_and_run_id_collisions(self):
        suites = ("unit",)
        self.make_delivery(suites=suites, exit_code=1)
        tests = self.root / "dist/tests"
        foreign = self.outer / "foreign-history"
        foreign.mkdir()
        (foreign / "keep").write_bytes(b"user evidence")
        tests.symlink_to(foreign, target_is_directory=True)
        self.assert_refused(suites=suites)
        self.assertEqual(b"user evidence", (foreign / "keep").read_bytes())
        tests.unlink()
        self.file(f"dist/tests/{FIXTURE_RUN_ID}/runner.log", b"previous attempt")
        self.assert_refused(suites=suites)

    def test_precommit_failure_rolls_back_new_report_and_products_in_one_transaction(self):
        suites = ("unit",)
        self.make_delivery(suites=suites)
        commit = self.root / "dist/publication.json"
        selected = self.root / "dist/tests" / FIXTURE_RUN_ID
        rename = Path.rename
        reached = []

        def fail_commit(path, destination):
            if destination == commit and "raw" in path.parts:
                reached.append(path)
                self.assertTrue((self.root / self.lock).is_file())
                self.assert_installed_report(selected, read_delivery_files(self.run), suites=suites)
                raise OSError("injected publication commit failure")
            return rename(path, destination)

        with patch.object(Path, "rename", fail_commit):
            self.assert_refused(suites=suites, verifier=self.assert_staged)
        self.assertEqual(1, len(reached))
        self.assertFalse(selected.parent.exists())

    def test_failed_suite_html_write_failure_reports_evidence_path_and_keeps_verdict(self):
        suites = ("unit",)
        self.make_delivery(suites=suites, exit_code=1)
        stdout, stderr = StringIO(), StringIO()
        with (patch("test_report.write_report", side_effect=OSError("report disk full")),
              redirect_stdout(stdout), redirect_stderr(stderr)):
            self.assertEqual(1, self.install(suites=suites))
        target = self.root / "dist/tests" / FIXTURE_RUN_ID
        self.assertEqual(read_delivery_files(self.run), read_delivery_files(target))
        self.assertIn("HTML report unavailable: OSError: report disk full", stderr.getvalue())
        self.assertNotIn(str(target / "test-results.html"), stdout.getvalue())
        self.assertIn(f"(exit 1) | Evidence: {target}", stdout.getvalue().splitlines()[-1])
        self.assertEqual(b"previous selection\n", (self.root / "dist/publication.json").read_bytes())
        self.assert_own_lock_released()

    def test_refuses_missing_or_changed_archived_html_for_passing_suite(self):
        suites = ("unit",)
        self.make_delivery(suites=suites)
        for replacement in (None, b"<p>Changed verdict</p>\n"):
            def damage(member):
                return replacement if member.name == "test-results.html" else member

            with self.subTest(replacement=replacement):
                self.product.unlink()
                self.write_archive(self.product, transform=damage)
                self.assert_refused(suites=suites)

    def test_build_only_after_failed_tests_preserves_diagnostic_history(self):
        suites = ("unit",)
        self.make_delivery(suites=suites, exit_code=1)
        self.assertEqual(1, self.install(suites=suites))
        selected = self.root / "dist/tests" / FIXTURE_RUN_ID
        prior = self.tree(selected)
        shutil.rmtree(self.output)
        shutil.rmtree(self.producer)
        self.make_delivery()
        preserved, downloads = self.persistent(), self.tree(self.output)
        self.assertEqual(0, self.install(verifier=self.assert_staged))
        self.assert_installed(preserved, downloads, runs=(FIXTURE_RUN_ID,))
        self.assertEqual(prior, self.tree(selected))

    def test_refuses_malformed_truncated_and_mixed_version_pairs(self):
        self.make_delivery()
        original_raw, original_product = self.raw.read_bytes(), self.product.read_bytes()
        for path, contents in ((self.raw, b"not Zstandard"), (self.raw, original_raw[:-5]),
                               (self.product, original_product[:-5])):
            with self.subTest(path=path.name, size=len(contents)):
                original = path.read_bytes()
                path.write_bytes(contents)
                self.assert_refused()
                path.write_bytes(original)
        foreign = self.outer / "other-version"
        write_docker_selection(foreign, version="7.4.12")
        self.product.unlink()
        wrong_name = self.output / docker_archive_names("7.4.12")[0]
        self.write_archive(wrong_name, producer=foreign)
        self.assert_refused()
        wrong_name.rename(self.product)
        self.assert_refused()

    def test_refuses_extra_outputs_and_archive_symlink(self):
        self.make_delivery()
        extra = self.output / "SHA256SUMS"
        extra.write_bytes(b"unexpected sidecar")
        self.assert_refused()
        extra.unlink()
        target = self.outer / self.product.name
        self.product.rename(target)
        self.product.symlink_to(target)
        self.assert_refused()
        self.assertTrue(target.is_file())

    def test_refuses_product_archive_byte_mode_and_link_target_mismatches(self):
        self.make_delivery()
        for damage in ("file bytes", "file mode", "directory mode", "link target", "missing license",
                       "extra publication.json", "extra publication.yaml", "extra test-results.html"):
            def transform(member):
                if damage == "file bytes" and member.name == RUST_C_CONTROL:
                    return b"modified product bytes"
                if damage == "file mode" and member.name == RUST_C_CONTROL:
                    member.mode = 0o644
                if damage == "directory mode" and member.name == "rust":
                    member.mode ^= stat.S_IXGRP
                if damage == "link target" and member.name == self.link:
                    member.linkname = "./library.so"
                if damage == "missing license" and member.name == "LICENSE":
                    return None
                return member

            with self.subTest(damage=damage):
                self.product.unlink()
                extras = (tarfile.TarInfo(damage.removeprefix("extra ")),) if damage.startswith("extra ") else ()
                self.write_archive(self.product, transform=transform, extras=extras)
                self.assert_refused()

    def test_raw_rejects_unsafe_members_and_unselected_proof_files(self):
        self.make_delivery()
        for damage in ("escape", "dangling", "hardlink", "special", "privilege bits", "absolute",
                       "traversal", "duplicate", "case alias", "nested under link", "extra proof"):
            def transform(member):
                if member.name == "dist/" + self.link:
                    if damage == "escape":
                        member.linkname = "../../../README.md"  # Exists, but outside the GUI bundle.
                    if damage == "dangling":
                        member.linkname = "missing.so"
                    if damage == "hardlink":
                        member.type, member.linkname = tarfile.LNKTYPE, "dist/README.md"
                if member.name == "dist/" + RUST_C_CONTROL and damage == "privilege bits":
                    member.mode |= stat.S_ISUID
                return member

            extras = {
                "special": "dist/pipe", "absolute": self.outside.as_posix(),
                "traversal": "../user-file", "duplicate": "dist/README.md", "case alias": "dist/readme.md",
                "nested under link": "dist/" + self.link + "/member",
                "extra proof": self.generation.as_posix() + "/rust/extra.json",
            }
            extra = []
            if damage in extras:
                member = tarfile.TarInfo(extras[damage])
                if damage == "special":
                    member.type = tarfile.FIFOTYPE
                extra.append(member)
            with self.subTest(damage=damage):
                self.raw.unlink()
                self.write_archive(self.raw, raw=True, transform=transform, extras=extra)
                self.assert_refused()

    def test_raw_binds_receipt_and_requires_both_wasm_proofs_publications_and_licenses(self):
        self.make_delivery()
        self.assert_refused(expected_host="linux-arm64")
        self.assert_refused(suites=("all",))
        for damage in ("missing proof", "changed publication", "changed hash", "qualification",
                       "missing generation license", "missing selected license"):
            def transform(member):
                if damage == "missing proof" and member.name == str(self.generation / "wasm-threads/build.json"):
                    return None
                if damage == "changed publication" and member.name == str(self.generation / "publication.json"):
                    return (self.producer / member.name).read_bytes() + b"\n"
                if member.name == "build/container-build.json":
                    receipt = dict(self.receipt)
                    if damage == "changed hash":
                        receipt["publication_sha256"] = "0" * 64
                    elif damage == "qualification":
                        receipt["qualification"] = True
                    return json.dumps(receipt).encode()
                if damage == "missing generation license" and member.name == str(self.generation / "LICENSE"):
                    return None
                if damage == "missing selected license" and member.name == "dist/LICENSE":
                    return None
                return member

            with self.subTest(damage=damage):
                self.raw.unlink()
                self.write_archive(self.raw, raw=True, transform=transform)
                self.assert_refused()

    def test_generation_collision_and_protected_dist_entries_preserve_old_selection(self):
        self.make_delivery()
        existing = self.file(self.generation / "foreign", b"independent release")
        self.assert_refused()
        shutil.rmtree(existing.parent)
        protected = self.file("dist/other/.git", b"protected checkout marker")
        self.assert_refused()
        protected.unlink()
        pipe = self.root / "dist/fifo"
        os.mkfifo(pipe)
        self.assert_refused()

    def test_symlinked_install_roots_do_not_follow_aliases(self):
        self.make_delivery()
        for relative in ("build/releases", "build", "dist"):
            with self.subTest(relative=relative):
                path = self.root / relative
                actual = self.outer / "moved-root"
                path.rename(actual)
                path.symlink_to(actual, target_is_directory=True)
                link_state, real_state = self.tree(path), self.tree(actual)
                try:
                    self.assert_refused()
                    self.assertEqual(link_state, self.tree(path))
                    self.assertEqual(real_state, self.tree(actual))
                finally:
                    path.unlink()
                    actual.rename(path)

    def test_host_verification_failure_preserves_existing_selection_before_placement(self):
        self.make_delivery()
        called = []

        def verify(publication, *, selection_root, workers):
            self.assert_staged(publication, selection_root=selection_root, workers=workers)
            called.append(publication)
            raise ValueError("fixture rejected host source/config")

        self.assert_refused(verifier=verify)
        self.assertEqual(1, len(called))

    def test_authenticated_rust_producer_mismatch_preserves_old_selection(self):
        self.make_delivery()
        called = []

        def verify(publication, *, selection_root, workers):
            proofs, authenticated = self.assert_staged(publication, selection_root=selection_root, workers=workers)
            called.append(publication)
            authenticated["rust"]["rust_build_info"]["producer"] = "aarch64-unknown-linux-gnu"
            return proofs, authenticated

        self.assert_refused(verifier=verify)
        self.assertEqual(1, len(called))

    def test_rename_failure_after_staged_verification_restores_previous_selection(self):
        self.make_delivery()
        move = Path.rename
        reached = []

        def fail_install(path, destination):
            if destination == self.root / "dist/java" and "raw" in path.parts:
                reached.append(path)
                raise OSError("injected failure installing a product")
            return move(path, destination)

        with patch.object(Path, "rename", fail_install):
            self.assert_refused(verifier=self.assert_staged)
        self.assertEqual(1, len(reached))

    def cli(self, *arguments, daemon="linux/amd64", failure="", google_maven_mirror=False):
        bin_dir = self.outer / "bin"
        bin_dir.mkdir(exist_ok=True)
        for engine in ("docker", "podman"):
            executable = bin_dir / engine
            executable.write_text(f'#!/bin/sh\nexec "$FIXTURE_PYTHON" -B "$FIXTURE_ENGINE" {engine} "$@"\n')
            executable.chmod(0o755)
        fake = self.outer / "engine_fixture.py"
        fake.write_text(
            "import csv, json, os, shutil, sys\n"
            "from pathlib import Path\n"
            "engine, *args = sys.argv[1:]\n"
            "failure = os.environ['FIXTURE_FAILURE']\n"
            "def deliver(dest):\n"
            "    assert dest.is_relative_to(Path.cwd() / 'build')\n"
            "    assert (Path.cwd() / 'dist/.rust-first-build.lock').is_file()\n"
            "    dest.mkdir(parents=True)\n"
            "    for path in Path(os.environ['FIXTURE_DOWNLOADS']).iterdir():\n"
            "        if path.is_dir():\n"
            "            shutil.copytree(path, dest / path.name)\n"
            "        else:\n"
            "            shutil.copy2(path, dest / path.name)\n"
            "with open(os.environ['FIXTURE_ARGV'], 'a') as stream:\n"
            "    stream.write(json.dumps({'engine': engine, 'argv': args, 'cwd': os.getcwd()}) + '\\n')\n"
            "if args[:1] == ['info']:\n"
            "    print(os.environ['FIXTURE_DAEMON'])\n"
            "elif engine == 'podman':\n"
            "    assert args[0] in ('build', 'run', 'commit', 'cp', 'rm', 'rmi')\n"
            "    stage = args[0] if args[0] != 'run' else ('offline' if '--network=none' in args else 'provision')\n"
            "    if stage == failure:\n"
            "        sys.exit('controlled Podman ' + stage + ' failure')\n"
            "    if stage == 'cp':\n"
            "        deliver(Path(args[-1]))\n"
            "elif args[:2] in (['buildx', 'create'], ['buildx', 'build'], ['buildx', 'rm']):\n"
            "    if args[1] == failure:\n"
            "        sys.exit('controlled Buildx ' + args[1] + ' failure')\n"
            "    if args[1] == 'build':\n"
            "        print('fixture Buildx plain progress', file=sys.stderr, flush=True)\n"
            "        fields = next(csv.reader([args[args.index('--output') + 1]], strict=True))\n"
            "        options = dict(field.split('=', 1) for field in fields)\n"
            "        assert options['type'] == 'local'\n"
            "        deliver(Path(options['dest']))\n"
            "else:\n"
            "    sys.exit('unexpected container engine command: ' + repr(args))\n")
        launcher = (
            "import json, runpy, sys\n"
            "from pathlib import Path\n"
            "tools, checkout, version, *args = sys.argv[1:]\n"
            "sys.path.insert(0, tools)\n"
            "import release_version, rust_build_proof, test\n"
            "import functional_workers; functional_workers.process_capacity = lambda: 3\n"
            "root = Path(checkout)\n"
            "rust_build_proof.ROOT = test.ROOT = root\n"
            "def check_versions(path):\n"
            "    assert path == root\n"
            "    return version\n"
            "def verify(publication, *, selection_root, workers):\n"
            "    assert workers == (1 if '--serial' in args else 3)\n"
            "    dist = root / 'dist'\n"
            "    generation = selection_root / 'build/releases/selected'\n"
            "    assert (dist / 'publication.json').read_bytes() == b'previous selection\\n'\n"
            "    assert (dist / '.metadata/keep').is_file()\n"
            "    assert (dist / '.rust-first-build.lock').is_file()\n"
            "    assert (selection_root / 'dist/rust/linux-x86_64/barry-c-static').read_bytes() == b'executable product'\n"
            "    assert (generation / 'publication.json').read_bytes() == publication.read_bytes()\n"
            "    assert not (dist / f'barry-distribution-{version}.tar.zst').exists()\n"
            "    print('fixture host verifier reached', flush=True)\n"
            "    return {}, {'rust': json.loads((generation / 'rust/build.json').read_bytes())}\n"
            "release_version.check_versions = check_versions\n"
            "test.publication_products = verify\n"
            "sys.argv = [str(Path(tools) / 'build.py'), *args]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        log = self.outer / "docker-argv.jsonl"
        log.unlink(missing_ok=True)
        environment = {
            "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
            "HOME": str(self.outer), "FIXTURE_PYTHON": sys.executable, "FIXTURE_ENGINE": str(fake),
            "FIXTURE_ARGV": str(log), "FIXTURE_DAEMON": daemon, "FIXTURE_FAILURE": failure,
            "FIXTURE_DOWNLOADS": str(self.output),
        }
        if google_maven_mirror:
            environment["BARRY_CI_GOOGLE_MAVEN_MIRROR"] = "1"
        result = subprocess.run(
            [sys.executable, "-B", "-c", launcher, str(TOOLS), str(self.root), self.version, *arguments],
            cwd=self.outer, env=environment, text=True, capture_output=True, check=False,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return result, calls

    def assert_buildx(self, calls, platform, *, suites=(), serial=False, snapshot=False,
                      google_maven_mirror=False):
        self.assertEqual({str(self.root)}, {call["cwd"] for call in calls})
        self.assertEqual({"docker"}, {call["engine"] for call in calls})
        commands = [call["argv"] for call in calls]
        self.assertEqual(["info", "--format", "{{.OSType}}/{{.Architecture}}"], commands[0])
        create, compile_, remove = commands[1:]
        self.assertEqual(["buildx", "create"], create[:2])
        self.assertEqual(["buildx", "build"], compile_[:2])
        builder = create[create.index("--name") + 1]
        self.assertEqual("docker-container", create[create.index("--driver") + 1])
        driver_options = [create[index + 1] for index, arg in enumerate(create) if arg == "--driver-opt"]
        self.assertEqual(["env.BUILDKIT_STEP_LOG_MAX_SIZE=67108864"] if suites else [], driver_options)
        self.assertNotIn("--use", create)
        self.assertEqual(builder, compile_[compile_.index("--builder") + 1])
        self.assertEqual(["buildx", "rm", builder], remove)
        self.assertEqual(f"linux/{platform}", compile_[compile_.index("--platform") + 1])
        self.assertEqual("delivery", compile_[compile_.index("--target") + 1])
        self.assertEqual(",".join(f"{stage}-{platform}" for stage in ("provision", "build")),
                         compile_[compile_.index("--no-cache-filter") + 1])
        self.assertIn("--progress=plain", compile_)
        key, separator, value = compile_[compile_.index("--build-arg") + 1].partition("=")
        self.assertEqual(("TEST_SUITES_JSON", "="), (key, separator))
        self.assertEqual(list(suites), json.loads(value))
        build_arguments = [compile_[index + 1] for index, arg in enumerate(compile_) if arg == "--build-arg"]
        self.assertEqual([f"TEST_SUITES_JSON={value}", *(("SERIAL_BUILD=1",) if serial else ()),
                          *(("CI_SNAPSHOT=1",) if snapshot else ()),
                          *(("BARRY_CI_GOOGLE_MAVEN_MIRROR=1",) if google_maven_mirror else ())],
                         build_arguments)
        self.assertEqual(".", compile_[-1])
        if platform == "arm64":
            self.assertEqual("--allow-insecure-entitlement security.insecure",
                             create[create.index("--buildkitd-flags") + 1])
            self.assertEqual("security.insecure", compile_[compile_.index("--allow") + 1])
        else:
            self.assertNotIn("--buildkitd-flags", create)
            self.assertNotIn("--allow", compile_)

    def assert_podman(self, calls, platform, *, suites=(), serial=False, snapshot=False):
        self.assertEqual({str(self.root)}, {call["cwd"] for call in calls})
        self.assertEqual({"podman"}, {call["engine"] for call in calls})
        info, base, provision, commit, offline, copy, rm, rmi = [call["argv"] for call in calls]
        self.assertEqual(["info", "--format", "{{.Host.OS}}/{{.Host.Arch}}"], info)
        self.assertEqual(["build", "run", "commit", "run", "cp", "rm", "rmi"],
                         [cmd[0] for cmd in (base, provision, commit, offline, copy, rm, rmi)])
        self.assertEqual(f"linux/{platform}", base[base.index("--platform") + 1])
        self.assertEqual(f"base-{platform}", base[base.index("--target") + 1])
        self.assertEqual(".dockerignore", base[base.index("--ignorefile") + 1])
        self.assertNotIn("--privileged", base)
        base_image = base[base.index("--tag") + 1]
        online_name = provision[provision.index("--name") + 1]
        offline_name = offline[offline.index("--name") + 1]
        self.assertIn(base_image, provision)
        self.assertEqual(["provision", "--suites-json"], provision[-3:-1])
        self.assertEqual(list(suites), json.loads(provision[-1]))
        self.assertEqual(online_name, commit[1])
        self.assertIn(commit[2], offline)
        self.assertNotIn("--network=none", provision)
        self.assertIn("--network=none", offline)
        self.assertNotIn("--serial", provision)
        for phase in (provision, offline):
            self.assertIn("tools/container_admin.py", phase)
            self.assertEqual(platform == "arm64", "--privileged" in phase)
            if platform == "arm64":
                self.assertEqual("0:0", phase[phase.index("--user") + 1])
        self.assertEqual(["build-and-export", "--suites-json", json.dumps(suites, separators=(",", ":")),
                          "--engine", "podman", *(("--serial",) if serial else ()),
                          *(("--snapshot",) if snapshot else ()), "--output", "/out/result"],
                         offline[offline.index("build-and-export"):])
        self.assertEqual(f"{offline_name}:/out/result", copy[1])
        self.assertEqual(["rm", "--force", "--ignore", offline_name, online_name], rm)
        self.assertEqual(["rmi", "--no-prune", "--ignore", commit[2], base_image], rmi)

    def assert_cli_install(self, daemon, host, platform, *arguments, engine="docker", suites=()):
        serial = "--serial" in arguments
        self.make_delivery(host=host, suites=suites, engine=engine, serial=serial)
        preserved, downloads = self.persistent(), self.tree(self.output)
        result, calls = self.cli(f"--{engine}", *arguments, daemon=daemon)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("fixture host verifier reached", result.stdout)
        self.assertIn(str(self.root / "dist" / self.product.name), result.stdout)
        self.assertIn(str(self.root / self.generation), result.stdout)
        self.assertNotIn(self.raw.name, result.stdout)
        if not suites:
            self.assertNotIn("Tests:", result.stdout)
        if engine == "docker":
            self.assertIn("fixture Buildx plain progress", result.stdout)
            self.assertNotIn("fixture Buildx plain progress", result.stderr)
        (self.assert_buildx if engine == "docker" else self.assert_podman)(
            calls, platform, suites=suites, serial=serial)
        self.assert_installed(preserved, downloads, runs=(FIXTURE_RUN_ID,) if suites else ())
        if suites:
            target = self.root / "dist/tests" / FIXTURE_RUN_ID
            html = self.assert_installed_report(target, read_delivery_files(self.run), suites=suites,
                                                engine=engine, serial=serial)
            self.assertEqual(f"Tests: PASSED (exit 0) | HTML: {target / 'test-results.html'}",
                             result.stdout.splitlines()[-1])
            self.assertIn("Not recorded", html)  # Legacy attempt with no total clock.

    def test_public_cli_normalizes_x86_64_daemon_to_amd64(self):
        self.assert_cli_install("linux/x86_64", "linux-x86_64", "amd64")

    def test_public_cli_selects_arm64_with_only_its_required_entitlement(self):
        self.assert_cli_install("linux/aarch64", "linux-arm64", "arm64", "--target", "all", "--serial")

    def test_public_cli_installs_native_amd64_podman_delivery(self):
        self.assert_cli_install("linux/amd64", "linux-x86_64", "amd64", engine="podman")

    def test_public_cli_installs_native_arm64_podman_delivery(self):
        self.assert_cli_install("linux/arm64", "linux-arm64", "arm64", "--target", "all", "--serial", engine="podman")

    def test_both_public_cli_engines_deliver_exact_functional_and_quality_selectors(self):
        base = self.outer
        repeated_quality = (QUALITY_SELECTORS[1], *QUALITY_SELECTORS)
        for engine in ("docker", "podman"):
            for suites in (("unit",), ("all",), repeated_quality, ("developer",)):
                with self.subTest(engine=engine, suites=suites):
                    self.make_workspace(base / f"{engine}-{suites[0]}")
                    arguments = [argument for suite in suites for argument in ("--suite", suite)]
                    if suites == repeated_quality:
                        if engine == "podman":
                            arguments = ["--suite", *suites]
                        arguments.insert(0, "--serial")
                    self.assert_cli_install("linux/amd64", "linux-x86_64", "amd64", *arguments,
                                            engine=engine, suites=suites)

    def test_both_public_cli_engines_return_runner_verdict_and_keep_previous_products(self):
        base = self.outer
        for engine in ("docker", "podman"):
            for status in (1, 2):
                with self.subTest(engine=engine, status=status):
                    self.make_workspace(base / f"{engine}-{status}")
                    suites = ("unit",)
                    self.make_delivery(suites=suites, exit_code=status, elapsed_ms=2500)
                    old_id = "20261128T010203Z-111111111111"
                    self.file(f"dist/tests/{old_id}/runner.log", b"older diagnostic history\n")
                    before = self.workspace()
                    downloads = self.tree(self.output)
                    result, calls = self.cli(f"--{engine}", "--suite", "unit")
                    self.assertEqual(status, result.returncode, result.stdout + result.stderr)
                    self.assertNotIn("fixture host verifier reached", result.stdout)
                    self.assertIn(f"dist/tests/{FIXTURE_RUN_ID}", result.stdout)
                    (self.assert_buildx if engine == "docker" else self.assert_podman)(calls, "amd64", suites=suites)
                    installed = self.root / "dist/tests" / FIXTURE_RUN_ID
                    html = self.assert_installed_report(installed, read_delivery_files(self.run),
                                                        suites=suites, engine=engine)
                    verdict = "FAILED" if status == 1 else "ERROR / INCOMPLETE"
                    self.assertEqual(f"Tests: {verdict} (exit {status}) | HTML: {installed / 'test-results.html'}",
                                     result.stdout.splitlines()[-1])
                    self.assertIn("2.50 s", html)
                    if status == 2:
                        self.assertIn("No native test results were produced", html)
                        self.assertIn("fixture native runner diagnostics", html)
                    after = self.workspace()
                    after["dist"] = {name: value for name, value in after["dist"].items()
                                     if not Path(name).is_relative_to(Path("tests") / FIXTURE_RUN_ID)}
                    self.assertEqual(before, after)
                    self.assertEqual(downloads, self.tree(self.output))
                    self.assert_own_lock_released()

    def test_snapshot_cli_retains_verdict_and_delivers_only_this_run_without_installing(self):
        base = self.outer
        suites = ("unit",)
        for engine, status in (("docker", 0), ("docker", 1), ("docker", 2), ("podman", 1)):
            with self.subTest(engine=engine, status=status):
                self.make_workspace(base / f"snapshot-{engine}-{status}")
                snapshot = self.outer / "snapshot"
                self.make_delivery(suites=suites, exit_code=status, engine=engine, snapshot=True)
                before = self.workspace()
                # GitHub passes the full source SHA; local source-only builds may omit it.
                commit = "abcdef0123456789abcdef0123456789abcdef01"
                revision_args = ("--snapshot-commit", commit) if engine == "docker" else ()
                google_maven_mirror = engine == "docker" and status == 0
                result, calls = self.cli(f"--{engine}", "--suite", "unit", "--snapshot-output",
                                         str(snapshot), *revision_args, google_maven_mirror=google_maven_mirror)
                self.assertEqual(status, result.returncode, result.stdout + result.stderr)
                if engine == "docker":
                    self.assert_buildx(calls, "amd64", suites=suites, snapshot=True,
                                       google_maven_mirror=google_maven_mirror)
                else:
                    self.assert_podman(calls, "amd64", suites=suites, snapshot=True)
                run = snapshot / "tests" / FIXTURE_RUN_ID
                html = self.assert_installed_report(run, read_delivery_files(self.run), suites=suites, engine=engine)
                status_title = ("PASSED", "FAILED", "ERROR")[status]
                self.assertIn(f"<title>Barry tests · {status_title}</title>", html)
                expected = {"tests"}
                if status < 2:
                    suffix = "-testsFailed" if status else ""
                    revision = "-abcdef0" if revision_args else ""
                    name = f"barry-distribution-{self.version}-202611290102{revision}{suffix}.tar.zst"
                    expected.add(name)
                    self.assertEqual(self.product.read_bytes(), (snapshot / name).read_bytes())
                    self.assertIn("fixture host verifier reached", result.stdout)
                else:
                    self.assertNotIn("fixture host verifier reached", result.stdout)
                self.assertEqual(expected, {path.name for path in snapshot.iterdir()})
                self.assertEqual(before, self.workspace())

    def test_snapshot_is_not_delivered_on_build_failure_or_unmatched_evidence(self):
        base = self.outer
        suites = ("unit",)
        for failure in ("build", "report", "proof", "occupied"):
            with self.subTest(failure=failure):
                self.make_workspace(base / f"snapshot-{failure}")
                snapshot = self.outer / "snapshot"
                self.make_delivery(suites=suites, exit_code=1, snapshot=True)
                if failure == "report":
                    (self.producer / "test-results.html").write_text("wrong verdict")
                    self.product.unlink()
                    self.write_archive(self.product)
                elif failure == "proof":
                    self.receipt["attempt_sha256"] = "0" * 64
                    self.write_raw()
                elif failure == "occupied":
                    snapshot.mkdir()
                    (snapshot / "keep").write_text("previous output")
                before = self.workspace()
                result, calls = self.cli("--docker", "--suite", "unit", "--snapshot-output", str(snapshot),
                                         failure="build" if failure == "build" else "")
                self.assertNotEqual(0, result.returncode, result.stdout)
                self.assertNotIn("Snapshot archive:", result.stdout)
                if failure == "occupied":
                    self.assertEqual([], calls)
                    self.assertEqual("previous output", (snapshot / "keep").read_text())
                else:
                    self.assertFalse(snapshot.exists())
                self.assertEqual(before, self.workspace())

    def test_failed_snapshot_transport_cannot_be_installed_as_a_release(self):
        suites = ("unit",)
        self.make_delivery(suites=suites, exit_code=1, snapshot=True)
        before = self.workspace()
        with self.assertRaisesRegex(ValueError, "archives do not match the test attempt verdict"):
            self.install(suites=suites)
        self.assertEqual(before, self.workspace())

    def test_public_cli_rejects_incompatible_arguments_before_engine_or_output_changes(self):
        before = self.workspace()
        for engine in ("--docker", "--podman"):
            for arguments in (("--target", "rust"), ("--target", "clean-all"), ("--native-targets", "ios"),
                              ("--no-publish",), ("--dry-run",), ("--rust-host-only",),
                              ("--suite", "all", "quality"), ("--suite", "quality-itf", "quality-qrcode-allEnabled"),
                              ("--suite", "unknown"), ("--suite", "unit", "--target", "rust")):
                with self.subTest(engine=engine, arguments=arguments):
                    result, calls = self.cli(engine, *arguments)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("usage:", result.stderr)
                    self.assertEqual([], calls)
                    self.assertEqual(before, self.workspace())
        result, calls = self.cli("--docker", "--podman")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("not allowed with argument", result.stderr)
        self.assertEqual([], calls)
        self.assertEqual(before, self.workspace())
        result, calls = self.cli("--suite", "unit")
        self.assertEqual(2, result.returncode)
        self.assertIn("usage:", result.stderr)
        self.assertEqual([], calls)
        self.assertEqual(before, self.workspace())

    def test_snapshot_commit_requires_full_sha_and_snapshot_output(self):
        snapshot = self.outer / "snapshot"
        for args, message in (
                (("--snapshot-commit", "a" * 40), "--snapshot-commit requires --snapshot-output"),
                (("--snapshot-output", str(snapshot), "--snapshot-commit", "../foreign"),
                 "--snapshot-commit requires a full lowercase Git SHA-1")):
            with self.subTest(args=args):
                result, calls = self.cli("--docker", "--suite", "unit", *args)
                self.assertEqual(2, result.returncode)
                self.assertIn(message, result.stderr)
                self.assertEqual([], calls)
                self.assertFalse(snapshot.exists())

    def test_public_cli_rejects_unsupported_worker_without_creating_resources(self):
        before = self.workspace()
        for engine in ("--docker", "--podman"):
            for daemon in ("windows/amd64", "linux/riscv64"):
                with self.subTest(engine=engine, daemon=daemon):
                    result, calls = self.cli(engine, daemon=daemon)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("requires a native Linux amd64 or arm64", result.stderr)
                    self.assertEqual(["info"], [call["argv"][0] for call in calls])
                    self.assertEqual(before, self.workspace())
                    self.assert_own_lock_released()

    def test_public_cli_preserves_existing_selection_on_lock_or_buildx_failure(self):
        lock = self.file(self.lock, b"other invocation\n")
        before = self.workspace()
        result, calls = self.cli("--docker")
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(any(call["argv"][:2] == ["buildx", "create"] for call in calls))
        self.assertEqual(before, self.workspace())
        lock.unlink()

        before = self.workspace()
        builders = set()
        for failure in ("create", "build"):
            with self.subTest(failure=failure):
                result, calls = self.cli("--docker", failure=failure)
                self.assertNotEqual(0, result.returncode)
                stream = result.stdout if failure == "build" else result.stderr
                self.assertIn(f"controlled Buildx {failure} failure", stream)
                self.assertNotIn("fixture host verifier reached", result.stdout)
                create = next(call["argv"] for call in calls if call["argv"][:2] == ["buildx", "create"])
                builder = create[create.index("--name") + 1]
                self.assertNotIn(builder, builders)
                builders.add(builder)
                if failure == "build":
                    self.assert_buildx(calls, "amd64")
                else:
                    self.assertFalse(any(call["argv"][:2] in (["buildx", "build"], ["buildx", "rm"])
                                         for call in calls))
                self.assertEqual(before, self.workspace())
                self.assert_own_lock_released()

    def test_podman_failure_before_install_discards_only_invocation_resources(self):
        self.make_delivery()
        before = self.workspace()
        prefixes = {
            "build": ["info", "build"],
            "provision": ["info", "build", "run"],
            "commit": ["info", "build", "run", "commit"],
            "offline": ["info", "build", "run", "commit", "run"],
            "cp": ["info", "build", "run", "commit", "run", "cp"],
            "rm": ["info", "build", "run", "commit", "run", "cp"],
        }
        for failure, prefix in prefixes.items():
            with self.subTest(failure=failure):
                result, calls = self.cli("--podman", failure=failure)
                self.assertNotEqual(0, result.returncode)
                self.assertIn(f"controlled Podman {failure} failure", result.stderr)
                self.assertNotIn("fixture host verifier reached", result.stdout)
                self.assertEqual({"podman"}, {call["engine"] for call in calls})
                commands = [call["argv"] for call in calls]
                self.assertEqual([*prefix, "rm", "rmi"], [args[0] for args in commands])
                base = commands[1][commands[1].index("--tag") + 1]
                invocation = base.removeprefix("localhost/").removesuffix(":base")
                self.assertEqual([f"{invocation}-build", f"{invocation}-provision"], commands[-2][-2:])
                self.assertEqual([f"localhost/{invocation}:prepared", base], commands[-1][-2:])
                self.assertEqual(before, self.workspace())
                self.assert_own_lock_released()


class ContainerRuntimeStagingTests(unittest.TestCase):
    """Real confined ELF/link fixtures, with native dpkg extraction when available."""

    def setUp(self):
        import container_admin
        self.admin = container_admin
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.runtime = self.directory / 'runtime'
        self.runtime.mkdir()
        self.sentinel = self.directory / 'sentinel'
        self.sentinel.write_bytes(b'outside must remain unchanged')

    def elf(self, relative, machine=62):
        import struct
        path = self.runtime / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        data = bytearray(b'\x7fELF\x02\x01\x01' + b'\0' * 13)
        struct.pack_into('<H', data, 18, machine)
        path.write_bytes(data)
        return path

    def closure(self):
        loader = self.elf('usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2')
        self.elf('usr/lib/x86_64-linux-gnu/libc.so.6')
        (self.runtime / 'usr/lib64').mkdir()
        (self.runtime / 'usr/lib64/ld-linux-x86-64.so.2').symlink_to(
            '/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2')
        return loader

    def unchanged_outside(self):
        self.assertEqual(self.sentinel.read_bytes(), b'outside must remain unchanged')

    def test_absolute_runtime_links_become_confined_relative_links(self):
        loader = self.closure()
        self.admin._normalize_runtime(self.runtime)
        self.assertEqual(os.readlink(self.runtime / 'lib'), 'usr/lib')
        self.assertEqual(os.readlink(self.runtime / 'lib64'), 'usr/lib64')
        link = self.runtime / 'usr/lib64/ld-linux-x86-64.so.2'
        self.assertEqual(os.readlink(link), '../lib/x86_64-linux-gnu/ld-linux-x86-64.so.2')
        self.assertEqual((self.runtime / 'lib64/ld-linux-x86-64.so.2').resolve(), loader)
        self.unchanged_outside()

    def test_missing_runtime_loader_is_rejected(self):
        self.elf('usr/lib/x86_64-linux-gnu/libc.so.6')
        with self.assertRaisesRegex(ValueError, 'missing|dangling'):
            self.admin._normalize_runtime(self.runtime)
        self.unchanged_outside()

    def test_dangling_runtime_link_is_rejected(self):
        self.closure()
        (self.runtime / 'dangling').symlink_to('absent')
        with self.assertRaisesRegex(ValueError, 'missing|dangling'):
            self.admin._normalize_runtime(self.runtime)
        self.unchanged_outside()

    def test_escaping_runtime_link_is_rejected_without_touching_outside(self):
        self.closure()
        (self.runtime / 'escape').symlink_to('../sentinel')
        with self.assertRaisesRegex(ValueError, 'escaping'):
            self.admin._normalize_runtime(self.runtime)
        self.unchanged_outside()

    def test_absolute_runtime_link_never_falls_back_to_host_root(self):
        self.closure()
        link = self.runtime / 'host-absolute'
        link.symlink_to(self.sentinel)
        with self.assertRaisesRegex(ValueError, 'missing|dangling'):
            self.admin._normalize_runtime(self.runtime)
        self.assertEqual(os.readlink(link), str(self.sentinel))
        self.unchanged_outside()

    def test_runtime_link_cycle_is_rejected(self):
        self.closure()
        (self.runtime / 'one').symlink_to('two')
        (self.runtime / 'two').symlink_to('one')
        with self.assertRaisesRegex(ValueError, 'cyclic'):
            self.admin._normalize_runtime(self.runtime)
        self.unchanged_outside()

    def test_non_amd64_runtime_elf_is_rejected(self):
        self.closure()
        self.elf('usr/lib/x86_64-linux-gnu/foreign.so', 183)
        with self.assertRaisesRegex(ValueError, 'amd64 ELF64'):
            self.admin._normalize_runtime(self.runtime)
        self.unchanged_outside()

    def test_non_amd64_runtime_loader_is_rejected(self):
        self.closure()
        self.elf('usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2', 183)
        with self.assertRaisesRegex(ValueError, 'amd64 ELF64'):
            self.admin._normalize_runtime(self.runtime)
        self.unchanged_outside()

    def test_conflicting_runtime_outputs_preserve_existing_members(self):
        packages = self.directory / 'no-acquisition-needed'
        (self.runtime / 'keep').write_bytes(b'owned')
        alias = self.directory / 'alias'
        alias.symlink_to(self.runtime, target_is_directory=True)
        parent_alias = self.directory / 'parent-alias'
        parent_alias.symlink_to(self.directory, target_is_directory=True)
        for output in (self.runtime, alias, self.sentinel, parent_alias / 'new-runtime'):
            with self.subTest(output=output), self.assertRaises(ValueError):
                self.admin.prepare_runtime(packages, output)
        self.assertEqual((self.runtime / 'keep').read_bytes(), b'owned')
        self.assertFalse((self.directory / 'new-runtime').exists())
        self.unchanged_outside()

    def deb_packages(self):
        """Write real Debian ar/control/data archives without running package scripts."""
        import hashlib
        import io
        import tarfile
        packages = self.directory / 'packages'
        packages.mkdir()
        acquisition = packages / 'acquisition'
        (acquisition / 'common-licenses').mkdir(parents=True)
        (acquisition / 'common-licenses/MIT').write_text('fixture common license\n')
        (acquisition / 'signed-index-evidence.txt').write_text('isolated fixture, not acquired upstream\n')
        records = []

        def tar_bytes(files):
            output = io.BytesIO()
            with tarfile.open(fileobj=output, mode='w:gz') as archive:
                for name, content in files.items():
                    entry = tarfile.TarInfo(name)
                    if isinstance(content, tuple):
                        entry.type = tarfile.SYMTYPE
                        entry.linkname = content[0]
                        archive.addfile(entry)
                    else:
                        entry.mode = 0o644
                        entry.size = len(content)
                        archive.addfile(entry, io.BytesIO(content))
            return output.getvalue()

        def ar_bytes(members):
            output = bytearray(b'!<arch>\n')
            for name, content in members:
                header = (f'{name + "/":<16}{0:<12}{0:<6}{0:<6}{0o100644:<8o}'
                          f'{len(content):<10}`\n').encode('ascii')
                output.extend(header)
                output.extend(content)
                if len(content) % 2:
                    output.extend(b'\n')
            return bytes(output)

        elf = b'\x7fELF\x02\x01\x01' + b'\0' * 11 + b'\x3e\0'
        for package in self.admin.PACKAGES:
            version = '1.0-1'
            control = (f'Package: {package}\nVersion: {version}\nArchitecture: amd64\n'
                       'Maintainer: Fixture <fixture@example.invalid>\nDescription: runtime fixture\n').encode()
            files = {f'usr/share/doc/{package}/copyright': b'fixture copyright\n'}
            if package == 'libc6':
                files.update({
                    'usr/lib/x86_64-linux-gnu/libc.so.6': elf,
                    'usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2': elf,
                    'usr/lib64/ld-linux-x86-64.so.2': ('/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2',)})
            # An executable maintainer script must remain unexecuted.
            control_files = {'control': control, 'postinst': b'#!/bin/sh\nexit 99\n'}
            data = ar_bytes([('debian-binary', b'2.0\n'),
                             ('control.tar.gz', tar_bytes(control_files)),
                             ('data.tar.gz', tar_bytes(files))])
            path = packages / (package + '_1.0-1_amd64.deb')
            path.write_bytes(data)
            records.append({'package': package, 'version': version, 'architecture': 'amd64',
                            'source': '', 'source_package': package, 'source_version': version,
                            'file': path.name, 'sha256': hashlib.sha256(data).hexdigest(),
                            'source_url': 'https://example.invalid/source/' + package + '/1.0-1/',
                            'source_retrieval': 'fixture only', 'source_obtained': False})
        (packages / 'acquisition.json').write_text(json.dumps({
            'schema_version': 1, 'packages': records}))
        return packages

    @unittest.skipUnless(shutil.which('dpkg-deb'), 'native dpkg-deb is required for Debian data extraction')
    def test_real_deb_staging_preserves_copyrights_and_source_evidence(self):
        packages = self.deb_packages()
        output = self.directory / 'prepared'
        self.admin.prepare_runtime(packages, output)
        self.assertEqual((output / 'usr/lib/x86_64-linux-gnu/libc.so.6').read_bytes()[:4], b'\x7fELF')
        self.assertFalse(Path(os.readlink(output / 'usr/lib64/ld-linux-x86-64.so.2')).is_absolute())
        for package in self.admin.PACKAGES:
            self.assertEqual((output / 'usr/share/doc' / package / 'copyright').read_bytes(),
                             b'fixture copyright\n')
        self.assertEqual((output / 'usr/share/common-licenses/MIT').read_text(), 'fixture common license\n')
        self.assertEqual((output / '.barry-evidence/acquisition.json').read_bytes(),
                         (packages / 'acquisition.json').read_bytes())
        provenance = json.loads((output / '.barry-evidence/build-provenance.json').read_text())
        self.assertFalse(provenance['maintainer_scripts_executed'])
        self.assertFalse(provenance['source_archives_obtained'])
        self.assertFalse((output / 'DEBIAN').exists())
        self.unchanged_outside()


class PublicationProductReaderTests(unittest.TestCase):
    def test_published_python_checks_internal_version_and_checkout_grant(self):
        from artifact_readme import render_overview
        import rust_build_proof as proof
        import test as public_test

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            generation = root / "build/releases/selected"
            lane = generation / "python"
            products = lane / "products"
            source = products / "python"
            dist = root / "dist"
            published = dist / "python"
            source.mkdir(parents=True)
            dist.mkdir()
            version = release_version.library_version(proof.ROOT)
            native = python_native_fixture(generation, version)
            native_document = json.loads(native.read_bytes())
            shutil.copytree(native.parent, dist / "native")
            config = proof.execution_config("python")
            tools = {"/foreign/producer/python": {"sha256": "0" * 64, "size": 1}}
            toolchains = {"files": tools, "channel": "python", "python_version": "3.12.0",
                          "packages": {name: pin["version"] for name, pin in config["packaging"].items()}}
            toolchains["identity"] = proof.toolchain_identity(toolchains)
            base = {"target": "python", "library_version": version, "assets": {},
                    "sources": proof.inventory(proof.source_paths(("python",), version=version)),
                    "execution_config": config, "runtime": proof.runtime_for("python")}
            (source / "README.md").write_text("A fixture guide.\n", encoding="utf-8")
            receipt = lane / "build.json"
            publication = dist / "publication.json"
            grant = generation / "LICENSE"
            for case in ("valid", "changed license", "changed wheel"):
                license_bytes = b"Unrelated license\n" if case == "changed license" else CHECKOUT_LICENSE.read_bytes()
                # Even a grant at the root of the untrusted staging tree cannot authorize this substitution.
                (root / "LICENSE").write_bytes(license_bytes)
                grant.write_bytes(license_bytes)
                shutil.copyfile(grant, dist / "LICENSE")
                embedded = "99.9.9" if case == "changed wheel" else version
                roles = python_fixtures(products, version, native.parent, embedded=embedded)
                shutil.copytree(source, published, dirs_exist_ok=True)
                artifacts = proof.inventory(proof.files(products), products)
                document = {**base, "schema_version": 4, "target_scope": ["python"],
                            "created_at": "2026-11-01T00:00:00+00:00", "toolchains": toolchains,
                            "commands": [], "artifacts": roles, "artifact_inventory": artifacts,
                            "execution_identity": proof.digest({**base, "tools": tools, "artifacts": artifacts})}
                document["build_identity"] = proof.digest(document)
                receipt.write_text(json.dumps(document), encoding="utf-8")
                guide = generation / "README.md"
                guide.write_bytes(render_overview({"native": native_document, "python": document}).encode())
                shutil.copyfile(guide, dist / guide.name)
                entries = [{"canonical": f"dist/{path.name}", "source": path.relative_to(root).as_posix(),
                            "prior_product": None, "files": proof.published_inventory(path, path.name)}
                           for path in (guide, grant, native.parent, source)]
                publication.write_text(json.dumps({"schema_version": 3, "library_version": version,
                                                   "target_scope": ["python"], "products": entries,
                                                   "proofs": [receipt.relative_to(root).as_posix(),
                                                              native.relative_to(root).as_posix()]}), encoding="utf-8")
                with self.subTest(case=case), patch("native_build.authenticate_release", return_value=native_document):
                    def verify():
                        return public_test.publication_products(publication, required_products=("python",),
                                                                selection_root=root, workers=2)

                    if case == "valid":
                        receipts, authenticated = verify()
                        self.assertEqual(receipts, {"python": receipt})
                        self.assertEqual(authenticated["python"]["library_version"], version)
                    else:
                        message = "checkout grant" if case == "changed license" else "METADATA"
                        with self.assertRaisesRegex(ValueError, message):
                            verify()


if __name__ == "__main__":
    unittest.main()
