#!/usr/bin/env python3
"""Check one shard of domain candidates for availability.

Part of the Mukdo COMPUTE POWER build (owner-approved 2026-12-02).
Runs on a free GitHub Actions runner (or any machine) as one matrix
job: each shard is checked independently, in parallel with the others.

Availability method (same as ~/workspace/mukdo/dropped-domain-scan.py):
- Primary: Verisign RDAP — GET https://rdap.verisign.com/com/v1/domain/<name>
  HTTP 404 = not registered (available); 200 = taken; else unknown.
- Fallback: Cloudflare DNS-over-HTTPS — NXDOMAIN (Status 3) = available.
- One retry on transient network errors. Polite 0.2 s pause between
  calls: RDAP/WHOIS rate limits are the real bottleneck, not CPU —
  hammering the endpoint gets the runner's IP blocked, so the sleep
  stays even when more CPU is available.

Only HTTP GETs. NEVER buys, registers, or signs up for anything.

Usage:
  python3 scan_shard.py --input out/shard_0.json --output out/result_0.json
                        [--shard-index 0] [--sleep 0.2]
Output JSON: {shard, checked_at_utc, total, available, taken, unknown,
              elapsed_s, results: [{domain, status, method, checked_at_utc}]}
"""
import argparse
import datetime
import json
import sys
import time
import urllib.error
import urllib.request

UA = {"User-Agent": "Mukdo-Compute-Scan/1.0 (read-only availability check)"}


def rdap_available(domain):
    """True = available, False = taken, None = unknown."""
    url = "https://rdap.verisign.com/com/v1/domain/" + domain
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return False if resp.status == 200 else None
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return True
        if e.code == 200:
            return False
        return None
    except Exception:
        return None


def doh_available(domain):
    url = ("https://cloudflare-dns.com/dns-query?name=" + domain + "&type=A")
    req = urllib.request.Request(url, headers={"accept": "application/dns-json",
                                              **UA})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        status = data.get("Status")
        if status == 3:
            return True
        if status == 0:
            return False
        return None
    except Exception:
        return None


def check_available(domain, retries=1):
    """Returns (status, method) with status in available|taken|unknown."""
    for attempt in range(retries + 1):
        r = rdap_available(domain)
        if r is not None:
            return ("available" if r else "taken"), "rdap"
        r = doh_available(domain)
        if r is not None:
            return ("available" if r else "taken"), "doh"
        if attempt < retries:
            time.sleep(1.0)
    return "unknown", "rdap+doh"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="shard JSON file")
    ap.add_argument("--output", required=True, help="result JSON file")
    ap.add_argument("--shard-index", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.2,
                    help="polite pause between checks (seconds)")
    args = ap.parse_args()

    with open(args.input, encoding="utf-8") as f:
        candidates = json.load(f)
    t0 = time.perf_counter()
    results = []
    counts = {"available": 0, "taken": 0, "unknown": 0}
    for e in candidates:
        domain = e["domain"]
        status, method = check_available(domain)
        counts[status] += 1
        results.append({
            "domain": domain,
            "drop_utc": e.get("drop_utc", ""),
            "drop_local": e.get("drop_local", ""),
            "status": status,
            "method": method,
            "checked_at_utc": datetime.datetime.now(
                datetime.timezone.utc).isoformat(),
        })
        time.sleep(args.sleep)
    elapsed = time.perf_counter() - t0
    out = {
        "shard": args.shard_index,
        "checked_at_utc": datetime.datetime.now(
            datetime.timezone.utc).isoformat(),
        "total": len(candidates),
        "available": counts["available"],
        "taken": counts["taken"],
        "unknown": counts["unknown"],
        "elapsed_s": round(elapsed, 2),
        "names_per_second": round(len(candidates) / elapsed, 2) if elapsed else 0,
        "results": results,
    }
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(f"shard {args.shard_index}: {len(candidates)} checked in "
          f"{elapsed:.1f}s — {counts['available']} available, "
          f"{counts['taken']} taken, {counts['unknown']} unknown "
          f"({out['names_per_second']:.2f} names/s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
