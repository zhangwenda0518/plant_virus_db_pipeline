#!/usr/bin/env python3
"""
build_vector_db.py — Virus-Vector-Host 服务端预合并管线

将两个来源合并为统一的 virus_vector_merged.json，供 /vector/ 服务和
Virus Explorer 的「媒介传播」标签页直接读取：

  1. virus_vector_host.tsv (VH)  — 实验验证的 病毒×媒介×宿主 三元组，
                                    含 TaxID、受控传播方式词汇、DOI、Lineage。主干源。
  2. wur_virus_full.tsv    (WUR) — WUR 文献抓取的病毒级补充，含粗媒介标签、
                                    自由文本传播说明、参考文献。补充源（无 TaxID）。
  3. name_mapping.tsv            — ICTV/NCBI 别名·缩写映射，仅作匹配桥。

设计要点（吸取抽检教训）：
  * 合并单元 = 病毒，主键 = VH 原始病毒名（= NCBI/Explorer 用名），**不改写**，
    以保证与 Virus Explorer 的 Organism 精确 join。name_mapping 只用于 WUR↔VH 匹配。
  * WUR → VH 自动匹配仅两种（均记 high 置信）：
      ① 归一化名精确相等
      ② 双方经 name_mapping 归一到同一 ICTV 名
    **模糊匹配不自动合并**，只作为人工建议写入 review.tsv，避免把 GPV/RPV 等
    不同病毒错并。
  * VH 三元组按 (vector, host, transmission_mode) 去重。**去重不等于丢弃**：同一三元组
    的后续行往往带着不同的 DOI（同一关系被多篇文献证明），旧实现整行丢弃，审计实测
    因此丢了 297 行 / 75 个病毒的 DOI。现在把它们的 DOI 汇总进 doi_insect_all /
    doi_transmission_all，证据状态汇总进 evidence_statuses，单值字段仍取首条不变。
  * 冲突仅标 family_mismatch（VH.family ≠ WUR.family），且只在高置信匹配上比较；
    冲突明细写入 conflict_details["family_mismatch"]，保留首次 family，不静默覆盖。
  * 同名多条 WUR 记录合并: refs 去重、ref_count 仅在有新增 refs 时叠加。
"""

import csv
import collections
import json
import re
import argparse
from pathlib import Path
from datetime import date
from difflib import SequenceMatcher

csv.field_size_limit(10_000_000)  # WUR refs 单元格极大

FUZZY_THRESHOLD = 0.90  # 仅用于生成人工 review 建议，不自动合并

# 可选补充层（--supplement）：{species_key: {vectors, hosts, modes, evidence}}
SUPPLEMENT: dict = {}

# WUR「Modes of transmission」受控传播途径词表(与 VH 的昆虫传毒机制正交)
ROUTE_VOCAB = [
    "sap transmissible", "not sap transmissible",
    "seed borne", "not seed borne",
    "soil borne", "water borne", "vegetative propagation",
]


def parse_routes(modes_text: str) -> list:
    """WUR Modes of transmission 文本 → 受控传播途径列表。"""
    out = []
    for term in re.split(r"[;,]", modes_text or ""):
        t = term.strip().lower()
        if t in ROUTE_VOCAB and t not in out:
            out.append(t)
    return out


def parse_vector_categories(vector_org: str) -> list:
    """WUR Vector organism 文本 → 粗媒介类别列表(含非昆虫: Nematode/Fungus 等)。"""
    out = []
    for term in re.split(r"[;,]", vector_org or ""):
        t = term.strip()
        if t and t not in out:
            out.append(t)
    return out


# ── 名称归一化与映射 ────────────────────────────────────────────
def norm(s: str) -> str:
    """归一化：小写、折叠空白、去尾部标点。"""
    s = (s or "").strip().lower()
    s = " ".join(s.split())
    return s.strip(".,;")


def load_name_map(path: Path) -> dict:
    """构建 归一化键 → ICTV_Name 的映射（别名/缩写/常用名都指向 ICTV 名）。"""
    canon = {}
    if not path.exists():
        return canon
    with open(path, encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            ictv = (row.get("ICTV_Name", "") or "").strip()
            if not ictv:
                continue
            for col in ("Lookup_Key", "ICTV_Name", "Common_Name", "Abbreviation"):
                k = norm(row.get(col, ""))
                if k and k not in canon:
                    canon[k] = ictv
    return canon


def ictv_of(name: str, canon: dict) -> str:
    """返回该名字经 name_mapping 归一到的 ICTV 名（无命中则空串）。"""
    return canon.get(norm(name), "")


# ── 传播方式简化分类（供 Explorer 画图） ────────────────────────
def transmission_category(mode: str) -> str:
    m = (mode or "").lower()
    if not m or m == "na":
        return "Unknown"
    if "non-persistent" in m or "non persistent" in m or "nonpersistent" in m:
        return "Non-Persistent"
    if "semi-persistent" in m or "semi persistent" in m or "semipersistent" in m:
        return "Semi-Persistent"
    if "propagative" in m and "non-propagative" not in m and "non propagative" not in m:
        return "Persistent-Propagative"
    if "non-propagative" in m or "non propagative" in m:
        return "Persistent Non-Propagative"
    if "circulative" in m or "persistent" in m:
        return "Persistent (circulative)"
    return "Other"


# ── 数据加载 ────────────────────────────────────────────────────
def load_vh(path: Path, canon: dict) -> dict:
    """按 VH 原始病毒名聚合三元组（去重）。返回 病毒名 -> 记录。"""
    viruses = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            name = (row.get("Virus Name", "") or "").strip()
            if not name:
                continue
            v = viruses.setdefault(name, {
                "name": name,
                "ictv_name": ictv_of(name, canon),
                "matched_names": {name},
                "taxid": (row.get("Virus TaxID", "") or "").strip(),
                "family": (row.get("Virus Family", "") or "").strip(),
                "genus": (row.get("Virus Genus", "") or "").strip(),
                "lineage": (row.get("Lineage", "") or "").strip(),
                "relationships": [],
                "_rel_by_key": {},
            })
            vector = (row.get("Vector", "") or "").strip()
            host = (row.get("Virus Host", "") or "").strip()
            mode = (row.get("Virus Transmission Mode", "") or "").strip()
            doi_insect = (row.get("DOI for Validation Virus-Insect Relationships", "") or "").strip()
            doi_trans = (row.get("DOI for Validation Virus Transmission Mode", "") or "").strip()
            status = (row.get("evidence_status", "") or "").strip()
            key = (vector, host, mode)
            prev = v["_rel_by_key"].get(key)
            if prev is not None:
                # 同一 (vector, host, mode) 的第二行起不再丢弃：把这些行携带的 DOI 与
                # 证据状态并入已有关系，否则下游只看到第一条 DOI。
                for field, val in (("doi_insect", doi_insect),
                                   ("doi_transmission", doi_trans)):
                    if val and val not in prev[field + "_all"]:
                        prev[field + "_all"].append(val)
                if status and status not in prev["evidence_statuses"]:
                    prev["evidence_statuses"].append(status)
                continue
            rel = {
                "vector": vector,
                "vector_order": (row.get("Vector Order", "") or "").strip(),
                "vector_family": (row.get("Vector Family", "") or "").strip(),
                "vector_genus": (row.get("Vector Genus", "") or "").strip(),
                "vector_taxid": (row.get("Vector TaxID", "") or "").strip(),
                "host": host,
                "host_taxid": (row.get("Host TaxID", "") or "").strip(),
                "transmission_mode": mode,
                "transmission_category": transmission_category(mode),
                "doi_insect": doi_insect,
                "doi_transmission": doi_trans,
                "doi_insect_all": [doi_insect] if doi_insect else [],
                "doi_transmission_all": [doi_trans] if doi_trans else [],
                "evidence_statuses": [status] if status else [],
            }
            v["_rel_by_key"][key] = rel
            v["relationships"].append(rel)
    return viruses


def parse_refs(refs_blob: str, limit: int = 10) -> list:
    """解析 WUR refs（scrape_wur.py 输出的 JSON 数组），返回结构化参考列表:
    [{title, authors, citation, means, doi}, ...]。兼容旧的纯字符串格式(退化为仅 title)。"""
    blob = (refs_blob or "").strip()
    if not blob:
        return []
    if blob.startswith("["):
        try:
            arr = json.loads(blob)
            out = []
            for r in arr[:limit]:
                if isinstance(r, dict) and r.get("title"):
                    out.append({
                        "title": (r.get("title", "") or "")[:300],
                        "authors": (r.get("authors", "") or "")[:200],
                        "citation": (r.get("citation", "") or "")[:200],
                        "means": (r.get("means", "") or "")[:200],
                        "doi": (r.get("doi", "") or "")[:200],
                    })
            return out
        except (ValueError, TypeError):
            pass
    # 旧格式回退: " || " / " | " 字符串，只保留 title
    out = []
    for chunk in blob.split(" || "):
        chunk = chunk.strip()
        if chunk:
            out.append({"title": chunk.split(" | ", 1)[0].strip()[:300],
                        "authors": "", "citation": "", "means": "", "doi": ""})
        if len(out) >= limit:
            break
    return out


def load_wur(path: Path) -> list:
    """加载 WUR 病毒级补充记录。"""
    rows = []
    if not path.exists():
        return rows
    with open(path, encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            name = (row.get("name", "") or "").strip()
            if not name:
                continue
            try:
                ref_count = int((row.get("ref_count", "") or "0").strip() or 0)
            except ValueError:
                ref_count = 0
            rows.append({
                "name": name,
                "family": (row.get("family", "") or "").strip(),
                "genus": (row.get("genus", "") or "").strip(),
                "vector_label": (row.get("vector_org", "") or "").strip(),
                "transmission_notes": (row.get("transmission", "") or "").strip(),
                "routes": parse_routes(row.get("modes", "")),
                "vector_categories": parse_vector_categories(row.get("vector_org", "")),
                "ref_count": ref_count,
                "refs": parse_refs(row.get("refs", "")),
            })
    return rows


# ── WUR → VH 匹配 ──────────────────────────────────────────────
def build_vh_index(viruses: dict, canon: dict) -> dict:
    """归一化名 / ICTV 名 → VH 病毒主键。用于 WUR 匹配。"""
    idx = {}
    for key, v in viruses.items():
        idx.setdefault(norm(key), key)
        ic = v.get("ictv_name") or ""
        if ic:
            idx.setdefault(norm(ic), key)
    return idx


def match_wur(wur_rows, viruses, vh_index, canon):
    """把 WUR 挂到 VH 病毒（仅精确/mapping 自动合并）。返回 review 建议列表。

    未自动命中的 WUR 记录作为 WUR-only 病毒加入；若模糊相似度达阈值，
    额外写一条人工 review 建议（不自动应用）。
    """
    review = []
    vh_norm_keys = list(vh_index.keys())

    for w in wur_rows:
        nk = norm(w["name"])
        # ① 归一名精确
        target = vh_index.get(nk)
        # ② WUR 名经 mapping 归一到 ICTV 名，再查 VH 索引
        if not target:
            ic = ictv_of(w["name"], canon)
            if ic:
                target = vh_index.get(norm(ic))

        if target:
            _attach_wur(viruses[target], w, "high")
            continue

        # 未自动命中：模糊相似度给出人工建议（不合并）
        best, best_ratio = None, 0.0
        for k in vh_norm_keys:
            r = SequenceMatcher(None, nk, k).ratio()
            if r > best_ratio:
                best, best_ratio = vh_index[k], r
        if best is not None and best_ratio >= FUZZY_THRESHOLD:
            review.append({
                "wur_name": w["name"],
                "suggested_virus": best,
                "ratio": round(best_ratio, 3),
            })

        # 作为 WUR-only 病毒加入（键 = WUR 名；罕见撞名则并入）
        key = w["name"]
        if key in viruses:
            _attach_wur(viruses[key], w, "high")
        else:
            viruses[key] = {
                "name": key,
                "ictv_name": ictv_of(key, canon),
                "matched_names": {key},
                "taxid": "",
                "family": w["family"],
                "genus": w["genus"],
                "lineage": "",
                "relationships": [],
                "_rel_by_key": {},
                "_wur_only": True,
            }
            _attach_wur(viruses[key], w, "high")
            vh_index.setdefault(norm(key), key)
    return review


def _ref_key(r: dict):
    """refs 去重键: doi 优先, 退化用 title (都归一化)。"""
    return (norm(r.get("doi", "")), norm(r.get("title", "")))


def _merge_refs(old_refs: list, new_refs: list) -> list:
    """refs 合并去重 (旧串内部重复也一并压缩), 保持出现顺序。"""
    merged, seen = [], set()
    for r in list(old_refs or []) + list(new_refs or []):
        key = _ref_key(r)
        if key in seen:
            continue
        seen.add(key)
        merged.append(r)
    return merged


def _attach_wur(v: dict, w: dict, confidence: str):
    """挂 WUR 补充信息。同名多条 WUR 记录时【合并】而非覆盖:
      * refs 去重合并; ref_count 仅在确有新增 refs 时叠加 (整行重复不重复计数);
      * vector_label / transmission_notes 保留首次非空值;
      * family 保留首次值 (VH 优先; WUR-only 取首条 WUR), 冲突写入
        conflict_details["family_mismatch"] 明细列表, 不静默覆盖。
    """
    v["matched_names"].add(w["name"])
    existing = v.get("wur")
    if existing is None:
        v["wur"] = {
            "vector_label": w["vector_label"],
            "transmission_notes": w["transmission_notes"],
            "ref_count": w["ref_count"],
            "refs": list(w.get("refs") or []),
            "match_confidence": confidence,
            "merged_wur_names": [w["name"]],
        }
    else:
        # 真正新增的 refs 键数 (以旧键集合为准; 压缩旧内部重复不算新增)
        old_keys = {_ref_key(r) for r in (existing.get("refs") or [])}
        existing["refs"] = _merge_refs(existing.get("refs"), w.get("refs"))
        added = len({_ref_key(r) for r in existing["refs"]} - old_keys)
        existing["ref_count"] = (existing.get("ref_count", 0) + w["ref_count"]) if added > 0 \
            else max(existing.get("ref_count", 0), w["ref_count"])
        if not existing.get("vector_label") and w["vector_label"]:
            existing["vector_label"] = w["vector_label"]
        if not existing.get("transmission_notes") and w["transmission_notes"]:
            existing["transmission_notes"] = w["transmission_notes"]
        names = existing.setdefault("merged_wur_names", [w["name"]])
        if w["name"] not in names:
            names.append(w["name"])
        if existing.get("match_confidence") != confidence:
            existing["match_confidence"] = "mixed"  # 前端非 low 一律按 high 徽章渲染
    # WUR 独有的两个正交维度: 传播途径 + 粗媒介类别 (同名多条时并集)
    v["transmission_routes"] = sorted(set(v.get("transmission_routes", [])) | set(w.get("routes", [])))
    v["vector_categories"] = sorted(set(v.get("vector_categories", [])) | set(w.get("vector_categories", [])))
    if v.get("family") and w["family"] and norm(v["family"]) != norm(w["family"]):
        flags = set(v.get("conflict_flags", []))
        flags.add("family_mismatch")
        v["conflict_flags"] = sorted(flags)
        details = v.setdefault("conflict_details", {}).setdefault("family_mismatch", [])
        detail = {"wur_name": w["name"], "kept_family": v["family"], "wur_family": w["family"]}
        if detail not in details:
            details.append(detail)


# ── 组装输出 ────────────────────────────────────────────────────
def _clean_values(values) -> list:
    """去重排序, 并剔除空值与 'NA' 占位 (与 transmission_modes 既有过滤口径一致;
    审计修复: 原 hosts 未过滤 'NA', 86 个病毒的主机列表把 'NA' 当真实宿主)。"""
    out = {str(v).strip() for v in values if v is not None}
    out.discard("")
    out.discard("NA")
    return sorted(out)


def finalize(v: dict) -> dict:
    rels = v["relationships"]
    has_vh = not v.get("_wur_only", False) and not v.get("_lit_only", False)
    has_wur = "wur" in v
    lit_slot = v.get("_lit")
    has_lit = lit_slot is not None
    sources = []
    if has_vh:
        sources.append("VH")
    if has_wur:
        sources.append("WUR")
    if not sources and not has_lit:
        sources = ["VH"]
    if has_lit:
        sources.append("LIT")

    out = {
        "canonical_name": v["name"],
        "ictv_name": v.get("ictv_name", ""),
        "matched_names": sorted(v["matched_names"]),
        "taxid": v["taxid"],
        "family": v["family"],
        "genus": v["genus"],
        "lineage": v["lineage"],
        "sources": sources,
        "relationships": rels,
        "vectors": _clean_values(r["vector"] for r in rels),
        "hosts": _clean_values(r["host"] for r in rels),
        "vector_orders": _clean_values(r["vector_order"] for r in rels),
        "transmission_modes": _clean_values(r["transmission_mode"] for r in rels),
        "transmission_categories": sorted({r["transmission_category"] for r in rels if r["transmission_category"] != "Unknown"}),
        "evidence_statuses": _clean_values(s for r in rels for s in (r.get("evidence_statuses") or [])),
        "transmission_routes": v.get("transmission_routes", []),
        "vector_categories": v.get("vector_categories", []),
        "wur": v.get("wur"),
        "conflict_flags": v.get("conflict_flags", []),
        "conflict_details": v.get("conflict_details", {}),
    }
    if has_lit:
        lit_vectors = _clean_values(e["target"] for e in lit_slot["edges"] if e["relation"] == "transmitted_by")
        lit_hosts = _clean_values(e["target"] for e in lit_slot["edges"] if e["relation"] == "infects_host")
        out["lit"] = {
            "n_edges": len(lit_slot["edges"]),
            "n_papers": len(lit_slot["papers"]),
            "vectors": lit_vectors,
            "hosts": lit_hosts,
            "edges": lit_slot["edges"],
        }
        # LIT-only 卡没有 curated relationships → 列值回退到文献 target（这些病毒
        # 的媒介/宿主唯一信息来源就是文献挖掘）；有 curated 数据的卡不被污染。
        if not out["vectors"]:
            out["vectors"] = lit_vectors
        if not out["hosts"]:
            out["hosts"] = lit_hosts

    # 补充层（mine_missing_relations.py --stage merge 产物）：只增不删。
    sup = SUPPLEMENT.get((out["ictv_name"] or out["canonical_name"]).strip().lower())
    if sup:
        for field, src in (("vectors", "vectors"), ("hosts", "hosts"),
                           ("transmission_modes", "modes")):
            merged = list(out.get(field) or []) + list(sup.get(src) or [])
            out[field] = _clean_values(merged)
        if sup.get("evidence"):
            out["mined_evidence"] = sup["evidence"][:20]
        out["sources"] = sorted(set(out["sources"]) | {"MINED"})
    return out


def load_lit(path: Path) -> dict:
    """加载 AI 文献挖掘边 (vector_host_lit.json, build_lit_edges.py 产物)。
    缺失时返回空文档 —— 折叠步骤整体跳过，merged 退化为 VH+WUR 两源。"""
    if not path.exists():
        return {"stats": {}, "edges": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fold_lit(viruses: dict, lit_doc: dict, canon: dict) -> dict:
    """把文献边折叠进病毒卡（2026-10-31 新增，/vector/ 四源合一主表用）。

    * 匹配键与 WUR→VH 同口径：edge.virus / edge.virus_ictv（再经 name_mapping
      归一）→ 病毒索引（canonical/ictv/matched_names 全查）。
    * 命中：边压缩进病毒卡的 _lit（evidence 截 140 字符，控制 JSON 体积），
      sources 追加 "LIT"；finalize 把 targets 聚成 lit.vectors/hosts。
    * 未命中：按病毒聚成 LIT-only 新卡（sources=["LIT"]，无 relationships/wur），
      vectors/hosts 回退到文献 target —— 这些病毒没有其它来源。
    * papers 口径：每病毒 = 其各边 doi_all ∪ pmid 的去重数（论文集合取并集）。

    返回 stats dict 供汇总打印。注意 sources 里出现 "LIT" 是**加法变更**：
    Explorer 的媒介表用 "＋".join(sources) 渲染徽章，多一个 LIT 徽章语义正确。
    """
    n_total_edges = len(lit_doc.get("edges", []))
    if not n_total_edges:
        return {"lit_edges_total": 0}

    # 病毒索引：归一名 → 病毒键（与 build_vh_index 同构，但此时已含 WUR-only 卡）
    idx = {}
    for key, v in viruses.items():
        for nm in [key, v.get("ictv_name", "")] + list(v.get("matched_names", [])):
            k = norm(nm)
            if k and k not in idx:
                idx[k] = key

    n_matched_edges = 0
    matched_viruses = set()

    def _locate(edge):
        """edge → 病毒名归一匹配，找不到返回 None。
        两级重试：① 直接名/经 name_mapping 归一到 ICTV；② 去掉尾部括号缩写
        （'Tomato spotted wilt virus (TSWV)' 是文献抽取的高频变体）再试。"""
        for cand in (edge.get("virus", ""), edge.get("virus_ictv", "")):
            if not cand:
                continue
            for form in (cand, re.sub(r"\s*\([^)]*\)\s*$", "", cand)):
                k = idx.get(norm(form))
                if k is None:
                    ic = ictv_of(form, canon)
                    if ic:
                        k = idx.get(norm(ic))
                if k is not None:
                    return k
        return None

    for e in lit_doc["edges"]:
        key = _locate(e)
        papers = set()
        for doi in (e.get("doi_all") or [e.get("doi", "")]):
            if doi:
                papers.add(doi)
        if e.get("pmid"):
            papers.add("pmid:" + str(e["pmid"]))

        if key is None:
            # LIT-only：按归一名聚卡；idx 已冻结所以同类边都会落到同一张新卡
            disp = (e.get("virus_ictv") or e.get("virus") or "").strip()
            if not disp:
                continue
            k2 = norm(disp) or disp
            v = viruses.get(k2)
            if v is None or not v.get("_lit_only"):
                v = viruses[k2] = {
                    "name": disp,
                    "ictv_name": (e.get("virus_ictv") or ictv_of(disp, canon) or ""),
                    "matched_names": {disp},
                    "taxid": "",
                    "family": "", "genus": "", "lineage": "",
                    "relationships": [],
                    "_rel_by_key": {},
                    "_lit_only": True,
                }
        else:
            n_matched_edges += 1
            matched_viruses.add(key)
            v = viruses[key]

        slot = v.setdefault("_lit", {"edges": [], "papers": set()})
        slot["edges"].append({
            "relation": e.get("relation", ""),
            "target": e.get("target", ""),
            "evidence": (e.get("evidence", "") or "")[:140],
            "doi": e.get("doi", "") or "",
            "pmid": e.get("pmid", "") or "",
            "year": e.get("year", "") or "",
            "n_papers": e.get("n_papers", 0) or 0,
        })
        slot["papers"] |= papers

    return {
        "lit_edges_total": n_total_edges,
        "lit_edges_matched": n_matched_edges,
        "lit_viruses_matched": len(matched_viruses),
        "lit_only_viruses_added": sum(1 for v in viruses.values() if v.get("_lit_only")),
        "lit_papers_total": (lit_doc.get("stats", {}).get("papers", 0) or 0),
    }


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="合并 VH + WUR + LIT → virus_vector_merged.json")
    ap.add_argument("--vh", default=str(here / "virus_vector_host.tsv"))
    ap.add_argument("--wur", default=str(here / "wur_virus_full.tsv"))
    ap.add_argument("--name-map", default=str(here.parent.parent.parent / "data" / "site" / "name_mapping.tsv"))
    ap.add_argument("--lit", default=str(here / "vector_host_lit.json"))
    ap.add_argument("--out", default=str(here / "virus_vector_merged.json"))
    ap.add_argument("--review", default=str(here / "vector_merge_review.tsv"))
    ap.add_argument("--supplement", default="",
                    help="补充卡 JSON（mine_missing_relations.py --stage merge）")
    args = ap.parse_args()

    if args.supplement:
        global SUPPLEMENT
        with open(args.supplement, encoding="utf-8") as fh:
            SUPPLEMENT = json.load(fh).get("species") or {}
        print(f"      → supplement: {len(SUPPLEMENT):,} species")

    map_path = Path(args.name_map)
    out_path, review_path = Path(args.out), Path(args.review)

    print(f"[1/6] 加载 name_mapping: {map_path}")
    canon = load_name_map(map_path)
    print(f"      → {len(canon):,} 个归一化键")

    print(f"[2/6] 加载 VH (主干): {args.vh}")
    viruses = load_vh(Path(args.vh), canon)
    n_vh_viruses = len(viruses)
    n_vh_rel = sum(len(v["relationships"]) for v in viruses.values())
    print(f"      → {n_vh_viruses:,} 个病毒, {n_vh_rel:,} 条去重后关系")

    print(f"[3/6] 加载 WUR (补充): {args.wur}")
    wur_rows = load_wur(Path(args.wur))
    print(f"      → {len(wur_rows):,} 条 WUR 记录")

    print("[4/6] 匹配 WUR → VH (精确/mapping 自动，模糊仅建议)")
    vh_index = build_vh_index(viruses, canon)
    review = match_wur(wur_rows, viruses, vh_index, canon)

    print(f"[5/6] 折叠 AI 文献边 → 病毒卡: {args.lit}")
    lit_doc = load_lit(Path(args.lit))
    lit_stats = fold_lit(viruses, lit_doc, canon)
    for k, val in lit_stats.items():
        print(f"      {k:<24} {val:>10,}")

    finalized = [finalize(v) for v in viruses.values()]
    finalized.sort(key=lambda x: x["canonical_name"].lower())
    n_both = sum(1 for v in finalized if set(v["sources"]) >= {"VH", "WUR"})
    n_vh_only = sum(1 for v in finalized if "VH" in v["sources"] and "WUR" not in v["sources"])
    n_wur_only = sum(1 for v in finalized if v["sources"] == ["WUR"])
    n_lit_only = sum(1 for v in finalized if v["sources"] == ["LIT"])
    n_with_lit = sum(1 for v in finalized if "LIT" in v["sources"])
    n_conflict = sum(1 for v in finalized if v["conflict_flags"])

    # 去重时被保住的 DOI：这些关系的同 (vector, host, mode) 行原本被整行丢弃
    rels_all = [r for v in finalized for r in v["relationships"]]
    n_multi_doi = sum(1 for r in rels_all if len(r.get("doi_insect_all") or []) > 1)
    n_extra_doi = sum(len(r.get("doi_insect_all") or []) - 1 for r in rels_all
                      if len(r.get("doi_insect_all") or []) > 1)
    ev = collections.Counter(s for r in rels_all for s in (r.get("evidence_statuses") or []))

    out = {
        "generated": str(date.today()),
        "stats": {
            "total_viruses": len(finalized),
            "vh_viruses": n_vh_viruses,
            "wur_records": len(wur_rows),
            "vh_relationships": n_vh_rel,
            "source_both": n_both,
            "source_vh_only": n_vh_only,
            "source_wur_only": n_wur_only,
            "source_lit_only": n_lit_only,
            "viruses_with_lit": n_with_lit,
            "lit_edges_total": lit_stats.get("lit_edges_total", 0),
            "lit_edges_matched": lit_stats.get("lit_edges_matched", 0),
            "lit_papers_total": lit_stats.get("lit_papers_total", 0),
            "family_conflicts": n_conflict,
            "fuzzy_review_suggestions": len(review),
        },
        "viruses": finalized,
    }

    print(f"[6/6] 写出: {out_path}")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

    with open(review_path, "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["wur_name", "suggested_virus", "ratio"], delimiter="\t")
        wr.writeheader()
        wr.writerows(sorted(review, key=lambda x: -x["ratio"]))
    print(f"      review 建议: {review_path} ({len(review)} 条待人工确认)")

    size_mb = out_path.stat().st_size / 1024 / 1024
    print("\n" + "=" * 56)
    print(f"  合并完成  {out_path.name}  ({size_mb:.2f} MB)")
    print("-" * 56)
    for k, val in out["stats"].items():
        print(f"  {k:<28} {val:>10,}")
    print("-" * 56)
    print(f"  {'multi-DOI relationships':<28} {n_multi_doi:>10,}  (+{n_extra_doi} 个 DOI 不再丢失)")
    print(f"  {'evidence_status':<28} " + ", ".join(f"{k}={v:,}" for k, v in ev.most_common()))
    print("=" * 56)


if __name__ == "__main__":
    main()
