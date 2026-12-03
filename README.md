# Mukdo COMPUTE POWER — build

Owner-approved 2026-12-02 ~23:02 EST ("Yes, do it"). Implements the
council debate `../council/cpu-power-where-it-helps-2026-12-02.md`,
ranked uses #1–#4, plus the measured SLM test (#5, contested).

## What this is

Free compute for Mukdo, in this order:

1. **Parallel domain & lookalike scanning** on GitHub Actions
   (free runners, 2 vCPU / 7 GB, no card).
2. **Local pre-processing** before any model sees the data — text
   cleaning, regex lead scoring, semantic filtering — so the tokens
   Smith does have are spent only on the best material.
3. **Kaggle SLM test** — one small model, one timed task, measured
   against plain Python, to settle the council's open fight.
4. **Scheduled automation + ping monitors.**

## Layout

```
compute/
  README.md                  this file
  workflows/                 GitHub Actions YAML — copy into the repo's
    dropped-domain-scan.yml    .github/workflows/ (see Deploy below)
    lookalike-scan.yml
    preprocess.yml
    ping-monitor.yml
  scripts/                   plain Python 3.12, stdlib unless noted
    fetch_candidates.py      fetch PendingDelete drop list, shard it
    scan_shard.py            check one shard (RDAP -> DoH fallback)
    combine_results.py       merge shards + shortlist + tab snippet
    lookalike_check.py       re-check lookalike names (DoH+RDAP+HTTP)
    combine_lookalike.py     merge lookalike shards + diff vs previous
    preprocess.py            clean text, score domains/leads, semantic filter
    ping_check.py            hourly uptime check, 9 endpoints
    slm_test_kaggle.py       Kaggle SLM test (CPU) vs Python baseline
  tests/
    sample_domains.json      20 real names from dropped-domains.json
    sample_posts.txt         8 synthetic Facebook-style posts
    lookalike_names.txt      the 68 lookalike names (2026-12-02 analysis)
  .venv/                     local test venv (sentence-transformers trial)
  .pip-tmp/                  pip temp dir (this box's /tmp is only 512 MB)
```

## Deploy (needs the owner — see "Auth wall" below)

1. Create a **PUBLIC** GitHub repo, e.g. `mukdo-compute`
   (public = unlimited free Actions minutes; private = 2,000/min/mo
   and the expanded 4,000-name scan would not fit — see the math in
   each workflow header).
2. Copy this whole `compute/` tree into it, with `workflows/` moved
   to `.github/workflows/`:
   ```
   git clone <new repo> && cp -r compute/* <repo>/ &&
   mkdir -p <repo>/.github/workflows &&
   mv <repo>/workflows/*.yml <repo>/.github/workflows/ &&
   cd <repo> && git add -A && git commit -m "mukdo compute v1" && git push
   ```
3. Nothing else. The schedules run themselves. Results land in
   `results/scan/`, `results/lookalike/`, `results/ping/` in the repo.
4. The Kaggle SLM test: upload `scripts/slm_test_kaggle.py` as a
   Kaggle notebook (Internet ON, CPU session), run all, paste the
   printed table into the build report.

## What the workflows do NOT do

- Never touch the live site or the interface. The scan combine job
  writes `domain-tab-snippet.html` — a fragment the existing deploy
  pipeline can fold into the DOMAIN tab later. That wiring is a
  separate step, not done here.
- Never buy, register, contact, or sign up for anything.
- Never mine. Never resume ATLAS. No card anywhere.

## Free-tier math (billed Actions minutes)

| Workflow | Per run | Cadence | Per month |
|---|---|---|---|
| dropped-domain-scan (400 names, 4 shards) | ~10 min | every 6 h | ~1,200 |
| dropped-domain-scan (4,000 names, 4 shards) | ~100 min | every 6 h | ~12,000 — PUBLIC repo only |
| lookalike-scan (68 names, 2 shards) | ~5 min | weekly | ~20 |
| preprocess (daily) | ~2 min | daily | ~60 |
| ping-monitor | ~1 min | hourly | ~720 |
| **Total at 400 names** | | | **~2,000** |

Private-repo free allowance is 2,000 min/month, so the 400-name
setup sits right at the line on private — public is the safe choice.
Measured locally 2026-12-03: shard of 10 names in 7.1–7.7 s
(1.3–1.4 names/s, RDAP-bound, not CPU-bound — the 0.2 s polite
sleep dominates). 400 names across 4 shards ≈ 2 min wall time.

## Auth wall (owner steps — nothing below can be done by Smith alone)

1. **GitHub:** on this machine run `gh auth login`, then enter the
   fresh device code at https://github.com/login/device — or create a
   Personal Access Token (classic, repo scope) and paste it when
   asked. Then create the `mukdo-compute` repo and push this tree.
   (Confirmed 2026-12-03: `gh` is installed, `gh auth status` says
   "You are not logged into any GitHub hosts.")
2. **Kaggle:** create a free account at https://www.kaggle.com
   (no card). Upload `scripts/slm_test_kaggle.py` as a notebook,
   turn Internet ON, run on CPU. Note: Kaggle GPU sessions need
   phone verification — this test is CPU-only by design, so it
   should run without it; if Kaggle asks for a phone number anyway,
   that is the owner's call.
3. **No other logins.** Everything else in this tree runs without
   accounts (public endpoints only).

## Local test results (2026-12-03, this box, 4 vCPU)

See `../council/cpu-build-2026-12-02.md` for the full report. Headline
numbers: full scan pipeline (fetch 74,487-name drop list → 20
candidates → 2 shards → merge → shortlist) works end to end;
TF-IDF semantic filter 400 names in 0.01 s (41,413 names/s); Python
domain baseline 20 names in 0.0003 s (65,719 names/s); text scorer
ranks real leads above spam (spam posts score 0); all 9 sites UP.
MiniLM (all-MiniLM-L6-v2) timing: see the build report — install
notes included (this box's /tmp is a 512 MB tmpfs; pip needs
TMPDIR pointed at the workspace).
