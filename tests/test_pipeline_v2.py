import importlib.util
from pathlib import Path
import re
import sys
import runpy
import subprocess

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


def test_workflow_policy():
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
        for key,job in workflow["jobs"].items():
            if name == "sync" and key == "record_catalog":
                assert job["permissions"] == {"contents":"write"}
            elif name == "sync" and key in ("publish_master","publish_portraits"):
                assert job["permissions"] == {"contents":"write", "pull-requests":"write",
                                                "actions":"read", "checks":"read", "statuses":"write"}
            elif name == "sync" and key == "dispatch":
                assert job["permissions"] == {"actions":"write"}
            elif name != "publish":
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
    commit = next(s for s in job["steps"] if s.get("id") in ("sync_commit", "asset_commit"))
    note = commit["env"]["PR_NOTE"]
    assert "needs.route.outputs.auto == 'true' && steps.gate.outputs.safe == 'true'" in note
    assert "&& '[skip actions]' || ''" in note and '-m "$PR_NOTE"' in commit["run"]
    bundle = next(s for s in job["steps"] if s.get("id") == "bundle")
    assert lane in bundle["with"]["name"] and "github.run_attempt" in bundle["with"]["name"]
    verify = sync["validate_" + lane]
    assert verify["uses"] == "./.github/workflows/validate.yml"
    assert verify["with"]["lane"] == lane
    assert collector + ".outputs.bundle_id" in verify["with"]["candidate_artifact"]
    publish = sync["publish_" + lane]
    assert {collector, "validate_" + lane, "route"} <= set(publish["needs"])
    assert "always()" not in publish["if"] and "needs.route.outputs.writing" in publish["if"]
    assert publish["concurrency"] == "sync-publication"
    assert "!cancelled()" in publish["if"] and f"needs.validate_{lane}.result == 'success'" in publish["if"]
    assert publish["steps"][-1]["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert publish["env"]["VALIDATED_SHA"] == "${{ needs.validate_" + lane + ".outputs.validated_sha }}"
    assert "publish_" + lane in sync["summary"]["needs"]
    assert "deploy" not in sync
    for step in flows["validate"]["jobs"].values():
        restore = step["steps"][1]
        assert restore["uses"] == "./.github/actions/restore-sync-candidate"
        assert restore["with"]["lane"] == "${{ inputs.lane }}"


def test_read_only_validation_emits_proof_after_selected_checks():
    v = flows["validate"]
    assert "statuses" not in v["permissions"] and "/statuses/" not in str(v)
    gate = v["jobs"]["validate"]
    assert "pull_request" in gate["name"]
    assert "jobs.validate.outputs.validated_sha" in v[True]["workflow_call"]["outputs"]["validated_sha"]["value"]
    assert "steps.proof.outputs.sha" in gate["outputs"]["validated_sha"]
    check, proof = gate["steps"][-2:]
    assert check["run"] == "python scripts/check-ci-results.py"
    assert proof["id"] == "proof" and proof["if"] == "inputs.candidate_artifact != ''"
    assert "git rev-parse HEAD" in proof["run"]
    for name in ("public", "app"):
        up = v["jobs"][name]["steps"][-1]
        assert not up["with"].get("overwrite")
        assert all(k in up["with"]["name"] for k in ("inputs.lane","github.run_attempt","github.run_id","inputs.checkout_ref"))


def test_only_publishers_can_report_candidate_status():
    assert "ACTIONS_V2_MODE || 'auto'" in str(sync["route"])
    for name, job in sync.items():
        assert "create-github-app-token" not in str(job) and "environment" not in job
        assert "secrets." not in str(job)
        assert ("statuses" in job.get("permissions", {})) == name.startswith("publish_")
    assert "writer_check" not in sync


@pytest.mark.parametrize("state", ["skipped","failure","cancelled","unknown","",None])
@pytest.mark.parametrize("stage", ["validate_master","sync","publish_master"])
def test_unverified_results_fail_closed(state,stage):
    needs = {k:{"result":"success","outputs":{}} for k in ("preflight","sync","validate_master","publish_master")}
    needs["record_catalog"] = {"result": "success"}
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
    needs["preflight"]["outputs"] = {"publication_status":"ready"}
    out = needs["sync"]["outputs"] = {"has_diff":"true","safe":"true","head_sha":"a"*40,"bundle_id":"1"}
    pipeline.summary(needs, ["master"], False)
    assert "No PR or merge performed" in capsys.readouterr().out
    out["bundle_id"] = ""
    with pytest.raises(ValueError):
        pipeline.summary(needs, ["master"], False)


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


@pytest.mark.parametrize("revision", [135, 136, 137])
def test_floor_is_monotonic_and_updates_only_when_newer(tmp_path, monkeypatch, revision):
    import base64, json
    monkeypatch.chdir(tmp_path)
    calls = []
    def get(path):
        assert path == "contents/catalog.json?ref=automation-state"
        data = dict(schema=1, revision=revision if calls else 136)
        return dict(sha="blob",content=base64.b64encode(json.dumps(data).encode()))
    env = dict(GITHUB_REPOSITORY="org/app", REVISION=str(revision), GITHUB_RUN_ID="42")
    record = writer["record"]
    for key, value in dict(E=env, api=get, current=lambda:None, cmd=lambda *args:calls.append(args)).items():
        monkeypatch.setitem(record.__globals__,key,value)
    writer["restore"]()
    assert json.loads(writer["OBSERVATION"].read_text()) == {"catalogRevision":136}
    if revision < 136:
        with pytest.raises(ValueError, match="regressed"):
            record()
    else:
        record()
    assert len(calls) == int(revision > 136)
    if calls:
        assert "branch=automation-state" in calls[0] and "sha=blob" in calls[0]


@pytest.mark.parametrize("mode,opens,merges", [
    ("auto", True, True), ("pr_only", True, False), ("active", False, False), ("", False, False)])
@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
def test_modes(mode, opens, merges, event):
    env = dict(MODE=mode, GITHUB_EVENT_NAME=event, SCOPE="both", GITHUB_REPOSITORY="seraveist/HolodoriDecks",
               GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="1", DRY="false", AUTO_REQUESTED="true")
    result = pipeline.route(env)
    assert (result["writing"], result["auto"]) == (opens, merges)
    for key, value in [("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_REF", "refs/heads/other"), ("GITHUB_REPOSITORY", "fork/repo")]:
        assert not pipeline.route({**env, key:value})["writing"]
    if event == "workflow_dispatch":
        assert not pipeline.route(dict(env, DRY="true"))["writing"]
        assert not pipeline.route(dict(env, AUTO_REQUESTED="false"))["auto"]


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
             ("sync","validate_master","publish_master","preflight")}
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

@pytest.mark.parametrize("lane", ["master", "portraits"])
@pytest.mark.parametrize("fault", [
    "clean", "pr_only", "existing", "base", "head", "closed", "draft", "author", "review",
    "stale", "wrong_check", "lost", "unmerged", "tree", "preview", "changed", "duplicate",
    "wrong_proof", "no_proof", "checkout", "issuer", "failed_status", "blocked", "pending", "advanced",
    "approval", "failed", "other_run", "other_pr", "two_runs", "other_actor", "started", "replaced", "red",
])
def test_writer_lifecycle(monkeypatch, tmp_path, lane, fault):
    base, head, tree, squash = [c * 40 for c in "abcd"]
    repo, owner = "seraveist/HolodoriDecks", "github-actions[bot]"
    branch = f"automation/v2-{lane}-{head}"
    env = dict(GITHUB_RUN_ID="50", GITHUB_REPOSITORY=repo, GITHUB_OUTPUT=str(tmp_path / "out"),
               VALIDATED_SHA={"no_proof":"", "wrong_proof":base}.get(fault, head), EXPECTED_HEAD=head,
               AUTO=str(fault!="pr_only").lower(), SAFE=str(fault!="review").lower(), LANE=lane)
    pr = dict(number=10, state="closed" if fault=="closed" else "open", draft=fault=="draft", html_url="example",
              user={"login":"other" if fault=="author" else owner}, base=dict(ref="main",sha=base),
              head=dict(sha=head,ref=branch,repo=dict(full_name=repo)), merge_commit_sha="preview",
              mergeable=True, mergeable_state="blocked" if fault=="blocked" else "clean")
    if fault in ("approval","failed","other_run","other_pr","two_runs","other_actor","started","replaced","red"):
        pr["mergeable_state"] = "unstable"
    if fault=="base": pr["base"]["sha"]=head
    if fault=="head": pr["head"]["sha"]=base
    rows = [pr,pr] if fault=="duplicate" else [pr] if fault in ("existing","closed") else []
    created, merges, pushes, statuses, waits = [], [], [], [], []

    def get(path):
        if path.startswith("pulls?"): return rows
        if path == "pulls/10":
            if fault == "pending" and not waits: return dict(pr, mergeable=None)
            return pr
        if path == f"actions/runs?event=pull_request&head_sha={head}&per_page=2":
            run = dict(path="other" if fault=="other_run" else ".github/workflows/validate.yml", head_sha=head,
                       actor=dict(login="other" if fault=="other_actor" else owner),
                       conclusion="failure" if fault=="failed" else "action_required",
                       pull_requests=[dict(number=11 if fault=="other_pr" else 10)])
            count = 2 if fault=="two_runs" else 1
            return dict(total_count=count, workflow_runs=[run]*count)
        if path == f"commits/{head}/status":
            return dict(state="failure" if fault=="red" else "success", statuses=[dict(id=6 if fault=="replaced" else 5)])
        if path == f"commits/{head}/check-runs?per_page=1":
            return dict(total_count=int(fault=="started"))
        if path == "branches/main":
            if fault == "changed": pr["head"]["sha"] = base
            return dict(protected=True, protection=dict(required_status_checks={
                "enforcement_level":"off" if fault=="stale" else "everyone",
                "checks":[{"context":"validate","app_id":0 if fault=="wrong_check" else 15368}]}))
        if path.startswith("git/commits/"):
            preview = path.endswith("preview")
            bad = fault == ("preview" if preview else "tree")
            return dict(sha=squash, parents=[dict(sha=x) for x in ([base,head] if preview else [base])],
                        tree=dict(sha="" if bad else tree))
        raise AssertionError(path)

    def command(*args):
        if args[:2] == ("git","rev-parse"):
            return head if args[-1]=="HEAD" and fault!="checkout" else tree
        assert "push" in args and "--force" not in args and args[-1]==f"{head}:refs/heads/{branch}"
        pushes.append(args)

    def request(method, path, **fields):
        if path == "pulls":
            assert method=="POST" and fields["head"]==branch and fields["base"]=="main"
            created.append(fields)
            return pr
        if path == "statuses/"+head:
            assert method=="POST" and fields["state"]=="success" and fields["context"]=="validate"
            assert fields["target_url"] == f"https://github.com/{repo}/actions/runs/50"
            statuses.append(fields)
            if fault == "failed_status": fields["state"] = "error"
            return dict(fields, id=5, creator=dict(login="other" if fault=="issuer" else owner))
        assert fields.pop("commit_message") == f"Validated {head} against {base} in https://github.com/{repo}/actions/runs/50"
        assert method=="PUT" and path=="pulls/10/merge" and fields==dict(merge_method="squash",sha=head)
        merges.append(path)
        pr.update(merged=fault!="unmerged", merge_commit_sha=squash)
        if fault=="lost": raise subprocess.TimeoutExpired("merge",60)

    publisher = writer["publish"]
    monkeypatch.setattr(writer["time"], "sleep", waits.append)
    def current():
        return tree if statuses and fault == "advanced" else base
    for key, value in dict(E=env, api=get, cmd=command, request=request, current=current,
                           candidate=lambda *args:None).items():
        monkeypatch.setitem(publisher.__globals__,key,value)
    if fault in ("clean","lost","existing","pending","approval"):
        assert publisher()=="merged-"+squash
    elif fault in ("pr_only","review"):
        assert publisher()=="review"
    else:
        with pytest.raises(ValueError): publisher()
    invalid = fault in ("wrong_proof","no_proof","checkout")
    assert len(created) == len(pushes) == int(not rows and not invalid)
    assert len(statuses) == int(not invalid and fault not in ("duplicate","closed","head","base","draft","author"))
    assert len(merges) == int(fault in ("clean","lost","existing","unmerged","tree","pending","approval"))


@pytest.mark.parametrize("lane", ["master", "portraits"])
def test_targeted_dispatch_after_merge(lane):
    job = sync["dispatch"]
    assert set(job["needs"]) == {"publish_master","publish_portraits"}
    assert f"needs.publish_{lane}.result == 'success'" in job["if"]
    assert f"startsWith(needs.publish_{lane}.outputs.decision, 'merged-')" in job["if"]
    target = "a"*40
    env = dict(MASTER="", PORTRAITS="", GITHUB_REPOSITORY="org/repo")
    script = 'gh() { echo "$@"; }\n' + job["steps"][0]["run"]
    for result in ("review", "merged-short", "merged-"+target):
        env[lane.upper()] = result
        run = subprocess.run(["bash","-e","-c",script], env=env, capture_output=True, text=True, timeout=5)
        if result != "merged-"+target:
            assert run.returncode and not run.stdout
            continue
        calls = run.stdout.splitlines()
        assert run.returncode == 0 and len(calls) == 1 + (lane == "master")
        assert "publish.yml/dispatches" in calls[0] and f"ref=main -f inputs[target]={target}" in calls[0]
        if lane == "master":
            assert "sync.yml/dispatches" in calls[1] and "inputs[scope]=portraits" in calls[1]
            assert "inputs[auto_merge]=true" in calls[1] and "inputs[dry_run]=false" in calls[1]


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
