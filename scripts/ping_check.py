#!/usr/bin/env python3
"""Hourly uptime check for the Mukdo project sites + mining proxy.

Part of the Mukdo COMPUTE POWER build (owner-approved 2026-12-02).
Runs on the free GitHub Actions runner (ping-monitor workflow).

Checks, read-only HTTP GETs:
- mukdo.com, www.mukdo.com, scammerkiller.com, spammerkiller.com,
  videodishes.com, gite-namaste.com, clearpatchv2.com, gold-magnet.com
- https://mukdo-mining-proxy-production.up.railway.app/health

Writes results/ping/latest.json. With --previous it reports which
sites changed state (UP -> DOWN or the reverse) and exits 1 when any
site is DOWN, so the workflow run itself goes red.

Usage:
  python3 ping_check.py [--out results/ping/latest.json]
                       [--previous results/ping/latest.json]
"""
import argparse
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

SITES = [
    ("mukdo.com", "https://mukdo.com/"),
    ("www.mukdo.com", "https://www.mukdo.com/"),
    ("scammerkiller.com", "https://scammerkiller.com/"),
    ("spammerkiller.com", "https://spammerkiller.com/"),
    ("videodishes.com", "https://videodishes.com/"),
    ("gite-namaste.com", "https://gite-namaste.com/"),
    ("clearpatchv2.com", "https://clearpatchv2.com/"),
    ("gold-magnet.com", "https://gold-magnet.com/"),
    ("mining-proxy", "https://mukdo-mining-proxy-production.up.railway.app/health"),
]


def check_one(name, url):
    t0 = time.perf_counter()
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mukdo-Compute-Ping/1.0 (uptime check)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            code = resp.status
            resp.read(1024)
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        return {"site": name, "url": url, "up": False,
                "http_code": "000", "error": type(e).__name__,
                "ms": round((time.perf_counter() - t0) * 1000)}
    ms = round((time.perf_counter() - t0) * 1000)
    return {"site": name, "url": url, "up": 200 <= code < 400,
            "http_code": code, "ms": ms}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results/ping/latest.json")
    ap.add_argument("--previous", default=None)
    args = ap.parse_args()

    results = [check_one(n, u) for n, u in SITES]
    up = sum(1 for r in results if r["up"])
    out = {
        "checked_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "up": up, "down": len(results) - up,
        "results": results,
    }
    changes = []
    if args.previous and os.path.exists(args.previous):
        try:
            with open(args.previous, encoding="utf-8") as f:
                prev = {r["site"]: r for r in json.load(f)["results"]}
            for r in results:
                p = prev.get(r["site"])
                if p and p["up"] != r["up"]:
                    changes.append(f'{r["site"]}: {"UP" if p["up"] else "DOWN"} '
                                   f'-> {"UP" if r["up"] else "DOWN"}')
        except Exception as e:
            print(f"previous file unreadable ({e}); no diff", file=sys.stderr)
    out["changes_vs_previous"] = changes
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    for r in results:
        print(f"  {r['site']}: {'UP' if r['up'] else 'DOWN'} "
              f"({r['http_code']}, {r['ms']}ms)")
    for c in changes:
        print("  CHANGE: " + c)
    if out["down"]:
        print(f"{out['down']} site(s) DOWN")
        return 1
    print(f"all {up} sites UP")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
