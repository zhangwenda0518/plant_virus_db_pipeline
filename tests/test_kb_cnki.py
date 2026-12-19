# -*- coding: utf-8 -*-
"""Contract tests for the CNKI layer in the knowledge-base retriever.

Covers the CJK bigram tokenizer and `_load_cnki`: plant-virus scope gate,
DOI/title dedup, and the KB_INCLUDE_CNKI / KB_CNKI_SCOPE switches.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_retriever():
    path = ROOT / "src/knowledge/rag" / "retriever.py"
    spec = importlib.util.spec_from_file_location("kb_retriever_cnki", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RETRIEVER = _load_retriever()


def _write_fixture(base: Path) -> None:
    data_dir = base / "data" / "site" / "cnki_literature"
    data_dir.mkdir(parents=True)
    plant = {
        "title": "烟草花叶病毒检测方法研究", "authors": "张三",
        "journal": "植物病理学报", "year": 2025,
        "keywords": "烟草花叶病毒;检测",
        "abstract": "烟草花叶病毒(TMV)是重要的植物病毒。",
        "doi": "10.1234/cnki.r1",
        "url": "https://link.cnki.net/doi/10.1234/cnki.r1", "source": "cnki",
    }
    animal = {
        "title": "猪流行性腹泻病毒植物活性分子", "authors": "李四",
        "journal": "动物医学进展", "year": 2026, "keywords": "PEDV",
        "abstract": "猪流行性腹泻病毒不是植物病毒。",
        "doi": "10.1234/cnki.r2", "url": "", "source": "cnki",
    }
    dup = dict(plant, abstract="重复条目。")
    records = {"generated": "2026-12-01T00:00:00", "count": 3,
               "records": [plant, animal, dup]}
    (data_dir / "cnki_records.json").write_text(
        json.dumps(records, ensure_ascii=False), encoding="utf-8")
    mapping = {"tobamovirus-tabaci": {
        "name": "Tobacco mosaic virus", "count": 1, "records": [plant]}}
    (data_dir / "cnki_species_map.json").write_text(
        json.dumps(mapping, ensure_ascii=False), encoding="utf-8")


def test_cjk_bigrams():
    assert RETRIEVER._cjk_tokens("烟草花叶病毒") == [
        "烟草", "草花", "花叶", "叶病", "病毒"]
    toks = RETRIEVER._tokens("烟草花叶病毒 TMV")
    assert "病毒" in toks and "tmv" in toks


def test_load_cnki_mapped_scope(tmp_path, monkeypatch):
    monkeypatch.delenv("KB_INCLUDE_CNKI", raising=False)
    monkeypatch.delenv("KB_CNKI_SCOPE", raising=False)
    _write_fixture(tmp_path)
    kb = RETRIEVER.PlantVirusKnowledgeBase(kb_dir=str(tmp_path / "kb"))
    kb._load_cnki(tmp_path / "kb")
    assert len(kb._docs) == 1
    doc = kb._docs[0]
    assert doc["source"] == "CNKI"
    assert doc["doi"] == "10.1234/cnki.r1"
    assert "Virus: Tobacco mosaic virus" in doc["text"]


def test_load_cnki_scope_all(tmp_path, monkeypatch):
    monkeypatch.delenv("KB_INCLUDE_CNKI", raising=False)
    monkeypatch.setenv("KB_CNKI_SCOPE", "all")
    _write_fixture(tmp_path)
    kb = RETRIEVER.PlantVirusKnowledgeBase(kb_dir=str(tmp_path / "kb"))
    kb._load_cnki(tmp_path / "kb")
    assert len(kb._docs) == 2  # animal record included, duplicate still dropped


def test_load_cnki_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("KB_INCLUDE_CNKI", "0")
    _write_fixture(tmp_path)
    kb = RETRIEVER.PlantVirusKnowledgeBase(kb_dir=str(tmp_path / "kb"))
    kb._load_cnki(tmp_path / "kb")
    assert kb._docs == []
