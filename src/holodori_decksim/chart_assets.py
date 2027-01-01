"""Verify current game chart assets independently of removed master hash fields."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from io import StringIO
import math
from pathlib import Path
import re
import sys
from urllib.parse import urlparse

from .master_source import AndroidMaster, request_bytes
from .asset_integrity import verify_resource
from .chart_parser import ADAPTER_VERSION, double_grid_views, repair_overlapping_flick_ends, repair_verified_chart

ROOT = Path(__file__).resolve().parents[2]
DIFFICULTIES = {1: "EASY", 2: "NORMAL", 3: "HARD", 4: "EXPERT"}
TOOL_COMMIT = "13f150fe9dfbd367be53e5ea1c0a4ceb258b74f2"
PARSER_COMMIT = "292549eaf4ac7b82bd239fcacb719bae6dfa7ad9"
CONVERTER_COMMIT = "100e0ac4e5d2a895089b565f38800d1cc6a0b28e"
CATALOG_URLS = tuple(f"https://{region}.game-hololive-dreams.com/asset/v2/pub/a/5/v/200001/list/{{gen}}"
                    for region in ("us", "jp", "as"))
COUNTS = {"tap": "NORMAL", "flick": "FLICK", "long_start": "LONG_START",
          "long_end": "LONG_END", "long_flick_end": "LONG_FLICK_END",
          "long_relay": "LONG_RELAY", "long_continuation": "LONG_CONTINUE"}

# The pinned parser emits visual Guide objects for this verified SUS's
# ghost stream. Removing them preserves every scoring note and SP/Fever marker.
VISUAL_GHOST_SOURCES = {
    "m0408:EXPERT": ("c4afaf6768789cc93e81c16eead790c5ee19d9b2ac917e3b6b4770fa6749c4a7", 48),
}


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def fetch_catalog(fetcher, request_errors):
    """The official regional services expose the same Android asset catalogue.

    GitHub-hosted runners can be denied by an individual regional endpoint.
    Only transport errors try another official service; decode/integrity errors
    remain fatal, and no cached catalogue is substituted for a current response.
    """
    for index, url in enumerate(CATALOG_URLS):
        try:
            result = fetcher(url=url)
        except request_errors as error:
            if index == len(CATALOG_URLS) - 1:
                raise
            print(f"[chart-assets] {urlparse(url).hostname}: {type(error).__name__}; trying next official region", file=sys.stderr)
        else:
            print(f"[chart-assets] catalogue r{result.revisionId} from {urlparse(url).hostname}", file=sys.stderr)
            return result


def headers(raw: bytes, music_id: str, full_combo: int) -> dict:
    values = dict(re.findall(r"^#([A-Z_]+) ([^\r\n]+)", raw.decode("utf-8-sig"), re.M))
    if values.get("MUSIC_ID") != music_id or int(values.get("FULL_COMBO_NOTE_COUNT", -1)) != full_combo:
        raise ValueError(f"SUS/master identity or combo mismatch: {music_id}")
    for name in COUNTS.values():
        value = int(values.get(f"{name}_NOTE_COUNT", -1))
        if value < 0 or value > full_combo:
            raise ValueError(f"Invalid SUS {name} count: {music_id}")
    if sum(int(values[f"{name}_NOTE_COUNT"]) for name in COUNTS.values()) != full_combo:
        raise ValueError(f"SUS category/combo mismatch: {music_id}")
    return values


def sus_cells(data):
    """Yield non-padding SUS cells, consuming the two base62 digits of a 0x skip."""
    if not re.fullmatch(r"(?:0x[0-9A-Za-z]{2}|(?!0x)[0-9A-Za-z]{2})*", data):
        raise ValueError("invalid SUS grid encoding")
    return [cell for cell in re.findall(r"0x[0-9A-Za-z]{2}|[0-9A-Za-z]{2}", data)
            if len(cell) == 2 and cell != "00"]


def short_chart_sp_slots(text, music_id):
    """Independently read both official SP encodings for the short m9999 arrangement."""
    if music_id != "m9999":
        return None
    slots = []
    for line in map(str.strip, text.splitlines()):
        if line.upper().startswith("#SP_SKILL"):
            marker = re.fullmatch(r"#SP_SKILL\s+\d{3}\s+\d+/[1-9]\d*\s+([1-5])", line, re.I)
            if not marker:
                raise ValueError("invalid short-chart SP directive")
            slots.append(int(marker[1]))
        elif match := re.fullmatch(r"#\d{3}0B:\s*(.*)", line, re.I):
            for cell in sus_cells(match[1].strip()):
                if cell not in ("01", "02", "03", "04", "05"):
                    raise ValueError("invalid short-chart SP grid")
                slots.append(int(cell))
    return sorted(slots)


def validate_timeline(meta: dict, chart: dict, values: dict, *, visual_guides_verified=False, source_slots=None) -> dict:
    notes = meta.get("notes", [])
    counts = Counter()
    previous = -1
    for kind, time in notes:
        base = kind.removeprefix("critical_")
        if base not in COUNTS or not math.isfinite(time) or time < 0 or time < previous:
            raise ValueError("invalid scoring note or note order")
        counts[base] += 1
        previous = time
    expected = {k: int(values[f"{name}_NOTE_COUNT"]) for k, name in COUNTS.items()}
    total = chart["fullComboNoteCount"]
    if len(notes) != total or counts != Counter(expected):
        kind = "note" if len(notes) != total else next(k for k in expected if counts[k] != expected[k])
        detail = ", ".join(f"{k}=parsed:{counts[k]}/sus:{v}" for k, v in expected.items())
        raise ValueError(f"parser {kind} count differs from verified SUS/master; "
                         f"parsed={len(notes)}, expected={total}; {detail}")
    damage = int(values.get("DAMAGE_NOTE_COUNT", 0))
    ghosts = int(values.get("GHOST_NOTE_COUNT", 0))
    key = f"{chart.get('musicId', '')}:{chart.get('difficulty', '')}"
    guides = VISUAL_GHOST_SOURCES.get(key)
    if damage or (ghosts and not visual_guides_verified and guides != (chart.get("susSha256"), ghosts)):
        raise ValueError(f"unsupported damage/ghost notes; damage={damage}, ghost={ghosts}")
    skills = [{"slot": x["skill_slot_no"], "time": x["time"], "combo": x["skill_starts_at_combo"]}
              for x in meta.get("skills", [])]
    slots = [x["slot"] for x in skills]
    short_layout = (chart.get("musicId") == "m9999" and len(slots) < 5 and slots == source_slots
                    and sorted(set(slots)) == slots and all(1 <= slot <= 5 for slot in slots))
    if slots != [1, 2, 3, 4, 5] and not short_layout:
        raise ValueError(f"five ordered SP slots are required; parsed={slots}, source={source_slots}")
    for i, skill in enumerate(skills):
        if (not math.isfinite(skill["time"]) or skill["time"] < 0
                or not isinstance(skill["combo"], int) or not 0 <= skill["combo"] <= len(notes)
                or (i and (skill["time"] <= skills[i - 1]["time"] or skill["combo"] < skills[i - 1]["combo"]))):
            raise ValueError("invalid SP timeline")
    fever = meta.get("fever")
    if fever and not (math.isfinite(fever["start"]) and math.isfinite(fever["end"]) and 0 <= fever["start"] < fever["end"]):
        raise ValueError("invalid fever window")
    result = {"notes": notes, "skills": skills, "fever": fever}
    if short_layout:
        result["sourceSpSlots"] = slots
    return result


def _check_grid_projection(left, right, scaled):
    """Require the exact union of both sets of singles and identical hold events."""
    def partition(meta):
        singles, holds = Counter(), []
        for kind, time in meta["notes"]:
            if kind.removeprefix("critical_") in ("tap", "flick"):
                singles[kind, time] += 1
            else:
                holds.append((kind, time))
        return singles, holds

    first, holds = partition(left)
    second, swapped_holds = partition(right)
    combined, scaled_holds = partition(scaled)
    if (not second or first + second != combined or holds != swapped_holds or holds != scaled_holds):
        raise ValueError("Double grid changed scoring events")
    # The extra singles change SP combo positions. Verify slot/time independently.
    def markers(meta):
        return [(m["skill_slot_no"], m["time"]) for m in meta["skills"]]

    for source in (left, right):
        if source["fever"] != scaled["fever"] or markers(source) != markers(scaled):
            raise ValueError("Double grid changed SP/Fever timing")
    return sum(second.values())


def verified_source_timeline(raw, score, lengths, chart, values, load_sus, chart_metadata):
    """Compare scoring streams before accepting visual guides or shared-end repairs."""
    text = raw.decode("utf-8-sig")
    ghosts = int(values.get("GHOST_NOTE_COUNT", 0))
    score, repairs = repair_verified_chart(score, raw, lengths, chart)
    meta = chart_metadata(score, lengths)
    recovered = 0
    if len(meta["notes"]) < chart["fullComboNoteCount"] and not repairs:
        views = double_grid_views(text)
        if views:
            if hashlib.sha256(raw).hexdigest() != chart.get("susSha256"):
                raise ValueError("Double grid SUS digest mismatch")
            text, swapped = views
            scaled_score, scaled_lengths = load_sus(StringIO(text))
            control, control_lengths = load_sus(StringIO(swapped))
            if lengths != scaled_lengths or lengths != control_lengths:
                raise ValueError("Double grid changed bar lengths")
            scaled_meta = chart_metadata(scaled_score, lengths)
            recovered = _check_grid_projection(meta, chart_metadata(control, lengths), scaled_meta)
            score, meta = scaled_score, scaled_meta
    source_slots = short_chart_sp_slots(text, chart.get("musicId"))
    visual = False
    if ghosts and not int(values.get("DAMAGE_NOTE_COUNT", 0)):
        # Remove the pinned parser’s color-tagged guide channels. Account for every ghost
        # token and require identical ordered scoring, SP and fever timelines.
        kept = []
        kinds = Counter()
        for line in text.splitlines():
            channel = re.fullmatch(r"#\d{3}[0-9a-z]{2}[0-9a-zA-Z][0-9a-fA-F]{4}:\s*([0-9A-Za-z]+)", line.strip())
            if channel:
                kinds.update(cell[0] for cell in sus_cells(channel[1]) if cell[0] != "0")
            else:
                kept.append(line)
        # The official ghost count includes starts (1), ends (2) and relays (3).
        # Controls (4, 7) shape the curve and must still be present in the Guide.
        count = sum(kinds[kind] for kind in "123")
        guides = [note for note in score.notes if type(note).__name__ == "Guide"]
        if (count == ghosts and set(kinds) <= set("12347")
                and kinds["1"] == kinds["2"] == len(guides)
                and sum(len(guide.midpoints) for guide in guides) == sum(kinds.values())):
            stripped, stripped_lengths = load_sus(StringIO("\n".join(kept) + "\n"))
            stripped, _ = repair_verified_chart(stripped, raw, stripped_lengths, chart)
            control = chart_metadata(stripped, stripped_lengths)
            visual = (not any(type(note).__name__ == "Guide" for note in stripped.notes)
                      and all(control.get(field) == meta.get(field) for field in ("notes", "skills", "fever")))

    def validated(candidate):
        checked = validate_timeline(candidate, chart, values, visual_guides_verified=visual, source_slots=source_slots)
        if recovered:
            checked["parserAdapter"] = {"version": "double-grid-v2", "sourceSusSha256": chart["susSha256"],
                                        "recoveredSingles": recovered}
        return checked

    try:
        return validated(meta), repairs
    except ValueError as error:
        if str(error).startswith("unsupported damage/ghost") and ghosts and not int(values.get("DAMAGE_NOTE_COUNT", 0)):
            raise ValueError(f"{error}; source guide cells={count}") from error
        if not str(error).startswith("parser long_end count differs") or repairs or not hasattr(score, "notes"):
            raise
        original_error = error
    # A single width-matched flick marker at the shared tick/lane belongs
    # to one end. All category counts, critical flags, times and markers must agree.
    fixed, changes = repair_overlapping_flick_ends(score, text, lengths, strict=True)
    if not changes:
        raise original_error
    result = chart_metadata(fixed, lengths)
    def invariant(note):
        kind, time = note
        return kind.replace("long_flick_end", "long_end"), time
    if ([invariant(note) for note in result["notes"]] != [invariant(note) for note in meta["notes"]]
            or result["skills"] != meta["skills"] or result["fever"] != meta["fever"]):
        raise ValueError("Shared flick repair changed timing, critical status or SP/Fever markers")
    return validated(result), changes


def timeline_digests(metadata):
    """Keep the ordering and exact numeric values of every scoring event."""
    fields = {
        "notes": metadata["notes"],
        "sp": [(s["slot"], s["time"]) for s in metadata["skills"]],
        "combo": [s["combo"] for s in metadata["skills"]],
        "fever": metadata["fever"],
    }
    return {k: hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
            for k, v in fields.items()}


def sync_chart_assets(commit: str, *, root: Path = ROOT, diagnostic: bool = False,
                      publication: dict | None = None) -> bool | dict:
    from holodori_asset_tools import catalog
    from holodori_asset_tools.crypto.resource import decrypt
    from holodori.scores import chart_metadata, load_sus
    from httpx import HTTPError
    from .public_assets import CHART_INPUTS

    generated = root / "data/generated"
    target = generated / "chart-assets.json"
    old = read_json(target, {})
    cache = root / ".local/chart-assets"
    observation_path = cache / "catalog-observation.json"
    observation = read_json(observation_path, {})
    master = AndroidMaster(commit, publication=publication) if publication else AndroidMaster(commit)
    tables = {name: master.table(name) for name in CHART_INPUTS}
    rows = json.loads(tables["MusicDifficultyChart.json"][0])
    details = json.loads(tables["MusicDifficulty.json"][0])
    master.validate_references(CHART_INPUTS)
    detail_index = {(x["music_id"], x["difficulty_type"]): x["data"] for x in details}
    # Always refresh the catalogue, including runs where the master is unchanged.
    current = fetch_catalog(catalog.fetch, HTTPError)
    committed_revision = old.get("catalogRevision", 0)
    previous_revision = observation.get("catalogRevision", 0)
    if current.revisionId < max(committed_revision, previous_revision):
        raise ValueError("Asset catalogue revision regressed")
    entries = {}
    for entry in current.resources:
        if entry.name.endswith(".sus"):
            if entry.name in entries:
                raise ValueError(f"Duplicate SUS identity in official catalogue: {entry.name}")
            entries[entry.name] = entry
    runtime = read_json(generated / "exact-runtime-index.json", {}).get("charts", {})
    cache.mkdir(parents=True, exist_ok=True)
    pending_metadata = {}
    failures, regressions = [], []

    def resolve(row):
        music_id, difficulty_type = row["music_id"], row["difficulty_type"]
        difficulty = DIFFICULTIES[difficulty_type]
        key = f"{music_id}:{difficulty}"
        asset_id = detail_index[(music_id, difficulty_type)]["chartAssetId"]
        if not re.fullmatch(r"chart_m\d+_(easy|normal|hard|expert)", asset_id):
            raise ValueError(f"Unexpected chart asset ID: {asset_id}")
        entry = entries.get(asset_id + ".sus")
        if entry is None:
            raise ValueError(f"Catalogue r{current.revisionId} does not contain {asset_id}.sus for "
                             f"Master {commit}; retry once the official asset is available")
        if urlparse(entry.url).hostname != "asset.game-hololive-dreams.com" or not entry.url.startswith("https://"):
            raise ValueError("Untrusted chart asset host")
        if not re.fullmatch(r"[0-9a-f]{1,32}", entry.md5):
            raise ValueError("Invalid asset MD5")
        chart = {"musicId": music_id, "difficulty": difficulty, "chartAssetId": asset_id,
                 "chartHash": entry.md5, "fullComboNoteCount": int(row["data"]["fullComboNoteCount"])}
        encrypted_path = cache / f"{entry.md5}.bin"
        encrypted = encrypted_path.read_bytes() if encrypted_path.exists() else request_bytes(entry.url)
        verify_resource(encrypted, entry.md5, entry.size)
        encrypted_path.write_bytes(encrypted)
        raw = decrypt(encrypted, entry.name)
        values = headers(raw, music_id, chart["fullComboNoteCount"])
        chart.update(normalNoteCount=int(values["NORMAL_NOTE_COUNT"]), susSha256=hashlib.sha256(raw).hexdigest())
        local = read_json(generated / "charts" / f"{music_id}-{difficulty}.json", {})
        previous_runtime = runtime.get(key, {})
        identity = ("musicId", "difficulty", "chartAssetId", "chartHash", "fullComboNoteCount")
        local_matches = (all(local.get(field) == chart[field] for field in identity)
                         and len(local.get("notes", [])) == chart["fullComboNoteCount"])
        runtime_matches = (all(previous_runtime.get(field) == chart[field] for field in identity)
                           and previous_runtime.get("normalNoteCount") == chart["normalNoteCount"])
        if not diagnostic and local_matches:
            return key, chart
        if not diagnostic and runtime_matches:
            return key, chart
        sus_path = cache / f"{entry.md5}.sus"
        sus_path.write_bytes(raw)
        try:
            score, lengths = load_sus(sus_path)
            metadata, repairs = verified_source_timeline(raw, score, lengths, chart, values, load_sus, chart_metadata)
        except (ValueError, AssertionError, KeyError, IndexError, ZeroDivisionError) as exc:
            chart["timelineUnavailable"] = f"{type(exc).__name__}: {exc}"
            if diagnostic:
                chart["diagnostic"] = "runtime-exact-retained" if runtime_matches else "master-fallback"
                if local_matches and not runtime_matches:
                    regressions.append(key)
        else:
            pending_metadata[key] = {"version": 1, **chart, "sourceFile": entry.name,
                                     "parserCommit": PARSER_COMMIT, "converterCommit": CONVERTER_COMMIT, **metadata}
            if repairs:
                adapter = pending_metadata[key].setdefault("parserAdapter", {
                    "version": ADAPTER_VERSION, "sourceSusSha256": chart["susSha256"]})
                adapter["reclassifiedEnds"] = sum(item["reclassifiedEnds"] for item in repairs)
            if diagnostic:
                if key not in old.get("charts", {}):
                    print(f"[chart-assets] {key}: verified {len(metadata['notes'])} notes, "
                          f"{len(metadata['skills'])} slots, {pending_metadata[key].get('parserAdapter', {})}")
                chart["diagnostic"] = "source-timeline-verified"
                chart["timelineDigests"] = timeline_digests(metadata)
        return key, chart

    def inspect(row):
        try:
            return resolve(row)
        except Exception as error:
            if not diagnostic:
                raise
            key = f"{row['music_id']}:{DIFFICULTIES[row['difficulty_type']]}"
            failures.append({"chart": key, "error": f"{type(error).__name__}: {error}"})
            return key, {"diagnostic": "integrity-failed"}

    with ThreadPoolExecutor(max_workers=8) as pool:
        charts = dict(sorted(pool.map(inspect, rows)))
    unavailable = [key for key, row in charts.items() if "timelineUnavailable" in row]
    if unavailable:
        for key in unavailable[:20]:
            print(f"[chart-assets] {key}: {charts[key]['timelineUnavailable']}", file=sys.stderr)
        print(f"::warning title=Chart timeline unavailable::{len(unavailable)} timeline(s) failed validation. "
              f"Check chart-assets or the diagnostic report for {', '.join(unavailable[:20])}", file=sys.stderr)
    if diagnostic:
        linked = {c["chartAssetId"] + ".sus" for c in charts.values() if "chartAssetId" in c}
        return {"source_commit": commit, "catalogRevision": current.revisionId,
                "master_version": master.version, "assetToolCommit": TOOL_COMMIT,
                "fileHashes": {name: digest for name, (_, digest) in tables.items()},
                "catalogueSusCount": len(entries), "unboundSus": sorted(entries.keys() - linked),
                "counts": dict(Counter(row["diagnostic"] for row in charts.values())),
                "integrityFailures": sorted(failures, key=lambda row: row["chart"]),
                "exactRegressions": sorted(regressions), "charts": charts,
                "success": not failures and not regressions}
    payload = {"version": 1, "source_commit": commit, "master_version": master.version,
               "catalogRevision": current.revisionId, "assetToolCommit": TOOL_COMMIT, "charts": charts}
    # Publish only after every asset's hash, header and master relationship passed.
    # Only the catalogue revision is observational metadata. Compare every
    # other field (including unknown future fields) conservatively, and never
    # suppress newly parsed/repaired timelines. All asset checks above still
    # run when the master, catalogue revision and chart identities are equal.
    changed = ({k: v for k, v in payload.items() if k != "catalogRevision"}
               != {k: v for k, v in old.items() if k != "catalogRevision"}
               or bool(pending_metadata))
    decision = "content-changed" if changed else "metadata-only" if payload != old else "unchanged"
    print(f"[chart-assets] verified catalogue r{current.revisionId}; committed r{committed_revision}; "
          f"previous verified r{previous_revision}; {decision}", file=sys.stderr)
    # Keep a high-water mark outside published data. Actions caches this small
    # observation, never a catalogue substitute or a reason to skip verification.
    observation_path.write_text(json.dumps({
        "catalogRevision": current.revisionId, "committedRevision": committed_revision,
        "previousVerifiedRevision": previous_revision, "decision": decision,
        "source_commit": commit, "master_version": master.version,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not changed:
        return False
    (generated / "charts").mkdir(exist_ok=True)
    for key, metadata in sorted(pending_metadata.items()):
        (generated / "charts" / f"{key.replace(':', '-')}.json").write_text(
            json.dumps(metadata, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return changed
