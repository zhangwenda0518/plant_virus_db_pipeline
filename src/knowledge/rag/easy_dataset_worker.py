# -*- coding: utf-8 -*-
"""Drive a local easy-dataset instance to build a QA/eval set from the KB corpus.

The worker talks to the easy-dataset REST API (default http://127.0.0.1:1717)
and is resumable: project id, uploaded file ids and task ids are kept in a
state file, so re-running a stage skips finished work.

Stages
------
setup      create project, configure DeepSeek, write task config
ingest     upload the four eval-corpus markdown files and split them
questions  generate questions for every chunk that has none
answers    generate answer + COT for every unanswered question
export     export datasets to JSONL with source-section anchors

Usage:
    python src/knowledge/rag/easy_dataset_worker.py setup
    python src/knowledge/rag/easy_dataset_worker.py ingest
    ...
    python src/knowledge/rag/easy_dataset_worker.py all
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
CORPUS = Path("D:/acdrun/eval_corpus")
STATE = Path("D:/acdrun/easy_eval_state.json")
OUT_DIR = ROOT / "src/knowledge/rag" / "eval"
BASE = os.environ.get("EASY_DATASET_URL", "http://127.0.0.1:1717").rstrip("/")
PROJECT_NAME = "Plant Virus KB Eval v1"
MODEL_NAME = "deepseek-chat"
FILES = ["dpv.md", "ictv.md", "countryregs.md", "papers.md"]


# --------------------------------------------------------------------------- #
# plumbing
# --------------------------------------------------------------------------- #
def log(msg: str) -> None:
    print(msg, flush=True)


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def api_key() -> str:
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)",
                  src.read_text(encoding="utf-8", errors="replace"))
    if not m:
        raise SystemExit("DeepSeek key not found in src/knowledge/symptom_harvest/harvest_symptoms.py")
    return m.group(1)


def request(method: str, path: str, payload=None, timeout=300, raw: bytes | None = None,
            headers: dict | None = None):
    url = BASE + path
    hdrs = {"Accept": "application/json"}
    data = None
    if raw is not None:
        data = raw
        hdrs["Content-Type"] = "application/octet-stream"
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
            return json.loads(body.decode("utf-8", "replace")) if body else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:800]
            last = RuntimeError("HTTP %s %s: %s" % (e.code, path, detail))
            if e.code < 500:
                raise last
        except Exception as e:  # noqa: BLE001 - network retries
            last = e
        time.sleep(3 * (attempt + 1))
    raise RuntimeError("request failed: %s %s: %s" % (method, path, last))


def wait_task(pid: str, task_id: str, label: str, poll: int = 5) -> dict:
    started = time.time()
    last_detail = ""
    while True:
        res = request("GET", "/api/projects/%s/tasks/%s" % (pid, task_id))
        task = res.get("data") or {}
        status = task.get("status")
        detail = task.get("detail") or ""
        if isinstance(detail, str) and len(detail) > 400:
            detail = detail[:400]
        if detail != last_detail:
            log("  [%s] status=%s %s" % (label, status, detail))
            last_detail = detail
        if status in (1, 2, 3):
            log("  [%s] finished status=%s after %.0fs" % (label, status, time.time() - started))
            return task
        time.sleep(poll)


def model_config(pid: str) -> dict:
    """Return the saved DeepSeek model config object for this project."""
    res = request("GET", "/api/projects/%s/model-config" % pid)
    configs = res.get("data") or []
    for cfg in configs:
        if str(cfg.get("providerId", "")).lower() == "deepseek":
            return cfg
    raise RuntimeError("DeepSeek model config missing")


# --------------------------------------------------------------------------- #
# stages
# --------------------------------------------------------------------------- #
def setup(state: dict) -> dict:
    projects = request("GET", "/api/projects")
    project = next((p for p in projects if p.get("name") == PROJECT_NAME), None)
    if project:
        pid = project["id"]
        log("project exists: %s (%s)" % (PROJECT_NAME, pid))
    else:
        project = request("POST", "/api/projects", {
            "name": PROJECT_NAME,
            "description": "Balanced QA/eval set over DPV, ICTV, country regulations and papers.",
        })
        pid = project["id"]
        log("project created: %s (%s)" % (PROJECT_NAME, pid))
    state["project_id"] = pid

    res = request("GET", "/api/projects/%s/model-config" % pid)
    configs = res.get("data") or []
    cfg = next((c for c in configs if str(c.get("providerId", "")).lower() == "deepseek"), None)
    payload = {
        "providerId": "deepseek",
        "providerName": "DeepSeek",
        "endpoint": "https://api.deepseek.com/v1",
        "apiKey": api_key(),
        "modelId": MODEL_NAME,
        "modelName": MODEL_NAME,
        "type": "text",
        "temperature": 0.2,
        "maxTokens": 8192,
        "topK": 0,
        "topP": 1,
        "status": 1,
    }
    if cfg:
        payload["id"] = cfg["id"]
    saved = request("POST", "/api/projects/%s/model-config" % pid, payload)
    saved_id = saved.get("id") or (cfg or {}).get("id")
    if saved_id:
        request("PUT", "/api/projects/%s" % pid, {
            "name": PROJECT_NAME,
            "defaultModelConfigId": saved_id,
        })
    log("DeepSeek model configured: %s" % saved_id)

    # split settings: markdown chunks 2500-4000 chars -> ~2 questions each
    request("PUT", "/api/projects/%s/tasks" % pid, {
        "textSplitMinLength": 2500,
        "textSplitMaxLength": 4000,
        "splitType": "markdown",
        "questionGenerationLength": 1200,
        "questionMaskRemovingProbability": 0,
        "concurrencyLimit": 4,
        "visionConcurrencyLimit": 2,
    })
    log("task config written")
    save_state(state)
    return state


def ingest(state: dict) -> dict:
    pid = state["project_id"]
    files = state.setdefault("files", {})
    for name in FILES:
        if name in files:
            log("already uploaded: %s" % name)
            continue
        path = CORPUS / name
        if not path.exists():
            raise SystemExit("missing corpus file: %s" % path)
        res = request(
            "POST", "/api/projects/%s/files" % pid,
            raw=path.read_bytes(),
            headers={"x-file-name": urllib.parse.quote(name)},
            timeout=600,
        )
        files[name] = {"fileId": res.get("fileId"), "size": path.stat().st_size}
        log("uploaded %s -> fileId=%s" % (name, res.get("fileId")))
        save_state(state)

    file_list = [{"fileName": n, "fileId": files[n]["fileId"], "pageCount": 1}
                 for n in FILES if n in files]
    cfg = model_config(pid)
    task = request("POST", "/api/projects/%s/tasks" % pid, {
        "taskType": "file-processing",
        "modelInfo": cfg,
        "language": "en",
        "detail": "split eval corpus",
        "totalCount": len(file_list),
        "note": {
            "projectId": pid,
            "fileList": file_list,
            "strategy": "default",
            "domainTreeAction": "keep",
        },
    })
    task_id = (task.get("data") or {}).get("id")
    if not task_id:
        raise RuntimeError("no task id: %s" % task)
    log("file-processing task: %s" % task_id)
    state["ingest_task"] = task_id
    save_state(state)
    wait_task(pid, task_id, "ingest")

    chunks = request("GET", "/api/projects/%s/split?filter=all" % pid).get("chunks") or []
    log("chunks ready: %d" % len(chunks))
    state["n_chunks"] = len(chunks)
    save_state(state)
    return state


def all_questions(pid: str) -> list:
    out, page = [], 1
    while True:
        res = request("GET", "/api/projects/%s/questions?page=%d&size=500&sourceType=text" % (pid, page))
        batch = res.get("data") or []
        out.extend(batch)
        if len(out) >= (res.get("total") or 0) or not batch:
            return out
        page += 1


def questions(state: dict) -> dict:
    pid = state["project_id"]
    cfg = model_config(pid)
    chunks = request("GET", "/api/projects/%s/split?filter=all" % pid).get("chunks") or []
    existing = all_questions(pid)
    have = {q.get("chunkId") for q in existing if q.get("chunkId")}
    todo = [c for c in chunks if c["id"] not in have]
    log("chunks=%d questions=%d todo=%d" % (len(chunks), len(existing), len(todo)))
    if not todo:
        return state

    done = failed = 0
    lock_state = state.setdefault("question_failures", [])

    def one(chunk):
        return request("POST", "/api/projects/%s/generate-questions" % pid, {
            "model": cfg,
            "chunkIds": [chunk["id"]],
            "language": "en",
            "enableGaExpansion": False,
        }, timeout=600)

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(one, c): c for c in todo}
        for fut in as_completed(futures):
            chunk = futures[fut]
            try:
                res = fut.result()
                if res.get("errors"):
                    failed += 1
                    lock_state.append({"chunkId": chunk["id"], "error": str(res["errors"])[:300]})
                else:
                    done += 1
            except Exception as e:  # noqa: BLE001
                failed += 1
                lock_state.append({"chunkId": chunk["id"], "error": str(e)[:300]})
            if (done + failed) % 10 == 0:
                log("  questions progress %d/%d" % (done + failed, len(todo)))
                save_state(state)
    log("question generation done=%d failed=%d" % (done, failed))
    state["n_questions"] = len(all_questions(pid))
    save_state(state)
    return state


def answers(state: dict) -> dict:
    pid = state["project_id"]
    cfg = model_config(pid)
    task = request("POST", "/api/projects/%s/tasks" % pid, {
        "taskType": "answer-generation",
        "modelInfo": cfg,
        "language": "en",
        "detail": "answer + COT for eval corpus",
        "totalCount": state.get("n_questions", 0),
        "note": {},
    })
    task_id = (task.get("data") or {}).get("id")
    if not task_id:
        raise RuntimeError("no task id: %s" % task)
    log("answer-generation task: %s" % task_id)
    state["answer_task"] = task_id
    save_state(state)
    wait_task(pid, task_id, "answers", poll=8)
    return state


def export(state: dict) -> dict:
    pid = state["project_id"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = CORPUS / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))["sections"]

    rows, page = [], 1
    # easy-dataset no longer persists chunkContent, so read it from the chunks API
    chunk_map = {c["name"]: c["content"] for c in
                 request("GET", "/api/projects/%s/split?filter=all" % pid).get("chunks") or []}
    # the export endpoint only returns Alpaca fields; the datasets listing keeps
    # the dataset id and metadata needed for traceability
    while True:
        res = request("GET", "/api/projects/%s/datasets?page=%d&size=500" % (pid, page))
        data = res.get("data") or []
        rows.extend(data)
        if not data or len(rows) >= (res.get("total") or 0):
            break
        page += 1
        log("  fetched %d" % len(rows))
    log("exported datasets: %d" % len(rows))

    section_re = re.compile(r"^##\s+([A-Za-z]+-\d{3})\s*\|", re.M)

    # chunks split inside a section lose the "## <id> |" header; recover the
    # section by locating the chunk text in the source markdown corpus
    corpus_sections = []
    for name in FILES:
        text = (CORPUS / name).read_text(encoding="utf-8")
        parts = re.split(r"^##\s+([A-Za-z]+-\d{3})\s*\|.*$", text, flags=re.M)
        for i in range(1, len(parts), 2):
            corpus_sections.append((parts[i], re.sub(r"\s+", " ", parts[i + 1]).lower()))

    def guess_sids(content: str) -> list:
        snippet = re.sub(r"\s+", " ", content).lower()[:180]
        if len(snippet) < 60:
            return []
        hits = [sid for sid, body in corpus_sections if snippet in body]
        if hits:
            return hits
        snippet = snippet[40:160]
        return [sid for sid, body in corpus_sections if snippet in body][:1]

    def guess_head_sid(prefix: str, first_sid: str | None) -> list:
        """Pick the single section whose body precedes the first explicit header."""
        cands = guess_sids(prefix)
        if not cands:
            return []
        if first_sid:
            src, num = first_sid.split("-")
            cands = [s for s in cands
                     if s.startswith(src + "-") and int(s.split("-")[1]) < int(num)]
        if not cands:
            return []
        return [max(cands, key=lambda s: int(s.split("-")[1]))]

    out_rows = []
    sid_pat = re.compile(r"\b(?:DPV|ICTV|CountryRegs|Papers)-\d{3}\b")
    prefix_pat = re.compile(
        r"^Based on (?:the )?(?:provided |reference )?(?:reference )?content"
        r"(?:\s*\([^)]*\))?,?\s*", re.I)

    def clean_answer(s: str) -> str:
        s = prefix_pat.sub("", s)
        s = re.sub(r"\s*\((?:" + sid_pat.pattern + r")\)", "", s)
        s = sid_pat.sub("", s)
        s = re.sub(r"\s+([,.;:])", r"\1", s)
        s = re.sub(r"\(\s*\)", "", s)
        s = re.sub(r"[ \t]{2,}", " ", s).strip()
        return (s[:1].upper() + s[1:]) if s else s

    def clean_cot(s: str) -> str:
        s = re.sub(r"\s*\((?:" + sid_pat.pattern + r")\)", "", s)
        s = sid_pat.sub("", s)
        s = re.sub(r"[ \t]{2,}", " ", s)
        return s.strip()

    for r in rows:
        content = r.get("chunkContent") or chunk_map.get(r.get("chunkName"), "")
        sids = section_re.findall(content)
        # a section header can be split into the previous chunk, leaving the
        # first section's body headless at the start of this chunk
        first = section_re.search(content)
        prefix = content[: first.start()] if first else content
        if len(prefix.strip()) >= 80:
            for s in guess_head_sid(prefix, first.group(1) if first else None):
                if s not in sids:
                    sids.insert(0, s)
        if not sids:
            sids = guess_head_sid(content, None)
        anchors = [dict(section_id=s, **manifest[s]) for s in sids if s in manifest]
        out_rows.append({
            "id": r.get("id"),
            "question": (r.get("question") or "").strip(),
            "answer": clean_answer(r.get("answer") or ""),
            "cot": clean_cot(r.get("cot") or ""),
            "question_label": r.get("questionLabel") or "",
            "chunk_name": r.get("chunkName"),
            "source_sections": sids,
            "anchors": anchors,
            "confirmed": r.get("confirmed"),
            "model": r.get("model"),
        })

    jsonl = OUT_DIR / "eval_dataset_v1.jsonl"
    with jsonl.open("w", encoding="utf-8") as f:
        for row in out_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (OUT_DIR / "manifest.json").write_text(
        manifest_path.read_text(encoding="utf-8"), encoding="utf-8")

    by_source = {}
    per_source_rows = {}
    for row in out_rows:
        src = (row["chunk_name"] or "?").split("-part-")[0]
        per_source_rows[src] = per_source_rows.get(src, 0) + 1
        for a in row["anchors"]:
            by_source[a["source"]] = by_source.get(a["source"], 0) + 1
    summary = {
        "project_id": pid,
        "n_datasets": len(out_rows),
        "n_with_cot": sum(1 for r in out_rows if r["cot"]),
        "n_with_anchors": sum(1 for r in out_rows if r["anchors"]),
        "rows_per_source": per_source_rows,
        "anchor_hits_per_source": by_source,
        "jsonl": str(jsonl),
        "manifest": str(OUT_DIR / "manifest.json"),
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    log(json.dumps(summary, ensure_ascii=False, indent=1))
    state["n_datasets"] = len(out_rows)
    save_state(state)
    return state


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["setup", "ingest", "questions", "answers", "export", "all"])
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    state = load_state()
    stages = ["setup", "ingest", "questions", "answers", "export"] if args.stage == "all" else [args.stage]
    for stage in stages:
        log("=== stage: %s" % stage)
        state = globals()[stage](state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
