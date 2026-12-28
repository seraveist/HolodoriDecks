#!/usr/bin/env python3
"""Plan collection, defer mismatched upstream reports, and fail on other errors."""
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tarfile

from holodori_decksim.master_source import DATABASE_REPOSITORY, PublicationVersionMismatch
from holodori_decksim.master_publication import publication_proof, resolve_publication


def plan(current: dict, *, lightweight: bool, resolve=None) -> dict:
    if current.get("repository") != DATABASE_REPOSITORY:
        raise ValueError("Unexpected Master source configuration")
    try:
        publication = resolve() if resolve else resolve_publication(
            retained=current.get("publication") if lightweight else None)
    except PublicationVersionMismatch as error:
        # Defer only when a coherent, committed snapshot is available to retain.
        manifest = json.loads(Path("data/generated/manifest.json").read_text())
        if (not re.fullmatch(r"[0-9a-f]{40}", str(current.get("commit", "")))
                or not re.fullmatch(r"[0-9a-f]{64}", str(current.get("master_version", "")))
                or manifest.get("source_repository") != DATABASE_REPOSITORY
                or manifest.get("source_commit") != current.get("commit")
                or manifest.get("master_version") != current.get("master_version")):
            raise ValueError("Cannot defer Master sync without a coherent retained snapshot") from error
        return {"status": "deferred", "run_sync": False, "reason": str(error)}
    if (current.get("commit") == publication["commit"] and current.get("publication")
            and current["publication"] != publication):
        raise ValueError("Publication changed for the retained commit. Review release and contract pins.")
    run_sync = not lightweight or current.get("commit") != publication["commit"]
    result = {"status": "ready" if run_sync else "unchanged", "run_sync": run_sync,
              "publication_method": publication.get("method", "completed-report"),
              "publication_proof": publication_proof(publication),
              "upstream_commit": publication["commit"], "upstream_tag": publication["tag"],
              "master_version": publication["master_version"]}
    if run_sync:
        revision = replay_revision(current, publication) if os.getenv("ALLOW_CHART_REPLAY") == "true" else ""
        result.update(collector="ubuntu-latest" if revision else "macos-26", replay_revision=revision)
    return result


def replay_revision(current, publication):
    """Only try a pinned replay after a full master verification."""
    from hashlib import sha256
    import httpx
    from holodori_decksim import master_mirror, public_assets
    if publication.get("method") != master_mirror.METHOD:
        return ""
    manifest, files = master_mirror.replay(publication["commit"], publication)
    hashes = {n: sha256(files["tables/" + n]).hexdigest() for n in public_assets.CHART_INPUTS}
    try:
        assets = json.loads(Path("data/generated/chart-assets.json").read_bytes())
        with httpx.Client() as client:
            index = public_assets.lookup(client)
        return public_assets.chart_binding(index, assets, current, manifest["app"]["versionCode"], hashes)
    except (httpx.HTTPError, ValueError, OSError, KeyError, TypeError) as error:
        print(f"Public chart check: {type(error).__name__}. Require official collection.")
        return ""


def main():
    from holodori_decksim.sync import NORMALIZER_VERSION
    current = json.loads(Path("data/upstream.json").read_text())
    report = {"retained_commit": current.get("commit")}
    try:
        result = plan(current, lightweight=(os.environ.get("SCHEDULE") == "37 0-22/2 * * *"
                                            and os.getenv("OVERDUE_CATALOG") != "true"
                                            and current.get("normalizerVersion") == NORMALIZER_VERSION))
        report.update(result)
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, tarfile.TarError) as error:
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
    if report["status"] == "deferred":
        message = report["reason"].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::warning title=Master synchronization deferred::{message}")
    lines = "\n".join(f"{key}={str(value).lower() if isinstance(value, bool) else value}"
                      for key, value in result.items() if key != "reason") + "\n"
    print(lines, end="")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(lines)


if __name__ == "__main__":
    main()
