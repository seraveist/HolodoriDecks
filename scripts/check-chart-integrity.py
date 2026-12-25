#!/usr/bin/env python3
"""Run the production source validator on every committed chart without publishing."""
import argparse
import json
from pathlib import Path

from holodori_decksim.master_mirror import METHOD as MIRROR_METHOD
from holodori_decksim.chart_assets import ROOT, sync_chart_assets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".local/chart-integrity/report.json")
    args = parser.parse_args()
    upstream = json.loads((ROOT / "data/upstream.json").read_text())
    commit = upstream["commit"]
    receipt = upstream.get("publication", {})
    try:
        report = sync_chart_assets(commit, diagnostic=True,
                                   publication=receipt if receipt.get("method") == MIRROR_METHOD else None)
    except Exception as error:
        report = {"success": False, "source_commit": commit, "error": f"{type(error).__name__}: {error}"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "charts"}, ensure_ascii=False))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
