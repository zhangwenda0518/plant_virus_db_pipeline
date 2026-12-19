#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Translate cached Chinese AI summaries into English (incremental).

The translation model is called through the same OpenAI-compatible endpoint
used by the production RAG service.  Credentials are read from an env file and
are never written to the repository or printed.

Run on the RAG host (recommended, no public rate limit):
    python src/knowledge/virus_profiles/translate_ai_summaries.py --all --workers 10 \
        --input /opt/plant_virus_db/ai_translate/zh \
        --output /opt/plant_virus_db/ai_translate/en \
        --env-file /opt/plant_virus_db/.env

Run locally when AI_API_URL / AI_API_KEY / AI_MODEL are configured:
    python src/knowledge/virus_profiles/translate_ai_summaries.py --all

Output: <output>/<slug>.en.json
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1].parent.parent
SUMMARIES = ROOT / "data" / "site" / "virus_ai_summaries"
DEFAULT_ENV_FILES = (
    ROOT / "src/knowledge/rag" / ".env",
    Path("/opt/plant_virus_db/.env"),
)

SYSTEM = (
    "You are a professional scientific translator. Translate Chinese Markdown "
    "into fluent academic English. Translate every section completely: do not "
    "summarize, merge, omit or add content. Preserve heading levels, table "
    "structure, citation markers like [1] and [E2], numbers, units, accession "
    "IDs, virus names and emphasis markers exactly. Output only the translation."
)

PRINT_LOCK = threading.Lock()


def log(message):
    line = "%s %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message)
    with PRINT_LOCK:
        print(line, flush=True)


def load_env(path=None):
    candidates = [Path(path)] if path else list(DEFAULT_ENV_FILES)
    for candidate in candidates:
        if not candidate.exists():
            continue
        env = {}
        for line in open(candidate, encoding="utf-8", errors="replace"):
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            env[key.strip()] = value
        return env
    raise SystemExit("no env file found; use --env-file or set AI_API_URL/AI_API_KEY/AI_MODEL")


def first_env(env, *keys):
    for key in keys:
        value = os.environ.get(key) or env.get(key)
        if value:
            return value
    raise SystemExit("missing environment variable: " + " / ".join(keys))


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def text_counts(text):
    return {
        "chars": len(text or ""),
        "headings": len(re.findall(r"(?m)^#{1,4}\s+", text or "")),
        "citations": len(re.findall(r"\[\d+\]", text or "")),
        "evidence": len(re.findall(r"\[E\d+\]", text or "")),
    }


def qa_counts(source, translated):
    src = text_counts(source)
    out = text_counts(translated)
    return {
        "src": src,
        "out": out,
        "headings_match": src["headings"] == out["headings"],
        "citations_match": src["citations"] == out["citations"],
        "evidence_match": src["evidence"] == out["evidence"],
    }


def split_halves(text):
    mid = len(text) // 2
    cut = text.rfind("\n\n", 0, mid)
    if cut < len(text) // 4:
        cut = mid
    return text[:cut].rstrip(), text[cut:].lstrip()


class Translator:
    def __init__(self, env, max_tokens=8000, retries=6):
        self.url = first_env(env, "AI_API_URL", "DEEPSEEK_API_URL")
        self.key = first_env(env, "AI_API_KEY", "DEEPSEEK_API_KEY")
        self.model = first_env(env, "AI_MODEL", "DEEPSEEK_MODEL")
        self.max_tokens = max_tokens
        self.retries = retries

    def _call(self, text, max_tokens=None):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": text},
            ],
            "temperature": 0.1,
            "max_tokens": max_tokens or self.max_tokens,
        }
        last = None
        for attempt in range(self.retries):
            try:
                response = requests.post(
                    self.url,
                    headers={"Authorization": "Bearer " + self.key,
                             "Content-Type": "application/json"},
                    json=payload,
                    timeout=300,
                )
                if response.status_code == 200:
                    data = response.json()
                    answer = data["choices"][0]["message"]["content"]
                    if not (answer or "").strip():
                        raise ValueError("empty translation")
                    return answer, data
                last = "HTTP %s: %s" % (response.status_code, response.text[:200])
                if response.status_code in (429, 500, 502, 503, 504):
                    time.sleep(min(60, 5 * (attempt + 1)))
                    continue
                raise RuntimeError(last)
            except Exception as exc:
                last = "%s: %s" % (type(exc).__name__, exc)
                time.sleep(min(60, 5 * (attempt + 1)))
        raise RuntimeError("translation failed after %d attempts: %s" % (self.retries, last))

    def translate(self, text):
        answer, raw = self._call(text)
        finish = (raw.get("choices") or [{}])[0].get("finish_reason")
        usage = raw.get("usage") or {}
        if finish == "length":
            left, right = split_halves(text)
            left_answer, left_raw = self._call(left)
            right_answer, right_raw = self._call(right)
            answer = left_answer.rstrip() + "\n\n" + right_answer.lstrip()
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                usage[key] = int(usage.get(key) or 0) + \
                    int((left_raw.get("usage") or {}).get(key) or 0) + \
                    int((right_raw.get("usage") or {}).get(key) or 0)
            finish = "split"
        return answer, usage, finish


def translate_one(src_path, out_dir, translator, refresh=False):
    slug = src_path.name[:-len(".zh.json")]
    dst_path = out_dir / (slug + ".en.json")
    src = json.load(open(src_path, encoding="utf-8"))
    answer = src.get("answer") or ""
    digest = sha256(answer)
    if not refresh and dst_path.exists():
        try:
            old = json.load(open(dst_path, encoding="utf-8"))
            if (old.get("translation") or {}).get("source_sha256") == digest:
                return slug, "cached", None
        except Exception:
            pass
    translated, usage, finish = translator.translate(answer)
    out = dict(src)
    out["lang"] = "en"
    out["answer"] = translated
    out["translated_from"] = "zh"
    out["translation"] = {
        "engine": "deepseek",
        "model": translator.model,
        "source_lang": "zh",
        "target_lang": "en",
        "source_sha256": digest,
        "translated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "usage": usage,
        "finish_reason": finish,
        "qa": qa_counts(answer, translated),
    }
    atomic_json(dst_path, out)
    return slug, "translated", out["translation"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(SUMMARIES))
    parser.add_argument("--output", default="")
    parser.add_argument("--env-file", default="")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--only", default="")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    if not args.only and not args.all:
        parser.error("use --all or --only")
    env = load_env(args.env_file or None)
    translator = Translator(env)
    in_dir = Path(args.input)
    out_dir = Path(args.output) if args.output else in_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.only:
        paths = [in_dir / (slug.strip() + ".zh.json")
                 for slug in args.only.split(",") if slug.strip()]
    else:
        paths = sorted(in_dir.glob("*.zh.json"))
    if args.limit:
        paths = paths[:args.limit]
    log("start files=%d workers=%d model=%s" % (len(paths), args.workers, translator.model))

    counts = {"translated": 0, "cached": 0, "failed": 0}
    failures = []
    warnings = []
    tokens = {"prompt_tokens": 0, "completion_tokens": 0}
    started = time.time()

    def work(path):
        try:
            return translate_one(path, out_dir, translator, refresh=args.refresh)
        except Exception as exc:
            return path.name, "failed", "%s: %s" % (type(exc).__name__, exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(work, path): path for path in paths}
        for index, future in enumerate(concurrent.futures.as_completed(futures), 1):
            slug, status, detail = future.result()
            counts[status] = counts.get(status, 0) + 1
            if status == "failed":
                failures.append((slug, detail))
            elif status == "translated" and isinstance(detail, dict):
                for key in tokens:
                    tokens[key] += int((detail.get("usage") or {}).get(key) or 0)
                qa = detail.get("qa") or {}
                if not all(qa.get(key) for key in
                           ("headings_match", "citations_match", "evidence_match")):
                    warnings.append(slug)
            if index % 25 == 0 or index == len(paths):
                elapsed = time.time() - started
                rate = index / elapsed * 60 if elapsed else 0
                log("%d/%d translated=%d cached=%d failed=%d warnings=%d %.1f/min tokens=%s"
                    % (index, len(paths), counts["translated"], counts["cached"],
                       counts["failed"], len(warnings), rate, tokens))

    log("done counts=%s tokens=%s failures=%d warnings=%d"
        % (counts, tokens, len(failures), len(warnings)))
    for slug, detail in failures[:50]:
        log("FAIL %s %s" % (slug, detail))
    if warnings:
        log("WARN count-mismatch: " + ", ".join(warnings[:50]))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
