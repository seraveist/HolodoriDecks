#!/usr/bin/env python3
"""Reconcile the revision served by Pages with the current main commit."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from urllib.error import URLError
from urllib.request import Request, urlopen

PRODUCTION_URL = "https://holosims.net/"


def github_api(path: str, *, method: str = "GET", payload: dict | None = None):
    command = ["gh", "api", "--method", method, path]
    if payload is not None:
        command += ["--input", "-"]
    result = subprocess.run(
        command, input=json.dumps(payload) if payload is not None else None,
        text=True, capture_output=True, check=True,
    )
    return json.loads(result.stdout) if result.stdout.strip() else None


def production_revision() -> str | None:
    request = Request(f"{PRODUCTION_URL}?deployment-check={time.time_ns()}",
                      headers={"Cache-Control": "no-cache", "User-Agent": "HolodoriDeckSim deployment check"})
    try:
        with urlopen(request, timeout=12) as response:
            html = response.read(256 * 1024)
    except (URLError, TimeoutError) as error:
        print(f"::warning::Could not verify the live Pages revision: {error}")
        return None
    marker = re.search(rb'data-card-asset-revision="([0-9a-f]{40})"', html)
    return marker.group(1).decode("ascii") if marker else None


def ensure_pages_deployment(repository: str, *, api=github_api, observe=production_revision, now=None) -> dict:
    prefix = f"repos/{repository}"
    head = api(f"{prefix}/commits/main")["sha"]
    live = observe()
    result = {"dispatched": False, "head_sha": head, "live_sha": live}
    runs = api(f"{prefix}/actions/workflows/pages.yml/runs?branch=main&head_sha={head}")["workflow_runs"]
    runs = [run for run in runs if run["head_sha"] == head]
    if any(run["head_sha"] == head and run["status"] != "completed" for run in runs):
        return {**result, "reason": "deployment-active"}
    def retry(run, reason):
        api(f"{prefix}/actions/runs/{run['id']}/rerun-failed-jobs", method="POST")
        return {**result, "dispatched": True, "reason": reason}
    if live == head:
        if not runs:
            # An HTML marker alone does not prove a successful production smoke.
            pass
        elif runs[0]["conclusion"] != "success":
            return retry(runs[0], "smoke-retry")
        else:
            releases = api(f"{prefix}/actions/workflows/release.yml/runs?branch=main&head_sha={head}")["workflow_runs"]
            releases = [run for run in releases if run["head_sha"] == head]
            if releases:
                if releases[0]["status"] != "completed":
                    return {**result, "reason": "release-active"}
                if releases[0]["conclusion"] != "success":
                    return retry(releases[0], "release-retry")
                return {**result, "reason": "already-deployed"}
            # Allow workflow_run delivery before repairing a missed release trigger.
            completed = datetime.fromisoformat(runs[0]["updated_at"].replace("Z", "+00:00"))
            if ((now or datetime.now(timezone.utc)) - completed).total_seconds() < 300:
                return {**result, "reason": "release-pending"}
            jobs = api(f"{prefix}/actions/runs/{runs[0]['id']}/jobs")["jobs"]
            smoke = next((job for job in jobs if job["name"] == "smoke" and job["conclusion"] == "success"), None)
            if smoke:
                api(f"{prefix}/actions/jobs/{smoke['id']}/rerun", method="POST")
                return {**result, "dispatched": True, "reason": "release-trigger-retry"}
    api(f"{prefix}/actions/workflows/pages.yml/dispatches", method="POST", payload={"ref": "main"})
    return {**result, "dispatched": True, "reason": "deployment-needed"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    args = parser.parse_args()
    if not args.repo:
        parser.error("--repo or GITHUB_REPOSITORY is required")
    result = ensure_pages_deployment(args.repo)
    print(json.dumps(result))
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(f"dispatched={str(result['dispatched']).lower()}\n")


if __name__ == "__main__":
    main()
