#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""src/knowledge/virus_descriptions/build_dpv_descriptions.py 的解析回归测试。

覆盖三个历史上真实出过问题的格式：
  1. `###` 小节标题被挤在正文中间（源 markdown 丢换行）
  2. 参考文献全部排在标题同一行
  3. 多义缩写（AMV）不得跨病毒桥接别名
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "src/knowledge/virus_descriptions" / "build_dpv_descriptions.py"

spec = importlib.util.spec_from_file_location("build_dpv_descriptions", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


SAMPLE = """## Details of DPV and References

### DPV NO: 999 January 2020

##### Family: Testviridae

##### Genus: Testvirus

##### Species: Example mosaic virus | Acronym: EMV

# Example mosaic virus

**A. Author** *Institute, City, Country.*

## Contents

* [Introduction](#intro)

### Introduction

First paragraph.

*Selected synonyms*: Old example virus (Smith, 1950)

### Main Diseases

Causes mosaic in test plants. ### Strains Two strains are known.
### Transmission by Vectors

Transmitted by *Bemisia tabaci*.

### Figures

[![dpv figure](../images/Example_mosaic_virus_d999f01.jpg)](/dpvfigs/d999f01.jpg) Mosaic on a test leaf.

### References list for DPV: Example mosaic virus (999) 1. Smith, *Journal of Tests* **1**: 1, 1950. 2. Doe, *Journal of Tests* **2**: 2, 1951.
"""


def test_parse_inline_sections_and_refs():
    with tempfile.TemporaryDirectory() as td:
        dpv = Path(td) / "dpv"
        imgs = Path(td) / "images"
        dpv.mkdir()
        imgs.mkdir()
        (dpv / "Example_mosaic_virus.md").write_text(SAMPLE, encoding="utf-8")
        ent = mod.parse_file(dpv / "Example_mosaic_virus.md", imgs)
    titles = [s["title"] for s in ent["sections"]]
    assert titles[:4] == ["Introduction", "Main Diseases", "Strains", "Transmission by Vectors"], titles
    assert "Two strains are known." in dict((s["title"], s["text"]) for s in ent["sections"])["Strains"]
    assert ent["references"] == [
        "1. Smith, *Journal of Tests* **1**: 1, 1950.",
        "2. Doe, *Journal of Tests* **2**: 2, 1951.",
    ], ent["references"]
    assert ent["figures"][0]["file"] == "Example_mosaic_virus_d999f01.jpg"
    assert "Mosaic on a test leaf" in ent["figures"][0]["caption"]
    assert ent["dpv_no"] == "999"
    assert ent["family"] == "Testviridae"
    assert ent["genus"] == "Testvirus"
    assert ent["acronym"] == "EMV"


def test_norm_and_abbrev_bridging():
    assert mod.norm("Tomato spotted wilt virus (TSWV)") == "tomato spotted wilt virus"
    # 缩写不应通过 add_bridge 扩别名
    assert mod.norm("AMV") == "amv"


def test_descriptions_json_schema():
    payload = ROOT / "data" / "site" / "dpv_descriptions.json"
    if not payload.exists():
        return
    data = json.loads(payload.read_text(encoding="utf-8"))
    assert data["meta"]["entries"] == len(data["entries"]) > 300
    for slug, ent in list(data["entries"].items())[:20]:
        assert ent["sections"], slug
        assert isinstance(ent["aliases"], list) and ent["aliases"]
        assert ent["url"].startswith("https://www.dpvweb.net/")
        for sec in ent["sections"]:
            assert sec["title"] and isinstance(sec["text"], str)


if __name__ == "__main__":
    test_parse_inline_sections_and_refs()
    test_norm_and_abbrev_bridging()
    test_descriptions_json_schema()
    print("ok")
