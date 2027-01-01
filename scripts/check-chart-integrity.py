#!/usr/bin/env python3
"""Check either chart source read-only, or compare two reports from this workflow run."""
import argparse
import json
import os
from pathlib import Path
import re

from holodori_decksim.master_mirror import METHOD as MIRROR_METHOD
from holodori_decksim.chart_assets import ROOT, sync_chart_assets


def compare(public, official, commit):
    if (public.get("success") is not True or official.get("success") is not True
            or public["source_commit"] != commit or official["source_commit"] != commit
            or public["catalogRevision"] != official["catalogRevision"]):
        raise ValueError("Unverified reports or different source revisions")
    left, right = public["charts"], official["charts"]
    if not left or left.keys() != right.keys():
        raise ValueError("Chart membership differs")
    if len(left) + len(official["unboundSus"]) != official["catalogueSusCount"]:
        raise ValueError("Unaccounted official SUS files")
    fields = ("notes", "sp", "combo", "fever")
    for name, row in left.items():
        other = right[name]
        if (other["diagnostic"] != "source-timeline-verified"
                or row["retainedChartHash"] != other["chartHash"]
                or any(row[k] != other[k] for k in ("chartAssetId", "fullComboNoteCount", "normalNoteCount", "susSha256"))
                or not re.fullmatch("[a-f0-9]{64}", row["susSha256"])):
            raise ValueError(f"{name}: chart identity or raw SUS mismatch")
        for field in fields:
            digest = row["timelineDigests"][field]
            if not re.fullmatch("[a-f0-9]{64}", digest) or digest != other["timelineDigests"][field]:
                raise ValueError(f"{name}: {field} mismatch")
    return {"revision": public["publicRevision"], "catalogueSusCount": official["catalogueSusCount"],
            "unboundSus": official["unboundSus"], "matched": {k: len(left) for k in ("susSha256", *fields)},
            "totalNotes": sum(row["fullComboNoteCount"] for row in left.values())}


def verify_public(path):
    from holodori_decksim.master_publication import publication_proof, resolve_publication
    commit = os.environ["UPSTREAM_COMMIT"]
    publication = resolve_publication(commit=commit)
    if (publication["commit"] != commit or publication["method"] != MIRROR_METHOD
            or publication_proof(publication) != os.environ["EXPECTED_MASTER_PROOF"]):
        raise ValueError("Master publication changed after preflight")
    official = sync_chart_assets(commit, diagnostic=True, publication=publication)
    result = compare(json.loads(path.read_bytes()), official, commit)
    print(json.dumps(result))
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"catalog={official['catalogRevision']}", file=out)


def inspect_failures(report):
    from collections import Counter
    from holodori_decksim.chart_assets import sus_cells
    for key, row in report["charts"].items():
        if "timelineUnavailable" not in row:
            continue
        path = ROOT / ".local/chart-assets" / (row["chartHash"] + ".sus")
        lanes, widths, events, other = Counter(), Counter(), Counter(), Counter()
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            m = re.fullmatch(r"#\d{3}([13569])([0-9a-z])([a-zA-Z0-9]*):\s*(\w+)",line.strip())
            if m:
                for cell in sus_cells(m[4]):
                    lanes[int(m[2],36)] += 1
                    widths[(m[1],int(m[2],36),int(cell[1],36))] += 1
                    events[m[1]+"."+cell[0]] += 1
            elif re.match(r"^#\d{3}", line):
                other[line[4:6]] += 1
        print(key, "channel types", dict(events), "lanes", dict(lanes), "widths", {k:v for k,v in widths.items() if k[2]%2 or sum(k[1:])>26}, "others", dict(other))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--public", action="store_true")
    mode.add_argument("--latest", action="store_true")
    mode.add_argument("--verify-public", type=Path)
    mode.add_argument("--compare", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / ".local/chart-integrity/report.json")
    args = parser.parse_args()
    if args.verify_public:
        verify_public(args.verify_public)
        return 0
    upstream = json.loads((ROOT / "data/upstream.json").read_text())
    commit = upstream["commit"]
    if args.compare:
        def read(runner):
            folder = args.compare / f"chart-integrity-{os.environ['GITHUB_RUN_ID']}-{runner}"
            return json.loads((folder / "report.json").read_bytes())

        result = compare(read("ubuntu-latest"), read("macos-26"), commit)
        print(json.dumps(result))
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print("### Public and official SUS parity\n\n~~~json\n" + json.dumps(result, indent=2) + "\n~~~", file=out)
        return 0
    receipt = upstream.get("publication", {})
    if args.latest:
        from holodori_decksim.master_publication import resolve_publication
        receipt = resolve_publication()
        commit = receipt["commit"]
    publication = receipt if receipt.get("method") == MIRROR_METHOD else None
    try:
        if args.public:
            from holodori_decksim.public_charts import audit_public_charts
            report = audit_public_charts(upstream, publication)
        else:
            report = sync_chart_assets(commit, diagnostic=True, publication=publication)
            if args.latest:
                inspect_failures(report)
    except Exception as error:
        report = {"success": False, "source_commit": commit, "error": f"{type(error).__name__}: {error}"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "charts"}, ensure_ascii=False))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
