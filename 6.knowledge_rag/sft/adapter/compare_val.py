#!/usr/bin/env python
"""Before/after generation check for the plant-virus SFT LoRA on held-out val rows.

Loads the base Qwen2.5-3B-Instruct once, generates for each sampled val row
(a) with the base model and (b) with the trained LoRA adapter attached, and
writes both to JSONL for inspection. Deterministic (greedy) decoding.

    python /root/autodl-tmp/sft/compare_val.py [--n 24] [--tasks single,refusal]
"""
import argparse
import json
import random
import time

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL_DIR = "/root/autodl-tmp/models/qwen2.5-3b-instruct"
ADAPTER = "/root/autodl-tmp/sft/out/lora-qwen2.5-3b-instruct-pvrag"
VAL = "/root/autodl-tmp/sft/data/val.jsonl"
OUT = "/root/autodl-tmp/sft/out/compare_val.jsonl"
DEV = "cuda"


def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)


def build(tok, system, instruction):
    msgs = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": instruction}]
    return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)


@torch.inference_mode()
def gen(model, tok, system, instruction, max_new=220):
    text = build(tok, system, instruction)
    enc = tok(text, return_tensors="pt", add_special_tokens=False).to(DEV)
    out = model.generate(
        **enc, max_new_tokens=max_new, do_sample=False,
        pad_token_id=tok.pad_token_id or tok.eos_token_id,
        eos_token_id=tok.eos_token_id,
    )
    new = out[0][enc["input_ids"].shape[1]:]
    return tok.decode(new, skip_special_tokens=True).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--tasks", default="single,refusal")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    tasks = set(args.tasks.split(","))
    rows = [json.loads(l) for l in open(VAL, encoding="utf-8") if l.strip()]
    rows = [r for r in rows if r["task"] in tasks]
    per = max(1, args.n // len(tasks))
    rng = random.Random(args.seed)
    picked = []
    for t in sorted(tasks):
        pool = [r for r in rows if r["task"] == t]
        rng.shuffle(pool)
        picked.extend(pool[:per])
    log(f"val rows={len(rows)} tasks={sorted(tasks)} sampling={len(picked)}")

    tok = AutoTokenizer.from_pretrained(MODEL_DIR)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    t = time.time()
    base = AutoModelForCausalLM.from_pretrained(
        MODEL_DIR, dtype=torch.bfloat16, low_cpu_mem_usage=True,
        attn_implementation="sdpa").to(DEV).eval()
    log(f"base loaded in {time.time()-t:.1f}s")

    base_out = []
    t = time.time()
    for i, r in enumerate(picked, 1):
        base_out.append(gen(base, tok, r["system"], r["instruction"]))
        if i % 8 == 0:
            log(f"base {i}/{len(picked)} {time.time()-t:.0f}s")

    t = time.time()
    tuned = PeftModel.from_pretrained(base, ADAPTER).eval()
    log(f"adapter attached in {time.time()-t:.1f}s")

    tuned_out = []
    t = time.time()
    for i, r in enumerate(picked, 1):
        tuned_out.append(gen(tuned, tok, r["system"], r["instruction"]))
        if i % 8 == 0:
            log(f"tuned {i}/{len(picked)} {time.time()-t:.0f}s")

    with open(OUT, "w", encoding="utf-8") as f:
        for r, b, a in zip(picked, base_out, tuned_out):
            f.write(json.dumps({
                "task": r["task"], "lang": r["lang"], "doc_key": r["doc_key"],
                "question": r["instruction"].rsplit("Question:", 1)[-1].strip(),
                "expected": r["output"], "base": b, "tuned": a,
            }, ensure_ascii=False) + "\n")
    log(f"written {OUT}")


if __name__ == "__main__":
    main()
