#!/usr/bin/env python3
"""Merge per-shard lookalike results and diff against the previous run.

Part of the Mukdo COMPUTE POWER build (owner-approved 2026-12-02).
Combine job of the lookalike-scan workflow.

Inputs: shard result JSON files (from lookalike_check.py, one per shard).
Outputs (under --out-dir, default results/lookalike):
- merged.json / latest.json — full results.
- summary.md — counts, status flips vs --previous, names expiring
  within 30 days (the watch list).

Usage:
  python3 combine_lookalike.py --results-dir out --out-dir results/lookalike
                               [--previous results/lookalike/latest.json]
"""
import argparse
import datetime
import glob
import json
import os
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results-dir", required=True)
    ap.add_argument("--out-dir", default="results/lookalike")
    ap.add_argument("--previous", default=None)
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.results_dir, "lookalike_*.json")))
    if not files:
        print(f"ERROR: no lookalike_*.json in {args.results_dir}", file=sys.stderr)
        return 2
    results = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            results.extend(json.load(fh)["results"])
    counts = {"available": 0, "registered": 0, "unknown": 0}
    for r in results:
        counts[r["status"]] += 1
    changes, expiring = [], []
    today = datetime.date.today()
    if args.previous and os.path.exists(args.previous):
        try:
            with open(args.previous, encoding="utf-8") as fh:
                prev = {r["domain"]: r for r in json.load(fh)["results"]}
            for r in results:
                p = prev.get(r["domain"])
                if p and p["status"] != r["status"]:
                    changes.append(f'{r["domain"]}: {p["status"]} -> {r["status"]}')
                if p and p.get("http", {}).get("http_code") != r["http"]["http_code"]:
                    changes.append(f'{r["domain"]}: HTTP '
                                   f'{p.get("http", {}).get("http_code")} '
                                   f'-> {r["http"]["http_code"]}')
        except Exception as e:
            print(f"previous file unreadable ({e}); no diff", file=sys.stderr)
    for r in results:
        exp = r.get("expires", "")
        if exp:
            try:
                delta = (datetime.date.fromisoformat(exp) - today).days
                if 0 <= delta <= 30:
                    expiring.append(f'{r["domain"]} expires in {delta}d ({exp})')
            except ValueError:
                pass
    merged = {
        "checked_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total": len(results),
        "available": counts["available"],
        "registered": counts["registered"],
        "unknown": counts["unknown"],
        "changes_vs_previous": changes,
        "expiring_within_30d": expiring,
        "results": sorted(results, key=lambda r: r["domain"]),
    }
    os.makedirs(args.out_dir, exist_ok=True)
    for name in ("merged.json", "latest.json"):
        with open(os.path.join(args.out_dir, name), "w", encoding="utf-8") as f:
            json.dump(merged, f, indent=1)
    with open(os.path.join(args.out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(f"# Lookalike check — {merged['checked_at_utc']}\n\n")
        f.write(f"{len(results)} names: {counts['available']} available, "
                f"{counts['registered']} registered, {counts['unknown']} unknown.\n\n")
        f.write("## Changes vs previous run\n\n")
        f.write("\n".join(f"- {c}" for c in changes) or "- none\n")
        f.write("\n\n## Expiring within 30 days (watch list)\n\n")
        f.write("\n".join(f"- {e}" for e in expiring) or "- none\n")
        f.write("\n")
    print(f"lookalikes merged: {len(results)} names — "
          f"{counts['available']} available, {counts['registered']} registered, "
          f"{counts['unknown']} unknown; {len(changes)} changes, "
          f"{len(expiring)} expiring soon")
    for c in changes:
        print("  CHANGE: " + c)
    for e in expiring:
        print("  EXPIRING: " + e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
