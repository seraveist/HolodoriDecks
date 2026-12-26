import importlib.util
from pathlib import Path
import re
import sys
import runpy

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pipeline
writer = runpy.run_path(str(ROOT / "scripts/sync-state.py"))
sys.path.pop(0)
flows = {p.stem: yaml.safe_load(p.read_text()) for p in (ROOT / ".github/workflows").glob("*.yml")}
sync = flows["sync"]["jobs"]


def test_inventory_and_triggers():
    pipeline.inventory()
    assert set(flows) == {"health", "publish", "sync", "validate"}
    assert {r["cron"] for r in flows["sync"][True]["schedule"]} == {"23 2,14 * * *", "15 3,15 * * *", "37 0-22/2 * * *"}
    assert flows["sync"][True]["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True
    assert flows["sync"][True]["workflow_dispatch"]["inputs"]["auto_merge"]["default"] is False
    assert flows["publish"][True]["push"]["branches"] == ["main"]
    assert "workflow_run" not in flows["publish"][True]
    for name, workflow in flows.items():
        for job in workflow["jobs"].values():
            if name != "publish":
                assert "write" not in job.get("permissions", {}).values()
                assert "write" not in workflow["permissions"].values()
            for step in job.get("steps", []):
                uses = step.get("uses", "")
                if uses and not uses.startswith("./"):
                    assert re.search(r"@[0-9a-f]{40}$", uses)
                assert "rerun-failed" not in str(step) and "gh workflow run" not in str(step)
                assert "git push --force" not in str(step)


@pytest.mark.parametrize("lane,collector", [("master","sync"),("portraits","portraits")])
def test_two_no_push_candidates(lane, collector):
    job = sync[collector]
    assert job["steps"][0]["with"]["persist-credentials"] is False
    assert "git push" not in str(job) and "secrets." not in str(job)
    bundle = next(s for s in job["steps"] if s.get("id") == "bundle")
    assert lane in bundle["with"]["name"] and "github.run_attempt" in bundle["with"]["name"]
    verify = sync["validate_" + lane]
    assert verify["uses"] == "./.github/workflows/validate.yml"
    assert verify["with"]["lane"] == lane
    assert collector + ".outputs.bundle_id" in verify["with"]["candidate_artifact"]
    publish = sync["publish_" + lane]
    assert {collector, "validate_" + lane, "route"} <= set(publish["needs"])
    assert "always()" not in publish["if"] and "needs.route.outputs.writing" in publish["if"]
    assert publish["environment"] == "sync-writer"
    assert "deploy" not in sync
    for step in flows["validate"]["jobs"].values():
        restore = step["steps"][1]
        assert restore["uses"] == "./.github/actions/restore-sync-candidate"
        assert restore["with"]["lane"] == "${{ inputs.lane }}"


def test_pr_is_only_validate_issuer():
    v = flows["validate"]
    assert "statuses" not in v["permissions"] and "/statuses/" not in str(v)
    assert "pull_request" in v["jobs"]["validate"]["name"]
    for name in ("public", "app"):
        up = v["jobs"][name]["steps"][-1]
        assert not up["with"].get("overwrite")
        assert all(k in up["with"]["name"] for k in ("inputs.lane","github.run_attempt","github.run_id","inputs.checkout_ref"))


@pytest.mark.parametrize("field", ["strict","force","app","delete","admin","bypass","missing","string"])
def test_strict_policy_is_mandatory(field):
    rules = dict(allow_force_pushes={"enabled":False}, allow_deletions={"enabled":False}, enforce_admins={"enabled":True},
                 required_status_checks={"strict":True,"checks":[{"context":"validate","app_id":15368}]})
    writer["protected"](rules)
    if field == "strict": rules["required_status_checks"]["strict"] = False
    if field == "force": rules["allow_force_pushes"]["enabled"] = True
    if field == "delete": rules["allow_deletions"]["enabled"] = True
    if field == "admin": rules["enforce_admins"]["enabled"] = False
    if field == "app": rules["required_status_checks"]["checks"][0]["app_id"] = 0
    if field == "bypass": rules["required_pull_request_reviews"] = {"bypass_pull_request_allowances":{"apps":[1]}}
    if field == "missing": del rules["required_status_checks"]
    if field == "string": rules["required_status_checks"]["strict"] = "true"
    with pytest.raises(ValueError):writer["protected"](rules)


@pytest.mark.parametrize("state", ["skipped","failure","cancelled","unknown","",None])
@pytest.mark.parametrize("stage", ["validate_master","sync","publish_master"])
def test_unverified_results_fail_closed(state,stage):
    needs = {k:{"result":"success","outputs":{}} for k in ("preflight","sync","validate_master","publish_master")}
    needs["preflight"]["outputs"] = {"publication_status":"ready"}
    needs["sync"]["outputs"] = {"has_diff":"true","safe":"true"}
    needs["publish_master"]["outputs"] = {"decision":"review"}
    pipeline.summary(needs,["master"],True)
    needs[stage]["result"] = state
    with pytest.raises(ValueError):pipeline.summary(needs,["master"],True)


@pytest.mark.parametrize("value",[None,False,True,"yes","False","0","",1,"unknown"])
def test_invalid_booleans(value):
    with pytest.raises(ValueError):pipeline.boolean(value)


def test_candidate_paths():
    base, head = "b"*40, "a"*40
    def run(*args):
        return base if args[1] == "show" else ":100644 100644 old new M\tdata/generated/cards.json"
    pipeline.candidate("master", head, base, git=run)
    with pytest.raises(ValueError):pipeline.candidate("portraits", head, base, git=run)
    with pytest.raises(ValueError):pipeline.candidate("master", head, "c"*40, git=run)
