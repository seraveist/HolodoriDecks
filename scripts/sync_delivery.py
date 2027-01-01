"""Read-only delivery receipts. A lightweight poll must not clear a pending full sync."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re


# Only delivery receipts carry a PR number. Bundle names carry the workflow run ID.
STATES = frozenset("""
    planning-failed deferred collection-failure collection-cancelled collection-skipped
    collection-abandoned collection-timed_out collection-invalid asset-errors catalog-failed
    missing current validation-failed validation-incomplete verified review replan
    publication-failed merged merge-unconfirmed
""".split())


def outcome(needs, lane, writing):
    master = lane == "master"
    plan = needs["preflight" if master else "plan_portraits"]
    job = needs["sync" if master else "portraits"]
    source, data = plan["outputs"], job["outputs"]
    opened = needs["publish_" + lane]
    merged = needs["merge_" + lane]
    row = dict(source=source, candidate=data, pr=opened["outputs"].get("number"),
               merge=merged["outputs"].get("decision"))
    if plan["result"] != "success":
        state = "planning-failed"
    elif source.get("publication_status") in ("deferred", "unchanged"):
        state = source["publication_status"]
    elif job["result"] != "success":
        state = "collection-" + job["result"]
    elif any(data.get(k, "0") != "0" for k in ("card_errors", "member_errors")):
        state = "asset-errors"
    elif writing and master and needs["record_catalog"]["result"] != "success":
        state = "catalog-failed"
    elif data.get("has_diff") not in ("true", "false"):
        state = "collection-invalid"
    elif data["has_diff"] == "false":
        state = "missing" if any(data.get(k, "0") != "0" for k in ("pending_cards", "pending_members")) else "current"
    elif needs["validate_" + lane]["result"] != "success":
        state = "validation-failed"
    elif data.get("safe") not in ("true", "false") or not data.get("bundle_id"):
        state = "validation-incomplete"
    elif not writing:
        state = "verified" if data.get("safe") == "true" else "review"
    elif not master and needs["sync"]["outputs"].get("has_diff") == "true":
        state = "replan"
    elif opened["result"] != "success":
        state = "publication-failed"
    elif opened["outputs"].get("decision") == "review":
        state = "review"
    elif merged["result"] == "success" and re.fullmatch("merged-[a-f0-9]{40}", row["merge"] or ""):
        state = "merged"
    else:
        state = "merge-unconfirmed"
    return dict(row, state=state)


def receipts(needs, lanes, writing):
    for lane in lanes:
        row = outcome(needs, lane, writing)
        state = row["state"]
        if state in ("unchanged", "collection-unassigned"):
            continue
        if state not in STATES:
            raise ValueError(f"Unknown delivery state: {state}")
        row.update(base=os.environ["GITHUB_SHA"], run=os.environ["GITHUB_RUN_ID"])
        Path(f"{lane}.json").write_text(json.dumps(row, indent=2) + "\n")
        key = row["candidate"].get("head_sha") or row["source"].get("upstream_commit") or row["base"]
        number = row["pr"] or "0"
        if not re.fullmatch("[a-f0-9]{40}", key) or not re.fullmatch("[0-9]+", number):
            raise ValueError("Invalid delivery identity")
        print(f"{lane} {state} · {key} · PR {number} · {row['merge'] or 'unmerged'}")
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"{lane}=hd2-{lane}-{state}-{key}-{number}-{os.environ['GITHUB_RUN_ATTEMPT']}", file=out)


def observe(runs, get):
    # Read only the receipt headers from known main runs. Do not download or execute candidate files.
    artifacts = get("actions/artifacts?per_page=100")["artifacts"]
    by_run = {}
    for item in artifacts:
        match = re.fullmatch(r"hd2-(master|portraits)-([a-z_-]+)-([a-f0-9]{40})-(\d+)-(\d+)", item["name"])
        if match and not item["expired"] and item.get("workflow_run"):
            lane, state, key, number, attempt = match.groups()
            if state not in STATES:
                continue
            receipts = by_run.setdefault(item["workflow_run"]["id"], {})
            identity = lane, int(attempt)
            if identity in receipts and receipts[identity] != (state, key, number):
                raise ValueError(f"Conflicting {lane} delivery receipts")
            receipts[identity] = state, key, number
    failures = []
    for lane in ("master", "portraits"):
        history = [(row, run) for run in runs if (row := by_run.get(run["id"], {}).get((lane, run["run_attempt"])))]
        if not history:
            print(f"::warning::No recent {lane} delivery receipt")
            continue
        (state, key, number), run = history[0]
        first = run["created_at"]
        for prior, previous in history[1:]:
            if prior[1] != key or (prior[0] == "current") != (state == "current"):
                break
            first = previous["created_at"]
        if number != "0":
            pr = get("pulls/" + number)
            if pr["head"]["sha"] != key or pr["base"]["ref"] != "main":
                raise ValueError("Delivery PR changed")
            if pr["merged_at"]:
                state = "merged-" + pr["merge_commit_sha"]
            elif pr["state"] == "closed":
                state = "closed"
        print(f"{lane} {state} · {key} · first observed {first} · run {run['id']} · PR {number}")
        if state == "current" or state.startswith("merged-"):
            continue
        elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(first.replace("Z", "+00:00"))
        if state in ("verified", "review", "replan") or (state == "missing" and elapsed.days < 1):
            print(f"::warning::{lane} pending since {first} ({state})")
        else:
            failures.append(f"{lane} {state} since {first}")
    if failures:
        raise ValueError(", ".join(failures))
