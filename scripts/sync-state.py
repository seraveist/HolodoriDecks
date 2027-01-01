"""Persist the official catalogue revision and publish verified data through normal PRs."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from pipeline import api, boolean, candidate, cmd, current, require

E = os.environ
STATE = "automation-state"
OBSERVATION = Path(".local/chart-assets/catalog-observation.json")


def read_floor():
    info = api(f"contents/catalog.json?ref={STATE}")
    row = json.loads(base64.b64decode(info["content"]))
    require(row["schema"] == 1 and type(row["revision"]) is int and row["revision"] > 0, "Invalid state")
    return row["revision"], info["sha"]


def restore():
    floor, _ = read_floor()
    OBSERVATION.parent.mkdir(parents=True, exist_ok=True)
    OBSERVATION.write_text(json.dumps({"catalogRevision": floor}))


def record():
    current()
    before, sha = read_floor()
    revision = int(E["REVISION"])
    require(revision >= before, "Verified catalogue regressed")
    if revision > before:
        data = json.dumps(dict(schema=1, revision=revision, run=E["GITHUB_RUN_ID"]))
        cmd("gh", "api", "--method", "PUT", f"repos/{E['GITHUB_REPOSITORY']}/contents/catalog.json",
            "-f", f"branch={STATE}", "-f", f"sha={sha}", "-f", f"message=Observe catalogue {revision}",
            "-f", "content=" + base64.b64encode(data.encode()).decode())
        require(read_floor()[0] >= revision, "Unconfirmed state update")


def verify_pr(pr, head, branch, base, author):
    require(pr["state"] == "open" and not pr["draft"] and pr["head"]["sha"] == head
            and pr["head"]["repo"]["full_name"] == E["GITHUB_REPOSITORY"]
            and pr["base"]["ref"] == "main" and pr["base"]["sha"] == base
            and pr["head"]["ref"] == branch and pr["user"]["login"] == author,
            "PR, author or base changed. Replan from current main.")


def await_checks(number, head, branch, base, author):
    for _ in range(80):
        pr = api(f"pulls/{number}")
        verify_pr(pr, head, branch, base, author)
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


def request(token, method, path, **fields):
    args = ["gh", "api", "--method", method, path]
    for key, value in fields.items():
        args.extend(["-f", f"{key}={value}"])
    return json.loads(subprocess.check_output(args, env={**E, "GH_TOKEN": token}, text=True, timeout=60))


def publish():
    token = E.pop("SYNC_TOKEN", "")
    head, lane = E["EXPECTED_HEAD"], E["LANE"]
    base = current()
    candidate(lane, head, base)
    require(cmd("git", "rev-parse", "HEAD") == head, "Wrong checkout")
    safe, auto = boolean(E["SAFE"]), boolean(E["AUTO"])
    branch = f"automation/v2-{lane}-{head}"
    repo = E["GITHUB_REPOSITORY"]
    author = request(token, "GET", "user")["login"] if token else "github-actions[bot]"

    # An immutable branch plus GitHub's PR history is the idempotency key.
    rows = api(f"pulls?state=all&base=main&head={repo.split('/')[0]}:{branch}&per_page=2")
    require(len(rows) <= 1, "Ambiguous sync PR")
    if rows:
        pr = rows[0]
    else:
        cmd("git", "-c", "credential.helper=!gh auth git-credential", "push", "origin",
            f"{head}:refs/heads/{branch}")
        current()
        pr = request(token or E["GH_TOKEN"], "POST", f"repos/{repo}/pulls", head=branch, base="main",
                     title=f"Sync {lane} ({head[:12]})",
                     body=f"Validated {head} on {base}. Auto-merge safety: {safe}. "
                          f"https://github.com/{repo}/actions/runs/{E['GITHUB_RUN_ID']}")
    # A PR opened before the token was configured remains under human review.
    bot_pr = pr["user"]["login"] == "github-actions[bot]"
    verify_pr(pr, head, branch, base, "github-actions[bot]" if bot_pr else author)
    number = pr["number"]
    require(type(number) is int and number > 0, "Invalid PR number")
    print(pr["html_url"])
    with open(E["GITHUB_OUTPUT"], "a") as out:
        print(f"number={number}", file=out)
    if bot_pr:
        print("::notice::Bot PR. Approve the PR workflow and merge after validation.")
    if bot_pr or not (token and auto and safe):
        return "review"

    await_checks(number, head, branch, base, author)
    main = api("branches/main")
    checks = main["protection"]["required_status_checks"]
    require(main["protected"] and checks["enforcement_level"] == "everyone"
            and {"context": "validate", "app_id": 15368} in checks["checks"],
            "Missing mandatory Actions validate on main")
    verify_pr(api(f"pulls/{number}"), head, branch, base, author)
    require(current() == base, "Base changed after validation")
    # One conditional request. A lost response is resolved from the PR, never by resubmission.
    try:
        request(token, "PUT", f"repos/{repo}/pulls/{number}/merge", merge_method="squash", sha=head)
    except (subprocess.SubprocessError, OSError):
        print("::warning::Inspecting PR after an unconfirmed merge response")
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
        require(E["GITHUB_RUN_ATTEMPT"] == E["PRODUCED"] == "1" and
                E["GITHUB_REPOSITORY"] == "seraveist/HolodoriDecks", "Refuse reruns and forks")
        if action == "record":
            record()
        elif action == "publish":
            decision = publish()
            with open(E["GITHUB_OUTPUT"], "a") as out:
                print("decision=" + decision, file=out)
        else:
            raise ValueError(action)
