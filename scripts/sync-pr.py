#!/usr/bin/env python3
"""Shared descriptions and exact-commit publication for validated sync jobs."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def output(**values):
    lines = "".join(f"{key}={value}\n" for key, value in values.items())
    print(lines, end="")
    if target := os.environ.get("GITHUB_OUTPUT"):
        with open(target, "a", encoding="utf-8") as stream:
            stream.write(lines)


def description(kind, root=Path("."), reports=Path("/tmp")):
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))
    gate = read(reports / ("master-automerge-gate.json" if kind == "master" else "card-asset-automerge-gate.json"))
    if kind == "master":
        data = read(root / "data/generated/manifest.json")
        title = f"Sync Holodori master data ({data['master_version'][:12]})"
        details = [f"Master: `{data['master_version']}`",
                   f"Source: `{data['source_repository']}@{data['source_commit']}`",
                   f"Cards / characters / music: {data['card_count']} / {data['character_count']} / {data['music_count']}",
                   "KO/EN/JA, chart integrity, scoring support, source/public browser and selected CI checks passed on this candidate."]
    else:
        cards = read(reports / "card-asset-sync.json")
        members = read(reports / "character-asset-sync.json")
        title = f"Sync Holodori portraits ({cards['imported_count']} cards, {members['imported_count']} members)"
        details = [f"Public source: `{cards.get('public_source_repository')}@{cards.get('public_source_commit')}`",
                   f"Catalogue revision: {cards['catalog_revision']}",
                   f"Cards imported / pending / errors: {cards['imported_count']} / {cards['pending_count']} / {cards['error_count']}",
                   f"Members imported / pending / errors: {members['imported_count']} / {members['pending_count']} / {members['error_count']}",
                   "WebP dimensions, provenance, generated data and staged paths validated. Verified partial batches can publish independently."]
    status = "eligible for automatic merge" if gate["safe"] else "manual review required"
    details += [f"Gate: **{status}**", *gate["reasons"]]
    if run_id := os.environ.get("GITHUB_RUN_ID"):
        details.append(f"Validation: https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run_id}")
    return title, "\n".join(f"- {line}" for line in details) + "\n"


def require_head(expected, *, run=command):
    if not re.fullmatch(r"[0-9a-f]{40}", expected) or run("git", "rev-parse", "HEAD") != expected:
        raise ValueError("Publication requires the exact validated commit")


def publish(expected, branch, title, encoded_body, *, run=command):
    require_head(expected, run=run)
    body = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "sync-pr-body.md"
    body.write_bytes(base64.b64decode(encoded_body, validate=True))
    rows = json.loads(run("gh", "pr", "list", "--base", "main", "--head", branch,
                          "--state", "open", "--json", "number"))
    if rows:
        number = str(rows[0]["number"])
        run("gh", "pr", "edit", number, "--title", title, "--body-file", str(body))
    else:
        run("gh", "pr", "create", "--base", "main", "--head", branch,
            "--title", title, "--body-file", str(body))
        rows = json.loads(run("gh", "pr", "list", "--base", "main", "--head", branch,
                              "--state", "open", "--json", "number"))
        if len(rows) != 1:
            raise ValueError("Could not identify the created sync PR")
        number = str(rows[0]["number"])
    return number


def merge(number, expected, repository, run_url, *, run=command):
    require_head(expected, run=run)
    pr = json.loads(run("gh", "pr", "view", number, "--json", "headRefOid,baseRefName,state"))
    if pr != {"headRefOid": expected, "baseRefName": "main", "state": "OPEN"}:
        raise ValueError("Sync PR no longer matches the validated candidate")
    base = run("git", "rev-parse", "HEAD^")
    if run("gh", "api", f"repos/{repository}/commits/main", "--jq", ".sha") != base:
        raise ValueError("main advanced after synchronization; regenerate and validate the candidate")
    run("gh", "api", "--method", "POST", f"repos/{repository}/statuses/{expected}",
        "-f", "state=success", "-f", "context=validate",
        "-f", "description=Sync validation and safety gate passed for this exact commit",
        "-f", f"target_url={run_url}")
    run("gh", "pr", "merge", number, "--squash", "--match-head-commit", expected)
    if run("gh", "pr", "view", number, "--json", "state", "--jq", ".state") != "MERGED":
        raise ValueError("Sync PR was not merged")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("describe", "publish", "merge"))
    parser.add_argument("kind", choices=("master", "portraits"), nargs="?")
    args = parser.parse_args()
    env = os.environ
    if args.action == "describe":
        if not args.kind:
            parser.error("describe requires master or portraits")
        title, body = description(args.kind)
        output(title=title, body=base64.b64encode(body.encode()).decode())
    elif args.action == "publish":
        output(number=publish(env["EXPECTED_HEAD"], env["SYNC_BRANCH"], env["PR_TITLE"], env["PR_BODY"]))
    else:
        merge(env["PR_NUMBER"], env["EXPECTED_HEAD"], env["GITHUB_REPOSITORY"],
              f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}")
        output(merged="true")


if __name__ == "__main__":
    main()
