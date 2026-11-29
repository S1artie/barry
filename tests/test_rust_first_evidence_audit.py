# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent audit policy boundaries; no decoder execution or cohort generation."""
from copy import deepcopy
from pathlib import Path
import sys
import hashlib
import json
import tempfile
from unittest.mock import patch
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import rust_first_evidence_audit as audit

QUAD = [0., 0., 100., 0., 100., 100., 0., 100.]


def record(text='A', kind='CODE_93', corners=QUAD):
    return {'text': text, 'symbology': kind, 'corners': list(corners),
            'left': 0, 'top': 0, 'right': 100, 'bottom': 100,
            'fit_error': 0., 'votes': 2, 'scanlines': 2,
            'qr_info': None, 'data_matrix_info': None}


def raw(barcodes=None, **options):
    return dict({'barcodes': [record()] if barcodes is None else barcodes,
                 'elapsed_ms': 500., 'outer_elapsed_ms': 500.,
                 'complete': True, 'stop_reason': 'complete', 'error': None}, **options)


class IndependentRawPolicyTests(unittest.TestCase):
    def grade(self, row, references=None, kind='CODE_93'):
        return audit.independent_grade(row, references or [{'value': 'A', 'corners': QUAD}], kind)

    def test_raw_observations_override_forged_grade_and_expected_fields(self):
        row = raw(success=False, status='not_run', expected='forged', matches=[])
        self.assertTrue(self.grade(row)['success'])
        row['barcodes'][0]['text'] = 'wrong'
        row.update(success=True, status='success')
        self.assertEqual(self.grade(row)['status'], 'payload_mismatch')

    def test_both_clock_boundaries_and_non_deadline_finished_partials(self):
        self.assertTrue(self.grade(raw())['success'])
        for clock in ('elapsed_ms', 'outer_elapsed_ms'):
            row = raw()
            row[clock] = 500.000001
            self.assertEqual(self.grade(row)['status'], 'over_budget')
            for invalid in (None, True, float('nan'), -1):
                row[clock] = invalid
                with self.subTest(clock=clock, invalid=invalid), self.assertRaises(audit.AuditError):
                    self.grade(row)
        self.assertEqual(self.grade(raw(complete=False, stop_reason='deadline'))['status'], 'deadline')
        for reason in ('region_limit', 'work_limit'):
            self.assertTrue(self.grade(raw(complete=False, stop_reason=reason))['success'])

    def test_exact_body_polygon_boundary_and_multiplicity_not_bounds(self):
        row = raw()
        row['barcodes'][0]['corners'] = [0., 0., 80., 0., 80., 100., 0., 100.]
        self.assertTrue(self.grade(row)['success'])
        row['barcodes'][0]['corners'][2] = 79.999
        row['barcodes'][0]['corners'][4] = 79.999
        self.assertEqual(self.grade(row)['status'], 'geometry_mismatch')
        self.assertEqual(self.grade(raw([record(), record()]))['status'], 'payload_mismatch')

    def test_distinct_payload_three_cycle_uses_one_joint_spatial_assignment(self):
        quads = [[x, 0., x + 100., 0., x + 100., 100., x, 100.] for x in (0., 200., 400.)]
        refs = [{'value': value, 'corners': quad} for value, quad in zip('ABC', quads)]
        predictions = [record('ABC'[i], corners=quads[i]) for i in (1, 2, 0)]
        self.assertTrue(self.grade(raw(predictions), refs)['success'])
        predictions[0]['corners'], predictions[1]['corners'] = predictions[1]['corners'], predictions[0]['corners']
        self.assertEqual(self.grade(raw(predictions), refs)['status'], 'geometry_mismatch')

    def test_only_physically_identical_upca_leading_zero_ean13_alias(self):
        refs = [{'value': '123456789012', 'corners': QUAD}]
        self.assertTrue(self.grade(raw([record('0123456789012', 'EAN_13')]), refs, 'UPC_A')['success'])
        self.assertEqual(self.grade(raw([record('123456789012', 'EAN_13')]), refs, 'UPC_A')['status'], 'payload_mismatch')
        self.assertEqual(self.grade(raw([record('123456789012', 'ITF')]), refs, 'ITF_14')['status'], 'payload_mismatch')

    def test_binary_dm_exact_counted_bytes_and_metadata_not_empty_text(self):
        from test_generated_datamatrix_quality import dm_record, truth
        payload = b'\x00\xff\x80\x1d  '
        barcode = dm_record(payload)
        self.assertTrue(self.grade(raw([barcode]), [truth(payload)], 'DATA_MATRIX')['success'])
        changed = deepcopy(barcode)
        changed['data_matrix_info']['payload_bytes'][-1] = 0
        self.assertEqual(self.grade(raw([changed]), [truth(payload)], 'DATA_MATRIX')['status'], 'payload_mismatch')
        changed['data_matrix_info']['rows'] = 11
        with self.assertRaises(audit.AuditError):
            self.grade(raw([changed]), [truth(payload)], 'DATA_MATRIX')


class SharedSourceScopeTests(unittest.TestCase):
    def test_target_receipts_share_policy_not_platform_membership(self):
        import rust_build_proof
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            project_root = root / 'project'
            for name in ('tools/consumers/rust/src', 'tools/consumers/java/src/main', 'src/java/src/main',
                         'src/wasm/src', 'src/wasm/js'):
                (project_root / name).mkdir(parents=True)
            version = '0.2.0'
            (project_root / 'Cargo.toml').write_text(
                f'[workspace.package]\nversion = "{version}"\n', encoding='utf-8')
            (project_root / 'src/java/pom.xml').write_text(
                '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>'
                '<groupId>de.firehead.barry</groupId><artifactId>barry-all</artifactId>'
                f'<version>{version}</version></project>', encoding='utf-8')
            baseline = f'src/java/api/{version}.txt'
            (project_root / baseline).parent.mkdir()
            (project_root / baseline).write_text('public class de.firehead.barry.Scanner {}\n', encoding='utf-8')
            for name in ('Cargo.toml', 'src/lib.rs', 'src/ffi.rs',
                         'src/execution/native.rs', 'src/execution/arm64.rs',
                         'src/jni.rs', 'src/execution/serial.rs',
                         'src/execution/threads.rs'):
                path = project_root / 'src/rust' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            with patch.object(audit, 'ROOT', project_root), patch.object(rust_build_proof, 'ROOT', project_root):
                receipts = {}
                for target in audit.TARGETS:
                    receipts[target] = {
                        str(path.relative_to(project_root)): {'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
                        for path in rust_build_proof.source_paths((target,))
                        if path.is_file()
                    }
                native = audit.shared_core_sources(receipts['rust'])
                for target in audit.TARGETS[1:]:
                    self.assertEqual(audit.shared_core_sources(receipts[target]), native)
                for target in audit.TARGETS:
                    self.assertEqual(baseline in receipts[target], target == 'java', target)
                self.assertNotEqual(receipts['rust'], receipts['java'])
                changed = deepcopy(receipts['java'])
                changed['src/rust/src/lib.rs']['sha256'] = '0' * 64
                self.assertNotEqual(audit.shared_core_sources(changed), native)
                del changed['src/rust/src/lib.rs']
                with self.assertRaises(audit.AuditError):
                    audit.shared_core_sources(changed)


def pdf_truth(payload=b'A', variant='full'):
    return {'symbology': 'MICROPDF417' if variant == 'micro' else 'PDF417', 'value': None,
            'corners': QUAD, 'payload_bytes_hex': payload.hex(), 'variant': variant,
            'rows': 11 if variant == 'micro' else 12, 'columns': 1 if variant == 'micro' else 3,
            'ecc': None if variant == 'micro' else 2, 'ecc_codewords': 7 if variant == 'micro' else 8,
            'eci': None, 'byte_length': len(payload), 'encoding': None,
            'row_height': 2 if variant == 'micro' else 3}


def owners():
    return [{'pid': pid, 'ready': True, 'shutdown_acknowledged': True, 'shutdown_error': None,
             'reaped': True, 'exitcode': 0, 'initialization_started': 10.,
             'ready_monotonic': 11., 'initialization_seconds': 1.} for pid in (123, 124)]


class PdfIndependentTests(unittest.TestCase):
    def test_binary_bytes_metadata_and_text_are_independently_checked(self):
        from test_raw_protocol import pdf_record
        payload = b'\x00\xff\x80\x1d  '
        barcode = pdf_record(payload, has_text=False)
        truth = pdf_truth(payload)
        self.assertTrue(audit.independent_grade(raw([barcode]), [truth], 'PDF417')['success'])
        for field, value in (('payload_bytes', [0]), ('variant', 'compact'), ('rows', 14),
                             ('eci', 3)):
            changed = deepcopy(barcode)
            changed['pdf417_info'][field] = value
            if field == 'eci':
                changed['pdf417_info']['eci_controls'] = [[0, 927, 3]]
            with self.subTest(field=field):
                self.assertEqual(audit.independent_grade(raw([changed]), [truth], 'PDF417')['status'],
                                 'payload_mismatch')
        changed = deepcopy(barcode)
        changed['pdf417_info'].update(error_correction_level=3, error_correction_codewords=16)
        self.assertEqual(audit.independent_grade(raw([changed]), [truth], 'PDF417')['status'], 'payload_mismatch')
        for field, value in (('has_text', True), ('corrected_codewords', 9), ('variant', 'micro')):
            changed = deepcopy(barcode)
            changed['pdf417_info'][field] = value
            with self.subTest(field=field), self.assertRaises(audit.AuditError):
                audit.independent_grade(raw([changed]), [truth], 'PDF417')

    def test_pdf_records_do_not_weaken_legacy_generic_validator(self):
        from test_raw_protocol import pdf_record
        with self.assertRaises(audit.AuditError):
            audit.validate_barcode(pdf_record())
        with self.assertRaises(audit.AuditError):
            audit.independent_grade(raw([pdf_record()]), [{'value': 'A', 'corners': QUAD}], 'CODE_93')
        micro = pdf_record(variant='micro')
        self.assertEqual(audit.independent_grade(raw([micro]), [pdf_truth()], 'PDF417')['status'], 'payload_mismatch')

    def test_one_joint_assignment_and_exact_multiplicity(self):
        from test_raw_protocol import pdf_record
        a, b = pdf_record(b'A'), pdf_record(b'B')
        ta, tb = pdf_truth(b'A'), pdf_truth(b'B')
        b['corners'] = [x + 200 if i % 2 == 0 else x for i, x in enumerate(QUAD)]
        tb['corners'] = b['corners']
        self.assertTrue(audit.independent_grade(raw([b, a]), [ta, tb], 'PDF417')['success'])
        a['corners'], b['corners'] = b['corners'], a['corners']
        self.assertEqual(audit.independent_grade(raw([b, a]), [ta, tb], 'PDF417')['status'], 'geometry_mismatch')
        self.assertEqual(audit.independent_grade(raw([a, a]), [ta], 'PDF417')['status'], 'payload_mismatch')

    def test_macro_modes_and_strict_eci_segments_are_independent(self):
        from test_raw_protocol import pdf_record
        barcode = pdf_record(b'A')
        barcode['pdf417_info']['macro_info'] = {
            'segment_index': 0, 'file_id': 'FILE', 'last_segment': False,
            'optional_fields': [923, 1, 902, 927, 26, 12, 900, 1, 913, 255, 927, 26, 1]}
        audit.validate_pdf_barcode(barcode)
        for field in ([923, 7, 1], [923, 1, 902], [923, 0, 921], [923, 0, 928],
                      [923, 0, 927], [923, 0, 913, 256], [923, 0, 901, 899]):
            barcode['pdf417_info']['macro_info']['optional_fields'] = field
            with self.subTest(field=field), self.assertRaises(audit.AuditError):
                audit.validate_pdf_barcode(barcode)
        barcode = pdf_record(b'\xe9\xc3\xa9', has_text=False)
        barcode['text'] = 'éé'
        barcode['pdf417_info'].update(has_text=True, eci=26, eci_controls=[[0, 927, 3], [1, 927, 26]])
        audit.validate_pdf_barcode(barcode)
        barcode['pdf417_info']['eci_controls'][1][0] = 2
        with self.assertRaises(audit.AuditError):
            audit.validate_pdf_barcode(barcode)

    def test_both_clocks_inclusive_and_lifecycle_terminal_requirements(self):
        from test_raw_protocol import pdf_record
        truth = [pdf_truth()]
        self.assertTrue(audit.independent_grade(raw([pdf_record()]), truth, 'PDF417')['success'])
        for clock in ('elapsed_ms', 'outer_elapsed_ms'):
            row = raw([pdf_record()])
            row[clock] = 500.000001
            self.assertEqual(audit.independent_grade(row, truth, 'PDF417')['status'], 'over_budget')
        self.assertEqual(audit.independent_grade(raw([pdf_record()], complete=False, stop_reason='deadline'),
                                               truth, 'PDF417')['status'], 'deadline')
        audit.validate_lifecycle(owners(), 2)
        for key, value in (('exitcode', 1), ('exitcode', True), ('reaped', False),
                           ('shutdown_acknowledged', False), ('ready', False), ('initialization_seconds', 61)):
            cleanup = owners()
            cleanup[0][key] = value
            with self.subTest(key=key), self.assertRaises(audit.AuditError):
                audit.validate_lifecycle(cleanup, 2)


class FrozenReplayTests(unittest.TestCase):
    def fixture(self, root):
        root = root.resolve()
        from test_raw_protocol import pdf_record
        docs, cohorts, schedule, cases, calls = {}, [], [], {}, []
        categories = ('clean', 'clean', 'packaging', 'motion-blur', 'defocus', 'low-light',
                      'overexposure', 'jpeg-artifacts', 'uneven-light', 'combined')
        for kind in audit.PDF_TYPES:
            parent = 200 if kind in audit.TYPES[:9] else 1000
            dataset, entries, groups, parents = root / kind, [], {}, []
            for index in range(parent):
                entry = {'index': index, 'image': f'images/{index:06d}.png',
                         'reference': f'truth/{index:06d}.json', 'category': categories[index % 10]}
                entries.append(entry)
                truth = (pdf_truth(variant='micro' if kind == 'MICROPDF417' else 'full')
                         if kind in audit.PDF_TYPES[-2:] else
                         {'symbology': kind, 'value': 'A', 'corners': QUAD})
                if kind == 'DATA_MATRIX':
                    truth['payload_bytes_hex'] = '41'
                encoding = {'rows': 16, 'columns': 16 if (index // 10) % 2 == 0 else 32}
                reference = {'image': {'width': 100, 'height': 200,
                                       'normalized_sha256': hashlib.sha256(b'pixels').hexdigest()},
                             'objects': [truth], 'recipe': {'parameters': {'encoding': encoding}}}
                if kind in audit.PDF_TYPES[-2:]:
                    reference['recipe']['parameters']['pdf417_coverage'] = {
                        'role': 'binary' if index % 2 else 'controls'}
                docs[dataset / entry['reference']] = reference
                identity = kind + '/' + Path(entry['image']).name
                case = {'symbology': kind, 'index': index, 'image_id': identity, 'dataset': str(dataset),
                        'entry': entry, 'reference': reference}
                parents.append(case)
                shape = ('square' if encoding['rows'] == encoding['columns'] else 'rectangle') if kind == 'DATA_MATRIX' else ''
                groups.setdefault((entry['category'], shape), []).append(case)
            docs[dataset / 'manifest.json'] = {'entries': entries}
            if kind in ('QR_CODE', 'DATA_MATRIX'):
                indices = sorted(case['index'] for group in groups.values() for case in
                                 sorted(group, key=lambda c: (hashlib.sha256(c['image_id'].encode()).hexdigest(),
                                                            c['image_id']))[:len(group) // 5])
            else:
                indices = list(range(parent))
            cohorts.append({'symbology': kind, 'path': str(dataset), 'parent_count': parent,
                            'measurement_count': len(indices), 'selected_indices': indices})
            for index in indices:
                case = parents[index]
                cases[kind, index] = case
                schedule.append({k: case[k] for k in ('symbology', 'index', 'image_id')})
        class Gray:
            width, height = 100, 200
            def tobytes(self):
                return b'pixels'
        def load(path):
            calls.append(path)
            return Gray()
        return {'suite': audit.PDF_SUITE, 'cohorts': cohorts, 'schedule': schedule}, docs, cases, load, calls

    def test_reconstructs_all_parents_and_sparse_selection_without_producer_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            inventory, docs, expected, load, calls = self.fixture(Path(directory))
            with patch.object(audit, 'document', side_effect=lambda p, **kwargs: docs[Path(p)]), \
                    patch('barry.images.load_gray', side_effect=load):
                actual = audit.frozen_cases(inventory)
                self.assertEqual(actual, expected)
                self.assertEqual(len(calls), 5800)
                self.assertNotEqual(inventory['cohorts'][9]['selected_indices'], list(range(200)))
                damaged = deepcopy(inventory)
                damaged['schedule'][0], damaged['schedule'][1] = damaged['schedule'][1], damaged['schedule'][0]
                with self.assertRaises(audit.AuditError):
                    audit.frozen_cases(damaged)
                damaged = deepcopy(inventory)
                damaged['cohorts'][9]['selected_indices'][0] = damaged['cohorts'][9]['selected_indices'][1]
                with self.assertRaises(audit.AuditError):
                    audit.frozen_cases(damaged)

    def test_complete_4200_plus_2200_replay_and_paired_nonregression(self):
        from test_raw_protocol import pdf_record
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, _, cases, _, _ = self.fixture(root)
            baseline, final = {}, {}
            selectors = (audit.TYPES[:9], ('QR_CODE',), ('DATA_MATRIX',), ('PDF417',), ('MICROPDF417',))
            for sequence, destination, retained in ((selectors, final, False), (selectors[:3], baseline, True)):
                for selected in sequence:
                    output = root / ('baseline-' if retained else 'final-') / selected[0]
                    rows = []
                    for key, case in cases.items():
                        kind, index = key
                        if kind not in selected:
                            continue
                        barcode = (pdf_record(variant='micro' if kind == 'MICROPDF417' else 'full')
                                   if kind in audit.PDF_TYPES[-2:] else record(kind=kind))
                        if kind == 'DATA_MATRIX':
                            from test_generated_datamatrix_quality import dm_record
                            barcode = dm_record(b'A')
                        if kind == 'QR_CODE':
                            barcode.update(votes=1, scanlines=0, qr_info={
                                'version': 1, 'error_correction': 'L', 'mask': 0, 'corrected_codewords': 0,
                                'fnc1': 0, 'application_indicator': -1, 'sequence_index': -1,
                                'sequence_count': 0, 'sequence_parity': -1})
                        row = raw([barcode])
                        row.update({name: case[name] for name in ('symbology', 'index', 'image_id', 'dataset', 'entry')})
                        row.update(truth=case['reference']['objects'][0], success=True, status='success')
                        rows.append(row)
                    # This test isolates independent replay from prerequisite authentication.
                    report = {'selected_types': list(selected), 'output_dir': str(output), 'datasets': {
                        kind: {'path': str(root / kind)} for kind in selected},
                        'process_cleanup': owners(), 'peak_outstanding_calls': 2, 'per_type': {}}
                    for kind in selected:
                        count = sum(row['symbology'] == kind for row in rows)
                        clock = {'count': count, 'min': 500., 'max': 500., 'p50': 500., 'p95': 500.}
                        report['per_type'][kind] = {'successes': count, 'scheduled': count,
                                                   'statuses': {'success': count},
                                                   'api_clock_ms': clock, 'outer_clock_ms': clock}
                    with patch.object(audit, 'document', return_value=report), \
                            patch.object(audit, 'journal', return_value=rows), \
                            patch('decoding_qualification.authenticate_generated_report', return_value={}):
                        measured = audit.pdf_audit_report(output / 'summary.json', {}, cases, baseline=retained)
                        if selected[0] in audit.PDF_TYPES[-2:]:
                            self.assertEqual(measured['per_type'][selected[0]]['strata']['payload_role'], {
                                'binary': {'scheduled': 500, 'successes': 500},
                                'controls': {'scheduled': 500, 'successes': 500}})
                        destination.update(measured['rows'])
                        rows[0]['success'] = False
                        with self.assertRaises(audit.AuditError):
                            audit.pdf_audit_report(output / 'summary.json', {}, cases, baseline=retained)
                        rows[0]['success'] = True
                        rows[0]['outer_elapsed_ms'] = 500.000001
                        with self.assertRaises(audit.AuditError):
                            audit.pdf_audit_report(output / 'summary.json', {}, cases, baseline=retained)
            self.assertEqual(len(final), 4200)
            self.assertEqual(len(baseline), 2200)
            regression = {key: value for key, value in final.items() if key[0] in audit.TYPES}
            self.assertTrue(all(row['nondecreasing'] for row in audit.paired_comparison(baseline, regression).values()))
            changed = deepcopy(regression)
            key = ('CODE_93', 0)
            changed[key].update(success=False, status='over_budget', outer_elapsed_ms=501.)
            paired = audit.paired_comparison(baseline, changed)
            self.assertFalse(paired['CODE_93']['nondecreasing'])
            self.assertEqual(paired['CODE_93']['lost'][0]['image_id'], changed[key]['image_id'])
            equal_total_baseline = deepcopy(baseline)
            gained = ('CODE_93', 1)
            equal_total_baseline[gained].update(success=False, status='no_decode')
            net_equal = audit.paired_comparison(equal_total_baseline, changed)['CODE_93']
            self.assertTrue(net_equal['nondecreasing'])
            self.assertEqual([row['image_id'] for row in net_equal['gained']],
                             [changed[gained]['image_id']])
            self.assertEqual([row['image_id'] for row in net_equal['lost']],
                             [changed[key]['image_id']])
            del changed[key]
            with self.assertRaises(audit.AuditError):
                audit.paired_comparison(baseline, changed)


    def test_900_of_1000_and_180_of_200_are_independent_inclusive_floors(self):
        from test_raw_protocol import pdf_record
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, _, cases, _, _ = self.fixture(root)
            for kind, count, floor in (('PDF417', 1000, 900), ('CODE_93', 200, 180)):
                output = root / kind
                rows = []
                for (actual, index), case in cases.items():
                    if actual != kind:
                        continue
                    row = raw([pdf_record() if kind == 'PDF417' else record()])
                    row.update({k: case[k] for k in ('symbology', 'index', 'image_id', 'dataset', 'entry')})
                    row.update(truth=case['reference']['objects'][0],
                               success=index < floor, status='success' if index < floor else 'no_decode')
                    if index >= floor:
                        row['barcodes'] = []
                    rows.append(row)
                clock = {'count': count, 'min': 500., 'max': 500., 'p50': 500., 'p95': 500.}
                totals = {'scheduled': count, 'successes': floor,
                          'statuses': {'success': floor, 'no_decode': count - floor},
                          'api_clock_ms': clock, 'outer_clock_ms': clock}
                report = {'selected_types': [kind], 'output_dir': str(output),
                          'datasets': {kind: {'path': str(root / kind)}}, 'process_cleanup': owners(),
                          'peak_outstanding_calls': 2, 'per_type': {kind: totals}}
                with patch.object(audit, 'document', return_value=report), \
                        patch.object(audit, 'journal', return_value=rows), \
                        patch('decoding_qualification.authenticate_generated_report', return_value={}):
                    measured = audit.pdf_audit_report(output / 'summary.json', {}, cases)
                    self.assertTrue(measured['per_type'][kind]['passed'])
                    rows[floor - 1].update(barcodes=[], success=False, status='no_decode')
                    totals.update(successes=floor - 1, statuses={'success': floor - 1, 'no_decode': count - floor + 1})
                    measured = audit.pdf_audit_report(output / 'summary.json', {}, cases)
                    self.assertFalse(measured['per_type'][kind]['passed'])

    def test_pdf_cli_is_rust_only_and_requires_distinct_exact_report_counts(self):
        for values, count in ((['java=/one'], 1), (['rust=/one'], 5),
                              (['rust=/one'] * 5, 5), (['rust=/one'] * 3, 3)):
            with self.subTest(values=values), self.assertRaises(audit.AuditError):
                audit.scoped_assignments(values, count)
        self.assertEqual(len(audit.scoped_assignments([f'rust=/{i}' for i in range(5)], 5)), 5)


class RetainedBaselineTests(unittest.TestCase):
    def fixture(self, root, *, core=False):
        import base64
        from decoding_qualification import canonical_hash
        from rust_build_proof import digest, facts, inventory, files, ROLES
        snapshot, products = root / 'snapshot', root / 'products'
        source_data = {'native/rust/src/lib.rs': b'old recognition',
                       'tools/generated_decoding_quality.py': b'protected evaluator',
                       'native/rust/src/assets/test.bin': b'model bytes'}
        if core:
            for name in ('tools/generated_decoding_quality.py', 'tools/raw_protocol.py'):
                source = audit.ROOT / name
                source_data[name] = source.read_bytes() + b'\n# retained historical plumbing\n'
        for name, data in source_data.items():
            path = snapshot / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        products.mkdir()
        for name in ROLES['rust'].values():
            (products / name).write_bytes(name.encode())
        proof = {'schema_version': 1, 'target': 'rust',
                 'sources': {name: facts(snapshot / name) for name in source_data if '/assets/' not in name},
                 'assets': {name: facts(snapshot / name) for name in source_data if '/assets/' in name},
                 'build_snapshot': inventory(files(snapshot), snapshot),
                 'artifact_inventory': inventory(files(products), products), 'artifacts': ROLES['rust'],
                 'execution_config': {'same': True},
                 'runtime': deepcopy(audit.HISTORICAL_RUNTIME) if core else {'abi': 5},
                 'toolchains': {'files': {}, 'channel': 'test'}}
        proof['execution_identity'] = digest({
            'target': 'rust', 'sources': proof['sources'], 'assets': proof['assets'],
            'execution_config': proof['execution_config'], 'runtime': proof['runtime'],
            'tools': proof['toolchains']['files'], 'artifacts': proof['artifact_inventory']})
        proof['build_identity'] = digest(proof)
        proof_path = root / 'build.json'
        proof_path.write_text(json.dumps(proof))
        pointer = lambda p: {'path': str(p.resolve()), 'sha256': audit.checksum(p)}
        sources = {name: {'sha256': facts(snapshot / name)['sha256'], 'bytes': len(data)}
                   for name, data in source_data.items()}
        artifacts = {str(path): {'sha256': facts(path)['sha256'], 'bytes': path.stat().st_size}
                     for path in files(products)}
        commands = {'schema_version': 2, 'kind': 'rust-first-consumers',
                    'selftest_commands': {'rust': [str(products / 'barry-consumer')]},
                    'target_scope': 'rust', 'build_proof': pointer(proof_path), 'sources': sources,
                    'assets': proof['assets'], 'artifacts': artifacts,
                    'evaluation_commands': {'rust': [str(products / 'barry-consumer'), '--ready']},
                    'execution_identity': proof['execution_identity']}
        commands_path = root / 'commands.json'
        commands_path.write_text(json.dumps(commands))
        auth = {'target_scope': 'rust', 'qualification_policy': {'name': audit.PDF_SUITE},
                'fixed_inputs': {'path': '/fixed.json', 'sha256': 'a' * 64, 'schedule': []},
                'sources': sources, 'assets': proof['assets'], 'proof': proof,
                'build_proof': pointer(proof_path), 'consumer_commands': pointer(commands_path),
                'artifacts': artifacts, 'commands': commands['evaluation_commands'],
                'execution_identity': proof['execution_identity'],
                'python': 'test', 'executable': '/python', 'executable_sha256': 'b' * 64,
                'packages': {}, 'runtime': proof['runtime']}
        if core:
            from generated_decoding_quality import policy_identity
            auth['qualification_policy'] = policy_identity(audit.PDF_SUITE)
        auth['source_cohort_id'] = canonical_hash({
            'sources': sources, 'qualification_policy': auth['qualification_policy'],
            'fixed_inputs': auth['fixed_inputs']})
        auth['cohort_id'] = canonical_hash(auth)
        paths = []
        for index in range(3):
            output = root / f'report-{index}'
            output.mkdir()
            archive = {'schema_version': 2, 'models': {}, 'hash_only_nonexecution': {},
                       'files': {name: {**sources[name], 'encoding': 'base64',
                                        'content': base64.b64encode(data).decode()}
                                 for name, data in source_data.items()}}
            archived = output / 'source-snapshot.json'
            archived.write_text(json.dumps(archive))
            report = {'qualification': auth, 'output_dir': str(output),
                      'source_snapshot': {**pointer(archived), 'fixed_inputs': auth['fixed_inputs']}}
            path = output / 'summary.json'
            path.write_text(json.dumps(report))
            paths.append(path)
        final = deepcopy(auth)
        final['sources']['native/rust/src/lib.rs'] = {'sha256': 'c' * 64, 'bytes': 100}
        final['proof']['sources']['native/rust/src/lib.rs'] = {'sha256': 'c' * 64, 'size': 100}
        if core:
            final['qualification_policy'] = policy_identity(audit.CORE_SUITE)
            final['runtime'] = deepcopy(audit.CORE_RUNTIME)
            final['proof']['runtime'] = deepcopy(audit.CORE_RUNTIME)
            for name in ('tools/generated_decoding_quality.py', 'tools/raw_protocol.py'):
                source = audit.ROOT / name
                data = source.read_bytes()
                final['sources'][name] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
        return paths, proof_path, commands_path, final

    def test_historical_recognition_source_is_replayed_not_live_authenticated(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, proof, commands, final = self.fixture(Path(directory))
            with patch('decoding_qualification.authentication',
                       side_effect=AssertionError('must not authorize a stale fresh scan')):
                old = audit.retained_baseline_auth(paths, proof, commands, final)
            self.assertNotEqual(old['sources'], final['sources'])
            changed = deepcopy(final)
            changed['sources']['tools/generated_decoding_quality.py']['sha256'] = 'd' * 64
            with self.assertRaises(audit.AuditError):
                audit.retained_baseline_auth(paths, proof, commands, changed)
            (proof.parent / 'snapshot/native/rust/src/lib.rs').write_bytes(b'forged archived bytes')
            with self.assertRaises(audit.AuditError):
                audit.retained_baseline_auth(paths, proof, commands, final)

    def test_archived_source_pointer_and_prepared_commands_tamper_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, proof, commands, final = self.fixture(Path(directory))
            archived = paths[0].parent / 'source-snapshot.json'
            archived.write_text(archived.read_text() + ' ')
            with self.assertRaises(ValueError):
                audit.retained_baseline_auth(paths, proof, commands, final)
        with tempfile.TemporaryDirectory() as directory:
            paths, proof, commands, final = self.fixture(Path(directory))
            commands.write_text(commands.read_text() + ' ')
            with self.assertRaises(audit.AuditError):
                audit.retained_baseline_auth(paths, proof, commands, final)


    def test_core_policy_authorizes_only_exact_retained_runtime_tooling_transition(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, proof, commands, final = self.fixture(Path(directory), core=True)
            with patch('decoding_qualification.authentication',
                       side_effect=AssertionError('historical replay must never authorize scans')):
                old = audit.retained_baseline_auth(paths, proof, commands, final)
            self.assertEqual(old['runtime'], audit.HISTORICAL_RUNTIME)
            self.assertNotEqual(old['qualification_policy'], final['qualification_policy'])
            mutations = (
                lambda token: token['runtime'].update(abi=5),
                lambda token: token['proof']['runtime'].update(profile='other-profile'),
                lambda token: token['proof']['execution_config'].update(same=False),
                lambda token: token['proof']['toolchains'].update(channel='other'),
                lambda token: token['packages'].update(numpy={'version': 'different'}),
                lambda token: token['assets']['native/rust/src/assets/test.bin'].update(sha256='0' * 64),
                lambda token: token['sources'].update({'tools/verify_synthetic_testdata.py': {
                    'sha256': '0' * 64, 'bytes': 1}}),
                lambda token: token['qualification_policy'].update(name=audit.PDF_SUITE),
            )
            for index, mutate in enumerate(mutations):
                with self.subTest(probe=index):
                    changed = deepcopy(final)
                    mutate(changed)
                    with self.assertRaises(audit.AuditError):
                        audit.retained_baseline_auth(paths, proof, commands, changed)
            archive = paths[0].parent / 'source-snapshot.json'
            archive.write_text(archive.read_text() + ' ')
            with self.assertRaises(ValueError):
                audit.retained_baseline_auth(paths, proof, commands, final)

    def test_authenticated_tooling_bytes_cannot_change_grading(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths, proof, commands, final = self.fixture(root, core=True)
            historical = audit.retained_baseline_auth(paths, proof, commands, final)
            altered = root / 'current'
            for name in ('tools/generated_decoding_quality.py', 'tools/raw_protocol.py'):
                source = audit.ROOT / name
                data = source.read_bytes()
                if name.endswith('generated_decoding_quality.py'):
                    data = data.replace(b'BUDGET_MS = 500', b'BUDGET_MS = 501')
                destination = altered / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                final['sources'][name] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
            with patch.object(audit, 'ROOT', altered), self.assertRaises(audit.AuditError):
                audit.authenticate_grading_transition(audit.document(paths[0]), historical, final)


class CoreExecutionAuditTests(unittest.TestCase):
    def fixture(self, *, limit=8):
        allocation = {'requested_participants': limit, 'resolved_participants': limit,
                      'available_cpus': 8,
                      'hardware': {'system': 'Darwin', 'machine': 'arm64', 'release': 'test',
                                   'version': 'test', 'cpu_count': 8, 'process_cpu_count': 8,
                                   'affinity': None}}
        auth = {'target_scope': 'rust', 'qualification_policy': {'name': audit.CORE_SUITE},
                'runtime': deepcopy(audit.CORE_RUNTIME),
                'proof': {'runtime': deepcopy(audit.CORE_RUNTIME)}, 'allocation': allocation}
        execution = {'available_cpus': 8, 'participant_limit': limit, 'pool_helpers': 7,
                     'participants_used': limit, 'peak_participants': min(2, limit)}
        cleanup = owners()
        for owner in cleanup:
            owner['ready_metadata'] = {
                'ready': True, 'operation': 'scan', 'protocol_version': 2,
                'options_contract': 2, 'supported_symbologies': 8191,
                'execution': dict(execution, participants_used=0, peak_participants=0)}
        report = {'execution_profile': {
            'profile': 'shared-pool-v2', 'participants': limit, 'available_cpus': 8,
            'image_admission': 'serial-between-two-ready-owners'},
            'process_cleanup': cleanup, 'peak_outstanding_calls': 1}
        rows = [{'owner_pid': pid, 'admission_started': start, 'admission_finished': start + .5,
                 'execution': deepcopy(execution),
                 'request_options': {'budget_ms': 500, 'symbology_mask': 8191, 'max_regions': 32,
                                     'protocol_version': 2, 'options_contract': 2}}
                for pid, start in ((123, 12.), (124, 13.))]
        return report, auth, rows

    def test_serial_all_core_and_conservative_auto_are_authenticated(self):
        report, auth, rows = self.fixture()
        audit.validate_core_execution(report, auth, rows)
        report, auth, rows = self.fixture(limit=2)
        auth['allocation']['requested_participants'] = 0
        audit.validate_core_execution(report, auth, rows)

    def test_partitioned_overlapping_images_fail_even_within_cpu_capacity(self):
        report, auth, rows = self.fixture(limit=4)
        report['execution_profile'].update(
            image_admission='partitioned-between-two-ready-owners',
            owner_participants={'123': 4, '124': 4})
        rows[1].update(admission_started=12., admission_finished=12.5)
        report['peak_outstanding_calls'] = 2
        with self.assertRaisesRegex(audit.AuditError, 'one image at a time'):
            audit.validate_core_execution(report, auth, rows)

    def test_auto_rejects_all_core_receipt_without_relabeling_hardware(self):
        report, auth, rows = self.fixture(limit=8)
        auth['allocation']['requested_participants'] = 0
        with self.assertRaises(audit.AuditError):
            audit.validate_core_execution(report, auth, rows)

    def test_expired_before_search_reports_zero_actual_participation_without_success_credit(self):
        report, auth, rows = self.fixture()
        rows[0].update(complete=False, stop_reason='deadline')
        rows[0]['execution'].update(participants_used=0, peak_participants=0)
        audit.validate_core_execution(report, auth, rows)
        for complete, stop in ((True, 'complete'), (False, 'region_limit'), (True, 'deadline')):
            rows[0].update(complete=complete, stop_reason=stop)
            with self.subTest(complete=complete, stop=stop), self.assertRaises(audit.AuditError):
                audit.validate_core_execution(report, auth, rows)

    def test_each_explicit_request_option_is_required_exactly_and_typed(self):
        for name, bad in (('budget_ms', 499), ('symbology_mask', 1024), ('max_regions', 31),
                          ('protocol_version', 1), ('options_contract', 1), ('budget_ms', True)):
            with self.subTest(name=name, bad=bad):
                report, auth, rows = self.fixture()
                rows[0]['request_options'][name] = bad
                with self.assertRaises(audit.AuditError):
                    audit.validate_core_execution(report, auth, rows)
        report, auth, rows = self.fixture()
        del rows[0]['request_options']['symbology_mask']
        with self.assertRaises(audit.AuditError):
            audit.validate_core_execution(report, auth, rows)

    def test_execution_ready_hardware_runtime_and_lifecycle_tampering_fails_closed(self):
        mutations = (
            lambda r, a, rows: rows[0]['execution'].update(participant_limit=7),
            lambda r, a, rows: rows[0]['execution'].update(pool_helpers=6),
            lambda r, a, rows: rows[0]['execution'].update(participants_used=9),
            lambda r, a, rows: rows[0]['execution'].update(peak_participants=0),
            lambda r, a, rows: rows[0]['execution'].update(available_cpus=True),
            lambda r, a, rows: r['process_cleanup'][0]['ready_metadata'].update(supported_symbologies=2047),
            lambda r, a, rows: r['process_cleanup'][0]['ready_metadata'].update(protocol_version=1),
            lambda r, a, rows: r['process_cleanup'][0]['ready_metadata']['execution'].update(participants_used=1),
            lambda r, a, rows: r['process_cleanup'][0].update(exitcode=1),
            lambda r, a, rows: r['process_cleanup'][0].update(reaped=False),
            lambda r, a, rows: r['process_cleanup'][0].update(shutdown_acknowledged=False),
            lambda r, a, rows: a['allocation']['hardware'].update(process_cpu_count=4),
            lambda r, a, rows: a['allocation'].update(resolved_participants=4),
            lambda r, a, rows: a['runtime'].update(profile='owned-rust-v1'),
            lambda r, a, rows: r['execution_profile'].update(participants=4),
            lambda r, a, rows: rows[0].update(owner_pid=999),
            lambda r, a, rows: rows[1].update(owner_pid=123),
            lambda r, a, rows: rows[0].update(admission_started=10.),
            lambda r, a, rows: rows[1].update(admission_started=12.1),
            lambda r, a, rows: r.update(peak_outstanding_calls=2),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(probe=index):
                report, auth, rows = self.fixture()
                mutate(report, auth, rows)
                with self.assertRaises(audit.AuditError):
                    audit.validate_core_execution(report, auth, rows)



if __name__ == '__main__':
    unittest.main()
