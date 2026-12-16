"""Publication races and incomplete upstream snapshots must fail before writes."""
import base64
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

from holodori_decksim import master_source, sync

ROOT = Path(__file__).resolve().parents[1]
HEAD, BASE = "a" * 40, "b" * 40


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


publisher, planner = load("sync-pr"), load("plan-master-sync")


@pytest.mark.parametrize("mutation", [None, "version", "success", "contract", "locales", "schema", "state", "app", "counts", "duplicate", "report_locales"])
def test_publication_metadata_is_verified_before_any_descriptor_or_chart_fetch(monkeypatch, mutation):
    manifest = {"schemaVersion": 1, "masterVersion": "c" * 64, "languages": ["kor", "eng", "jpn"]}
    manifest.update(app={"versionCode": 100}, files=[{"path": "tables/Card.json", "rows": 1}],
                    databases={"packs": 1, "tables": 1, "rows": 1})
    report = {"schemaVersion": 1, "state": "completed", "success": True, "masterVersion": "c" * 64,
              "inputs": {"contractRevision": HEAD}, "app": {"versionCode": 100},
              "languages": list(manifest["languages"]), "outputs": dict(manifest["databases"])}
    if mutation == "version":
        report["masterVersion"] = "d" * 64
    elif mutation == "success":
        report["success"] = "true"
    elif mutation == "contract":
        report["inputs"]["contractRevision"] = "main"
    elif mutation == "locales":
        manifest["languages"].remove("kor")
    if mutation == "schema": report["schemaVersion"] = 999
    if mutation == "state": report["state"] = "failed"
    if mutation == "app": report["app"]["versionCode"] = 101
    if mutation == "counts": report["outputs"]["rows"] = 999
    if mutation == "duplicate": manifest["files"] *= 2
    if mutation == "report_locales": report["languages"] = ["kor"]
    reads = []
    def read(repository, commit, path):
        reads.append((commit, path))
        return json.dumps({"manifest.json": manifest, "report.json": report}[path]).encode()
    monkeypatch.setattr(master_source, "read_source", read)
    if mutation:
        with pytest.raises(ValueError):
            master_source.snapshot_metadata(HEAD)
    else:
        assert master_source.snapshot_metadata(HEAD) == (manifest, report)
    assert reads == [(HEAD, "manifest.json"), (HEAD, "report.json")]


@pytest.mark.parametrize("lightweight,current,expected", [(True, HEAD, False), (True, BASE, True), (False, HEAD, True)])
def test_planner_validates_one_immutable_commit_even_for_no_change(lightweight, current, expected):
    checked = []
    def validate(commit):
        checked.append(commit)
        return {"masterVersion": "c" * 64}, {}
    result = planner.plan({"repository": master_source.DATABASE_REPOSITORY, "ref": "main", "commit": current},
                          lightweight=lightweight, resolve=lambda: HEAD, validate=validate)
    assert result["run_sync"] is expected and result["upstream_commit"] == HEAD
    assert checked == [HEAD]


def test_preflight_mismatch_never_produces_a_runnable_plan():
    def reject(commit):
        raise ValueError("Android master/report version mismatch")
    with pytest.raises(ValueError, match="version mismatch"):
        planner.plan({"repository": master_source.DATABASE_REPOSITORY, "ref": "main", "commit": HEAD},
                     lightweight=True, resolve=lambda: HEAD, validate=reject)


def test_explicit_snapshot_never_resolves_a_new_head(monkeypatch):
    monkeypatch.setattr(sync, "_resolve_head_commit", lambda *args: pytest.fail("moving head read"))
    class Captured(Exception):
        pass
    def capture(commit):
        assert commit == HEAD
        raise Captured
    monkeypatch.setattr(sync, "AndroidMaster", capture)
    with pytest.raises(Captured):
        sync._resolve_snapshot(commit=HEAD)
    with pytest.raises(ValueError):
        sync._resolve_snapshot(commit=HEAD, pinned=True)


@pytest.mark.parametrize("failure", [None, "checkout", "pr_head", "base_branch", "closed", "advanced_main", "merge_command", "unmerged"])
def test_merge_only_certifies_and_merges_the_validated_head_and_base(failure):
    calls = []
    def run(*args):
        calls.append(args)
        if args == ("git", "rev-parse", "HEAD"):
            return BASE if failure == "checkout" else HEAD
        if args == ("git", "rev-parse", "HEAD^"):
            return BASE
        if args[-1] == "headRefOid,baseRefName,state":
            return json.dumps({"headRefOid": BASE if failure == "pr_head" else HEAD,
                               "baseRefName": "other" if failure == "base_branch" else "main",
                               "state": "CLOSED" if failure == "closed" else "OPEN"})
        if "repos/owner/repo/commits/main" in args:
            return HEAD if failure == "advanced_main" else BASE
        if args[:3] == ("gh", "pr", "merge") and failure == "merge_command":
            raise subprocess.CalledProcessError(1, args)
        if args[-1] == ".state":
            return "OPEN" if failure == "unmerged" else "MERGED"
        return ""
    if failure:
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            publisher.merge("42", HEAD, "owner/repo", run=run)
    else:
        publisher.merge("42", HEAD, "owner/repo", run=run)
    status_calls = [args for args in calls if "POST" in args]
    merge_calls = [args for args in calls if args[:3] == ("gh", "pr", "merge")]
    if failure in {"checkout", "pr_head", "base_branch", "closed", "advanced_main"}:
        assert status_calls == merge_calls == []
    else:
        assert status_calls == []
        assert merge_calls == [("gh", "pr", "merge", "42", "--squash", "--match-head-commit", HEAD)]


@pytest.mark.parametrize("existing", [False, True])
def test_publish_preserves_literal_body_and_reuses_existing_pr(tmp_path, monkeypatch, existing):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    body = "literal `code` and $(never execute)\nsecond line\n"
    calls = []
    def run(*args):
        calls.append(args)
        if args == ("git", "rev-parse", "HEAD"):
            return HEAD
        if args[:3] == ("gh", "pr", "list"):
            created = any(call[:3] == ("gh", "pr", "create") for call in calls)
            return json.dumps([{"number": 42}] if existing or created else [])
        return ""
    assert publisher.publish(HEAD, "automation/master-data-sync", "Sync data",
                             base64.b64encode(body.encode()).decode(), run=run) == "42"
    assert (tmp_path / "sync-pr-body.md").read_text() == body
    assert sum(call[:3] == ("gh", "pr", "create") for call in calls) == (0 if existing else 1)
