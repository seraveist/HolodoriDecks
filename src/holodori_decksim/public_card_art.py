from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen

from .card_assets import ASSET_DIR, CARDS_FILE, PROVENANCE_FILE, ROOT, audit_portraits, build_targets

PUBLIC_ART_REPOSITORY = "asciisyaez/yagoo-dori"
PUBLIC_ART_REF = "main"
PUBLIC_ART_MANIFEST_PATH = "data/generated/card-art-manifest.json"
PUBLIC_ART_WEB_ROOT = "apps/web/public"
PUBLIC_ART_ASSET_CLASS = "card-illustration"
PUBLIC_ART_MAX_DIMENSION = 768
PUBLIC_ART_WEBP_QUALITY = 90
GITHUB_API_ROOT = "https://api.github.com"
RAW_GITHUB_ROOT = "https://raw.githubusercontent.com"


def _request_bytes(url: str, *, accept: str = "application/octet-stream") -> bytes:
    headers = {
        "Accept": accept,
        "User-Agent": "HolodoriDeckSim-card-art-sync/1.1",
    }
    token = os.getenv("GITHUB_TOKEN", "")
    if token and url.startswith(GITHUB_API_ROOT):
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    with urlopen(request, timeout=60) as response:  # noqa: S310 - fixed GitHub hosts
        return response.read()


def _request_json(url: str) -> Any:
    return json.loads(_request_bytes(url, accept="application/vnd.github+json").decode("utf-8"))


def resolve_public_art_commit(
    repository: str = PUBLIC_ART_REPOSITORY,
    ref: str = PUBLIC_ART_REF,
) -> str:
    payload = _request_json(f"{GITHUB_API_ROOT}/repos/{repository}/commits/{ref}")
    commit = str(payload.get("sha", "")).lower()
    if len(commit) != 40 or any(char not in "0123456789abcdef" for char in commit):
        raise ValueError(f"Unable to resolve public card-art commit for {repository}@{ref}")
    return commit


def public_art_manifest_url(
    commit: str,
    repository: str = PUBLIC_ART_REPOSITORY,
) -> str:
    return f"{RAW_GITHUB_ROOT}/{repository}/{commit}/{PUBLIC_ART_MANIFEST_PATH}"


def public_art_asset_path(local_path: str) -> str:
    normalized = "/" + str(local_path).lstrip("/")
    if not normalized.startswith("/game/illustrations/") or not normalized.endswith(".webp"):
        raise ValueError(f"unexpected public card-art path: {local_path!r}")
    return f"{PUBLIC_ART_WEB_ROOT}{normalized}"


def public_art_asset_url(
    commit: str,
    local_path: str,
    repository: str = PUBLIC_ART_REPOSITORY,
) -> str:
    path = public_art_asset_path(local_path)
    encoded = "/".join(quote(part) for part in path.split("/"))
    return f"{RAW_GITHUB_ROOT}/{repository}/{commit}/{encoded}"


def index_public_art_manifest(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    assets = manifest.get("assets", [])
    if not isinstance(assets, list):
        raise ValueError("public card-art manifest assets must be an array")
    indexed: dict[str, dict[str, Any]] = {}
    for row in assets:
        if not isinstance(row, dict):
            continue
        card_id = str(row.get("cardId") or "")
        if card_id:
            if card_id in indexed:
                raise ValueError(f"Duplicate public card-art identity: {card_id}")
            indexed[card_id] = row
    return indexed


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _load_provenance(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    cards = payload.get("cards")
    if not isinstance(cards, dict):
        cards = {}
    payload["version"] = max(3, int(payload.get("version") or 0))
    payload["cards"] = cards
    return payload


def _write_provenance(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload["cards"] = dict(sorted(payload["cards"].items()))
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _validate_source_webp(content: bytes, illustration: dict[str, Any]) -> tuple[int, int]:
    if len(content) < 12 or content[:4] != b"RIFF" or content[8:12] != b"WEBP":
        raise ValueError("public card illustration is not WebP")

    expected_sha = str(illustration.get("sha256") or "").lower()
    actual_sha = _sha256_bytes(content)
    if expected_sha and actual_sha != expected_sha:
        raise ValueError(f"public card-art SHA-256 mismatch: {actual_sha} != {expected_sha}")

    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - live workflow installs Pillow via asset tooling
        raise RuntimeError("public card-art validation requires Pillow") from exc

    with Image.open(io.BytesIO(content)) as image:
        if image.format != "WEBP":
            raise ValueError(f"public card art decoded as {image.format}, expected WEBP")
        width, height = image.size

    expected_width = int(illustration.get("width") or 0)
    expected_height = int(illustration.get("height") or 0)
    if expected_width and width != expected_width:
        raise ValueError(f"public card-art width mismatch: {width} != {expected_width}")
    if expected_height and height != expected_height:
        raise ValueError(f"public card-art height mismatch: {height} != {expected_height}")
    if width < 640 or height < 320 or width <= height:
        raise ValueError(f"public card illustration is not a usable landscape image: {width}x{height}")
    return width, height


def _normalize_illustration_webp(content: bytes) -> tuple[bytes, int, int]:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - live workflow installs Pillow via asset tooling
        raise RuntimeError("public card-art normalization requires Pillow") from exc

    with Image.open(io.BytesIO(content)) as source:
        image = source.convert("RGB")
        image.thumbnail(
            (PUBLIC_ART_MAX_DIMENSION, PUBLIC_ART_MAX_DIMENSION),
            Image.Resampling.LANCZOS,
        )
        output = io.BytesIO()
        image.save(
            output,
            format="WEBP",
            quality=PUBLIC_ART_WEBP_QUALITY,
            method=6,
        )
        width, height = image.size

    if width < 320 or height < 180 or width <= height:
        raise ValueError(f"normalized card illustration is not landscape: {width}x{height}")
    return output.getvalue(), width, height


def snapshot_sync_target_ids(
    *,
    cards_path: Path = CARDS_FILE,
    assets_dir: Path = ASSET_DIR,
    provenance_path: Path = PROVENANCE_FILE,
) -> list[str]:
    audit = audit_portraits(cards_path, assets_dir)
    target_ids = {item["id"] for item in audit["missing"]}
    provenance = _load_provenance(provenance_path)

    for target in build_targets(cards_path, assets_dir):
        record = provenance["cards"].get(target.card_id)
        if not isinstance(record, dict):
            continue
        if record.get("source_type") != "public-card-art-snapshot":
            continue

        source_path = str(record.get("source_path") or "")
        asset_class = str(record.get("asset_class") or "")
        width = int(record.get("width") or 0)
        height = int(record.get("height") or 0)
        wrong_class = asset_class != PUBLIC_ART_ASSET_CLASS
        legacy_icon_path = "/game/cards/" in source_path
        square_output = bool(width and height and abs(width - height) <= 2)
        if wrong_class or legacy_icon_path or square_output:
            target_ids.add(target.card_id)

    return sorted(target_ids)


def load_snapshot(repository=PUBLIC_ART_REPOSITORY, ref=PUBLIC_ART_REF):
    commit = resolve_public_art_commit(repository, ref)
    manifest = json.loads(_request_bytes(public_art_manifest_url(commit, repository), accept="application/json"))
    return commit, manifest, index_public_art_manifest(manifest)


def fetch_illustration(card_id, asset_id, illustration, manifest, commit, repository=PUBLIC_ART_REPOSITORY):
    local_path = illustration.get("localPath")
    if local_path != f"/game/illustrations/{card_id}.webp":
        raise ValueError(f"unexpected public snapshot illustration path: {local_path!r}")
    source_path = public_art_asset_path(local_path)
    source_url = public_art_asset_url(commit, local_path, repository)
    source_content = _request_bytes(source_url, accept="image/webp,image/*;q=0.9,*/*;q=0.5")
    try:
        source_width, source_height = _validate_source_webp(source_content, illustration)
        output_content, width, height = _normalize_illustration_webp(source_content)
    except OSError as exc:
        raise ValueError(f"Invalid WebP for {card_id}") from exc
    return output_content, {
        "asset_id": asset_id,
        "asset_class": PUBLIC_ART_ASSET_CLASS,
        "source_type": "public-card-art-snapshot",
        "source_repository": repository,
        "source_commit": commit,
        "source_manifest": PUBLIC_ART_MANIFEST_PATH,
        "source_path": source_path,
        "source_page": illustration.get("sourcePage"),
        "source_url": illustration.get("sourceUrl"),
        "retrieved_at": illustration.get("retrievedAt") or manifest.get("retrievedAt"),
        "source_width": source_width,
        "source_height": source_height,
        "source_sha256": _sha256_bytes(source_content),
        "width": width,
        "height": height,
        "sha256": _sha256_bytes(output_content),
        "unity_object_type": "WebP illustration",
        "unity_object": source_path,
    }


def sync_public_snapshot_portraits(
    *,
    cards_path: Path = CARDS_FILE,
    assets_dir: Path = ASSET_DIR,
    provenance_path: Path = PROVENANCE_FILE,
    repository: str = PUBLIC_ART_REPOSITORY,
    ref: str = PUBLIC_ART_REF,
) -> dict[str, Any]:
    before = audit_portraits(cards_path, assets_dir)
    sync_ids = snapshot_sync_target_ids(
        cards_path=cards_path,
        assets_dir=assets_dir,
        provenance_path=provenance_path,
    )
    if not sync_ids:
        return {
            "source_repository": repository,
            "source_commit": None,
            "before": before,
            "repair_count": 0,
            "imported_count": 0,
            "imported": [],
            "unresolved_count": 0,
            "unresolved": [],
            "after": before,
        }

    targets_by_id = {target.card_id: target for target in build_targets(cards_path, assets_dir)}
    commit = None
    try:
        commit, manifest, indexed = load_snapshot(repository, ref)
    except Exception as exc:
        unresolved = [
            {"id": card_id, "asset_id": targets_by_id[card_id].asset_id,
             "status": "error", "reason": f"Public snapshot unavailable: {type(exc).__name__}: {exc}"}
            for card_id in sync_ids
        ]
        return {
            "source_repository": repository, "source_commit": commit,
            "before": before, "after": before, "repair_count": 0,
            "imported_count": 0, "imported": [],
            "unresolved_count": len(unresolved), "unresolved": unresolved,
        }
    provenance = _load_provenance(provenance_path)
    provenance.setdefault("public_card_art", {})
    provenance["public_card_art"].update(
        {
            "repository": repository,
            "commit": commit,
            "manifest_path": PUBLIC_ART_MANIFEST_PATH,
            "asset_class": PUBLIC_ART_ASSET_CLASS,
            "retrieved_at": manifest.get("retrievedAt"),
        }
    )

    imported: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    repaired_count = 0

    for card_id in sync_ids:
        target = targets_by_id.get(card_id)
        if target is None:
            continue
        row = indexed.get(card_id)
        illustration = row.get("illustration") if isinstance(row, dict) else None
        if not isinstance(illustration, dict):
            unresolved.append(
                {
                    "id": card_id,
                    "asset_id": target.asset_id,
                    "reason": "card illustration missing from public snapshot manifest",
                    "status": "pending",
                }
            )
            continue

        replaced_existing = target.destination.is_file()
        try:
            output_content, record = fetch_illustration(
                card_id, target.asset_id, illustration, manifest, commit, repository)
            target.destination.parent.mkdir(parents=True, exist_ok=True)
            target.destination.write_bytes(output_content)
        except Exception as exc:
            unresolved.append(
                {
                    "id": card_id,
                    "asset_id": target.asset_id,
                    "reason": f"{type(exc).__name__}: {exc}",
                    "invalid": isinstance(exc, ValueError),
                    "status": "error",
                }
            )
            continue

        if replaced_existing:
            repaired_count += 1
        record["replaced_existing"] = replaced_existing
        provenance["cards"][card_id] = record
        imported.append({"id": card_id, **record})

    if imported:
        _write_provenance(provenance_path, provenance)

    after = audit_portraits(cards_path, assets_dir)
    return {
        "source_repository": repository,
        "source_commit": commit,
        "before": before,
        "repair_count": repaired_count,
        "imported_count": len(imported),
        "imported": imported,
        "unresolved_count": len(unresolved),
        "unresolved": unresolved,
        "after": after,
    }
