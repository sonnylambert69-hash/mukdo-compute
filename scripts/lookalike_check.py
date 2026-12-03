#!/usr/bin/env python3
"""Re-check the Mukdo lookalike domains (typos / near-misses of mukdo.com).

Part of the Mukdo COMPUTE POWER build (owner-approved 2026-12-02).
Runs weekly on a free GitHub Actions runner (or any machine).

What it checks per name (read-only HTTP GETs only):
- Cloudflare DoH A query: Status 3 (NXDOMAIN) = free, 0 = resolves.
- RDAP via https://rdap.org (redirects to the authoritative server):
  registrar, created date, expiry date. 404 = not registered.
- HTTP(S) fetch: final URL, status code, page <title>, and whether
  the page looks parked / for-sale (title or body hits).

With --previous <old.json> it diffs against the last run and reports:
- status flips (registered -> available or the reverse),
- names expiring within 30 days (watch list — e.g. nukdo.com
  expired 2026-12-06 in the 2026-12-02 analysis),
- newly live sites (HTTP 200 where it was 000 before).

NEVER buys, registers, contacts, or signs up for anything. Checks only.

Usage:
  python3 lookalike_check.py --names ../tests/lookalike_names.txt
                             --output out/lookalike.json
                             [--previous results/lookalike/latest.json]
                             [--sleep 0.3]
"""
import argparse
import datetime
import json
import re
import sys
import time
import urllib.error
import urllib.request

UA = {"User-Agent": "Mukdo-Compute-Lookalike/1.0 (read-only availability check)"}
PARKED_HITS = ("for sale", "buy this domain", "parked", "domain for sale",
               "this domain is", "sedo", "afternic", "dan.com")


def doh_status(domain):
    """Returns DoH Status int (3 = NXDOMAIN, 0 = resolves) or None."""
    url = ("https://cloudflare-dns.com/dns-query?name=" + domain + "&type=A")
    req = urllib.request.Request(url, headers={"accept": "application/dns-json",
                                              **UA})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8")).get("Status")
    except Exception:
        return None


def rdap_info(domain):
    """Returns dict(registrar, created, expires, status) or {} on failure."""
    url = "https://rdap.org/domain/" + domain
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                return {}
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"status": "not-registered"}
        return {}
    except Exception:
        return {}
    out = {"status": "registered"}
    for ev in data.get("events", []):
        action = ev.get("eventAction")
        date = (ev.get("eventDate") or "")[:10]
        if action == "registration":
            out["created"] = date
        elif action == "expiration":
            out["expires"] = date
    for ent in data.get("entities", []):
        if "registrar" in (ent.get("roles") or []):
            for v in ent.get("vcardArray", [None, []])[1]:
                if v and v[0] == "fn":
                    out["registrar"] = v[3]
                    break
    return out


def http_info(domain):
    """Returns dict(http_code, final_url, title, parked)."""
    url = "https://" + domain + "/"
    req = urllib.request.Request(url, headers=UA)
    out = {"http_code": "000", "final_url": url, "title": "", "parked": False}
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            out["http_code"] = str(resp.status)
            out["final_url"] = resp.geturl()
            body = resp.read(200000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        out["http_code"] = str(e.code)
        out["final_url"] = e.geturl()
        try:
            body = e.read(200000).decode("utf-8", "ignore")
        except Exception:
            body = ""
    except Exception:
        return out
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
    if m:
        out["title"] = re.sub(r"\s+", " ", m.group(1)).strip()[:160]
    low = body.lower()
    out["parked"] = any(h in low for h in PARKED_HITS)
    return out


def check_one(domain):
    doh = doh_status(domain)
    info = rdap_info(domain)
    http = http_info(domain)
    if info.get("status") == "not-registered" or doh == 3:
        status = "available"
    elif doh == 0 or info.get("status") == "registered":
        status = "registered"
    else:
        status = "unknown"
    return {
        "domain": domain,
        "doh_status": doh,
        "status": status,
        "registrar": info.get("registrar", ""),
        "created": info.get("created", ""),
        "expires": info.get("expires", ""),
        "http": http,
        "checked_at_utc": datetime.datetime.now(
            datetime.timezone.utc).isoformat(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", required=True,
                    help="text file, one domain per line")
    ap.add_argument("--output", required=True)
    ap.add_argument("--previous", default=None,
                    help="previous run JSON to diff against")
    ap.add_argument("--sleep", type=float, default=0.3)
    args = ap.parse_args()

    with open(args.names, encoding="utf-8") as f:
        names = [ln.strip().lower() for ln in f
                 if ln.strip() and not ln.strip().startswith("#")]
    t0 = time.perf_counter()
    results = []
    for d in names:
        results.append(check_one(d))
        time.sleep(args.sleep)
    elapsed = time.perf_counter() - t0
    counts = {"available": 0, "registered": 0, "unknown": 0}
    for r in results:
        counts[r["status"]] += 1
    out = {
        "checked_at_utc": datetime.datetime.now(
            datetime.timezone.utc).isoformat(),
        "total": len(results),
        "available": counts["available"],
        "registered": counts["registered"],
        "unknown": counts["unknown"],
        "elapsed_s": round(elapsed, 2),
        "results": results,
    }

    # Diff + expiry watch.
    changes = []
    expiring = []
    today = datetime.date.today()
    if args.previous:
        try:
            with open(args.previous, encoding="utf-8") as f:
                prev = {r["domain"]: r
                        for r in json.load(f)["results"]}
        except Exception as e:
            print(f"previous file unreadable ({e}); no diff", file=sys.stderr)
            prev = {}
        for r in results:
            p = prev.get(r["domain"])
            if p and p["status"] != r["status"]:
                changes.append(f'{r["domain"]}: {p["status"]} -> {r["status"]}')
            if p and p.get("http", {}).get("http_code") != r["http"]["http_code"]:
                changes.append(
                    f'{r["domain"]}: HTTP {p.get("http", {}).get("http_code")} '
                    f'-> {r["http"]["http_code"]}')
    for r in results:
        exp = r.get("expires", "")
        if exp:
            try:
                d = datetime.date.fromisoformat(exp)
                delta = (d - today).days
                if 0 <= delta <= 30:
                    expiring.append(f'{r["domain"]} expires in {delta}d ({exp})')
            except ValueError:
                pass
    out["changes_vs_previous"] = changes
    out["expiring_within_30d"] = expiring

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(f"lookalikes: {len(results)} checked in {elapsed:.1f}s — "
          f"{counts['available']} available, {counts['registered']} registered, "
          f"{counts['unknown']} unknown")
    for c in changes:
        print("  CHANGE: " + c)
    for e in expiring:
        print("  EXPIRING: " + e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
