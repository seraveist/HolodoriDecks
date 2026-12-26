"""Opt-in App writer. All authority comes from protected main and the GitHub API."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from pipeline import api, boolean, candidate, cmd, current, require

E = os.environ
STATE = "automation-state"
OBSERVATION = Path(".local/chart-assets/catalog-observation.json")


def protected(rules, *, state=False):
    require(rules.get("allow_force_pushes", {}).get("enabled") is False and
            rules.get("allow_deletions", {}).get("enabled") is False, "Unsafe branch protection")
    if state:
        restrictions = rules.get("restrictions") or {}
        require([app["slug"] for app in restrictions.get("apps", [])] == [E["APP_SLUG"]]
                and restrictions["users"] == [] and restrictions["teams"] == [], "State writer not restricted")
        return
    checks = rules.get("required_status_checks") or {}
    require(rules.get("enforce_admins", {}).get("enabled") is True and checks.get("strict") is True,
            "Require enforced, up-to-date main")
    require({"context": "validate", "app_id": 15368} in checks.get("checks", []),
            "Missing required Actions validate")
    bypass = (rules.get("required_pull_request_reviews") or {}).get("bypass_pull_request_allowances", {})
    require(not any(bypass.get(k) for k in ("apps", "users", "teams")), "Bypass policy needs review")


def read_floor():
    info = api(f"contents/catalog.json?ref={STATE}")
    row = json.loads(base64.b64decode(info["content"]))
    require(row["schema"] == 1 and type(row["revision"]) is int and row["revision"] > 0, "Invalid state")
    return row["revision"], info["sha"]


def restore():
    floor, _ = read_floor()
    cached = json.loads(OBSERVATION.read_bytes()) if OBSERVATION.exists() else {}
    cached["catalogRevision"] = max(floor, cached.get("catalogRevision", 0))
    OBSERVATION.parent.mkdir(parents=True, exist_ok=True)
    OBSERVATION.write_text(json.dumps(cached))


def record():
    current()
    protected(api(f"branches/{STATE}/protection"), state=True)
    before, sha = read_floor()
    revision = int(E["REVISION"])
    require(revision >= before, "Verified catalogue regressed")
    if revision > before:
        data = json.dumps(dict(schema=1, revision=revision, run=E["GITHUB_RUN_ID"]))
        cmd("gh", "api", "--method", "PUT", f"repos/{E['GITHUB_REPOSITORY']}/contents/catalog.json",
            "-f", f"branch={STATE}", "-f", f"sha={sha}", "-f", f"message=Observe catalogue {revision}",
            "-f", "content=" + base64.b64encode(data.encode()).decode())
        require(read_floor()[0] >= revision, "Unconfirmed state update")


def verify_pr(pr, head, branch, base):
    require(pr["state"] == "open" and not pr["draft"] and pr["head"]["sha"] == head
            and pr["head"]["repo"]["full_name"] == E["GITHUB_REPOSITORY"]
            and pr["base"]["ref"] == "main" and pr["base"]["sha"] == base
            and pr["head"]["ref"] == branch and pr["user"]["login"] == E["APP_SLUG"] + "[bot]",
            "PR, author or base changed. Replan from current main.")


def await_checks(number, head, branch, base):
    for _ in range(80):
        pr = api(f"pulls/{number}")
        verify_pr(pr, head, branch, base)
        runs = api(f"actions/workflows/validate.yml/runs?event=pull_request&head_sha={head}&per_page=10")
        candidates = [run for run in runs["workflow_runs"] if run["head_branch"] == branch
                      and run["head_sha"] == head and any(x["number"] == number for x in run["pull_requests"])]
        if candidates:
            run = candidates[0]
            if run["status"] == "completed":
                require(run["conclusion"] == "success", "PR validation failed or expired")
                jobs = api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
                require([j["conclusion"] for j in jobs if j["name"] == "validate"] == ["success"],
                        "Missing, duplicate or unsuccessful required validation")
                merge = api("git/commits/" + pr["merge_commit_sha"])
                require([p["sha"] for p in merge["parents"]] == [base, head] and
                        merge["tree"]["sha"] == cmd("git", "rev-parse", "HEAD^{tree}"),
                        "Unexpected merge tree or parent")
                return
        time.sleep(15)
    raise ValueError("Timed out waiting for validated PR. Check the original PR before any retry.")


def publish():
    head, lane = E["EXPECTED_HEAD"], E["LANE"]
    base = current()
    candidate(lane, head, base)
    require(cmd("git", "rev-parse", "HEAD") == head, "Wrong checkout")
    safe, auto = boolean(E["SAFE"]), boolean(E["AUTO"])
    protected(api(f"branches/{STATE}/protection"), state=True)
    read_floor()
    branch = f"automation/v2-{lane}-{head}"
    # Keep one open PR per lane/base/tree. Never force-push or re-open a closed PR.
    owner = E["GITHUB_REPOSITORY"].split("/")[0]
    def find():
        return api(f"pulls?state=all&base=main&head={owner}:{branch}&per_page=2")
    rows = find()
    if not rows:
        current()
        with TemporaryDirectory() as tmp:
            prompt = Path(tmp) / "askpass"
            prompt.write_text('#!/bin/sh\ncase "$1" in *Username*) echo x-access-token;; *) printf "%s\\n" "$GH_TOKEN";; esac\n')
            prompt.chmod(0o700)
            subprocess.run(["git", "push", "origin", f"{head}:refs/heads/{branch}"], check=True,
                           env={**E, "GIT_ASKPASS": str(prompt), "GIT_TERMINAL_PROMPT": "0"}, timeout=90)
        cmd("gh", "pr", "create", "--head", branch, "--base", "main", "--title", f"Sync {lane} ({head[:12]})",
            "--body", f"Validated candidate {head} on {base}. Safety gate {safe}. "
            f"https://github.com/{E['GITHUB_REPOSITORY']}/actions/runs/{E['GITHUB_RUN_ID']}")
        rows = find()
    require(len(rows) == 1, "Ambiguous PR creation")
    pr = rows[0]
    verify_pr(pr, head, branch, base)
    number = pr["number"]
    print(pr["html_url"])
    if not safe or not auto:
        return "review"
    await_checks(number, head, branch, base)
    protected(api("branches/main/protection"))
    current()
    # GitHub enforces the current base and required checks. No bypass or delayed auto-merge.
    cmd("gh", "pr", "merge", str(number), "--squash", "--match-head-commit", head)
    result = api(f"pulls/{number}")
    require(result["merged"] is True and result["head"]["sha"] == head, "Unconfirmed merge")
    actual = api("git/commits/" + result["merge_commit_sha"])
    require([p["sha"] for p in actual["parents"]] == [base] and
            actual["tree"]["sha"] == cmd("git", "rev-parse", "HEAD^{tree}"), "Merged tree drift")
    return "merged-" + actual["sha"]


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "restore":
        restore()
    else:
        require(E["GITHUB_RUN_ATTEMPT"] == "1" and E["GITHUB_REPOSITORY"] == "seraveist/HolodoriDecks",
                "Refuse partial reruns and forks")
        if action == "record":
            record()
        elif action == "publish":
            result = publish()
            with open(E["GITHUB_OUTPUT"], "a") as file:
                print("decision=" + result, file=file)
        else:
            raise ValueError(action)
