# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the report's copyable commands from a small provisioned workspace."""
from argparse import Namespace
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from textwrap import dedent
from unittest.mock import patch

from test import _environment
from test_report_commands import FocusedCommands, quality_family_argv, standalone_rerun_argv


def _file(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(content), encoding="utf-8")
    return path


class ReportCommandFixtures:
    def _command_workspace(self):
        if os.name != "posix":
            self.skipTest("the copyable diagnostic uses a POSIX shell")
        temporary = tempfile.TemporaryDirectory(prefix="report-command-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve() / "workspace's test"
        root.mkdir()
        return root

    def _command_context(self, root, suite, *, inventory=None, python=sys.executable,
                         overrides=None, **options):
        with patch("test.ROOT", root):
            env = _environment(suite)
        env.update(CHILD_SECRET="never-show-this-value", **(overrides or {}))
        return FocusedCommands(root=root, suite=suite, python=python, environment=env,
                               inventory=inventory or {"suites": {}, "node": []}, **options)

    def _run_focus(self, root, focus, expected_exit, *, overrides=None):
        self.assertIsNotNone(focus.command, focus.note)
        self.assertNotIn("never-show-this-value", focus.command)
        process = subprocess.run(["sh", "-c", focus.command], cwd=root, text=True, capture_output=True,
                                 env={**os.environ, **(overrides or {})}, timeout=15)
        self.assertEqual(process.returncode, expected_exit, process.stdout + process.stderr)
        return process.stdout + process.stderr

    def test_quality_rerun_preserves_public_options_and_quotes_paths(self):
        root = self._command_workspace()
        python = root / "bin/python's launcher"
        paths = {name: root / f"a {name}'s path" for name in ("publication", "cache", "frozen")}
        relative = {name: Path(os.path.relpath(path)) for name, path in paths.items()}
        selectors = ["quality-itf-allEnabled", "quality-eanupc-allEnabled", "quality-itf-allEnabled"]
        args = Namespace(suite=selectors, publication=relative["publication"], persistent_test_data=True,
                         cache_root=relative["cache"], frozen_nonretail=relative["frozen"], jobs=7,
                         run_id="private-old-run", output=root / "old outputs")
        argv = standalone_rerun_argv(args, python=python)
        public_options = ["--publication", str(paths["publication"]), "--persistent-test-data",
                          "--cache-root", str(paths["cache"]), "--frozen-nonretail", str(paths["frozen"]),
                          "--jobs", "7"]
        self.assertEqual(shlex.split(shlex.join(argv)), [str(python), "tools/test.py", "--suite", selectors[0],
                                                        "--suite", selectors[1], "--suite", selectors[2],
                                                        *public_options])
        focused = quality_family_argv(argv, selectors, "EAN_UPC")
        self.assertEqual(list(focused), [str(python), "tools/test.py", "--suite", "quality-eanupc-allEnabled",
                                         *public_options])
        self.assertIsNone(quality_family_argv(argv, selectors, "PDF417"))
        self.assertIsNone(quality_family_argv(None, selectors, "EAN_UPC"))
        for engine in ("podman", "docker"):
            with self.subTest(engine=engine):
                prefix = ("python3", "tools/build.py", f"--{engine}", "--serial")
                selected = ("quality", "quality-itf")
                self.assertEqual(quality_family_argv((*prefix, "--suite", "quality", "--suite", "quality-itf"),
                                                     selected, "ITF"), (*prefix, "--suite", "quality-itf"))

    def test_python_focused_leaf_restores_neutral_environment_and_numerical_limits(self):
        from browser_runtime import resolve_node

        try:
            node = resolve_node()
        except ValueError as exc:
            self.skipTest(str(exc))
        root = self._command_workspace()
        selected_node = root / "node bin's path/node"
        selected_node.parent.mkdir()
        selected_node.symlink_to(node)
        _file(root, "tests/test_report_leaf.py", f"""
            import os
            import shutil
            import unittest

            class Leaves(unittest.TestCase):
                def test_selected(self):
                    for key in ('BARRY_TEST_BACKEND', 'BARRY_NATIVE_LIB', 'BARRY_NATIVE_LIBRARY',
                                'BARRY_BUILD_PROOF', 'BARRY_RUST_CONSUMER_COMMANDS'):
                        self.assertNotIn(key, os.environ)
                    self.assertEqual(os.environ['BARRY_PUBLIC_TEST_SUITE'], 'all')
                    self.assertEqual(os.environ['PYTHONNOUSERSITE'], '1')
                    self.assertEqual(os.environ['BARRY_PYTHON'], {sys.executable!r})
                    self.assertEqual(shutil.which('node'), {str(selected_node)!r})
                    self.assertEqual(os.environ['OMP_NUM_THREADS'], '1')
                    self.fail('selected unittest assertion')

                def test_not_selected(self):
                    self.fail('wrong unittest leaf executed')
            """)
        ident = "test_report_leaf.Leaves.test_selected"
        integration = "test_report_integration.Leaves.test_requires_products"
        planned = {"members": [ident, integration, "test_report_leaf.Leaves.test_not_selected"], "numerical": True}
        inventory = {"suites": {"unit": ["test_report_leaf"], "generated": [], "integration": [integration]}}
        product = dict.fromkeys(("BARRY_TEST_BACKEND", "BARRY_NATIVE_LIB", "BARRY_NATIVE_LIBRARY",
                                 "BARRY_BUILD_PROOF", "BARRY_RUST_CONSUMER_COMMANDS"), "never-show-this-value")
        context = self._command_context(root, "all", inventory=inventory, node=selected_node, overrides=product)
        log = self._run_focus(root, context.python(ident, planned), 1,
                              overrides={**product, "OMP_NUM_THREADS": "9", "PYTHONPATH": "elsewhere"})
        self.assertIn("AssertionError: selected unittest assertion", log)
        self.assertNotIn("wrong unittest leaf executed", log)
        self.assertNotIn(".ids.json", context.python(ident, planned).command)
        unsupported = context.python(integration, planned)
        self.assertIsNone(unsupported.command)
        self.assertIn("integration inputs", unsupported.note)
        self.assertIsNone(context.python(None, planned).command)
        self.assertIsNone(context.python("test_report_leaf.Leaves.unplanned", planned).command)

    def test_node_focused_file_does_not_run_duplicate_title_in_peer_file(self):
        from browser_runtime import resolve_node

        try:
            node = resolve_node()
        except ValueError as exc:
            self.skipTest(str(exc))
        root = self._command_workspace()
        python = root / "bin with 'quote'/python=observer"
        python.parent.mkdir()
        python.symlink_to(sys.executable)
        first = "tests/first.test.mjs"
        second = "tests/second.test.mjs"
        _file(root, first, f"""
            import assert from 'node:assert/strict';
            import test from 'node:test';
            test('duplicate title', () => {{
                assert.equal(process.env.BARRY_PYTHON, {json.dumps(str(python))});
                assert.fail('failure only in first file');
            }});
            """)
        _file(root, second, """
            import test from 'node:test';
            test('duplicate title', () => console.log('peer file ran'));
            """)
        plan = {"members": [first, second], "concurrency": 2}
        context = self._command_context(root, "unit", python=python, node=node, inventory={"node": [first, second]})
        log = self._run_focus(root, context.node(str(root / first), plan), 1)
        self.assertIn("failure only in first file", log)
        self.assertNotIn("peer file ran", log)
        log = self._run_focus(root, context.node("/some/other/tree/first.test.mjs", plan), 1)
        self.assertIn("failure only in first file", log)
        self.assertIn("peer file ran", log)
        self.assertIsNone(context.node(first, {**plan, "members": ["tests/not-in-inventory.test.mjs"]}).command)

    def test_rust_focused_id_runs_only_exact_test_with_selected_tools(self):
        from rust_build_proof import STABLE, toolchain_dir

        try:
            bin_dir = toolchain_dir(STABLE) / "bin"
        except ValueError as exc:
            self.skipTest(str(exc))
        rustc, cargo = bin_dir / "rustc", bin_dir / "cargo"
        if not (rustc.is_file() and cargo.is_file()):
            self.skipTest("the tiny Cargo crate requires the provisioned Rust toolchain")
        root = self._command_workspace()
        cargo_home = root / "cargo home's path"
        rustup_home = root / "rustup home's path"
        cargo_home.mkdir()
        rustup_home.mkdir()
        _file(root, "Cargo.toml", '[package]\nname = "barry"\nversion = "0.1.0"\nedition = "2021"\n')
        _file(root, "Cargo.lock", 'version = 4\n\n[[package]]\nname = "barry"\nversion = "0.1.0"\n')
        _file(root, "src/lib.rs", f"""
            #[cfg(test)]
            mod tests {{
                #[test]
                fn picked() {{
                    assert_eq!(std::env::var("CARGO_HOME").unwrap(), {json.dumps(str(cargo_home))});
                    assert_eq!(std::env::var("RUSTUP_HOME").unwrap(), {json.dumps(str(rustup_home))});
                    panic!("selected exact Rust panic");
                }}
                #[test]
                fn picked_peer() {{ panic!("wrong Rust test ran"); }}
            }}
            """)
        plan = {"members": ["tests::picked", "tests::picked_peer", "--nocapture"]}
        context = self._command_context(root, "integration", cargo=cargo, overrides={
            "RUSTC": str(rustc), "RUSTDOC": str(bin_dir / "rustdoc"),
            "CARGO_HOME": str(cargo_home), "RUSTUP_HOME": str(rustup_home)})
        log = self._run_focus(root, context.rust("tests::picked", plan), 101,
                              overrides={"CARGO_TARGET_DIR": str(root / "target")})
        self.assertIn("selected exact Rust panic", log)
        self.assertNotIn("wrong Rust test ran", log)
        self.assertIsNone(context.rust("--nocapture", plan).command)
        self.assertIsNone(context.rust("tests::nonmember", plan).command)
        incomplete = self._command_context(root, "integration", cargo=root / "unavailable/cargo")
        self.assertIsNone(incomplete.rust("tests::picked", plan).command)

    def test_smoke_witness_uses_rust_proof_and_fresh_output_each_time(self):
        root = self._command_workspace()
        (root / "build").mkdir()
        publication = _file(root, "dist/selection's path.json", "{}")
        proof = _file(root, "dist/rust=proof's path.json", "{}")
        # Exercise only shell and command scope; no real generation is needed.
        _file(root, "tools/generated_smoke.py", """
            import json
            from pathlib import Path
            import sys
            Path(sys.argv[-1]).mkdir()
            print(json.dumps(sys.argv[1:]))
            """)
        context = self._command_context(root, "all", publication=publication, publication_sha256="f" * 64,
                                        proofs={"rust": proof}, smoke_workers=3)
        outputs = []
        for target in ("cpp", "c-static", "c-shared", "ctypes"):
            with self.subTest(target=target):
                focus = context.smoke(target, named=True, family="ITF")
                argv = json.loads(self._run_focus(root, focus, 0))
                self.assertEqual(argv[:-1], ["--publication", str(publication), "--build-proof", f"rust={proof}",
                                             "--functional-workers", "3", "--special-only", "--symbology", "ITF",
                                             "--output"])
                output = Path(argv[-1])
                self.assertEqual(output.parent.parent, root / "build")
                self.assertEqual(output.name, "run")
                self.assertTrue(output.is_dir())
                outputs.append(output)
        self.assertEqual(len(set(outputs)), 4)
        self.assertNotIn("--symbology", context.smoke("rust", family="not recorded").command)
        small = self._command_context(root, "all-small", publication=publication, publication_sha256="f" * 64,
                                      proofs={"rust": proof}, smoke_workers=3)
        focus = small.smoke("cpp", named=True, family="ITF")
        argv = json.loads(self._run_focus(root, focus, 0))
        self.assertEqual(argv[:-1], ["--publication", str(publication), "--build-proof", f"rust={proof}",
                                     "--functional-workers", "3", "--small", "--output"])
        proof.unlink()
        unavailable = context.smoke("ctypes")
        self.assertIsNone(unavailable.command)
        self.assertIn("matching local publication", unavailable.note)
