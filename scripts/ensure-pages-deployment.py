#!/usr/bin/env python3
"""Read-only Pages admission. Only publish.yml may actually submit a deployment."""
import argparse
import json
import os
import re
import subprocess
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def github_api(path):
    return json.loads(subprocess.check_output(["gh", "api", "--method", "GET", path], text=True, timeout=30))


def production_revision():
    for delay in (0, 2, 8):
        time.sleep(delay)
        try:
            req = Request(f"https://holosims.net/?deployment-check={time.time_ns()}",
                          headers={"Cache-Control": "no-cache", "User-Agent": "HolodoriDecks/Pages"})
            with urlopen(req, timeout=12) as reply:
                marker = re.search(rb'data-card-asset-revision="([0-9a-f]{40})"', reply.read(256 * 1024))
                if marker:
                    return marker[1].decode("ascii")
        except (URLError, TimeoutError):
            pass
    return None


def plan(head, live, states, *, requested, allow_submit):
    if head != requested:
        return "superseded"
    if not live:
        return "unobservable"
    if any(state in ("queued", "pending", "in_progress", "waiting") for state in states):
        return "pending"
    if states and states[0] != "success":
        return "reconcile"
    if live == head:
        return "verify"
    if states:
        return "propagating"
    return "deploy" if allow_submit else "behind"


def inspect(repository, requested, allow_submit, *, api=github_api, observe=production_revision):
    prefix = f"repos/{repository}"
    if not re.fullmatch('[0-9a-f]{40}', requested):
        raise ValueError("Invalid requested SHA")
    head = api(f"{prefix}/commits/main")["sha"]
    if head != requested:
        return "superseded"
    live = observe()
    # Check other revisions as well before a new submission. The live deployment
    # is the previous completed boundary of this serialized Pages environment.
    submit = allow_submit and live and live != head
    scope = "" if submit else f"sha={head}&"
    deployments = api(f"{prefix}/deployments?{scope}environment=github-pages&per_page=100")
    if not isinstance(deployments, list):
        raise ValueError("Incomplete deployment history")
    states = []
    for row in deployments:
        if row["environment"] != "github-pages" or (not submit and row["sha"] != head):
            raise ValueError("Unexpected deployment scope")
        latest = api(f"{prefix}/deployments/{int(row['id'])}/statuses?per_page=1")
        state = latest[0]["state"] if latest else "pending"
        if row["sha"] == head:
            states.append(state)
        elif state in ("queued", "pending", "in_progress", "waiting"):
            return "pending"
        elif state not in ("success", "inactive", "failure", "error"):
            return "reconcile"
        if submit and row["sha"] == live and state == "success":
            break
    else:
        if len(deployments) >= 100:
            raise ValueError("Incomplete deployment history")
    if submit:
        relation = api(f"{prefix}/compare/{live}...{head}?per_page=1")
        if relation["status"] != "ahead":
            raise ValueError("Live revision is not an ancestor of main")
    return plan(head, live, states, requested=requested, allow_submit=allow_submit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--require-deploy", action="store_true")
    args = parser.parse_args()
    live = production_revision()
    decision = inspect(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"], args.publish,
                       observe=lambda: live)
    print(f"Pages decision: {decision}")
    if args.require_deploy and (decision != "deploy" or live != os.environ["PREVIOUS"]):
        raise SystemExit("Deployment changed during build. Reconcile before submitting.")
    for key, line in (("GITHUB_OUTPUT", f"decision={decision}\nprevious={live or ''}"), ("GITHUB_STEP_SUMMARY", f"Pages • **{decision}**")):
        if path := os.getenv(key):
            with open(path, "a") as out:
                print(line, file=out)
    if decision not in ("verify", "superseded", "deploy", "propagating"):
        raise SystemExit("Pages not confirmed. No retry submitted.")
