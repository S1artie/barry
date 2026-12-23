# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Read-only deployment and detached acceptance checks for a tagged run."""
import hashlib
import json
import re

import github_sdk_plan as sdk


_ENVIRONMENT = 'github-release'


def _reviews(api, run_id):
    reviews = api.get(f'actions/runs/{run_id}/approvals')
    if not isinstance(reviews, list) or not all(isinstance(item, dict) for item in reviews):
        raise ValueError('Missing deployment review history')
    return reviews


def _digest(reviews):
    # GitHub reports neither an attempt nor a timestamp for a deployment
    # review. Compare the entire multiset, not the position of the last row.
    rows = sorted(json.dumps(item, sort_keys=True, separators=(',', ':')) for item in reviews)
    return hashlib.sha256('\n'.join(rows).encode('ascii')).hexdigest()


def review_history(api, run_id: int) -> str:
    """Capture before the job referencing the protected environment can start."""
    return _digest(_reviews(api, run_id))


def _fresh_review(api, candidate, previous):
    run_id = candidate['run_id']
    reviews = _reviews(api, run_id)
    pattern = rf"clearance=approved producer={run_id}/{candidate['attempt']} sdk=([1-9][0-9]*)/([1-9][0-9]*)"
    matches = [(review, match) for review in reviews if (match := re.fullmatch(pattern, review['comment']))]
    if len(matches) != 1:
        raise ValueError('Expected one explicit clearance with the current producer and SDK attempts')
    review, match = matches[0]
    if review['state'] != 'approved' or _digest(item for item in reviews if item is not review) != previous:
        raise ValueError('Expected a fresh approval and otherwise unchanged deployment review history')
    return review, int(match[1]), int(match[2])


def _require_reviewer(api, review, producer):
    path = f'environments/{_ENVIRONMENT}'
    environment = api.get(path)
    targets = review['environments']
    if (environment['name'] != _ENVIRONMENT or len(targets) != 1 or targets[0]['name'] != _ENVIRONMENT
            or type(environment['id']) is not int or environment['id'] <= 0 or targets[0]['id'] != environment['id']):
        raise ValueError('Approval is not for the active github-release environment')

    # Not part of the documented REST response on all installations. Disabling
    # bypass is also mandatory before setting the environment readiness flag.
    if environment.get('can_admins_bypass', False) is not False:
        raise ValueError('Disable administrator bypass on github-release')
    policy = environment['deployment_branch_policy']
    branches = api.get(f'{path}/deployment-branch-policies')
    rules = branches['branch_policies']
    if (policy['protected_branches'] is not False or policy['custom_branch_policies'] is not True
            or branches['total_count'] != 1 or len(rules) != 1
            or rules[0]['type'] != 'tag' or rules[0]['name'] != 'v*.*.*'):
        raise ValueError('Restrict github-release deployments to v*.*.* tags')

    required = [rule for rule in environment['protection_rules'] if rule['type'] == 'required_reviewers']
    user = review['user']
    if (len(required) != 1 or user['type'] != 'User' or type(user['id']) is not int or user['id'] < 1
            or not any(item['type'] == 'User' and item['reviewer']['id'] == user['id']
                       for item in required[0]['reviewers'])):
        raise ValueError('Approval must come from an individually required github-release reviewer')
    if required[0]['prevent_self_review'] is not False and user['id'] in (
            producer['actor']['id'], producer['triggering_actor']['id']):
        raise ValueError('Self-review is disabled for this deployment')


def _require_sdk(api, candidate, producer, run_id, attempt):
    path = f'actions/runs/{run_id}'
    run = api.get(path)
    repository = candidate['repository']
    if (run['id'] != run_id or run['run_attempt'] != attempt or run['event'] != 'workflow_dispatch'
            or run['path'] != '.github/workflows/sdk-acceptance.yml'
            or run['repository']['full_name'] != repository or run['head_repository']['full_name'] != repository
            or run['head_sha'] != candidate['sha'] or run['head_branch'] not in (None, candidate['tag'])
            or run['status'] != 'completed' or run['conclusion'] != 'success'):
        raise ValueError('Expected the successful tagged SDK acceptance run and attempt')

    request = sdk.request(repository, producer, candidate['version'], candidate['pin'],
                          'refs/tags/' + candidate['tag'], run_id, attempt)
    consumers = {'acceptance-{host}-{hardware}-{route}'.format(**row) for row in request['targets']}
    jobs = consumers | {'plan', 'gate'}
    for job in api.pages(f'{path}/attempts/{attempt}/jobs'):
        if (job['name'] not in jobs or job['run_id'] != run_id or job['run_attempt'] != attempt
                or job['head_sha'] != candidate['sha'] or job['status'] != 'completed'
                or job['conclusion'] != 'success'):
            raise ValueError('Unsuccessful or unexpected SDK acceptance job')
        jobs.remove(job['name'])
    if jobs:
        raise ValueError('Missing SDK acceptance jobs: ' + ', '.join(sorted(jobs)))

    artifacts = consumers | {'requested.json'}
    for artifact in api.pages(f'{path}/artifacts'):
        name = artifact['name']
        if name not in artifacts or artifact['expired'] is not False or artifact['size_in_bytes'] <= 0:
            raise ValueError('Expired, empty or unexpected SDK evidence')
        artifacts.remove(name)
        if name == 'requested.json':
            expected = sdk.request_bytes(request)
            if (artifact['size_in_bytes'] != len(expected)
                    or artifact['digest'] != 'sha256:' + hashlib.sha256(expected).hexdigest()):
                raise ValueError('SDK request does not match the reviewed producer, pin and target inventory')
    if artifacts:
        raise ValueError('Missing SDK evidence: ' + ', '.join(sorted(artifacts)))


def authorize(api, candidate: dict, previous: str) -> None:
    """Require fresh deployment consent and complete evidence for these bytes."""
    try:
        producer = sdk.producer_run(api, candidate['repository'], candidate['run_id'])
        sdk.require_tag(producer, candidate['repository'], candidate['tag'], candidate['sha'])
        if producer['run_attempt'] != candidate['attempt'] or producer['status'] != 'in_progress':
            raise ValueError('Producer attempt is no longer active')
        review, sdk_id, attempt = _fresh_review(api, candidate, previous)
        _require_reviewer(api, review, producer)
        _require_sdk(api, candidate, producer, sdk_id, attempt)
    except (KeyError, TypeError) as error:
        raise ValueError('Incomplete deployment review or SDK acceptance evidence') from error
