# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Build report reruns from validated selections and live runner metadata, not logs."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shlex


_PYTHON_OVERRIDES = ("PYTHONPATH", "PYTHONNOUSERSITE", "BARRY_PUBLIC_TEST_SUITE", "RUST_TEST_THREADS")
_RUST_OVERRIDES = ("CARGO_HOME", "RUSTUP_HOME", "RUSTC", "RUSTDOC")
_RUST_WITNESSES = ("c-static", "c-shared", "ctypes", "cpp")


def _suite_args(selectors):
    return tuple(token for selector in selectors for token in ("--suite", selector))


def _option_path(path):
    try:
        return str(path.resolve())
    except (OSError, RuntimeError):
        # Preserve inaccessible arguments for a rerun of an incomplete attempt.
        return str(path.absolute())


def standalone_rerun_argv(args, *, python):
    """Reproduce public CLI options with a fresh run and project-root working directory."""
    argv = [str(Path(python).absolute()), "tools/test.py", *_suite_args(args.suite),
            "--publication", _option_path(args.publication)]
    if args.persistent_test_data:
        argv.append("--persistent-test-data")
    for flag, path in (("--cache-root", args.cache_root), ("--frozen-nonretail", args.frozen_nonretail)):
        if path is not None:
            argv.extend((flag, _option_path(path)))
    if args.jobs is not None:
        argv.extend(("--jobs", str(args.jobs)))
    return tuple(argv)


def quality_family_argv(rerun_argv, selectors, family):
    """Replace only the selected cohorts, retaining the original mask mode and options."""
    if not rerun_argv:
        return None
    from test import QUALITY_SUITES, resolve_suite

    suite, cohorts, all_enabled = resolve_suite(selectors)
    if suite != "quality" or family not in cohorts:
        return None
    selector = next(key for key, selection in QUALITY_SUITES.items() if selection == (family, all_enabled))
    argv = tuple(rerun_argv)
    original = _suite_args(selectors)
    start = argv.index("--suite") if "--suite" in argv else len(argv)
    end = start + len(original)
    if argv[start:end] != original:
        return None
    return (*argv[:start], "--suite", selector, *argv[end:])


@dataclass(frozen=True)
class Focus:
    command: str | None
    note: str


def _available(path):
    return path is not None and path.is_file() and os.access(path, os.X_OK)


def _shell_command(argv, overrides, *, path_prefix=(), unset=()):
    clauses = []
    if unset:
        clauses.append(shlex.join(("unset", *unset)))
    assignments = [shlex.quote(f"{key}={value}") for key, value in overrides.items()]
    if path_prefix:
        # Extend the user's live PATH without putting an inherited value in evidence.
        prefix = os.pathsep.join(map(str, path_prefix))
        assignments.append(shlex.quote(f"PATH={prefix}") + '"${PATH:+:$PATH}"')
    if assignments:
        clauses.append("export " + " ".join(assignments))
    clauses.append(shlex.join(("exec", *map(str, argv))))
    return "(" + "; ".join(clauses) + ")"


class FocusedCommands:
    """A provisioned standalone runner's executor selections and safe overrides.

    Callers supply publication fields only after final publication/input authentication.
    Plans may name candidate targets but cannot supply executables, environment values,
    proof paths, or arbitrary shell arguments. This context is not serialized.
    """

    def __init__(self, *, root, suite, python, inventory, environment, node=None, cargo=None,
                 publication=None, publication_sha256=None, proofs=None, smoke_workers=None):
        self.root = Path(root)
        self.suite = suite
        # Keep the actual virtualenv entry point, rather than resolving its symlink.
        self.interpreter = Path(python).absolute()
        self.inventory = inventory
        self.node_binary = Path(node) if node is not None else None
        self.cargo = Path(cargo) if cargo is not None else None
        self.publication = Path(publication) if publication_sha256 and publication is not None else None
        self.proofs = proofs or {}
        self.smoke_workers = smoke_workers
        self.python_overrides = {key: environment[key] for key in _PYTHON_OVERRIDES}
        self.rust_overrides = ({key: environment[key] for key in _RUST_OVERRIDES if key in environment}
                               if cargo is not None else {})

    def _python_command(self, argv, *, numerical=False):
        from test import FOCUSED_UNSET

        overrides = self.python_overrides.copy()
        if self.node_binary is not None:
            overrides.update(BARRY_NODE=str(self.node_binary), BARRY_PYTHON=str(self.interpreter))
        if numerical:
            from functional_test_phase import PYTHON_NUMERICAL_LIMITS

            overrides.update(PYTHON_NUMERICAL_LIMITS)
        return _shell_command(argv, overrides, path_prefix=self._path_prefix(), unset=FOCUSED_UNSET)

    def _path_prefix(self):
        return tuple(path.parent for path in (self.cargo, self.node_binary) if path is not None)

    def rust(self, ident, planned):
        if (not ident or planned is None or ident not in planned["members"]
                or not all(part.removeprefix("r#").isidentifier() for part in ident.split("::"))):
            return Focus(None, "No verified libtest ID is available for an exact diagnostic.")
        rustc = self.rust_overrides.get("RUSTC")
        if (not _available(self.cargo) or not rustc or not _available(Path(rustc))
                or not (self.root / "Cargo.toml").is_file() or not (self.root / "Cargo.lock").is_file()):
            return Focus(None, "The matching Rust checkout and toolchain are required for an exact diagnostic.")
        argv = (self.cargo, "test", "--locked", "--offline", "-p", "barry", "--lib", "--",
                "--exact", "--test-threads=1", ident)
        return Focus(_shell_command(argv, self.rust_overrides, path_prefix=self._path_prefix()),
                     "Runs this exact libtest ID alone, not with the original shard scheduling.")

    def python(self, ident, planned):
        from test import SMALL_SUITES

        if ident is None or planned is None:
            return Focus(None, "No safe leaf diagnostic is available for this fixture or shard failure.")
        parts = ident.split(".")
        if (ident not in planned["members"] or len(parts) < 3 or not all(part.isidentifier() for part in parts)):
            return Focus(None, "No verified unittest leaf ID is available for a focused diagnostic.")
        lanes = self.inventory["suites"]
        suite = SMALL_SUITES.get(self.suite, self.suite)
        candidates = ("unit", "generated", "integration") if suite == "all" else (suite,)
        lane = next((name for name in candidates for selector in lanes[name]
                     if ident == selector or ident.startswith(selector + ".")), None)
        if lane == "integration":
            return Focus(None, "This test requires prepared integration inputs; use the suite rerun.")
        if (lane is None or not _available(self.interpreter)
                or not (self.root / "tests" / (parts[0] + ".py")).is_file()
                or (self.node_binary is not None and not _available(self.node_binary))):
            return Focus(None, "The matching unittest inventory and provisioned workspace are required.")
        argv = (self.interpreter, "-m", "unittest", "-v", ident)
        return Focus(self._python_command(argv, numerical=planned["numerical"]),
                     "Runs this unittest leaf with its fixtures, not the original shard.")

    def node(self, file, planned):
        members = planned["members"] if planned is not None else ()
        if (not members or not _available(self.node_binary) or not _available(self.interpreter)
                or any(name not in self.inventory["node"] or not (self.root / name).is_file() for name in members)):
            return Focus(None, "The matching Node inventory and provisioned workspace are required.")
        if file is not None and Path(file).is_absolute():
            path = Path(file)
            file = path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else None
        if file in members:
            files = (file,)
            concurrency = 1
            note = "Runs the planned file with the same Node and Python observer, not the whole shard."
        else:
            files = members
            concurrency = planned["concurrency"]
            note = "No failing file was attributable; runs the whole planned Node shard, not the suite."
        argv = (self.node_binary, "--test", "--test-reporter=tap", f"--test-concurrency={concurrency}", *files)
        return Focus(self._python_command(argv), note)

    def smoke(self, target, *, named=False, family=None):
        from raw_protocol import SYMBOLOGY_NAMES
        from test import SMALL_SUITES

        target = "rust" if target in _RUST_WITNESSES else target
        proof = self.proofs.get(target)
        if (self.publication is None or not self.publication.is_file() or proof is None or not Path(proof).is_file()
                or self.smoke_workers is None or not _available(self.interpreter)
                or not (self.root / "tools/generated_smoke.py").is_file() or not (self.root / "build").is_dir()):
            return Focus(None, "Smoke has no case selector; a proof-target rerun needs the matching local publication and workspace.")
        argv = [str(self.interpreter), "tools/generated_smoke.py", "--publication", str(self.publication),
                "--build-proof", f"{target}={proof}", "--functional-workers", str(self.smoke_workers)]
        if self.suite in SMALL_SUITES:
            argv.append("--small")
        else:
            if named:
                argv.append("--special-only")
            if family in SYMBOLOGY_NAMES:
                argv.extend(("--symbology", family))
        return Focus('tmp=$(mktemp -d "$PWD/build/smoke-rerun.XXXXXX") && '
                     + shlex.join(argv) + ' --output "$tmp/run"',
                     "Runs a proof-target group, not an individual smoke check; writes fresh evidence.")
