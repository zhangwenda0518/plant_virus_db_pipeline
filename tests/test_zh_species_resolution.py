# -*- coding: utf-8 -*-
"""Regression tests: /api/chat 的中文病毒名解析与属科级兜底。

覆盖：中文名典加载、纯中文提问解析、"XX病毒属"遮蔽防误伤、
拉丁属/科名兜底（含 taxonomy 库验证与大小写回显）、英文路径回归。

Run: python -m pytest tests/test_zh_species_resolution.py -q
"""
import importlib.util
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SERVER = os.path.join(ROOT, "src/tools/virus_primer", "step5_web_server.py")


@pytest.fixture(scope="module")
def s5():
    for rel in ("data/site/name_mapping.tsv", "data/site/virus_names_zh.tsv"):
        if not os.path.exists(os.path.join(ROOT, rel)):
            pytest.skip(f"{rel} not present")
    spec = importlib.util.spec_from_file_location("s5_web_server", SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_zh_alias_table_loaded(s5):
    s5._build_species_aliases()
    assert len(s5.SPECIES_ZH_KEYS) >= 100
    assert len(s5.GENUS_ZH) >= 20
    assert len(s5.FAMILY_ZH) >= 10


def test_pure_chinese_query_resolves_species(s5):
    hits = s5._extract_species_from_message("番茄褐色皱果病毒的症状和传播途径")
    assert ("Tobamovirus fructirugosum", "番茄褐色皱果病毒") in hits


def test_disease_suffix_still_matches(s5):
    assert s5._extract_species_from_message("番茄褐色皱果病毒病怎么防治")


def test_genus_suffix_is_not_taken_for_species(s5):
    hits, genus, _ = s5._scan_zh_names("烟草花叶病毒属包含哪些种")
    assert genus == "Tobamovirus"
    assert hits == []  # 不得把"XX病毒属"误命中成"XX病毒"物种


def test_family_query(s5):
    _, genus, family = s5._scan_zh_names("双生病毒科有哪些重要病毒")
    assert family == "Geminiviridae"


def test_english_regression_unchanged(s5):
    hits = s5._extract_species_from_message("Give me primers for cucumber mosaic virus")
    assert hits and hits[0][0] == "Cucumovirus CMV"


@pytest.fixture()
def memdb():
    db = sqlite3.connect(":memory:")
    c = db.cursor()
    c.execute("CREATE TABLE taxonomy (species_name TEXT, genus TEXT, family TEXT, genome_length INT)")
    c.execute("CREATE TABLE primers (primer_id INTEGER PRIMARY KEY, species_name TEXT, primer_type TEXT)")
    c.executemany("INSERT INTO taxonomy VALUES (?,?,?,?)", [
        ("Tobamovirus fructirugosum", "Tobamovirus", "Tobamoviridae", 6391),
        ("Tobamovirus tobaci", "Tobamovirus", "Tobamoviridae", 6395),
        ("Begomovirus coheni", "Begomovirus", "Geminiviridae", 2752),
    ])
    c.execute("INSERT INTO primers VALUES (1,'Tobamovirus fructirugosum','qPCR')")
    db.commit()
    return db


def test_genus_fallback_validated_against_db(s5, memdb):
    gf = s5._resolve_genus_family("What is Tobamovirus?", memdb.cursor())
    assert gf["genus"] == "Tobamovirus"  # 大小写回显取自库，而非用户原文
    assert gf["family"] == "Tobamoviridae"
    assert gf["n_species"] == 2 and gf["n_with_primers"] == 1


def test_family_fallback_validated_against_db(s5, memdb):
    gf = s5._resolve_genus_family("双生病毒科有哪些重要病毒", memdb.cursor())
    assert gf["family"] == "Geminiviridae"


def test_unknown_genus_returns_none(s5, memdb):
    assert s5._resolve_genus_family("What is Foobavirus?", memdb.cursor()) is None


def test_module_snapshot_family_only(s5):
    """sp 为空、仅 family 时也要联动 EVE/科级树（属科级兜底的核心）。"""
    snap = s5._module_snapshot(None, "Geminiviridae", "双生病毒科", "http://x", True)
    assert snap is not None
    assert any(("EVE" in ln or "Phylogeny" in ln) for ln in snap["text"].splitlines())
