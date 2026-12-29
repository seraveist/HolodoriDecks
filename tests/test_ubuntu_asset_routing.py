"""Verify the Ubuntu path without making network calls."""
from hashlib import sha256
import io
import json
from pathlib import Path

import httpx
from PIL import Image
import pytest

from holodori_decksim import chart_assets, public_charts, public_assets as assets, public_portraits as art, sync


def obj(raw, ext):
    digest = sha256(raw).hexdigest()
    return f"objects/{digest[:2]}/{digest}.{ext}"


def test_public_lookup_constrains_requests_and_requires_content_digests():
    key = obj(b"sample", "sus")
    index = dict(schemaVersion=2, catalogRevision=12, versionCode=123, revisionId="123-12", files={})
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=index))) as c:
        assert assets.lookup(c) == index
        index["revisionId"] = "123-11"
        with pytest.raises(ValueError):
            assets.lookup(c)
        with pytest.raises(ValueError, match="hash"):
            assets.fetch_object(c, key)
        with pytest.raises(ValueError, match="Oversized"):
            assets.download(c, "lookup/latest.json", 2)
    for path in ("https://example.invalid/object", "../../file", key.replace(".sus", ".webp")):
        with pytest.raises(ValueError):
            assets.key({"cdn/a.sus/TextAsset/a.sus": path}, "a", True)


@pytest.mark.parametrize("case", ["same", "revision", "hash", "extra", "missing", "tool", "old",
                                  "master", "combo", "unsupported", "md5"])
def test_chart_reuse_never_accepts_a_new_binding(case):
    name = "chart_m0001_easy"
    path = f"cdn/{name}.sus/TextAsset/{name}.sus"
    files = {path: obj(b"source", "sus")}
    lookup = dict(revisionId="123-12", catalogRevision=12, files=files)
    chart = dict(chartAssetId=name, susSha256=sha256(b"source").hexdigest(), chartHash="a"*32)
    payload = dict(catalogRevision=12, source_commit="c", master_version="v", charts={"m0001:EASY": chart},
                   assetToolCommit=chart_assets.TOOL_COMMIT)
    hashes = {n: "h" for n in assets.CHART_INPUTS}
    retained = dict(commit="c", master_version="v", fileHashes=hashes.copy())
    if case == "revision": lookup.update(revisionId="123-13", catalogRevision=13)
    if case == "hash": files[path] = obj(b"other", "sus")
    if case == "extra": files[path.replace("0001", "0002")] = files[path]
    if case == "missing": files.clear()
    if case == "tool": payload["assetToolCommit"] = "changed"
    if case == "old": payload["source_commit"] = "other"
    if case == "master": hashes["MusicDifficulty.json"] = "changed"
    if case == "combo": hashes["MusicDifficultyChart.json"] = "changed"
    if case == "unsupported": chart["timelineUnavailable"] = "pending"
    if case == "md5": chart["chartHash"] = ""
    if case == "same":
        assert assets.chart_binding(lookup, payload, retained, 123, hashes) == "123-12"
    else:
        with pytest.raises(ValueError) as caught:
            assets.chart_binding(lookup, payload, retained, 123, hashes)
        assert isinstance(caught.value, assets.OfficialRequired) == (case in ("revision", "tool", "master", "combo"))


def test_forced_and_unbound_sync_cannot_use_public_replay(monkeypatch):
    monkeypatch.setenv("REPLAY_CHART_REVISION", "123-12")
    monkeypatch.delenv("EXPECTED_MASTER_PROOF", raising=False)
    for args in ({"force": True}, {"pinned": True}, {"commit": "a"*40}, {}):
        with pytest.raises(ValueError, match="Invalid chart replay"):
            sync.sync(**args)


@pytest.mark.parametrize("scenario", ["both", "partial", "transport", "manifest", "bytes", "format", "regressed"])
def test_portrait_transfer_and_fallback(monkeypatch, tmp_path, scenario):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    output = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    root = Path("data/generated")
    root.mkdir(parents=True)
    (root / "chart-assets.json").write_text('{"catalogRevision": 12}')
    files, bodies, before = {}, {}, {}
    for group, module, name, ident, size in [
        ("cards", art.cards, "img_card_full_A", "card-A", (768, 432)),
        ("characters", art.members, "img_chr_icon_normal_A", "chr-A", (256, 256)),
    ]:
        report = dict(missing_count=1, missing=[dict(id=ident, asset_id="A")])
        before[group] = report
        monkeypatch.setattr(module, "audit_portraits", lambda r=report: r)
        if scenario == "partial" and group == "characters":
            continue
        data = io.BytesIO()
        Image.new("RGB", size).save(data, format="WEBP")
        raw = b"invalid" if scenario == "format" else data.getvalue()
        key = obj(raw, "webp")
        files[f"cdn/{name}/Texture2D/{name}.webp"] = key
        bodies[key] = raw
    def lookup(client):
        if scenario == "transport":
            raise httpx.ConnectError("offline")
        return dict(catalogRevision=10 if scenario == "regressed" else 12,
                    revisionId="123-12", files=files)
    if scenario == "transport":
        monkeypatch.setattr(art.snapshot, "load_snapshot", lambda: ("a" * 40, {}, {}))
    monkeypatch.setattr(assets, "lookup", lookup)
    monkeypatch.setattr(assets, "fetch_object", lambda client, key: bodies[key])
    if scenario in ("format", "regressed"):
        with pytest.raises(ValueError):
            art.plan()
        assert not output.exists()
        return
    art.plan()
    plan = dict(s.split("=", 1) for s in output.read_text().splitlines())
    assert (plan["collector"] == "macos-26") == (scenario in ("partial", "transport"))
    if scenario == "transport":
        assert not plan["art_sha"]
        return
    monkeypatch.setenv("PUBLIC_ART_SHA", plan["art_sha"])
    dest = Path("cards")
    if scenario in ("manifest", "bytes"):
        Path("public-art", "manifest.json" if scenario == "manifest" else "card-A.webp").write_bytes(b"bad")
        with pytest.raises(ValueError):
            art.restore("cards", before["cards"], dest, Path("cards.json"))
        assert not dest.exists()
        return
    for group, report in before.items():
        restored = art.restore(group, report, Path(group), Path(group + ".json"))
        assert len(restored) == (0 if group == "characters" and scenario == "partial" else 1)
        for row in restored:
            data = Path(group, row["id"] + ".webp").read_bytes()
            assert sha256(data).hexdigest() == row["sha256"]
            assert row["source_revision"] == "123-12"


def test_replay_rechecks_floor_and_preserves_official_chart_identity(monkeypatch, tmp_path):
    from holodori_decksim import master_mirror

    retained = {"commit": "old"}
    charts = {"sample": {"chartHash": "2" * 32, "susSha256": "3" * 64}}
    original = {"source_commit": "old", "master_version": "one", "catalogRevision": 12, "charts": charts}
    payload = tmp_path / "chart-assets.json"
    payload.write_text(json.dumps(original))
    metadata = tmp_path / "upstream.json"
    metadata.write_text(json.dumps(retained))
    monkeypatch.setattr(sync, "GENERATED_DIR", tmp_path)
    monkeypatch.setattr(sync, "UPSTREAM_META_FILE", metadata)
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    monkeypatch.setattr(master_mirror, "replay", lambda *args: ({"app": {"versionCode": 123}}, {}))
    monkeypatch.setattr(assets, "lookup", lambda client: dict(revisionId="123-12", catalogRevision=12))
    monkeypatch.setattr(assets, "chart_binding", lambda *args: "123-12")
    snapshot = dict(changed=True, upstream_commit="new", master_version="two", publication={}, file_hashes={})
    with pytest.raises(ValueError, match="regressed"):
        sync._rebind_charts(snapshot, "123-11")
    observation = tmp_path / ".local/chart-assets/catalog-observation.json"
    observation.parent.mkdir(parents=True)
    observation.write_text('{"catalogRevision": 13}')
    with pytest.raises(ValueError, match="regressed"):
        sync._rebind_charts(snapshot, "123-12")
    assert json.loads(payload.read_bytes()) == original
    observation.write_text('{"catalogRevision": 12}')
    calls = []
    def verify(client, index, rows):
        calls.append(rows)
        if len(calls) == 1:
            raise ValueError("SUS mismatch")
        return rows
    monkeypatch.setattr(public_charts, "verify_public_charts", verify)
    with pytest.raises(ValueError, match="SUS mismatch"):
        sync._rebind_charts(dict(snapshot, changed=False), "123-12")
    assert json.loads(payload.read_bytes()) == original
    sync._rebind_charts(snapshot, "123-12")
    assert calls == [charts, charts]
    report = json.loads((tmp_path / ".local/chart-integrity/report.json").read_bytes())
    assert report["source_commit"] == "new" and report["charts"] == charts
    assert json.loads(payload.read_bytes()) == dict(original, source_commit="new", master_version="two")
    assert observation.read_text() == '{"catalogRevision": 12}'


@pytest.mark.parametrize("status, attempts", [(429, 3), (503, 3), (403, 1), (404, 1), (200, 1)])
def test_sus_retries_only_temporary_download_failures(monkeypatch, status, attempts):
    calls = []
    def get(request):
        calls.append(request.url)
        return httpx.Response(status, content=b"broken")
    monkeypatch.setattr(public_charts.time, "sleep", lambda _: None)
    with httpx.Client(transport=httpx.MockTransport(get)) as client:
        with pytest.raises(ValueError if status == 200 else httpx.HTTPStatusError):
            public_charts.fetch_sus(client, obj(b"valid", "sus"))
    assert len(calls) == attempts
