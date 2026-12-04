"""Eval data model: EvalCase + question-set loader.

A question set is a JSON file with this top-level shape::

    {
      "version": "v1",
      "description": "...",
      "cases": [{...EvalCase...}, ...]
    }

corpus_coverage_expected lets us distinguish two failure modes:
  - "literature insufficient" reply when expected="yes" → real miss (bug)
  - "literature insufficient" reply when expected="no" → correct caution

This decoupling matters because Sprint-2 corpus is small (50 desertification
docs); many questions WILL be out-of-coverage and we don't want them
counted as quality regressions.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Language = Literal["en", "zh"]
Difficulty = Literal["easy", "medium", "hard"]
Source = Literal["handwritten", "ai_generated", "reviewed"]
CorpusCoverage = Literal["yes", "partial", "no"]
TaskType = Literal["qa", "planning", "meta"]


class EvalCase(BaseModel):
    id: str
    text: str
    language: Language
    difficulty: Difficulty
    source: Source
    corpus_coverage_expected: CorpusCoverage
    notes: str = ""

    # ── optional labels (2026-10-24) ─────────────────────────────────
    # Doc-level relevance labels: pv_documents.id (positive) or
    # -pv_records.id (structured records).  Enables Recall@K / MRR / nDCG.
    # Empty = this case is not labelled for retrieval scoring.
    relevant_doc_ids: list[int] = []
    # Which route should handle this question.  Enables route accuracy,
    # the metric the Agentic-RAG reference reports first.
    expected_task_type: TaskType | None = None


class EvalSet(BaseModel):
    version: str
    description: str
    cases: list[EvalCase]


def load_eval_set(path: Path) -> EvalSet:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return EvalSet.model_validate(raw)
