import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[1] / 'scripts/ensure-pages-deployment.py'
spec = importlib.util.spec_from_file_location('pages_deployment_test', path)
deployment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deployment)


def run(sha='current', *, status='completed', conclusion='success', updated='2026-12-16T01:00:00Z', id=10):
    return dict(id=id, head_sha=sha, status=status, conclusion=conclusion, updated_at=updated)


@pytest.mark.parametrize('live,pages,releases,reason,post', [
    (None, [], [], 'deployment-needed', 'actions/workflows/pages.yml/dispatches'),
    ('current', [], [], 'deployment-needed', 'actions/workflows/pages.yml/dispatches'),
    ('old', [run()], [], 'deployment-needed', 'actions/workflows/pages.yml/dispatches'),
    ('current', [run(conclusion='failure')], [], 'smoke-retry', 'actions/runs/10/rerun-failed-jobs'),
    ('old', [run(status='queued', conclusion=None)], [], 'deployment-active', None),
    ('current', [run()], [run(id=20)], 'already-deployed', None),
    ('current', [run()], [run(id=20, conclusion='failure')], 'release-retry', 'actions/runs/20/rerun-failed-jobs'),
    ('current', [run()], [run(id=20, status='in_progress')], 'release-active', None),
    ('current', [run(updated='2026-12-16T02:00:00Z')], [], 'release-pending', None),
    ('current', [run()], [], 'release-trigger-retry', 'actions/jobs/30/rerun'),
    ('old', [run('old', status='queued')], [], 'deployment-needed', 'actions/workflows/pages.yml/dispatches'),
])
def test_recovery_checks_smoke_and_release_without_redeploying_healthy_bytes(live, pages, releases, reason, post):
    calls = []
    def api(path, *, method='GET', payload=None):
        calls.append((path, method, payload))
        if method == 'POST': return None
        if path.endswith('commits/main'): return {'sha': 'current'}
        if '/workflows/pages.yml/' in path: return {'workflow_runs': pages}
        if '/workflows/release.yml/' in path: return {'workflow_runs': releases}
        if path.endswith('/jobs'): return {'jobs': [{'id': 30, 'name': 'smoke', 'conclusion': 'success'}]}
        pytest.fail(path)
    result = deployment.ensure_pages_deployment('owner/repo', api=api, observe=lambda: live,
        now=datetime(2026, 12, 16, 2, 1, tzinfo=timezone.utc))
    assert result['reason'] == reason
    assert result['dispatched'] == bool(post)
    writes = [call for call in calls if call[1] == 'POST']
    assert len(writes) == bool(post)
    if post: assert writes[0][0] == 'repos/owner/repo/' + post
    if post and not post.endswith('dispatches'): assert writes[0][2] is None
