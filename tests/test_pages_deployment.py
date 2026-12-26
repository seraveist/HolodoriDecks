import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[1] / 'scripts/ensure-pages-deployment.py'
spec = importlib.util.spec_from_file_location('pages_deployment_test', path)
deployment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deployment)


@pytest.mark.parametrize('live,states,allow,expected', [
    (None, [], True, 'unobservable'), ('old', [], False, 'behind'),
    ('current', [], True, 'verify'), ('old', [], True, 'deploy'),
    ('current', ['success'], True, 'verify'), ('old', ['success'], True, 'propagating'),
    ('old', ['pending'], True, 'pending'), ('old', ['failure'], True, 'reconcile'),
    ('old', ['in_progress'], False, 'pending'), ('old', ['unrecognized'], True, 'reconcile')])
def test_recovery_never_writes(live, states, allow, expected):
    assert deployment.plan('current', live, states, requested='current', allow_submit=allow) == expected
    assert deployment.plan('new', live, states, requested='current', allow_submit=allow) == 'superseded'


def test_unknown_observation_cannot_retrigger_pages():
    calls = []
    def get(path):
        calls.append(path)
        if path.endswith('commits/main'):
            return {'sha': 'a' * 40}
        assert '/deployments?' in path
        return []
    assert deployment.inspect('owner/repo', 'a' * 40, True, api=get, observe=lambda: None) == 'unobservable'
    assert len(calls) == 2
