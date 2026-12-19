#!/usr/bin/env python3
"""在 ACVirus 分类结果上接植物病毒专用层（不改 ACVirus 主流程）。

输入（ACVirus 输出）：
  <classify_out>/final_result_with_confidence.tsv   Nucleotide/Family/Genus/Species + 置信度
  <classify_out>/diamond_result.tsv                 qseqid sseqid qlen qstart qend mismatch pident
  <ref_db>/all_virus.faa                            参考 ORF（<genome>_<n>）
  <ref_db>/taxa.txt                                 Family,Genus,Species,Accession

我们的层：
  species_cutoffs_expanded.tsv  196 属的种界（补株版；缺省回退旧表）
  taxon_hmm_cutoffs.tsv         属特异 motif HMM 切点 + tier + HMM 文件
  confidence_v2_model.json      identity isotonic 校准模型

输出：plant_enriched.tsv
  contig, acvirus 科/属/种(+置信度), best_species/identity, species_cut/verdict/flag,
  hmm 证据(score/cutoff/support), hmm 建议属(可跨同科), family/genus identity 与校准 p,
  near_duplicate

用法：
  python src/tools/acvirus_plant/postprocess_plant.py \
    --classify-out D:/tmp/acvirus_db_fair/test_out \
    --ref-db D:/tmp/acvirus_db_fair/db \
    --hmm-scan-family \
    --out D:/tmp/acvirus_db_fair/test_out/plant_enriched.tsv
"""
import argparse
import collections
import csv
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OURS = os.path.join(ROOT, "data/analysis", "acvirus_plant", "db")

ALLOWED_TIERS = {"core", "core_long", "extended_long"}


def norm_acc(x):
    return str(x).strip().upper().replace("_", "").split(".")[0]


def load_taxa(ref_db):
    tax = {}
    path = os.path.join(ref_db, "taxa.txt")
    with open(path, encoding="utf-8") as fh:
        reader = csv.reader(fh)
        next(reader, None)
        for row in reader:
            if len(row) < 4:
                continue
            tax[norm_acc(row[-1])] = (row[0], row[1], row[2])
    return tax


def load_species_cutoffs(path):
    cut = {}
    if not os.path.isfile(path):
        return cut
    for r in csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"):
        if r.get("species_cut"):
            cut[r["genus"]] = (float(r["species_cut"]), r.get("confidence", ""),
                               r.get("cut_source", ""))
    return cut


def load_hmm_cutoffs(path):
    cut = {}
    if not os.path.isfile(path):
        return cut
    for r in csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"):
        if r.get("cutoff") and r.get("hmm_file"):
            cut[r["genus"]] = {"cut": float(r["cutoff"]), "file": r["hmm_file"],
                               "tier": r.get("tier", "core"), "family": r.get("family", "")}
    return cut


def load_model(path):
    if not os.path.isfile(path):
        return {}
    return json.load(open(path, encoding="utf-8"))


def interp(model, key, value):
    """isotonic 分段线性插值；value 超出范围时截断到端点。"""
    m = model.get(key)
    if not m or value is None:
        return ""
    xs, ys = m.get("x"), m.get("y")
    if not xs or not ys:
        return ""
    if value <= xs[0]:
        return round(ys[0], 4)
    if value >= xs[-1]:
        return round(ys[-1], 4)
    for i in range(1, len(xs)):
        if value <= xs[i]:
            x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
            if x1 == x0:
                return round(y1, 4)
            return round(y0 + (y1 - y0) * (value - x0) / (x1 - x0), 4)
    return round(ys[-1], 4)


def parse_classify(path):
    rows = {}
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            rows[r["Nucleotide"]] = r
    return rows


def parse_diamond(path):
    """contig -> list[(ref_genome, identity, qcov)]"""
    out = collections.defaultdict(list)
    with open(path, encoding="utf-8") as fh:
        for row in csv.reader(fh, delimiter="\t"):
            if len(row) < 7:
                continue
            q, s, qlen, qs, qe, mm, pid = row[:7]
            try:
                qlen, qs, qe, pid = int(qlen), int(qs), int(qe), float(pid)
            except ValueError:
                continue
            cov = (abs(qe - qs) + 1) / max(1, qlen)
            if pid < 30 or cov < 0.5:
                continue
            out[q.rsplit("_", 1)[0]].append((s.rsplit("_", 1)[0], pid, cov))
    return out


def run_hmm(hmm_path, seqs_by_contig, contig):
    try:
        import pyhmmer
        from pyhmmer.easel import Alphabet, TextSequence
    except Exception:
        return None
    tmp = tempfile.mkdtemp(prefix="acv_hmm_")
    local = os.path.join(tmp, os.path.basename(hmm_path))
    try:
        shutil.copyfile(hmm_path, local)
        with pyhmmer.plan7.HMMFile(local) as hf:
            hmm = hf.read()
        abc = Alphabet.amino()
        seqs = [TextSequence(name=k.encode(), sequence=v).digitize(abc)
                for k, v in seqs_by_contig.get(contig, {}).items()
                if len(v) >= 20]
        if not seqs:
            return None
        hits = list(pyhmmer.hmmsearch([hmm], seqs))
        scores = [h.score for h in hits[0]]
        return max(scores) if scores else None
    except Exception as e:
        print(f"  [hmm] skip {contig}: {e}", file=sys.stderr)
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def load_query_proteins(path):
    out = collections.defaultdict(dict)
    cur, buf = None, []
    for line in open(path, encoding="utf-8"):
        if line.startswith(">"):
            if cur:
                out[cur.rsplit("_", 1)[0]][cur] = "".join(buf)
            cur = line[1:].split()[0]
            buf = []
        else:
            buf.append(line.strip())
    if cur:
        out[cur.rsplit("_", 1)[0]][cur] = "".join(buf)
    return out


ACV_PRIOR = {"high": 0.95, "medium": 0.85, "low": 0.65, "": 0.0}


def load_ours(path):
    out = {}
    for r in csv.DictReader(open(path, encoding="utf-8"), delimiter="	"):
        key = r.get("contig") or r.get("genome") or r.get("Nucleotide")
        if key:
            out[key] = r
    return out


def load_hmm_scores(path):
    out = {}
    if not os.path.isfile(path):
        return out
    for r in csv.DictReader(open(path, encoding="utf-8"), delimiter="	"):
        out[(r["genome"], r["hmm_genus"])] = float(r["norm"])
    return out


def _prior(tier):
    return ACV_PRIOR.get(str(tier).replace("-confidence", "").lower(), 0.0)


def _arbitrate(a, pa, o, po):
    """返回 (final, status)。规则与 arbitrate.py 一致。"""
    if not a and not o:
        return "", "none"
    if not a:
        return o, "single_ours"
    if not o:
        return a, "single_acv"
    if a == o:
        return a, "agree"
    if abs(pa - po) >= 0.15:
        return (a, "resolved_acv") if pa >= po else (o, "resolved_ours")
    return "", "conflict"


def _resolver_vote(contig, a, o, hmm_scores, hits, tax, run_hmm, hmm_cut, hmm_dir, qprot):
    """冲突时用 HMM + identity 投票；返回 (pick, how) 或 ('', 'unresolved')。"""
    g = contig
    ha = hmm_scores.get((g, a), 0.0)
    ho = hmm_scores.get((g, o), 0.0)
    if ha == 0.0 and a in hmm_cut:
        p = os.path.join(hmm_dir, hmm_cut[a]["file"])
        if os.path.isfile(p):
            sc = run_hmm(p, qprot, contig)
            ha = (sc or 0.0) / max(hmm_cut[a]["cut"], 1e-3)
    if ho == 0.0 and o in hmm_cut:
        p = os.path.join(hmm_dir, hmm_cut[o]["file"])
        if os.path.isfile(p):
            sc = run_hmm(p, qprot, contig)
            ho = (sc or 0.0) / max(hmm_cut[o]["cut"], 1e-3)
    ia = io = 0.0
    for genome, pid, cov in hits.get(contig, []):
        t = tax.get(norm_acc(genome))
        if not t:
            continue
        if t[1] == a:
            ia = max(ia, pid)
        elif t[1] == o:
            io = max(io, pid)
    va = int(ha > ho) + int(ia > io)
    vo = int(ho > ha) + int(io > ia)
    if va == vo:
        return "", "unresolved"
    return (a, "resolved_hmm_id") if va > vo else (o, "resolved_hmm_id")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classify-out", required=True)
    ap.add_argument("--ref-db", required=True)
    ap.add_argument("--species-cutoffs", default="")
    ap.add_argument("--hmm-cutoffs", default=os.path.join(OURS, "taxon_hmm_cutoffs.tsv"))
    ap.add_argument("--hmm-dir", default=os.path.join(OURS, "taxon_hmm"))
    ap.add_argument("--calibration", default=os.path.join(OURS, "confidence_v2_model.json"))
    ap.add_argument("--ours", default="", help="自建判定 TSV：contig,family,genus,family_confidence,genus_confidence[,family_identity,genus_identity]")
    ap.add_argument("--hmm-scores", default=os.path.join(OURS, "hmm_genome_scores_all.tsv"))
    ap.add_argument("--hmm-scan-family", action="store_true",
                    help="对 low/below/空 的属判定，扫描同科其他属的 HMM 作为建议")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    if not args.species_cutoffs:
        candidates = [
            os.path.join(OURS, "expansion2", "species_cutoffs_expanded2.tsv"),
            os.path.join(OURS, "expansion", "species_cutoffs_expanded.tsv"),
            os.path.join(OURS, "species_cutoffs.tsv"),
        ]
        args.species_cutoffs = next((p for p in candidates if os.path.isfile(p)), candidates[-1])

    tax = load_taxa(args.ref_db)
    sp_cut = load_species_cutoffs(args.species_cutoffs)
    hmm_cut = load_hmm_cutoffs(args.hmm_cutoffs)
    model = load_model(args.calibration)
    ours = load_ours(args.ours) if args.ours else {}
    hmm_scores = load_hmm_scores(args.hmm_scores)
    calls = parse_classify(os.path.join(args.classify_out, "final_result_with_confidence.tsv"))
    hits = parse_diamond(os.path.join(args.classify_out, "diamond_result.tsv"))
    qprot = load_query_proteins(os.path.join(args.classify_out, "contigs.faa"))

    fam2genus = collections.defaultdict(list)
    for g, c in hmm_cut.items():
        fam2genus[c["family"]].append(g)

    rows, stats = [], collections.Counter()
    for contig, call in sorted(calls.items()):
        fam = call.get("Family", "")
        gen = call.get("Genus", "")
        acv_sp = call.get("Species", "")
        gconf = call.get("Genus_Confidence", "")

        fam_id, gen_id = 0.0, 0.0
        best_sp, best_id = "", 0.0
        for genome, pid, cov in hits.get(contig, []):
            t = tax.get(norm_acc(genome))
            if not t:
                continue
            if fam and t[0] == fam:
                fam_id = max(fam_id, pid)
            if gen and t[1] == gen:
                gen_id = max(gen_id, pid)
                if pid > best_id:
                    best_id, best_sp = pid, t[2]

        cut, conf, source = sp_cut.get(gen, (90.0, "", "none"))
        if not gen:
            verdict = "candidate_new_genus"
        elif best_id >= cut:
            verdict = "known_species"
        elif best_id < (55.0 if conf == "low" else 70.0 if conf in ("", "insufficient") else 35.0):
            verdict = "candidate_new_genus"
        else:
            verdict = "candidate_new_species"

        flag = ""
        if acv_sp and verdict == "candidate_new_species":
            flag = "acvirus_species_below_demarcation"
        elif acv_sp and verdict == "candidate_new_genus":
            flag = "acvirus_species_but_genus_divergent"

        # 被判定属的 HMM 支持
        hmm_score, hmm_thr, support = "", "", ""
        if gen in hmm_cut:
            thr = hmm_cut[gen]["cut"]
            path = os.path.join(args.hmm_dir, hmm_cut[gen]["file"])
            if os.path.isfile(path):
                sc = run_hmm(path, qprot, contig)
                if sc is None:
                    hmm_thr, support = thr, "no_hit"
                else:
                    hmm_score, hmm_thr = round(sc, 2), thr
                    support = "pass" if sc >= thr else "below"

        # 同科 HMM 建议（仅低置信度/空属）
        sug_genus, sug_norm, sug_tier, override = "", "", "", 0
        if args.hmm_scan_family and gconf not in ("High-confidence",):
            best = None
            for alt in fam2genus.get(fam, []):
                c = hmm_cut[alt]
                path = os.path.join(args.hmm_dir, c["file"])
                if c["tier"] not in ALLOWED_TIERS or not os.path.isfile(path):
                    continue
                sc = run_hmm(path, qprot, contig)
                if sc is None:
                    continue
                norm = sc / max(c["cut"], 1e-3)
                if best is None or norm > best[1]:
                    best = (alt, norm, c["tier"])
            if best:
                sug_genus, sug_norm, sug_tier = best[0], round(best[1], 3), best[2]
                cur_norm = 0.0
                if gen in hmm_cut:
                    thr = hmm_cut[gen]["cut"]
                    path = os.path.join(args.hmm_dir, hmm_cut[gen]["file"])
                    if os.path.isfile(path):
                        sc = run_hmm(path, qprot, contig)
                        cur_norm = (sc or 0.0) / max(thr, 1e-3)
                if sug_genus != gen and sug_norm >= 1.0 and (sug_norm - cur_norm) >= 0.1:
                    override = 1
                    stats["hmm_override"] += 1

        fam_p = interp(model, "family:identity", fam_id if fam else None)
        gen_p = interp(model, "genus:identity", gen_id if gen else None)

        # 与自建仲裁
        o = ours.get(contig, {})
        o_fam, o_gen = o.get("family", ""), o.get("genus", "")
        o_fam_id = float(o.get("family_identity") or 0) if o else 0.0
        o_gen_id = float(o.get("genus_identity") or 0) if o else 0.0
        p_of = interp(model, "family:identity", o_fam_id) if o_fam_id else _prior(o.get("family_confidence", ""))
        p_og = interp(model, "genus:identity", o_gen_id) if o_gen_id else _prior(o.get("genus_confidence", ""))

        final_fam, status_fam = _arbitrate(fam, _prior(call.get("Family_Confidence", "")), o_fam, p_of)
        final_gen, status_gen = _arbitrate(gen, _prior(gconf), o_gen, p_og)
        if status_gen == "conflict":
            pick, how = _resolver_vote(contig, gen, o_gen, hmm_scores, hits, tax,
                                       run_hmm, hmm_cut, args.hmm_dir, qprot)
            if pick:
                final_gen, status_gen = pick, how
        if status_fam == "conflict" and o_fam and fam:
            # 科级冲突：用 ACVirus 候选科的同科 HMM 是否支持做简单裁决
            pass

        near_dup = 1 if max(best_id, fam_id) >= 99.0 else 0

        stats[verdict] += 1
        if support:
            stats[f"hmm_{support}"] += 1
        if flag:
            stats[flag] += 1
        stats[f"arb_{status_fam}"] += 1
        stats[f"arbg_{status_gen}"] += 1

        rows.append({
            "contig": contig,
            "acvirus_family": fam, "family_confidence": call.get("Family_Confidence", ""),
            "acvirus_genus": gen, "genus_confidence": gconf,
            "acvirus_species": acv_sp, "species_confidence": call.get("Species_Confidence", ""),
            "best_species": best_sp, "best_species_identity": round(best_id, 1),
            "family_identity": round(fam_id, 1), "genus_identity": round(gen_id, 1),
            "species_cut": cut, "species_cut_confidence": conf, "species_cut_source": source,
            "species_verdict": verdict, "species_flag": flag,
            "hmm_score": hmm_score, "hmm_cutoff": hmm_thr, "hmm_support": support,
            "hmm_suggested_genus": sug_genus, "hmm_suggested_norm": sug_norm,
            "hmm_suggested_tier": sug_tier, "hmm_override": override,
            "family_calibrated_p": fam_p, "genus_calibrated_p": gen_p,
            "ours_family": o_fam, "ours_genus": o_gen,
            "final_family": final_fam, "final_genus": final_gen,
            "arbitration_family": status_fam, "arbitration_genus": status_gen,
            "near_duplicate": near_dup,
        })

    fields = list(rows[0].keys()) if rows else ["contig"]
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t")
        w.writeheader()
        w.writerows(rows)

    print(f"contigs {len(rows)}  " + "  ".join(f"{k}={v}" for k, v in stats.most_common()))
    print("->", args.out)


if __name__ == "__main__":
    main()
