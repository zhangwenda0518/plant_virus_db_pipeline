# -*- coding: utf-8 -*-
"""Aggregate tools/i18n_vocab*.py into data/site/i18n_vocab.json.

Each module exposes ``VOCAB = [(en, zh), ...]``.  Identity pairs (en == zh)
are dropped so they cannot block dynamic pattern rules.

Usage:
    python tools/build_i18n_vocab.py
    python tools/build_i18n_vocab.py --gzip
"""
from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
TOOLS = ROOT / "src/web/tools"
OUT = ROOT / "data" / "site" / "i18n_vocab.json"


def load_pairs() -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for path in sorted(TOOLS.glob("i18n_vocab*.py")):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        if spec is None or spec.loader is None:
            continue
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        vocab = getattr(mod, "VOCAB", None)
        if vocab:
            pairs.extend(vocab)
    return pairs


def build() -> tuple[int, int]:
    zh2en: dict[str, str] = {}
    en2zh: dict[str, str] = {}
    for en, zh in load_pairs():
        en = " ".join(str(en).split())
        zh = " ".join(str(zh).split())
        if not en or not zh or en == zh:
            continue
        zh2en.setdefault(zh, en)
        en2zh.setdefault(en, zh)
    payload = {
        "generated": date.today().isoformat(),
        "zh2en": zh2en,
        "en2zh": en2zh,
        "pages": json.loads((TOOLS / "i18n_page_labels.json").read_text(encoding="utf-8")),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(zh2en), len(en2zh)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gzip", action="store_true", help="also write i18n_vocab.json.gz (nginx gzip_static)")
    args = ap.parse_args()
    zh, en = build()
    print("wrote %s  (%d zh->en, %d en->zh)" % (OUT, zh, en))
    if args.gzip:
        gz = OUT.with_suffix(OUT.suffix + ".gz")
        with open(OUT, "rb") as src, gzip.open(gz, "wb", compresslevel=9) as dst:
            dst.write(src.read())
        print("wrote %s" % gz)


if __name__ == "__main__":
    main()
