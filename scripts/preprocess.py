#!/usr/bin/env python3
"""Local pre-processing pipeline for Mukdo / Muse — the "filter" half
of the compute build (council debate cpu-power-where-it-helps-2026-12-02:
ranked use #2, B's #1, A's #3).

Purpose: shrink raw material locally BEFORE any token is spent on a
model. 400 scanned names -> top 20 worth showing a model. Raw
Facebook text -> cleaned, scored leads. This is the closest thing to
"more power" the Muse/Gemini token limits allow: fewer tokens spent,
on better material.

Three stages, pure standard library unless stated:
1. clean_text() — strip HTML/URLs/boilerplate, normalize whitespace.
2. score_domain() / score_lead() — deterministic regex + keyword
   scoring, 0-100 with reasons. No model needed; this is the Python
   baseline the Kaggle SLM test is measured against.
3. semantic_filter() — rank names by closeness to target keywords.
   Backend "tfidf" (stdlib, always available: character 3-gram TF-IDF
   cosine) or "minilm" (sentence-transformers all-MiniLM-L6-v2, only
   when the library is installed — on a GitHub Actions runner or
   Kaggle it is a pip install away; locally it is attempted, timed,
   and reported).

Usage:
  python3 preprocess.py domains --input names.json --top 20
      [--backend tfidf|minilm] [--queries mukdo,ai,business]
  python3 preprocess.py text --input posts.txt --out cleaned.jsonl
  python3 preprocess.py bench --names 400 [--backend tfidf|minilm]
      (times the semantic filter on N names; used for the build report)

Input "names.json": a JSON list of domain strings, or the dropped-
domains store format {domain: {...}}. Output is JSON with scores,
timings, and the top-N shortlist printed to stdout.
"""
import argparse
import html
import json
import math
import re
import sys
import time
from collections import Counter

KEYWORDS = ["mukdo", "ai", "business", "gold", "scammer", "spam", "video",
            "dishes", "gite", "namaste", "clear", "patch", "brain",
            "sentinel", "atlas", "shop", "store"]
STRONG_KEYWORDS = [k for k in KEYWORDS if len(k) >= 3]

LEAD_KEYWORDS = ["ai", "artificial intelligence", "chatbot", "automation",
                 "business", "shop", "store", "dropshipping", "ecommerce",
                 "domain", "website", "seo", "marketing", "saas", "startup"]
SPAM_SIGNALS = [r"make money fast", r"100% free", r"click here", r"dm me",
                r"whatsapp", r"limited offer", r"earn \$", r"crypto.*doubl"]


# ---------------------------------------------------------------- text clean
def clean_text(text):
    """Strip HTML, URLs, emails, boilerplate lines; normalize space."""
    if not text:
        return ""
    s = html.unescape(text)
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.I | re.S)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.I | re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"https?://\S+|www\.\S+", " ", s)
    s = re.sub(r"\S+@\S+", " ", s)
    lines = []
    for ln in s.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        low = ln.lower()
        # Boilerplate / chrome: nav, cookie banners, footers.
        if re.fullmatch(r"(home|menu|search|login|sign up|cookies|privacy|"
                        r"terms|copyright.*|all rights reserved)", low):
            continue
        lines.append(ln)
    s = " ".join(lines)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def tokenize_words(text):
    return re.findall(r"[a-z]{2,}", text.lower())


# ------------------------------------------------------------ domain scoring
def score_domain(domain):
    """Deterministic 0-100 brandability / project-relevance score.

    Mirrors the scan's tier logic, then adds length, shape and
    pronounceability heuristics. Returns (score, reasons list).
    """
    base = domain.lower().removesuffix(".com").removesuffix(".ai")
    reasons = []
    score = 50.0
    if any(k in base for k in STRONG_KEYWORDS):
        score += 25
        reasons.append("project keyword")
    elif base.startswith("ai") or base.endswith("ai"):
        score += 10
        reasons.append("ai at word edge")
    n = len(base)
    if 4 <= n <= 6:
        score += 10
        reasons.append("short (4-6)")
    elif n <= 8:
        score += 5
    elif n > 10:
        score -= 8
        reasons.append("long (>10)")
    if re.search(r"\d", base):
        score -= 15
        reasons.append("has digits")
    if "-" in base or "_" in base:
        score -= 10
        reasons.append("has hyphen/underscore")
    vowels = sum(1 for c in base if c in "aeiou")
    ratio = vowels / max(n, 1)
    if 0.3 <= ratio <= 0.6:
        score += 5
        reasons.append("pronounceable vowel ratio")
    elif ratio < 0.2:
        score -= 5
        reasons.append("consonant-heavy")
    if re.search(r"(.)\1\1", base):
        score -= 5
        reasons.append("triple letter")
    if re.search(r"(.)\1", base):
        score -= 2
    score = max(0, min(100, round(score)))
    return score, reasons


# -------------------------------------------------------------- lead scoring
def score_lead(text):
    """Score a Facebook post / scraped text block as a lead, 0-100.

    Keyword density for project words, minus spam signals, minus
    noise (too short, too long, ALL-CAPS shouting). Returns
    (score, reasons).
    """
    clean = clean_text(text)
    words = tokenize_words(clean)
    reasons = []
    score = 30.0
    if not words:
        return 0, ["empty after cleaning"]
    hits = Counter()
    for w in words:
        if w in LEAD_KEYWORDS:
            hits[w] += 1
    density = sum(hits.values()) / len(words)
    score += min(40, density * 400)
    if hits:
        reasons.append(f"keywords: {', '.join(sorted(hits))}")
    low = clean.lower()
    for pat in SPAM_SIGNALS:
        if re.search(pat, low):
            score -= 12
            reasons.append(f"spam signal: {pat}")
    if len(words) < 5:
        score -= 15
        reasons.append("too short")
    elif len(words) > 300:
        score -= 5
        reasons.append("very long")
    caps = sum(1 for c in clean if c.isupper())
    if len(clean) > 0 and caps / len(clean) > 0.25:
        score -= 10
        reasons.append("mostly caps")
    score = max(0, min(100, round(score)))
    return score, reasons


# --------------------------------------------------------- semantic filtering
def _char_ngrams(s, n=3):
    s = "#" + re.sub(r"[^a-z]", "", s.lower()) + "#"
    return [s[i:i + n] for i in range(max(1, len(s) - n + 1))]


def _tfidf_vectors(docs):
    """Tiny stdlib TF-IDF over character 3-grams. Returns (vectors, idf)."""
    df = Counter()
    tf_list = []
    for d in docs:
        grams = _char_ngrams(d)
        tf = Counter(grams)
        tf_list.append(tf)
        for g in tf:
            df[g] += 1
    n = len(docs)
    idf = {g: math.log((n + 1) / (c + 1)) + 1.0 for g, c in df.items()}
    vecs = []
    for tf in tf_list:
        v = {g: (c / max(1, sum(tf.values()))) * idf[g] for g, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({g: x / norm for g, x in v.items()})
    return vecs, idf


def _cosine(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def semantic_filter_tfidf(names, queries, top_n=20):
    """Rank names by max cosine similarity to any query (char-3-gram TF-IDF)."""
    docs = list(names) + list(queries)
    vecs, _ = _tfidf_vectors(docs)
    name_vecs, query_vecs = vecs[:len(names)], vecs[len(names):]
    scored = []
    for name, v in zip(names, name_vecs):
        best = max(_cosine(v, q) for q in query_vecs)
        scored.append((round(best, 4), name))
    scored.sort(reverse=True)
    return scored[:top_n], scored


def semantic_filter_minilm(names, queries, top_n=20):
    """Rank names with sentence-transformers all-MiniLM-L6-v2.

    Imported lazily — raises ImportError with a clear message when
    the library is not installed, so the caller can fall back to TF-IDF.
    """
    from sentence_transformers import SentenceTransformer, util
    t0 = time.perf_counter()
    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    load_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    name_emb = model.encode(list(names), convert_to_tensor=True,
                            show_progress_bar=False)
    query_emb = model.encode(list(queries), convert_to_tensor=True,
                             show_progress_bar=False)
    scores = util.cos_sim(name_emb, query_emb).max(dim=1).values
    encode_s = time.perf_counter() - t0
    ranked = sorted(zip([round(float(s), 4) for s in scores], names),
                    reverse=True)
    return ranked[:top_n], ranked, {"load_s": round(load_s, 2),
                                    "encode_s": round(encode_s, 2)}


# ------------------------------------------------------------------- loading
def load_names(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        return sorted(data.keys())
    if isinstance(data, list):
        out = []
        for item in data:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and "domain" in item:
                out.append(item["domain"])
        return out
    raise ValueError("names file must be a JSON list or {domain: ...} object")


# ------------------------------------------------------------------------ CLI
def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_dom = sub.add_parser("domains", help="score + rank domain names")
    p_dom.add_argument("--input", required=True)
    p_dom.add_argument("--top", type=int, default=20)
    p_dom.add_argument("--backend", choices=["tfidf", "minilm"], default="tfidf")
    p_dom.add_argument("--queries", default="mukdo,ai,business,shop,gold")

    p_txt = sub.add_parser("text", help="clean + score text posts")
    p_txt.add_argument("--input", required=True, help="text file, one post per line, or .jsonl with a 'text' field")
    p_txt.add_argument("--out", default=None, help="write cleaned+scored JSONL here (default: stdout)")

    p_bench = sub.add_parser("bench", help="time the semantic filter on N names")
    p_bench.add_argument("--names", type=int, default=400)
    p_bench.add_argument("--backend", choices=["tfidf", "minilm"], default="tfidf")
    p_bench.add_argument("--queries", default="mukdo,ai,business,shop,gold")
    p_bench.add_argument("--input", default=None, help="names JSON (default: synthetic list)")

    args = ap.parse_args()
    t_start = time.perf_counter()

    if args.cmd == "domains":
        names = load_names(args.input)
        queries = [q.strip() for q in args.queries.split(",") if q.strip()]
        t0 = time.perf_counter()
        scored = [(score_domain(d)[0], d) for d in names]
        score_s = time.perf_counter() - t0
        scored.sort(reverse=True)
        if args.backend == "minilm":
            t0 = time.perf_counter()
            try:
                top_sem, _, meta = semantic_filter_minilm(names, queries, args.top)
                sem_s = time.perf_counter() - t0
                backend_note = f"minilm {meta}"
            except ImportError as e:
                print(f"minilm unavailable ({e}); falling back to tfidf",
                      file=sys.stderr)
                top_sem, _ = semantic_filter_tfidf(names, queries, args.top)
                sem_s = time.perf_counter() - t0
                backend_note = "tfidf (minilm missing)"
        else:
            t0 = time.perf_counter()
            top_sem, _ = semantic_filter_tfidf(names, queries, args.top)
            sem_s = time.perf_counter() - t0
            backend_note = "tfidf"
        out = {
            "input": args.input, "names": len(names),
            "top_by_regex_score": [{"domain": d, "score": s}
                                   for s, d in scored[:args.top]],
            "top_by_semantic": [{"domain": d, "similarity": s}
                                for s, d in top_sem],
            "timings_s": {"regex_scoring": round(score_s, 3),
                          "semantic_filter": round(sem_s, 3),
                          "total": round(time.perf_counter() - t_start, 3)},
            "backend": backend_note,
        }
        print(json.dumps(out, indent=1))
        return 0

    if args.cmd == "text":
        rows = []
        with open(args.input, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    obj = json.loads(ln)
                    text = obj.get("text", "") if isinstance(obj, dict) else ln
                except json.JSONDecodeError:
                    text = ln
                clean = clean_text(text)
                score, reasons = score_lead(text)
                rows.append({"original_chars": len(text),
                             "cleaned": clean,
                             "cleaned_chars": len(clean),
                             "lead_score": score, "reasons": reasons})
        rows.sort(key=lambda r: -r["lead_score"])
        dest = open(args.out, "w", encoding="utf-8") if args.out else sys.stdout
        for r in rows:
            dest.write(json.dumps(r) + "\n")
        if args.out:
            dest.close()
        print(f"scored {len(rows)} posts in "
              f"{time.perf_counter() - t_start:.2f}s "
              f"(top score {rows[0]['lead_score'] if rows else 0})",
              file=sys.stderr)
        return 0

    if args.cmd == "bench":
        if args.input:
            names = load_names(args.input)[:args.names]
        else:
            import random
            random.seed(7)
            syll = ["muk", "do", "ai", "shop", "gold", "vex", "zor", "lin",
                    "tor", "nex", "quik", "zen", "orb", "pix", "lum"]
            names = ["".join(random.choice(syll) for _ in range(random.randint(2, 3)))
                     + ".com" for _ in range(args.names)]
        queries = [q.strip() for q in args.queries.split(",") if q.strip()]
        t0 = time.perf_counter()
        if args.backend == "minilm":
            top, _, meta = semantic_filter_minilm(names, queries, 20)
            elapsed = time.perf_counter() - t0
            print(json.dumps({"backend": "minilm", "names": len(names),
                              "model_load_s": meta["load_s"],
                              "encode_s": meta["encode_s"],
                              "total_s": round(elapsed, 2),
                              "names_per_second": round(len(names) / elapsed, 1),
                              "top5": top[:5]}, indent=1))
        else:
            top, _ = semantic_filter_tfidf(names, queries, 20)
            elapsed = time.perf_counter() - t0
            print(json.dumps({"backend": "tfidf", "names": len(names),
                              "total_s": round(elapsed, 3),
                              "names_per_second": round(len(names) / elapsed, 1),
                              "top5": top[:5]}, indent=1))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
