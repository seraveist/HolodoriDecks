"""Collect public portraits on Ubuntu. Transfer only hash-checked, normalized files."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path

from PIL import Image

from . import card_assets as cards, character_assets as members
from . import public_card_art as snapshot


def normalize(raw, group):
    if group == "cards":
        snapshot._validate_source_webp(raw, {})
        return snapshot._normalize_illustration_webp(raw)
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != "WEBP" or image.size != (256, 256):
            raise ValueError("Invalid member icon")
        image.load()
    return raw, 256, 256


def prepare(folder, before, floor):
    import httpx
    from .public_assets import lookup, key, fetch_object

    rows = {"cards": {}, "characters": {}}
    if not any(b["missing_count"] for b in before.values()):
        return rows
    with httpx.Client() as client:
        try:
            index = lookup(client)
        except httpx.HTTPError as exc:
            print("Public index unavailable:", type(exc).__name__)
            index = None
        if index and index["catalogRevision"] < floor:
            raise ValueError("Portrait index revision regressed")
        for group, prefix in (("cards", "img_card_full_"), ("characters", "img_chr_icon_normal_")):
            for target in before[group]["missing"]:
                ident, asset = target["id"], target["asset_id"]
                if Path(ident).name != ident:
                    raise ValueError("Invalid portrait identity")
                if index is None:
                    continue
                try:
                    path = key(index["files"], prefix + asset)
                    raw = fetch_object(client, path)
                except (FileNotFoundError, httpx.HTTPError) as exc:
                    print("Need fallback:", ident, type(exc).__name__)
                    continue
                data, width, height = normalize(raw, group)
                folder.mkdir(exist_ok=True, parents=True)
                (folder / f"{ident}.webp").write_bytes(data)
                rows[group][ident] = dict(asset_id=asset, source_type="holodori-net-public",
                    source_revision=index["revisionId"], source_path=path, source_sha256=Path(path).stem,
                    sha256=sha256(data).hexdigest(), width=width, height=height)
    missing = [t for t in before["cards"]["missing"] if t["id"] not in rows["cards"]]
    if missing:
        stage_snapshot(folder, missing, rows["cards"])
    return rows


def stage_snapshot(folder, missing, records):
    try:
        commit, manifest, indexed = snapshot.load_snapshot()
    except OSError as exc:
        print("Card snapshot unavailable:", type(exc).__name__)
        return
    for target in missing:
        ident = target["id"]
        illustration = indexed.get(ident, {}).get("illustration")
        if not illustration:
            continue
        try:
            data, record = snapshot.fetch_illustration(ident, target["asset_id"], illustration, manifest, commit)
        except OSError as exc:
            print("Need official fallback:", ident, type(exc).__name__)
            continue
        folder.mkdir(exist_ok=True, parents=True)
        (folder / f"{ident}.webp").write_bytes(data)
        records[ident] = record


def plan():
    folder = Path(os.environ["RUNNER_TEMP"]) / "public-art"
    before = {"cards": cards.audit_portraits(), "characters": members.audit_portraits()}
    floor = json.loads(Path("data/generated/chart-assets.json").read_bytes())["catalogRevision"]
    rows = prepare(folder, before, floor)
    pending = {k: before[k]["missing_count"] - len(rows[k]) for k in rows}
    digest = ""
    if any(rows.values()):
        payload = json.dumps(rows, sort_keys=True).encode()
        (folder / "manifest.json").write_bytes(payload)
        digest = sha256(payload).hexdigest()
    collector = "macos-26" if any(pending.values()) else "ubuntu-latest"
    print("Public imports", {k: len(v) for k, v in rows.items()}, "remaining", pending, collector)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"collector={collector}\nart_sha={digest}", file=out)
        print(f"cards_missing={pending['cards']}\nmembers_missing={pending['characters']}", file=out)


def restore(group, before, assets_dir, provenance_path):
    digest = os.getenv("PUBLIC_ART_SHA")
    if not digest:
        return []
    folder = Path(os.environ["RUNNER_TEMP"]) / "public-art"
    payload = (folder / "manifest.json").read_bytes()
    if sha256(payload).hexdigest() != digest:
        raise ValueError("Public portrait manifest mismatch")
    targets = {item["id"]: item["asset_id"] for item in before["missing"]}
    provenance = json.loads(provenance_path.read_bytes()) if provenance_path.exists() else {"version": 1}
    records = provenance.setdefault(group, {})
    imported = []
    for ident, row in json.loads(payload)[group].items():
        if ident not in targets or row["asset_id"] != targets[ident] or Path(ident).name != ident:
            raise ValueError("Unexpected staged portrait")
        dest = assets_dir / f"{ident}.webp"
        if dest.is_symlink() or (dest.exists() and not records.get(ident, {}).get("sha256")):
            raise ValueError("Refuse to overwrite an unmanaged portrait")
        raw = (folder / dest.name).read_bytes()
        if sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError("Staged portrait digest mismatch")
        assets_dir.mkdir(parents=True, exist_ok=True)
        row["replaced_existing"] = dest.exists()
        dest.write_bytes(raw)
        records[ident] = row
        imported.append(dict(row, id=ident))
    if imported:
        members._write_json(provenance_path, provenance)
    return imported


if __name__ == "__main__":
    plan()
