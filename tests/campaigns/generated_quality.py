# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Explicit historical generated-quality campaigns, never ordinary discovery."""
from __future__ import annotations
import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import generated_decoding_quality as quality
from test_generated_decoding_quality_contract import ConstantChildSession


class CohortCacheTests(unittest.TestCase):
    """A read-only frozen cohort, hardlinked into temporary cache fixtures."""
    @classmethod
    def setUpClass(cls):
        original_cache = cls.options.cache_root
        original = quality.ensure_dataset('EAN_8', 200, cache_root=original_cache)
        cls.temporary = tempfile.TemporaryDirectory(prefix='barry-quality-cohort-')
        cls.root = Path(cls.temporary.name).resolve()
        cls.cache = cls.root / 'cache'
        cls.dataset = cls.cache / original.relative_to(original_cache)
        shutil.copytree(original, cls.dataset, copy_function=os.link)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_saved_frozen_cohort_has_complete_owned_truth_and_categories(self):
        manifest = quality._authenticated_manifest(self.dataset, 'EAN_8', 200)
        from collections import Counter
        self.assertEqual(Counter(e['category'] for e in manifest['entries']),
                         {'clean': 40, **{k: 20 for k in quality._CATEGORIES if k != 'clean'}})
        self.assertEqual(len({e['image'] for e in manifest['entries']}), 200)
        self.assertTrue(all((self.dataset / e['image']).is_file() and
                            (self.dataset / e['reference']).is_file() for e in manifest['entries']))

    def test_missing_frozen_cohort_fails_without_generating_or_creating_cache(self):
        empty = self.root / 'missing-frozen'
        with patch('barry_testdata.generate', side_effect=AssertionError('no replacement cohort')):
            with self.assertRaises(FileNotFoundError):
                quality.ensure_dataset('EAN_8', 200, cache_root=empty)
        self.assertFalse(empty.exists())

    def test_warm_reuse_preserves_all_member_bytes_and_mtimes(self):
        def inventory():
            return {str(p.relative_to(self.dataset)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                    for p in self.dataset.rglob('*') if p.is_file()}
        before = inventory()
        self.assertEqual(quality.ensure_dataset('EAN_8', 200, cache_root=self.cache), self.dataset)
        self.assertEqual(inventory(), before)


    def test_corrupt_canonical_fails_without_generating_or_changing_any_file(self):
        cache = self.root / 'corrupt-cache'
        root = cache / self.dataset.relative_to(self.cache)
        shutil.copytree(self.dataset, root, copy_function=os.link)
        self.addCleanup(shutil.rmtree, cache)
        # Do not modify a hardlinked indexed member in the shared original fixture.
        (root / 'foreign').write_bytes(b'foreign')
        before = {p: p.stat().st_mtime_ns for p in root.rglob('*')}
        with self.assertRaises(ValueError):
            quality.ensure_dataset('EAN_8', 200, cache_root=cache)
        self.assertEqual({p: p.stat().st_mtime_ns for p in root.rglob('*')}, before)


    def fixture_run(self, **fixture_options):
        from test_support import read_json
        reports = self.root / ('reports-' + str(time.monotonic_ns()))
        allocation = read_json(self.options.consumer_commands)['allocation']
        with patch.object(quality, '_quality_session',
                          partial(ConstantChildSession, allocation=allocation, **fixture_options)):
            return quality.run_quality(('EAN_8',), backend=self.options.backend,
                build_proof=self.options.build_proof, consumer_commands=self.options.consumer_commands,
                cache_root=self.cache, output_root=reports, data_root=self.options.data_root, source_root=self.options.source_root)

    def test_runner_real_pool_selected_coverage_clocks_and_quality_miss(self):
        before = {p: p.stat().st_mtime_ns for p in self.dataset.rglob('*')}
        result = self.fixture_run()
        self.assertTrue(result['complete'], result['errors'])
        self.assertFalse(result['passed'])
        self.assertEqual(result['exit_code'], 1)
        self.assertEqual(set(result['per_type']), {'EAN_8'})
        self.assertEqual(result['per_type']['EAN_8']['completed'], 200)
        self.assertEqual(result['peak_outstanding_calls'], 2)
        self.assertEqual(len({c['pid'] for c in result['process_cleanup']}), 2)
        self.assertTrue(quality._cleanup_ok(result['process_cleanup']))
        self.assertTrue(all(c['ready_monotonic'] >= c['initialization_started']
                            for c in result['process_cleanup']))
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.dataset.rglob('*')}, before)
        rows = [json.loads(line) for line in (Path(result['output_dir']) / 'outcomes.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 200)
        self.assertEqual(len({r['image_id'] for r in rows}), 200)
        self.assertTrue(all(r['elapsed_ms'] == 1. and r['outer_elapsed_ms'] == 2. for r in rows))
        for row in rows:
            replay = quality._outcome(row, row)
            self.assertEqual(replay['status'], row['status'])

    def test_runner_real_ordinary_image_errors_do_not_retry_or_restart(self):
        result = self.fixture_run(scan_mode='ordinary')
        self.assertTrue(result['complete'], result['errors'])
        self.assertEqual(result['exit_code'], 1)
        self.assertEqual(result['statuses'], {'error': 200})
        self.assertEqual(len(result['process_cleanup']), 2)
        self.assertTrue(quality._cleanup_ok(result['process_cleanup']))

    def test_runner_real_crash_and_protocol_failure_retain_every_identity_without_retry(self):
        for mode in ('crash', 'nonfinite'):
            with self.subTest(mode=mode):
                result = self.fixture_run(scan_mode=mode)
                self.assertFalse(result['complete'])
                self.assertEqual(result['exit_code'], 2)
                self.assertGreater(result['statuses'].get('not_run', 0), 0)
                self.assertGreater(result['statuses'].get('error', 0), 0, result)
                self.assertLessEqual(result['completed'], 2)
                self.assertTrue(all(c['reaped'] for c in result['process_cleanup']))
                rows = [json.loads(line, parse_constant=lambda value: self.fail(value))
                        for line in (Path(result['output_dir']) / 'outcomes.jsonl').read_text().splitlines()]
                self.assertEqual(len(rows), 200)
                self.assertEqual(len({r['index'] for r in rows}), 200)

    def test_runner_real_initialization_failure_drains_peer_without_scanning(self):
        result = self.fixture_run(fail_initialization=True)
        self.assertFalse(result['complete'])
        self.assertEqual(result['exit_code'], 2)
        self.assertEqual(result['completed'], 0)
        self.assertEqual(result['statuses'], {'not_run': 200})
        self.assertEqual(len(result['process_cleanup']), 2)
        self.assertTrue(all(c['reaped'] for c in result['process_cleanup']))

    def test_runner_real_close_error_and_missing_ack_are_execution_failure(self):
        for mode in ('raise', 'exit'):
            with self.subTest(mode=mode):
                result = self.fixture_run(close_mode=mode)
                self.assertEqual(result['per_type']['EAN_8']['completed'], 200)
                self.assertFalse(result['complete'])
                self.assertEqual(result['exit_code'], 2)
                self.assertTrue(result['identity_stable'])
                self.assertTrue(all(c['reaped'] for c in result['process_cleanup']))
                self.assertFalse(quality._cleanup_ok(result['process_cleanup']))
class HistoricalDataMatrixTests(unittest.TestCase):
    def test_immutable_producer7_profile4_corpus_is_reused_read_only(self):
        dataset = (self.options.cache_root / "data_matrix/count-1000-seed-0" /
                   "a76c692047135a7bc1ecfcf0f6fe89ba403732760e436a796300e9e57d553952")
        before = {path: (path.stat().st_size, path.stat().st_mtime_ns)
                  for path in dataset.rglob("*") if path.is_file()}
        manifest_bytes = (dataset / "manifest.json").read_bytes()
        self.assertEqual(hashlib.sha256(manifest_bytes).hexdigest(),
                         "d6771c821894713a7ead7fc572114eaaa046cf76e7e9d0ec2fd057fec3b77d51")
        self.assertEqual(quality.ensure_dataset("DATA_MATRIX", 1000, cache_root=self.options.cache_root), dataset)
        manifest = json.loads(manifest_bytes)
        self.assertEqual(manifest["contract"]["generator_version"], 7)
        self.assertEqual(manifest["contract"]["generation_profile"]["input"]["profile_version"], 4)
        cases = quality._cases(dataset, "DATA_MATRIX", 1000)
        self.assertEqual(len(cases), 1000)
        self.assertEqual(len({case["image_id"] for case in cases}), 1000)
        self.assertEqual(sum(case["strata"]["dm_shape"] == "square" for case in cases), 500)
        self.assertEqual(sum(case["strata"]["text_view"] == "byte-only" for case in cases), 147)
        for case in cases:
            self.assertEqual(bytes(case["expected"]).hex(), case["truth"]["payload_bytes_hex"])
        self.assertEqual({path: (path.stat().st_size, path.stat().st_mtime_ns)
                          for path in dataset.rglob("*") if path.is_file()}, before)
class _QualityCase:
    def check_type(self, symbology, *, backend=None):
        from generated_decoding_quality import MODES, run_quality
        backend = self.options.backend if backend is None else backend
        result = run_quality((symbology,), backend=backend,
                             build_proof=self.options.build_proof,
                             consumer_commands=self.options.consumer_commands,
                             cache_root=self.options.cache_root, data_root=self.options.data_root, source_root=self.options.source_root)
        row = result["per_type"][symbology]
        detail = (f"{symbology}: {row['successes']}/{row['scheduled']} strict successes; "
                  f"requires {row['required_successes']}/{row['scheduled']}; "
                  f"complete={result['complete']}, passed={result['passed']}, "
                  f"exit_code={result['exit_code']}; report={result['output_dir']}; "
                  f"failures={row['failed_image_list']}")
        self.assertTrue(result["complete"] and result["passed"] and result["exit_code"] == 0,
                        detail)
        self.assertTrue(row["passed"], detail)


class GeneratedEANUPCQualityTests(_QualityCase, unittest.TestCase):
    def test_ean_13(self):
        self.check_type("EAN_13")

    def test_ean_8(self):
        self.check_type("EAN_8")

    def test_upc_a(self):
        self.check_type("UPC_A")

    def test_upc_e(self):
        self.check_type("UPC_E")


class GeneratedLinearQualityTests(_QualityCase, unittest.TestCase):
    def test_code_128(self):
        self.check_type("CODE_128")

    def test_code_39(self):
        self.check_type("CODE_39")

    def test_code_93(self):
        self.check_type("CODE_93")

    def test_itf(self):
        self.check_type("ITF")

    def test_itf_14(self):
        self.check_type("ITF_14")


class GeneratedQRQualityTests(_QualityCase, unittest.TestCase):
    def test_qr_code_frozen_1000(self):
        self.check_type("QR_CODE")

class GeneratedDataMatrixQualityTests(_QualityCase, unittest.TestCase):
    def test_data_matrix_frozen_1000(self):
        self.check_type("DATA_MATRIX")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-root", type=Path, required=True)
    parser.add_argument("--build-proof", type=Path, required=True)
    parser.add_argument("--consumer-commands", type=Path, required=True)
    parser.add_argument("--backend", choices=quality.MODES, default="rust")
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    options = parser.parse_args(argv)
    for name in ("cache_root", "data_root", "source_root"):
        if not getattr(options, name).is_dir():
            parser.error(f"--{name.replace('_', '-')} must name an existing historical directory")
    for name in ("build_proof", "consumer_commands"):
        if not getattr(options, name).is_file():
            parser.error(f"--{name.replace('_', '-')} must name an existing prepared receipt")
    import prepare_consumers
    prepare_consumers.authenticate_inputs(options.consumer_commands, options.build_proof,
                                         required_targets=(options.backend,))
    for kind in (*quality._selection(("all",)), "QR_CODE", "DATA_MATRIX"):
        quality.ensure_dataset(kind, quality.measurement_count((kind,)), cache_root=options.cache_root)
    suite = unittest.TestSuite()
    for case in (CohortCacheTests, HistoricalDataMatrixTests, GeneratedEANUPCQualityTests,
                 GeneratedLinearQualityTests, GeneratedQRQualityTests, GeneratedDataMatrixQualityTests):
        case.options = options
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(case))
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
