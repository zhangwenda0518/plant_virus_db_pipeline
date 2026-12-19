#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/build_gap_queue.py

把“缺口”变成可执行的补充队列，但不改主库。

输入（全部是仓库内已有产物）：
  <audit>/coverage_matrix.tsv                 审计矩阵（默认 src/tools/coverage_audit/out）
  ../../src/knowledge/symptom_harvest/out/sym_merged/symptom_table_patch.json
  ../../src/knowledge/symptom_harvest/batch/photo_urls.json
  ../../src/tools/plant_insect/virus_vector_merged.json
  ../../src/knowledge/rag/databases/dpv_md/*.md

输出（<out>/gap_fill/）：
  symptom_candidates.tsv   已有症状句/标签、但审计仍记为缺口的物种
  photo_candidates.tsv     已检索到候选图片页、但尚无照片的物种
  vector_candidates.tsv    介体库里有真实介体关系、但审计未计入的物种
  dpv_candidates.tsv       DPV 正文可补 host/vector/symptom/geo 的物种
  high_value_queue.tsv     n_full>=50 且缺 >=3 维的优先物种（附候选数）
  summary.json             各队列计数与口径说明

用法：
  python src/tools/coverage_audit/supplement/build_gap_queue.py
  python src/tools/coverage_audit/supplement/build_gap_queue.py --audit src/tools/coverage_audit/out/audit_20261118
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
DATA = ROOT / "data" / "site"
DEFAULT_AUDIT = ROOT / "src/tools/coverage_audit" / "out"
SYMPTOM_PATCH = ROOT / "src/knowledge/symptom_harvest" / "out" / "sym_merged" / "symptom_table_patch.json"
SYMPTOM_SUPPLEMENT = ROOT / "data" / "site" / "symptom_supplement.json"
PHOTO_POOL = ROOT / "src/knowledge/symptom_harvest" / "batch" / "photo_urls.json"
VECTOR_JSON = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
DPV_DIR = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"

AUTHORITY = (
    "eppo.int", "apsnet.org", "apsjournals", "sciencedirect", "pmc.ncbi",
    "pubmed.ncbi", "europepmc", "springer", "wiley", "frontiersin", "mdpi",
    "fao.org", "inra", "embrapa", "agriculture", "gov", "edu", "ac.uk",
)
PAREN_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def read_tsv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def write_tsv(path: Path, cols: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=cols, delimiter="\t",
                            extrasaction="ignore", lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows)


def norm(s: str) -> str:
    s = (s or "").strip()
    s = PAREN_RE.sub(" ", s)
    s = s.replace("’", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip().lower()


def split_names(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"[;；,，、/|]", s or "") if x.strip()]


def build_alias() -> tuple[set[str], dict[str, str], dict[str, str]]:
    """species set, alias -> species, taxid -> species"""
    rows = read_tsv(DATA / "species_crosswalk.tsv")
    species: set[str] = set()
    alias: dict[str, str] = {}
    taxid: dict[str, str] = {}
    for r in rows:
        sp = (r.get("ictv_name") or "").strip()
        if not sp:
            continue
        species.add(sp)
        alias.setdefault(norm(sp), sp)
        for n in split_names(r.get("ncbi_names") or ""):
            alias.setdefault(norm(n), sp)
        for t in split_names(r.get("taxids") or ""):
            taxid.setdefault(t, sp)
    for r in read_tsv(DATA / "name_mapping.tsv"):
        ictv = (r.get("ICTV_Name") or "").strip()
        if ictv not in species:
            continue
        for k in ("Lookup_Key", "Common_Name", "Abbreviation"):
            if (r.get(k) or "").strip():
                alias.setdefault(norm(r.get(k)), ictv)
    return species, alias, taxid


def load_matrix(audit: Path) -> list[dict]:
    rows = read_tsv(audit / "coverage_matrix.tsv")
    for r in rows:
        for k in ("n_full", "n_complete", "missing_dims", "priority_score", "ref_records"):
            try:
                r[k] = int(float(r.get(k) or 0))
            except ValueError:
                r[k] = 0
        for k in ("gap_vector", "gap_vector_taxon", "gap_photo", "gap_dpv", "gap_host",
                  "gap_geo", "gap_structure", "gap_structure_applicable", "gap_primer",
                  "gap_literature", "gap_meta"):
            r[k] = str(r.get(k) or "0") == "1"
        r["has_symptom"] = str(r.get("has_symptom") or "0") == "1"
        r["has_photo"] = str(r.get("has_photo") or "0") == "1"
    return rows


def top_evidence(ev: list) -> dict:
    for e in ev or []:
        if isinstance(e, dict) and (e.get("url") or e.get("sentence")):
            return e
    return {}


def symptom_rows(matrix: dict[str, dict], species: set[str]) -> list[dict]:
    # 优先使用 A2 的质检后 supplement；没有时回退到原始 harvest patch。
    if SYMPTOM_SUPPLEMENT.exists():
        data = json.loads(SYMPTOM_SUPPLEMENT.read_text(encoding="utf-8"))
        rows = data if isinstance(data, list) else data.get("records") or []
        out = []
        for r in rows:
            sp = (r.get("ictv") or "").strip()
            m = matrix.get(sp)
            if not sp or not m or not m["gap_dims"]["symptom"]:
                continue
            conf = (r.get("confidence") or "").strip().lower()
            if conf not in ("high", "medium"):
                continue
            if r.get("evidence_ok") is False or r.get("evidence_status") == "needs_review":
                continue
            out.append({
                "species": sp,
                "family": m.get("family") or r.get("family") or "",
                "confidence": conf,
                "n_sentences": r.get("n_sentences") or 0,
                "symptoms_std": (r.get("symptoms_std") or "").strip(),
                "parts_std": (r.get("parts_std") or "").strip(),
                "source_url": (r.get("source_url") or "").strip(),
                "source_site": (r.get("source_site") or "").strip(),
                "quote": re.sub(r"\s+", " ", (r.get("quote") or "")).strip()[:400],
                "ref_records": m.get("ref_records", 0),
            })
        out.sort(key=lambda x: (x["confidence"] != "high", -x["ref_records"], x["species"]))
        return out
    if not SYMPTOM_PATCH.exists():
        return []
    patch = json.loads(SYMPTOM_PATCH.read_text(encoding="utf-8"))
    out = []
    for r in patch:
        sp = (r.get("ictv") or "").strip()
        if sp not in species:
            # 补一层常见名回退
            sp = ""
        if not sp:
            continue
        m = matrix.get(sp)
        if not m or not m["gap_dims"]["symptom"]:
            continue
        if not (r.get("symptoms") or "").strip():
            continue
        conf = (r.get("confidence") or "").strip().lower()
        if conf not in ("high", "medium"):
            continue
        ev = top_evidence(r.get("evidence") or [])
        out.append({
            "species": sp,
            "family": m.get("family") or "",
            "confidence": conf,
            "n_sentences": r.get("n_sentences") or len(r.get("evidence") or []),
            "symptoms_std": (r.get("symptoms_std") or "").strip(),
            "parts_std": (r.get("parts_std") or "").strip(),
            "source_url": (ev.get("url") or "").strip(),
            "source_site": (ev.get("site") or "").strip(),
            "quote": re.sub(r"\s+", " ", (ev.get("sentence") or "")).strip()[:400],
            "ref_records": m.get("ref_records", 0),
        })
    out.sort(key=lambda x: (x["confidence"] != "high", -x["ref_records"], x["species"]))
    return out


def photo_rows(matrix: dict[str, dict], species: set[str]) -> list[dict]:
    if not PHOTO_POOL.exists():
        return []
    pool = json.loads(PHOTO_POOL.read_text(encoding="utf-8"))
    out = []
    for r in pool:
        sp = (r.get("ictv") or "").strip()
        if sp not in species:
            continue
        m = matrix.get(sp)
        if not m or not m["gap_dims"]["photo"] or m["has_photo"]:
            continue
        urls = r.get("urls") or []
        if not urls:
            continue
        best = max(urls, key=lambda u: (u.get("score") or 0))
        auth = sum(1 for u in urls if any(a in (u.get("url") or "") for a in AUTHORITY))
        out.append({
            "species": sp,
            "family": m.get("family") or "",
            "ref_records": m.get("ref_records", 0),
            "n_full": m.get("n_full", 0),
            "n_urls": len(urls),
            "n_authority_urls": auth,
            "best_score": best.get("score") or 0,
            "top_url": best.get("url") or "",
            "top_host": best.get("host") or "",
        })
    out.sort(key=lambda x: (-x["n_authority_urls"], -x["best_score"],
                            -x["ref_records"], x["species"]))
    return out


VIROID_FAMILIES = {"Pospiviroidae", "Avsunviroidae"}
SATELLITE_FAMILIES = {"Tolecusatellitidae", "Alphasatellitidae"}
# 真菌/植物/原生生物相关、通常没有节肢动物介体的科（只作为复核提示，不自动判 N/A）
NON_ARTHROPOD_FAMILIES = {
    "Endornaviridae", "Partitiviridae", "Amalgaviridae", "Botourmiaviridae",
    "Orthototiviridae", "Mitoviridae", "Narnaviridae", "Hypoviridae",
}


def vector_status(alias: dict[str, str], taxid: dict[str, str]) -> dict[str, dict]:
    """把介体合并库压成 species -> 真实介体状态。

    审计当前把“出现在 virus_vector_merged.json”当成 has_vector，但该文件里
    有大量只有 LIT 宿主边、没有 vector 的条目。这里区分：
      vector_taxon  -- 至少一个真实介体/传播关系
      placeholder   -- 条目存在但 vectors/relationships 都为空
      absent        -- 不在合并库
    """
    if not VECTOR_JSON.exists():
        return {}
    doc = json.loads(VECTOR_JSON.read_text(encoding="utf-8"))
    status: dict[str, dict] = {}
    for v in doc.get("viruses", []):
        sp = ""
        for cand in [v.get("ictv_name", ""), v.get("canonical_name", "")] + (v.get("matched_names") or []):
            sp = alias.get(norm(cand), "")
            if sp:
                break
        if not sp and v.get("taxid"):
            sp = taxid.get(str(v.get("taxid")), "")
        if not sp:
            continue
        vectors = [x for x in (v.get("vectors") or []) if x]
        rels = v.get("relationships") or []
        ev = ""
        url = ""
        for e in (v.get("lit") or {}).get("edges") or []:
            if e.get("relation") in ("transmitted_by", "vector"):
                ev = e.get("evidence") or ""
                if e.get("doi"):
                    url = "https://doi.org/" + str(e["doi"]).lstrip("doi:")
                elif e.get("pmid"):
                    url = "https://pubmed.ncbi.nlm.nih.gov/%s/" % e["pmid"]
                break
        if not ev and rels:
            r0 = rels[0]
            ev = "%s <- %s (%s)" % (
                r0.get("host") or sp, r0.get("vector") or "",
                r0.get("transmission_category") or "")
            if r0.get("doi_insect"):
                url = "https://doi.org/" + str(r0["doi_insect"])
        rec = {
            "status": "vector_taxon" if (vectors or rels) else "placeholder",
            "vector_taxa": "; ".join(dict.fromkeys(
                [str(r.get("vector") or "") for r in rels if r.get("vector")] + vectors))[:300],
            "vector_sources": ";".join(sorted(set(v.get("sources") or []))),
            "n_relations": len(rels),
            "evidence": re.sub(r"\s+", " ", ev)[:400],
            "source_url": url,
        }
        old = status.get(sp)
        # 同一物种多条记录时，真实介体优先
        if not old or (old["status"] != "vector_taxon" and rec["status"] == "vector_taxon"):
            status[sp] = rec
    return status


def vector_rows(matrix: dict[str, dict], species: set[str],
                vstatus: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """返回 (审计漏计的真实介体, 审计把空占位当有介体的待复核队列)。"""
    missed, backlog = [], []
    for sp, m in matrix.items():
        if str(m.get("plant_scope")) != "1":
            continue
        st = vstatus.get(sp)
        if st and st["status"] == "vector_taxon":
            if m["gap_dims"].get("vector_taxon", m["gap_dims"]["vector"]):
                missed.append({
                    "species": sp, "family": m.get("family") or "",
                    "n_full": m.get("n_full", 0), "vector_taxa": st["vector_taxa"],
                    "vector_sources": st["vector_sources"],
                    "n_relations": st["n_relations"], "evidence": st["evidence"],
                    "source_url": st["source_url"],
                })
        elif st and st["status"] == "placeholder":
            fam = m.get("family") or ""
            if fam in VIROID_FAMILIES:
                action = "not_applicable_viroid"
            elif fam in SATELLITE_FAMILIES:
                action = "not_applicable_satellite_helper_dependent"
            elif fam in NON_ARTHROPOD_FAMILIES:
                action = "review_transmission_fungus_or_plant"
            else:
                action = "search_eppo_wur_literature"
            backlog.append({
                "species": sp, "family": fam, "n_full": m.get("n_full", 0),
                "audit_has_vector": "1", "actual_vector_taxa": "",
                "vector_sources": st["vector_sources"], "n_relations": st["n_relations"],
                "next_action": action,
            })
    missed.sort(key=lambda x: (-x["n_relations"], -x["n_full"], x["species"]))
    backlog.sort(key=lambda x: (x["next_action"], -x["n_full"], x["species"]))
    return missed, backlog


DPV_SECTIONS = {
    "vector": r"Transmission by Vectors",
    "host": r"Host Range",
    "symptom": r"Main Diseases",
    "geo": r"Geographical Distribution",
}


def _section(text: str, title: str) -> str:
    mo = re.search(r"#{2,4}\s*" + title + r".*?(?=\n#{2,4}\s|\Z)", text, re.S | re.I)
    if not mo:
        return ""
    body = re.sub(r"^#{2,4}.*?\n", "", mo.group(0), count=1)
    body = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", body)
    body = re.sub(r"[*_`>#]", "", body)
    return re.sub(r"\s+", " ", body).strip()


def dpv_rows(matrix: dict[str, dict], species: set[str], alias: dict[str, str]) -> list[dict]:
    if not DPV_DIR.is_dir():
        return []
    out = []
    for path in sorted(DPV_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        head = text[:12000]
        m = re.search(r"Species:\s*([^|\n]+)", head)
        name = m.group(1).strip() if m else path.stem.replace("_", " ")
        sp = alias.get(norm(name), "")
        if not sp:
            ac = re.search(r"Acronym:\s*([^\n|]+)", head)
            if ac:
                sp = alias.get(norm(ac.group(1)), "")
        if not sp:
            continue
        row = matrix.get(sp)
        if not row:
            continue
        for dim, title in DPV_SECTIONS.items():
            gap_key = {"vector": "vector", "host": "host",
                       "symptom": "symptom", "geo": "geo"}[dim]
            has_gap = (not row["has_symptom"]) if dim == "symptom" else row["gap_dims"].get(gap_key, False)
            if not has_gap:
                continue
            body = _section(text, title)
            if not body:
                continue
            out.append({
                "species": sp,
                "family": row.get("family") or "",
                "dimension": dim,
                "dpv_file": path.name,
                "section_excerpt": body[:600],
            })
    out.sort(key=lambda x: (x["dimension"], x["species"]))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", default=str(DEFAULT_AUDIT))
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    audit = Path(args.audit).resolve()
    outdir = Path(args.out).resolve() if args.out else audit / "gap_fill"
    outdir.mkdir(parents=True, exist_ok=True)

    species, alias, taxid = build_alias()
    rows = load_matrix(audit)
    matrix: dict[str, dict] = {}
    for r in rows:
        sp = r.get("ictv_name") or ""
        if not sp:
            continue
        r["gap_dims"] = {
            "vector": r["gap_vector"], "vector_taxon": r.get("gap_vector_taxon", r["gap_vector"]),
            "photo": r["gap_photo"], "dpv": r["gap_dpv"],
            "host": r["gap_host"], "geo": r["gap_geo"], "structure": r["gap_structure"],
            "structure_applicable": r.get("gap_structure_applicable", r["gap_structure"]),
            "primer": r["gap_primer"], "literature": r["gap_literature"],
            "meta": r["gap_meta"], "symptom": not r["has_symptom"],
        }
        matrix[sp] = r

    sym = symptom_rows(matrix, species)
    photo = photo_rows(matrix, species)
    vstatus = vector_status(alias, taxid)
    vec, vec_backlog = vector_rows(matrix, species, vstatus)
    dpv = dpv_rows(matrix, species, alias)

    write_tsv(outdir / "symptom_candidates.tsv",
              ["species", "family", "confidence", "n_sentences", "symptoms_std",
               "parts_std", "source_url", "source_site", "quote", "ref_records"], sym)
    write_tsv(outdir / "photo_candidates.tsv",
              ["species", "family", "ref_records", "n_full", "n_urls",
               "n_authority_urls", "best_score", "top_url", "top_host"], photo)
    write_tsv(outdir / "vector_candidates.tsv",
              ["species", "family", "n_full", "vector_taxa", "vector_sources",
               "n_relations", "evidence", "source_url"], vec)
    write_tsv(outdir / "vector_backlog.tsv",
              ["species", "family", "n_full", "audit_has_vector",
               "actual_vector_taxa", "vector_sources", "n_relations", "next_action"],
              vec_backlog)
    write_tsv(outdir / "dpv_candidates.tsv",
              ["species", "family", "dimension", "dpv_file", "section_excerpt"], dpv)

    # 高价值物种：n_full>=50 且缺 >=3 维（与页面 priority 口径一致）
    sym_by = {r["species"]: r for r in sym}
    photo_by = {r["species"]: r for r in photo}
    vec_by = {r["species"]: r for r in vec}
    vback_by = {r["species"]: r for r in vec_backlog}
    dpv_by = defaultdict(list)
    for r in dpv:
        dpv_by[r["species"]].append(r["dimension"])
    hv = []
    for sp, m in matrix.items():
        if str(m.get("plant_scope")) != "1":
            continue
        if m["n_full"] < 50 or m["missing_dims"] < 3:
            continue
        gaps = []
        for label in ("host", "vector", "primer", "structure", "photo", "dpv",
                      "literature", "geo", "meta"):
            key = label
            if label == "vector" and "vector_taxon" in m["gap_dims"]:
                key = "vector_taxon"
            if label == "structure" and "structure_applicable" in m["gap_dims"]:
                key = "structure_applicable"
            if m["gap_dims"].get(key):
                gaps.append(label)
        if not m["has_symptom"]:
            gaps.append("symptom")
        hv.append({
            "species": sp,
            "family": m.get("family") or "",
            "n_full": m["n_full"],
            "n_complete": m["n_complete"],
            "missing_dims": m["missing_dims"],
            "priority_score": m.get("priority_score", 0),
            "gaps": ";".join(gaps),
            "symptom_candidate": "1" if sp in sym_by else "",
            "symptom_confidence": sym_by.get(sp, {}).get("confidence", ""),
            "photo_candidate": "1" if sp in photo_by else "",
            "photo_authority_urls": photo_by.get(sp, {}).get("n_authority_urls", 0),
            "vector_candidate": "1" if sp in vec_by else "",
            "vector_status": vstatus.get(sp, {}).get("status", "absent"),
            "vector_next_action": vback_by.get(sp, {}).get(
                "next_action", "" if sp in vstatus else "search_eppo_wur_literature"),
            "dpv_candidate_dims": ";".join(dict.fromkeys(dpv_by.get(sp, []))),
        })
    hv.sort(key=lambda x: (-x["priority_score"], x["species"]))
    write_tsv(outdir / "high_value_queue.tsv",
              ["species", "family", "n_full", "n_complete", "missing_dims",
               "priority_score", "gaps", "symptom_candidate", "symptom_confidence",
               "photo_candidate", "photo_authority_urls", "vector_candidate",
               "vector_status", "vector_next_action", "dpv_candidate_dims"], hv)

    summary = {
        "generated_from": str(audit),
        "species_total": len(matrix),
        "plant_scope": sum(1 for m in matrix.values() if str(m.get("plant_scope")) == "1"),
        "queues": {
            "symptom_candidates": len(sym),
            "symptom_high": sum(1 for r in sym if r["confidence"] == "high"),
            "symptom_medium": sum(1 for r in sym if r["confidence"] == "medium"),
            "photo_candidates": len(photo),
            "photo_with_authority_url": sum(1 for r in photo if r["n_authority_urls"] > 0),
            "vector_candidates": len(vec),
            "vector_lit_only": sum(1 for r in vec if r["vector_sources"] == "LIT"),
            "vector_actual_species": sum(1 for v in vstatus.values() if v["status"] == "vector_taxon"),
            "vector_placeholder_species": sum(1 for v in vstatus.values() if v["status"] == "placeholder"),
            "vector_backlog": len(vec_backlog),
            "vector_backlog_by_action": dict(Counter(r["next_action"] for r in vec_backlog)),
            "dpv_candidates": len(dpv),
            "high_value_species": len(hv),
        },
        "by_family_top": Counter(r["family"] or "(none)" for r in hv).most_common(15),
        "notes": [
            "symptom_candidates 只收 high/medium，且要求 symptoms 非空；low 不入队。",
            "photo_candidates 的 URL 是候选页面，不等于已授权/已验证图片；需走 harvest_web_photos.py 的图注+质量闸门。",
            "vector_candidates 只收合并库里有真实 vector/relationship 的条目；vector_backlog 收“审计算有介体、实际 vectors/relationships 为空”的占位物种，按 next_action 分流。",
            "dpv_candidates 仅覆盖 DPV 363 条中能映射到当前物种的 300 余条，不能把 DPV 当全覆盖指标。",
        ],
    }
    (outdir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
