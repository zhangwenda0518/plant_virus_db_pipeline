#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_surveillance.py  —  生成 SRA 监测模块的聚合数据库 sra_surveillance.db

六个交付板块：
  S1  virus_host_stats        病毒科/属/种 × 植物样本 / 昆虫样本
  S2  plant_*                 植物科/属 → 发现的植物病毒
  S3  insect_*                昆虫科/属 → 发现的植物病毒
  S4  triple_*                植物-昆虫-病毒 三方共现（15_coincidence v3）
  S5  candidate_plant         潜在含植物病毒的植物样本
  S6  candidate_insect        潜在含植物病毒的昆虫样本

口径（与 15_coincidence 对齐）：
  standard  种级 spots >= 10
  stringent 种级 spots >= 100
  材料侧     spots >= 1000

运行：
  cd ~/plant_virus_mining
  python3 scripts/06_surveillance/build_surveillance.py
"""

import os
import sqlite3
import time
import duckdb

B = "/home/zhangwenda/plant_virus_mining"
WORK = os.path.join(B, "99_notes", "_surv_build.duckdb")
OUT_DIR = os.path.join(B, "06_surveillance")
OUT_DB = os.path.join(OUT_DIR, "sra_surveillance.db")
TMP = os.path.join(OUT_DIR, "_tmp")

STD = 10
STR = 100
MAT = 1000

T0 = time.time()


def log(msg):
    print(f"[{time.time() - T0:7.1f}s] {msg}", flush=True)


os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(TMP, exist_ok=True)

con = duckdb.connect(WORK, config={"memory_limit": "64GB", "threads": "32"})
con.execute(f"SET temp_directory='{TMP}'")

have = lambda t: con.execute(
    "SELECT COUNT(*) FROM duckdb_tables() WHERE table_name=?", [t]
).fetchone()[0]
q1 = lambda s: con.execute(s).fetchone()[0]


def rebuild(name, sql, note=""):
    """强制重建表（口径变更时必须重算）。"""
    if have(name):
        con.execute(f"DROP TABLE {name}")
    con.execute(f"CREATE TABLE {name} AS {sql}")
    log(f"  {name}: {q1(f'SELECT count(*) FROM {name}'):,} {note}")


# --------------------------------------------------------------------------
# 0. 基础维度
# --------------------------------------------------------------------------
log("== 0. base dimensions ==")

if not have("td"):
    rebuild("td", f"""SELECT tax_id, parent_id, sci_name, rank, ileft, iright
        FROM read_parquet('{B}/00_raw/taxonomy_dim/*.parquet')""")

if not have("pvfam"):
    rebuild("pvfam", f"""SELECT DISTINCT family FROM read_csv_auto(
        '{B}/01_refs/plant_virus_families_classified.tsv',
        delim='\\t', header=true)""", "plant-virus families")

# 植物病毒 50 科子树。
#
# 两个关键事实：
# 1) NCBI 在 ICTV 新命名迁移后把旧病毒名保留成 rank='no rank' 的同义节点
#    （Potato virus S 12169 -> no rank，新名 Carlavirus sigmasolani 3427796
#    -> species）。SRA STAT 仍按旧 taxid 报告，只收 species 会漏掉大量物种。
# 2) taxonomy_dim 的 ileft/iright 不可靠：17,550 个 50-科物种只对应 4,865 个
#    唯一区间，用它做祖先判定会把不同物种折叠成一个。
#    因此祖先关系一律走 parent_id 递归。
FAM_LIST = ", ".join("'%s'" % f for f in
                     [r[0] for r in con.execute(
                         "SELECT family FROM pvfam ORDER BY family").fetchall()])

rebuild("pv_anc", f"""
    WITH RECURSIVE up(tax_id, ancestor_id, rank, sci_name, depth) AS (
        -- depth 1 = 直接父节点（rank/name 取父节点自身）
        SELECT c.tax_id, p.tax_id, p.rank, p.sci_name, 1
        FROM td c JOIN td p ON p.tax_id = c.parent_id
        UNION ALL
        -- 继续向上：从当前 ancestor 再取它的父节点，rank/name 取祖父节点自身
        SELECT u.tax_id, g.tax_id, g.rank, g.sci_name, u.depth + 1
        FROM up u
        JOIN td cur ON cur.tax_id = u.ancestor_id
        JOIN td g   ON g.tax_id = cur.parent_id
        WHERE u.depth < 40
    )
    SELECT * FROM up
""", "ancestor closure (parent_id)")

# 50 科集合
rebuild("pv_fam_ids", f"""
    SELECT tax_id, sci_name FROM td
    WHERE rank='family' AND sci_name IN (SELECT family FROM pvfam)
""", "50 plant-virus families")

# 叶级节点：其最近 species 祖先必须落在 50 科之内
rebuild("pv_tax", """
    -- 每个节点向上找最近的 species 级祖先；species 节点自身 depth=0
    WITH best AS (
      SELECT tax_id AS node_id, tax_id AS sp_tax_id, sci_name AS sp_name, 0 AS depth
      FROM td WHERE rank='species'
      UNION ALL
      SELECT tax_id, ancestor_id, sci_name, depth
      FROM pv_anc WHERE rank='species'
    ),
    best_rn AS (
      SELECT node_id, sp_tax_id, sp_name,
             row_number() OVER (PARTITION BY node_id ORDER BY depth ASC) AS rn
      FROM best
    ),
    b1 AS (SELECT node_id, sp_tax_id, sp_name FROM best_rn WHERE rn = 1),
    fam AS (
      SELECT tax_id AS node_id, ancestor_id AS fam_tax_id,
             row_number() OVER (PARTITION BY tax_id ORDER BY depth ASC) AS rn
      FROM pv_anc WHERE rank='family'
    ),
    f1 AS (SELECT node_id, fam_tax_id FROM fam WHERE rn = 1),
    gen AS (
      SELECT tax_id AS node_id, sci_name AS gen_name,
             row_number() OVER (PARTITION BY tax_id ORDER BY depth ASC) AS rn
      FROM pv_anc WHERE rank='genus'
    ),
    g1 AS (SELECT node_id, gen_name FROM gen WHERE rn = 1)
    SELECT b.node_id AS tax_id,
           b.sp_tax_id AS species_tax_id,
           b.sp_name   AS species_name,
           fam.sci_name AS family,
           g1.gen_name  AS genus
    FROM b1 b
    JOIN f1 ON f1.node_id = b.node_id
    JOIN pv_fam_ids fi ON fi.tax_id = f1.fam_tax_id
    JOIN td fam ON fam.tax_id = f1.fam_tax_id
    LEFT JOIN g1 ON g1.node_id = b.node_id
""", "STAT taxid -> species identity")

# 科 / 属 级直接命中（同样只认 50 科内）
rebuild("pv_upper", """
    WITH fam AS (
      SELECT tax_id AS node_id, ancestor_id AS fam_tax_id,
             row_number() OVER (PARTITION BY tax_id ORDER BY depth ASC) AS rn
      FROM pv_anc WHERE rank='family'
    ),
    f1 AS (SELECT node_id, fam_tax_id FROM fam WHERE rn = 1),
    gen AS (
      SELECT tax_id AS node_id, sci_name AS gen_name, ancestor_id AS gen_tax_id,
             row_number() OVER (PARTITION BY tax_id ORDER BY depth ASC) AS rn
      FROM pv_anc WHERE rank='genus'
    ),
    g1 AS (SELECT node_id, gen_name, gen_tax_id FROM gen WHERE rn = 1)
    SELECT t.tax_id, t.rank, fam.sci_name AS family, g1.gen_name AS genus,
           f1.fam_tax_id AS family_tax_id, g1.gen_tax_id AS genus_tax_id
    FROM td t
    JOIN f1 ON f1.node_id = t.tax_id
    JOIN pv_fam_ids fi ON fi.tax_id = f1.fam_tax_id
    JOIN td fam ON fam.tax_id = f1.fam_tax_id
    LEFT JOIN g1 ON g1.node_id = t.tax_id
    WHERE t.rank IN ('family','subfamily','genus','subgenus','tribe','subtribe')
""", "upper-rank taxid -> family/genus")

log("    leaf nodes: %s | distinct species: %s" % (
    q1("SELECT count(*) FROM pv_tax"),
    q1("SELECT count(DISTINCT species_tax_id) FROM pv_tax")))
log("    genus filled: %s / %s" % (
    q1("SELECT count(DISTINCT species_tax_id) FROM pv_tax WHERE genus IS NOT NULL"),
    q1("SELECT count(DISTINCT species_tax_id) FROM pv_tax")))

# 物种身份维度：每个 species_tax_id 一行（含其科/属）
rebuild("pv_species", """
    SELECT species_tax_id AS tax_id,
           any_value(species_name) AS name,
           any_value(family) AS family,
           any_value(genus)  AS genus
    FROM pv_tax
    GROUP BY 1
""", "plant-virus species identities")

rebuild("pv_genus", """
    SELECT row_number() OVER (ORDER BY name) AS tax_id, name, family
    FROM (SELECT genus AS name, any_value(family) AS family
          FROM pv_species WHERE genus IS NOT NULL GROUP BY 1)
""", "virus genera")

rebuild("pv_family", """
    SELECT row_number() OVER (ORDER BY name) AS tax_id, name
    FROM (SELECT family AS name FROM pv_species WHERE family IS NOT NULL GROUP BY 1)
""", "virus families")


if not have("ins_t"):
    rebuild("ins_t", """SELECT tax_id, sci_name FROM td
        WHERE ileft  >= (SELECT ileft  FROM td WHERE tax_id=50557)
          AND iright <= (SELECT iright FROM td WHERE tax_id=50557)""")

rebuild("ins_tax", """
    SELECT t.tax_id, t.sci_name,
           max(CASE WHEN a.rank='family' THEN a.sci_name END) AS family,
           max(CASE WHEN a.rank='genus'  THEN a.sci_name END) AS genus,
           max(CASE WHEN a.rank='order'  THEN a.sci_name END) AS ord
    FROM td t
    JOIN td a ON t.ileft >= a.ileft AND t.iright <= a.iright
             AND a.rank IN ('family','genus','order')
    WHERE t.rank='species'
      AND t.ileft  >= (SELECT ileft  FROM td WHERE tax_id=50557)
      AND t.iright <= (SELECT iright FROM td WHERE tax_id=50557)
    GROUP BY 1,2
""", "insect species -> family/genus/order")

if not have("a_runs"):
    rebuild("a_runs", f"""SELECT DISTINCT m.acc,
               m.organism AS insect_species,
               m.geo_loc_name_country_calc AS country
        FROM read_parquet('{B}/00_raw/metadata/2026*') m
        JOIN ins_t ON m.organism = ins_t.sci_name""", "insect-declared runs")

if not have("b_runs"):
    rebuild("b_runs", f"""SELECT acc, organism, host_genus, host_family, host_order,
               country, theyear, seq_type
        FROM read_parquet('{B}/02_master/plant_runs_master.parquet')""",
            "plant-declared runs")

if not have("plant_pairs"):
    rebuild("plant_pairs", f"""SELECT v.acc, p.species_tax_id AS tid,
               max(v.total_count) AS spots
        FROM read_parquet('{B}/04_virome/declared_plant_virome_rows.parquet') v
        JOIN pv_tax p ON v.tax_id = p.tax_id
        WHERE p.species_tax_id IS NOT NULL
        GROUP BY 1,2""", "(run, virus species) pairs")

if not have("ins_pairs"):
    rebuild("ins_pairs", f"""SELECT v.acc, p.species_tax_id AS tid,
               max(v.total_count) AS spots
        FROM read_parquet('{B}/04_virome/all_runs_virus_rows.parquet') v
        JOIN pv_tax p ON v.tax_id = p.tax_id
        JOIN a_runs a ON v.acc = a.acc
        WHERE p.species_tax_id IS NOT NULL
        GROUP BY 1,2""", "(run, virus species) pairs")


# --------------------------------------------------------------------------
# S1. 病毒 × 宿主域：species / genus / family 三级
# --------------------------------------------------------------------------
log("== S1. virus_host_stats ==")

# 每一级都必须从 pairs 直接聚合，不能由下级求和（distinct run 不可加）
def s1_block(level):
    """level: species | genus | family。每级各自从 pairs 直接聚合。"""
    if level == "species":
        sel = ("sp.tax_id AS tax_id, sp.name AS name, "
               "sp.family AS family, sp.genus AS genus")
        join = "JOIN pv_species sp ON {a}.tid = sp.tax_id"
    elif level == "genus":
        sel = ("g.tax_id AS tax_id, g.name AS name, "
               "g.family AS family, g.name AS genus")
        join = ("JOIN pv_species sp ON {a}.tid = sp.tax_id "
                "JOIN pv_genus g ON g.name = sp.genus")
    else:
        sel = ("f.tax_id AS tax_id, f.name AS name, "
               "f.name AS family, CAST(NULL AS VARCHAR) AS genus")
        join = ("JOIN pv_species sp ON {a}.tid = sp.tax_id "
                "JOIN pv_family f ON f.name = sp.family")
    grp = "1,2,3,4"

    return f"""
    WITH pl AS (
      SELECT {sel},
             count(DISTINCT pp.acc) AS plant_runs,
             sum(pp.spots)          AS plant_spots,
             count(DISTINCT b.organism) AS plant_host_species
      FROM plant_pairs pp {join.format(a='pp')}
      JOIN b_runs b ON pp.acc = b.acc
      WHERE pp.spots >= {STD}
      GROUP BY {grp}
    ), ins AS (
      SELECT {sel},
             count(DISTINCT ip.acc) AS insect_runs,
             sum(ip.spots)          AS insect_spots,
             count(DISTINCT a.insect_species) AS insect_host_species
      FROM ins_pairs ip {join.format(a='ip')}
      JOIN a_runs a ON ip.acc = a.acc
      WHERE ip.spots >= {STD}
      GROUP BY {grp}
    )
    SELECT '{level}' AS rank,
           coalesce(pl.tax_id, ins.tax_id) AS tax_id,
           coalesce(pl.name, ins.name)     AS name,
           coalesce(pl.family, ins.family) AS family,
           coalesce(pl.genus, ins.genus)   AS genus,
           coalesce(pl.plant_runs, 0)          AS plant_runs,
           coalesce(pl.plant_spots, 0)         AS plant_spots,
           coalesce(pl.plant_host_species, 0)  AS plant_host_species,
           coalesce(ins.insect_runs, 0)         AS insect_runs,
           coalesce(ins.insect_spots, 0)        AS insect_spots,
           coalesce(ins.insect_host_species, 0) AS insect_host_species
    FROM pl FULL OUTER JOIN ins ON pl.name = ins.name
    """


s1_parts = [s1_block(lv) for lv in ("species", "genus", "family")]
rebuild("s1", " UNION ALL ".join("(%s)" % p for p in s1_parts))
log("    rank split: " + str(con.execute(
    "SELECT rank, count(*) FROM s1 GROUP BY 1 ORDER BY 1").fetchall()))


# --------------------------------------------------------------------------
# S2. 植物科/属 → 植物病毒
# --------------------------------------------------------------------------
log("== S2. plant_taxon_virus ==")

rebuild("s2", f"""
    SELECT coalesce(b.host_family, '(unknown)') AS plant_family,
           coalesce(b.host_genus,  '(unknown)') AS plant_genus,
           p.family AS virus_family,
           coalesce(p.genus, '(unassigned)') AS virus_genus,
           count(DISTINCT pp.acc) AS n_runs,
           count(DISTINCT pp.tid) AS n_virus_species,
           sum(pp.spots)          AS spots
    FROM plant_pairs pp
    JOIN pv_species p ON pp.tid = p.tax_id
    JOIN b_runs b ON pp.acc = b.acc
    WHERE pp.spots >= {STD}
    GROUP BY 1,2,3,4""")

# 科级 / 属级汇总（各自直接从 pairs 聚合，避免 distinct run 相加）
rebuild("plant_family_summary", f"""
    SELECT coalesce(b.host_family,'(unknown)') AS plant_family,
           count(DISTINCT pp.acc)  AS n_runs,
           count(DISTINCT pp.tid)  AS n_virus_species,
           count(DISTINCT p.family) AS n_virus_families,
           count(DISTINCT b.organism) AS n_plant_species,
           sum(pp.spots) AS spots
    FROM plant_pairs pp
    JOIN pv_species p ON pp.tid = p.tax_id
    JOIN b_runs b ON pp.acc = b.acc
    WHERE pp.spots >= {STD}
    GROUP BY 1""", "family level")

rebuild("plant_genus_summary", f"""
    SELECT coalesce(b.host_family,'(unknown)') AS plant_family,
           coalesce(b.host_genus,'(unknown)')  AS plant_genus,
           count(DISTINCT pp.acc)  AS n_runs,
           count(DISTINCT pp.tid)  AS n_virus_species,
           count(DISTINCT p.family) AS n_virus_families,
           count(DISTINCT b.organism) AS n_plant_species,
           sum(pp.spots) AS spots
    FROM plant_pairs pp
    JOIN pv_species p ON pp.tid = p.tax_id
    JOIN b_runs b ON pp.acc = b.acc
    WHERE pp.spots >= {STD}
    GROUP BY 1,2""", "genus level")


# --------------------------------------------------------------------------
# S3. 昆虫科/属 → 植物病毒
# --------------------------------------------------------------------------
log("== S3. insect_taxon_virus ==")

rebuild("s3", f"""
    SELECT coalesce(it.family,'(unknown)') AS insect_family,
           coalesce(it.genus, '(unknown)') AS insect_genus,
           coalesce(it.ord,   '(unknown)') AS insect_order,
           p.family AS virus_family,
           coalesce(p.genus, '(unassigned)') AS virus_genus,
           count(DISTINCT ip.acc) AS n_runs,
           count(DISTINCT ip.tid) AS n_virus_species,
           count(DISTINCT a.insect_species) AS n_insect_species,
           sum(ip.spots) AS spots
    FROM ins_pairs ip
    JOIN pv_species p ON ip.tid = p.tax_id
    JOIN a_runs a ON ip.acc = a.acc
    LEFT JOIN ins_tax it ON a.insect_species = it.sci_name
    WHERE ip.spots >= {STD}
    GROUP BY 1,2,3,4,5""")

rebuild("insect_family_summary", f"""
    SELECT coalesce(it.family,'(unknown)') AS insect_family,
           coalesce(it.ord,'(unknown)')    AS insect_order,
           count(DISTINCT ip.acc)   AS n_runs,
           count(DISTINCT ip.tid)   AS n_virus_species,
           count(DISTINCT p.family) AS n_virus_families,
           count(DISTINCT a.insect_species) AS n_insect_species,
           sum(ip.spots) AS spots
    FROM ins_pairs ip
    JOIN pv_species p ON ip.tid = p.tax_id
    JOIN a_runs a ON ip.acc = a.acc
    LEFT JOIN ins_tax it ON a.insect_species = it.sci_name
    WHERE ip.spots >= {STD}
    GROUP BY 1,2""", "family level")

rebuild("insect_genus_summary", f"""
    SELECT coalesce(it.family,'(unknown)') AS insect_family,
           coalesce(it.genus,'(unknown)')  AS insect_genus,
           coalesce(it.ord,'(unknown)')    AS insect_order,
           count(DISTINCT ip.acc)   AS n_runs,
           count(DISTINCT ip.tid)   AS n_virus_species,
           count(DISTINCT p.family) AS n_virus_families,
           count(DISTINCT a.insect_species) AS n_insect_species,
           sum(ip.spots) AS spots
    FROM ins_pairs ip
    JOIN pv_species p ON ip.tid = p.tax_id
    JOIN a_runs a ON ip.acc = a.acc
    LEFT JOIN ins_tax it ON a.insect_species = it.sci_name
    WHERE ip.spots >= {STD}
    GROUP BY 1,2,3""", "genus level")


# --------------------------------------------------------------------------
# S4. 植物-昆虫-病毒 三方共现
# --------------------------------------------------------------------------
log("== S4. triple coincidence ==")

COIN = os.path.join(B, "15_coincidence", "coin3.db")
if os.path.exists(COIN):
    try:
        con.execute(f"ATTACH '{COIN}' AS coin (READ_ONLY)")
    except Exception:
        pass

    rebuild("s4_summary", f"""SELECT * FROM read_csv_auto(
        '{B}/15_coincidence/15_v3_summary.csv', header=true, all_varchar=true)""")

    rebuild("s4_by_country", """
        SELECT 'insect' AS side, country, count(*) AS n_triple
        FROM coin.a3_out GROUP BY 2
        UNION ALL
        SELECT 'plant' AS side, country, count(*) AS n_triple
        FROM coin.b3_out GROUP BY 2""")

    rebuild("s4_by_insect", """
        SELECT coalesce(it.family,'(unknown)') AS insect_family,
               coalesce(it.ord,'(unknown)')    AS insect_order,
               a.insect_species,
               count(*) AS n_triple,
               sum(CASE WHEN a.n_pv_stringent > 0 THEN 1 ELSE 0 END) AS n_stringent
        FROM coin.a3_out a
        LEFT JOIN ins_tax it ON a.insect_species = it.sci_name
        GROUP BY 1,2,3""")

    rebuild("s4_by_plant", """
        SELECT coalesce(host_family,'(unknown)') AS plant_family,
               organism,
               count(*) AS n_triple,
               sum(CASE WHEN n_pv_stringent > 0 THEN 1 ELSE 0 END) AS n_stringent
        FROM coin.b3_out
        GROUP BY 1,2""")

    rebuild("s4_examples", """
        SELECT 'insect' AS side, acc, insect_species AS host, country,
               n_pv_species, n_pv_stringent, pv_spots,
               plant_spots AS material_spots, n_plant_taxa AS n_material_taxa,
               left(top_viruses, 400) AS top_viruses
        FROM coin.a3_out ORDER BY pv_spots DESC LIMIT 5000""")
    con.execute("""INSERT INTO s4_examples
        SELECT 'plant' AS side, acc, organism AS host, country,
               n_pv_species, n_pv_stringent, pv_spots,
               insect_spots, n_insect_taxa,
               left(top_viruses, 400)
        FROM coin.b3_out ORDER BY pv_spots DESC LIMIT 5000""")
    log(f"  s4_examples: {q1('SELECT count(*) FROM s4_examples'):,}")
else:
    log("  !! coin3.db not found — S4 skipped")


# --------------------------------------------------------------------------
# S5 / S6. 潜在样本
# --------------------------------------------------------------------------
log("== S5/S6. candidate samples ==")


def build_candidates(side):
    pf = "plant" if side == "plant" else "ins"
    pairs = f"{pf}_pairs"
    fg = f"{pf}_famgenus"
    tbl = f"cand_{side}"

    if not have(fg):
        src = ("declared_plant_virome_rows" if side == "plant"
               else "all_runs_virus_rows")
        extra = ("" if side == "plant"
                 else "JOIN a_runs a ON v.acc = a.acc")
        # 科/属级直接命中：STAT 行本身标为 family 或 genus 的病毒 taxon
        rebuild(fg, f"""SELECT v.acc, p.family, p.genus,
                   coalesce(p.family, p.genus) AS sci_name,
                   max(v.total_count) AS spots
            FROM read_parquet('{B}/04_virome/{src}.parquet') v
            JOIN td t ON v.tax_id = t.tax_id AND t.rank IN ('family','genus')
            JOIN td fa ON t.ileft >= fa.ileft AND t.iright <= fa.iright
                      AND fa.rank='family'
                      AND fa.sci_name IN (SELECT family FROM pvfam)
            JOIN pv_species p ON p.family = fa.sci_name
            {extra}
            GROUP BY 1,2,3,4""", "family/genus direct hits")

    # 有标准档种级证据的 Run 不进入候选
    con.execute(f"DROP TABLE IF EXISTS {side}_std")
    con.execute(f"""CREATE TEMP TABLE {side}_std AS
        SELECT DISTINCT acc FROM {pairs} WHERE spots >= {STD}""")

    if have(tbl):
        con.execute(f"DROP TABLE {tbl}")
    con.execute(f"""CREATE TABLE {tbl} AS
        WITH fg AS (
            SELECT f.acc,
                   max(f.spots)                        AS fg_spots,
                   count(DISTINCT f.sci_name)          AS fg_taxa,
                   string_agg(DISTINCT f.family, '; ') AS fg_families,
                   string_agg(DISTINCT f.genus,  '; ') AS fg_genera
            FROM {fg} f
            WHERE NOT EXISTS (SELECT 1 FROM {side}_std s WHERE s.acc = f.acc)
            GROUP BY 1
        ),
        wk AS (
            SELECT p.acc,
                   count(*)     AS n_weak_species,
                   sum(p.spots) AS weak_spots,
                   max(p.spots) AS weak_max
            FROM {pairs} p
            WHERE p.spots < {STD}
              AND NOT EXISTS (SELECT 1 FROM {side}_std s WHERE s.acc = p.acc)
            GROUP BY 1
        )
        SELECT coalesce(fg.acc, wk.acc) AS acc,
               coalesce(fg.fg_spots, 0)        AS fg_spots,
               coalesce(fg.fg_taxa, 0)         AS fg_taxa,
               fg.fg_families,
               fg.fg_genera,
               coalesce(wk.n_weak_species, 0)  AS n_weak_species,
               coalesce(wk.weak_spots, 0)      AS weak_spots,
               coalesce(wk.weak_max, 0)        AS weak_max,
               CASE
                 WHEN fg.fg_spots >= {STR} THEN 'A'
                 WHEN coalesce(wk.n_weak_species,0) >= 3
                      AND coalesce(wk.weak_spots,0) >= 10 THEN 'B'
                 WHEN coalesce(wk.n_weak_species,0) >= 2
                      AND coalesce(wk.weak_spots,0) >= 5  THEN 'C'
                 WHEN coalesce(fg.fg_spots,0) >= {STD}    THEN 'D'
                 WHEN coalesce(wk.weak_spots,0) >= 5      THEN 'E'
                 ELSE NULL
               END AS tier
        FROM fg FULL OUTER JOIN wk ON fg.acc = wk.acc""")

    ftbl = f"{tbl}_f"
    if have(ftbl):
        con.execute(f"DROP TABLE {ftbl}")
    if side == "plant":
        con.execute(f"""CREATE TABLE {ftbl} AS
            SELECT c.acc, b.organism AS host, b.host_family, b.host_genus,
                   b.host_order, b.country, b.theyear, b.seq_type,
                   c.tier, c.fg_spots, c.fg_taxa, c.fg_families, c.fg_genera,
                   c.n_weak_species, c.weak_spots, c.weak_max
            FROM {tbl} c LEFT JOIN b_runs b ON c.acc = b.acc
            WHERE c.tier IS NOT NULL""")
    else:
        con.execute(f"""CREATE TABLE {ftbl} AS
            SELECT c.acc, a.insect_species AS host,
                   coalesce(it.family,'(unknown)') AS host_family,
                   coalesce(it.genus,'(unknown)')  AS host_genus,
                   coalesce(it.ord,'(unknown)')    AS host_order,
                   NULL AS theyear, NULL AS seq_type,
                   a.country,
                   c.tier, c.fg_spots, c.fg_taxa, c.fg_families, c.fg_genera,
                   c.n_weak_species, c.weak_spots, c.weak_max
            FROM {tbl} c
            LEFT JOIN a_runs a   ON c.acc = a.acc
            LEFT JOIN ins_tax it ON a.insect_species = it.sci_name
            WHERE c.tier IS NOT NULL""")
    log(f"  {ftbl}: {q1(f'SELECT count(*) FROM {ftbl}'):,}")
    return ftbl


s5 = build_candidates("plant")
s6 = build_candidates("insect")


# --------------------------------------------------------------------------
# 导出到 SQLite
# --------------------------------------------------------------------------
log("== export to SQLite ==")

EXPORT = [
    ("virus_host_stats", """
        SELECT tax_id, rank, name, family, genus,
               plant_runs, plant_spots, plant_host_species,
               insect_runs, insect_spots, insect_host_species
        FROM s1 ORDER BY plant_runs DESC, insect_runs DESC""",
     ["rank", "family", "genus", "name"]),

    ("plant_taxon_virus", """
        SELECT plant_family, plant_genus, virus_family, virus_genus,
               n_runs, n_virus_species, spots
        FROM s2 ORDER BY n_runs DESC""",
     ["plant_family", "plant_genus", "virus_family", "virus_genus"]),

    ("plant_family_summary", """
        SELECT plant_family, n_runs, n_virus_species, n_virus_families,
               n_plant_species, spots
        FROM plant_family_summary ORDER BY n_runs DESC""",
     ["plant_family"]),

    ("plant_genus_summary", """
        SELECT plant_family, plant_genus, n_runs, n_virus_species,
               n_virus_families, n_plant_species, spots
        FROM plant_genus_summary ORDER BY n_runs DESC""",
     ["plant_family", "plant_genus"]),

    ("insect_taxon_virus", """
        SELECT insect_family, insect_genus, insect_order, virus_family, virus_genus,
               n_runs, n_virus_species, n_insect_species, spots
        FROM s3 ORDER BY n_runs DESC""",
     ["insect_family", "insect_genus", "virus_family", "virus_genus"]),

    ("insect_family_summary", """
        SELECT insect_family, insect_order, n_runs, n_virus_species,
               n_virus_families, n_insect_species, spots
        FROM insect_family_summary ORDER BY n_runs DESC""",
     ["insect_family", "insect_order"]),

    ("insect_genus_summary", """
        SELECT insect_family, insect_genus, insect_order, n_runs,
               n_virus_species, n_virus_families, n_insect_species, spots
        FROM insect_genus_summary ORDER BY n_runs DESC""",
     ["insect_family", "insect_genus"]),

    ("triple_summary", "SELECT metric, value FROM s4_summary", []),
    ("triple_by_country", """
        SELECT side, country, n_triple FROM s4_by_country ORDER BY n_triple DESC""",
     ["side", "country"]),
    ("triple_by_insect", """
        SELECT insect_family, insect_order, insect_species, n_triple, n_stringent
        FROM s4_by_insect ORDER BY n_triple DESC""",
     ["insect_family", "insect_species"]),
    ("triple_by_plant", """
        SELECT plant_family, organism, n_triple, n_stringent
        FROM s4_by_plant ORDER BY n_triple DESC""",
     ["plant_family", "organism"]),
    ("triple_examples", """
        SELECT side, acc, host, country, n_pv_species, n_pv_stringent,
               pv_spots, material_spots, n_material_taxa, top_viruses
        FROM s4_examples ORDER BY pv_spots DESC""",
     ["side", "acc"]),

    ("candidate_plant", f"""
        SELECT acc, host, host_family, host_genus, host_order, country,
               theyear, seq_type, tier, fg_spots, fg_taxa,
               left(fg_families, 300) AS fg_families,
               left(fg_genera, 300)   AS fg_genera,
               n_weak_species, weak_spots, weak_max
        FROM {s5}
        ORDER BY CASE tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3
                           WHEN 'D' THEN 4 ELSE 5 END, fg_spots DESC, weak_spots DESC""",
     ["tier", "host_family", "host_genus", "host"]),

    ("candidate_insect", f"""
        SELECT acc, host, host_family, host_genus, host_order, country,
               tier, fg_spots, fg_taxa,
               left(fg_families, 300) AS fg_families,
               left(fg_genera, 300)   AS fg_genera,
               n_weak_species, weak_spots, weak_max
        FROM {s6}
        ORDER BY CASE tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3
                           WHEN 'D' THEN 4 ELSE 5 END, fg_spots DESC, weak_spots DESC""",
     ["tier", "host_family", "host_genus", "host"]),
]

INT_TYPES = ("BIGINT", "INTEGER", "HUGEINT", "SMALLINT", "TINYINT", "UBIGINT",
             "UINTEGER", "USMALLINT", "UTINYINT")
NUM_TYPES = ("DOUBLE", "FLOAT", "REAL", "DECIMAL", "NUMERIC")


def sqlite_type(duck_type):
    t = str(duck_type).upper()
    if any(t.startswith(x) for x in INT_TYPES):
        return "INTEGER"
    if any(t.startswith(x) for x in NUM_TYPES):
        return "REAL"
    return "TEXT"


def export_table(table, sql, indexes, cur):
    tmp = os.path.join(TMP, f"{table}.parquet")
    con.execute(f"COPY ({sql}) TO '{tmp}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    rel = con.execute(f"SELECT * FROM read_parquet('{tmp}')")
    cols = [d[0] for d in rel.description]
    types = [sqlite_type(d[1]) for d in rel.description]
    rows = rel.fetchall()
    cur.execute(f'DROP TABLE IF EXISTS "{table}"')
    cur.execute('CREATE TABLE "%s" (%s)' % (
        table, ", ".join('"%s" %s' % (c, t) for c, t in zip(cols, types))))
    ph = ", ".join("?" * len(cols))
    cur.executemany('INSERT INTO "%s" VALUES (%s)' % (table, ph), rows)
    for col in indexes:
        cur.execute('CREATE INDEX "ix_%s_%s" ON "%s"("%s")' % (table, col, table, col))
    os.remove(tmp)
    return len(rows)


if os.path.exists(OUT_DB):
    os.remove(OUT_DB)

sq = sqlite3.connect(OUT_DB)
cur = sq.cursor()
cur.execute("PRAGMA journal_mode=OFF")
cur.execute("PRAGMA synchronous=OFF")

meta = [
    ("build_time", time.strftime("%Y-%m-%d %H:%M:%S")),
    ("data_source", "NCBI SRA STAT + SRA metadata"),
    ("plant_runs", str(q1("SELECT count(*) FROM b_runs"))),
    ("insect_runs", str(q1("SELECT count(*) FROM a_runs"))),
    ("plant_virus_families", str(q1("SELECT count(*) FROM pvfam"))),
    ("plant_virus_species", str(q1("SELECT count(*) FROM pv_species"))),
    ("threshold_standard_spots", str(STD)),
    ("threshold_stringent_spots", str(STR)),
    ("threshold_material_spots", str(MAT)),
]
cur.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
cur.executemany("INSERT INTO meta VALUES (?,?)", meta)

total = 0
for table, sql, idx in EXPORT:
    try:
        n = export_table(table, sql, idx, cur)
        total += n
        log(f"  {table}: {n:,} rows")
    except Exception as e:
        log(f"  !! {table} FAILED: {e}")

sq.commit()
cur.execute("VACUUM")
sq.commit()
sq.close()

log(f"== DONE: {OUT_DB}  ({os.path.getsize(OUT_DB)/1024/1024:.1f} MB, {total:,} rows) ==")
