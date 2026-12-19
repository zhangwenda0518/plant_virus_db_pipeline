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
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
SRC_DB = os.path.join(HERE, "serratus.db")
OUT_DB = os.path.join(HERE, "serratus_v2.db")

P_CMP = os.path.join(ROOT, "_serratus_ov_compare_20261031", "fam42_final_20261031.csv")
P_V4 = os.path.join(ROOT, "serratus_42fam", "meta_recheck", "v4_pass_contigs.tsv")
P_PLANT = os.path.join(ROOT, "serratus_42fam", "meta_recheck", "plant_sample_contigs_v4.tsv")
P_OTU = os.path.join(ROOT, "serratus_42fam", "OTU_MASTER_TABLE_v4.tsv")
P_TIER = os.path.join(ROOT, "serratus_42fam", "all_tier_contigs.tsv")
P_FAMCLS = os.path.join(ROOT, "plant_virus_families_classified.tsv")
P_RUNMETA = os.path.join(ROOT, "serratus_42fam", "runs_meta.tsv")
P_OTU_REPS = os.path.join(HERE, "work", "sv_otu_reps.fa")
P_LOGAN_HAVE = os.path.join(HERE, "work", "logan_have_accs.txt")
P_LOGAN_246 = os.path.join(ROOT, "serratus_42fam", "serratus2791_246.tsv")
P_LOGAN_241 = os.path.join(ROOT, "serratus_42fam", "serratus2791_241.tsv")
P_TAX = os.path.join(ROOT, "serratus_42fam", "otu_taxonomy_anchored.tsv")
P_VMR_GENUS = os.path.join(ROOT, "serratus_42fam", "plant_virus_genera_vmr.tsv")
P_GENUS_VOTES = os.path.join(HERE, "work", "genus_votes.tsv")
P_GENUS_V280 = os.path.join(HERE, "work", "genus_v280.tsv")
P_GENUS_MERGED = os.path.join(HERE, "work", "genus_merged.tsv")
P_HOSTFULL = os.path.join(ROOT, "serratus_42fam", "plant_host_full.tsv")
P_FAM42 = os.path.join(ROOT, "_serratus_ov_compare_20261031", "fam42_final_20261031.csv")
P_BLACK = os.path.join(ROOT, "plant_mining_results", "00_data", "02_references",
                       "genus_blacklist", "blacklist_344_genera.csv")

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
  v4_otus_keep INTEGER,     -- 严格保留 OTU（scope2 LIKE 'KEEP%'）
  plant_family INTEGER      -- 1 = 42 科口径内
);
CREATE INDEX ix_svf_cat ON sv_family(category);

DROP TABLE IF EXISTS sv_otu;
CREATE TABLE sv_otu (
  otu INTEGER, best_contig TEXT, best_len INTEGER, best_depth REAL, best_run TEXT,
  n_contigs INTEGER, n_runs INTEGER, member_families TEXT, consensus_family TEXT,
  fam_methods INTEGER, genus_state TEXT, host_labels TEXT, scope2 TEXT, in_v3 TEXT,
  genus TEXT, genus_n INTEGER, genus_methods TEXT, genus_src TEXT,
  genus_v280 TEXT, genus_v280_n INTEGER, genus_v280_methods TEXT,
  genus_merged TEXT, genus_merged_n INTEGER, genus_merged_methods TEXT,
  plant_family INTEGER, blacklisted INTEGER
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

-- 性能索引（v2.1）
CREATE INDEX IF NOT EXISTS ix_c_score_reads ON candidates(score DESC, n_reads DESC);
CREATE INDEX IF NOT EXISTS ix_c_family ON candidates(family);
CREATE INDEX IF NOT EXISTS ix_c_window ON candidates(window);
CREATE INDEX IF NOT EXISTS ix_c_host ON candidates(host_label);
CREATE INDEX IF NOT EXISTS ix_c_country ON candidates(country);
CREATE INDEX IF NOT EXISTS ix_c_org ON candidates(organism);
CREATE INDEX IF NOT EXISTS ix_c_fw ON candidates(family, window);
CREATE INDEX IF NOT EXISTS ix_otu_bestlen ON sv_otu(best_len DESC);
CREATE INDEX IF NOT EXISTS ix_otu_gs ON sv_otu(genus_state, consensus_family);
CREATE INDEX IF NOT EXISTS ix_pc_len ON sv_plant_contig(length DESC);

-- 预聚合（无筛选时秒回）
DROP TABLE IF EXISTS sv_logan;
CREATE TABLE sv_logan (acc TEXT PRIMARY KEY, half TEXT, status TEXT);
CREATE INDEX IF NOT EXISTS ix_svl_half ON sv_logan(half, status);

DROP TABLE IF EXISTS agg_overview;
CREATE TABLE agg_overview AS
  SELECT family, window, COUNT(*) n,
    SUM(CASE WHEN host_label='plants' OR plant_exact=1 THEN 1 ELSE 0 END) plant,
    SUM(CASE WHEN host_label='insects' THEN 1 ELSE 0 END) insect,
    SUM(CASE WHEN host_label='fungi' THEN 1 ELSE 0 END) fungi,
    SUM(CASE WHEN host_label='animals' THEN 1 ELSE 0 END) animal,
    SUM(CASE WHEN host_label='env_metagenome' THEN 1 ELSE 0 END) env
  FROM candidates WHERE plant_family=1 AND weak=0 GROUP BY family, window;

DROP TABLE IF EXISTS agg_host;
CREATE TABLE agg_host AS
  SELECT organism, COUNT(DISTINCT run_id) runs, COUNT(*) cand
  FROM candidates WHERE plant_family=1 AND weak=0 GROUP BY organism;
CREATE INDEX IF NOT EXISTS ix_aggh ON agg_host(cand DESC);

DROP TABLE IF EXISTS agg_country;
CREATE TABLE agg_country AS
  SELECT country, COUNT(DISTINCT run_id) runs, COUNT(*) cand
  FROM candidates WHERE plant_family=1 AND weak=0 GROUP BY country;
CREATE INDEX IF NOT EXISTS ix_aggc ON agg_country(cand DESC);

DROP TABLE IF EXISTS sv_genus;
CREATE TABLE sv_genus (
  genus TEXT, family TEXT, otus INTEGER, contigs INTEGER, runs INTEGER,
  max_len INTEGER, avg_len INTEGER, n_multi INTEGER, PRIMARY KEY(genus, family)
);

DROP TABLE IF EXISTS sv_genus_v280;
CREATE TABLE sv_genus_v280 (
  genus TEXT, family TEXT, otus INTEGER, contigs INTEGER, runs INTEGER,
  max_len INTEGER, avg_len INTEGER, n_multi INTEGER, PRIMARY KEY(genus, family)
);

DROP TABLE IF EXISTS sv_genus_merged;
CREATE TABLE sv_genus_merged (
  genus TEXT, family TEXT, otus INTEGER, contigs INTEGER, runs INTEGER,
  max_len INTEGER, avg_len INTEGER, n_multi INTEGER, PRIMARY KEY(genus, family)
);

DROP TABLE IF EXISTS sv_genus_union;
CREATE TABLE sv_genus_union (
  genus TEXT, family TEXT, otus INTEGER, n_multi INTEGER, n_orig INTEGER,
  contigs INTEGER, runs INTEGER, max_len INTEGER, avg_len INTEGER,
  PRIMARY KEY(genus, family)
);

DROP TABLE IF EXISTS sv_cov;
CREATE TABLE sv_cov (
  run TEXT, family TEXT, score REAL, identity REAL, n_reads INTEGER,
  depth REAL, aligned_len INTEGER, bins TEXT, PRIMARY KEY(run, family)
);
CREATE INDEX IF NOT EXISTS ix_cov_fam ON sv_cov(family, score DESC);

DROP TABLE IF EXISTS sv_novelty;
CREATE TABLE sv_novelty (
  otu INTEGER PRIMARY KEY, family TEXT, genus TEXT, level TEXT, identity REAL,
  best_len INTEGER, n_contigs INTEGER, n_runs INTEGER, host_labels TEXT
);
CREATE INDEX IF NOT EXISTS ix_nov_level ON sv_novelty(level);
CREATE INDEX IF NOT EXISTS ix_nov_fam ON sv_novelty(family);

DROP TABLE IF EXISTS sv_host;
CREATE TABLE sv_host AS
  SELECT organism, MAX(genus) genus, MAX(family) family, MAX(rank_order) rank_order,
         MAX(n_runs) n_runs, MAX(n_cand) n_cand
  FROM plant_host WHERE organism != ''
  GROUP BY organism;
CREATE INDEX IF NOT EXISTS ix_host_fam ON sv_host(family);
CREATE INDEX IF NOT EXISTS ix_host_gen ON sv_host(family, genus);
CREATE INDEX IF NOT EXISTS ix_host_org ON sv_host(organism);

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
    # 植物病毒科（42 科）与属黑名单（提前加载，供 candidates 标记使用）
    PLANT_FAMS = {r["family"] for r in read_csv(P_FAM42)
                  if r.get("family") and "(" not in r["family"]}
    BLACK = set()
    if os.path.exists(P_BLACK):
        for r in read_csv(P_BLACK):
            g = (r.get("Genus") or "").strip()
            if g:
                BLACK.add(g.lower())
    # candidates.plant_family 必须在 DDL 建聚合表之前就位
    _cols0 = [r[1] for r in db.execute("PRAGMA table_info(candidates)")]
    if "plant_family" not in _cols0:
        db.execute("ALTER TABLE candidates ADD COLUMN plant_family INTEGER DEFAULT 0")
    db.execute("UPDATE candidates SET plant_family=CASE WHEN family IN (%s) THEN 1 ELSE 0 END"
               % ",".join("?" * len(PLANT_FAMS)), list(PLANT_FAMS))

    # ---- 弱信号（score 10-49）导入：默认不展示，weak=1 ----
    if "weak" not in [r[1] for r in db.execute("PRAGMA table_info(candidates)")]:
        db.execute("ALTER TABLE candidates ADD COLUMN weak INTEGER DEFAULT 0")
    db.execute("UPDATE candidates SET weak=0")
    _rmeta = {}
    if os.path.exists(P_RUNMETA):
        for _line in open(P_RUNMETA, encoding="utf-8", errors="replace"):
            _p = _line.rstrip("\n").split("\t")
            if len(_p) >= 5 and _p[0]:
                _rmeta[_p[0]] = (_p[1], _p[2], _p[3], _p[4])
    _existing = {(a, b) for a, b in db.execute("SELECT run_id, family FROM candidates")}
    _nweak = 0
    _covdir2 = os.path.join(ROOT, "_serratus_ov_compare_20261031")
    import glob as _glob2
    for _fp in _glob2.glob(os.path.join(_covdir2, "serratus_*_rdrp.csv")):
        for _r in read_csv(_fp):
            _fam = _r.get("family_name", "")
            _run = _r.get("run_id", "")
            if not _fam or not _run or _fam not in PLANT_FAMS:
                continue
            try:
                _sc = float(_r.get("score") or 0)
            except ValueError:
                continue
            if _sc >= 50:
                continue
            if (_run, _fam) in _existing:
                continue
            _id = float(_r.get("percent_identity") or 0)
            _meta = _rmeta.get(_run, ("", "", "", ""))
            db.execute("INSERT INTO candidates (run_id, family, window, identity, score, n_reads,"
                       " depth, host_label, organism, plant_exact, country, release_date,"
                       " assay_type, plant_family, weak)"
                       " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,1)",
                       (_run, _fam, "90-100" if _id >= 90 else "45-89", _id, _sc,
                        n(_r.get("n_reads")), float(_r.get("depth") or 0), "unknown",
                        _meta[0], 0, _meta[1], _meta[2], _meta[3]))
            _nweak += 1
    db.execute("CREATE INDEX IF NOT EXISTS ix_cand_weak ON candidates(weak)")
    print("  weak candidates inserted:", _nweak)

    db.executescript(DDL)
    # candidates.logan 列（幂等）
    cols = [r[1] for r in db.execute("PRAGMA table_info(candidates)")]
    if "logan" not in cols:
        db.execute("ALTER TABLE candidates ADD COLUMN logan INTEGER DEFAULT 0")
    db.execute("CREATE INDEX IF NOT EXISTS ix_cand_logan ON candidates(logan)")
    _cols = [r[1] for r in db.execute("PRAGMA table_info(candidates)")]
    if "plant_family" not in _cols:
        db.execute("ALTER TABLE candidates ADD COLUMN plant_family INTEGER DEFAULT 0")
    db.execute("UPDATE candidates SET plant_family=0")
    db.execute("UPDATE candidates SET plant_family=1 WHERE family IN (%s)"
               % ",".join("?" * len(PLANT_FAMS)), list(PLANT_FAMS))
    db.execute("CREATE INDEX IF NOT EXISTS ix_cand_pf ON candidates(plant_family)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_cand_run ON candidates(run_id)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_otu_bestrun ON sv_otu(best_run)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_pc_run ON sv_plant_contig(run)")

    # ---- 植物病毒科（42 科口径）与属黑名单 ----
    PLANT_FAMS = {r["family"] for r in read_csv(P_FAM42)
                  if r.get("family") and "(" not in r["family"]}
    BLACK = set()
    if os.path.exists(P_BLACK):
        for r in read_csv(P_BLACK):
            g = (r.get("Genus") or "").strip()
            if g:
                BLACK.add(g.lower())
    print("  plant families:", len(PLANT_FAMS), "| blacklisted genera:", len(BLACK))
    _pf = list(PLANT_FAMS)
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
            "INSERT OR REPLACE INTO sv_family VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fam, cat, rdrp, c.get("serr_status", ""), n(c.get("serr_runs")),
             n(c.get("serr_known_ge90")), n(c.get("serr_novel_45_90")),
             c.get("ov_status", ""), n(c.get("ov_runs")), n(c.get("both")),
             n(c.get("only_serr")), n(c.get("only_ov")),
             pl_runs_by_fam.get(fam, 0), pl_by_fam.get(fam, 0),
             v4_by_fam.get(fam, 0), otu_by_fam.get(fam, 0),
             otu_keep_by_fam.get(fam, 0),
             1 if fam in PLANT_FAMS else 0))

    # ---- 属注释（otu_taxonomy_anchored.tsv：consensus_genus）----
    # 属注释 + 属-科一致性校验（VMR 植物病毒属表）；不一致或非植物属一律置空
    vmr_genus = {}
    if os.path.exists(P_VMR_GENUS):
        for r in read_tsv(P_VMR_GENUS):
            g = (r.get("genus") or "").strip()
            f = (r.get("family") or "").strip()
            if g:
                vmr_genus[g.lower()] = f.lower()
    def _norm_contig(c):
        return (c or "").replace(".micro.", "_").replace(".macro.", "_")

    # 多工具属共识（ACvirus/geNomad/MetaBuli/DIAMOND-LCA/MMseqs2）
    gvote = {}
    if os.path.exists(P_GENUS_VOTES):
        for r in read_tsv(P_GENUS_VOTES):
            c = r.get("contig_norm", "")
            if c:
                gvote[c] = (r.get("genus", ""), n(r.get("n_votes")), r.get("methods", ""))

    genus_of, g_ok = {}, 0
    if os.path.exists(P_TAX):
        for r in read_tsv(P_TAX):
            g0 = (r.get("consensus_genus") or "").strip().strip('"')
            if not g0 or g0 in ("unassigned", "NA", "None"):
                continue
            fam = (r.get("consensus_family") or "").strip().lower()
            bc = r.get("best_contig", "")
            gv = gvote.get(_norm_contig(bc))
            if gv and gv[1] >= 2 and vmr_genus.get(gv[0].lower()) == fam:
                genus_of[bc] = (gv[0], gv[1], gv[2], "vote")
            elif vmr_genus.get(g0.lower()) == fam:
                genus_of[bc] = (g0, 1, "priority(ACvirus>geNomad>MetaBuli>DIAMOND>MMseqs2)", "priority")
            else:
                continue
            g_ok += 1
    print("  genus: %d OTUs annotated (vote or verified priority)" % g_ok)

    # 直接按 contig 名匹配多工具属投票（覆盖未进入旧注释表的新簇）
    genus_direct = {}
    for bc, fam in [(r.get("best_contig", ""), (r.get("consensus_family") or "").strip().lower())
                    for r in read_tsv(P_OTU)]:
        if not bc:
            continue
        gv = gvote.get(_norm_contig(bc))
        if gv and vmr_genus.get(gv[0].lower()) == fam:
            genus_direct[bc] = (gv[0], gv[1], gv[2],
                                "vote" if gv[1] >= 2 else "priority")
    print("  genus direct-vote fallback: %d OTUs" % len(genus_direct))

    g280 = {}
    if os.path.exists(P_GENUS_V280):
        for r in read_tsv(P_GENUS_V280):
            c = r.get("contig", "")
            if c:
                g280[c] = (r.get("genus", ""), n(r.get("n_votes")), r.get("methods", ""))
        print("  genus v280 (280-server recheck): %d contigs" % len(g280))

    gmerged = {}
    if os.path.exists(P_GENUS_MERGED):
        for r in read_tsv(P_GENUS_MERGED):
            c = r.get("contig", "")
            if c:
                gmerged[c] = (r.get("genus", ""), n(r.get("n_votes")), r.get("methods", ""))
        print("  genus merged (ACvirus/MetaBuli/MMseqs2): %d contigs" % len(gmerged))

    def _vmg(bc, fam_lower):
        v = gmerged.get(_norm_contig(bc))
        if not v:
            return ("", 0, "")
        if vmr_genus.get(v[0].lower()) != fam_lower:
            return ("", 0, "")
        return v

    def _v280(bc, fam_lower):
        v = g280.get(bc)
        if not v:
            return ("", 0, "")
        if vmr_genus.get(v[0].lower()) != fam_lower:
            return ("", 0, "")
        return v

    # ---- sv_otu ----
    for r in read_tsv(P_OTU):
        db.execute(
            "INSERT INTO sv_otu VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n(r.get("otu")), r.get("best_contig"), n(r.get("best_len")),
             float(r.get("best_depth") or 0), r.get("best_run"), n(r.get("n_contigs")),
             n(r.get("n_runs")), r.get("member_families"), r.get("consensus_family"),
             n(r.get("fam_methods")), r.get("genus_state"), r.get("host_labels"),
             r.get("scope2"), r.get("in_v3"),
             (genus_of.get(r.get("best_contig", ""))
              or genus_direct.get(r.get("best_contig", ""), ("", 0, "", "")))[0],
             (genus_of.get(r.get("best_contig", ""))
              or genus_direct.get(r.get("best_contig", ""), ("", 0, "", "")))[1],
             (genus_of.get(r.get("best_contig", ""))
              or genus_direct.get(r.get("best_contig", ""), ("", 0, "", "")))[2],
             (genus_of.get(r.get("best_contig", ""))
              or genus_direct.get(r.get("best_contig", ""), ("", 0, "", "")))[3],
             _v280(r.get("best_contig", ""), (r.get("consensus_family") or "").strip().lower())[0],
             _v280(r.get("best_contig", ""), (r.get("consensus_family") or "").strip().lower())[1],
             _v280(r.get("best_contig", ""), (r.get("consensus_family") or "").strip().lower())[2],
             _vmg(r.get("best_contig", ""), (r.get("consensus_family") or "").strip().lower())[0],
             _vmg(r.get("best_contig", ""), (r.get("consensus_family") or "").strip().lower())[1],
             _vmg(r.get("best_contig", ""), (r.get("consensus_family") or "").strip().lower())[2],
             1 if (r.get("consensus_family") or "").strip() in PLANT_FAMS else 0,
             1 if (((genus_of.get(r.get("best_contig", ""), ("",))[0]
                     or genus_direct.get(r.get("best_contig", ""), ("",))[0]
                     or "").lower()) in BLACK) else 0))

    # ---- 发现分级（新颖度）：基于属注释 + 该 run 的最优 identity ----
    PURE12 = ("Aspiviridae", "Benyviridae", "Betaflexiviridae", "Bromoviridae",
              "Closteroviridae", "Fimoviridae", "Kitaviridae", "Potyviridae",
              "Secoviridae", "Tospoviridae", "Tymoviridae", "Virgaviridae")
    _idmap = {}
    for rid, fam2, idt in db.execute(
            "SELECT run_id, family, identity FROM candidates WHERE plant_family=1 AND weak=0"):
        k = (rid, fam2)
        if k not in _idmap or (idt or 0) > _idmap[k]:
            _idmap[k] = idt or 0
    for otu, br, fam2, gen, bl, nct, nrn, hl, pf2, blk in db.execute(
            "SELECT otu,best_run,consensus_family,genus_merged,best_len,n_contigs,"
            "n_runs,host_labels,plant_family,blacklisted FROM sv_otu"):
        if not pf2 or blk:
            continue
        idt = _idmap.get((br, fam2))
        if gen:
            lvl = "known" if (idt or 0) >= 90 else "new_species"
        elif fam2 in PURE12:
            lvl = "new_genus"
        else:
            lvl = "mixed_unassigned"
        db.execute("INSERT OR REPLACE INTO sv_novelty VALUES (?,?,?,?,?,?,?,?,?)",
                   (otu, fam2, gen or "", lvl, idt, bl, nct, nrn, hl or ""))

    # ---- sv_genus 聚合 ----
    db.execute("""INSERT INTO sv_genus
        SELECT genus, consensus_family, COUNT(*), SUM(n_contigs), SUM(n_runs),
               MAX(best_len), CAST(AVG(best_len) AS INTEGER),
               SUM(CASE WHEN genus_n >= 2 THEN 1 ELSE 0 END)
        FROM sv_otu WHERE genus != '' AND blacklisted=0 GROUP BY genus, consensus_family""")
    db.execute("""INSERT INTO sv_genus_merged
        SELECT genus_merged, consensus_family, COUNT(*), SUM(n_contigs), SUM(n_runs),
               MAX(best_len), CAST(AVG(best_len) AS INTEGER),
               SUM(CASE WHEN genus_merged_n >= 2 THEN 1 ELSE 0 END)
        FROM sv_otu WHERE genus_merged != '' AND blacklisted=0 GROUP BY genus_merged, consensus_family""")
    db.execute("""INSERT INTO sv_genus_v280
        SELECT genus_v280, consensus_family, COUNT(*), SUM(n_contigs), SUM(n_runs),
               MAX(best_len), CAST(AVG(best_len) AS INTEGER),
               SUM(CASE WHEN genus_v280_n >= 2 THEN 1 ELSE 0 END)
        FROM sv_otu WHERE genus_v280 != '' AND blacklisted=0 GROUP BY genus_v280, consensus_family""")
    db.execute("""INSERT INTO sv_genus_union
        SELECT COALESCE(NULLIF(genus,''), genus_v280) g, consensus_family, COUNT(*),
               SUM(CASE WHEN MAX(COALESCE(genus_n,0), COALESCE(genus_v280_n,0)) >= 2 THEN 1 ELSE 0 END),
               SUM(CASE WHEN genus != '' THEN 1 ELSE 0 END),
               SUM(n_contigs), SUM(n_runs), MAX(best_len), CAST(AVG(best_len) AS INTEGER)
        FROM sv_otu WHERE (genus != '' OR genus_v280 != '') AND blacklisted=0 GROUP BY g, consensus_family""")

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
        # 预生成全量代表序列 gz（供 /api/otu_all.fasta.gz 直接发送）
        import gzip
        import shutil as _sh
        import subprocess
        gzpath = os.path.join(HERE, "sv_otu_reps.fasta.gz")
        _plain = os.path.join(HERE, "sv_otu_reps.fasta")
        with open(_plain, "wt", encoding="utf-8", newline="\n") as gz:
            for r in db.execute("SELECT contig, otu, length, seq FROM sv_otu_seq "
                                "WHERE seq IS NOT NULL ORDER BY otu"):
                gz.write(">%s OTU=%s length=%s\n" % (r[0], r[1], r[2]))
                sq = r[3]
                gz.write("\n".join(sq[i:i + 70] for i in range(0, len(sq), 70)) + "\n")
        # pigz 优先（多线程），否则 gzip
        _pigz = _sh.which("pigz")
        if _pigz:
            subprocess.run([_pigz, "-9", "-p", "8", "-f", _plain], check=True)
        else:
            subprocess.run(["gzip", "-9", "-f", _plain], check=True)
        if os.path.exists(_plain + ".gz"):
            os.replace(_plain + ".gz", gzpath)
        print("  reps gz:", round(os.path.getsize(gzpath) / 1048576, 1), "MB",
              "| compressor:", "pigz" if _pigz else "gzip")

    # ---- sv_logan 资产台账（两半区计划 × 实存）----
    if os.path.exists(P_LOGAN_HAVE):
        have = set(l.strip() for l in open(P_LOGAN_HAVE, encoding="utf-8") if l.strip())
        for path, half in ((P_LOGAN_246, "246"), (P_LOGAN_241, "241")):
            if not os.path.exists(path):
                continue
            for line in open(path, encoding="utf-8"):
                a = line.strip().split("	")[0].strip()
                if not a:
                    continue
                db.execute("INSERT OR REPLACE INTO sv_logan VALUES (?,?,?)",
                           (a, half, "have" if a in have else "missing"))
        print("  sv_logan:", db.execute("SELECT COUNT(*) FROM sv_logan").fetchone()[0],
              "| have:", db.execute("SELECT COUNT(*) FROM sv_logan WHERE status='have'").fetchone()[0])

    # ---- candidates.logan 覆盖标记 ----
    if os.path.exists(P_LOGAN_HAVE):
        accs = [l.strip() for l in open(P_LOGAN_HAVE, encoding="utf-8") if l.strip()]
        db.executemany("UPDATE candidates SET logan=1 WHERE run_id=?", [(a,) for a in accs])
        print("  logan coverage tagged:", db.execute(
            "SELECT COUNT(*) FROM candidates WHERE logan=1").fetchone()[0], "candidate rows")

    # ---- sv_cov：Serratus 覆盖 bin（21 个科 CSV）----
    import glob as _glob
    _covdir = os.path.join(ROOT, "_serratus_ov_compare_20261031")
    _n_cov = 0
    for _fp in _glob.glob(os.path.join(_covdir, "serratus_*_rdrp.csv")):
        _best = {}
        try:
            for r in read_csv(_fp):
                run = r.get("run_id", "")
                fam = r.get("family_name", "")
                if not run or not fam or fam not in PLANT_FAMS:
                    continue
                sc = float(r.get("score") or 0)
                k = (run, fam)
                if k not in _best or sc > _best[k][0]:
                    _best[k] = (sc, float(r.get("percent_identity") or 0),
                                n(r.get("n_reads")), float(r.get("depth") or 0),
                                n(r.get("aligned_length")), r.get("coverage_bins", ""))
        except Exception as e:
            print("  cov csv skip", _fp, e)
            continue
        for (run, fam), (sc, ident, nr, dep, al, bins) in _best.items():
            db.execute("INSERT OR REPLACE INTO sv_cov VALUES (?,?,?,?,?,?,?,?)",
                       (run, fam, sc, ident, nr, dep, al, bins))
            _n_cov += 1
    print("  sv_cov rows:", _n_cov)

    # ---- sv_sample（样本聚合 + STAT 式信号分级）----
    import collections as _col
    host_lin = {}
    if os.path.exists(P_HOSTFULL):
        for r in read_tsv(P_HOSTFULL):
            host_lin[(r.get("organism") or "").strip()] = (
                (r.get("genus") or "").strip(), (r.get("family") or "").strip(),
                (r.get("order") or "").strip())

    _FUNGAL = ("Mitoviridae", "Narnaviridae", "Totiviridae", "Chrysoviridae")
    agg = {}
    for run_id, fam, win, ident, score in db.execute(
            "SELECT run_id, family, window, identity, score FROM candidates "
            "WHERE plant_family=1 AND weak=0"):
        d = agg.get(run_id)
        if d is None:
            d = agg[run_id] = {"fams": _col.Counter(), "maxid": 0.0,
                               "maxscore": 0.0, "novel": 0, "known": 0}
        d["fams"][fam] += 1
        d["maxid"] = max(d["maxid"], float(ident or 0))
        d["maxscore"] = max(d["maxscore"], float(score or 0))
        if win == "45-89":
            d["novel"] += 1
        else:
            d["known"] += 1

    db.executescript("DROP TABLE IF EXISTS sv_sample;"
                     "CREATE TABLE sv_sample (acc TEXT PRIMARY KEY, organism TEXT, host_genus TEXT,"
                     " host_family TEXT, country TEXT, sdate TEXT, assay TEXT, contigs INTEGER,"
                     " otus INTEGER, cands INTEGER, logan INTEGER, n_families INTEGER,"
                     " max_identity REAL, max_score REAL, novel_n INTEGER, known_n INTEGER,"
                     " top_families TEXT, tier TEXT);")
    base = db.execute("""
        SELECT p.run acc, rm.organism, rm.country, rm.sdate, rm.assay, p.contigs,
               COALESCE(o.otus,0) otus, COALESCE(c.cands,0) cands, COALESCE(c.logan,0) logan
        FROM (SELECT run, COUNT(*) contigs FROM sv_plant_contig WHERE run != '' GROUP BY run) p
        LEFT JOIN sv_run_meta rm ON rm.acc = p.run
        LEFT JOIN (SELECT best_run, COUNT(*) otus FROM sv_otu WHERE best_run != '' GROUP BY best_run) o
          ON o.best_run = p.run
        LEFT JOIN (SELECT run_id, COUNT(*) cands, MAX(logan) logan FROM candidates GROUP BY run_id) c
          ON c.run_id = p.run""").fetchall()
    for acc, org, cty, sd, assay, nctg, notu, ncand, logan in base:
        d = agg.get(acc, {"fams": _col.Counter(), "maxid": 0.0, "maxscore": 0.0,
                          "novel": 0, "known": 0})
        g, f, _o = host_lin.get((org or "").strip(), ("", "", ""))
        top = ",".join(k for k, _ in d["fams"].most_common(3))
        if d["novel"] >= 5 and d["maxscore"] >= 100 and (nctg or 0) >= 2:
            tier = "A"
        elif d["novel"] >= 1:
            tier = "B"
        elif d["known"] >= 1 and d["maxscore"] >= 100:
            tier = "C"
        elif d["known"] >= 1:
            tier = "D"
        else:
            tier = "E"
        db.execute("INSERT OR REPLACE INTO sv_sample VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (acc, org, g, f, cty, sd, assay, nctg, notu, ncand, logan,
                    len(d["fams"]), d["maxid"], d["maxscore"], d["novel"], d["known"], top, tier))
    db.execute("CREATE INDEX IF NOT EXISTS ix_sample_tier ON sv_sample(tier)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_sample_ctg ON sv_sample(contigs DESC)")

    # ---- novel 基线数预计算（消除冷启动聚合）----
    PURE = ("Aspiviridae", "Benyviridae", "Betaflexiviridae", "Bromoviridae",
            "Closteroviridae", "Fimoviridae", "Kitaviridae", "Potyviridae",
            "Secoviridae", "Tospoviridae", "Tymoviridae", "Virgaviridae")
    ph = ",".join("?" * len(PURE))
    TIER = ("CASE WHEN best_len>=2000 AND n_contigs>=2 THEN 'A' "
            "WHEN best_len>=1500 THEN 'B' WHEN best_len>=1000 THEN 'C' ELSE 'D' END")
    try:
        trs = db.execute("SELECT " + TIER + " t, COUNT(*) FROM sv_otu WHERE genus_state='genus_unassigned' "
                         "AND consensus_family IN (" + ph + ") GROUP BY t", PURE).fetchall()
        meta["novel_tiers"] = ",".join("%s:%d" % (t, n) for t, n in trs)
        meta["novel_nfams"] = str(db.execute(
            "SELECT COUNT(DISTINCT consensus_family) FROM sv_otu WHERE genus_state='genus_unassigned' "
            "AND consensus_family IN (" + ph + ")", PURE).fetchone()[0])
        meta["novel_band_all"] = str(db.execute(
            "SELECT COUNT(*) FROM candidates WHERE window='45-89'").fetchone()[0])
        meta["novel_band_plant"] = str(db.execute(
            "SELECT COUNT(*) FROM candidates WHERE window='45-89' "
            "AND (host_label='plants' OR plant_exact=1)").fetchone()[0])
        meta["novel_v4_un"] = str(db.execute(
            "SELECT COUNT(*) FROM sv_contig WHERE pass_reason='pure_family_genus_unassigned'").fetchone()[0])
        yrs = db.execute("SELECT substr(release_date,1,4) y, COUNT(*) FROM candidates "
                         "WHERE window='45-89' AND (host_label='plants' OR plant_exact=1) "
                         "AND release_date >= '2005' GROUP BY y ORDER BY y").fetchall()
        meta["novel_years"] = ",".join("%s:%d" % (y, n) for y, n in yrs)
    except Exception as e:
        print("  novel precompute skipped:", e)

    # 未定原因分解
    try:
        tax_bc = {r.get("best_contig", "") for r in read_tsv(P_TAX)} if os.path.exists(P_TAX) else set()
        tax_gen = {}
        if os.path.exists(P_TAX):
            for r in read_tsv(P_TAX):
                g0 = (r.get("consensus_genus") or "").strip().strip('"')
                tax_gen[r.get("best_contig", "")] = g0
        no_pipe = no_call = mismatch = other = 0
        for otu, bc, fam, gen in db.execute(
                "SELECT otu, best_contig, consensus_family, genus FROM sv_otu"):
            if gen:
                continue
            if bc not in tax_bc:
                no_pipe += 1
            elif not tax_gen.get(bc) or tax_gen.get(bc) in ("NA", "None", "unassigned"):
                no_call += 1
            else:
                mismatch += 1
        # 合并视图（原始 + 280）口径下的未定原因
        up = uc = um = 0
        for otu, bc, fam, g1, g2 in db.execute(
                "SELECT otu, best_contig, consensus_family, genus, genus_v280 FROM sv_otu"):
            if g1 or g2:
                continue
            in_tax = bc in tax_bc
            has_v = bc in g280
            if not in_tax and not has_v:
                up += 1
            elif in_tax and not tax_gen.get(bc) and not has_v:
                uc += 1
            else:
                um += 1
        meta["unassigned_union_total"] = str(up + uc + um)
        meta["unassigned_union_no_pipeline"] = str(up)
        meta["unassigned_union_tools_family_only"] = str(uc)
        meta["unassigned_union_family_mismatch"] = str(um)

        # 合并（三工具）口径未定原因
        mn = mm = 0
        for otu, bc, fam, gm in db.execute(
                "SELECT otu, best_contig, consensus_family, genus_merged FROM sv_otu"):
            if gm:
                continue
            v = gmerged.get(_norm_contig(bc))
            if v and vmr_genus.get(v[0].lower()) != (fam or '').strip().lower():
                mm += 1
            else:
                mn += 1
        meta["unassigned_merged_total"] = str(mn + mm)
        # 植物病毒科口径（scope2=KEEP）未定原因
        pn = pm = pt = 0
        for otu, bc, fam, gm, sc in db.execute(
                "SELECT otu, best_contig, consensus_family, genus_merged, scope2 FROM sv_otu"):
            if sc != "KEEP_PLANT_FAMILY":
                continue
            pt += 1
            if gm:
                continue
            v = gmerged.get(_norm_contig(bc))
            if v and vmr_genus.get(v[0].lower()) != (fam or '').strip().lower():
                pm += 1
            else:
                pn += 1
        meta["otu_plant_total"] = str(pt)
        meta["unassigned_plant_total"] = str(pn + pm)
        meta["unassigned_plant_no_call"] = str(pn)
        meta["unassigned_plant_mismatch"] = str(pm)
        meta["unassigned_merged_no_call"] = str(mn)
        meta["unassigned_merged_mismatch"] = str(mm)

        meta["unassigned_total"] = str(no_pipe + no_call + mismatch)
        meta["unassigned_no_pipeline"] = str(no_pipe)
        meta["unassigned_tools_family_only"] = str(no_call)
        meta["unassigned_family_mismatch"] = str(mismatch)
    except Exception as e:
        print("  unassigned breakdown skipped:", e)

    db.executemany("INSERT OR REPLACE INTO sv_meta VALUES (?,?)", list(meta.items()))
    db.commit()

    print("=== serratus_v2.db built ===")
    for t in ("candidates", "plant_host", "sv_family", "sv_compare", "sv_otu",
              "sv_contig", "sv_plant_contig", "sv_tier", "sv_run_meta", "sv_meta",
              "sv_otu_seq", "sv_logan", "sv_genus", "sv_genus_v280", "sv_genus_merged", "sv_genus_union", "sv_sample", "sv_cov", "sv_host", "sv_novelty", "agg_host", "agg_country"):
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
