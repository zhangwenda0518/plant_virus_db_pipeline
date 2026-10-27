# -*- coding: utf-8 -*-
"""把「本地 PDF 里已有、但还没入图库」的症状图并入 unified_gallery.json。

输入：`21.symptom_harvest/batch/pdf_gap_candidates.json`
      （由 manifest.jsonl 的 is_symptom + virus_guess → Species_NCBI→Species_ICTV
       映射后，只保留当前 has_photo=0 的物种；每病毒最多 3 张）

与 `21.symptom_harvest/ingest_photos.py` 的区别：那边按旧的 `batch/all_uncovered.json`
（未覆盖病毒清单）筛、且按 common name 比对；这边按当前覆盖审计的 has_photo 判定。

用法：python _probe/ingest_pdf_gaps.py [--apply]
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import shutil
import sys

ROOT = pathlib.Path(".").resolve()
sys.path.insert(0, str(ROOT / "21.symptom_harvest"))
import make_db_patch as mdp  # noqa: E402

CAND = ROOT / "21.symptom_harvest/batch/pdf_gap_candidates.json"
GAL = ROOT / "docs/data/unified_gallery.json"
DEST = ROOT / "docs/data/pdf_symptom"
MAX_PER_VIRUS = 3


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    cand = json.loads(CAND.read_text(encoding="utf-8"))
    gal = json.loads(GAL.read_text(encoding="utf-8"))
    have_sha = {str(g.get("photo_id") or "").rsplit("_", 1)[-1].split(".")[0] for g in gal}

    rows, skipped = [], collections.Counter()
    for ictv, imgs in sorted(cand.items(), key=lambda kv: -len(kv[1])):
        n = 0
        for r in sorted(imgs, key=lambda x: -(int(x.get("w") or 0) * int(x.get("h") or 0))):
            if n >= MAX_PER_VIRUS:
                break
            src = pathlib.Path(r["image_path"])
            if not src.exists():
                skipped["missing_file"] += 1
                continue
            sha = str(r.get("sha1") or "")[:8]
            if sha in have_sha:
                skipped["dup"] += 1
                continue
            name = "%s_p%s_%s.jpg" % (str(r["pdf"]).rsplit(".", 1)[0][:40].replace(".pdf_p", "_p"),
                                      r.get("page") or 0, sha)
            cap = " ".join(str(r.get("caption") or "").split())[:400]
            syms = mdp.tags(cap, mdp.SYM)
            parts = mdp.tags(cap, mdp.PART)
            rows.append({
                "code": "PDFSYM", "virus": ictv, "virus_latin": ictv, "virus_ictv": ictv,
                "photo_id": name,
                "thumb": "/photos/data/pdf_symptom/" + name,
                "full": "/photos/data/pdf_symptom/" + name,
                "caption": cap, "photographer": "",
                "hosts": [], "hosts_latin": [], "hosts_cn": [],
                "symptoms": [s[0] for s in syms], "parts": [p[0] for p in parts],
                "page": r.get("page"), "source": "pdf_sym",
                "symptoms_std": [s[1] for s in syms], "parts_std": [p[1] for p in parts],
                "evidence": {"pdf": r["pdf"], "page": r.get("page"), "caption_verbatim": True},
            })
            have_sha.add(sha)
            n += 1
            if a.apply:
                DEST.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, DEST / name)

    print("并入 %d 张 / %d 病毒；跳过 %s" % (len(rows), len({r["virus"] for r in rows}), dict(skipped)))
    if a.apply and rows:
        bak = GAL.with_suffix(".json.bak_before_pdfgaps")
        if not bak.exists():
            shutil.copy2(GAL, bak)
        gal.extend(rows)
        GAL.write_text(json.dumps(gal, ensure_ascii=False), encoding="utf-8")
        print("图库 %d → %d" % (len(gal) - len(rows), len(gal)))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
