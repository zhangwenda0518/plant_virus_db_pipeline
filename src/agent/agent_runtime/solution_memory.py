# -*- coding: utf-8 -*-
"""Owner/project-isolated verified solution memory for the PVDP agent.

Inspired by CASCADE's PATH A memory reuse, with two deliberate safeguards:

* only answers whose stored verification passed **and** that the user explicitly
  confirms are saved (``verified=1, confirmed=1``);
* retrieved records are injected as *workflow/format hints only*; the agent must
  still call live PVDP tools and re-verify current data before answering.

No API keys, raw tool payloads, or free-form hidden reasoning are stored.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

SCHEMA_VERSION = 2
DEFAULT_RETENTION_DAYS = 30.0
MAX_SOLUTIONS_PER_PROJECT = 100
MAX_ANSWER_TEMPLATE_CHARS = 1200
MAX_CAVEATS = 8
MAX_CITATIONS = 12
MAX_HINT_CHARS = 3600
LEXICAL_WEIGHT = 0.55
COSINE_WEIGHT = 0.45

TASK_TYPES = (
    "hosts_vectors",
    "primers",
    "taxonomy",
    "genome",
    "sequences",
    "structures",
    "compounds",
    "literature",
    "control_quarantine",
    "sra",
    "comparison",
    "analysis_plan",
    "general_qa",
    "virus_qa",
)

_TASK_PATTERNS = (
    ("hosts_vectors", re.compile(
        r"\b(?:hosts?|host\s+range|vectors?|transmi(?:t|ssion|tted)|whitefl(?:y|ies)|aphids?)\b|"
        r"宿主|寄主|媒介|传播|传毒", re.I)),
    ("primers", re.compile(r"\bprimers?\b|\bPCR\b|引物", re.I)),
    ("taxonomy", re.compile(
        r"\b(?:family|genus|species|taxonomy|taxonomic|ICTV|taxon|classification)\b|"
        r"分类|科|属|种名|阶元", re.I)),
    ("genome", re.compile(r"\b(?:genome|bipartite|monopartite|segment|DNA-A|RNA\d?)\b|基因组|分体|组分", re.I)),
    ("structures", re.compile(r"\b(?:structures?|PDB|AlphaFold|protein model|fold)\b|结构|蛋白模型", re.I)),
    ("compounds", re.compile(r"\b(?:compounds?|antiviral|drugs?|chemicals?|salicylic|jasmonic)\b|化合物|抗病毒|药剂", re.I)),
    ("literature", re.compile(r"\b(?:papers?|literature|publications?|PMID|DOI|citations?|review)\b|文献|论文|引用", re.I)),
    ("control_quarantine", re.compile(
        r"\b(?:control|management|quarantine|regulat(?:ion|ory)|occurrence|distribution)\b|"
        r"防控|防治|检疫|管控|分布", re.I)),
    ("sra", re.compile(r"\b(?:SRA|surveillance|metatranscriptom|virome|run\s+accession)\b|监测|宏转录组", re.I)),
    ("comparison", re.compile(r"\b(?:compare|comparison|versus|vs\.?|differences?)\b|比较|对比|差异", re.I)),
    ("sequences", re.compile(
        r"\b(?:sequence|accession|GenBank|RefSeq|genome\s+length|FASTA|nucleotide)\b|"
        r"序列|登录号|全长|碱基", re.I)),
    ("analysis_plan", re.compile(
        r"\b(?:script|python|workflow|pipeline|reproduc|analy[sz]e|analysis\s+plan|steps?)\b|"
        r"脚本|代码|流程|可复现|分析步骤|方案", re.I)),
)

_CAVEAT_LINE_RE = re.compile(
    r"(?:caveat|limitation|caution|note\s*:|not\s+(?:experimentally\s+)?validated|"
    r"unverified|legacy|not\s+a\s+cure|不能|不构成|未验证|仅供参考|局限|注意|仅)", re.I)


def _now() -> float:
    return time.time()


def _owner_key(owner: str) -> str:
    return hashlib.sha256(str(owner or "web_anonymous").encode("utf-8", "replace")).hexdigest()[:32]


def _clean_text(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:max(0, int(limit))]


def normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())[:600]


def _tokens(text: str) -> set:
    """Deterministic lightweight tokenizer (English words + CJK bigrams)."""
    raw = str(text or "").lower()
    out = set()
    for run in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", raw):
        if re.match(r"[\u4e00-\u9fff]", run):
            if len(run) <= 2:
                out.add(run)
            else:
                for i in range(len(run) - 1):
                    out.add(run[i:i + 2])
                # Also keep the whole short phrase so repeated terms can match.
                if len(run) <= 8:
                    out.add(run)
        elif len(run) >= 2 or run.isdigit():
            out.add(run)
    return out


def _ngram_features(text: str) -> Counter:
    """Deterministic char n-gram features for hybrid retrieval.

    Features combine CJK unigrams/bigrams, English word tokens and character
    3-grams over the compacted text. No external dependencies.
    """
    raw = str(text or "").lower()
    feats: Counter = Counter()
    for run in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", raw):
        if re.match(r"[\u4e00-\u9fff]", run):
            for ch in run:
                feats["u:" + ch] += 1
            for i in range(len(run) - 1):
                feats["b:" + run[i:i + 2]] += 2
        elif len(run) >= 2 or run.isdigit():
            feats["w:" + run] += 2
    compact = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", raw)
    for i in range(max(0, len(compact) - 2)):
        feats["c:" + compact[i:i + 3]] += 1
    return feats


def _cosine_similarity(left: Counter, right: Counter) -> float:
    if not left or not right:
        return 0.0
    dot = sum(count * right.get(key, 0) for key, count in left.items())
    if dot <= 0:
        return 0.0
    norm_left = math.sqrt(sum(count * count for count in left.values()))
    norm_right = math.sqrt(sum(count * count for count in right.values()))
    if not norm_left or not norm_right:
        return 0.0
    return dot / (norm_left * norm_right)


def compute_snapshot_hash(snapshots: Any) -> str:
    """Stable hash of a dataset->snapshot map (used for invalidation metadata)."""
    clean: Dict[str, str] = {}
    if isinstance(snapshots, dict):
        for key, value in sorted(snapshots.items(), key=lambda kv: str(kv[0])):
            k = _clean_text(key, 120)
            v = _clean_text(value, 64)
            if k and v:
                clean[k] = v
    payload = json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def classify_task_type(question: str) -> str:
    text = str(question or "")
    for task_type, pattern in _TASK_PATTERNS:
        if pattern.search(text):
            return task_type
    return "virus_qa"


def _unique_strings(values: Iterable[Any], limit: int, max_len: int = 200) -> List[str]:
    out: List[str] = []
    seen = set()
    for value in values or []:
        if value is None:
            continue
        text = _clean_text(value, max_len)
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _citation_key(row: Dict[str, Any]) -> str:
    if row.get("doi"):
        return "doi:" + str(row["doi"]).casefold()
    if row.get("pmid"):
        return "pmid:" + str(row["pmid"])
    return "title:" + str(row.get("title") or "").casefold()


def extract_solution_fields(question: str, answer: str, meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Build the structured, bounded solution record from one verified turn."""
    meta = meta if isinstance(meta, dict) else {}
    q = _clean_text(question, 800)
    ans = str(answer or "").strip()
    task_type = classify_task_type(q)

    tools: List[str] = []
    for step in meta.get("steps") or []:
        if isinstance(step, dict) and step.get("tool"):
            tools.append(str(step["tool"]))
    tools_used = _unique_strings(tools, 24, 80)

    datasets: List[Any] = []
    snapshots: Dict[str, str] = {}
    for item in list(meta.get("presentation") or []) + list(meta.get("evidence") or []):
        if not isinstance(item, dict):
            continue
        label = item.get("dataset") or item.get("tool")
        if isinstance(label, str) and label.strip():
            datasets.append(label.strip())
            snap = item.get("snapshot") or item.get("checked_on")
            if snap and isinstance(snap, str) and label.strip() not in snapshots:
                snapshots[label.strip()[:120]] = snap[:64]
    if not snapshots:
        for step in meta.get("steps") or []:
            if isinstance(step, dict):
                ev = step.get("evidence") if isinstance(step.get("evidence"), dict) else {}
                snap = ev.get("snapshot")
                label = step.get("tool")
                if snap and label and str(label) not in snapshots:
                    snapshots[str(label)[:120]] = str(snap)[:64]
    datasets_list = _unique_strings(datasets, 20, 120)
    snapshot_versions = {str(k)[:120]: str(v)[:64] for k, v in list(snapshots.items())[:20]}

    caveats: List[str] = []
    verification = meta.get("verification") if isinstance(meta.get("verification"), dict) else {}
    for item in (verification.get("warnings") or [])[:6]:
        caveats.append(str(item))
    for item in (verification.get("unverified_claims") or [])[:6]:
        caveats.append("Unverified: " + str(item))
    for line in re.split(r"[\r\n]+", ans):
        clean = _clean_text(line, 260)
        if clean and _CAVEAT_LINE_RE.search(clean):
            caveats.append(clean)
    caveats_list = _unique_strings(caveats, MAX_CAVEATS, 260)

    citations: List[Dict[str, Any]] = []
    seen_cites = set()
    for row in meta.get("citations") or []:
        if not isinstance(row, dict):
            continue
        key = _citation_key(row)
        if key in seen_cites:
            continue
        seen_cites.add(key)
        citations.append({
            "n": row.get("n"),
            "title": _clean_text(row.get("title"), 240),
            "doi": _clean_text(row.get("doi"), 120),
            "pmid": _clean_text(row.get("pmid"), 32),
            "url": _clean_text(row.get("url"), 300),
            "source": _clean_text(row.get("source"), 100),
            "kind": _clean_text(row.get("kind"), 24),
            "authors": _clean_text(row.get("authors"), 160),
            "year": row.get("year"),
            "venue": _clean_text(row.get("venue"), 140),
        })
        if len(citations) >= MAX_CITATIONS:
            break

    # Store a compact answer template (structure/caveat reference only; the
    # runtime prompt forbids copying its old facts or numbers as current facts).
    template = _clean_text(ans, MAX_ANSWER_TEMPLATE_CHARS)
    return {
        "task_type": task_type,
        "question_pattern": q[:500],
        "question_norm": normalize_question(q),
        "tools_used": tools_used,
        "datasets": datasets_list,
        "snapshot_versions": snapshot_versions,
        "snapshot_hash": compute_snapshot_hash(snapshot_versions),
        "answer_template": template,
        "caveats": caveats_list,
        "citation_refs": citations,
    }


class SolutionMemoryStore:
    """SQLite-backed solution memory with owner + project isolation."""

    def __init__(self, path: Any):
        self.path = str(path)
        self._lock = threading.RLock()
        parent = Path(self.path).parent
        parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            self._ensure_schema(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        return conn

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS solution_memory ("
            "id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, project_id TEXT NOT NULL, "
            "task_type TEXT NOT NULL, question_pattern TEXT NOT NULL, question_norm TEXT NOT NULL, "
            "tools_used_json TEXT NOT NULL DEFAULT '[]', datasets_json TEXT NOT NULL DEFAULT '[]', "
            "snapshot_versions_json TEXT NOT NULL DEFAULT '{}', answer_template TEXT NOT NULL DEFAULT '', "
            "caveats_json TEXT NOT NULL DEFAULT '[]', citation_refs_json TEXT NOT NULL DEFAULT '[]', "
            "verified INTEGER NOT NULL DEFAULT 0, confirmed INTEGER NOT NULL DEFAULT 0, "
            "created_at REAL NOT NULL, updated_at REAL NOT NULL, use_count INTEGER NOT NULL DEFAULT 0, "
            "last_used_at REAL NOT NULL DEFAULT 0, schema_version INTEGER NOT NULL DEFAULT 2, "
            "last_verified_at REAL NOT NULL DEFAULT 0, snapshot_hash TEXT NOT NULL DEFAULT '', "
            "stale INTEGER NOT NULL DEFAULT 0)"
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(solution_memory)")}
        for name, decl in (
            ("last_verified_at", "REAL NOT NULL DEFAULT 0"),
            ("snapshot_hash", "TEXT NOT NULL DEFAULT ''"),
            ("stale", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in columns:
                conn.execute(
                    "ALTER TABLE solution_memory ADD COLUMN %s %s" % (name, decl)
                )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_solution_memory_pattern "
            "ON solution_memory(owner_key, project_id, task_type, question_norm)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_solution_memory_scope "
            "ON solution_memory(owner_key, project_id, updated_at)"
        )
        # Upgrade legacy (v1) rows in place without dropping stored solutions.
        conn.execute(
            "UPDATE solution_memory SET last_verified_at=updated_at "
            "WHERE (last_verified_at IS NULL OR last_verified_at=0) AND updated_at>0"
        )
        legacy = conn.execute(
            "SELECT id, snapshot_versions_json FROM solution_memory "
            "WHERE snapshot_hash IS NULL OR snapshot_hash='' OR schema_version < ?",
            (SCHEMA_VERSION,),
        ).fetchall()
        for row in legacy:
            snapshots: Dict[str, str] = {}
            try:
                parsed = json.loads(row[1] or "{}")
            except (TypeError, ValueError):
                parsed = {}
            if isinstance(parsed, dict):
                snapshots = {
                    str(k): str(v) for k, v in parsed.items()
                    if k is not None and v is not None
                }
            conn.execute(
                "UPDATE solution_memory SET snapshot_hash=?, schema_version=? WHERE id=?",
                (compute_snapshot_hash(snapshots), SCHEMA_VERSION, row[0]),
            )

    @staticmethod
    def _json_load(value: Any, default: Any) -> Any:
        try:
            parsed = json.loads(value) if value else default
        except (TypeError, ValueError):
            parsed = default
        return parsed if isinstance(parsed, type(default)) else default

    @classmethod
    def _row(cls, row: sqlite3.Row) -> Dict[str, Any]:
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        return {
            "id": row["id"],
            "task_type": row["task_type"],
            "question_pattern": row["question_pattern"],
            "tools_used": cls._json_load(row["tools_used_json"], []),
            "datasets": cls._json_load(row["datasets_json"], []),
            "snapshot_versions": cls._json_load(row["snapshot_versions_json"], {}),
            "snapshot_hash": (row["snapshot_hash"] or "") if "snapshot_hash" in keys else "",
            "answer_template": row["answer_template"] or "",
            "caveats": cls._json_load(row["caveats_json"], []),
            "citation_refs": cls._json_load(row["citation_refs_json"], []),
            "verified": bool(row["verified"]),
            "confirmed": bool(row["confirmed"]),
            "created_at": float(row["created_at"] or 0),
            "updated_at": float(row["updated_at"] or 0),
            "last_verified_at": (
                float(row["last_verified_at"] or 0)
                if "last_verified_at" in keys else float(row["updated_at"] or 0)
            ),
            "use_count": int(row["use_count"] or 0),
            "last_used_at": float(row["last_used_at"] or 0),
            "stale": bool(row["stale"]) if "stale" in keys else False,
            "schema_version": int(row["schema_version"] or 1),
        }

    def save(self, owner: str, project_id: str, fields: Dict[str, Any], *,
             verified: bool = False, confirmed: bool = False) -> Dict[str, Any]:
        if not verified or not confirmed:
            raise ValueError("solution memory only stores verified, user-confirmed answers")
        pid = _clean_text(project_id, 120)
        if not pid:
            raise ValueError("project_id is required for solution memory")
        if not isinstance(fields, dict):
            raise ValueError("solution fields must be an object")
        task_type = _clean_text(fields.get("task_type"), 60) or "virus_qa"
        if task_type not in TASK_TYPES:
            task_type = "virus_qa"
        pattern = _clean_text(fields.get("question_pattern"), 500)
        qnorm = normalize_question(fields.get("question_norm") or pattern)
        if not pattern or not qnorm:
            raise ValueError("question_pattern is required")

        def clean_list(key: str, limit: int, max_len: int = 200) -> List[str]:
            value = fields.get(key)
            if not isinstance(value, list):
                return []
            return _unique_strings(value, limit, max_len)

        tools = clean_list("tools_used", 24, 80)
        datasets = clean_list("datasets", 20, 120)
        snapshots_raw = fields.get("snapshot_versions")
        snapshots = {}
        if isinstance(snapshots_raw, dict):
            for key, value in list(snapshots_raw.items())[:20]:
                k = _clean_text(key, 120)
                v = _clean_text(value, 64)
                if k and v:
                    snapshots[k] = v
        caveats = clean_list("caveats", MAX_CAVEATS, 260)
        cites = []
        seen = set()
        for row in (fields.get("citation_refs") or [])[:MAX_CITATIONS]:
            if not isinstance(row, dict):
                continue
            key = _citation_key(row)
            if key in seen:
                continue
            seen.add(key)
            cites.append({
                "n": row.get("n"),
                "title": _clean_text(row.get("title"), 240),
                "doi": _clean_text(row.get("doi"), 120),
                "pmid": _clean_text(row.get("pmid"), 32),
                "url": _clean_text(row.get("url"), 300),
                "source": _clean_text(row.get("source"), 100),
                "kind": _clean_text(row.get("kind"), 24),
                "authors": _clean_text(row.get("authors"), 160),
                "year": row.get("year"),
                "venue": _clean_text(row.get("venue"), 140),
            })
        template = str(fields.get("answer_template") or "")[:MAX_ANSWER_TEMPLATE_CHARS]
        key = _owner_key(owner)
        now = _now()
        snap_hash = compute_snapshot_hash(snapshots)
        core = (
            task_type, pattern[:500], qnorm,
            json.dumps(tools, ensure_ascii=False), json.dumps(datasets, ensure_ascii=False),
            json.dumps(snapshots, ensure_ascii=False), template,
            json.dumps(caveats, ensure_ascii=False), json.dumps(cites, ensure_ascii=False),
        )
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT id, created_at FROM solution_memory "
                "WHERE owner_key=? AND project_id=? AND task_type=? AND question_norm=?",
                (key, pid, task_type, qnorm),
            ).fetchone()
            if existing is not None:
                sid = existing["id"]
                conn.execute(
                    "UPDATE solution_memory SET task_type=?, question_pattern=?, question_norm=?, "
                    "tools_used_json=?, datasets_json=?, snapshot_versions_json=?, answer_template=?, "
                    "caveats_json=?, citation_refs_json=?, verified=1, confirmed=1, updated_at=?, "
                    "last_verified_at=?, snapshot_hash=?, stale=0, schema_version=? "
                    "WHERE id=? AND owner_key=? AND project_id=?",
                    core + (now, now, snap_hash, SCHEMA_VERSION, sid, key, pid),
                )
            else:
                sid = "sol_" + uuid.uuid4().hex[:16]
                conn.execute(
                    "INSERT INTO solution_memory(id, owner_key, project_id, task_type, question_pattern, "
                    "question_norm, tools_used_json, datasets_json, snapshot_versions_json, "
                    "answer_template, caveats_json, citation_refs_json, verified, confirmed, "
                    "created_at, updated_at, use_count, last_used_at, schema_version, "
                    "last_verified_at, snapshot_hash, stale) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,1,?,?,0,0,?,?,?,0)",
                    (sid, key, pid) + core + (now, now, SCHEMA_VERSION, now, snap_hash),
                )
            self._trim(conn, key, pid)
            row = conn.execute(
                "SELECT * FROM solution_memory WHERE id=? AND owner_key=? AND project_id=?",
                (sid, key, pid),
            ).fetchone()
        return self._row(row) if row is not None else {}

    def _trim(self, conn: sqlite3.Connection, key: str, pid: str) -> None:
        rows = conn.execute(
            "SELECT id FROM solution_memory WHERE owner_key=? AND project_id=? "
            "ORDER BY updated_at DESC, created_at DESC", (key, pid)
        ).fetchall()
        if len(rows) <= MAX_SOLUTIONS_PER_PROJECT:
            return
        for row in rows[MAX_SOLUTIONS_PER_PROJECT:]:
            conn.execute("DELETE FROM solution_memory WHERE id=? AND owner_key=? AND project_id=?",
                         (row["id"], key, pid))

    def list(self, owner: str, project_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        key = _owner_key(owner)
        pid = _clean_text(project_id, 120)
        if not pid:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM solution_memory WHERE owner_key=? AND project_id=? "
                "ORDER BY updated_at DESC LIMIT ?",
                (key, pid, max(1, min(200, int(limit or 100)))),
            ).fetchall()
        return [self._row(r) for r in rows]

    def search(self, owner: str, project_id: str, question: str,
               limit: int = 3, min_score: float = 0.28,
               current_snapshots: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        key = _owner_key(owner)
        pid = _clean_text(project_id, 120)
        q = str(question or "").strip()
        if not pid or not q:
            return []
        q_norm = normalize_question(q)
        q_tokens = _tokens(q)
        q_task = classify_task_type(q)
        if not q_tokens:
            return []
        q_features = _ngram_features(q)
        current: Dict[str, str] = {}
        if isinstance(current_snapshots, dict):
            for ds, snap in current_snapshots.items():
                cds = _clean_text(ds, 120)
                csnap = _clean_text(snap, 64)
                if cds and csnap:
                    current[cds] = csnap
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM solution_memory WHERE owner_key=? AND project_id=? "
                "AND verified=1 AND confirmed=1 ORDER BY updated_at DESC LIMIT 250",
                (key, pid),
            ).fetchall()
            scored = []
            now = _now()
            for row in rows:
                if row["task_type"] not in TASK_TYPES:
                    continue
                rec = self._row(row)
                pattern_tokens = _tokens(rec["question_pattern"])
                if not pattern_tokens:
                    continue
                overlap = len(q_tokens & pattern_tokens)
                lexical = overlap / float(max(1, len(q_tokens)))
                cosine = _cosine_similarity(
                    q_features, _ngram_features(rec["question_pattern"])
                )
                if not overlap and cosine < 0.45:
                    continue
                score = LEXICAL_WEIGHT * lexical + COSINE_WEIGHT * cosine
                if q_norm == normalize_question(rec["question_pattern"]):
                    score += 0.25
                if rec["task_type"] == q_task:
                    score += 0.08
                if score >= float(min_score):
                    scored.append((score, rec))
            scored.sort(key=lambda pair: (pair[0], pair[1]["updated_at"]), reverse=True)
            hits = []
            for score, rec in scored[:max(1, min(5, int(limit or 3)))]:
                hit = dict(rec)
                stored = rec.get("snapshot_versions") or {}
                mismatch = sorted(
                    str(ds) for ds, snap in stored.items()
                    if str(ds) in current and str(current[str(ds)]) != str(snap)
                )
                hit["score"] = round(score, 3)
                hit["retrieval_method"] = "hybrid-lexical"
                hit["snapshot_stale"] = True  # live tools must always be re-queried
                hit["snapshot_mismatch"] = mismatch
                hit["stale_datasets"] = mismatch
                hit["stale"] = bool(rec.get("stale")) or bool(mismatch)
                hit["age_days"] = round(
                    max(0.0, (now - float(rec.get("updated_at") or 0.0)) / 86400.0), 2
                )
                hits.append(hit)
                conn.execute(
                    "UPDATE solution_memory SET use_count=use_count+1, last_used_at=? "
                    "WHERE id=? AND owner_key=? AND project_id=?",
                    (now, rec["id"], key, pid),
                )
        return hits

    def delete(self, owner: str, project_id: str, solution_id: str) -> bool:
        key = _owner_key(owner)
        pid = _clean_text(project_id, 120)
        if not pid or not solution_id:
            return False
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM solution_memory WHERE id=? AND owner_key=? AND project_id=?",
                (str(solution_id), key, pid),
            )
            return cur.rowcount > 0

    def delete_by_project(self, owner: str, project_id: str) -> int:
        """Delete every solution row for one owner+project (cascade helper)."""
        key = _owner_key(owner)
        pid = _clean_text(project_id, 120)
        if not pid:
            return 0
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM solution_memory WHERE owner_key=? AND project_id=?",
                (key, pid),
            )
            return max(0, int(cur.rowcount))

    def delete_by_owner(self, owner: str) -> int:
        """Delete every solution row belonging to one owner."""
        key = _owner_key(owner)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM solution_memory WHERE owner_key=?", (key,)
            )
            return max(0, int(cur.rowcount))

    def cleanup(self, *, days: float = DEFAULT_RETENTION_DAYS,
                now: Optional[float] = None,
                dry_run: bool = False) -> Dict[str, int]:
        """Delete rows whose ``updated_at`` is older than ``days``.

        Returns ``{"deleted": n, "dry_run": m}`` where ``dry_run`` is the
        candidate count when ``dry_run=True`` and 0 otherwise.
        """
        try:
            days = max(0.0, float(days))
        except (TypeError, ValueError):
            days = DEFAULT_RETENTION_DAYS
        reference = float(now) if now is not None else _now()
        cutoff = reference - days * 86400.0
        with self._lock, self._connect() as conn:
            candidates = int(conn.execute(
                "SELECT COUNT(*) FROM solution_memory WHERE updated_at < ?",
                (cutoff,),
            ).fetchone()[0] or 0)
            if dry_run:
                return {"deleted": 0, "dry_run": candidates}
            cur = conn.execute(
                "DELETE FROM solution_memory WHERE updated_at < ?", (cutoff,)
            )
            return {"deleted": max(0, int(cur.rowcount)), "dry_run": 0}

    def stats(self, owner: Optional[str] = None) -> Dict[str, Any]:
        """Counts, task-type distribution and stale/old row counters."""
        where = ""
        params: tuple = ()
        if owner is not None:
            where = " WHERE owner_key=?"
            params = (_owner_key(owner),)
        now = _now()
        old_cutoff = now - DEFAULT_RETENTION_DAYS * 86400.0
        with self._lock, self._connect() as conn:
            agg = conn.execute(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN verified=1 THEN 1 ELSE 0 END),0) AS verified, "
                "COALESCE(SUM(CASE WHEN confirmed=1 THEN 1 ELSE 0 END),0) AS confirmed, "
                "COALESCE(SUM(CASE WHEN stale=1 THEN 1 ELSE 0 END),0) AS stale, "
                "COALESCE(SUM(CASE WHEN updated_at < ? THEN 1 ELSE 0 END),0) AS old, "
                "COALESCE(SUM(CASE WHEN stale=1 OR updated_at < ? THEN 1 ELSE 0 END),0) "
                "AS stale_or_old, "
                "COUNT(DISTINCT project_id) AS projects, "
                "COUNT(DISTINCT owner_key) AS owners, "
                "MIN(updated_at) AS oldest_updated_at, MAX(updated_at) AS newest_updated_at "
                "FROM solution_memory" + where,
                (old_cutoff, old_cutoff) + params,
            ).fetchone()
            type_rows = conn.execute(
                "SELECT task_type, COUNT(*) AS c FROM solution_memory" + where +
                " GROUP BY task_type ORDER BY c DESC, task_type",
                params,
            ).fetchall()
        total = int(agg["total"] or 0)
        task_types = {str(r["task_type"]): int(r["c"]) for r in type_rows}
        stale = int(agg["stale"] or 0)
        old = int(agg["old"] or 0)
        return {
            "total": total,
            "count": total,
            "verified": int(agg["verified"] or 0),
            "confirmed": int(agg["confirmed"] or 0),
            "stale": stale,
            "stale_count": stale,
            "old": old,
            "old_count": old,
            "stale_or_old": int(agg["stale_or_old"] or 0),
            "projects": int(agg["projects"] or 0),
            "owners": int(agg["owners"] or 0),
            "task_types": task_types,
            "by_task_type": task_types,
            "oldest_updated_at": float(agg["oldest_updated_at"] or 0),
            "newest_updated_at": float(agg["newest_updated_at"] or 0),
            "schema_version": SCHEMA_VERSION,
        }

    def invalidate_if_snapshots_changed(self, owner: str, project_id: str,
                                        current_snapshots: Dict[str, str]) -> int:
        """Mark records stale when stored dataset snapshots differ from current.

        Only overlapping dataset keys are compared (a partial current map is
        allowed). Already-stale records are not counted again; returns the
        number of newly marked rows.
        """
        key = _owner_key(owner)
        pid = _clean_text(project_id, 120)
        if not pid or not isinstance(current_snapshots, dict):
            return 0
        current: Dict[str, str] = {}
        for ds, snap in current_snapshots.items():
            cds = _clean_text(ds, 120)
            csnap = _clean_text(snap, 64)
            if cds and csnap:
                current[cds] = csnap
        if not current:
            return 0
        marked = 0
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, snapshot_versions_json, stale FROM solution_memory "
                "WHERE owner_key=? AND project_id=?",
                (key, pid),
            ).fetchall()
            for row in rows:
                if int(row["stale"] or 0):
                    continue
                try:
                    stored = json.loads(row["snapshot_versions_json"] or "{}")
                except (TypeError, ValueError):
                    stored = {}
                if not isinstance(stored, dict) or not stored:
                    continue
                changed = any(
                    str(ds) in current and current[str(ds)] != str(snap)
                    for ds, snap in stored.items()
                )
                if not changed:
                    continue
                conn.execute(
                    "UPDATE solution_memory SET stale=1 "
                    "WHERE id=? AND owner_key=? AND project_id=?",
                    (row["id"], key, pid),
                )
                marked += 1
        return marked

    def count(self, owner: str, project_id: str) -> int:
        key = _owner_key(owner)
        pid = _clean_text(project_id, 120)
        if not pid:
            return 0
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM solution_memory WHERE owner_key=? AND project_id=?",
                (key, pid),
            ).fetchone()
        return int(row[0]) if row else 0


def format_memory_hint(record: Dict[str, Any], index: int = 1) -> str:
    lines = [
        "%d. task_type: %s | question_pattern: %s" % (
            index, record.get("task_type") or "", record.get("question_pattern") or ""),
        "   tools_used: %s | datasets: %s" % (
            ", ".join(record.get("tools_used") or []) or "—",
            ", ".join(record.get("datasets") or []) or "—"),
    ]
    snaps = record.get("snapshot_versions") or {}
    if snaps:
        lines.append("   prior_snapshot_versions (STALE; must re-check): " + ", ".join(
            "%s=%s" % (k, v) for k, v in list(snaps.items())[:10]))
    caveats = record.get("caveats") or []
    if caveats:
        lines.append("   caveats: " + "; ".join(str(c) for c in caveats[:6])[:800])
    template = str(record.get("answer_template") or "").strip()
    if template:
        lines.append("   answer_template (structure/style only, do NOT copy old facts/numbers): "
                     + template[:900])
    return "\n".join(lines)


def build_memory_prompt(hits: List[Dict[str, Any]]) -> str:
    if not hits:
        return ""
    blocks = []
    budget = MAX_HINT_CHARS
    for i, rec in enumerate(hits[:3], 1):
        block = format_memory_hint(rec, i)
        if len(block) > 1400:
            block = block[:1397] + "…"
        if len(block) + 80 > budget:
            break
        blocks.append(block)
        budget -= len(block)
    if not blocks:
        return ""
    return (
        "VERIFIED SOLUTION MEMORY (HINT ONLY, NOT CURRENT EVIDENCE):\n"
        "These are previously verified and user-confirmed workflows from this project. "
        "Use them only to choose a workflow, tool order, response structure and caveats.\n"
        "Mandatory rules:\n"
        "- They are NOT facts for the current turn. You MUST still call the appropriate live "
        "PVDP tools and re-query current records/snapshots before stating any number, record, "
        "classification, host/vector list or conclusion.\n"
        "- Never reuse old counts, accessions, citations or snapshot values from the template; "
        "if current tool results differ, current verified tool evidence wins.\n"
        "- If a remembered step or tool no longer applies, ignore it and explain the limitation.\n"
        + "\n".join(blocks)
    )


def memory_used_summary(hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{
        "id": h.get("id"),
        "task_type": h.get("task_type"),
        "question_pattern": h.get("question_pattern"),
        "score": h.get("score"),
        "use_count": h.get("use_count"),
    } for h in hits or []][:3]
