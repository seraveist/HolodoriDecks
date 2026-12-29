"""Probe the public index and representative objects, without writing game data."""
import json
import os
from pathlib import Path

import httpx

from holodori_decksim.card_assets import build_targets
from holodori_decksim.public_card_art import fetch_illustration, load_snapshot
from holodori_decksim.chart_assets import headers
from holodori_decksim.character_assets import ASSET_DIR, CHARACTERS_FILE, build_targets as members
from holodori_decksim.public_assets import fetch_object, lookup, key
from holodori_decksim.public_portraits import normalize


def probe(client, index):
    files = index["files"]
    data = json.loads(Path("data/generated/chart-assets.json").read_bytes())
    charts = data["charts"]
    targets = {t.card_id: t.asset_id for t in build_targets()}
    cards = sorted("img_card_full_" + asset for asset in targets.values())
    icons = sorted(t["bundle"] for t in members(CHARACTERS_FILE, ASSET_DIR))
    rows = [{"kind": "index", "revision": index["revisionId"], "files": len(files),
             "charts": sum(Path(key(files, c["chartAssetId"], True)).stem == c["susSha256"]
                           for c in charts.values()),
             "cards": sum(bool(key(files, n)) for n in cards),
             "icons": sum(bool(key(files, n)) for n in icons)}]
    samples = [(k, charts[k]["chartAssetId"], charts[k]) for k in ("m0049:EXPERT", "m0382:EXPERT")]
    managed = json.loads(Path("assets/card-portrait-sync.json").read_bytes())["cards"]
    recent = sorted("img_card_full_" + r["asset_id"] for r in managed.values()
                    if r.get("catalog_revision") == data["catalogRevision"])
    samples += [("card", n, None) for n in (recent[-7:] or [cards[0], cards[-1]])]
    samples += [("icon", n, None) for n in (icons[0], icons[-1])]
    for kind, name, chart in samples:
        row = {"kind": kind, "name": name, "verified": False}
        try:
            path = key(files, name, bool(chart))
            raw = fetch_object(client, path)
            if chart:
                if Path(path).stem != chart["susSha256"]:
                    raise ValueError("Chart differs from retained official data")
                values = headers(raw, chart["musicId"], chart["fullComboNoteCount"])
                if int(values["NORMAL_NOTE_COUNT"]) != chart["normalNoteCount"]:
                    raise ValueError("Note count mismatch")
                row["notes"] = chart["fullComboNoteCount"]
            else:
                _, width, height = normalize(raw, "cards" if kind == "card" else "characters")
                row["size"] = width, height
            row.update(verified=True, bytes=len(raw))
        except (httpx.HTTPError, OSError, ValueError) as exc:
            row["error"] = failure(exc)
        rows.append(row)
    # Exercise the secondary source even when the primary has every current card.
    snapshot = {"kind": "card-snapshot", "verified": False}
    try:
        commit, manifest, indexed = load_snapshot()
        available = sorted(k for k in targets if indexed.get(k, {}).get("illustration"))
        snapshot.update(commit=commit, available=len(available), targets=len(targets))
        if available:
            ident = available[-1]
            _, record = fetch_illustration(ident, targets[ident], indexed[ident]["illustration"], manifest, commit)
            snapshot.update(verified=True, name=ident, size=[record["width"], record["height"]])
    except (OSError, KeyError, TypeError, ValueError) as exc:
        snapshot["error"] = failure(exc)
    return [*rows, snapshot]


def failure(exc):
    return exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__


if __name__ == "__main__":
    try:
        with httpx.Client() as client:
            index = lookup(client)
            rows = probe(client, index)
    except (httpx.HTTPError, KeyError, ValueError, OSError, TypeError) as exc:
        rows = [{"kind": "index", "error": failure(exc)}]
    report = json.dumps(rows, indent=2)
    print(report)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print("### Public asset diagnostics\n\n~~~json\n" + report + "\n~~~", file=summary)
