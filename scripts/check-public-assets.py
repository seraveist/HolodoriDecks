"""Probe the public index and representative objects, without writing game data."""
import hashlib
import io
import json
import os
from pathlib import Path
import re

import httpx
from PIL import Image

from holodori_decksim.card_assets import build_targets
from holodori_decksim.chart_assets import headers
from holodori_decksim.character_assets import ASSET_DIR, CHARACTERS_FILE, build_targets as members

BASE = "https://assets.holodori.net/"


def download(client, path, limit):
    with client.stream("GET", BASE + path, timeout=40) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes(65536):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("Oversized response")
        return bytes(data)


def key(files, name, chart=False):
    kind, ext = ("TextAsset", "sus") if chart else ("Texture2D", "webp")
    bundle = name + ".sus" if chart else name
    path = files.get(f"cdn/{bundle}/{kind}/{name}.{ext}", "")
    match = re.fullmatch(r"objects/([a-f0-9]{2})/([a-f0-9]{64})\." + ext, path)
    if not match or not match[2].startswith(match[1]):
        raise ValueError("Missing or invalid object path")
    return path


def probe(client, index):
    files = index["files"]
    data = json.loads(Path("data/generated/chart-assets.json").read_bytes())
    charts = data["charts"]
    cards = sorted("img_card_full_" + t.asset_id for t in build_targets())
    icons = sorted(t["bundle"] for t in members(CHARACTERS_FILE, ASSET_DIR))
    rows = [{"kind": "index", "revision": index["revisionId"], "files": len(files),
             "charts": sum(Path(key(files, c["chartAssetId"], True)).stem == c["susSha256"]
                           for c in charts.values()),
             "cards": sum(bool(key(files, n)) for n in cards),
             "icons": sum(bool(key(files, n)) for n in icons)}]
    samples = [(k, charts[k]["chartAssetId"], charts[k]) for k in ("m0049:EXPERT", "m0382:EXPERT")]
    samples += [("card", n, None) for n in (cards[0], cards[-1])]
    samples += [("icon", n, None) for n in (icons[0], icons[-1])]
    for kind, name, chart in samples:
        row = {"kind": kind, "name": name, "verified": False}
        try:
            path = key(files, name, bool(chart))
            raw = download(client, path, 12 * 1024**2)
            digest = hashlib.sha256(raw).hexdigest()
            if digest != Path(path).stem or (chart and digest != chart["susSha256"]):
                raise ValueError("Object hash mismatch")
            if chart:
                values = headers(raw, chart["musicId"], chart["fullComboNoteCount"])
                if int(values["NORMAL_NOTE_COUNT"]) != chart["normalNoteCount"]:
                    raise ValueError("Note count mismatch")
                row["notes"] = chart["fullComboNoteCount"]
            else:
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format != "WEBP" or not (image.size == (256, 256) if kind == "icon"
                                                      else image.width >= 640 and image.width > image.height):
                        raise ValueError("Invalid artwork")
                    image.load()
                    row["size"] = image.size
            row.update(verified=True, bytes=len(raw))
        except (httpx.HTTPError, OSError, ValueError) as exc:
            row["error"] = failure(exc)
        rows.append(row)
    return rows


def failure(exc):
    return exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__


if __name__ == "__main__":
    try:
        with httpx.Client() as client:
            index = json.loads(download(client, "lookup/latest.json", 64 * 1024**2))
            rows = probe(client, index)
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        rows = [{"kind": "index", "error": failure(exc)}]
    report = json.dumps(rows, indent=2)
    print(report)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print("### Public asset diagnostics\n\n~~~json\n" + report + "\n~~~", file=summary)
