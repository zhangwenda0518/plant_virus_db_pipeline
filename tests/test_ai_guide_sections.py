#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for AI guide section parsing (zh + translated en)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_virus_ai_guide as guide  # noqa: E402


def test_english_translated_headings_map_to_sections():
    answer = """## Overview

Intro text.

## Quick-reference table

| Item | Value |
|---|---|
| Family | Geminiviridae |

## 1) Taxonomic status

Taxonomy text.

## 2) Genome and proteins

Genome text.

### Mechanisms and key evidence points

Mechanism text.
"""
    parsed = guide.parse_ai_sections(answer, "en")
    assert "Intro text." in parsed["overview"]
    assert "Taxonomy text." in parsed["taxonomy"]
    assert "Genome text." in parsed["genome"]
    assert "Mechanism text." in parsed["genome"]


def test_english_taxonomic_position_variant():
    parsed = guide.parse_ai_sections(
        "## 1) Taxonomic position\n\nPosition text.\n", "en")
    assert parsed == {"taxonomy": "Position text."}


def test_english_economic_significance_maps_research():
    parsed = guide.parse_ai_sections(
        "## Economic significance\n\nImpact text.\n", "en")
    assert parsed == {"research": "Impact text."}


def test_chinese_sections_unchanged():
    parsed = guide.parse_ai_sections(
        "## 概览\n\n概览正文。\n\n## 1) 分类地位\n\n分类正文。\n", "zh")
    assert parsed["overview"] == "概览正文。"
    assert parsed["taxonomy"] == "分类正文。"
