"""Verify the signed S3 mirror's SQLite release against every JSON table.

The mirror inherited a specific old report from the retired publisher. Never
interpret that report as describing a new release or edit its contents.
"""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import tarfile
from tempfile import TemporaryDirectory

from . import master_source as source

# Git blob f8cfacaf0dedb56b2c373ebd27b2fbdfc622c739, last written by
# github-actions on 2026-12-10. A different mismatch must still be deferred.
LEGACY_REPORT = "dd24bb78a94754608da5addba92d1ebf542ee724e3a3bb14cfaf33417459ebd7"
PUBLISHER_ID = 368626759  # holodori-net-bot[bot]
METHOD = "signed-mirror-sqlite-v1"


def require(ok, reason):
    if not ok:
        raise ValueError(f"Master mirror: {reason}")


def known_mirror(commit):
    data = source.read_source(source.DATABASE_REPOSITORY, commit, "report.json")
    return sha256(data).hexdigest() == LEGACY_REPORT


def verify_publisher(commit, version, release, asset, revision):
    require(revision.get("sha") == commit
            and revision["commit"]["verification"]["verified"] is True
            and revision["commit"]["message"].strip() == f"chore(data): publish {version}"
            and all(actor and actor.get("id") == PUBLISHER_ID and actor.get("type") == "Bot"
                    for actor in (revision.get("author"), release.get("author"), asset.get("uploader"))),
            "unexpected publisher or unsigned publication")


def _stored(value):
    if isinstance(value, dict) and set(value) == {"name", "number"}:
        return value["number"]
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return value


def compare_tables(db, manifest, files):
    """Compare multisets, including duplicate multiplicity and protobuf defaults."""
    db.execute("PRAGMA trusted_schema=OFF")
    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite integrity failure")
    require(db.execute("PRAGMA foreign_key_check").fetchone() is None, "SQLite foreign key failure")
    meta = dict(db.execute("SELECT * FROM master_meta"))
    require(meta.get("schema_version") == "6" and meta.get("master_version") == manifest["masterVersion"],
            "SQLite schema or master version mismatch")
    paths = {}
    for name, count, paths_json in db.execute(
            "SELECT logical_table, row_count, json_paths_json FROM logical_tables"):
        require(re.fullmatch("[A-Za-z0-9]+", name), "invalid logical table")
        require(db.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] == count,
                f"invalid SQLite row count for {name}")
        remaining = count
        # Each language has a separate JSON file but shares one SQLite table.
        cols = [(r[1], r[2], r[3]) for r in db.execute(f'PRAGMA table_info("{name}")')]
        int64 = {r[0] for r in db.execute(
            "SELECT field_name FROM logical_fields WHERE logical_table=? AND proto_kind='integer64'", (name,))}
        defaults = {k: None if not required else "0" if k in int64 else 0 if typ == "INTEGER" else ""
                    for k, typ, required in cols}
        for path in json.loads(paths_json):
            require(path in files and path not in paths and Path(path).stem == name,
                    f"unexpected or duplicate SQLite path {path}")
            rows = json.loads(files[path])
            require(isinstance(rows, list), f"invalid rows in {path}")
            localized = path.startswith("languages/")
            sql = f'SELECT * FROM "{name}"'
            if localized:
                defaults["language"] = path.split("/")[1]
                sql += " WHERE language=?"
            records = Counter(db.execute(sql, (defaults["language"],) if localized else ()))
            for row in rows:
                require(isinstance(row, dict) and row.keys() <= defaults.keys()
                        and not (localized and "language" in row), f"unknown columns in {path}")
                value = tuple(_stored(row[k]) if k in row else default for k, default in defaults.items())
                require(records[value] > 0, f"SQLite/JSON content mismatch in {path}")
                records[value] -= 1
            require(not any(records.values()), f"unmatched SQLite rows in {path}")
            paths[path] = len(rows)
            remaining -= len(rows)
        require(remaining == 0, f"incomplete SQLite partition for {name}")
    require(paths == {r["path"]: r["rows"] for r in manifest["files"]}, "manifest paths/counts differ")
    require({p.split("/")[1] for p in paths if p.startswith("languages/")} == set(manifest["languages"]),
            "manifest languages differ")
    return meta["descriptor_sha256"]


def read_archive(commit, manifest, raw_manifest):
    # Read only whitelisted regular files into memory. Never extract archive paths.
    archive = source.request_bytes(f"https://codeload.github.com/{source.DATABASE_REPOSITORY}/tar.gz/{commit}")
    prefix = f"android-database-{commit}/"
    expected = {item["path"] for item in manifest["files"]} | {"manifest.json", "report.json"}
    files = {}
    budget = 384 * 1024**2
    with tarfile.open(fileobj=BytesIO(archive), mode="r|gz") as tar:
        for member in tar:
            path = member.name.removeprefix(prefix)
            if not member.name.startswith(prefix) or path not in expected:
                continue
            require(member.isfile() and path not in files and 0 <= member.size <= budget,
                    "invalid archive member")
            budget -= member.size
            files[path] = tar.extractfile(member).read()
    require(files.keys() == expected and files.pop("manifest.json") == raw_manifest
            and sha256(files.pop("report.json")).hexdigest() == LEGACY_REPORT, "archive metadata mismatch")
    return files


def contract_digest(contract, manifest):
    report = json.loads(source.read_source(source.CONTRACT_REPOSITORY, contract, "report.json"))
    descriptor = source.read_source(source.CONTRACT_REPOSITORY, contract, "descriptor-set.pb")
    expected = sha256(descriptor).hexdigest()
    require(report.get("schemaVersion") == 1 and report.get("app") == manifest["app"]
            and report["artifacts"]["descriptorSet"]["sha256"] == expected, "descriptor/app mismatch")
    return expected


@lru_cache(maxsize=1)
def verify_files(commit, version, contract, size, digest):
    """One verification per process, keyed by all immutable inputs, including on pinned replay."""
    require(all(re.fullmatch(r"[0-9a-f]{40}", x) for x in (commit, contract))
            and all(re.fullmatch(r"[0-9a-f]{64}", x) for x in (version, digest))
            and type(size) is int and 0 < size <= 512 * 1024**2, "invalid mirror pins")
    raw = source.read_source(source.DATABASE_REPOSITORY, commit, "manifest.json")
    manifest = json.loads(raw)
    source.validate_manifest(manifest)
    require(manifest["masterVersion"] == version and known_mirror(commit), "wrong mirror revision")
    expected = contract_digest(contract, manifest)
    url = f"https://github.com/{source.DATABASE_REPOSITORY}/releases/download/master-{version}/master.sqlite"
    data = source.request_bytes(url)
    require(len(data) == size and sha256(data).hexdigest() == digest, "SQLite download size/digest mismatch")
    files = read_archive(commit, manifest, raw)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "master.sqlite"
        path.write_bytes(data)
        del data
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            require(compare_tables(db, manifest, files) == expected, "SQLite descriptor mismatch")
    return manifest, files, expected


def replay(commit, publication):
    require(publication.get("method") == METHOD and publication["commit"] == commit
            and publication.get("legacy_report_sha256") == LEGACY_REPORT
            and publication.get("publisher_id") == PUBLISHER_ID
            and publication["tag"] == "master-" + publication["master_version"], "invalid pinned publication")
    manifest, files, expected = verify_files(commit, publication["master_version"], publication["contract_commit"],
                                             publication["sqlite_bytes"], publication["sqlite_sha256"])
    require(publication["descriptor_sha256"] == expected, "pinned descriptor mismatch")
    return manifest, files
