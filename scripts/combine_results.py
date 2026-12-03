#!/usr/bin/env python3
"""Merge per-shard scan results into the day's output (combine job).

Part of the Mukdo COMPUTE POWER build (owner-approved 2026-12-02).
Runs on the free GitHub Actions runner after the matrix check jobs.

Inputs: result_*.json files (one per shard, from scan_shard.py).
Outputs (under --out-dir, default results/scan):
- merged.json — every checked name with status, plus run totals.
- latest.json — same file, copied for the preprocess workflow.
- shortlist.md — top 20 available by deterministic regex score and
  top 20 by semantic similarity (TF-IDF backend; MiniLM when installed).
- domain-tab-snippet.html — an HTML fragment listing the verified-
  available names (same record-row style as dropped-domain-scan.py),
  ready for the existing deploy pipeline to fold into the DOMAIN tab
  later. This script does NOT touch the live site.

Usage:
  python3 combine_results.py --results-dir out --out-dir results/scan
                             [--top 20] [--backend tfidf|minilm]
"""
import argparse
import datetime
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import preprocess  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results-dir", required=True)
    ap.add_argument("--out-dir", default="results/scan")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--backend", choices=["tfidf", "minilm"], default="tfidf")
    ap.add_argument("--run-label", default=None)
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.results_dir, "result_*.json")))
    if not files:
        print(f"ERROR: no result_*.json in {args.results_dir}", file=sys.stderr)
        return 2
    all_results = []
    total_elapsed = 0.0
    for f in files:
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        all_results.extend(d["results"])
        total_elapsed = max(total_elapsed, d.get("elapsed_s", 0))
    counts = {"available": 0, "taken": 0, "unknown": 0}
    for r in all_results:
        counts[r["status"]] += 1
    run_ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
    merged = {
        "run_utc": run_ts,
        "label": args.run_label or "dropped-domain-scan",
        "shards": len(files),
        "total": len(all_results),
        "available": counts["available"],
        "taken": counts["taken"],
        "unknown": counts["unknown"],
        "slowest_shard_s": round(total_elapsed, 2),
        "results": sorted(all_results, key=lambda r: r["domain"]),
    }
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "merged.json"), "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=1)
    with open(os.path.join(args.out_dir, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=1)

    avail = [r["domain"] for r in all_results if r["status"] == "available"]
    queries = ["mukdo", "ai", "business", "shop", "gold"]
    scored = sorted(((preprocess.score_domain(d)[0], d) for d in avail),
                    reverse=True)
    if args.backend == "minilm":
        try:
            top_sem, _, meta = preprocess.semantic_filter_minilm(
                avail, queries, args.top)
            backend_note = f"minilm {meta}"
        except ImportError as e:
            print(f"minilm unavailable ({e}); TF-IDF instead", file=sys.stderr)
            top_sem, _ = preprocess.semantic_filter_tfidf(avail, queries, args.top)
            backend_note = "tfidf (minilm missing)"
    else:
        top_sem, _ = preprocess.semantic_filter_tfidf(avail, queries, args.top)
        backend_note = "tfidf"

    with open(os.path.join(args.out_dir, "shortlist.md"), "w", encoding="utf-8") as f:
        f.write(f"# Dropped-domain scan — {run_ts}\n\n")
        f.write(f"Checked {len(all_results)} names across {len(files)} shards: "
                f"{counts['available']} available, {counts['taken']} taken, "
                f"{counts['unknown']} unknown. Slowest shard "
                f"{total_elapsed:.1f}s. Backend: {backend_note}.\n\n")
        f.write(f"## Top {args.top} by regex score\n\n")
        for s, d in scored[:args.top]:
            f.write(f"- {d} — {s}/100\n")
        f.write(f"\n## Top {args.top} by semantic similarity "
                f"(queries: {', '.join(queries)})\n\n")
        for s, d in top_sem:
            f.write(f"- {d} — {s}\n")

    rows = ['<div class="record-rows">']
    for r in sorted((x for x in all_results if x["status"] == "available"),
                    key=lambda x: preprocess.score_domain(x["domain"])[0],
                    reverse=True):
        drop = r.get("drop_local") or "drop date not stated"
        rows.append(
            '<div class="record-row"><span class="rk">FREE</span><span>'
            f'<a href="https://{r["domain"]}" target="_blank" rel="noopener" '
            f'style="color:var(--lcars-blue)">{r["domain"]}</a>'
            f' — dropped {drop} — verified free {run_ts[:10]} via RDAP — '
            'source: PendingDelete.net dropped .com list</span></div>')
    rows.append('</div>')
    with open(os.path.join(args.out_dir, "domain-tab-snippet.html"),
              "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")

    print(f"merged {len(all_results)} names from {len(files)} shards: "
          f"{counts['available']} available, {counts['taken']} taken, "
          f"{counts['unknown']} unknown; slowest shard {total_elapsed:.1f}s")
    print(f"shortlist: top {args.top} by score: "
          + ", ".join(d for _, d in scored[:5]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
