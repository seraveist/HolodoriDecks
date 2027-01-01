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
import sync_delivery
writer = runpy.run_path(str(ROOT / "scripts/sync-state.py"))
sys.path.pop(0)
flows = {p.stem: yaml.safe_load(p.read_text()) for p in (ROOT / ".github/workflows").glob("*.yml")}
sync = flows["sync"]["jobs"]


def test_inventory_and_triggers():
    pipeline.inventory()
    assert set(flows) == {"health", "publish", "sync", "validate"}
    assert {k: w[True]["schedule"] for k, w in flows.items() if "schedule" in w[True]} == {
        "sync": [{"cron": "19 * * * *"}]}
    assert "workflow_call" in flows["health"][True]
    assert sync["health"]["uses"] == "./.github/workflows/health.yml"
    assert sync["health"]["needs"] == "summary"
    assert "secrets" not in sync["health"]
    for job in ("production", "freshness"):
        permissions = flows["health"]["jobs"][job]["permissions"]
        assert permissions.items() <= sync["health"]["permissions"].items()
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
    needs["record_catalog"] = {"result": "success"}
    needs["merge_master"] = {"result":"skipped"}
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


def test_freshness_accepts_real_bootstrap_and_excludes_deferred_and_manual():
    runs = [{"id": i, "event": event, "created_at": f"2026-12-26T0{6-i}:00:00Z"}
            for i,event in enumerate(("workflow_dispatch","schedule","push"))]
    def get(path):
        if "workflows" in path:
            return {"workflow_runs": runs}
        if "/1/" in path:
            return {"jobs": [{"name":"preflight","conclusion":"success"},
                              {"name":"report_hold","conclusion":"failure"}]}
        assert "/2/" in path
        return {"jobs":[{"name":key,"conclusion":"success","labels":["macos-26"],"completed_at":"2026-12-26T04:01:00Z"}
                        for key in ("sync","portraits","preflight")]}
    now = pipeline.datetime.fromisoformat("2026-12-26T06:00:00+00:00")
    assert pipeline.collection_ages(get, now) == {"sync":7140,"portraits":7140,"preflight":7140}


@pytest.mark.parametrize("hours,expected", [
    ({}, "full+portraits"),
    (dict(preflight=1, sync=11, portraits=11), ""),
    (dict(preflight=2, sync=11, portraits=11), "poll"),
    (dict(preflight=1, sync=4, portraits=2, portraits_failed=1), "portraits"),
    (dict(preflight=1, sync=4, portraits=2, preflight_failed=0.5, portraits_failed=3), "poll"),
    (dict(preflight=1, sync=12, portraits=11), "full"),
    (dict(preflight=1, sync=11, portraits=12), "portraits"),
    (dict(preflight=8, sync=11, portraits=17), "poll+portraits"),
    (dict(preflight=8, sync=19, portraits=17), "full+portraits"),
    (dict(preflight=8, sync=19, collecting=0), "portraits"),
    (dict(preflight=8, sync=19, imaging=0), "full"),
    (dict(preflight=1, sync=22, failed=5.99, portraits=0), ""),
    (dict(preflight=1, sync=11, failed=6, portraits=0), "full"),
    (dict(preflight=1, sync=1, failed=7, portraits=0), ""),
])
def test_one_tick_only_catches_up_due_work(hours, expected):
    plan = pipeline.route({"GITHUB_EVENT_NAME": "schedule"}, {k: h * 3600 for k, h in hours.items()})
    assert plan["master"] == ("poll" in expected or "full" in expected)
    assert plan["portraits"] == ("portraits" in expected)
    assert plan["lightweight"] == plan["replay"] == ("poll" in expected)


@pytest.mark.parametrize("job,expected", [
    (dict(name="plan_portraits", conclusion="failure"), "portraits_failed"),
    (dict(name="portraits", conclusion="cancelled"), "portraits_failed"),
    (dict(name="preflight", conclusion="failure"), "preflight_failed"),
    (dict(name="sync", conclusion="failure", labels=["ubuntu-latest"]), "preflight_failed"),
    (dict(name="sync", conclusion="cancelled", runner_id=3, steps=[]), "failed"),
    (dict(name="sync", conclusion="success", labels=[]), None),
])
def test_classify_partial_runs(job, expected):
    assert pipeline.collection_key(job, held=False) == expected


def test_schedule_does_not_count_itself_or_duplicate_inflight_work(tmp_path, monkeypatch):
    def get(path):
        if "workflows" in path:
            return {"workflow_runs": [dict(id=i, event="schedule", created_at="2026-12-26T05:00:00Z") for i in [9,8]]}
        assert "/8/" in path
        return {"jobs": [dict(name=k, status="queued", conclusion=None) for k in ("preflight","plan_portraits")]}
    monkeypatch.setattr(pipeline, "api", get)
    for key,value in dict(GITHUB_RUN_ID="9", GITHUB_EVENT_NAME="schedule", GITHUB_OUTPUT=str(tmp_path/"out"),
                          GITHUB_STEP_SUMMARY=str(tmp_path/"summary"), MODE="").items():
        monkeypatch.setenv(key,value)
    pipeline.select_jobs()
    outputs = dict(line.split("=") for line in (tmp_path/"out").read_text().splitlines())
    assert outputs["master"] == outputs["portraits"] == "false"


@pytest.mark.parametrize("group,identifier", [("cards","card-001"), ("characters","chr-001")])
def test_preserve_unmanaged_portraits(group, identifier):
    import json
    base = "b"*40
    records = {}
    def git(*args):
        if args[1] == "diff":
            return f":100644 100644 old new M\tassets/{group}/{identifier}.webp"
        if "-s" in args:
            return base
        assert args[-1] == f"{base}:assets/{group[:-1]}-portrait-sync.json"
        return json.dumps({group: records})
    with pytest.raises(ValueError,match="manually retained"):
        pipeline.candidate("portraits","a"*40,base,git=git)
    records[identifier] = {"sha256": "a"*64}
    pipeline.candidate("portraits","a"*40,base,git=git)


def test_manifest_observer_does_not_replace_or_ignore_duplicates():
    records = {"card-x": {"source_type": "public-card-art-snapshot", "source_sha256": "a"*64}}
    item = {"sha256": "a"*64, "localPath": "/game/illustrations/card-x.webp"}
    row = {"cardId": "card-x", "illustration": item}
    assert pipeline.art_changes(records, {"assets":[row]}) == []
    item["sha256"] = "b"*64
    assert pipeline.art_changes(records, {"assets":[row]}) == ["card-x"]
    assert records["card-x"]["source_sha256"] == "a"*64
    with pytest.raises(ValueError):
        pipeline.art_changes(records, {"assets":[row,row]})


def test_shadow_summary_requires_evidence(capsys):
    needs = {k:{"result":"success","outputs":{}} for k in ("preflight","sync","validate_master")}
    needs["publish_master"] = {"result":"skipped"}
    needs["merge_master"] = {"result":"skipped"}
    needs["preflight"]["outputs"] = {"publication_status":"ready"}
    out = needs["sync"]["outputs"] = {"has_diff":"true","safe":"true","head_sha":"a"*40,"bundle_id":"1"}
    pipeline.summary(needs, ["master"], False)
    assert "No PR or merge performed" in capsys.readouterr().out
    out["bundle_id"] = ""
    with pytest.raises(ValueError):
        pipeline.summary(needs, ["master"], False)


@pytest.mark.parametrize("lane", ["master","portraits"])
def test_separate_open_and_merge(lane):
    opener = sync["publish_" + lane]
    merger = sync["merge_" + lane]
    assert "sync-state.py publish" in str(opener) and "sync-state.py merge" not in str(opener)
    assert "sync-state.py merge" in str(merger) and "sync-state.py publish" not in str(merger)
    assert merger["environment"] == "sync-writer"
    assert "publish_" + lane in merger["needs"]
    assert "ready-to-merge" in merger["if"] and "always" not in merger["if"]
    assert "merge_" + lane in sync["summary"]["needs"]
    assert "!cancelled()" in merger["if"] and f"needs.publish_{lane}.result == 'success'" in merger["if"]


@pytest.mark.parametrize("corruption", ["clean","parent","tree","ambiguous","owner","branch"])
def test_deploy_squash_receipt(monkeypatch, corruption):
    repo = "org/app"
    monkeypatch.setenv("GITHUB_REPOSITORY",repo)
    base, head, merged = "a"*40, "b"*40, "c"*40
    pr = {"number":1,"base":{"ref":"main","repo":{"full_name":repo},"sha":base},
          "head":{"repo":{"full_name":repo},"ref":"automation/v2-master-"+head,"sha":head},
          "merged_at":"now","merge_commit_sha":merged}
    built = {"tree":{"sha":"e"*40},"parents":[{"sha":base}]}
    tested = {"tree":{"sha":"e"*40},"parents":[{"sha":base}]}
    if corruption == "tree": built["tree"]["sha"] = "d"*40
    if corruption == "parent": tested["parents"][0]["sha"] = "e"*40
    if corruption == "owner": pr["head"]["repo"]["full_name"] = "other/app"
    if corruption == "branch": pr["head"]["ref"] += "0"
    def get(path):
        if path.startswith("commits/"):
            return [pr,pr] if corruption == "ambiguous" else [pr]
        return tested if path.endswith(head) else built
    if corruption == "clean":
        pipeline.delivery_source(merged,get)
    else:
        with pytest.raises(ValueError):
            pipeline.delivery_source(merged,get)


def test_request_is_create_only_and_verified(monkeypatch):
    import base64
    requests = {}
    def command(*args):
        key = args[4].split("/contents/")[1]
        assert args[3] == "PUT" and not any(arg.startswith("sha=") for arg in args)
        if key in requests:
            raise ValueError("duplicate")
        requests[key] = args[-1].split("=",1)[1]
    def get(path):
        return {"content":requests[path.split("contents/")[1].split("?")[0]]}
    env = {"GITHUB_RUN_ID":"2", "GITHUB_RUN_ATTEMPT":"1", "GITHUB_REPOSITORY":"org/app"}
    claim = writer["claim"]
    for key, value in (("cmd",command),("api",get),("E",env)):
        monkeypatch.setitem(claim.__globals__, key, value)
    for kind in ("open","merge"):
        claim(kind, "a"*40, "b"*40)
        with pytest.raises(ValueError, match="duplicate"):
            claim(kind, "a"*40, "b"*40)
    assert len(requests) == 2

@pytest.mark.parametrize("mode,opens,merges", [
    ("auto", True, True), ("pr_only", True, False), ("active", False, False), ("", False, False)])
@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
def test_modes(mode, opens, merges, event):
    env = dict(MODE=mode, GITHUB_EVENT_NAME=event, SCOPE="both",
               GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="1", DRY="false", AUTO_REQUESTED="true")
    result = pipeline.route(env)
    assert (result["writing"], result["auto"]) == (opens, merges)
    for key, value in [("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_REF", "refs/heads/other")]:
        assert not pipeline.route({**env, key:value})["writing"]
    if event == "workflow_dispatch":
        assert not pipeline.route(dict(env, DRY="true"))["writing"]
        assert not pipeline.route(dict(env, AUTO_REQUESTED="false"))["auto"]


def test_writer_check_is_a_main_only_dry_run():
    assert "writer-check" in flows["sync"][True]["workflow_dispatch"]["inputs"]["scope"]["options"]
    job = sync["writer_check"]
    assert job["environment"] == "sync-writer" and job["needs"] == "route"
    assert [s["run"] for s in job["steps"] if "run" in s] == ["python scripts/sync-state.py check"]
    env = dict(MODE="auto", GITHUB_EVENT_NAME="workflow_dispatch", SCOPE="writer-check",
               GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="1", DRY="true", AUTO_REQUESTED="false")
    assert not any(pipeline.route(env).values())
    for bad in (dict(GITHUB_REF="refs/heads/pr"), dict(GITHUB_RUN_ATTEMPT="2"),
                dict(DRY="false"), dict(AUTO_REQUESTED="true")):
        with pytest.raises(ValueError):
            pipeline.route({**env, **bad})


@pytest.mark.parametrize("failure", ["none", "approval", "state", "stale", "validate", "publish", "squash"])
def test_check_writer_checks_both_workflows_and_the_protected_floor(tmp_path, monkeypatch, failure):
    monkeypatch.chdir(tmp_path)
    path = Path("data/generated/chart-assets.json")
    path.parent.mkdir(parents=True)
    path.write_text('{"catalogRevision": 136}')
    rules = dict(allow_force_pushes={"enabled": False}, allow_deletions={"enabled": False},
                 enforce_admins={"enabled": True}, required_status_checks={
                     "strict": True, "checks": [{"context": "validate", "app_id": 15368}]})
    if failure == "approval":
        rules["required_pull_request_reviews"] = {"required_approving_review_count": 1}
    def api(path):
        if path == "branches/main/protection": return rules
        if path == "": return {"allow_squash_merge": failure != "squash"}
        assert path in ("actions/workflows/validate.yml", "actions/workflows/publish.yml")
        return {"state": "disabled" if path.endswith(f"/{failure}.yml") else "active"}
    def check_state():
        if failure == "state": raise ValueError("Missing state rules")
    check = writer["check_writer"]
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    for key, value in dict(api=api, current=lambda: "base", state_protection=check_state,
                           read_floor=lambda: (135 if failure == "stale" else 136, "blob")).items():
        monkeypatch.setitem(check.__globals__, key, value)
    if failure == "none":
        check()
    else:
        with pytest.raises(ValueError):
            check()


def test_unassigned_runner_promotes_next_poll_only_until_collected():
    def jobs(path):
        return {"jobs":[dict(name="sync", runner_id=0, steps=[], labels=["macos-26"], status="completed",
                            conclusion="cancelled", completed_at="2026-12-26T05:15:00Z")]}
    now = pipeline.datetime.fromisoformat("2026-12-26T06:00:00Z")
    runs = [dict(id=1, created_at="2026-12-26T05:00:00Z")]
    ages = pipeline.collection_ages(jobs, now, runs)
    assert ages == {"unassigned":2700}
    env = dict(GITHUB_EVENT_NAME="schedule")
    plan = pipeline.route(env, dict(ages, sync=4000, preflight=100))
    assert plan["master"] and not plan["lightweight"] and not plan["replay"]
    assert not pipeline.route(env, dict(ages, collecting=1))["master"]
    runs.append(dict(id=2, created_at="2026-12-26T05:20:00Z"))
    def recovered(path):
        if "/1/" in path:
            return jobs(path)
        return {"jobs": [dict(name="sync", labels=["macos-26"], conclusion="success",
                              completed_at="2026-12-26T05:30:00Z")]}
    assert pipeline.collection_ages(recovered, now, runs) == {"sync": 1800}


@pytest.mark.parametrize("issue", ["ok", "deleted", "extra", "unreadable", "wrong-app", "inactive", "main"])
def test_only_app_can_update_protected_state(monkeypatch, issue):
    fn = writer["state_protection"]
    monkeypatch.setitem(fn.__globals__, "cmd", lambda *args:'{"id":123}')
    monkeypatch.setenv("APP_SLUG", "collector")
    app = dict(actor_type="Integration", actor_id=123, bypass_mode="always")
    policies = [dict(target="branch", enforcement="active", bypass_actors=[app] if i == 0 else [],
                     rules=[dict(type=k) for k in types],
                     conditions=dict(ref_name=dict(include=["refs/heads/automation-state"], exclude=[])))
                for i, types in enumerate((["update"], ["deletion", "non_fast_forward"]))]
    if issue == "deleted": policies[1]["rules"].pop()
    if issue == "extra": policies[1]["bypass_actors"].append(app)
    if issue == "unreadable": del policies[0]["bypass_actors"]
    if issue == "wrong-app": app["actor_id"] = 42
    if issue == "inactive": policies[0]["enforcement"] = "disabled"
    if issue == "main": policies[0]["conditions"]["ref_name"]["include"].append("refs/heads/main")
    def get(path):
        if path.startswith("rules/"): return [dict(ruleset_id=i) for i in range(2)]
        return policies[int(path.rsplit("/",1)[1])]
    if issue == "ok":
        fn(get)
    else:
        with pytest.raises(ValueError): fn(get)


@pytest.mark.parametrize("lane", ["master", "portraits"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("state", ["verified", "review", "validation-failed"])
def test_bundle_ids_never_become_pr_numbers(lane, reverse, state, capsys):
    runs = [dict(id=42, run_attempt=1, created_at="2026-12-31T11:04:22Z")]
    def artifact(kind, number):
        return dict(name=f"hd2-{lane}-{kind}-{'a'*40}-{number}-1", expired=False, workflow_run=dict(id=42))
    items = [artifact(state, 0), artifact("bundle", 42), artifact("other-file", 77)]
    def get(path):
        assert path.startswith("actions/artifacts?")
        return dict(artifacts=items[::-1] if reverse else items)
    if state == "validation-failed":
        with pytest.raises(ValueError, match=state):
            sync_delivery.observe(runs, get)
    else:
        sync_delivery.observe(runs, get)
        assert f"{lane} {state}" in capsys.readouterr().out


def test_real_delivery_pr_must_match_and_conflicting_receipts_fail():
    key = "a" * 40
    runs = [dict(id=42, run_attempt=1, created_at="2026-12-31T11:04:22Z")]
    items = [dict(name=f"hd2-master-{kind}-{key}-{number}-1", expired=False, workflow_run=dict(id=42))
             for kind, number in (("review", 5), ("bundle", 42))]
    def get(path):
        if path.startswith("actions/artifacts?"):
            return dict(artifacts=items)
        assert path == "pulls/5"
        return dict(head=dict(sha="b" * 40), base=dict(ref="main"))
    with pytest.raises(ValueError, match="Delivery PR changed"):
        sync_delivery.observe(runs, get)
    items.append(dict(items[0], name=items[0]["name"].replace("review", "verified")))
    with pytest.raises(ValueError, match="Conflicting"):
        sync_delivery.observe(runs, get)


def test_delivery_does_not_forget_validation_failure_after_unchanged_poll(tmp_path, monkeypatch, capsys):
    key = "a"*40
    needs = {name:dict(outputs={}, result="success") for name in
             ("sync","validate_master","publish_master","merge_master","preflight")}
    needs["sync"]["outputs"] = dict(has_diff="true", head_sha=key, safe="true", bundle_id="15")
    needs["preflight"]["outputs"] = dict(publication_status="ready", upstream_commit="b"*40)
    needs["validate_master"]["result"] = "failure"
    monkeypatch.chdir(tmp_path)
    for k,v in dict(GITHUB_RUN_ID="10", GITHUB_SHA="c"*40, GITHUB_OUTPUT="outputs", GITHUB_RUN_ATTEMPT="1").items():
        monkeypatch.setenv(k, v)
    sync_delivery.receipts(needs, ["master"], False)
    name = Path("outputs").read_text().strip().split("=")[1]
    assert "validation-failed" in name
    runs = [dict(id=i, run_attempt=1, created_at=f"2026-12-26T{i}:00:00Z") for i in (11,10)]
    def get(path):
        return dict(artifacts=[dict(name=name, expired=False, workflow_run=dict(id=10))])
    with pytest.raises(ValueError, match="validation-failed"): sync_delivery.observe(runs, get)
    needs["validate_master"]["result"] = "success"
    assert sync_delivery.outcome(needs,"master",False)["state"] == "verified"
    name = name.replace("validation-failed", "verified")
    sync_delivery.observe(runs, get)
    assert "pending since" in capsys.readouterr().out
    needs["preflight"]["outputs"]["publication_status"] = "unchanged"
    sync_delivery.receipts(needs, ["master"], False)
    assert len(Path("outputs").read_text().splitlines()) == 1

@pytest.mark.parametrize("fault", ["clean", "pr_only", "base", "head", "closed", "review",
                                    "stale", "lost", "unmerged", "tree", "unknown-check"])
def test_writer_lifecycle(monkeypatch, tmp_path, fault):
    """Exercise the real publisher and merger against an isolated GitHub contract."""
    base, head, tree, squash = [c * 40 for c in "abcd"]
    repo = "seraveist/HolodoriDecks"
    branch = "automation/v2-master-" + head
    env = dict(GITHUB_RUN_ID="50", GITHUB_REPOSITORY=repo, APP_SLUG="test", GITHUB_OUTPUT=str(tmp_path / "out"),
               MODE="pr_only" if fault=="pr_only" else "auto", AUTO=str(fault!="pr_only").lower(),
               EXPECTED_HEAD=head, SAFE=str(fault!="review").lower(), LANE="master", PR_NUMBER="10")
    pr = dict(number=10, state="open", draft=False, html_url="example", user={"login":"test[bot]"},
              base=dict(ref="main",sha=base), head=dict(sha=head,ref=branch,repo=dict(full_name=repo)),
              merge_commit_sha="preview")
    rows, claims, merges = [], [], []
    def get(path):
        if path.startswith("pulls?"): return rows
        if path == "pulls/10": return pr
        if path == "branches/main/protection":
            return dict(allow_force_pushes={"enabled":False},allow_deletions={"enabled":False},
                        enforce_admins={"enabled":True}, required_status_checks={
                            "strict":fault!="stale","checks":[{"context":"validate","app_id":15368}]})
        if path.startswith("actions/workflows/"):
            run = dict(id=2, head_branch=branch, head_sha=head, pull_requests=[pr], status="completed",
                       event="pull_request", path=".github/workflows/validate.yml", run_attempt=1,
                       head_repository=dict(full_name=repo),conclusion="success")
            return dict(workflow_runs=[run])
        if path.startswith("actions/runs/"):
            return dict(jobs=[dict(name="validate",conclusion="success",id=3,run_id=2,run_attempt=1)])
        if path == "check-runs/3":
            return dict(name="validate", head_sha=head, conclusion="success",
                        app={"id":0 if fault=="unknown-check" else 15368})
        if path.startswith("git/commits/"):
            preview = path.endswith("preview")
            return dict(sha=squash, parents=[dict(sha=x) for x in ([base,head] if preview else [base])],
                        tree=dict(sha=tree if preview or fault!="tree" else head))
        raise AssertionError(path)
    def command(*args):
        if args[:2] == ("git","rev-parse"):
            return head if args[2]=="HEAD" else tree
        if args[:3] == ("gh","pr","create"):
            rows.append(pr)
        elif args[:4] == ("gh","api","--method","PUT"):
            assert args[-1] == "sha="+head
            merges.append(args)
            pr.update(merged=fault!="unmerged", merge_commit_sha=squash)
            if fault == "lost": raise OSError("unconfirmed")
        else: raise AssertionError(args)
    api = writer["publish"].__globals__
    for name, value in dict(E=env, current=lambda:base, api=get, cmd=command, candidate=lambda *args:None,
                            read_floor=lambda:None, state_protection=lambda:None,
                            claim=lambda *args:claims.append(args[0])).items():
        monkeypatch.setitem(api,name,value)
    monkeypatch.setattr(api["subprocess"], "run", lambda *args,**kwargs:None)
    decision = writer["publish"]()
    for _ in range(10): assert writer["publish"]() == decision
    assert claims == ["open"] and len(rows) == 1
    if fault=="base": pr["base"]["sha"]=head
    if fault=="head": pr["head"]["sha"]=base
    if fault=="closed": pr["state"]="closed"
    if fault in ("clean","lost"):
        assert writer["merge"]() == "merged-"+squash
    else:
        if fault in ("pr_only","review"): assert decision=="review"
        with pytest.raises(ValueError): writer["merge"]()
    assert len(merges) == int(fault in ("clean","lost","unmerged","tree"))


def test_preflight_delay_warns_without_hiding_full_collection_failure(monkeypatch, capsys):
    ages = dict(preflight=8*3600, sync=13*3600, portraits=12*3600)
    monkeypatch.setattr(pipeline,"scheduled_runs",lambda get:[])
    monkeypatch.setattr(pipeline,"collection_ages",lambda **kw:ages)
    monkeypatch.setattr(sync_delivery,"observe",lambda runs,get:None)
    pipeline.freshness()
    assert "::warning::" in capsys.readouterr().out
    ages["sync"] = 19*3600
    with pytest.raises(ValueError, match="sync"): pipeline.freshness()


def test_pinned_replay_requires_recent_official_success_and_cannot_refresh_it():
    now = pipeline.datetime.fromisoformat("2026-12-26T06:00:00Z")
    runs = [dict(id=i) for i in (1, 2)]
    def jobs(path):
        ubuntu = "/1/" in path
        return {"jobs": [dict(name="sync", conclusion="success", status="completed",
            labels=["ubuntu-latest" if ubuntu else "macos-26"],
            completed_at="2026-12-26T05:59:00Z" if ubuntu else "2026-12-26T03:00:00Z")]}
    ages = pipeline.collection_ages(jobs, now, runs)
    assert ages == {"sync": 10800}
    poll = dict(GITHUB_EVENT_NAME="schedule")
    for event in (poll, {"GITHUB_EVENT_NAME": "push"}):
        assert pipeline.route(event, ages)["replay"]
        for flags in ({}, {"sync": 64800}, dict(ages, unassigned=20), dict(ages, failed=5),
                      dict(ages, collecting=1)):
            assert not pipeline.route(event, flags)["replay"]
    assert not pipeline.route(poll, {"sync": 12*3600})["replay"]
    assert not pipeline.route(dict(GITHUB_EVENT_NAME="workflow_dispatch", SCOPE="both"), ages)["replay"]
    cache = next(s for s in sync["sync"]["steps"] if s.get("name") == "Restore verified catalogue high-water mark")
    assert "replay_revision == ''" in cache["if"]
    assert all("replay_revision == ''" in s["if"] for s in sync["record_catalog"]["steps"][1:])


def mac_job(name="official", **overrides):
    return dict(dict(name=name, status="completed", conclusion="cancelled", runner_id=0,
                     labels=["macos-26"], steps=[], run_id=42, run_attempt=1), **overrides)


@pytest.mark.parametrize("name", ["sync", "official", "portraits"])
@pytest.mark.parametrize("change", [{}, {"runner_id": 3}, {"steps": [{"conclusion": "failure"}]},
                                    {"labels": ["ubuntu-latest"]}, {"conclusion": "failure"},
                                    {"conclusion": "timed_out"}, {"run_attempt": 2}, {"run_id": 43}])
def test_only_same_attempt_without_any_runner_or_steps_can_defer(monkeypatch, tmp_path, name, change):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    lane = "portraits" if name == "portraits" else "master"
    needs = {key: dict(result="skipped", outputs={}) for key in sync["summary"]["needs"]}
    needs["route"]["outputs"]["replay"] = "false"
    plan = "preflight" if lane == "master" else "plan_portraits"
    needs[plan] = dict(result="success", outputs=dict(publication_status="ready",
                       collector="ubuntu-latest" if name == "official" else "macos-26"))
    if name == "official":
        needs["sync"] = dict(result="success", outputs=dict(has_diff="false", produced="1"))
    needs[name]["result"] = "abandoned"
    def check():
        pipeline.check_collectors(needs, [lane], lambda _: {"jobs": [mac_job(name, **change)]})
        pipeline.summary(needs, [lane], True)
    if change:
        with pytest.raises(ValueError):
            check()
    else:
        check()
        sync_delivery.receipts(needs, [lane], True)
        assert not list(tmp_path.iterdir())


def test_held_official_check_cannot_hide_invalid_candidate(monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    needs = {key: dict(result="skipped", outputs={}) for key in sync["summary"]["needs"]}
    needs["route"]["outputs"]["replay"] = "false"
    needs["preflight"] = dict(result="success", outputs=dict(publication_status="ready", collector="ubuntu-latest"))
    needs["sync"] = dict(result="success", outputs=dict(has_diff="true", produced="1"))
    needs["official"]["result"] = "success"  # no marker even if Actions reports success
    needs["validate_master"]["result"] = "failure"
    with pytest.raises(ValueError, match="candidate"):
        pipeline.check_collectors(needs, ["master"], lambda _: {"jobs": [mac_job()]})
    pipeline.check_collectors(needs, ["master"], lambda _: {"jobs": [mac_job(conclusion="failure")]})
    with pytest.raises(ValueError, match="collection"):
        pipeline.summary(needs, ["master"], True)


def test_official_clock_and_deadlines_are_independent_of_public_success():
    for runner in ("macos-26", "macos-15-intel"):
        assert pipeline.collection_key(mac_job(labels=[runner]), False) == "unassigned"
    assert pipeline.collection_key(mac_job(conclusion="failure"), False) == "failed"
    assert pipeline.collection_key(mac_job(conclusion="success"), False) == "failed"
    done = mac_job(conclusion="success", runner_id=4, steps=[{"conclusion": "success"}])
    assert pipeline.collection_key(done, False) == "sync"
    assert pipeline.collection_key(mac_job(conclusion="success", steps=[{"conclusion": "failure"}]), False) == "failed"
    ages = dict(sync=64800, preflight=86400, portraits=86400, unassigned=1)
    pipeline.check_freshness(ages, ages)
    for key in ("sync", "portraits", "preflight"):
        with pytest.raises(ValueError, match=key):
            pipeline.check_freshness({**ages, key: ages[key]+1}, ages)
    with pytest.raises(ValueError, match="recovered"):
        pipeline.check_freshness(dict(ages, failed=5), ages)
    assert pipeline.route(dict(GITHUB_EVENT_NAME="schedule"), dict(ages, failed=5))["master"]


@pytest.mark.parametrize("change", [{}, {"runner_id": 8}, {"conclusion": "failure"}, {"run_attempt": 2}])
def test_diagnostic_retry_requires_a_missed_mac_only(monkeypatch, tmp_path, change):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    jobs = [mac_job("catalogue (ubuntu-latest)", conclusion="success", labels=["ubuntu-latest"], runner_id=5),
            mac_job("catalogue (macos-26)", **change)]
    monkeypatch.setattr(pipeline, "api", lambda _: {"jobs": jobs})
    if change:
        with pytest.raises(ValueError):
            pipeline.probe_retry()
        assert not out.exists()
    else:
        pipeline.probe_retry()
        assert out.read_text().strip() == "retry=true"
        jobs[0]["conclusion"] = "failure"
        with pytest.raises(ValueError, match="Public"):
            pipeline.probe_retry()
