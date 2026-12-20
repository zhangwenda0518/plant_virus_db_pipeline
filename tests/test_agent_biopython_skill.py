# -*- coding: utf-8 -*-
"""Installed biopython skill (K-Dense Scientific Agent Skills, pinned commit)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src/web/api_gateway") not in sys.path:
    sys.path.insert(0, str(ROOT / "src/web/api_gateway"))

from agent_runtime.skills import (  # noqa: E402
    MAX_INJECT_PER_SKILL,
    build_skill_prompt,
    load_builtin_skills,
    select_skills,
)

BIO_DIR = ROOT / "skills" / "biopython"


def _builtin():
    return load_builtin_skills(ROOT / "skills")


def _bio():
    found = [s for s in _builtin() if s["name"] == "biopython"]
    assert len(found) == 1
    return found[0]


def test_biopython_is_listed_as_builtin_and_fits_injection_budget():
    names = [s["name"] for s in _builtin()]
    assert "biopython" in names and len(names) == 17
    bio = _bio()
    assert bio["source"] == "builtin"
    assert Path(bio["path"]).parts[-2:] == ("biopython", "SKILL.md")
    assert bio["version"] == "1.5-pvdp.1"
    assert 0 < len(bio["description"]) <= 320 and "Biopython 1.88" in bio["description"]
    assert len(bio["content"]) <= MAX_INJECT_PER_SKILL
    for needle in ("biopython==1.88", "SeqIO.parse", "PairwiseAligner", "Bio.Phylo",
                   "Entrez.esearch", "NCBIWWW.qblast", "PDBParser", "Bio.motifs",
                   "no Python or Bash executor"):
        assert needle in bio["content"], needle


def test_prompt_injects_complete_skill_without_truncation():
    bio = _bio()
    prompt = build_skill_prompt([bio])
    assert '<skill name="biopython" source="builtin">' in prompt
    assert bio["content"] in prompt
    assert not bio["content"].endswith("…")
    assert "never override" in prompt.lower()


def test_auto_selection_for_biopython_tasks_only():
    available = _builtin()
    positive = [
        "请用 biopython 写一个脚本读取 FASTA 并翻译 ORF",
        "用python读取fasta文件怎么做",
        "怎么解析genbank文件提取CDS",
        "python parse newick tree and draw ascii",
        "用 Bio.Entrez 批量下载序列",
    ]
    for msg in positive:
        selected, unknown = select_skills(msg, "", available)
        assert unknown == []
        assert "biopython" in [s["name"] for s in selected], msg
    negative = [
        "提取番茄斑萎病毒的代表序列和全长序列",
        "统计2020年 literature.papers 的文献数量，按 PMID 去重",
        "番茄斑萎病毒有哪些宿主和介体？",
        "展示 TSWV 的症状图片和症状记录",
    ]
    for msg in negative:
        selected, _ = select_skills(msg, "", available)
        assert "biopython" not in [s["name"] for s in selected], msg
    selected, unknown = select_skills("随便问一句", "", available, requested=["biopython"])
    assert unknown == [] and [s["name"] for s in selected] == ["biopython"]


def test_upstream_package_and_provenance_preserved():
    assert (BIO_DIR / "SOURCE.md").is_file()
    upstream = (BIO_DIR / "UPSTREAM_SKILL.md").read_text(encoding="utf-8")
    adapted = (BIO_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "allowed-tools: Read Write Edit Bash" in upstream
    assert "157fc7be3a4b6784821be0b58fa19d69b26990e0" in (BIO_DIR / "SOURCE.md").read_text(encoding="utf-8")
    assert len(upstream) > len(adapted)
    refs = sorted(p.name for p in (BIO_DIR / "references").glob("*.md"))
    assert refs == ["advanced.md", "alignment.md", "blast.md", "databases.md",
                    "phylogenetics.md", "review.md", "sequence_io.md", "structure.md"]
    assert all((BIO_DIR / "references" / r).stat().st_size > 5000 for r in refs)
