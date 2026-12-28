"""Exercise the signed mirror with a real SQLite file and compressed archive."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import sqlite3
import tarfile
from types import SimpleNamespace

import pytest

from holodori_decksim import master_mirror as mirror, master_source as source, sync
from holodori_decksim.master_publication import publication_proof, resolve_publication

COMMIT, CONTRACT, VERSION = "a" * 40, "b" * 40, "c" * 64
TAG = "master-" + VERSION


def encoded(value):
    return json.dumps(value).encode()


@pytest.fixture
def signed(tmp_path, monkeypatch):
    mirror.verify_files.cache_clear()
    locales = ["kor", "jpn", "eng"]
    paths = [f"languages/{language}/LangCard.json" for language in locales]
    tables = {path: [{"id": "a", "text": lang}] for lang, path in zip(locales, paths)}
    tables["tables/Card.json"] = [{"id": 1}, {"id": 2, "rarity": {"number": 5, "name": "STAR"}}]
    manifest = dict(schemaVersion=1, masterVersion=VERSION, languages=locales,
                    app=dict(versionName="1.2.3", versionCode=123),
                    files=[dict(path=k, rows=len(v)) for k, v in tables.items()],
                    databases=dict(packs=4, tables=4, rows=5))
    legacy = dict(schemaVersion=1, state="completed", success=True, masterVersion="d" * 64)
    monkeypatch.setattr(mirror, "LEGACY_REPORT", sha256(encoded(legacy)).hexdigest())
    descriptor = b"contract"
    digest = sha256(descriptor).hexdigest()
    report = dict(schemaVersion=1, app=manifest["app"].copy(), artifacts={"descriptorSet": {"sha256": digest}})
    path = tmp_path / "master.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
          CREATE TABLE master_meta(k TEXT,v TEXT);
          CREATE TABLE logical_tables(logical_table TEXT, row_count INTEGER, json_paths_json TEXT);
          CREATE TABLE logical_fields(logical_table TEXT, field_name TEXT, proto_kind TEXT);
          CREATE TABLE Card(id INTEGER, rarity INTEGER NOT NULL);
          CREATE TABLE LangCard(language TEXT, id TEXT, text TEXT);
          INSERT INTO Card VALUES(2,5),(1,0);
        """)
        db.executemany("INSERT INTO master_meta VALUES(?,?)", [
            ("schema_version", "6"), ("master_version", VERSION), ("descriptor_sha256", digest)])
        db.executemany("INSERT INTO logical_tables VALUES(?,?,?)", [
            ("Card", 2, json.dumps(["tables/Card.json"])), ("LangCard", 3, json.dumps(paths))])
        db.executemany("INSERT INTO LangCard VALUES(?,?,?)", [(x, "a", x) for x in locales])
        db.commit()
    data = path.read_bytes()
    bot = dict(type="Bot", id=mirror.PUBLISHER_ID)
    asset = dict(id=3, name="master.sqlite", size=len(data), digest="sha256:" + sha256(data).hexdigest(),
                 state="uploaded", uploader=bot.copy())
    release = dict(id=7, author=bot.copy(), draft=False, prerelease=False, published_at="2026-12-25",
                   tag_name=TAG, assets=[asset])
    revision = dict(sha=COMMIT, author=bot.copy(), commit=dict(
        message=f"chore(data): publish {VERSION}", verification=dict(verified=True)))
    api = {f"android-database/{path}": release for path in ("releases/latest", "releases/tags/" + TAG)}
    api.update({f"android-database/git/ref/tags/{TAG}": dict(object=dict(type="commit", sha=COMMIT)),
                f"android-database/commits/{COMMIT}?per_page=1": revision,
                "android-protos/git/ref/tags/v1.2.3-123": dict(object=dict(type="commit", sha=CONTRACT))})

    def read(repo, commit, name):
        if repo == source.CONTRACT_REPOSITORY:
            assert commit == CONTRACT
            return {"descriptor-set.pb": descriptor, "report.json": encoded(report)}[name]
        assert repo == source.DATABASE_REPOSITORY and commit == COMMIT
        return encoded({"manifest.json": manifest, "report.json": legacy}[name])

    def download(url):
        if url.endswith("/master.sqlite"):
            assert f"/releases/download/{TAG}/" in url
            return data
        assert url.endswith("/tar.gz/" + COMMIT)
        buffer = BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, rows in {**tables, "manifest.json": manifest, "report.json": legacy}.items():
                info = tarfile.TarInfo(f"android-database-{COMMIT}/{name}")
                info.size = len(encoded(rows))
                archive.addfile(info, BytesIO(encoded(rows)))
        return buffer.getvalue()

    monkeypatch.setattr(source, "read_source", read)
    monkeypatch.setattr(source, "request_bytes", download)
    yield SimpleNamespace(resolve=lambda **kw: resolve_publication(
        fetch=lambda url: encoded(api[url.split("/holodori-net/")[1]]), **kw),
        legacy=legacy, revision=revision, report=report, manifest=manifest,
        asset=asset, release=release, tables=tables)
    mirror.verify_files.cache_clear()


def test_verified_release_replays_only_the_bound_files(signed):
    receipt = signed.resolve()
    assert receipt == signed.resolve(commit=COMMIT) == signed.resolve(tag=TAG)
    assert receipt["method"] == mirror.METHOD and receipt["contract_commit"] == CONTRACT
    with pytest.raises(source.PublicationVersionMismatch):
        source.snapshot_metadata(COMMIT)
    manifest, files = mirror.replay(COMMIT, receipt)
    assert manifest == signed.manifest and {k: json.loads(v) for k, v in files.items()} == signed.tables
    for key in ("descriptor_sha256", "legacy_report_sha256", "sqlite_sha256"):
        with pytest.raises(ValueError):
            mirror.replay(COMMIT, {**receipt, key: "0" * 64})


@pytest.mark.parametrize("mutation", ["unsigned", "other_bot", "actor", "uploader", "message", "size", "digest",
    "descriptor", "app", "duplicate", "language", "missing", "counts", "legacy", "failed", "changed_row"])
def test_bad_mirror_is_never_a_runnable_release(signed, mutation):
    if mutation == "unsigned": signed.revision["commit"]["verification"]["verified"] = False
    if mutation == "other_bot": signed.revision["author"]["id"] += 1
    if mutation == "actor": signed.release["author"]["type"] = "User"
    if mutation == "uploader": signed.asset["uploader"]["id"] += 1
    if mutation == "message": signed.revision["commit"]["message"] = "other"
    if mutation == "size": signed.asset["size"] += 1
    if mutation == "digest": signed.asset["digest"] = "sha256:" + "0" * 64
    if mutation == "descriptor": signed.report["artifacts"]["descriptorSet"]["sha256"] = "0" * 64
    if mutation == "app": signed.report["app"]["versionCode"] += 1
    if mutation == "duplicate": signed.tables["tables/Card.json"][1] = {"id": 1}
    if mutation == "language": signed.manifest["languages"].append("cht")
    if mutation == "missing": signed.tables.pop("languages/kor/LangCard.json")
    if mutation == "counts": signed.manifest["databases"]["rows"] += 1
    if mutation == "legacy": signed.legacy["masterVersion"] = "f" * 64
    if mutation == "failed": signed.legacy["success"] = False
    if mutation == "changed_row": signed.tables["languages/kor/LangCard.json"][0]["text"] = "different"
    with pytest.raises(ValueError) as error:
        signed.resolve()
    assert isinstance(error.value, source.PublicationVersionMismatch) == (mutation == "legacy")


def test_same_commit_replaced_asset_stops_before_normalization(signed, monkeypatch):
    before = signed.resolve()
    signed.asset["id"] += 1
    monkeypatch.setenv("EXPECTED_MASTER_PROOF", publication_proof(before))
    monkeypatch.setattr(sync, "resolve_publication", signed.resolve)
    monkeypatch.setattr(sync, "AndroidMaster", lambda *a, **kw: pytest.fail("started collection"))
    with pytest.raises(ValueError, match="changed after preflight"):
        sync._resolve_snapshot(commit=COMMIT)


def test_fast_poll_still_checks_publisher_and_does_not_reuse_replaced_assets(signed, monkeypatch):
    receipt = signed.resolve()
    mirror.verify_files.cache_clear()
    calls = []
    verify = mirror.replay
    def replay(commit, row):
        calls.append(row["asset_id"])
        return verify(commit, row)
    monkeypatch.setattr(mirror, "replay", replay)
    assert signed.resolve(retained=receipt) == receipt
    assert not calls and mirror.verify_files.cache_info().currsize == 0
    assert signed.resolve() == receipt
    signed.asset["id"] += 1
    assert signed.resolve(retained=receipt) != receipt
    assert calls == [receipt["asset_id"], signed.asset["id"]]
    signed.asset["id"] -= 1
    signed.revision["commit"]["verification"]["verified"] = False
    with pytest.raises(ValueError):
        signed.resolve(retained=receipt)
