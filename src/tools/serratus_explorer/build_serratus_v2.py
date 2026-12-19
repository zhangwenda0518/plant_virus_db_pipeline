# -*- coding: utf-8 -*-
"""
build_serratus_v2.py — 构建 Serratus 模块 v2 SQLite（STAT 式信息架构的数据层）

输入（全部为项目已冻结产物）:
  serratus.db                                    原有模块 26 候选库（325,249 行）
  ../_serratus_ov_compare_20261031/fam42_final_20261031.csv   42 科口径 × Serratus/OpenVirome
  ../serratus_42fam/meta_recheck/v4_pass_contigs.tsv          门1-4 最终通过 contig（10,452）
  ../serratus_42fam/meta_recheck/plant_sample_contigs_v4.tsv  明确植物样本 contig（39,944）
  ../serratus_42fam/OTU_MASTER_TABLE_v4.tsv                   OTU 主表（9,048）
  ../serratus_42fam/all_tier_contigs.tsv                      分层 contig（17,911）
  ../plant_virus_families_classified.tsv                      科 × 核酸类型（RNA/DNA/Viroid）
  ../serratus_42fam/runs_meta.tsv                             run 元数据（156,233）

输出: serratus_v2.db
"""
import csv
import os
import shutil
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
SERRATUS_DATA_DIR = os.path.normpath(os.path.join(HERE, "..", "..", "..", "data", "modules", "serratus_explorer"))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
SRC_DB = os.path.join(SERRATUS_DATA_DIR, "serratus.db")
OUT_DB = os.path.join(SERRATUS_DATA_DIR, "serratus_v2.db")

P_CMP = os.path.join(ROOT, "_serratus_ov_compare_20261031", "fam42_final_20261031.csv")
P_V4 = os.path.join(ROOT, "serratus_42fam", "meta_recheck", "v4_pass_contigs.tsv")
P_PLANT = os.path.join(ROOT, "serratus_42fam", "meta_recheck", "plant_sample_contigs_v4.tsv")
P_OTU = os.path.join(ROOT, "serratus_42fam", "OTU_MASTER_TABLE_v4.tsv")
P_TIER = os.path.join(ROOT, "serratus_42fam", "all_tier_contigs.tsv")
P_FAMCLS = os.path.join(ROOT, "plant_virus_families_classified.tsv")
P_RUNMETA = os.path.join(ROOT, "serratus_42fam", "runs_meta.tsv")
P_OTU_REPS = os.path.join(HERE, "work", "sv_otu_reps.fa")
P_LOGAN_HAVE = os.path.join(HERE, "work", "logan_have_accs.txt")

DDL = """
DROP TABLE IF EXISTS sv_family;
CREATE TABLE sv_family (
  family TEXT PRIMARY KEY,
  category TEXT,            -- RNA / DNA / Viroid / Satellite
  rdrp INTEGER,             -- 1 = RdRP 可检出
  serr_status TEXT,
  serr_runs INTEGER,
  known_ge90 INTEGER,
  novel_45_90 INTEGER,
  ov_status TEXT,
  ov_runs INTEGER,
  both_runs INTEGER,
  only_serr INTEGER,
  only_ov INTEGER,
  plant_runs INTEGER,       -- 明确植物样本 run（v4 门3）
  plant_contigs INTEGER,    -- 明确植物样本 contig（v4 门3）
  v4_contigs INTEGER,       -- 门1-4 最终通过 contig
  v4_otus INTEGER,          -- 分科 90% 聚类 OTU（全部簇）
  v4_otus_keep INTEGER      -- 严格保留 OTU（scope2 LIKE 'KEEP%'）
);
CREATE INDEX ix_svf_cat ON sv_family(category);

DROP TABLE IF EXISTS sv_otu;
CREATE TABLE sv_otu (
  otu INTEGER, best_contig TEXT, best_len INTEGER, best_depth REAL, best_run TEXT,
  n_contigs INTEGER, n_runs INTEGER, member_families TEXT, consensus_family TEXT,
  fam_methods INTEGER, genus_state TEXT, host_labels TEXT, scope2 TEXT, in_v3 TEXT
);
CREATE INDEX ix_otu_fam ON sv_otu(consensus_family);
CREATE INDEX ix_otu_scope ON sv_otu(scope2);

DROP TABLE IF EXISTS sv_contig;
CREATE TABLE sv_contig (
  contig TEXT, run TEXT, length INTEGER, depth REAL, family TEXT,
  gclass TEXT, host_label TEXT, pass_reason TEXT, source TEXT
);
CREATE INDEX ix_ctg_fam ON sv_contig(family);
CREATE INDEX ix_ctg_run ON sv_contig(run);

DROP TABLE IF EXISTS sv_plant_contig;
CREATE TABLE sv_plant_contig (
  contig TEXT, run TEXT, length INTEGER, depth REAL, family TEXT, gclass TEXT, host_label TEXT
);
CREATE INDEX ix_pc_fam ON sv_plant_contig(family);

DROP TABLE IF EXISTS sv_tier;
CREATE TABLE sv_tier (contig TEXT, run TEXT, length INTEGER, depth REAL, tier TEXT);
CREATE INDEX ix_tier ON sv_tier(tier);

DROP TABLE IF EXISTS sv_run_meta;
CREATE TABLE sv_run_meta (acc TEXT PRIMARY KEY, organism TEXT, country TEXT, sdate TEXT, assay TEXT);
CREATE INDEX ix_rm_cty ON sv_run_meta(country);

DROP TABLE IF EXISTS sv_compare;
CREATE TABLE sv_compare (
  family TEXT PRIMARY KEY, serr_status TEXT, serr_runs INTEGER, serr_known_ge90 INTEGER,
  serr_novel_45_90 INTEGER, ov_status TEXT, ov_runs INTEGER, both_runs INTEGER,
  only_serr INTEGER, only_ov INTEGER
);

DROP TABLE IF EXISTS sv_meta;
CREATE TABLE sv_meta (k TEXT PRIMARY KEY, v TEXT);

DROP TABLE IF EXISTS sv_otu_seq;
CREATE TABLE sv_otu_seq (
  contig TEXT PRIMARY KEY, otu INTEGER, family TEXT, length INTEGER, seq TEXT
);
CREATE INDEX ix_otuseq_otu ON sv_otu_seq(otu);

"""


def read_tsv(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_csv(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        return list(csv.DictReader(f))


def n(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def main():
    if not os.path.exists(SRC_DB):
        raise SystemExit("missing base db: " + SRC_DB)
    if os.path.exists(OUT_DB):
        os.remove(OUT_DB)
    shutil.copy2(SRC_DB, OUT_DB)
    db = sqlite3.connect(OUT_DB)
    db.executescript(DDL)
    # candidates.logan 列（幂等）
    cols = [r[1] for r in db.execute("PRAGMA table_info(candidates)")]
    if "logan" not in cols:
        db.execute("ALTER TABLE candidates ADD COLUMN logan INTEGER DEFAULT 0")
    db.execute("CREATE INDEX IF NOT EXISTS ix_cand_logan ON candidates(logan)")

    # ---- 42 科对比表 ----
    cmp_rows = read_csv(P_CMP)
    cmp_by_fam = {r["family"]: r for r in cmp_rows}
    for r in cmp_rows:
        db.execute(
            "INSERT OR REPLACE INTO sv_compare VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r["family"], r.get("serr_status", ""), n(r.get("serr_runs")),
             n(r.get("serr_known_ge90")), n(r.get("serr_novel_45_90")),
             r.get("ov_status", ""), n(r.get("ov_runs")), n(r.get("both")),
             n(r.get("only_serr")), n(r.get("only_ov"))))

    # ---- 科 × 核酸类型 ----
    fam_cls = {}
    for r in read_tsv(P_FAMCLS):
        fam_cls[r["family"]] = r.get("category", "")

    # ---- v4 通过 contig / 植物样本 contig / OTU 聚合 ----
    v4_by_fam, pl_by_fam, pl_runs_by_fam = {}, {}, {}
    for r in read_tsv(P_V4):
        fam = r.get("family") or "(unassigned)"
        v4_by_fam[fam] = v4_by_fam.get(fam, 0) + 1
    plant_contigs = read_tsv(P_PLANT)
    runs_by_fam = {}
    for r in plant_contigs:
        fam = r.get("family") or "(unassigned)"
        pl_by_fam[fam] = pl_by_fam.get(fam, 0) + 1
        runs_by_fam.setdefault(fam, set()).add(r.get("SRA") or "")
    for fam, s in runs_by_fam.items():
        pl_runs_by_fam[fam] = len([x for x in s if x])
    otu_by_fam, otu_keep_by_fam = {}, {}
    for r in read_tsv(P_OTU):
        fam = r.get("consensus_family") or "(unassigned)"
        otu_by_fam[fam] = otu_by_fam.get(fam, 0) + 1
        if (r.get("scope2") or "").startswith("KEEP"):
            otu_keep_by_fam[fam] = otu_keep_by_fam.get(fam, 0) + 1

    # ---- sv_family ----
    all_fams = sorted(set(list(cmp_by_fam) + list(v4_by_fam) + list(pl_by_fam) + list(otu_by_fam)))
    for fam in all_fams:
        c = cmp_by_fam.get(fam, {})
        cat = fam_cls.get(fam, "")
        rdrp = 1 if n(c.get("serr_runs")) > 0 else 0
        db.execute(
            "INSERT OR REPLACE INTO sv_family VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fam, cat, rdrp, c.get("serr_status", ""), n(c.get("serr_runs")),
             n(c.get("serr_known_ge90")), n(c.get("serr_novel_45_90")),
             c.get("ov_status", ""), n(c.get("ov_runs")), n(c.get("both")),
             n(c.get("only_serr")), n(c.get("only_ov")),
             pl_runs_by_fam.get(fam, 0), pl_by_fam.get(fam, 0),
             v4_by_fam.get(fam, 0), otu_by_fam.get(fam, 0),
             otu_keep_by_fam.get(fam, 0)))

    # ---- sv_otu ----
    for r in read_tsv(P_OTU):
        db.execute(
            "INSERT INTO sv_otu VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n(r.get("otu")), r.get("best_contig"), n(r.get("best_len")),
             float(r.get("best_depth") or 0), r.get("best_run"), n(r.get("n_contigs")),
             n(r.get("n_runs")), r.get("member_families"), r.get("consensus_family"),
             n(r.get("fam_methods")), r.get("genus_state"), r.get("host_labels"),
             r.get("scope2"), r.get("in_v3")))

    # ---- sv_contig (v4 pass) ----
    for r in read_tsv(P_V4):
        db.execute(
            "INSERT INTO sv_contig VALUES (?,?,?,?,?,?,?,?,?)",
            (r.get("Contig"), r.get("SRA"), n(r.get("Length")), float(r.get("Depth") or 0),
             r.get("family"), r.get("gclass"), r.get("host_label"),
             r.get("pass_reason"), r.get("source")))

    # ---- sv_plant_contig ----
    for r in plant_contigs:
        db.execute(
            "INSERT INTO sv_plant_contig VALUES (?,?,?,?,?,?,?)",
            (r.get("Contig"), r.get("SRA"), n(r.get("Length")), float(r.get("Depth") or 0),
             r.get("family"), r.get("gclass"), r.get("host_label")))

    # ---- sv_tier ----
    for r in read_tsv(P_TIER):
        db.execute("INSERT INTO sv_tier VALUES (?,?,?,?,?)",
                   (r.get("contig"), r.get("run"), n(r.get("length")),
                    float(r.get("depth") or 0), r.get("tier")))

    # ---- sv_run_meta ----
    with open(P_RUNMETA, encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 5 or not p[0]:
                continue
            db.execute("INSERT OR IGNORE INTO sv_run_meta VALUES (?,?,?,?,?)",
                       (p[0], p[1], p[2], p[3], p[4]))

    # ---- sv_meta ----
    meta = {
        "build_time": "2026-11-29",
        "data_source": "Serratus RdRP v230110 + 本项目 Explorer 重拉(identity>=45,score>=10) + LOGAN v1.2",
        "pipeline": "门3 明确植物样本 -> 门1 植物病毒科 -> 门2 植物病毒属(12 纯科例外) -> 门4 分科 cd-hit-est 0.9",
        "candidates": str(db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]),
        "families_total": "42",
        "families_rdrp_detectable": str(db.execute(
            "SELECT COUNT(*) FROM sv_family WHERE rdrp=1").fetchone()[0]),
        "plant_sample_contigs": str(len(plant_contigs)),
        "v4_pass_contigs": str(sum(v4_by_fam.values())),
        "v4_otus": str(db.execute("SELECT COUNT(*) FROM sv_otu").fetchone()[0]),
        "plant_host_species": str(db.execute("SELECT COUNT(*) FROM plant_host").fetchone()[0]),
        "threshold_material_spots": "1000",
        "threshold_standard_spots": "10",
        "threshold_stringent_spots": "100",
        "note_dna_blind": "RdRP 法对 DNA 病毒/类病毒设计性盲区（11 科），需 STAT/Kraken2 补位",
    }
    # ---- sv_otu_seq（代表 contig 序列）----
    if os.path.exists(P_OTU_REPS):
        otu_of = {}
        for r in read_tsv(P_OTU) if P_OTU else []:
            pass
        otu_map = {r["best_contig"]: (r.get("otu"), r.get("consensus_family")) for r in read_tsv(P_OTU)}
        cur_head, seqs = None, []
        nseq = 0
        with open(P_OTU_REPS, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\n")
                if line.startswith(">"):
                    if cur_head:
                        otu, fam = otu_map.get(cur_head, (None, ""))
                        seq = "".join(seqs)
                        db.execute("INSERT OR REPLACE INTO sv_otu_seq VALUES (?,?,?,?,?)",
                                   (cur_head, n(otu) if otu is not None else None, fam, len(seq), seq))
                        nseq += 1
                    cur_head, seqs = line[1:].strip(), []
                else:
                    seqs.append(line.strip())
        if cur_head:
            otu, fam = otu_map.get(cur_head, (None, ""))
            seq = "".join(seqs)
            db.execute("INSERT OR REPLACE INTO sv_otu_seq VALUES (?,?,?,?,?)",
                       (cur_head, n(otu) if otu is not None else None, fam, len(seq), seq))
            nseq += 1
        print("  sv_otu_seq loaded:", nseq)

    # ---- candidates.logan 覆盖标记 ----
    if os.path.exists(P_LOGAN_HAVE):
        accs = [l.strip() for l in open(P_LOGAN_HAVE, encoding="utf-8") if l.strip()]
        db.executemany("UPDATE candidates SET logan=1 WHERE run_id=?", [(a,) for a in accs])
        print("  logan coverage tagged:", db.execute(
            "SELECT COUNT(*) FROM candidates WHERE logan=1").fetchone()[0], "candidate rows")

    db.executemany("INSERT OR REPLACE INTO sv_meta VALUES (?,?)", list(meta.items()))
    db.commit()

    print("=== serratus_v2.db built ===")
    for t in ("candidates", "plant_host", "sv_family", "sv_compare", "sv_otu",
              "sv_contig", "sv_plant_contig", "sv_tier", "sv_run_meta", "sv_meta",
              "sv_otu_seq"):
        print(f"  {t:18s} {db.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]:>9,}")
    print("\n=== by category ===")
    for row in db.execute("SELECT category, COUNT(*), SUM(rdrp) FROM sv_family GROUP BY category ORDER BY 2 DESC"):
        print("  %-10s n=%d rdrp=%s" % row)
    print("\n=== top 8 families by plant contigs ===")
    print("  keep OTU total: %d" % db.execute("SELECT SUM(v4_otus_keep) FROM sv_family").fetchone()[0])
    for row in db.execute("SELECT family, plant_runs, plant_contigs, v4_contigs, v4_otus, v4_otus_keep FROM sv_family ORDER BY v4_contigs DESC LIMIT 8"):
        print("  %-20s runs=%-7d plant_ctg=%-7d v4=%-6d otu=%-6d keep=%d" % row)
    db.close()


if __name__ == "__main__":
    main()
