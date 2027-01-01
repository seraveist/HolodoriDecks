"""Audit raw public SUS files against retained official identities without publishing."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import StringIO
import json
import time

import httpx

from . import public_assets
from .chart_assets import ROOT, headers, timeline_digests, verified_source_timeline
from .master_source import AndroidMaster


def fetch_sus(client, path):
    for attempt in range(3):
        try:
            return public_assets.fetch_object(client, path)
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            if attempt == 2 or (isinstance(error, httpx.HTTPStatusError)
                                and error.response.status_code not in (408, 429, 500, 502, 503, 504)):
                raise
            time.sleep(2 ** attempt)


def inspect_chart(client, files, chart):
    from holodori.scores import chart_metadata, load_sus

    path = public_assets.key(files, chart["chartAssetId"], chart=True)
    raw = fetch_sus(client, path)
    digest = sha256(raw).hexdigest()
    if digest != chart["susSha256"]:
        raise ValueError("Public SUS differs from retained official source")
    values = headers(raw, chart["musicId"], chart["fullComboNoteCount"])
    if int(values["NORMAL_NOTE_COUNT"]) != chart["normalNoteCount"]:
        raise ValueError("Normal note count mismatch")
    score, lengths = load_sus(StringIO(raw.decode("utf-8-sig")))
    metadata, _ = verified_source_timeline(raw, score, lengths, chart, values, load_sus, chart_metadata)
    return dict(chartAssetId=chart["chartAssetId"], retainedChartHash=chart["chartHash"],
                susSha256=digest, fullComboNoteCount=len(metadata["notes"]),
                normalNoteCount=int(values["NORMAL_NOTE_COUNT"]), timelineDigests=timeline_digests(metadata))


def verify_public_charts(client, index, charts):
    def check(item):
        name, chart = item
        try:
            return name, inspect_chart(client, index["files"], chart)
        except Exception as error:
            raise ValueError(f"{name}: {error}") from error

    with ThreadPoolExecutor(max_workers=6) as pool:
        result = dict(pool.map(check, charts.items()))
    if not result:
        raise ValueError("No public charts to verify")
    return result


def public_report(client, index, charts, commit):
    verified = verify_public_charts(client, index, charts)
    return dict(success=True, source_commit=commit, publicRevision=index["revisionId"],
                catalogRevision=index["catalogRevision"], counts={"public-sus-verified": len(verified)},
                charts=verified)


def audit_public_charts(upstream, publication, assets=None):
    if assets is None:
        assets = json.loads((ROOT / "data/generated/chart-assets.json").read_bytes())
    master = AndroidMaster(upstream["commit"], publication=publication)
    hashes = {n: master.table(n)[1] for n in public_assets.CHART_INPUTS}
    master.validate_references(public_assets.CHART_INPUTS)
    if master.version != upstream["master_version"]:
        raise ValueError("Public audit master version mismatch")
    with httpx.Client() as client:
        index = public_assets.lookup(client)
        public_assets.chart_binding(index, assets, upstream, master.manifest["app"]["versionCode"], hashes)
        return public_report(client, index, assets["charts"], upstream["commit"])
