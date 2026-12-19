#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 src/db_builder/genome_proteome/phylo_download 里**自建**的科级系统发育树
（MAFFT → trimAl → IQ-TREE，UFBoot 1000）转成前端可用的
molecular_own_trees.json，供 /phylo/ 分子树视图的「Self-built」数据源直接渲染。

与 build_molecular.py 的 ICTV 版差别：
  · 树文件是我们自己跑的 `.treefile`（含枝长 + UFBoot 百分比），不是 ICTV 下载件；
  · 叶名是 GenBank 登录号（部分带 `seg_|gene_|product_` 后缀），这里按
    data/site/Plant_Virus_Full.Info.tsv 映射成「登录号 + 种名」，并在叶上附带
    属名（`g`），便于前端按属着色；映射不到的保留登录号，不猜；
  · 输出结构与 molecular_trees.json 完全一致（families[].trees[].tree），
    额外带 kind/marker/segment/label/notes/url 等元数据。

用法:
    python build_own_trees_json.py \
        --src ../../src/db_builder/genome_proteome/phylo_download \
        --out molecular_own_trees.json \
        --nwk-dir molecular/own
"""
import argparse
import csv
import json
import os
import re
import shutil
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build_molecular import NewickError, parse_newick, stats  # noqa: E402

INFO_FULL = os.path.join(HERE, os.pardir, "data", "Plant_Virus_Full.Info.tsv")
INFO_REF = os.path.join(HERE, os.pardir, "data", "Plant_Virus_Ref.Info.tsv")
MSL41 = os.path.join(HERE, "data", "MSL41_species.tsv")

# 超矩阵的基因组成 / 比对长度 / 模型（来自 phylo_download/RESULTS.md 五之五）
SUPER = {
    "Geminiviridae":   {"genes": "CP+RdRp+MP", "n": 3, "len": 709,  "model": "LG+F+R6"},
    "Rhabdoviridae":   {"genes": "", "n": 9, "len": 6413, "model": "LG+F+R6"},
    "Betaflexiviridae":{"genes": "", "n": 6, "len": 3515, "model": "MFP"},
    "Solemoviridae":   {"genes": "", "n": 6, "len": 1808, "model": "MFP"},
    "Tombusviridae":   {"genes": "", "n": 4, "len": 1324, "model": "MFP"},
    "Alphaflexiviridae":{"genes": "", "n": 3, "len": 1265, "model": "MFP"},
    "Closteroviridae": {"genes": "", "n": 4, "len": 1541, "model": "MFP"},
    "Tospoviridae":    {"genes": "", "n": 3, "len": 1753, "model": "MFP"},
    "Bromoviridae":    {"genes": "", "n": 2, "len": 404,  "model": "MFP"},
    "Virgaviridae":    {"genes": "", "n": 3, "len": 1594, "model": "MFP"},
    "Caulimoviridae":  {"genes": "", "n": 5, "len": 1924, "model": "MFP"},
    "Tymoviridae":     {"genes": "", "n": 4, "len": 3722, "model": "MFP"},
    "Phenuiviridae":   {"genes": "MP+N", "n": 2, "len": 698, "model": "MFP"},
}


def norm_acc(s):
    s = (s or "").strip()
    if not s:
        return ""
    s = s.split("|")[0].strip()
    return s.split(".")[0].upper()


def load_species():
    """accession(base) -> {'sp': species, 'genus': genus}，优先 ICTV 名。"""
    out = {}
    if os.path.exists(INFO_REF):
        with open(INFO_REF, encoding="utf-8", errors="replace") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                a = norm_acc(row.get("Accession"))
                if not a:
                    continue
                sp = (row.get("Species_ICTV") or "").strip()
                if not sp:
                    sp = (row.get("Species_Canonical") or "").strip()
                if not sp:
                    sp = (row.get("Species_NCBI") or "").strip()
                g = (row.get("VMR_Genus") or "").strip()
                if sp or g:
                    out[a] = {"sp": sp, "genus": g}
    if os.path.exists(INFO_FULL):
        with open(INFO_FULL, encoding="utf-8", errors="replace") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                a = norm_acc(row.get("Accession"))
                if not a:
                    continue
                sp = (row.get("Species_ICTV") or "").strip() or (row.get("Species_NCBI") or "").strip()
                if not sp:
                    continue
                cur = out.get(a) or {}
                if not cur.get("sp"):
                    cur["sp"] = sp
                out[a] = cur
    # 种名 -> 属（MSL41 全量，补 INFO_REF 里缺的属）
    sp2genus = {}
    if os.path.exists(MSL41):
        with open(MSL41, encoding="utf-8", errors="replace") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                sp = (row.get("Species") or "").strip()
                g = (row.get("Genus") or "").strip()
                if sp and g:
                    sp2genus[sp.lower()] = g
    for a, rec in out.items():
        if not rec.get("genus") and rec.get("sp"):
            rec["genus"] = sp2genus.get(rec["sp"].lower(), "")
    return out


def label_tip(raw, spec):
    acc = norm_acc(raw)
    rec = spec.get(acc) or {}
    sp = rec.get("sp") or ""
    if sp:
        # 树里同一 accession 的多条记录靠 accession 前缀保持唯一；显示端 splitLeaf 会拆开
        return acc + " " + sp, rec.get("genus") or ""
    return acc, rec.get("genus") or ""


def to_frontend(node, spec, is_root=True):
    """同 build_molecular.to_frontend，但叶名映射成「登录号 种名」并带属名 g。"""
    out = {}
    name = node.get("n") or ""
    ch = node.get("ch", [])
    if ch:
        if is_root:
            out["n"] = name or "root"
        elif name:
            out["n"] = name
        sup = node.get("sup")
        if sup is not None:
            out["s"] = round(sup, 4)
        if isinstance(node.get("bl"), float):
            out["bl"] = round(node["bl"], 6)
        out["ch"] = [to_frontend(c, spec, False) for c in ch]
    else:
        lbl, genus = label_tip(name, spec)
        out["n"] = lbl
        if genus:
            out["g"] = genus
        if isinstance(node.get("bl"), float):
            out["bl"] = round(node["bl"], 6)
    return out


def parse_treefile(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return parse_newick(fh.read())


def describe(fname):
    """从 `Family.MARKER.treefile` / `Family.SEG.MARKER.treefile` 推 kind/marker/segment。"""
    parts = fname.split(".")
    fam = parts[0]
    rest = parts[1:]
    if not rest:
        return fam, "marker", "", ""
    if rest[0] == "full" or ("full" in rest and len(rest) == 1):
        return fam, "full", "", ""
    if rest[-1] == "full":
        return fam, "full", "", "-".join(rest[:-1])
    marker = rest[-1]
    segment = "-".join(rest[:-1])
    return fam, "marker", marker, segment


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(HERE, os.pardir, os.pardir,
                                                  "src/db_builder/genome_proteome", "phylo_download"))
    ap.add_argument("--out", default=os.path.join(HERE, "molecular_own_trees.json"))
    ap.add_argument("--nwk-dir", default=os.path.join(HERE, "molecular", "own"))
    a = ap.parse_args()

    src = os.path.abspath(a.src)
    trees_dir = os.path.join(src, "trees")
    super_dir = os.path.join(src, "supermatrix")
    os.makedirs(a.nwk_dir, exist_ok=True)
    spec = load_species()
    print("species map: %d accessions" % len(spec))

    families = {}

    def add(fam, entry):
        families.setdefault(fam, []).append(entry)

    # ---- 单基因 / 全长 ----
    for fname in sorted(os.listdir(trees_dir)):
        if not fname.endswith(".treefile"):
            continue
        base = fname[:-len(".treefile")]
        path = os.path.join(trees_dir, fname)
        root = parse_treefile(path)
        st = stats(root)
        used = fname
        if st["supportN"] == 0:
            # 少数 .treefile 没写支持度（如 Geminiviridae DNA-A），改用同一棵树的
            # .contree（IQ-TREE 的 consensus tree，带 UFBoot 与枝长）。
            cpath = os.path.join(trees_dir, base + ".contree")
            if os.path.isfile(cpath):
                croot = parse_treefile(cpath)
                cst = stats(croot)
                if cst["supportN"] > 0:
                    root, st = croot, cst
                    used = base + ".contree"
        fam, kind, marker, segment = describe(base)
        if base.startswith("EXTRA.Ourmiavirus"):
            fam = "Ourmiaviridae"
            tid = "Ourmiaviridae|Ourmiavirus." + marker
            label = "Ourmiavirus 属 · " + marker
            note = "植物病毒属（Ourmiavirus）单独建树"
        elif base.startswith("EXTRA.Ourmiaviridae"):
            fam = "Ourmiaviridae"
            tid = "Ourmiaviridae|family-wide." + marker
            label = "科级 · " + marker + "（含非植物成员）"
            note = "全科树，混入昆虫/真菌成员，只作分类背景"
        else:
            tid = "%s|%s" % (fam, base.split(".", 1)[1])
            bits = []
            if segment:
                bits.append(segment)
            bits.append("full" if kind == "full" else marker)
            label = " · ".join([b for b in bits if b])
            note = "全长" if kind == "full" else "标记基因 " + marker
        outname = base.replace(".", "__") + ".nwk"
        shutil.copyfile(path if used == fname else os.path.join(trees_dir, used),
                        os.path.join(a.nwk_dir, outname))
        add(fam, {
            "id": tid,
            "label": label,
            "fig": label,
            "kind": kind,
            "marker": marker,
            "segment": segment,
            "file": "trees/" + used,
            "url": "molecular/own/" + outname,
            "bytes": os.path.getsize(os.path.join(trees_dir, used)),
            "own": True,
            "notes": note,
            "stats": st,
            "tree": to_frontend(root, spec),
        })
        print("  ok  %-28s %-22s leaves=%-5d sup=%s%s"
              % (fam, label, st["leaves"], st["supportMed"],
                 "" if used == fname else "  (contree)"))

    # ---- 超矩阵 ----
    for fam in sorted(os.listdir(super_dir)):
        path = os.path.join(super_dir, fam, "concat.treefile")
        if not os.path.isfile(path):
            continue
        root = parse_treefile(path)
        st = stats(root)
        meta = SUPER.get(fam, {})
        genes = meta.get("genes", "")
        alen = meta.get("len")
        model = meta.get("model", "MFP")
        ng = meta.get("n")
        label = "Supermatrix · %s 个基因" % (ng if ng else "多")
        if genes:
            label += "（%s）" % genes
        if alen:
            label += " · %d aa" % alen
        outname = fam + "__supermatrix.nwk"
        shutil.copyfile(path, os.path.join(a.nwk_dir, outname))
        add(fam, {
            "id": "%s|supermatrix" % fam,
            "label": label,
            "fig": "supermatrix",
            "kind": "supermatrix",
            "marker": genes or ("%s genes" % ng if ng else "多基因串联"),
            "segment": "",
            "model": model,
            "aln_len": alen,
            "n_genes": ng,
            "file": "supermatrix/%s/concat.treefile" % fam,
            "url": "molecular/own/" + outname,
            "bytes": os.path.getsize(path),
            "own": True,
            "notes": "多基因串联超矩阵（%s 个基因，%s aa，模型 %s）"
                     % (ng, alen, model),
            "stats": st,
            "tree": to_frontend(root, spec),
        })
        print("  ok  %-28s %-28s leaves=%-5d sup=%s" % (fam, label, st["leaves"], st["supportMed"]))

    # 排序：超矩阵优先，其次全长，最后标记基因
    rank = {"supermatrix": 0, "full": 1, "marker": 2}
    fam_list = []
    n_trees = n_leaves = 0
    for fam in sorted(families):
        arr = sorted(families[fam], key=lambda t: (rank.get(t["kind"], 9), t["label"].lower()))
        fam_list.append({"family": fam, "trees": arr})
        n_trees += len(arr)
        n_leaves += sum(t["stats"]["leaves"] for t in arr)

    out = {
        "meta": {
            "source": "Self-built family trees (this project)",
            "method": "GenBank records → CDS/marker extraction → MAFFT → trimAl automated1 → IQ-TREE (UFBoot 1000)",
            "built": "2026-10-19/21",
            "families": len(fam_list),
            "trees": n_trees,
            "leaves": n_leaves,
            "note": ("本项目自建的科级树：单基因/全长树 + 多基因串联超矩阵。"
                     "支持度为 IQ-TREE UFBoot（0–1），枝长为替换/位点。"
                     "同一科不同标记的树可能给出不同的属级关系，读图请先看标记。"
                     "原始报告见 src/db_builder/genome_proteome/phylo_download/RESULTS.md。"),
        },
        "families": fam_list,
    }
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s  %.1f MB  families=%d trees=%d leaves=%d"
          % (a.out, os.path.getsize(a.out) / 1e6, len(fam_list), n_trees, n_leaves))


if __name__ == "__main__":
    main()
