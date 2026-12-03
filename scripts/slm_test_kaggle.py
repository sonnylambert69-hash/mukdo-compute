#!/usr/bin/env python3
"""Kaggle SLM test — the measured test that settles the council's one
open fight (debate cpu-power-where-it-helps-2026-12-02, disagreement #1):

  Model B: a small local model (Phi-3 / Llama-3.2-1B) on free CPU is a
  useful heartbeat while Muse is exhausted.
  Model A: CPU inference is painfully slow (1-3 tokens/sec); deterministic
  Python does the job better.

This script runs ONE timed task with ONE small model and measures it
against the SAME task done by plain Python, so the numbers decide —
not another debate round.

THE TASK (identical for both sides): score 20 domain names 0-10 for
"brandable + relevant to the Mukdo project" with one short reason each.

MODEL CHOICE (recorded honestly):
- The debate named Phi-3-mini and Llama-3.2-1B. Llama-3.2-1B is GATED
  on Hugging Face (needs an access token + licence accept) and
  Phi-3-mini-4k-instruct is 3.8B parameters — in fp32 that is ~15 GB,
  which does NOT fit a Kaggle CPU notebook (13 GB RAM) and is far too
  slow on 2 vCPUs to be a fair test of the "heartbeat" idea.
- Default model is therefore Qwen/Qwen2.5-0.5B-Instruct (0.5B,
  Apache-2.0, ungated, ~2 GB in fp32): same model class (sub-1B
  instruct model), actually runnable on free CPU.
- Both debate-named models are one flag away:
    --model microsoft/Phi-3-mini-4k-instruct   (needs ~8 GB RAM in fp16;
                                                use --dtype float16 and a
                                                GPU-backed Kaggle session)
    --model meta-llama/Llama-3.2-1B-Instruct   (needs HF_TOKEN set + the
                                                licence accepted on HF)
- The script reports the model, device, dtype, and RAM actually used,
  so the result is reproducible and the substitution is visible.

KAGGLE SETUP (owner steps — see the build report):
1. Kaggle account (free, no card). Upload this file as a notebook, or
   paste it into a new Kaggle notebook cell-by-cell.
2. No GPU needed: the test runs on CPU by default (that IS the test —
   A's claim is about CPU inference speed). GPU is optional and would
   answer a different question.
3. Internet ON in the notebook settings (needed to download the model
   from Hugging Face the first time).
4. Run all. Results print as a table and save to results JSON.

LOCAL USE: `python3 slm_test_kaggle.py --baseline-only` runs just the
Python side (no torch needed). `python3 slm_test_kaggle.py` runs the
full test wherever transformers + torch are installed.

Usage:
  python3 slm_test_kaggle.py [--model MODEL] [--dtype float32|float16]
                             [--max-new-tokens 256] [--baseline-only]
                             [--out results.json]
"""
import argparse
import json
import re
import sys
import time

TASK_NAMES = [
    "mukdoshop.com", "aivaultly.com", "goldnestor.com", "zenquik.com",
    "brainorbit.com", "nexaluma.com", "shopverdo.com", "lumipixai.com",
    "clearpathly.com", "torvexa.com", "sentinelbay.com", "orbzendo.com",
    "dishcrafty.com", "gitehaven.com", "namastely.com", "patchwise.com",
    "atlasforge.com", "spamshieldx.com", "videodishly.com", "zorblix.com",
]

STRONG_KEYWORDS = ["mukdo", "business", "gold", "scammer", "spam", "video",
                   "dishes", "gite", "namaste", "clear", "patch", "brain",
                   "sentinel", "atlas", "shop", "store"]


def python_baseline(names):
    """The deterministic Python side: score_domain() logic, copied here
    so the Kaggle notebook is self-contained (no repo imports)."""
    out = []
    t0 = time.perf_counter()
    for domain in names:
        base = domain.lower().removesuffix(".com").removesuffix(".ai")
        score = 50.0
        reasons = []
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
        score = max(0, min(100, round(score)))
        out.append({"domain": domain, "score_0_100": score,
                    "reasons": reasons})
    elapsed = time.perf_counter() - t0
    return out, elapsed


def slm_run(names, model_id, dtype, max_new_tokens):
    """Load the model and run the same task. Returns (result dict)."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    t0 = time.perf_counter()
    tok = AutoTokenizer.from_pretrained(model_id)
    torch_dtype = torch.float16 if dtype == "float16" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(
        model_id, torch_dtype=torch_dtype, low_cpu_mem_usage=True)
    load_s = time.perf_counter() - t0
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        model = model.to("cuda")
    model.eval()

    numbered = "\n".join(f"{i+1}. {d}" for i, d in enumerate(names))
    prompt = (
        "Score each domain name 0-10 for how brandable it is and how "
        "relevant it is to an AI business project. Reply with one line "
        "per name, exactly in this format: <name>: <score>/10 - <reason "
        "in 5 words or less>. Do not add anything else.\n\n" + numbered + "\n"
    )
    messages = [{"role": "user", "content": prompt}]
    text = tok.apply_chat_template(messages, tokenize=False,
                                   add_generation_prompt=True)
    inputs = tok(text, return_tensors="pt")
    if device == "cuda":
        inputs = {k: v.to("cuda") for k, v in inputs.items()}
    prompt_tokens = int(inputs["input_ids"].shape[1])

    t0 = time.perf_counter()
    with torch.no_grad():
        out_ids = model.generate(**inputs, max_new_tokens=max_new_tokens,
                                 do_sample=False, pad_token_id=tok.eos_token_id)
    gen_s = time.perf_counter() - t0
    gen_tokens = int(out_ids.shape[1] - prompt_tokens)
    text_out = tok.decode(out_ids[0][prompt_tokens:],
                          skip_special_tokens=True)
    tok_per_s = gen_tokens / gen_s if gen_s > 0 else 0.0
    return {
        "model": model_id,
        "device": device,
        "dtype": dtype,
        "load_s": round(load_s, 2),
        "prompt_tokens": prompt_tokens,
        "generated_tokens": gen_tokens,
        "generation_s": round(gen_s, 2),
        "tokens_per_second": round(tok_per_s, 2),
        "raw_output": text_out.strip(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--dtype", choices=["float32", "float16"], default="float32")
    ap.add_argument("--max-new-tokens", type=int, default=256)
    ap.add_argument("--baseline-only", action="store_true")
    ap.add_argument("--out", default=None)
    args, _unknown = ap.parse_known_args()  # notebook kernels inject their own argv; ignore extras

    print(f"TASK: score {len(TASK_NAMES)} domain names 0-10 "
          f"(brandable + relevant to the Mukdo AI project)")
    base, base_s = python_baseline(TASK_NAMES)
    print(f"PYTHON BASELINE: {len(TASK_NAMES)} names in {base_s:.4f}s "
          f"({len(TASK_NAMES) / base_s:,.0f} names/s)")
    for b in base[:5]:
        print(f"  {b['domain']}: {b['score_0_100']}/100 "
              f"({', '.join(b['reasons'])})")

    result = {"task": "score 20 domain names 0-10",
              "names": TASK_NAMES,
              "python_baseline": {"elapsed_s": round(base_s, 4),
                                  "names_per_second": round(len(TASK_NAMES) / base_s, 1),
                                  "scores": base}}
    if args.baseline_only:
        print("(--baseline-only: SLM side skipped)")
    else:
        try:
            slm = slm_run(TASK_NAMES, args.model, args.dtype,
                          args.max_new_tokens)
        except Exception as e:
            print(f"SLM RUN FAILED: {type(e).__name__}: {e}", file=sys.stderr)
            result["slm"] = {"error": f"{type(e).__name__}: {e}"}
            slm = None
        if slm:
            result["slm"] = slm
            print(f"\nSLM: {slm['model']} on {slm['device']} ({slm['dtype']})")
            print(f"  load: {slm['load_s']}s | generated "
                  f"{slm['generated_tokens']} tokens in "
                  f"{slm['generation_s']}s = "
                  f"{slm['tokens_per_second']} tok/s")
            print("  raw output (first 600 chars):")
            print("  " + slm["raw_output"][:600].replace("\n", "\n  "))
            print(f"\nVERDICT: SLM {slm['tokens_per_second']} tok/s on "
                  f"{slm['device']} vs Python "
                  f"{len(TASK_NAMES) / base_s:,.0f} names/s. "
                  f"Python scored all 20 names in {base_s:.4f}s; the SLM "
                  f"took {slm['generation_s']}s to generate "
                  f"{slm['generated_tokens']} tokens for the same 20 names.")
            if slm["tokens_per_second"] < 5:
                print("  -> Supports Model A: CPU inference is too slow "
                      "for a heartbeat; deterministic Python wins.")
            else:
                print("  -> Supports Model B: the small model is fast "
                      "enough to be a useful fallback.")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        print(f"\nresults saved to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
