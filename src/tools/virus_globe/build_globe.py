#!/usr/bin/env python3
"""Plant Virus Globe — k-mer 组成谱（默认 k=7）→ PCA → 2D t-SNE → 球极投影到单位球面。

参考 rec3141/earthdna 的思路（"Google Earth for DNA"），
为植物病毒参考序列生成可交互球面星图的数据。

三个关键点：
1. 球面本身是二维曲面；用 2D t-SNE 的平面布局经球极投影（保角、局部近似等距）
   映射到球面，近邻结构几乎无损，优于 3D t-SNE + 径向归一化（后者会损失 8+ 个百分点）。
2. canonical 7-mer 组成谱（sqrt 归一化）比 5/6-mer 捕获更多科、属级特异信号；
   代价是特征矩阵约 232 MB（k=6 约 59 MB，k=5 约 15 MB）。
3. 默认 PCA(80) + perplexity=15：属级 1-NN 最优（88.4%）；perplexity=30 更偏科级全局结构
   （科级 92.5%、属级 87.9%），可用 --perplexity 切换。

用法:
    python src/tools/virus_globe/build_globe.py [--k 7] [--pca 80] [--perplexity 15]
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.decomposition import PCA
from sklearn.manifold import TSNE
from sklearn.neighbors import NearestNeighbors

ROOT = Path(__file__).resolve().parent.parent.parent.parent
FASTA = ROOT / "data/site/Plant_Virus_Ref.species_rep.fasta"
INFO = ROOT / "data/site/Plant_Virus_Ref.species_rep.Info.tsv"
VIRUS_DIR = ROOT / "src/web/site/virus"
OUT_DIR = Path(__file__).resolve().parent / "site/data"

# A=0 C=1 G=2 T=3；互补映射 x -> 3-x
_LUT = np.full(256, 255, dtype=np.uint8)
for _b, _v in ((ord("A"), 0), (ord("C"), 1), (ord("G"), 2), (ord("T"), 3),
               (ord("a"), 0), (ord("c"), 1), (ord("g"), 2), (ord("t"), 3)):
    _LUT[_b] = _v

# 4^k 个 k-mer 中取 canonical（min(idx, rc_idx)），压缩到唯一 canonical 维度
_KMER_TABLES: dict[int, tuple[int, np.ndarray]] = {}


def kmer_tables(k: int):
    if k in _KMER_TABLES:
        return _KMER_TABLES[k]
    n = 4 ** k
    idx = np.arange(n, dtype=np.int32)
    digits = np.stack([(idx >> (2 * (k - 1 - j))) & 3 for j in range(k)], axis=1)
    rc = np.zeros(n, dtype=np.int32)
    for j in range(k):
        rc = rc * 4 + (3 - digits[:, k - 1 - j])
    canon = np.minimum(idx, rc)
    keys = np.unique(canon)
    lut = np.full(n, -1, dtype=np.int32)
    lut[keys] = np.arange(len(keys), dtype=np.int32)
    _KMER_TABLES[k] = (len(keys), lut)
    return _KMER_TABLES[k]


def read_fasta(path: Path):
    accs, seqs = [], []
    cur, buf = None, []
    with open(path, "r") as fh:
        for line in fh:
            if line.startswith(">"):
                if cur is not None:
                    accs.append(cur)
                    seqs.append("".join(buf))
                cur = line[1:].strip().split()[0]
                buf = []
            else:
                buf.append(line.strip())
    if cur is not None:
        accs.append(cur)
        seqs.append("".join(buf))
    return accs, seqs


def kmer_features(seqs, k=5):
    """每条序列返回 sqrt(归一化 canonical k-mer 频率)。"""
    n, canon_lut = kmer_tables(k)
    feats = np.zeros((len(seqs), n), dtype=np.float32)
    t0 = time.time()
    for i, s in enumerate(seqs):
        raw = np.frombuffer(s.encode("ascii", "ignore"), dtype=np.uint8)
        arr = _LUT[np.minimum(raw, 255)]
        L = len(arr)
        if L < k or (arr >= 4).all():
            continue
        valid = arr < 4
        ok = valid[: L - k + 1].copy()
        idx = arr[: L - k + 1].astype(np.int32)
        for j in range(1, k):
            idx = idx * 4 + arr[j : L - k + 1 + j].astype(np.int32)
            ok &= valid[j : L - k + 1 + j]
        rc = (3 - arr).astype(np.int32)
        ridx = rc[k - 1 :].copy()
        for j in range(1, k):
            ridx = ridx * 4 + rc[k - 1 - j : L - j].astype(np.int32)
        canon = canon_lut[np.minimum(idx[ok], ridx[ok])]
        counts = np.bincount(canon, minlength=n).astype(np.float32)
        total = counts.sum()
        if total > 0:
            feats[i] = np.sqrt(counts / total)
        if (i + 1) % 1000 == 0:
            print(f"  kmer {i + 1}/{len(seqs)} ({time.time() - t0:.1f}s)", flush=True)
    return feats


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


HOST_TAX = ROOT / "data/site/host_analysis/host_taxonomy.tsv"
HOST_BRIDGE = ROOT / "data/site/host_analysis/host_name_bridge.tsv"
HOST_FULL_JSON = ROOT / "data/site/virus_host_full.json"
FULL_INFO = ROOT / "data/site/Plant_Virus_Full.Info.tsv"
TAXDUMP = ROOT / "data/site/taxonomy/taxdump.fresh.tar.gz"
NAMES_DMP = ROOT / "data/site/taxonomy/names.dmp"
VMR_TABLE = ROOT / "data/site/VMR_MSL41.txt"
_VIRAL_FAMILY_RE = re.compile(r".*(viridae|viroidae|satellitidae)$")


def load_all_genbank_hosts(meta, species_names, taxids):
    """物种级植物宿主范围：来自 virus_host_full.json（全部 GenBank 记录 + curated 宿主范围层），
    通过 Taxid 把 globe 物种映射到 Full.Info 的 Species_ICTV，避免只用 ref 记录的 Host。"""
    import json as _json
    species_hosts, host_index = {}, {}
    species = list(dict.fromkeys(species_names))
    if not HOST_FULL_JSON.exists():
        return species_hosts, host_index, {"species_with_hosts": 0, "pairs": 0}
    hv = _json.loads(HOST_FULL_JSON.read_text(encoding="utf-8"))
    pairs = hv.get("pairs", [])
    htax = hv.get("htax", {})
    plant_hosts = {h for h, v in htax.items() if v and v[0] == "Plant"}
    pair_hosts = {}
    for sp, host, tid, src in pairs:
        if host in plant_hosts:
            pair_hosts.setdefault(sp, set()).add(host)
    full = pd.read_csv(FULL_INFO, sep="\t", dtype=str, usecols=["Taxid", "Species_ICTV", "Host"], low_memory=False)
    tax2full = {}
    for tid, sp in zip(full["Taxid"], full["Species_ICTV"]):
        if pd.notna(tid) and pd.notna(sp):
            tax2full.setdefault(str(tid), set()).add(str(sp))
    bmap = {}
    if HOST_BRIDGE.exists():
        br = pd.read_csv(HOST_BRIDGE, sep="\t", dtype=str).drop_duplicates("target_raw")
        bmap = dict(zip(br["target_raw"], br["resolved_host"]))

    def clean_host(v):
        t = re.sub(r"\s+", " ", str(v).strip())
        t = re.sub(r"\([^)]*\)", "", t)
        t = re.split(r"\s+cv\.\s+|\s+var\.\s+|\s+subsp\.\s+|\s+f\.\s+sp\.", t, flags=re.I)[0]
        return t.strip(" .,;:")

    def canon_host(raw):
        if pd.isna(raw):
            return None
        r = str(raw).strip()
        for cand in (r, clean_host(r)):
            if cand in plant_hosts:
                return cand
            if cand in bmap and bmap[cand] in plant_hosts:
                return bmap[cand]
        return None

    sp2tax, tax2globe = {}, {}
    for nm, tid in zip(species_names, taxids):
        if tid and str(tid) not in ("nan", "None"):
            sp2tax.setdefault(nm, set()).add(str(tid))
            tax2globe.setdefault(str(tid), set()).add(nm)
    sp_hosts = {}
    for sp in species:
        hs = set(pair_hosts.get(sp, ()))
        for tid in sp2tax.get(sp, ()):
            for fsp in tax2full.get(str(tid), ()):
                hs |= pair_hosts.get(fsp, set())
        if hs:
            sp_hosts[sp] = hs
    counts = {}
    for tid, raw in zip(full["Taxid"], full["Host"]):
        if pd.isna(tid) or pd.isna(raw):
            continue
        gs = tax2globe.get(str(tid))
        if not gs:
            continue
        ch = canon_host(raw)
        if not ch:
            continue
        for sp in gs:
            c = counts.setdefault(sp, {})
            c[ch] = c.get(ch, 0) + 1
    for sp, hs in sp_hosts.items():
        c = counts.get(sp, {})
        ordered = sorted(hs, key=lambda h: (-c.get(h, 0), h))
        species_hosts[sp] = ordered
        for h in ordered:
            if h not in host_index:
                rec = htax.get(h, [])
                host_index[h] = [
                    rec[0] if len(rec) > 0 else "",
                    rec[1] if len(rec) > 1 else "",
                    rec[2] if len(rec) > 2 else "",
                    rec[3] if len(rec) > 3 else "",
                ]
    stats = {"species_with_hosts": len(species_hosts), "pairs": int(sum(len(v) for v in species_hosts.values()))}
    print(f"all-GenBank host layer: {stats['species_with_hosts']}/{len(species)} species with plant hosts, "
          f"{stats['pairs']} species-host pairs, {len(host_index)} hosts", flush=True)
    return species_hosts, host_index, stats


def load_vmr_family_orders():
    """VMR MSL41 中 family -> order 的映射（同科无冲突时取唯一 order，可为空）。"""
    out = {}
    if not VMR_TABLE.exists():
        return out
    try:
        v = pd.read_csv(VMR_TABLE, sep="\t", dtype=str, encoding="latin-1")
        for _, r in v.dropna(subset=["Family"]).iterrows():
            fam = str(r.get("Family", "") or "").strip()
            order = "" if pd.isna(r.get("Order")) else str(r.get("Order")).strip()
            if fam and fam not in out:
                out[fam] = order
        print(f"VMR family->order map: {len(out)} families ({sum(1 for x in out.values() if x)} with order)", flush=True)
    except Exception as e:
        print("VMR table unavailable, skip VMR order lookup:", e, flush=True)
    return out


def load_ncbi_ranks(taxids):
    """从 NCBI taxdump 取每个 Taxid 的 order/family/genus/realm 科学名（缺失为空串）。"""
    import tarfile
    taxids = [int(x) for x in taxids if str(x).strip() not in ("", "nan", "None")]
    out = {t: {"order": "", "family": "", "genus": "", "realm": ""} for t in taxids}
    try:
        nodes, ranks = {}, {}
        with tarfile.open(TAXDUMP, "r:gz") as tf:
            for line in tf.extractfile("nodes.dmp"):
                p = line.decode("utf-8", "ignore").split("\t|\t")
                if len(p) >= 3:
                    tid = int(p[0]); nodes[tid] = int(p[1]); ranks[tid] = p[2].strip()
        ancestors, wanted = {}, set()
        for tid in taxids:
            cur, path, steps = tid, {}, 0
            while cur in nodes and cur != 1 and steps < 80:
                r = ranks.get(cur, "")
                if r in ("realm", "order", "family", "genus"):
                    path.setdefault(r, cur)
                cur = nodes[cur]; steps += 1
            ancestors[tid] = path
            wanted.add(tid); wanted.update(path.values())
        names = {}
        with open(NAMES_DMP, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                p = line.split("\t|\t")
                if len(p) >= 4 and p[3].split("\t")[0].strip() == "scientific name":
                    tid = int(p[0])
                    if tid in wanted:
                        names[tid] = p[1].strip()
        for tid, path in ancestors.items():
            for r in ("order", "family", "genus", "realm"):
                aid = path.get(r)
                if aid:
                    out[tid][r] = names.get(aid, "")
        print(f"ncbi taxonomy loaded for {len(taxids)} taxids ({sum(1 for v in out.values() if v['family'] or v['genus'])} with family/genus)", flush=True)
    except Exception as e:
        print("taxdump unavailable, skip NCBI fallback:", e, flush=True)
    return out


def resolve_host_taxonomy(hosts):
    """宿主名称 → host_taxonomy（exact / 名称桥接 / 属名回退）的 Group/Order/Family/Genus。"""
    cols = {k: [""] * len(hosts) for k in ("group", "order", "family", "genus")}
    if not HOST_TAX.exists():
        return cols
    ht = pd.read_csv(HOST_TAX, sep="\t", dtype=str)
    bridge = pd.read_csv(HOST_BRIDGE, sep="\t", dtype=str).drop_duplicates("target_raw") if HOST_BRIDGE.exists() else pd.DataFrame()
    bmap = dict(zip(bridge["target_raw"], bridge["resolved_host"])) if len(bridge) else {}
    exact = {}
    for _, r in ht.drop_duplicates("Host").iterrows():
        exact[str(r["Host"]).strip()] = r
    gmap = {}
    for _, r in ht.dropna(subset=["Genus"]).iterrows():
        g = str(r["Genus"]).strip()
        if g and g not in gmap:
            gmap[g] = r

    def get(r):
        return {
            "group": "" if pd.isna(r.get("Group")) else str(r.get("Group")),
            "order": "" if pd.isna(r.get("Order")) else str(r.get("Order")),
            "family": "" if pd.isna(r.get("Family")) else str(r.get("Family")),
            "genus": "" if pd.isna(r.get("Genus")) else str(r.get("Genus")),
        }

    matched = 0
    for i, h in enumerate(hosts):
        if not h or str(h) in ("nan", "None"):
            continue
        h = str(h).strip()
        row = None
        if h in exact:
            row = exact[h]
        elif h in bmap and bmap[h] in exact:
            row = exact[bmap[h]]
        else:
            first = re.split(r"[\s(]+", h)[0].strip()
            if first in gmap:
                row = gmap[first]
                d = get(row)
                if not d["genus"]:
                    d["genus"] = first
                for k in cols:
                    cols[k][i] = d[k]
                matched += 1
                continue
        if row is not None:
            d = get(row)
            for k in cols:
                cols[k][i] = d[k]
            matched += 1
    print(f"host taxonomy resolved: {matched}/{len(hosts)} rows", flush=True)
    return cols


def normalize_topology(values):
    out = []
    for v in values:
        s = str(v or "").strip().lower()
        out.append(s if s in ("linear", "circular") else "")
    return out


def segment_class(categories):
    out = []
    for c in categories:
        s = str(c or "").strip()
        if s.startswith("NonSegmented"):
            out.append("non_segmented")
        elif s.startswith("Segmented"):
            out.append("segmented")
        else:
            out.append("")
    return out


def enrich_vclust(fields, sphere, meta_out, accs):
    """Attach vClust (280 server) nearest-neighbor tANI + sphere distance calibration."""
    import gzip
    import math
    from scipy.stats import spearmanr, pearsonr
    from sklearn.neighbors import NearestNeighbors
    art_path = Path(__file__).resolve().parent / "vclust_artifact.json.gz"
    if not art_path.exists():
        print("vclust artifact absent, skip vClust enrichment", flush=True)
        return False
    with gzip.open(art_path, "rt", encoding="utf-8") as fh:
        art = json.load(fh)
    acc2i = {a: i for i, a in enumerate(accs)}
    vtop = []
    for a in accs:
        rows = art.get("top", {}).get(a)
        out = []
        if rows:
            for ref_acc, tani, qcov, ani in rows:
                if ref_acc in acc2i:
                    out.append([acc2i[ref_acc], tani, qcov, ani])
        vtop.append(out)
    fields["vclust_top"] = vtop
    cm = art.get("cluster_ids", {})
    sp_map = cm.get("species", {})
    ge_map = cm.get("genus", {})
    fields["vclust_sp_cluster"] = [int(sp_map[a]) if a in sp_map else -1 for a in accs]
    fields["vclust_genus_cluster"] = [int(ge_map[a]) if a in ge_map else -1 for a in accs]
    gen = [str(x) for x in fields["gen"]]
    fam = [str(x) for x in fields["fam"]]
    xs, ys = [], []
    tp70 = fp70 = fn70 = tn70 = 0
    bins = [0, 5, 10, 15, 20, 30, 45, 60, 90, 180]
    bin_vals = [{"n": 0, "tani": [], "ani": [], "cov": []} for _ in range(len(bins) - 1)]
    for rec in art.get("pairs", []):
        a, b, tani, ani, cov = rec
        ia, ib = acc2i.get(a), acc2i.get(b)
        if ia is None or ib is None:
            continue
        dot = float(np.dot(sphere[ia], sphere[ib]))
        ang = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
        xs.append(ang); ys.append(tani)
        if gen[ia] and gen[ib]:
            same = (gen[ia] == gen[ib])
            pred = (tani >= 0.70)
            if pred and same: tp70 += 1
            elif pred and not same: fp70 += 1
            elif (not pred) and same: fn70 += 1
            else: tn70 += 1
        for bi in range(len(bins) - 1):
            if bins[bi] <= ang <= bins[bi + 1]:
                d = bin_vals[bi]
                d["n"] += 1; d["tani"].append(tani); d["ani"].append(ani); d["cov"].append(cov)
                break
    sp_r = float(spearmanr(xs, ys).statistic) if len(xs) > 2 else 0.0
    pe_r = float(pearsonr(xs, ys).statistic) if len(xs) > 2 else 0.0
    table = []
    for bi in range(len(bins) - 1):
        d = bin_vals[bi]
        if d["n"]:
            table.append([bins[bi], bins[bi + 1], d["n"],
                          round(float(np.median(d["tani"])), 4),
                          round(float(np.median(d["ani"])), 4),
                          round(float(np.median(d["cov"])), 4)])
        else:
            table.append([bins[bi], bins[bi + 1], 0, None, None, None])

    def thr_stats(thr):
        vals = [ang for ang, t in zip(xs, ys) if t >= thr]
        if not vals:
            return {"n": 0}
        return {"n": len(vals),
                "angle_median": round(float(np.median(vals)), 2),
                "angle_q25": round(float(np.quantile(vals, 0.25)), 2),
                "angle_q75": round(float(np.quantile(vals, 0.75)), 2)}

    same_gen = same_fam = n_top = 0
    for i, rows in enumerate(vtop):
        if rows:
            j = rows[0][0]; n_top += 1
            if gen[i] and gen[i] == gen[j]:
                same_gen += 1
            if fam[i] and fam[i] == fam[j]:
                same_fam += 1
    idx_pts = [i for i, rows in enumerate(vtop) if rows]
    agree = 0
    if idx_pts:
        nn = NearestNeighbors(n_neighbors=2).fit(sphere)
        _, nbrs = nn.kneighbors(sphere)
        for i in idx_pts:
            if nbrs[i, 1] == vtop[i][0][0]:
                agree += 1
    t1 = [rows[0][1] for rows in vtop if rows]
    meta_out["vclust"] = {
        "tool": art.get("meta", {}).get("tool", "vclust 1.3.1"),
        "fasta_genomes": art.get("meta", {}).get("fasta_genomes", 0),
        "queries_with_align": art.get("meta", {}).get("queries_with_align", 0),
        "unique_pairs": int(len(xs)),
        "spearman_angle_tani": round(sp_r, 4),
        "pearson_angle_tani": round(pe_r, 4),
        "angle_bins": table,
        "tani_ge_0.95": thr_stats(0.95),
        "tani_ge_0.70": thr_stats(0.70),
        "top1_same_genus": round(same_gen / max(1, n_top), 4),
        "top1_same_family": round(same_fam / max(1, n_top), 4),
        "sphere_1nn_equals_vclust_top1": round(agree / max(1, n_top), 4),
        "top1_tani_median": round(float(np.median(t1)), 4) if t1 else 0.0,
        "top1_tani_ge_0.95": int(sum(1 for x in t1 if x >= 0.95)),
        "top1_tani_ge_0.70": int(sum(1 for x in t1 if x >= 0.70)),
        "tani_ge_0.70_same_genus": {
            "n_pairs_genus_known": int(tp70 + fp70 + fn70 + tn70),
            "precision": round(tp70 / max(1, tp70 + fp70), 4),
            "recall": round(tp70 / max(1, tp70 + fn70), 4),
            "f1": round(2 * tp70 / max(1, 2 * tp70 + fp70 + fn70), 4),
            "tp": int(tp70), "fp": int(fp70), "fn": int(fn70), "tn": int(tn70),
        },
        "clusters": art.get("meta", {}).get("clusters", {}),
        "note": "vClust 1.3.1 (280 server): prefilter min-ident 0.7 + LZ-ANI align; tANI for species 0.95 / genus 0.70; sphere distance is local qualitative similarity, see angle_bins for empirical calibration.",
    }
    print(f"vclust enriched: {n_top}/{len(vtop)} points, pairs={len(xs)}, spearman={sp_r:.3f}, top1_same_genus={same_gen/max(1,n_top):.3f}", flush=True)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=7)
    ap.add_argument("--pca", type=int, default=80)
    ap.add_argument("--perplexity", type=float, default=15)
    ap.add_argument("--max-iter", type=int, default=1000)
    ap.add_argument("--sphere-pct", type=float, default=95.0,
                    help="球极投影尺度：该百分位的平面半径映射到 r=2")
    ap.add_argument("--out", default=str(OUT_DIR))
    args = ap.parse_args()

    t0 = time.time()
    accs, seqs = read_fasta(FASTA)
    info = pd.read_csv(INFO, sep="\t", dtype=str).set_index("Accession")
    print(f"loaded {len(accs)} seqs, info rows {len(info)}", flush=True)

    # 只保留有元数据的序列，按 info 顺序对齐
    keep = [(a, s) for a, s in zip(accs, seqs) if a in info.index]
    accs = [a for a, _ in keep]
    seqs = [s for _, s in keep]
    print(f"matched {len(accs)} seqs", flush=True)

    feats = kmer_features(seqs, k=args.k)
    print(f"kmer features done {feats.shape} in {time.time() - t0:.1f}s", flush=True)

    pca = PCA(n_components=min(args.pca, feats.shape[1]), random_state=42)
    X = pca.fit_transform(feats)
    print(f"PCA done -> {X.shape}, explained {pca.explained_variance_ratio_.sum():.3f}", flush=True)

    tsne = TSNE(
        n_components=2,
        perplexity=args.perplexity,
        init="pca",
        learning_rate="auto",
        max_iter=args.max_iter,
        angle=0.5,
        random_state=42,
    )
    emb = tsne.fit_transform(X)
    print(f"2D t-SNE done in {time.time() - t0:.1f}s, KL={tsne.kl_divergence_:.2f}", flush=True)

    # 球极投影: 平面 (u,v) -> 单位球面，保角、局部近似等距，近邻几乎无损
    z = emb - emb.mean(axis=0)
    radius = np.linalg.norm(z, axis=1)
    scale = max(float(np.percentile(radius, args.sphere_pct)) / 2.0, 1e-9)
    u = z / scale
    r2 = (u ** 2).sum(axis=1)
    sphere = np.stack(
        [2 * u[:, 0] / (1 + r2), 2 * u[:, 1] / (1 + r2), (r2 - 1) / (1 + r2)], axis=1
    )

    # 诊断：球面上 1-NN 分类一致性（科）
    meta = info.loc[accs]
    fam_col = meta.get("VMR_Family")
    fam = (fam_col.fillna("") if fam_col is not None else pd.Series([""] * len(accs), index=info.index)).loc[accs].to_numpy()
    labeled = fam != ""
    li = np.where(labeled)[0]
    # 全池口径（最近邻可为未标注序列，未标注邻居记为不一致）
    nn_all = NearestNeighbors(n_neighbors=2).fit(sphere)
    _, nbr = nn_all.kneighbors(sphere)
    all_ok = np.array([fam[i] != "" and fam[i] == fam[nbr[i, 1]] for i in range(len(accs))])
    purity_all = float(all_ok[labeled].mean()) if labeled.any() else 0.0
    # 标注池口径（主指标）：只在有科标注的序列里找 1-NN
    nn_lab = NearestNeighbors(n_neighbors=6).fit(sphere[li])
    _, nl = nn_lab.kneighbors(sphere[li])
    purity = float((fam[li] == fam[li[nl[:, 1]]]).mean()) if len(li) else 0.0
    pur5 = float((fam[li][:, None] == fam[li][nl[:, 1:6]]).mean()) if len(li) else 0.0

    # 属级一致性（只在有 VMR_Genus 标注的序列池中评估）
    gen_col = meta.get("VMR_Genus") if "VMR_Genus" in meta.columns else None
    gen = (gen_col.fillna("") if gen_col is not None else pd.Series([""] * len(accs), index=info.index)).loc[accs].to_numpy()
    gm = gen != ""
    gi = np.where(gm)[0]
    if len(gi):
        nn_g = NearestNeighbors(n_neighbors=6).fit(sphere[gi])
        _, ng = nn_g.kneighbors(sphere[gi])
        g_lab = gen[gi]
        gen_purity = float((g_lab == g_lab[ng[:, 1]]).mean())
        gen_pur5 = float((g_lab[:, None] == g_lab[ng[:, 1:6]]).mean())
        nn_all_g = NearestNeighbors(n_neighbors=2).fit(sphere)
        _, nbg = nn_all_g.kneighbors(sphere)
        gen_all_ok = np.array([gen[i] != "" and gen[i] == gen[nbg[i, 1]] for i in range(len(accs))])
        gen_purity_all = float(gen_all_ok[gm].mean())
    else:
        gen_purity = gen_pur5 = gen_purity_all = 0.0
    print(
        f"1-NN family agreement: labeled-pool={purity:.3f}, all-pool={purity_all:.3f}, 5NN-purity={pur5:.3f}; "
        f"genus: labeled-pool={gen_purity:.3f}, all-pool={gen_purity_all:.3f}, 5NN-purity={gen_pur5:.3f}",
        flush=True,
    )

    name_col = meta["Species_ICTV"].fillna(meta["Species_NCBI"]).fillna("")
    if "Virus name(s)" in meta.columns:
        name_col = name_col.where(name_col != "", meta["Virus name(s)"].fillna(""))
    names = name_col.to_numpy()

    # slug：仅当静态实体页目录存在时给出链接，避免死链
    slugs = []
    for nm in names:
        s = slugify(nm)
        slugs.append(s if (VIRUS_DIR / s).is_dir() else "")

    def col(c, default=""):
        if c in meta.columns:
            vals = meta[c].fillna(default).tolist()
        else:
            vals = [default] * len(accs)
        return [("" if v is None or str(v) in ("nan", "None") else str(v)) for v in vals]

    # ---- 显示层分类补全：VMR/ICTV 为主，缺失时用 NCBI 分类（校验为病毒科/属）与 ICTV 属名前缀回退 ----
    fam_vmr = [str(v) for v in fam.tolist()]
    gen_vmr = [str(v) for v in gen.tolist()]
    species_ictv = [str(v) for v in meta["Species_ICTV"].fillna("").tolist()] if "Species_ICTV" in meta.columns else [""] * len(accs)
    prefix = [s.split()[0] if s.split() else "" for s in species_ictv]
    known_genera = {g for g in gen_vmr if g}
    g2f = {}
    for gf, ff in zip(gen_vmr, fam_vmr):
        if gf and ff:
            g2f.setdefault(gf, ff)
    taxids = col("Taxid")
    ncbi = load_ncbi_ranks(taxids)
    fam_disp, gen_disp = fam_vmr[:], gen_vmr[:]
    filled_fam_ncbi = filled_gen_ncbi = filled_gen_prefix = 0
    ncbi_rows = []
    for i, tid in enumerate(taxids):
        try:
            r = ncbi.get(int(tid), {})
        except Exception:
            r = {}
        ncbi_rows.append(r)
        nf, ng, nr = r.get("family", ""), r.get("genus", ""), r.get("realm", "")
        if not fam_disp[i] and nf and _VIRAL_FAMILY_RE.match(nf):
            fam_disp[i] = nf
            filled_fam_ncbi += 1
        if not gen_disp[i] and ng and (_VIRAL_FAMILY_RE.match(nf or "") or nr):
            gen_disp[i] = ng
            filled_gen_ncbi += 1
        if not gen_disp[i] and prefix[i] in known_genera:
            gen_disp[i] = prefix[i]
            filled_gen_prefix += 1
        if not fam_disp[i] and gen_disp[i] in g2f:
            fam_disp[i] = g2f[gen_disp[i]]

    # ---- 目（order）：VMR family->order 映射为主，缺失时 NCBI order 回退（需有病毒 realm/科） ----
    fam2order = load_vmr_family_orders()
    ord_disp = []
    filled_ord_vmr = filled_ord_ncbi = 0
    for i in range(len(accs)):
        o = fam2order.get(fam_disp[i], "") if fam_disp[i] else ""
        if o:
            filled_ord_vmr += 1
        else:
            r = ncbi_rows[i]
            no = r.get("order", "")
            if no and (r.get("realm", "") or _VIRAL_FAMILY_RE.match(r.get("family", "") or "")):
                o = no
                filled_ord_ncbi += 1
        ord_disp.append(o)
    print(
        f"taxonomy display fill: order vmr {filled_ord_vmr} + ncbi {filled_ord_ncbi} -> "
        f"{sum(1 for x in ord_disp if x)}/{len(accs)} labeled (unassigned {sum(1 for x in ord_disp if not x)}); "
        f"family +{filled_fam_ncbi} ncbi -> {sum(1 for x in fam_disp if x)}/{len(accs)} labeled "
        f"(unassigned {sum(1 for x in fam_disp if not x)}); genus +{filled_gen_ncbi} ncbi +{filled_gen_prefix} prefix -> "
        f"{sum(1 for x in gen_disp if x)}/{len(accs)} labeled (unassigned {sum(1 for x in gen_disp if not x)})",
        flush=True,
    )

    fam_counts = pd.Series(fam_disp).replace("", "未分类").value_counts()
    families = [[str(k), int(v)] for k, v in fam_counts.items()][:40]

    species_names = [str(v) for v in names.tolist()]
    species_hosts, host_index, host_stats = load_all_genbank_hosts(meta, species_names, col("Taxid"))
    primary_host, host_group, host_order, host_family, host_genus = [], [], [], [], []
    for sp in species_names:
        hs = species_hosts.get(sp, [])
        ph = hs[0] if hs else ""
        primary_host.append(ph)
        rec = host_index.get(ph, ["", "", "", ""])
        host_group.append(rec[0]); host_order.append(rec[1]); host_family.append(rec[2]); host_genus.append(rec[3])
    topo_norm = normalize_topology(col("Topology"))
    seg_class = segment_class(col("Category"))
    cat_raw = col("Category")

    fields = {
        "acc": accs,
        "name": [str(v) for v in names.tolist()],
        "ord": ord_disp,
        "fam": fam_disp,
        "gen": gen_disp,
        "host": primary_host,
        "host_group": host_group,
        "host_order": host_order,
        "host_family": host_family,
        "host_genus": host_genus,
        "len": col("Length"),
        "topo": topo_norm,
        "cat": cat_raw,
        "country": col("Country"),
        "seg": col("Segment_std"),
        "seg_class": seg_class,
        "slug": slugs,
        "x": [round(float(v), 4) for v in sphere[:, 0]],
        "y": [round(float(v), 4) for v in sphere[:, 1]],
        "z": [round(float(v), 4) for v in sphere[:, 2]],
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    payload_meta = {
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "n": len(accs),
            "k": args.k,
            "pca": int(X.shape[1]),
            "perplexity": args.perplexity,
            "n_families": int(len({x for x in fam_disp if x})),
            "n_genera": int(len({x for x in gen_disp if x})),
            "n_orders": int(len({x for x in ord_disp if x})),
            "n_unassigned_order": int(sum(1 for x in ord_disp if not x)),
            "n_unassigned_family": int(sum(1 for x in fam_disp if not x)),
            "n_unassigned_genus": int(sum(1 for x in gen_disp if not x)),
            "order_filled_vmr": int(filled_ord_vmr),
            "order_filled_ncbi": int(filled_ord_ncbi),
            "family_filled_ncbi": int(filled_fam_ncbi),
            "genus_filled_ncbi": int(filled_gen_ncbi),
            "genus_filled_prefix": int(filled_gen_prefix),
            "host_species_with_hosts": int(host_stats["species_with_hosts"]),
            "host_species_unclassified": int(len(set(species_names)) - host_stats["species_with_hosts"]),
            "host_species_pairs": int(host_stats["pairs"]),
            "nn_family_agreement": round(purity, 4),
            "nn_family_agreement_all": round(purity_all, 4),
            "nn5_family_purity": round(pur5, 4),
            "nn_genus_agreement": round(gen_purity, 4),
            "nn_genus_agreement_all": round(gen_purity_all, 4),
            "nn5_genus_purity": round(gen_pur5, 4),
            "method": f"canonical {args.k}-mer sqrt-freq -> PCA({int(X.shape[1])}) -> 2D t-SNE -> stereographic sphere",
    }
    enrich_vclust(fields, sphere, payload_meta, accs)
    payload = {
        "meta": payload_meta,
        "families": families,
        "species_hosts": species_hosts,
        "host_index": host_index,
        "fields": fields,
    }
    with open(out / "globe.json", "w") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    size_mb = (out / "globe.json").stat().st_size / 1e6
    print(f"wrote {out / 'globe.json'} ({size_mb:.2f} MB) total {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
