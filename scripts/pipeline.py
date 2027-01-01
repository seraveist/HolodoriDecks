"""Fail-closed checks for the four Actions workflows. No implicit defaults on writes."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

ENV = os.environ
ROOT = Path(__file__).resolve().parents[1]
SHA = r"[a-f0-9]{40}"
LANES = ("master", "portraits")
HOUR = 3600
NEVER = float("inf")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def boolean(value):
    require(value in ("true", "false"), "Missing or invalid boolean")
    return value == "true"


def cmd(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def api(path):
    url = f"repos/{ENV['GITHUB_REPOSITORY']}/{path}".rstrip("/")
    return json.loads(cmd("gh", "api", "--method", "GET", url))


def current():
    head = ENV["GITHUB_SHA"]
    require(re.fullmatch(SHA, head) and ENV["GITHUB_REF"] == "refs/heads/main"
            and api("commits/main")["sha"] == head, "main advanced. Discard this attempt and replan.")
    return head


def inventory(root=ROOT):
    base = root / "data/generated"
    def read(name):
        path = base / name
        require(path.is_file() and not path.is_symlink(), f"Invalid generated file: {name}")
        return json.loads(path.read_bytes())
    for name in ("cards", "characters", "music", "boards", "memory-bonuses", "live-score-rules",
                 "chart-assets", "master_refs", "i18n/manifest", "i18n/ko", "i18n/ja", "i18n/en",
                 "i18n/boards/ko", "i18n/boards/ja", "i18n/boards/en"):
        require(read(name + ".json"), f"Empty: {name}")
    manifest = read("manifest.json")
    upstream = json.loads((root / "data/upstream.json").read_bytes())
    index, runtime = read("chart-index.json"), read("exact-runtime-index.json")
    require(manifest["source_commit"] == upstream["commit"] == index["source_commit"]
            == runtime["currentMasterSourceCommit"] and upstream["master_version"] == manifest["master_version"],
            "Mixed source revisions")
    paths = set()
    for key, entry in index["charts"].items():
        if path := entry.get("metadataPath"):
            require(re.fullmatch(r"\./charts/[\w-]+\.json", path) and path not in paths, f"Invalid path for {key}")
            paths.add(path)
            require(read(path), f"Missing local chart: {key}")
    require(len(paths) == index["exact_metadata_count"] and len(index["charts"]) == index["chart_count"]
            and len(runtime["charts"]) == runtime["runtimeExactCount"], "Inconsistent chart index")
    # The one historical overlap lacks a parser version and source SHA. Pin the
    # existing metadata bytes until a reviewed replacement supplies provenance.
    legacy = base / "charts/m0049-EXPERT.json"
    require("./charts/m0049-EXPERT.json" in paths and hashlib.sha256(legacy.read_bytes()).hexdigest()
            == "a1ca679df7ad0b6dfa638ea2199bc0e4a4c7851a1ce546d4c33edfd7eabddf14",
            "Review historical m0049 EXPERT provenance before replacement")
    print(f"Verified {18 + len(paths)} generated files")


def candidate(lane, head, base, *, git=cmd):
    require(lane in LANES and re.fullmatch(SHA, head) and re.fullmatch(SHA, base), "Invalid candidate identity")
    require(git("git", "show", "-s", "--format=%P", head) == base, "Expected a single parent at pinned base")
    delta = git("git", "diff", "--raw", "--no-renames", "--no-abbrev", base, head)
    require(delta, "Empty candidate")
    managed = {}
    for row in delta.splitlines():
        meta, path = row.split("\t")
        old, mode, _, _, change = meta.split()
        require(old in (":000000", ":100644") and mode == "100644" and change in ("M", "A"),
                "Refuse deletion, rename, link or mode change")
        if lane == "master":
            allowed = re.fullmatch(r"data/(?:upstream|sync_state|generated/(?:[\w-]+/)*[\w-]+)\.json", path)
        else:
            allowed = re.fullmatch(r"assets/(?:(?:cards|characters)/[\w-]+\.webp|(?:character|card)-portrait-sync\.json)", path)
        require(allowed, f"Unexpected candidate path: {path}")
        if lane == "portraits" and change == "M" and path.endswith(".webp"):
            group = Path(path).parent.name
            if group not in managed:
                history = git("git", "show", f"{base}:assets/{group[:-1]}-portrait-sync.json")
                managed[group] = json.loads(history)[group]
            previous = managed[group].get(Path(path).stem)
            require(isinstance(previous, dict) and re.fullmatch(r"[a-f0-9]{64}", previous.get("sha256", "")),
                    "Never replace a manually retained portrait")


def art_changes(records, manifest):
    assets = manifest["assets"]
    require(isinstance(assets, list) and assets, "Invalid public art manifest")
    index = {row["cardId"]: row.get("illustration") for row in assets}
    require(len(index) == len(assets), "Duplicate card ID in public art manifest")
    differences = []
    for key, record in records.items():
        if record.get("source_type") != "public-card-art-snapshot":
            continue
        item = index.get(key) or {}
        if (item.get("localPath") != f"/game/illustrations/{key}.webp"
                or not re.fullmatch(r"[a-f0-9]{64}", str(item.get("sha256")))
                or item["sha256"] != record["source_sha256"]):
            differences.append(key)
    return differences


def observe_art():
    from holodori_decksim.public_card_art import (resolve_public_art_commit, public_art_manifest_url,
                                                 _request_bytes)
    records = json.loads((ROOT / "assets/card-portrait-sync.json").read_bytes())["cards"]
    commit = resolve_public_art_commit()
    content = _request_bytes(public_art_manifest_url(commit), accept="application/json")
    changes = art_changes(records, json.loads(content))
    print(f"Public art manifest {commit} SHA-256 {hashlib.sha256(content).hexdigest()}")
    if changes:
        print("::warning::Review upstream art changes (no replacements): " + ", ".join(changes))
    else:
        print("No public portrait changes detected")



def delivery_source(head, get=api):
    # The push event can precede the writer's response. Use GitHub's immutable
    # parent and tree data to confirm that a bot squash matches its reviewed PR.
    for delay in (0, 2, 8):
        time.sleep(delay)
        pulls = get(f"commits/{head}/pulls?per_page=100")
        require(isinstance(pulls, list) and len(pulls) < 100, "Ambiguous PR history")
        associated = [pr for pr in pulls if pr["merge_commit_sha"] == head and pr["base"]["ref"] == "main"]
        if associated and associated[0]["merged_at"]:
            break
    require(len(associated) == 1, "No unique merged main PR. Inspect GitHub before publishing.")
    pr = associated[0]
    require(pr["merged_at"] and pr["base"]["repo"]["full_name"] == ENV["GITHUB_REPOSITORY"], "Unexpected PR")
    ref = pr["head"]["ref"]
    if ref.startswith("automation/v2-"):
        candidate = pr["head"]["sha"]
        require(re.fullmatch(r"automation/v2-(master|portraits)-" + SHA, ref) and ref.endswith("-" + candidate)
                and pr["head"]["repo"]["full_name"] == ENV["GITHUB_REPOSITORY"], "Wrong automation branch")
        built, tested = get("git/commits/" + head), get("git/commits/" + candidate)
        require([p["sha"] for p in built["parents"]] == [pr["base"]["sha"]]
                == [p["sha"] for p in tested["parents"]] and built["tree"]["sha"] == tested["tree"]["sha"],
                "Squash does not match the validated candidate")
    print(f"Verified main source PR #{pr['number']} at {head}")


def verify_pages():
    name = ENV["PAGES_ARTIFACT"]
    require(name == f"github-pages-{ENV['GITHUB_RUN_ID']}-{ENV['GITHUB_RUN_ATTEMPT']}", "Different producer attempt")
    for delay in (0, 2, 8):
        time.sleep(delay)
        rows = api(f"actions/runs/{ENV['GITHUB_RUN_ID']}/artifacts?name={name}&per_page=100")
        if rows["total_count"]:
            break
    require(rows["total_count"] == len(rows["artifacts"]) == 1, "Missing or ambiguous Pages artifact")
    item = rows["artifacts"][0]
    require(item["name"] == name and item["expired"] is False and str(item["id"]) == ENV["ARTIFACT_ID"]
            and item["size_in_bytes"] > 0 and re.fullmatch(r"sha256:[a-f0-9]{64}", item["digest"]),
            "Wrong or expired Pages artifact")
    with open(ENV["GITHUB_STEP_SUMMARY"], "a") as out:
        print(f"Pages receipt • {name} • ID {item['id']} • {item['digest']}", file=out)
    current()


def route(env, ages=None):
    event = env["GITHUB_EVENT_NAME"]
    require(event in ("push", "schedule", "workflow_dispatch"), "Unknown event")
    manual = event == "workflow_dispatch"
    scope = env["SCOPE"] if manual else "both"
    if scope == "writer-check":
        require(env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_RUN_ATTEMPT"] == "1"
                and env.get("DRY") == "true" and env.get("AUTO_REQUESTED") == "false",
                "Writer check requires a fresh main dry run without auto-merge")
        return dict(master=False, portraits=False, lightweight=False, replay=False, writing=False, auto=False)
    require(scope in (*LANES, "both"), "Invalid scope")
    master, portraits = scope != "portraits", scope != "master"
    ages = ages or {}
    latest, failed = ages.get("sync", NEVER), ages.get("failed", NEVER)
    lightweight = False
    if event == "schedule":
        def due(job, hours):
            last = ages.get(job, NEVER)
            return last >= hours * HOUR or ages.get(job + "_failed", NEVER) < last

        # A delayed tick covers each due job once. Only a real failure imposes a cooldown.
        retry = ages.get("unassigned", NEVER) < failed
        full = retry or ((latest >= 12 * HOUR or failed < latest) and failed >= 6 * HOUR)
        master = "collecting" not in ages and (full or due("preflight", 2))
        portraits = "imaging" not in ages and due("portraits", 12)
        lightweight = master and not full
    writing = (env.get("MODE") in ("pr_only", "auto") and env["GITHUB_REF"] == "refs/heads/main"
               and env["GITHUB_RUN_ATTEMPT"] == "1" and (not manual or env.get("DRY") == "false"))
    auto = writing and env["MODE"] == "auto" and (not manual or env.get("AUTO_REQUESTED") == "true")
    replay = (event == "push" or lightweight) and latest < min(18 * HOUR, failed) and (
        "collecting" not in ages and "unassigned" not in ages)
    return dict(master=master, portraits=portraits, lightweight=lightweight, replay=replay, writing=writing, auto=auto)


def select_jobs():
    ages = {}
    if ENV["GITHUB_EVENT_NAME"] in ("push", "schedule"):
        runs = (r for r in scheduled_runs(api) if str(r["id"]) != ENV["GITHUB_RUN_ID"])
        ages = collection_ages(api, runs=runs)
    print("Seconds since completed collection", ages)
    result = route(ENV, ages)
    if not ENV.get("MODE"):
        print("::notice::ACTIONS_V2_MODE is unset. Collection and validation only.")
    elif ENV["MODE"] not in ("pr_only", "auto"):
        print("::warning::Unsupported ACTIONS_V2_MODE. Writer disabled.")
    print("Selected jobs", result)
    with open(ENV["GITHUB_OUTPUT"], "a") as out:
        for key, value in result.items():
            print(f"{key}={str(value).lower()}", file=out)
    with open(ENV["GITHUB_STEP_SUMMARY"], "a") as out:
        print(" / ".join(f"{k} {str(v).lower()}" for k, v in result.items()), file=out)


def defer_portraits(needs, lane, writing):
    return writing and lane == "portraits" and needs["sync"]["outputs"].get("has_diff") == "true"


def macos(job):
    return any(label.startswith("macos-") for label in job.get("labels", []))


def unassigned(job):
    return (job.get("status") == "completed" and job.get("conclusion") in ("cancelled", "abandoned")
            and macos(job) and type(job.get("runner_id")) is int
            and job["runner_id"] == 0 and job.get("steps") == [])


def current_jobs(get):
    run = ENV["GITHUB_RUN_ID"]
    return [job for job in get(f"actions/runs/{run}/jobs?per_page=100")["jobs"] if str(job["run_id"]) == run]


def attempt_job(jobs, name, *, allow_previous_success=False):
    matches = [j for j in jobs if j["name"] == name and (str(j["run_attempt"]) == ENV["GITHUB_RUN_ATTEMPT"]
               or (allow_previous_success and j["conclusion"] == "success"))]
    require(len(matches) == 1, f"{name}: missing or ambiguous runner evidence")
    return matches[0]


def probe_retry():
    jobs = current_jobs(api)
    public = attempt_job(jobs, "catalogue (ubuntu-latest)", allow_previous_success=True)
    require(public["conclusion"] == "success" and not step_failed(public), "Public probe failed")
    job = attempt_job(jobs, "catalogue (macos-26)", allow_previous_success=True)
    retry = unassigned(job)
    if retry:
        print("::warning::No macOS runner assigned. Retrying the official probe once.")
    else:
        require(job["conclusion"] == "success" and not step_failed(job), "Official probe failed")
    with open(ENV["GITHUB_OUTPUT"], "a") as out:
        print(f"retry={str(retry).lower()}", file=out)


def step_failed(job):
    return any(s.get("conclusion") in ("failure", "cancelled", "timed_out") for s in job.get("steps", []))


def check_collectors(needs, lanes, get=api):
    """An unassigned runner produces neither an official observation nor a delivery receipt."""
    for lane in lanes:
        master = lane == "master"
        plan = needs["preflight" if master else "plan_portraits"]
        source = plan["outputs"]
        if plan["result"] != "success" or (master and source["publication_status"] != "ready"):
            continue
        name = "sync" if master else "portraits"
        collection = needs[name]
        if source["collector"] == "ubuntu-latest":
            if not master or collection["result"] != "success" or needs["route"]["outputs"]["replay"] == "true":
                continue
            name = "official"
        else:
            require(source["collector"].startswith("macos-"), "Unknown collector")
        job = needs[name]
        marker = "catalog" if name == "official" else "produced"
        if job["result"] == "success" and job["outputs"].get(marker):
            if name == "sync":
                require(job["outputs"].get("catalog"), "Missing official catalogue evidence")
            continue
        # Do not trust needs.result alone. GitHub can report an abandoned job as cancelled.
        missing = (job["result"] in ("abandoned", "cancelled", "success") and not job["outputs"].get(marker)
                   and unassigned(attempt_job(current_jobs(get), name)))
        if missing:
            check = needs["validate_" + lane]
            require(check["result"] == ("success" if collection["outputs"].get("has_diff") == "true" else "skipped")
                    and collection["outputs"].get("safe") != "false", f"{lane}: candidate validation failed")
            require(needs["publish_" + lane]["result"] == "skipped" and
                    (not master or needs["record_catalog"]["result"] == "skipped"), "Unexpected write")
            print(f"::warning::{name}: macOS not assigned. Holding publication until the next scheduled retry.")
        collection["result"] = "unassigned" if missing else "failure"


def summary(needs, selected, writing):
    failures = []
    for lane in selected:
        pre, collect, check, publish = (needs[k] for k in (
            "preflight" if lane == "master" else "plan_portraits",
            "sync" if lane == "master" else "portraits", "validate_" + lane, "publish_" + lane))
        merger = needs["merge_" + lane]
        if publish["result"] != "success" or publish["outputs"].get("decision") != "ready-to-merge":
            require(merger["result"] == "skipped", "Unexpected merge job")
        if pre["result"] != "success":
            failures.append(f"{lane}: planning failed")
            continue
        if lane == "master":
            status = pre["outputs"]["publication_status"]
            require(status in ("ready", "unchanged", "deferred"), "Unknown publication")
            if status in ("unchanged", "deferred"):
                require(all(j["result"] == "skipped" for j in (collect, check, publish)), "Unexpected downstream job")
                if status == "deferred":
                    failures.append("master: deferred")
                print(f"master: {status}")
                continue
        if collect["result"] == "unassigned":
            continue
        require(collect["result"] == "success", f"{lane}: collection did not finish")
        outputs = collect["outputs"]
        changed = boolean(outputs["has_diff"])
        require(check["result"] == ("success" if changed else "skipped"), f"{lane}: missing/failed CI")
        defer = defer_portraits(needs, lane, writing)
        require(publish["result"] == ("success" if changed and writing and not defer else "skipped"),
                f"{lane}: publication incomplete")
        if changed:
            if not boolean(outputs["safe"]):
                failures.append(f"{lane}: safety review required")
            if defer:
                print("::warning::Rebuild portraits on the next main after master review")
            elif not writing:
                head = outputs["head_sha"]
                require(re.fullmatch(SHA, head) and re.fullmatch("[1-9][0-9]*", outputs["bundle_id"]),
                        "Missing candidate identity")
                print(f"::warning::{lane} verified only. Candidate {head}, artifact {outputs['bundle_id']}. "
                      "Read-only mode. No PR or merge performed.")
            else:
                decision = publish["outputs"]["decision"]
                if decision == "ready-to-merge":
                    require(merger["result"] == "success", "PR opened but merge unconfirmed")
                    decision = merger["outputs"]["decision"]
                    require(re.fullmatch("merged-" + SHA, decision), "Missing merged SHA")
                else:
                    require(decision == "review", "Unknown publication result")
                print(f"{lane}: {decision}")
        else:
            print(f"{lane}: no changes")
        if lane == "portraits":
            for key in ("card_errors", "member_errors", "pending_cards", "pending_members"):
                require(re.fullmatch(r"[0-9]+", outputs[key]), f"Invalid portrait count: {key}")
                if int(outputs[key]):
                    if key.endswith("errors"):
                        failures.append(f"{key}: {outputs[key]}")
                    else:
                        print(f"::warning::{key}: {outputs[key]}")
    if writing and "master" in selected and needs["sync"]["result"] == "success":
        require(needs["record_catalog"]["result"] == "success", "Catalogue floor not recorded")
    require(not failures, ", ".join(failures))


def scheduled_runs(get):
    runs = get("actions/workflows/sync.yml/runs?branch=main&per_page=100")["workflow_runs"]
    return [r for r in runs if r["event"] in ("schedule", "push")]


def collection_key(job, held):
    """Classify one job independently of the other lane and the overall run result."""
    name, result = job["name"], job["conclusion"]
    if name not in ("preflight", "sync", "official", "plan_portraits", "portraits"):
        return None
    art = name in ("plan_portraits", "portraits")
    if job.get("status") in ("queued", "in_progress", "waiting", "pending"):
        return "imaging" if art else "collecting"
    no_execution = result == "success" and (job.get("runner_id") == 0 or job.get("steps") == [])
    if result in ("failure", "cancelled", "abandoned", "timed_out") or no_execution or step_failed(job):
        if name not in ("sync", "official") or "ubuntu-latest" in job.get("labels", []):
            return "portraits_failed" if art else "preflight_failed"
        return "unassigned" if unassigned(job) else "failed"
    if result != "success" or name == "plan_portraits" or (name == "preflight" and held):
        return None
    # A replay or unknown runner cannot advance the official clock.
    if name in ("sync", "official"):
        return "sync" if macos(job) else None
    return name


def collection_ages(get=api, now=None, runs=None):
    now = now or datetime.now(timezone.utc)
    def age(stamp):
        return (now - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds()
    ages = {}
    for run in (scheduled_runs(get) if runs is None else runs):
        # An older run can still have finished more recently. Skip it only when
        # even its last update predates all observed successful completions.
        if run.get("status") == "completed":
            updated = age(run["updated_at"])
            if updated > 24 * HOUR or all(ages.get(k, NEVER) < updated for k in ("preflight", "sync", "portraits")):
                continue
        jobs = get(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
        held = any(j["name"] == "report_hold" and j["conclusion"] != "skipped" for j in jobs)
        for job in jobs:
            key = collection_key(job, held)
            if not key:
                continue
            elapsed = age(run["created_at"] if key in ("collecting", "imaging") else job["completed_at"])
            ages[key] = min(ages.get(key, elapsed), elapsed)
    if ages.get("unassigned", NEVER) >= ages.get("sync", NEVER):
        ages.pop("unassigned", None)
    return ages


def check_freshness(ages, jobs):
    stale = [job for job, hours in (("preflight", 24), ("sync", 18), ("portraits", 24))
             if job in jobs and ages.get(job, NEVER) > hours * HOUR]
    require(not stale, f"No recent successful collection for {stale}")
    if "sync" in jobs:
        require(ages.get("failed", NEVER) >= ages.get("sync", NEVER), "Official verification has not recovered")


def freshness():
    runs = scheduled_runs(api)
    ages = collection_ages(runs=runs)
    print("Seconds since completed collection", ages)
    if ages.get("preflight", NEVER) > 6 * HOUR:
        print("::warning::Last successful preflight more than six hours ago")
    if "unassigned" in ages:
        print("::warning::Collector not assigned. Next scheduled poll will request a full check.")
    check_freshness(ages, ("preflight", "sync", "portraits"))
    from sync_delivery import observe
    observe(runs, api)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "summary":
        lanes = [name for name in LANES if boolean(ENV[name.upper()])]
        require(lanes, "No lane selected")
        from sync_delivery import receipts
        needs, writing = json.loads(ENV["RESULTS"]), boolean(ENV["WRITING"])
        check_collectors(needs, lanes)
        receipts(needs, lanes, writing)
        summary(needs, lanes, writing)
        missed = [k for k in ("sync", "portraits") if needs[k]["result"] == "unassigned"]
        if missed:
            check_freshness(collection_ages(), missed)
    elif action == "probe-retry":
        probe_retry()
    elif action == "delivery":
        delivery_source(current())
    elif action == "candidate":
        candidate(ENV["LANE"], ENV["EXPECTED_HEAD"], ENV["GITHUB_SHA"])
    else:
        {"observe-art": observe_art, "inventory": inventory, "pages": verify_pages, "current": current, "freshness": freshness, "route": select_jobs}[action]()
