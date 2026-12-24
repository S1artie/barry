# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline manual consumer selection and tagged deployment authorization."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

from github_review import authorize, review_history
from github_sdk_plan import plan


REPOSITORY = 'owner/repo'
SHA = 'a' * 40
PIN = 'b' * 64
TAG = 'v1.1.3'
DISPATCH = dict(GITHUB_REPOSITORY=REPOSITORY, GITHUB_REF='refs/tags/' + TAG, GITHUB_REF_PROTECTED='true',
                GITHUB_SHA=SHA, GITHUB_RUN_ID='246', GITHUB_RUN_ATTEMPT='1', PRODUCER_RUN='123',
                RELEASE='1.1.3', PIN=PIN)


class Actions:
    """Only the Docker producer and deployment settings exist, with no SDK run."""

    def __init__(self):
        repo = dict(full_name=REPOSITORY)
        self.producer = dict(id=123, run_attempt=3, repository=repo, head_repository=repo, head_branch=TAG,
                             head_sha=SHA, event='push', path='.github/workflows/docker-build.yml',
                             status='waiting', conclusion=None, actor=dict(id=7), triggering_actor=dict(id=8))
        self.documents = {'actions/runs/123': self.producer}

    def get(self, path):
        return self.documents[path]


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
        self.required = dict(type='required_reviewers', prevent_self_review=True,
                             reviewers=[dict(type='User', reviewer=dict(id=9))])
        target = dict(id=567, name='github-release')
        self.environment = dict(target, protection_rules=[self.required],
                                deployment_branch_policy=dict(protected_branches=False, custom_branch_policies=True))
        self.policies = dict(total_count=1, branch_policies=[dict(type='tag', name='v*.*.*')])
        self.review = dict(environments=[target], state='approved', user=dict(id=9, type='User'), comment='')
        self.history = [dict(self.review),
                        dict(self.review, state='rejected', comment='earlier attempt')]
        api.documents.update({
            'actions/runs/123/approvals': self.history,
            'environments/github-release': self.environment,
            'environments/github-release/deployment-branch-policies': self.policies,
        })
        self.previous = review_history(api, 123)
        self.history.reverse()
        self.history.insert(1, self.review)
        api.producer['status'] = 'in_progress'

    def check_denied(self, record, **changes):
        with patch.dict(record, changes), self.assertRaises(ValueError):
            authorize(self.api, self.candidate, self.previous)

    def test_first_approval_needs_no_comment_or_special_text(self):
        self.history.clear()
        previous = review_history(self.api, 123)
        self.history.append(self.review)
        for comment in ('', 'Reviewed the downloads', None):
            with self.subTest(comment=comment), patch.dict(self.review, comment=comment):
                authorize(self.api, self.candidate, previous)
        del self.review['comment']
        authorize(self.api, self.candidate, previous)

    def test_one_identical_new_approval_counts_regardless_of_history_order(self):
        authorize(self.api, self.candidate, self.previous)
        stale = review_history(self.api, 123)
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, stale)
        self.history.append(dict(self.review))
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, self.previous)
        self.history.pop()
        self.check_denied(self.history[0], comment='edited prior review')
        self.history.pop(0)
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, self.previous)
        self.history.clear()
        with self.assertRaises(ValueError):
            authorize(self.api, self.candidate, self.previous)

    def test_no_bypass_or_authorization_by_comment(self):
        for state in ('pending', 'rejected', 'cancelled', 'expired', 'bypassed'):
            with self.subTest(state=state):
                self.check_denied(self.review, state=state, comment='approved')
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

    def test_only_the_active_tagged_producer_qualifies(self):
        for field, value in (('repository', dict(full_name='fork/repo')), ('head_repository', dict(full_name='fork/repo')),
                             ('head_sha', 'c' * 40), ('head_branch', 'main'), ('path', '.github/workflows/other.yml'),
                             ('id', 888), ('event', 'pull_request'), ('run_attempt', 2), ('status', 'waiting'),
                             ('conclusion', 'cancelled'), ('conclusion', 'timed_out'), ('conclusion', 'failure')):
            with self.subTest(field=field, value=value):
                self.check_denied(self.api.producer, **{field: value})
