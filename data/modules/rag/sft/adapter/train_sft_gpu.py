#!/usr/bin/env python
"""Plant-virus RAG generator SFT: Qwen2.5-3B-Instruct + LoRA on the MUSA GPU box.

GPU variant of the yun280 train_sft_lora.py: data handling and LoRA config are
unchanged; only device/dtype settings differ (cuda device, bf16, pin_memory,
full 1024-token cutoff without the CPU batch constraints).

Prompt = chat template(system, instruction)      (the `input` field is empty in this dataset)
Label  = output + eos, prompt tokens masked to -100
Cutoff = 1024 tokens; the answer stays fully supervised, the prompt tail is trimmed to fit.

Full run : python /root/autodl-tmp/sft/train_sft_gpu.py
Smoke    : SMOKE=1 ... (64 examples, 3 steps)   |  LIMIT=<n> caps dataset size
Resume   : RESUME=1 ... (newest checkpoint in output dir)
"""
import os
import sys
import json
import time
import inspect

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import torch

from datasets import Dataset
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
    TrainerCallback,
)
from peft import LoraConfig, get_peft_model

BASE = "/root/autodl-tmp/sft"
MODEL_DIR = os.environ.get("MODEL_DIR", "/root/autodl-tmp/models/qwen2.5-3b-instruct")
DATA = os.path.join(BASE, "data", "train.jsonl")
OUT = os.environ.get("OUT_DIR", os.path.join(BASE, "out", "lora-qwen2.5-3b-instruct-pvrag"))
CUTOFF = int(os.environ.get("CUTOFF", "1024"))
SEED = 42

SMOKE = os.environ.get("SMOKE", "0") == "1"
LIMIT = int(os.environ.get("LIMIT", "64" if SMOKE else "0"))
DEVICE = os.environ.get("SFT_DEVICE", "cuda")


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def patch_musa_rng():
    """MUSA torch lacks the torch.cuda.random submodule that Trainer's
    _save_rng_state reaches for when checkpointing; the equivalent functions
    live directly on torch.cuda. Alias them so checkpoints save normally."""
    import types
    if hasattr(torch.cuda, "random"):
        return
    sub = types.SimpleNamespace()
    for name in ("get_rng_state", "set_rng_state", "get_rng_state_all",
                 "set_rng_state_all", "manual_seed", "manual_seed_all",
                 "seed", "seed_all", "initial_seed"):
        fn = getattr(torch.cuda, name, None)
        if fn is not None:
            setattr(sub, name, fn)
    torch.cuda.random = sub
    log("patched torch.cuda.random for MUSA checkpoint RNG state")


def read_rows(path, limit=0):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
            if limit and len(rows) >= limit:
                break
    return rows


def main():
    t0 = time.time()
    if DEVICE == "cuda" and not torch.cuda.is_available():
        raise SystemExit("cuda device requested but torch.cuda.is_available() is False")
    if DEVICE == "cuda":
        log(f"device: {torch.cuda.get_device_name(0)} | "
            f"mem {torch.cuda.get_device_properties(0).total_memory/1e9:.1f} GB")
        patch_musa_rng()

    tok = AutoTokenizer.from_pretrained(MODEL_DIR)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    eos = tok.eos_token or ""
    log(f"tokenizer: eos={eos!r} pad={tok.pad_token!r} vocab={len(tok)}")

    rows = read_rows(DATA, LIMIT)
    log(f"rows={len(rows)} (limit={LIMIT or 'none'})")

    t = time.time()
    feats = []
    for row in rows:
        system = (row.get("system") or "").strip()
        instruction = (row.get("instruction") or "").strip()
        extra = (row.get("input") or "").strip()
        answer = (row.get("output") or "").strip()
        if not answer:
            continue
        if extra:
            instruction = f"{instruction}\n\n{extra}"
        msgs = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": instruction}
        ]
        prompt_text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        prompt_ids = tok(prompt_text, add_special_tokens=False)["input_ids"]
        ans_ids = tok(answer + eos, add_special_tokens=False)["input_ids"]
        room = max(CUTOFF - len(ans_ids), 64)
        prompt_ids = prompt_ids[:room]
        input_ids = prompt_ids + ans_ids
        feats.append(
            {
                "input_ids": input_ids,
                "labels": [-100] * len(prompt_ids) + list(ans_ids),
                "attention_mask": [1] * len(input_ids),
            }
        )
    lens = sorted(len(f["input_ids"]) for f in feats)
    log(
        f"tokenized={len(feats)} in {time.time()-t:.1f}s | tokens mean={sum(lens)/len(lens):.0f} "
        f"p50={lens[len(lens)//2]} p95={lens[int(len(lens)*0.95)]} max={lens[-1]}"
    )
    ds = Dataset.from_list(feats)

    t = time.time()
    # bf16 on device; load in bf16 directly when the model weights allow it
    load_dtype = torch.bfloat16 if DEVICE == "cuda" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_DIR, dtype=load_dtype, low_cpu_mem_usage=True,
        attn_implementation="sdpa" if DEVICE == "cuda" else "eager",
    )
    model.config.use_cache = False
    if DEVICE == "cuda":
        model = model.to(DEVICE)
    log(f"model loaded dtype={model.dtype} device={next(model.parameters()).device} "
        f"in {time.time()-t:.1f}s")

    lora = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules="all-linear",
    )
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()

    os.makedirs(OUT, exist_ok=True)
    steps_per_epoch = max(len(feats) // (4 * 4), 1)
    from transformers import TrainingArguments as _TA

    supported = set(inspect.signature(_TA.__init__).parameters)
    extra_args = {}
    if "group_by_length" in supported:
        extra_args["group_by_length"] = True

    args = TrainingArguments(
        output_dir=OUT,
        **extra_args,
        per_device_train_batch_size=int(os.environ.get("BS", "4")),
        gradient_accumulation_steps=int(os.environ.get("GA", "4")),
        num_train_epochs=3,
        max_steps=int(os.environ.get("MAX_STEPS", "3" if SMOKE else "-1")),
        learning_rate=1e-4,
        lr_scheduler_type="cosine",
        warmup_steps=min(25, steps_per_epoch),
        logging_steps=1 if SMOKE else 5,
        logging_first_step=True,
        save_strategy="no" if SMOKE else "steps",
        save_steps=200,
        save_total_limit=2,
        dataloader_num_workers=4,
        dataloader_pin_memory=(DEVICE == "cuda"),
        use_cpu=(DEVICE != "cuda"),
        bf16=(DEVICE == "cuda"),
        fp16=False,
        report_to="none",
        seed=SEED,
        remove_unused_columns=False,
        disable_tqdm=True,
        # plain (non-fused) AdamW: the MUSA build rejects fused=True
        optim="adamw_torch",
    )
    total_steps = args.max_steps if args.max_steps > 0 else int(steps_per_epoch * 3)
    log(
        f"plan: steps/epoch~{steps_per_epoch} total~{total_steps} "
        f"effective_batch={args.per_device_train_batch_size*args.gradient_accumulation_steps} "
        f"lr=1e-4 cosine warmup={args.warmup_steps}"
    )

    # Explicit unfused AdamW handed to Trainer: on cuda the Trainer would
    # otherwise swap adamw_torch for the fused kernel, which MUSA lacks.
    optimizer = None
    if DEVICE == "cuda":
        optimizer = torch.optim.AdamW(
            [p for p in model.parameters() if p.requires_grad],
            lr=args.learning_rate, betas=(args.optim_betas if hasattr(args, "optim_betas") else (0.9, 0.999)),
            eps=args.adam_epsilon, weight_decay=args.weight_decay, fused=False,
        )

    collator = DataCollatorForSeq2Seq(
        tok, padding="longest", pad_to_multiple_of=8, label_pad_token_id=-100
    )

    class ProgressETA(TrainerCallback):
        """Print elapsed / steps-per-hour / ETA after every logged step."""

        def __init__(self, total):
            self.total = total
            self.t0 = None

        def on_train_begin(self, args_, state, control, **kw):
            self.t0 = time.time()

        def on_log(self, args_, state, control, logs=None, **kw):
            if not self.t0 or not state.global_step:
                return
            el = time.time() - self.t0
            spm = state.global_step / max(el / 60, 1e-9)
            eta_h = (self.total - state.global_step) / max(spm, 1e-9) / 60
            loss = (logs or {}).get("loss")
            mem = torch.cuda.max_memory_allocated() / 1e9 if DEVICE == "cuda" else 0
            print(
                f"[eta] step {state.global_step}/{self.total} elapsed={el/60:.1f}min "
                f"loss={loss} {spm:.2f} step/min eta={eta_h:.1f}h peak_mem={mem:.1f}GB",
                flush=True,
            )

    trainer = Trainer(
        model=model, args=args, train_dataset=ds, data_collator=collator,
        callbacks=[ProgressETA(total_steps)],
        optimizers=(optimizer, None) if optimizer is not None else (None, None),
    )

    resume = None
    if os.environ.get("RESUME", "0") == "1" and os.path.isdir(OUT):
        ckpts = sorted(
            (d for d in os.listdir(OUT) if d.startswith("checkpoint-")),
            key=lambda d: int(d.split("-")[-1]),
        )
        if ckpts:
            resume = os.path.join(OUT, ckpts[-1])
            log(f"resume from {resume}")

    t = time.time()
    trainer.train(resume_from_checkpoint=resume)
    trainer.save_model(OUT)
    tok.save_pretrained(OUT)
    log(f"done: train wall={(time.time()-t)/3600:.2f}h -> {OUT} "
        f"(total {(time.time()-t0)/60:.1f} min)")


if __name__ == "__main__":
    main()
