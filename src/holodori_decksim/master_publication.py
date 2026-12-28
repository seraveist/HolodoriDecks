"""Select a completed release and bind its metadata to one immutable commit."""
from __future__ import annotations

from hashlib import sha256
import json
import re

from . import master_mirror as mirror, master_source as source
from .master_source import DATABASE_REPOSITORY, PublicationVersionMismatch, request_bytes, snapshot_metadata


def publication_proof(publication):
    return sha256(json.dumps(publication, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _tag_commit(api, repository, tag):
    obj = api(f"git/ref/tags/{tag}", repository).get("object", {})
    seen = set()
    while True:
        sha = obj.get("sha", "") if isinstance(obj, dict) else ""
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("Invalid Master release tag object")
        if obj.get("type") == "commit":
            return sha
        if obj.get("type") != "tag" or sha in seen or len(seen) >= 8:
            raise ValueError("Invalid or cyclic Master release tag")
        seen.add(sha)
        obj = api(f"git/tags/{sha}", repository).get("object", {})


def _mirror_publication(api, commit, manifest, release, asset, retained):
    version = manifest["masterVersion"]
    mirror.verify_publisher(commit, version, release, asset, api(f"commits/{commit}?per_page=1"))
    app = manifest["app"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", app.get("versionName", "")):
        raise ValueError("Invalid Android version name")
    tag = f"v{app['versionName']}-{app['versionCode']}"
    contract = _tag_commit(api, source.CONTRACT_REPOSITORY, tag)
    digest = asset["digest"][7:]
    receipt = {"tag": release["tag_name"], "commit": commit, "master_version": version,
               "sqlite_sha256": digest, "sqlite_bytes": asset["size"], "method": mirror.METHOD,
               "contract_commit": contract, "descriptor_sha256": mirror.contract_digest(contract, manifest),
               "legacy_report_sha256": mirror.LEGACY_REPORT, "publisher_id": mirror.PUBLISHER_ID,
               "release_id": release["id"], "asset_id": asset["id"]}
    # Only an identical signed publication may reuse its receipt during a poll.
    if retained != receipt:
        mirror.replay(commit, receipt)
    return receipt


def resolve_publication(*, commit: str | None = None, tag: str | None = None,
                        fetch=request_bytes, validate=snapshot_metadata, retained=None) -> dict:
    if commit and tag:
        raise ValueError("Choose a release tag or an expected commit")

    def api(path, repository=DATABASE_REPOSITORY):
        result = json.loads(fetch(f"https://api.github.com/repos/{repository}/{path}"))
        if not isinstance(result, dict):
            raise ValueError("Invalid Master release API response")
        return result

    def read_metadata(sha):
        try:
            return validate(sha)
        except PublicationVersionMismatch:
            if not mirror.known_mirror(sha):
                raise
            manifest = json.loads(source.read_source(DATABASE_REPOSITORY, sha, "manifest.json"))
            source.validate_manifest(manifest)
            return manifest, None

    metadata = None
    if commit is not None:
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("An immutable Master commit is required")
        metadata = read_metadata(commit)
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
    resolved = _tag_commit(api, DATABASE_REPOSITORY, release_tag)
    if commit and resolved != commit:
        raise ValueError(f"Master release tag moved: expected={commit}, actual={resolved}")
    try:
        manifest, report = metadata or read_metadata(resolved)
        if release_tag != "master-" + manifest["masterVersion"]:
            raise ValueError("release tag/manifest version mismatch")
        assets = release.get("assets", [])
        if not isinstance(assets, list) or any(not isinstance(asset, dict) for asset in assets):
            raise ValueError("invalid release asset list")
        assets = [asset for asset in assets if asset.get("name") == "master.sqlite"]
        if (len(assets) != 1 or assets[0].get("state") != "uploaded"
                or type(assets[0].get("size")) is not int or assets[0]["size"] <= 0
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(assets[0].get("digest")))):
            raise ValueError("Missing or invalid SQLite release asset")
        if report is None:
            return _mirror_publication(api, resolved, manifest, release, assets[0], retained)
        sqlite = report.get("outputs", {}).get("masterSqlite", {})
        if (sqlite.get("path") != "master.sqlite" or not isinstance(sqlite.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", sqlite["sha256"])
                or type(sqlite.get("bytes")) is not int or sqlite["bytes"] <= 0
                or sqlite.get("rows") != manifest["databases"]["rows"]):
            raise ValueError("invalid SQLite publication report")
        if (assets[0].get("size") != sqlite["bytes"]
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
