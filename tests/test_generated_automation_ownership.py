# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Real generated outputs prove public defaults and standalone automation boundaries."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]

PACKAGE_BOOTSTRAP = '''
import importlib.util
from pathlib import Path
import sys

def load_source_package(name, directory):
    directory = Path(directory).resolve()
    spec = importlib.util.spec_from_file_location(
        name, directory / "__init__.py", submodule_search_locations=[str(directory)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    assert Path(module.__file__).resolve() == directory / "__init__.py"
    return module
'''


@contextmanager
def working_directory(path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def legacy_inventory(root):
    inventory = {}
    for path in root.rglob("*"):
        if path.is_file():
            info = path.stat()
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            inventory[str(path.relative_to(root))] = (info.st_size, info.st_mtime_ns, digest)
    return inventory


class GeneratedDefaultOwnershipTests(unittest.TestCase):
    def assert_dataset(self, dataset, parent):
        from barry_testdata import load
        dataset = Path(dataset).resolve()
        self.assertTrue(dataset.is_relative_to(parent.resolve()), dataset)
        sample, = load(dataset)
        self.assertTrue(sample.image_path.is_file())
        self.assertTrue(sample.reference_path.is_file())
        self.assertTrue(sample.image_path.resolve().is_relative_to(dataset))
        self.assertTrue(sample.reference_path.resolve().is_relative_to(dataset))
        reference = json.loads(sample.reference_path.read_bytes())
        self.assertEqual(sample.barcodes[0].value, reference["objects"][0]["value"])
        from barry.images import load_gray
        with load_gray(sample.image_path) as image:
            self.assertEqual(hashlib.sha256(image.tobytes()).hexdigest(),
                             reference["image"]["normalized_sha256"])
        return sample, reference

    def test_cli_from_parent_defaults_to_public_build_without_legacy_mutation(self):
        legacy = ROOT.parent / "build/testdata"
        before = legacy_inventory(legacy)
        result = subprocess.run([sys.executable, "-B", "-m", "barry_testdata",
                                 "--symbology", "CODE_128", "--count", "1", "--seed", "61301",
                                 "--workers", "1"], cwd=ROOT.parent,
                                env=dict(os.environ, PYTHONPATH=str(ROOT / "tests")),
                                capture_output=True, text=True, timeout=180, check=True)
        record, = [json.loads(line) for line in result.stdout.splitlines()]
        self.assert_dataset(Path(record["manifest"]).parent, ROOT / "build/testdata")
        from barry_testdata.special_cases import load_special_cases
        special = Path(record["special_cases_manifest"]).parent
        self.assertTrue(special.resolve().is_relative_to(ROOT / "build/testdata/special-cases"))
        self.assertEqual(record["special_cases_count"], 0)
        self.assertEqual(load_special_cases(special), ())
        self.assertEqual(legacy_inventory(legacy), before)

    def test_api_default_ignores_cwd_but_explicit_relative_destinations_preserve_content(self):
        from barry_testdata import generate
        with tempfile.TemporaryDirectory() as directory, working_directory(directory):
            dataset = generate("EAN_UPC", 1, seed=61302, workers=1)
            self.assert_dataset(dataset, ROOT / "build/testdata")
            first = generate("EAN_UPC", 1, seed=61302, workers=1, output_dir="owned-output")
            second = generate("EAN_UPC", 1, seed=61302, workers=1, output_dir="other-output")
            sample, truth = self.assert_dataset(first, Path(directory) / "owned-output")
            other, other_truth = self.assert_dataset(second, Path(directory) / "other-output")
            self.assertEqual(truth, other_truth)
            self.assertEqual(sample.image_path.read_bytes(), other.image_path.read_bytes())
            self.assertEqual(sample.barcodes, other.barcodes)

    def test_detached_layout_requires_explicit_output_before_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / "src/python/src/barry", root / "runtime",
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "tests/barry_testdata", root / "helpers/barry_testdata",
                            ignore=shutil.ignore_patterns("__pycache__"))
            cwd = root / "cwd"
            cwd.mkdir()
            code = PACKAGE_BOOTSTRAP + '''
root = Path(__file__).resolve().parent
load_source_package("barry", root / "runtime")
load_source_package("barry_testdata", root / "helpers/barry_testdata")

def main():
    from barry_testdata import generate, load
    from barry_testdata.special_cases import generate_special_cases, load_special_cases
    before = set(Path('..').rglob('*'))
    try:
        generate('EAN_UPC', 1, seed=61303, workers=1)
    except ValueError as error:
        assert str(error) == 'output_dir is required outside a Barry source checkout'
    else:
        raise AssertionError('detached layout accepted omitted output')
    assert set(Path('..').rglob('*')) == before
    for name in ('EAN_UPC', 'DATA_MATRIX'):
        try:
            generate_special_cases(name)
        except ValueError as error:
            assert str(error) == 'output_dir is required outside a Barry source checkout'
        else:
            raise AssertionError('detached special layout accepted omitted output')
    assert set(Path('..').rglob('*')) == before
    sample, = load(generate('EAN_UPC', 1, seed=61303, workers=1, output_dir='owned-output'))
    assert sample.image_path.is_file() and sample.reference_path.is_file()
    special, = load_special_cases(generate_special_cases('DATA_MATRIX', output_dir='owned-output'))
    assert special.case_id == 'dm-12x12-missing-fixed-diagonal'
    assert special.sample.barcodes[0].payload_bytes == b'9751220'

if __name__ == "__main__":
    main()
'''
            harness = root / "detached_harness.py"
            harness.write_text(code)
            subprocess.run([sys.executable, "-B", str(harness)], cwd=cwd,
                           env=dict(os.environ, PYTHONPATH=str(root / "helpers")),
                           capture_output=True, text=True, check=True, timeout=180)


class PublicAutomationIsolationTests(unittest.TestCase):
    def test_source_only_export_imports_runs_generator_and_pure_contracts_without_private_modules(self):
        with tempfile.TemporaryDirectory() as directory:
            public = Path(directory) / "public"
            for relative in ("src/python/src/barry", "tools", "tests"):
                shutil.copytree(ROOT / relative, public / relative,
                                ignore=shutil.ignore_patterns(
                                    "__pycache__", ".DS_Store", ".git", ".tools", ".venv",
                                    "node_modules", "build", "dist", "target", ".cache",
                                    ".gradle", ".cxx", ".externalNativeBuild", "local.properties"))
            shutil.copyfile(ROOT / "pyproject.toml", public / "pyproject.toml")
            code = PACKAGE_BOOTSTRAP + '''
import importlib, importlib.abc, unittest
root = Path(__file__).resolve().parent
load_source_package("barry", root / "src/python/src/barry")
private = {'workspace_paths', 'evaluate', 'verify_synthetic_testdata', 'corpus_store',
           'dataset', 'reference_sdk', 'portable_decoding_reference_run',
           'qr_decoding_reference_run', 'qr_evidence_audit', 'ean_upc_reference_run',
           'platform_performance_iteration', 'benchmark', 'conformance'}
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in private:
            raise AssertionError('forbidden private dependency: ' + fullname)
sys.meta_path.insert(0, Block())
load_source_package("barry_testdata", root / "tests/barry_testdata")
def main():
    for name in ('generated_decoding_quality', 'qualification_runtime', 'consumer_receipts',
                 'decoding_qualification', 'rust_first_fixed_inputs', 'rust_first_evidence_audit',
                 'prepare_java_fixtures', 'historical_decoding_comparison', 'public_release_controls',
                 'generated_performance_iteration', 'generated_conformance', 'generated_benchmark',
                 'isolated_worker', 'generated_evidence', 'independent_decoding_audit',
                 'generated_special_cases', 'current_generated_quality'):
        module = importlib.import_module(name)
        assert Path(module.__file__).resolve().is_relative_to(root / "tools")
    from barry_testdata import generate, load
    sample, = load(generate('EAN_UPC', 1, seed=61304, workers=1))
    assert sample.image_path.resolve().is_relative_to(root / "build/testdata")
    from barry_testdata.special_cases import generate_special_cases, load_special_cases
    special, = load_special_cases(generate_special_cases('DATA_MATRIX'))
    assert special.sample.image_path.resolve().is_relative_to(root / 'build/testdata/special-cases')
    assert special.sample.barcodes[0].payload_bytes == b'9751220'
    assert load_special_cases(generate_special_cases('CODE_128')) == ()
    names = ('test_generated_decoding_quality_contract.GradingContractTests',
             'test_generated_policy_replay.GeneratedReplayAuthenticationTests',
             'test_evaluation_lifecycle.IsolatedWorkerLifecycleTests.test_ready_is_explicit_without_warmup_and_normal_close_acknowledges')
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(name) for name in names)
    assert unittest.TextTestRunner().run(suite).wasSuccessful()

if __name__ == "__main__":
    main()
'''
            harness = public / "export_harness.py"
            harness.write_text(code)
            subprocess.run([sys.executable, "-B", str(harness)], cwd=public,
                           env=dict(os.environ, PYTHONPATH=os.pathsep.join(
                               str(public / name) for name in ("tools", "tests"))),
                           capture_output=True, text=True, check=True, timeout=300)

    def test_empty_frozen_roots_fail_before_generation_or_owner_creation(self):
        import generated_decoding_quality as quality
        from isolated_worker import IsolatedWorker
        with tempfile.TemporaryDirectory() as directory:
            empty = Path(directory) / "missing"
            with patch("barry_testdata.generate", side_effect=AssertionError("must not generate")), \
                    patch.object(IsolatedWorker, "__init__", side_effect=AssertionError("must not start owner")):
                for kind, count in (("EAN_8", 200), ("QR_CODE", 1000), ("DATA_MATRIX", 1000)):
                    with self.subTest(kind=kind), self.assertRaises((ValueError, OSError)):
                        quality.ensure_dataset(kind, count, cache_root=empty)
            self.assertFalse(empty.exists())


if __name__ == "__main__":
    unittest.main()
