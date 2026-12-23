# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Read-only deployment authorization for the active tagged Docker run."""
import hashlib
import json

from github_api import producer_run, require_tag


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


def clearance_comment(candidate):
    return f"clearance=approved producer={candidate['run_id']}/{candidate['attempt']}"


def _fresh_review(api, candidate, previous):
    reviews = _reviews(api, candidate['run_id'])
    expected = clearance_comment(candidate)
    matches = [review for review in reviews if review['comment'] == expected]
    if len(matches) != 1:
        raise ValueError('Expected one explicit clearance for the current producer attempt')
    review = matches[0]
    if review['state'] != 'approved' or _digest(item for item in reviews if item is not review) != previous:
        raise ValueError('Expected a fresh approval and otherwise unchanged deployment review history')
    return review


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


def authorize(api, candidate: dict, previous: str) -> None:
    """Require fresh deployment consent for this exact producer attempt."""
    try:
        producer = producer_run(api, candidate['repository'], candidate['run_id'])
        require_tag(producer, candidate['repository'], candidate['tag'], candidate['sha'])
        if producer['run_attempt'] != candidate['attempt'] or producer['status'] != 'in_progress':
            raise ValueError('Producer attempt is no longer active')
        review = _fresh_review(api, candidate, previous)
        _require_reviewer(api, review, producer)
    except (KeyError, TypeError) as error:
        raise ValueError('Incomplete producer or deployment review evidence') from error
