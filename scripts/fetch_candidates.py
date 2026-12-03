#!/usr/bin/env python3
"""Fetch the real public drop list and shard brandable candidates for
parallel checking on GitHub Actions (or any free runner).

Part of the Mukdo COMPUTE POWER build (owner-approved 2026-12-02).
Free only: only HTTP GETs to public endpoints. NEVER buys, registers,
or signs up for anything.

Source (same as ~/workspace/mukdo/dropped-domain-scan.py, which this
file mirrors so the compute repo is self-contained):
- PendingDelete.net dropped-yesterday .com, free, no signup:
    https://pendingdelete.net/datasets/com/dropped-yesterday.csv
  "dropped-yesterday" = .com names the registry released the day
  before and nobody re-registered. Caught names (caught-yesterday
  list) are excluded.
- Filter: .com only, letters only, 4-12 chars before the dot.
- Rank, tiered: tier 0 = a real project keyword (3+ letters) as a
  substring; tier 1 = "ai" at a word edge; tier 2 = the rest.
  Shortest first inside each tier, then alphabetical.

Output (all under --out-dir, default ./out):
- candidates_all.json  — ranked candidate list
- shard_0.json ... shard_N-1.json — one file per shard (round-robin
  after ranking, so each shard gets a fair mix of tiers)
- manifest.json — {generated_at, source, list_size, candidates,
  shards, max_candidates}

Usage:
  python3 fetch_candidates.py [--max-candidates 400] [--shards 4]
                              [--out-dir OUT]
"""
import argparse
import csv
import datetime
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request

PD_INDEX = "https://pendingdelete.net/datasets/index.json"
PD_DROPPED_COM = "https://pendingdelete.net/datasets/com/dropped-yesterday.csv"
PD_CAUGHT_COM = "https://pendingdelete.net/datasets/com/caught-yesterday.csv"
PD_METRICS = "metrics=status,length,drop,registrar"

KEYWORDS = ["mukdo", "ai", "business", "gold", "scammer", "spam", "video",
            "dishes", "gite", "namaste", "clear", "patch", "brain",
            "sentinel", "atlas", "shop", "store"]
STRONG_KEYWORDS = [k for k in KEYWORDS if len(k) >= 3]

UA = {"User-Agent": "Mukdo-Compute-Fetch/1.0 (read-only drop-list fetch)"}


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_drop_list():
    """Returns (entries, list_size, label). Raises on fetch failure."""
    csv_url = PD_DROPPED_COM
    day = "unknown day"
    try:
        index = json.loads(http_get(PD_INDEX, timeout=20).decode("utf-8"))
        day = index.get("yesterday", day)
        for f in index.get("files", []):
            if f.get("tld") == "com" and f.get("list") == "dropped-yesterday":
                csv_url = f["csv"]
                break
    except Exception as e:
        print(f"index fetch failed ({e}); using fixed address {csv_url}",
              file=sys.stderr)
    raw = http_get(csv_url + "?" + PD_METRICS, timeout=120).decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(raw)))
    list_size = len(rows)
    caught = set()
    try:
        craw = http_get(PD_CAUGHT_COM, timeout=60).decode("utf-8")
        for line in craw.splitlines()[1:]:
            line = line.strip().lower()
            if line:
                caught.add(line)
    except Exception as e:
        print(f"caught-list fetch failed ({e}); proceeding without it",
              file=sys.stderr)
    entries = []
    for r in rows:
        d = (r.get("domain") or "").strip().lower()
        if not d.endswith(".com"):
            continue
        if (r.get("status") or "").strip().lower() != "dropped":
            continue
        if d in caught:
            continue
        entries.append({
            "domain": d,
            "drop_utc": (r.get("drop_utc") or "").strip(),
            "drop_local": (r.get("drop_local") or "").strip(),
        })
    label = f"PendingDelete.net dropped-yesterday .com (dropped {day})"
    return entries, list_size, label


def filter_candidates(entries):
    out = []
    for e in entries:
        base = e["domain"][:-4]
        if re.fullmatch(r"[a-z]{4,12}", base):
            out.append(e)
    return out


def rank(e):
    base = e["domain"][:-4]
    if any(k in base for k in STRONG_KEYWORDS):
        tier = 0
    elif base.startswith("ai") or base.endswith("ai"):
        tier = 1
    else:
        tier = 2
    return (tier, len(base), base)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-candidates", type=int, default=400)
    ap.add_argument("--shards", type=int, default=4)
    ap.add_argument("--out-dir", default="out")
    args = ap.parse_args()

    t0 = datetime.datetime.now(datetime.timezone.utc)
    entries, list_size, label = fetch_drop_list()
    print(f"drop list: {label} — {list_size} names in file, "
          f"{len(entries)} after caught-exclusion.")
    candidates = filter_candidates(entries)
    print(f"brandable filter (letters only, 4-12 chars): {len(candidates)}")
    candidates.sort(key=rank)
    to_check = candidates[:args.max_candidates]
    print(f"keeping top {len(to_check)} ranked candidates, "
          f"sharding into {args.shards} files.")

    os.makedirs(args.out_dir, exist_ok=True)
    shards = [[] for _ in range(args.shards)]
    for i, e in enumerate(to_check):
        shards[i % args.shards].append(e)
    for i, s in enumerate(shards):
        with open(os.path.join(args.out_dir, f"shard_{i}.json"),
                  "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)
        print(f"  shard_{i}.json: {len(s)} names")
    with open(os.path.join(args.out_dir, "candidates_all.json"),
              "w", encoding="utf-8") as f:
        json.dump(to_check, f, indent=1)
    manifest = {
        "generated_at_utc": t0.isoformat(),
        "source": label,
        "list_size": list_size,
        "candidates": len(to_check),
        "shards": args.shards,
        "max_candidates": args.max_candidates,
        "shard_sizes": [len(s) for s in shards],
    }
    with open(os.path.join(args.out_dir, "manifest.json"),
              "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"done in {(datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds():.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
