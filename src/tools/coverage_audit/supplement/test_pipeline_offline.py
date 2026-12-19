# -*- coding: utf-8 -*-
"""src/tools/coverage_audit 管线改造的离线验收测试。

原则（见 task-6 硬约束）：**不联网、不调用 DeepSeek API**，全部用仓库内已有的
缓存/输出文件回放，或用构造数据验证纯函数。

跑法：
  C:\\Python312\\python.exe -X utf8 -m pytest src/tools/coverage_audit/supplement/test_pipeline_offline.py -q
"""
from __future__ import annotations

import csv
import hashlib
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent          # src/tools/coverage_audit/supplement
AUDIT = HERE.parent                             # src/tools/coverage_audit
OUT = AUDIT / "out"
sys.path.insert(0, str(AUDIT))
sys.path.insert(0, str(HERE))

import audit_coverage as A            # noqa: E402
import deepseek_search as D           # noqa: E402
import extract_assertions as E        # noqa: E402


# ---------------------------------------------------------------- P1-8 分层抽样

def test_parse_quota_ok():
    assert D.parse_quota("vector=5,host=3,detection=0") == {
        "vector": 5, "host": 3, "detection": 0}
    assert D.parse_quota("") == {}
    assert D.parse_quota("vector=-2") == {"vector": 0}


@pytest.mark.parametrize("bad", ["vector", "genotype=3", "vector=x"])
def test_parse_quota_rejects(bad):
    with pytest.raises(SystemExit):
        D.parse_quota(bad)


def _fake_pool(n=40):
    return [{"species": f"Species {i:03d} virus", "score": 1000 - i, "gap": 1}
            for i in range(n)]


def test_stratified_pick_quota_exact_and_seeded():
    pool = _fake_pool(40)
    picked, quart = D.stratified_pick(pool, 12, D.STRATIFY_SEED, "vector")
    assert len(picked) == 12                     # 配额精确
    assert sum(quart.values()) == 12
    assert len({p["species"] for p in picked}) == 12   # 不重复
    assert sorted(quart.values()) == [3, 3, 3, 3]      # 四段均摊
    again, _ = D.stratified_pick(pool, 12, D.STRATIFY_SEED, "vector")
    assert [p["species"] for p in picked] == [p["species"] for p in again]
    other, _ = D.stratified_pick(pool, 12, 12345, "vector")
    assert [p["species"] for p in picked] != [p["species"] for p in other]


def test_stratified_pick_quartiles_span_score_range():
    pool = _fake_pool(100)
    picked, quart = D.stratified_pick(pool, 8, D.STRATIFY_SEED, "host")
    assert quart == {0: 2, 1: 2, 2: 2, 3: 2}
    scores = [p["score"] for p in picked]
    # 四分位各 2 条 => 至少覆盖到高分段与低分段，不是按分数 Top-N 截断
    assert max(scores) >= 990 and min(scores) <= 920


def test_stratified_pick_degenerate():
    assert D.stratified_pick([], 10, 1, "vector") == ([], {})
    assert D.stratified_pick(_fake_pool(3), 0, 1, "vector") == ([], {})
    picked, _ = D.stratified_pick(_fake_pool(3), 10, 1, "vector")
    assert len(picked) == 3          # 配额大于层容量时只取满层


def test_gap_col_mapping_matches_matrix():
    matrix = OUT / "coverage_matrix.tsv"
    if not matrix.exists():
        pytest.skip("coverage_matrix.tsv 不存在")
    with open(matrix, encoding="utf-8", newline="") as fh:
        cols = set(next(csv.DictReader(fh, delimiter="\t")).keys())
    missing = [c for c in D.GAP_COL_FOR_DIM.values() if c not in cols]
    assert not missing, f"缺口列缺失: {missing}"
    assert set(D.STRATIFY_DIMS) == set(D.GAP_COL_FOR_DIM)


def test_stratify_pool_has_all_dims():
    if not (OUT / "coverage_matrix.tsv").exists():
        pytest.skip("coverage_matrix.tsv 不存在")
    pools = D.load_stratify_pool()
    assert set(pools) == set(D.STRATIFY_DIMS)
    assert all(pools[d] for d in pools), {d: len(v) for d, v in pools.items()}
    assert all(p["gap"] > 0 for d in pools for p in pools[d])


# ------------------------------------------------------- P1-9 结构化门禁放行

def test_select_facts_default_is_old_gate():
    src = OUT / "deepseek" / "extracted_assertions.tsv"
    if not src.exists():
        pytest.skip("extracted_assertions.tsv 不存在")
    rows = list(csv.DictReader(open(src, encoding="utf-8", newline=""),
                               delimiter="\t"))
    strict, relaxed_strict = E.select_facts(rows)
    assert relaxed_strict == 0
    assert len(strict) == 30, len(strict)            # 与基线 facts_structured 一致
    dims = {r["dimension"] for r in strict}
    assert dims == {"vector", "detection"}


def test_select_facts_relax_releases_gate():
    src = OUT / "deepseek" / "extracted_assertions.tsv"
    if not src.exists():
        pytest.skip("extracted_assertions.tsv 不存在")
    rows = list(csv.DictReader(open(src, encoding="utf-8", newline=""),
                               delimiter="\t"))
    relaxed, n_relaxed = E.select_facts(rows, allow_unstructured=True)
    assert len(relaxed) == 73, len(relaxed)
    assert n_relaxed == 43, n_relaxed                 # 审计"43 条被挡"
    # 放行的断言必须仍是 need_review，并带 review_reasons
    gated = [r for r in relaxed if r not in
             E.select_facts(rows)[0]]
    assert gated, "没有任何被放行的行"
    for r in gated:
        assert r["review_status"] == "need_review"
        assert r["review_reasons"]


def test_struct_gap_of_marks_gate_rows():
    rec = {"dimension": "vector", "struct_check": "missing_vector",
           "vector_taxon": ""}
    assert E.struct_gap_of(rec) is True
    rec = {"dimension": "vector", "struct_check": "pass", "vector_taxon": "Aphid"}
    assert E.struct_gap_of(rec) is False
    rec = {"dimension": "detection", "struct_check": "pass"}
    assert E.struct_gap_of(rec) is False


# ------------------------------------------- P2-16 抽取提示词补 host/传播方式

def _rows():
    return [{"title": "T", "snippet": "S", "url": "http://x", "summary": ""}]


def test_prompt_default_unchanged_and_emphasize_adds_fields():
    base = E.build_prompt("Tomato yellow leaf curl virus", "vector", _rows())
    same = E.build_prompt("Tomato yellow leaf curl virus", "vector", _rows(),
                          emphasize=False)
    def text(msgs):
        return "\n".join(m["content"] for m in msgs)

    base, same = text(base), text(same)
    assert base == same                               # 默认路径逐字节不变
    emph = text(E.build_prompt("Tomato yellow leaf curl virus", "vector",
                               _rows(), emphasize=True))
    assert len(emph) > len(base)
    assert "COMPANION FIELDS" in emph
    assert "transmission_mode" in emph and "host_status" in emph
    assert "COMPANION FIELDS" not in base


# ---------------------------------------------------- P2-15 抓取改造（离线）

def test_strip_fragment_and_antibot():
    assert D.strip_fragment("https://e/x#1#3#1") == "https://e/x"
    assert D.strip_fragment("") == ""
    assert D.url_candidates("https://e/x#1") == ["https://e/x#1", "https://e/x"]
    assert D.url_candidates("https://e/x") == ["https://e/x"]
    assert D.is_antibot_url("https://gd.eppo.int/taxon/X")
    assert D.is_antibot_url("https://www.researchgate.net/x")
    assert not D.is_antibot_url("https://pubmed.ncbi.nlm.nih.gov/1")


def _body_on_disk(url: str) -> bool:
    p = OUT / "deepseek" / "fetch" / (hashlib.sha1(url.encode()).hexdigest() + ".md")
    return p.exists() and p.stat().st_size > 400


def test_fetch_policy_counterfactual():
    """同一批 394 条检索结果，旧策略 vs 新策略的尝试/正文覆盖（缓存口径）。"""
    src = OUT / "deepseek" / "search_results.tsv"
    if not src.exists():
        pytest.skip("search_results.tsv 不存在")
    rows = list(csv.DictReader(open(src, encoding="utf-8", newline=""),
                               delimiter="\t"))
    known = D.load_fetch_failures()

    def simulate(fetch_top: int, skip_known: bool) -> tuple[int, int, int]:
        attempted = covered = skipped = 0
        for r in rows:
            if int(r["rank"]) > fetch_top:
                continue
            url = r["url"]
            if skip_known and (url in known or D.strip_fragment(url) in known):
                skipped += 1
                continue
            attempted += 1
            covered += _body_on_disk(url)
        return attempted, covered, skipped

    old_att, old_cov, old_skip = simulate(2, True)
    new_att, new_cov, new_skip = simulate(50, False)
    print(f"\n[fetch] old attempted={old_att} covered={old_cov} skipped={old_skip}"
          f" | new attempted={new_att} covered={new_cov} skipped={new_skip}"
          f" | rows={len(rows)}")
    assert new_att > old_att                      # fetch-top=all 覆盖到更多结果
    assert new_skip == 0                          # --antibot-direct 不再直接跳过
    assert new_cov >= old_cov


# ------------------------------------- P2-14 口径（host_domain/vector_domain）

@pytest.mark.parametrize("hosts,expect", [
    ({"Vitis vinifera"}, "plant"),
    ({"Homo sapiens"}, "animal"),
    ({"Vitis vinifera", "Homo sapiens"}, "mixed"),
    ({"Bos taurus", "Ovis aries"}, "animal"),
    (set(), "unknown"),
    ({"Chlorella"}, "microbe"),
    ({"unidentified plant"}, "plant"),
])
def test_host_domain_of(hosts, expect):
    domain, counts = A.host_domain_of(hosts)
    assert domain == expect, (hosts, domain, counts)
    assert set(counts) == {"plant", "animal", "microbe", "unknown"}


@pytest.mark.parametrize("cats,expect", [
    ({"Aphid"}, "arthropod"),
    ({"Whitefly", "Aphid"}, "arthropod"),
    ({"Nematode"}, "nematode"),
    ({"Fungus"}, "fungus"),
    ({"no vector(s) reported"}, "none"),
    (set(), "unknown"),
])
def test_vector_domain_of(cats, expect):
    assert A.vector_domain_of(cats) == expect


def test_known_animal_virus_regex():
    assert A.KNOWN_ANIMAL_VIRUS_RE.search("Zika virus")
    assert A.KNOWN_ANIMAL_VIRUS_RE.search("Heartland virus")
    assert A.KNOWN_ANIMAL_VIRUS_RE.search(
        "Severe fever with thrombocytopenia syndrome virus")
    assert not A.KNOWN_ANIMAL_VIRUS_RE.search("Tomato yellow leaf curl virus")


def test_matrix_domain_columns_present():
    # 优先用改造后的新跑结果；基线 out/coverage_matrix.tsv 是改造前的 54 列
    matrix = OUT / "domain_scope" / "coverage_matrix.tsv"
    if not matrix.exists():
        matrix = OUT / "coverage_matrix.tsv"
    if not matrix.exists():
        pytest.skip("coverage_matrix.tsv 不存在")
    rows = list(csv.DictReader(open(matrix, encoding="utf-8", newline=""),
                               delimiter="\t"))
    cols = set(rows[0])
    if not {"host_domain", "vector_domain", "plant_scope"} <= cols:
        pytest.skip(f"{matrix} 是改造前的基线矩阵（无口径列）")
    by_name = {r["ictv_name"]: r for r in rows}
    for name, want in (("Zika virus", "animal"),
                       ("Heartland virus", "animal")):
        if name in by_name:
            assert by_name[name]["host_domain"] == want
            assert by_name[name]["plant_scope"] == "0"
    plants = sum(1 for r in rows if r["plant_scope"] == "1")
    assert plants > len(rows) * 0.9, plants

def test_known_animal_viruses_are_flagged_separately():
    """P2-14：Zika/Heartland/SFTSV 必须单列，不进植物口径的常规统计。"""
    import json
    summ = OUT / "domain_scope" / "coverage_summary.json"
    if not summ.exists():
        pytest.skip("先跑 audit_coverage.py --out out/domain_scope")
    ds = json.load(open(summ, encoding="utf-8"))["domain_scope"]
    assert "Zika virus" in ds["animal_virus_species"]
    assert "Heartland virus" in ds["animal_virus_species"]
    assert ("Severe fever with thrombocytopenia syndrome virus"
            in ds["mixed_animal_virus_species"])
    assert ds["known_animal_virus_total"] >= 3
    assert ds["plant_scope_species_excl_animal"] < ds["plant_scope_species"]
