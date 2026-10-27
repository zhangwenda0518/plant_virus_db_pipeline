# -*- coding: utf-8 -*-
"""通道四：用 Europe PMC + Unpaywall 找到"仍无照片"病毒的开放获取论文 PDF，
下载后用现成的 `21.symptom_harvest/extract_pdf.py` 抽图抽图注。

思路：图注是判据而不是论文标题——一篇文章的某张图只要图注点名了目标病毒、
且图注里有症状词，就可以归到该病毒名下（与已入库的 pdf_sym 口径一致）。

用法：
  python _probe/harvest_oa_pdfs.py --limit 400 --workers 6          # 先下载 PDF
  python _probe/harvest_oa_pdfs.py --limit 400 --workers 6 --extract # 再抽图（可分开跑）
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "21.symptom_harvest"))

GAP = ROOT / "21.symptom_harvest/batch/photo_gap_full.json"
OUT = ROOT / "21.symptom_harvest/out/oa_gap"
PDF = OUT / "pdf"
MANI = OUT / "oa_gap_manifest.jsonl"
DOWNLOADED = OUT / "downloaded.jsonl"
ACM = OUT / "acronyms.jsonl"
EMAIL = "plantvirusdb@example.org"   # Unpaywall 只要求一个可识别邮箱
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
UNPAY = "https://api.unpaywall.org/v2/%s"


def sess() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def keys(name: str) -> list[str]:
    n = re.sub(r"\s+", " ", (name or "").strip().lower())
    out = [n] if n else []
    base = re.sub(r"\s+(virus|viroid|satellite)$", "", n).strip()
    if base and base != n:
        out.append(base)
    return [k for k in out if len(k) >= 5]


def epmc_oa(s: requests.Session, name: str, want: int = 3, aliases=None) -> list[dict]:
    forms = [f for f in (aliases or [name]) if f][:2]
    q = "(" + " OR ".join('"%s"' % f for f in forms) + ") AND OPEN_ACCESS:Y"
    try:
        r = s.get(EPMC, params={"query": q, "format": "json", "pageSize": want,
                                "resultType": "core"}, timeout=30)
        d = r.json()
    except Exception:
        return []
    hits = []
    for it in (d.get("resultList") or {}).get("result", []) or []:
        doi = (it.get("doi") or "").strip()
        if not doi:
            continue
        # 只收"正文里真在讲这个病毒"的文章：标题或摘要里出现名字
        blob = ((it.get("title") or "") + " " + (it.get("abstractText") or "")).lower()
        probe = list(keys(name))
        for f in forms:
            probe += keys(f)
        if not any(k in blob for k in probe):
            continue
        hits.append({"doi": doi, "pmcid": it.get("pmcid") or "",
                     "title": (it.get("title") or "")[:180],
                     "abstract": (it.get("abstractText") or "")[:4000]})
    return hits


def mine_acro(name: str, hits: list[dict]) -> list[str]:
    """从标题/摘要里挖 "<病毒全名> (ABC)" 形式的缩写。

    图注里几乎只用缩写（WDV、BYDV…），没有缩写就归不了属。
    """
    out = []
    base = re.sub(r"\s+(virus|viroid|satellite)$", "", name.strip(), flags=re.I)
    for h in hits:
        blob = (h.get("title") or "") + " " + (h.get("abstract") or "")
        for m in re.finditer(r"([A-Za-z][A-Za-z\- ]{3,60}?)\s*\(([A-Z][A-Za-z0-9\-]{1,9})\)", blob):
            full, acr = m.group(1).strip(), m.group(2)
            if base.lower() in full.lower() and acr.lower() not in out:
                out.append(acr)
    return out[:3]


def unpaywall_pdf(s: requests.Session, doi: str) -> str:
    try:
        r = s.get(UNPAY % doi, params={"email": EMAIL}, timeout=30)
        if r.status_code != 200:
            return ""
        d = r.json()
    except Exception:
        return ""
    best = d.get("best_oa_location") or {}
    url = (best.get("url_for_pdf") or "").strip()
    if url:
        return url
    for loc in d.get("oa_locations") or []:
        u = (loc.get("url_for_pdf") or "").strip()
        if u:
            return u
    return ""


def fetch_pdf(s: requests.Session, url: str, dest: pathlib.Path) -> tuple[bool, str]:
    try:
        r = s.get(url, timeout=90, allow_redirects=True)
    except Exception as e:  # noqa: BLE001
        return False, type(e).__name__
    ct = (r.headers.get("content-type") or "").lower()
    if r.status_code >= 400:
        return False, "http%d" % r.status_code
    if "pdf" not in ct and not r.content[:5].startswith(b"%PDF"):
        return False, "not_pdf(%s)" % ct[:24]
    if len(r.content) < 60_000:
        return False, "too_small"
    if len(r.content) > 60_000_000:
        return False, "too_big"
    dest.write_bytes(r.content)
    return True, "%d" % len(r.content)


def load_gap(limit: int) -> list[dict]:
    rows = json.loads(GAP.read_text(encoding="utf-8"))
    # 有论文的先做（n_papers 来自文献追踪），再按参考记录数；规范双名优先
    def score(r):
        bino = 1 if re.match(r"^[A-Z][a-z]+ [a-z]{3,}$", r["virus"]) else 0
        return (-(1 if r["n_papers"] > 0 else 0), -r["n_papers"], -r["ref_records"], -bino)
    rows.sort(key=score)
    return rows[:limit]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=400)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--per-virus", type=int, default=2)
    ap.add_argument("--extract", action="store_true")
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()

    PDF.mkdir(parents=True, exist_ok=True)
    todo = load_gap(a.limit)

    if not a.extract:
        done = set()
        if a.resume and DOWNLOADED.exists():
            for line in DOWNLOADED.open(encoding="utf-8"):
                try:
                    done.add(json.loads(line)["virus"])
                except Exception:
                    pass
        print("targets", len(todo), "already", len(done), flush=True)

        def job(rec):
            v = rec["virus"]
            s = sess()
            got = []
            hits = epmc_oa(s, v, want=max(3, a.per_virus * 2), aliases=rec.get("aliases"))
            acros = mine_acro(v, hits)
            if acros:
                with ACM.open("a", encoding="utf-8") as af:
                    af.write(json.dumps({"virus": v, "acronyms": acros}, ensure_ascii=False) + "\n")
            for h in hits:
                if len(got) >= a.per_virus:
                    break
                url = unpaywall_pdf(s, h["doi"])
                if not url:
                    continue
                fn = re.sub(r"[^a-z0-9]+", "_", v.lower())[:40] + "_" + \
                    re.sub(r"[^a-z0-9]+", "_", h["doi"].lower())[-20:] + ".pdf"
                dest = PDF / fn
                if dest.exists() and dest.stat().st_size > 60_000:
                    got.append({"virus": v, "doi": h["doi"], "pdf": str(dest.relative_to(ROOT)),
                                "bytes": dest.stat().st_size, "cached": True})
                    continue
                ok, info = fetch_pdf(s, url, dest)
                if ok:
                    got.append({"virus": v, "doi": h["doi"], "pdf": str(dest.relative_to(ROOT)),
                                "bytes": int(info), "src": url[:120]})
            return v, got

        with DOWNLOADED.open("a", encoding="utf-8") as f, \
                ThreadPoolExecutor(max_workers=a.workers) as ex:
            futs = {ex.submit(job, r): r for r in todo if r["virus"] not in done}
            for k, fu in enumerate(as_completed(futs), 1):
                v, got = fu.result()
                for g in got:
                    f.write(json.dumps(g, ensure_ascii=False) + "\n")
                f.flush()
                if k % 20 == 0:
                    print("[%d/%d] %s -> %d pdf" % (k, len(futs), v[:34], len(got)), flush=True)
        n = sum(1 for _ in DOWNLOADED.open(encoding="utf-8"))
        print("downloaded rows", n)
        return 0

    # 抽图阶段
    import extract_pdf as E  # noqa: N812  复用既有抽图器

    names = {}
    cw = ROOT / "docs/data/species_crosswalk.tsv"
    with cw.open(encoding="utf-8", newline="") as f:
        import csv
        for r in csv.DictReader(f, delimiter="\t"):
            ictv = (r.get("Species_ICTV") or "").strip()
            ncbi = (r.get("Species_NCBI") or "").strip()
            if ictv:
                names[ictv.lower()] = ictv
            if ncbi:
                names[ncbi.lower()] = ictv or ncbi

    pdfs = sorted(PDF.glob("*.pdf"))
    print("pdfs", len(pdfs), flush=True)
    seen = set()
    if a.resume and MANI.exists():
        for line in MANI.open(encoding="utf-8"):
            try:
                seen.add(json.loads(line)["pdf"])
            except Exception:
                pass
    imgdir = OUT / "img"
    imgdir.mkdir(parents=True, exist_ok=True)
    with MANI.open("a", encoding="utf-8") as f:
        for i, p in enumerate(pdfs, 1):
            rel = str(p.relative_to(ROOT))
            if rel in seen:
                continue
            rows = E.extract_pdf(p, imgdir, names, max_images=30)
            for r in rows:
                r["pdf"] = rel
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            if i % 20 == 0:
                print("[%d/%d] %s rows=%d" % (i, len(pdfs), p.name[:40], len(rows)), flush=True)
    print("manifest", MANI)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
