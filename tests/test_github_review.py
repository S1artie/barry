# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline manual consumer selection and tagged deployment authorization."""
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

from github_review import authorize, review_history
from github_sdk_plan import plan, request_bytes


REPOSITORY = 'owner/repo'
SHA = 'a' * 40
PIN = 'b' * 64
TAG = 'v1.1.3'
DISPATCH = dict(GITHUB_REPOSITORY=REPOSITORY, GITHUB_REF='refs/tags/' + TAG, GITHUB_REF_PROTECTED='true',
                GITHUB_SHA=SHA, GITHUB_RUN_ID='246', GITHUB_RUN_ATTEMPT='1', PRODUCER_RUN='123',
                RELEASE='1.1.3', PIN=PIN)


class Actions:
    """Two same-commit runs, one waiting for review. Only read endpoints exist."""

    def __init__(self):
        repo = dict(full_name=REPOSITORY)
        self.producer = dict(id=123, run_attempt=3, repository=repo, head_repository=repo, head_branch=TAG,
                             head_sha=SHA, event='push', path='.github/workflows/docker-build.yml',
                             status='waiting', conclusion=None, actor=dict(id=7), triggering_actor=dict(id=8))
        self.documents = {'actions/runs/123': self.producer}

    def get(self, path):
        return self.documents[path]

    def pages(self, path):
        return iter(self.documents[path])


class ConsumerSelectionTests(unittest.TestCase):
    def test_exact_download_per_consumer_for_release_and_both_snapshot_verdicts(self):
        hosts = {'linux-x86_64', 'linux-arm64', 'macos-x86_64', 'macos-arm64', 'windows-x86_64', 'windows-arm64'}
        expected = {}

        def select(hosts, hardware, routes):
            for host in hosts:
                for route in routes.split():
                    expected[host, hardware, route] = route.split('-')[0]

        select(hosts, 'desktop', 'native rust java python flutter-desktop')
        for host in ('linux-x86_64', 'linux-arm64', 'macos-arm64'):
            for route in ('python-source-host', 'python-source-wheels'):
                expected[host, 'desktop', route] = 'python-source'
        select(['macos-arm64', 'macos-x86_64'], 'simulator', 'ios xcframework')
        select(['linux-x86_64', 'macos-arm64', 'windows-x86_64'], 'studio', 'android-studio java-studio')
        for hardware in ('art-arm64-v8a-4096', 'art-arm64-v8a-16384', 'art-x86_64-4096', 'art-x86_64-16384'):
            select(['linux-x86_64'], hardware, 'android android-kotlin android-prefab android-camera java-android java-private')
        select(['linux-x86_64'], 'android-arm64', 'flutter-android')
        select(['macos-arm64'], 'simulator', 'flutter-ios')
        select(['linux-x86_64'], 'browser', 'wasm flutter-web-js flutter-web-wasm')

        for suffix in ('', '-202612231345-aaaaaaa', '-202612231345-aaaaaaa-testsFailed'):
            with self.subTest(suffix=suffix):
                api = Actions()
                release = '1.1.3' + suffix
                env = dict(DISPATCH, RELEASE=release)
                if suffix:
                    api.producer.update(status='completed', head_branch='main', event='workflow_dispatch',
                                        conclusion='failure' if suffix.endswith('testsFailed') else 'success')
                    env.update(GITHUB_REF='refs/heads/main', GITHUB_REF_PROTECTED='false', GITHUB_SHA='c' * 40)
                rows = plan(api, env)['targets']
                self.assertCountEqual([(r['host'], r['hardware'], r['route']) for r in rows], expected.keys())
                for row in rows:
                    package = expected[row['host'], row['hardware'], row['route']]
                    extension = '.zip' if package == 'xcframework' else '.tar.zst'
                    self.assertEqual(row['archive'], f'barry-{package}-{release}{extension}')

    def test_rejects_malformed_selectors_and_unprotected_plain_dispatch(self):
        api = Actions()
        for field, values in (
                ('PIN', ['', PIN[:-1], PIN.upper(), PIN + '\n', 'x' * 64]),
                ('RELEASE', ['v1.1.3', '1.1.03', '1.1', '1.1.3-', '1.1.3-testsFailed', '1.1.3-202612231345',
                             '1.1.3-202612231345-AAAAAAA', '1.1.3-202612231345-aaaaaaa-failed', '../1.1.3']),
                ('PRODUCER_RUN', ['0', '0123', '123/attempts/1']), ('GITHUB_REF_PROTECTED', ['false']),
                ('GITHUB_REF', ['refs/heads/' + TAG, 'refs/tags/v1.1.2']), ('GITHUB_SHA', ['c' * 40])):
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    plan(api, dict(DISPATCH, **{field: value}))


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        api = self.api = Actions()
        self.candidate = dict(repository=REPOSITORY, run_id=123, attempt=3, sha=SHA, version='1.1.3', tag=TAG, pin=PIN)
        self.request = plan(api, DISPATCH)
        self.sdk = dict(api.producer, id=246, run_attempt=1, event='workflow_dispatch', status='completed',
                        conclusion='success', path='.github/workflows/sdk-acceptance.yml')
        self.required = dict(type='required_reviewers', prevent_self_review=True,
                             reviewers=[dict(type='User', reviewer=dict(id=9))])
        target = dict(id=567, name='github-release')
        self.environment = dict(target, protection_rules=[self.required],
                                deployment_branch_policy=dict(protected_branches=False, custom_branch_policies=True))
        self.policies = dict(total_count=1, branch_policies=[dict(type='tag', name='v*.*.*')])
        self.review = dict(environments=[target], state='approved', user=dict(id=9, type='User'),
                           comment='clearance=approved producer=123/3 sdk=246/1')
        self.history = [dict(self.review, comment='clearance=approved producer=123/1 sdk=246/1'),
                        dict(self.review, state='rejected', comment='earlier attempt')]
        consumers = ['acceptance-{host}-{hardware}-{route}'.format(**row) for row in self.request['targets']]
        self.jobs = [dict(name=name, run_id=246, run_attempt=1, head_sha=SHA, status='completed', conclusion='success')
                     for name in ['plan', 'gate', *consumers]]
        self.artifacts = [self.evidence(self.request)] + [dict(name=name, expired=False, size_in_bytes=450)
                                                        for name in consumers]
        api.documents.update({
            'actions/runs/123/approvals': self.history,
            'environments/github-release': self.environment,
            'environments/github-release/deployment-branch-policies': self.policies,
            'actions/runs/246': self.sdk,
            'actions/runs/246/attempts/1/jobs': self.jobs,
            'actions/runs/246/artifacts': self.artifacts,
        })
        self.previous = review_history(api, 123)
        self.history.reverse()
        self.history.insert(1, self.review)
        api.producer['status'] = 'in_progress'

    @staticmethod
    def evidence(data):
        raw = request_bytes(data)
        return dict(name='requested.json', size_in_bytes=len(raw), expired=False,
                    digest='sha256:' + hashlib.sha256(raw).hexdigest())

    def check_denied(self, record, **changes):
        with patch.dict(record, changes), self.assertRaises(ValueError):
            authorize(self.api, self.candidate, self.previous)

    def test_must_add_just_one_new_review_regardless_of_history_order(self):
        authorize(self.api, self.candidate, self.previous)
        stale = review_history(self.api, 123)
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, stale)
        self.history.append(dict(self.review))
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, stale)
        self.history.pop()
        self.history.pop(0)
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, self.previous)
        self.history.clear()
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, self.previous)

    def test_no_bypass_or_implicit_clearance(self):
        for state in ('pending', 'rejected', 'cancelled', 'expired', 'bypassed'):
            with self.subTest(state=state):
                self.check_denied(self.review, state=state)
        for comment in ('', 'approve', 'sdk=246/1', 'clearance=denied producer=123/3 sdk=246/1',
                        'clearance=approved producer=123/2 sdk=246/1', 'clearance=approved producer=123/3 sdk=246/0',
                        'clearance=approved producer=123/3 sdk=246/1\nnot cleared'):
            with self.subTest(comment=comment):
                self.check_denied(self.review, comment=comment)
        self.check_denied(self.review, environments=[])
        self.check_denied(self.review, environments=[dict(name='other', id=567)])
        self.check_denied(self.review, environments=[dict(name='github-release', id=568)])
        self.check_denied(self.review, user=dict(type='Bot', id=9))
        self.check_denied(self.review, user=dict(type='User', id=10))

    def test_authorization_requires_active_protection_and_obeys_self_review_setting(self):
        self.check_denied(self.environment, protection_rules=[])
        self.check_denied(self.environment, can_admins_bypass=True)
        self.check_denied(self.environment, deployment_branch_policy=None)
        self.check_denied(self.policies, total_count=2)
        self.check_denied(self.policies, branch_policies=[dict(type='branch', name='v*.*.*')])
        self.check_denied(self.policies, branch_policies=[dict(type='tag', name='*')])
        self.check_denied(self.required, reviewers=[])
        self.check_denied(self.required, reviewers=[dict(type='Team', reviewer=dict(id=9))])
        for actor in ('actor', 'triggering_actor'):
            with self.subTest(actor=actor):
                self.check_denied(self.api.producer, **{actor: dict(id=9)})
        self.api.producer['actor'] = dict(id=9)
        self.required['prevent_self_review'] = False
        authorize(self.api, self.candidate, self.previous)

    def test_only_the_active_producer_and_current_successful_tag_dispatch_qualify(self):
        for run in (self.api.producer, self.sdk):
            for field, value in (('repository', dict(full_name='fork/repo')), ('head_repository', dict(full_name='fork/repo')),
                                 ('head_sha', 'c' * 40), ('head_branch', 'main'), ('path', '.github/workflows/other.yml'),
                                 ('id', 888), ('event', 'pull_request'), ('run_attempt', 2), ('status', 'waiting'),
                                 ('conclusion', 'cancelled'), ('conclusion', 'timed_out'), ('conclusion', 'failure')):
                with self.subTest(run=run['id'], field=field, value=value):
                    self.check_denied(run, **{field: value})

    def test_incomplete_gate_matrix_or_missing_independent_evidence_blocks_release(self):
        for job in self.jobs[:3]:
            with self.subTest(name=job['name']):
                self.check_denied(job, conclusion='skipped')
                self.check_denied(job, status='in_progress')
                self.check_denied(job, run_attempt=2)
                self.check_denied(job, name='unrelated')
        for item in self.artifacts[:2]:
            self.check_denied(item, expired=True)
            self.check_denied(item, size_in_bytes=0)
        for path, rows in (('actions/runs/246/attempts/1/jobs', self.jobs), ('actions/runs/246/artifacts', self.artifacts)):
            for changed in (rows[1:], rows[:1] + rows[2:], rows[:-1], rows + rows[:1]):
                with self.subTest(path=path, count=len(changed)):
                    self.check_denied(self.api.documents, **{path: changed})

    def test_request_must_attest_exact_producer_attempt_pin_and_downloads(self):
        for field, value in (('producer_run_id', 124), ('producer_attempt', 2), ('producer_sha', 'c' * 40),
                             ('release', '1.1.2'), ('release', '1.1.3-202612231345-aaaaaaa-testsFailed'),
                             ('checksums_sha256', 'd' * 64), ('sdk_run_id', 245), ('sdk_attempt', 2),
                             ('sdk_ref', 'refs/heads/' + TAG), ('targets', self.request['targets'][:-1])):
            with self.subTest(field=field):
                altered = dict(self.request, **{field: value})
                self.check_denied(self.artifacts[0], **self.evidence(altered))
        self.check_denied(self.artifacts[0], digest=None)
