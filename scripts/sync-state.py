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


def protected(rules):
    require(rules.get("allow_force_pushes", {}).get("enabled") is False and
            rules.get("allow_deletions", {}).get("enabled") is False, "Unsafe branch protection")
    require(rules.get("enforce_admins", {}).get("enabled") is True, "Unenforced branch protection")
    checks = rules.get("required_status_checks") or {}
    require(checks.get("strict") is True,
            "Require enforced, up-to-date main")
    require({"context": "validate", "app_id": 15368} in checks.get("checks", []),
            "Missing required Actions validate")
    bypass = (rules.get("required_pull_request_reviews") or {}).get("bypass_pull_request_allowances", {})
    require(not any(bypass.get(k) for k in ("apps", "users", "teams")), "Bypass policy needs review")


def state_protection(get=api):
    # Only effective rules count. Missing/hidden bypass lists are not evidence.
    app = json.loads(cmd("gh", "api", "apps/" + E["APP_SLUG"]))["id"]
    require(type(app) is int and app > 0, "Unknown App identity")
    allowed = [{"actor_type": "Integration", "actor_id": app, "bypass_mode": "always"}]
    rules = get(f"rules/branches/{STATE}?per_page=100")
    require(isinstance(rules, list) and len(rules) < 100, "Incomplete state rules")
    seen = set()
    for rid in {int(row["ruleset_id"]) for row in rules}:
        policy = get(f"rulesets/{rid}")
        if policy["enforcement"] != "active" or policy["target"] != "branch":
            continue
        if policy["conditions"].get("ref_name") != {"include": [f"refs/heads/{STATE}"], "exclude": []}:
            continue
        for rule in policy["rules"]:
            kind = rule["type"]
            if kind in ("update", "deletion", "non_fast_forward") and (
                    policy.get("bypass_actors") == (allowed if kind == "update" else [])):
                seen.add(kind)
    require(seen == {"update", "deletion", "non_fast_forward"}, "State branch rules not proven")


def read_floor():
    info = api(f"contents/catalog.json?ref={STATE}")
    row = json.loads(base64.b64decode(info["content"]))
    require(row["schema"] == 1 and type(row["revision"]) is int and row["revision"] > 0, "Invalid state")
    return row["revision"], info["sha"]


def check_writer():
    """Exercise the same GitHub reads as the App writer before enabling publication."""
    current()
    require(E["GITHUB_EVENT_NAME"] == "workflow_dispatch", "Manual check only")
    rules = api("branches/main/protection")
    protected(rules)
    state_protection()
    floor, _ = read_floor()
    committed = json.loads(Path("data/generated/chart-assets.json").read_bytes())["catalogRevision"]
    require(floor >= committed, "State catalogue is behind the committed revision")
    require(api("actions/workflows/validate.yml")["state"] == "active"
            and api("actions/workflows/publish.yml")["state"] == "active", "Validation or deployment disabled")
    require(not (rules.get("required_pull_request_reviews") or {}).get("required_approving_review_count"),
            "Required reviews cannot be automated. Keep human approval.")
    require(api("")["allow_squash_merge"] is True, "Squash merges are disabled")
    print(f"Verified main protection, App state rules and catalogue r{floor}. No writes requested.")


def restore():
    floor, _ = read_floor()
    cached = json.loads(OBSERVATION.read_bytes()) if OBSERVATION.exists() else {}
    cached["catalogRevision"] = max(floor, cached.get("catalogRevision", 0))
    OBSERVATION.parent.mkdir(parents=True, exist_ok=True)
    OBSERVATION.write_text(json.dumps(cached))


def record():
    current()
    require(E["MODE"] in ("pr_only", "auto"), "Writer disabled")
    state_protection()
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
                require(run["event"] == "pull_request" and run["path"] == ".github/workflows/validate.yml"
                        and run["head_repository"]["full_name"] == E["GITHUB_REPOSITORY"]
                        and any(x["number"] == number and x["base"]["sha"] == base and x["head"]["sha"] == head
                                for x in run["pull_requests"]), "Unexpected validation source")
                jobs = api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
                require([j["conclusion"] for j in jobs if j["name"] == "validate"] == ["success"],
                        "Missing, duplicate or unsuccessful required validation")
                job = next(j for j in jobs if j["name"] == "validate")
                check = api(f"check-runs/{int(job['id'])}")
                require(job["run_attempt"] == run["run_attempt"] and job["run_id"] == run["id"]
                        and check["app"]["id"] == 15368 and check["name"] == "validate"
                        and check["head_sha"] == head and check["conclusion"] == "success",
                        "Incorrect check issuer, attempt or target")
                merge = api("git/commits/" + pr["merge_commit_sha"])
                require([p["sha"] for p in merge["parents"]] == [base, head] and
                        merge["tree"]["sha"] == cmd("git", "rev-parse", "HEAD^{tree}"),
                        "Unexpected merge tree or parent")
                return
        time.sleep(15)
    raise ValueError("Timed out waiting for validated PR. Check the original PR before any retry.")


def verified_candidate():
    head, lane = E["EXPECTED_HEAD"], E["LANE"]
    base = current()
    candidate(lane, head, base)
    require(cmd("git", "rev-parse", "HEAD") == head, "Wrong checkout")
    safe, auto = boolean(E["SAFE"]), boolean(E["AUTO"])
    require(E["MODE"] in ("pr_only", "auto") and (not auto or E["MODE"] == "auto"),
            "Writer mode changed or merge not authorized")
    state_protection()
    read_floor()
    branch = f"automation/v2-{lane}-{head}"
    return head, lane, branch, base, safe, auto


def claim(kind, head, base, number=None):
    # Creating a new file without a prior blob SHA is a one-time reservation.
    # A conflict or lost response stops the write and preserves evidence for review.
    require(kind in ("open","merge") and re.fullmatch(r"[0-9a-f]{40}", head), "Invalid claim")
    key = f"requests/{kind}/{head}.json"
    intent = dict(schema=1, kind=kind, base=base, head=head, number=number,
                  run=E["GITHUB_RUN_ID"], attempt=E["GITHUB_RUN_ATTEMPT"])
    data = base64.b64encode(json.dumps(intent, sort_keys=True).encode()).decode()
    cmd("gh", "api", "--method", "PUT", f"repos/{E['GITHUB_REPOSITORY']}/contents/{key}",
        "-f", f"branch={STATE}", "-f", f"message=Reserve {kind} {head}", "-f", "content=" + data)
    observed = api(f"contents/{key}?ref={STATE}")
    require(json.loads(base64.b64decode(observed["content"])) == intent, "Unconfirmed reservation")


def publish():
    head, lane, branch, base, safe, auto = verified_candidate()
    # Keep one open PR per lane/base/tree. Never force-push or re-open a closed PR.
    owner = E["GITHUB_REPOSITORY"].split("/")[0]
    def find():
        return api(f"pulls?state=all&base=main&head={owner}:{branch}&per_page=2")
    rows = find()
    if not rows:
        current()
        claim("open", head, base)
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
    require(type(number) is int and number > 0, "Invalid PR number")
    with open(E["GITHUB_OUTPUT"], "a") as out:
        print(f"number={number}", file=out)
    return "ready-to-merge" if safe and auto else "review"


def merge():
    head, lane, branch, base, safe, auto = verified_candidate()
    require(safe and auto and re.fullmatch(r"[1-9][0-9]*", E["PR_NUMBER"]), "Merge was not authorized")
    number = int(E["PR_NUMBER"])
    await_checks(number, head, branch, base)
    protected(api("branches/main/protection"))
    current()
    claim("merge", head, base, number)
    protected(api("branches/main/protection"))
    verify_pr(api(f"pulls/{number}"), head, branch, base)
    current()
    # Request one conditional squash. A lost response must never cause a second submission.
    try:
        cmd("gh", "api", "--method", "PUT", f"repos/{E['GITHUB_REPOSITORY']}/pulls/{number}/merge",
            "-f", "merge_method=squash", "-f", f"sha={head}")
    except (subprocess.SubprocessError, OSError):
        print("::warning::Reading authoritative PR state after an unconfirmed merge response")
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
        if action == "check":
            check_writer()
        elif action == "record":
            record()
        elif action in ("publish", "merge"):
            result = publish() if action == "publish" else merge()
            with open(E["GITHUB_OUTPUT"], "a") as file:
                print("decision=" + result, file=file)
        else:
            raise ValueError(action)
