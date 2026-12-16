"""Select a completed release and bind its metadata to one immutable commit."""
from __future__ import annotations

import json
import re

from .master_source import DATABASE_REPOSITORY, PublicationVersionMismatch, request_bytes, snapshot_metadata


def resolve_publication(*, commit: str | None = None, tag: str | None = None,
                        fetch=request_bytes, validate=snapshot_metadata) -> dict:
    if commit and tag:
        raise ValueError("Choose a release tag or an expected commit")

    def api(path):
        result = json.loads(fetch(f"https://api.github.com/repos/{DATABASE_REPOSITORY}/{path}"))
        if not isinstance(result, dict):
            raise ValueError("Invalid Master release API response")
        return result

    metadata = None
    if commit is not None:
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("An immutable Master commit is required")
        metadata = validate(commit)
        tag = "master-" + metadata[0]["masterVersion"]
    if tag is not None and not re.fullmatch(r"master-[0-9a-f]{64}", tag):
        raise ValueError("Invalid Master release tag")
    release = api(f"releases/tags/{tag}" if tag else "releases/latest")
    release_tag = release.get("tag_name", "")
    if (release.get("draft") is not False or release.get("prerelease") is not False
            or not release.get("published_at") or not isinstance(release_tag, str)
            or not re.fullmatch(r"master-[0-9a-f]{64}", release_tag)
            or (tag and tag != release_tag)):
        raise ValueError("Master release is not a completed stable publication")
    # target_commitish may be 'main'. Resolve the tag object, never that moving ref.
    obj = api(f"git/ref/tags/{release_tag}").get("object", {})
    seen = set()
    while True:
        sha = obj.get("sha", "") if isinstance(obj, dict) else ""
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("Invalid Master release tag object")
        if obj.get("type") == "commit":
            break
        if obj.get("type") != "tag" or sha in seen or len(seen) >= 8:
            raise ValueError("Invalid or cyclic Master release tag")
        seen.add(sha)
        obj = api(f"git/tags/{sha}").get("object", {})
    resolved = sha
    if commit and resolved != commit:
        raise ValueError(f"Master release tag moved: expected={commit}, actual={resolved}")
    try:
        manifest, report = metadata or validate(resolved)
        if release_tag != "master-" + manifest["masterVersion"]:
            raise ValueError("release tag/manifest version mismatch")
        sqlite = report.get("outputs", {}).get("masterSqlite", {})
        assets = release.get("assets", [])
        if not isinstance(assets, list) or any(not isinstance(asset, dict) for asset in assets):
            raise ValueError("invalid release asset list")
        assets = [asset for asset in assets if asset.get("name") == "master.sqlite"]
        if (sqlite.get("path") != "master.sqlite" or not isinstance(sqlite.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", sqlite["sha256"])
                or type(sqlite.get("bytes")) is not int or sqlite["bytes"] <= 0
                or sqlite.get("rows") != manifest["databases"]["rows"]):
            raise ValueError("invalid SQLite publication report")
        if (len(assets) != 1 or assets[0].get("state") != "uploaded"
                or assets[0].get("size") != sqlite["bytes"]
                or assets[0].get("digest") != "sha256:" + sqlite["sha256"]):
            raise ValueError("SQLite release asset/report hash, size or upload state mismatch")
    except PublicationVersionMismatch:
        raise
    except ValueError as error:
        raise ValueError(f"{release_tag} at {resolved}: {error}") from error
    return {"tag": release_tag, "commit": resolved, "master_version": manifest["masterVersion"],
            "sqlite_sha256": sqlite["sha256"], "sqlite_bytes": sqlite["bytes"]}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="inspect a specific release instead of latest")
    print(json.dumps(resolve_publication(tag=parser.parse_args().tag), indent=2))
