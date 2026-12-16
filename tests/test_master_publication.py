"""The consumer accepts one complete release, never a mixed or moving publication."""
import json
from types import SimpleNamespace

import pytest

from holodori_decksim import master_publication as publication, master_source, sync

COMMIT, TAG_OBJECT, VERSION, DIGEST = "a" * 40, "b" * 40, "c" * 64, "d" * 64
TAG = "master-" + VERSION


@pytest.fixture
def published(monkeypatch):
    manifest = dict(schemaVersion=1, masterVersion=VERSION, languages=["kor", "eng", "jpn"],
                    app={"versionCode": 100}, files=[{"path": "tables/Card.json", "rows": 1}],
                    databases={"packs": 1, "tables": 1, "rows": 1})
    sqlite = dict(path="master.sqlite", sha256=DIGEST, bytes=4096, rows=1)
    report = dict(schemaVersion=1, success=True, state="completed", masterVersion=VERSION,
                  app=manifest["app"], languages=manifest["languages"],
                  inputs={"contractRevision": "e" * 40}, outputs={**manifest["databases"], "masterSqlite": sqlite})
    asset = dict(name="master.sqlite", state="uploaded", size=4096, digest="sha256:" + DIGEST)
    release = dict(draft=False, prerelease=False, published_at="2026-12-16T00:00:00Z",
                   tag_name=TAG, target_commitish="main", assets=[asset])
    responses = {"releases/latest": release, f"releases/tags/{TAG}": release,
                 f"git/ref/tags/{TAG}": {"object": {"type": "tag", "sha": TAG_OBJECT}},
                 f"git/tags/{TAG_OBJECT}": {"object": {"type": "commit", "sha": COMMIT}}}
    reads = []
    def fetch(url):
        path = url.split(f"/{master_source.DATABASE_REPOSITORY}/", 1)[1]
        reads.append(path)
        return json.dumps(responses[path]).encode()
    def read(repository, commit, path):
        assert repository == master_source.DATABASE_REPOSITORY and commit == COMMIT
        return json.dumps({"manifest.json": manifest, "report.json": report}[path]).encode()
    monkeypatch.setattr(master_source, "read_source", read)
    return SimpleNamespace(manifest=manifest, report=report, sqlite=sqlite, asset=asset,
                           release=release, responses=responses, reads=reads, fetch=fetch)


@pytest.mark.parametrize("mode", ["latest", "tag", "commit", "lightweight-tag"])
def test_resolve_uses_the_release_tag_commit_and_uploaded_digest(published, mode):
    args = {"tag": TAG} if mode == "tag" else {"commit": COMMIT} if mode == "commit" else {}
    if mode == "lightweight-tag":
        published.responses[f"git/ref/tags/{TAG}"]["object"] = {"type": "commit", "sha": COMMIT}
    result = publication.resolve_publication(fetch=published.fetch, **args)
    assert result == dict(commit=COMMIT, tag=TAG, master_version=VERSION, sqlite_sha256=DIGEST, sqlite_bytes=4096)
    assert not any(path.endswith("/main") for path in published.reads)
    assert ("releases/latest" in published.reads) == (mode in {"latest", "lightweight-tag"})


@pytest.mark.parametrize("mutation", ["draft", "prerelease", "unpublished", "tag-version", "tag-type",
    "cycle", "report-version", "invalid-version", "hash", "size", "uploading", "missing", "duplicate", "rows", "digest-missing"])
def test_partial_or_inconsistent_publication_fails_before_collection(published, mutation):
    if mutation in {"draft", "prerelease"}: published.release[mutation] = True
    if mutation == "unpublished": published.release["published_at"] = None
    if mutation == "tag-version":
        other = "master-" + "f" * 64
        published.release["tag_name"] = other
        published.responses[f"git/ref/tags/{other}"] = published.responses[f"git/ref/tags/{TAG}"]
    if mutation == "tag-type": published.responses[f"git/tags/{TAG_OBJECT}"]["object"]["type"] = "tree"
    if mutation == "cycle": published.responses[f"git/tags/{TAG_OBJECT}"]["object"] = {"type": "tag", "sha": TAG_OBJECT}
    if mutation == "report-version": published.report["masterVersion"] = "f" * 64
    if mutation == "invalid-version": published.report["masterVersion"] = None
    if mutation == "hash": published.asset["digest"] = "sha256:" + "f" * 64
    if mutation == "size": published.asset["size"] += 1
    if mutation == "uploading": published.asset["state"] = "new"
    if mutation == "missing": published.release["assets"] = []
    if mutation == "duplicate": published.release["assets"] *= 2
    if mutation == "rows": published.sqlite["rows"] += 1
    if mutation == "digest-missing": published.asset.pop("digest")
    with pytest.raises(ValueError) as error:
        publication.resolve_publication(fetch=published.fetch)
    assert isinstance(error.value, master_source.PublicationVersionMismatch) == (mutation == "report-version")


def test_tag_movement_between_preflight_and_collection_is_rejected(published):
    published.responses[f"git/tags/{TAG_OBJECT}"]["object"]["sha"] = "f" * 40
    with pytest.raises(ValueError, match="tag moved"):
        publication.resolve_publication(commit=COMMIT, fetch=published.fetch)


@pytest.mark.parametrize("error_type", [ValueError, master_source.PublicationVersionMismatch])
def test_rejected_release_cannot_reach_normalization_or_chart_writes(monkeypatch, error_type):
    def reject(**kwargs):
        raise error_type("incomplete release")
    monkeypatch.setattr(sync, "resolve_publication", reject)
    monkeypatch.setattr(sync, "AndroidMaster", lambda _: pytest.fail("collection started"))
    with pytest.raises(ValueError, match="incomplete release"):
        sync.sync(force=True)


def test_pinned_reproduction_does_not_depend_on_mutable_releases(monkeypatch):
    monkeypatch.setattr(sync, "resolve_publication", lambda **kwargs: pytest.fail("release API read"))
    monkeypatch.setattr(sync, "_read_json_file", lambda *args: {"repository": master_source.DATABASE_REPOSITORY, "commit": COMMIT})
    class Captured(Exception): pass
    def capture(commit):
        assert commit == COMMIT
        raise Captured
    monkeypatch.setattr(sync, "AndroidMaster", capture)
    with pytest.raises(Captured): sync._resolve_snapshot(pinned=True)
