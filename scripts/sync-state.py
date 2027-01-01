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


def verify_pr(pr, head, branch, base):
    require(pr["state"] == "open" and not pr["draft"] and pr["head"]["sha"] == head
            and pr["head"]["repo"]["full_name"] == E["GITHUB_REPOSITORY"]
            and pr["base"]["ref"] == "main" and pr["base"]["sha"] == base
            and pr["head"]["ref"] == branch and pr["user"]["login"] == "github-actions[bot]",
            "PR, author or base changed. Replan from current main.")


def request(method, path, **fields):
    args = ["gh", "api", "--method", method, f"repos/{E['GITHUB_REPOSITORY']}/{path}"]
    for key, value in fields.items():
        args.extend(["-f", f"{key}={value}"])
    return json.loads(cmd(*args))


def unstarted_duplicate(head, number, status_id):
    # A bot PR can have an approval request with zero jobs, making the PR "unstable".
    runs = api(f"actions/runs?event=pull_request&head_sha={head}&per_page=2")
    if runs["total_count"] != 1:
        return False
    run, = runs["workflow_runs"]
    if not (run["path"] == ".github/workflows/validate.yml" and run["head_sha"] == head
            and run["actor"]["login"] == "github-actions[bot]" and run["conclusion"] == "action_required"
            and [p["number"] for p in run["pull_requests"]] == [number]):
        return False
    combined = api(f"commits/{head}/status")
    return (combined["state"] == "success" and [s["id"] for s in combined["statuses"]] == [status_id]
            and api(f"commits/{head}/check-runs?per_page=1")["total_count"] == 0)


def publish():
    head, lane = E["EXPECTED_HEAD"], E["LANE"]
    base = current()
    candidate(lane, head, base)
    require(cmd("git", "rev-parse", "HEAD") == head == E["VALIDATED_SHA"], "Unverified checkout")
    safe, auto = boolean(E["SAFE"]), boolean(E["AUTO"])
    branch = f"automation/v2-{lane}-{head}"
    repo = E["GITHUB_REPOSITORY"]
    run = f"https://github.com/{repo}/actions/runs/{E['GITHUB_RUN_ID']}"

    # An immutable branch plus GitHub's PR history is the idempotency key.
    rows = api(f"pulls?state=all&base=main&head={repo.split('/')[0]}:{branch}&per_page=2")
    require(len(rows) <= 1, "Ambiguous sync PR")
    if rows:
        pr = rows[0]
    else:
        cmd("git", "-c", "credential.helper=!gh auth git-credential", "push", "origin",
            f"{head}:refs/heads/{branch}")
        current()
        pr = request("POST", "pulls", head=branch, base="main", title=f"Sync {lane} ({head[:12]})",
                     body=f"Validated {head} on {base}. Auto-merge safety: {safe}. {run}")
    verify_pr(pr, head, branch, base)
    number = pr["number"]
    require(type(number) is int and number > 0, "Invalid PR number")
    print(pr["html_url"])
    with open(E["GITHUB_OUTPUT"], "a") as out:
        print(f"number={number}", file=out)
    # Report the reusable workflow's result only for its immutable, restored commit.
    status = request("POST", f"statuses/{head}", state="success", context="validate", target_url=run,
                     description=f"Validated {lane} against main {base[:12]}")
    require(status["state"] == "success" and status["context"] == "validate" and status["target_url"] == run
            and status["creator"]["login"] == "github-actions[bot]", "Unexpected validation status")
    if not (auto and safe):
        return "review"

    main = api("branches/main")
    checks = main["protection"]["required_status_checks"]
    require(main["protected"] and checks["enforcement_level"] == "everyone"
            and {"context": "validate", "app_id": 15368} in checks["checks"],
            "Missing mandatory Actions validate on main")
    # GitHub computes the test merge and applies the required status asynchronously.
    for _ in range(20):
        pr = api(f"pulls/{number}")
        verify_pr(pr, head, branch, base)
        if pr.get("mergeable") is True and pr.get("merge_commit_sha"):
            state = pr.get("mergeable_state")
            if state == "clean" or (state == "unstable" and unstarted_duplicate(head, number, status["id"])):
                break
        time.sleep(3)
    else:
        raise ValueError(f"PR #{number} is not ready to merge: {pr.get('mergeable_state')}")
    preview = api("git/commits/" + pr["merge_commit_sha"])
    tree = cmd("git", "rev-parse", "HEAD^{tree}")
    require([p["sha"] for p in preview["parents"]] == [base, head] and preview["tree"]["sha"] == tree,
            "Unexpected merge tree or parent")
    require(current() == base, "Base changed after validation")
    # One conditional request. A lost response is resolved from the PR, never by resubmission.
    try:
        request("PUT", f"pulls/{number}/merge", merge_method="squash", sha=head,
                commit_message=f"Validated {head} against {base} in {run}")
    except (subprocess.SubprocessError, OSError):
        print("::warning::Inspecting PR after an unconfirmed merge response")
    result = api(f"pulls/{number}")
    require(result["merged"] is True and result["head"]["sha"] == head, "Unconfirmed merge")
    actual = api("git/commits/" + result["merge_commit_sha"])
    require([p["sha"] for p in actual["parents"]] == [base] and
            actual["tree"]["sha"] == tree, "Merged tree drift")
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
