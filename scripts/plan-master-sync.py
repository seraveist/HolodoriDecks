#!/usr/bin/env python3
"""Reject incomplete upstream publications on Ubuntu, before queueing macOS."""
import json
import os
from pathlib import Path
import sys

from holodori_decksim.master_source import DATABASE_REPOSITORY
from holodori_decksim.master_publication import resolve_publication


def plan(current: dict, *, lightweight: bool, resolve=resolve_publication) -> dict:
    if current.get("repository") != DATABASE_REPOSITORY:
        raise ValueError("Unexpected Master source configuration")
    publication = resolve()
    return {"run_sync": not lightweight or current.get("commit") != publication["commit"],
            "upstream_commit": publication["commit"], "upstream_tag": publication["tag"],
            "master_version": publication["master_version"]}


def main():
    current = json.loads(Path("data/upstream.json").read_text())
    report = {"retained_commit": current.get("commit")}
    try:
        result = plan(current, lightweight=os.environ.get("SCHEDULE") == "37 0-22/2 * * *")
        report.update(status="ready" if result["run_sync"] else "unchanged", **result)
    except (ValueError, OSError) as error:
        report.update(status="blocked", error=str(error))
    target = Path(".local/master-publication/report.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    target.write_text(text, encoding="utf-8")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write("## Master publication\n\n```json\n" + text + "```\n")
    if report["status"] == "blocked":
        print(text, end="")
        sys.exit(1)
    lines = "\n".join(f"{key}={str(value).lower() if isinstance(value, bool) else value}"
                      for key, value in result.items()) + "\n"
    print(lines, end="")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(lines)


if __name__ == "__main__":
    main()
