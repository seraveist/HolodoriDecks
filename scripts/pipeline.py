"""Fail-closed checks for the four Actions workflows. No implicit defaults on writes."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

ENV = os.environ
ROOT = Path(__file__).resolve().parents[1]
SHA = r"[a-f0-9]{40}"
LANES = ("master", "portraits")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def boolean(value):
    require(value in ("true", "false"), "Missing or invalid boolean")
    return value == "true"


def cmd(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def api(path):
    return json.loads(cmd("gh", "api", "--method", "GET", f"repos/{ENV['GITHUB_REPOSITORY']}/{path}"))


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
    print(f"Verified {18 + len(paths)} generated files")


def candidate(lane, head, base, *, git=cmd):
    require(lane in LANES and re.fullmatch(SHA, head) and re.fullmatch(SHA, base), "Invalid candidate identity")
    require(git("git", "show", "-s", "--format=%P", head) == base, "Expected a single parent at pinned base")
    delta = git("git", "diff", "--raw", "--no-renames", "--no-abbrev", base, head)
    require(delta, "Empty candidate")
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


def verify_pages():
    name = ENV["PAGES_ARTIFACT"]
    require(name == f"github-pages-{ENV['GITHUB_RUN_ID']}-{ENV['GITHUB_RUN_ATTEMPT']}", "Different producer attempt")
    for delay in (0, 2, 8):
        import time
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


def summary(needs, selected, writing):
    failures = []
    for lane in selected:
        pre, collect, check, publish = (needs[k] for k in (
            "preflight" if lane == "master" else "plan_portraits",
            "sync" if lane == "master" else "portraits", "validate_" + lane, "publish_" + lane))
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
        require(collect["result"] == "success", f"{lane}: collection did not finish")
        outputs = collect["outputs"]
        changed = boolean(outputs["has_diff"])
        require(check["result"] == ("success" if changed else "skipped"), f"{lane}: missing/failed CI")
        require(publish["result"] == ("success" if changed and writing else "skipped"),
                f"{lane}: publication incomplete")
        if changed:
            if not boolean(outputs["safe"]):
                failures.append(f"{lane}: safety review required")
            if not writing:
                print(f"::warning::{lane} candidate verified, shadow mode. No PR or merge performed.")
            else:
                print(f"{lane}: {publish['outputs']['decision']}")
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
    require(not failures, ", ".join(failures))


def freshness():
    now = datetime.now(timezone.utc)
    runs = api("actions/workflows/sync.yml/runs?branch=main&event=schedule&per_page=60")["workflow_runs"]
    for job, hours in (("preflight", 6), ("sync", 18), ("portraits", 24)):
        for run in runs:
            age = (now - datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))).total_seconds()
            if age > hours * 3600:
                break
            if any(j["name"] == job and j["conclusion"] == "success"
                   for j in api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]):
                print(f"Latest successful {job}: {run['html_url']}")
                break
        else:
            raise ValueError(f"No successful {job} observed")
        require(age <= hours * 3600, f"Stale {job} (>{hours}h)")


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "summary":
        lanes = [name for name in LANES if boolean(ENV[name.upper()])]
        require(lanes, "No lane selected")
        summary(json.loads(ENV["RESULTS"]), lanes, boolean(ENV["WRITING"]))
    elif action == "candidate":
        candidate(ENV["LANE"], ENV["EXPECTED_HEAD"], ENV["GITHUB_SHA"])
    else:
        {"inventory": inventory, "pages": verify_pages, "current": current, "freshness": freshness}[action]()
