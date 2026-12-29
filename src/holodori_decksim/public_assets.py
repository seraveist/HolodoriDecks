"""Read-only public asset lookup. Content addresses never replace official chart IDs."""
from hashlib import sha256
import json
from pathlib import Path
import re

import httpx

BASE = "https://assets.holodori.net/"
CHART_INPUTS = ("MusicDifficulty.json", "MusicDifficultyChart.json")


def download(client, path, limit):
    with client.stream("GET", BASE + path, timeout=40) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes(65536):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("Oversized response")
        return bytes(data)


def lookup(client):
    index = json.loads(download(client, "lookup/latest.json", 64 * 1024**2))
    if (not isinstance(index, dict) or index.get("schemaVersion") != 2
            or not isinstance(index.get("files"), dict)
            or not re.fullmatch(r"[0-9]+", str(index.get("versionCode")))
            or type(index.get("catalogRevision")) is not int or index["catalogRevision"] < 1
            or index.get("revisionId") != f"{index['versionCode']}-{index['catalogRevision']}"):
        raise ValueError("Invalid public asset revision")
    return index


def key(files, name, chart=False):
    kind, ext = ("TextAsset", "sus") if chart else ("Texture2D", "webp")
    bundle = name + ".sus" if chart else name
    path = files.get(f"cdn/{bundle}/{kind}/{name}.{ext}")
    if path is None:
        raise FileNotFoundError(name)
    match = re.fullmatch(r"objects/([a-f0-9]{2})/([a-f0-9]{64})\." + ext, str(path))
    if not match or not match[2].startswith(match[1]):
        raise ValueError("Invalid object path")
    return path


def fetch_object(client, path):
    raw = download(client, path, 12 * 1024**2)  # one bounded public object
    if sha256(raw).hexdigest() != Path(path).stem:
        raise ValueError("Public asset hash mismatch")
    return raw


class OfficialRequired(ValueError):
    """A changed release requires fresh official identities."""


def chart_binding(index, assets, retained, app_code, hashes):
    """Reuse only the exact same official release of an unchanged set of charts."""
    from .chart_assets import TOOL_COMMIT
    if (assets["source_commit"] != retained["commit"] or assets["master_version"] != retained["master_version"]
            or not assets["charts"] or index["catalogRevision"] < assets["catalogRevision"]):
        raise ValueError("Invalid retained binding or regressed public catalogue")
    if (index["revisionId"] != f"{app_code}-{assets['catalogRevision']}"
            or assets["assetToolCommit"] != TOOL_COMMIT
            or any(hashes[n] != retained["fileHashes"][n] for n in CHART_INPUTS)):
        raise OfficialRequired("Chart inputs or catalogue changed")
    files = index["files"]
    names = {v["chartAssetId"] for v in assets["charts"].values()}
    available = {m[1] for path in files if (m := re.fullmatch(
        r"cdn/(chart_m[0-9]+_(?:easy|normal|hard|expert))\.sus/TextAsset/\1\.sus", path))}
    if names != available or len(names) != len(assets["charts"]):
        raise ValueError("Chart membership changed")
    for row in assets["charts"].values():
        if (Path(key(files, row["chartAssetId"], True)).stem != row["susSha256"]
                or not re.fullmatch(r"[a-f0-9]{16,32}", row["chartHash"]) or "timelineUnavailable" in row):
            raise ValueError("Chart content or timeline changed")
    return index["revisionId"]
