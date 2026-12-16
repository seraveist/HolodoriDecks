#!/usr/bin/env python3
"""Reject incomplete upstream publications on Ubuntu, before queueing macOS."""
import json
import os
from pathlib import Path
import re

from holodori_decksim.master_source import DATABASE_REPOSITORY, request_bytes, snapshot_metadata


def plan(current: dict, *, lightweight: bool, resolve, validate=snapshot_metadata) -> dict:
    if current.get("repository") != DATABASE_REPOSITORY or current.get("ref") != "main":
        raise ValueError("Unexpected Master source configuration")
    commit = resolve()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid upstream commit")
    manifest, _ = validate(commit)
    return {"run_sync": not lightweight or current.get("commit") != commit,
            "upstream_commit": commit, "master_version": manifest["masterVersion"]}


def main():
    current = json.loads(Path("data/upstream.json").read_text())
    result = plan(current, lightweight=os.environ.get("SCHEDULE") == "37 0-22/2 * * *",
                  resolve=lambda: json.loads(request_bytes(
                      f"https://api.github.com/repos/{DATABASE_REPOSITORY}/commits/main"))["sha"])
    lines = "\n".join(f"{key}={str(value).lower() if isinstance(value, bool) else value}"
                      for key, value in result.items()) + "\n"
    print(lines, end="")
    for variable in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        if target := os.environ.get(variable):
            with open(target, "a", encoding="utf-8") as stream:
                stream.write(lines)


if __name__ == "__main__":
    main()
