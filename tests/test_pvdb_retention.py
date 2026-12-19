# -*- coding: utf-8 -*-
"""Retention sweeper tests (no server, no Flask).

Run: python -m pytest tests/test_pvdb_retention.py -q
"""
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src', 'web', 'tools'))

import pvdb_retention as retention


NOW = 1800000000.0
DAY = 86400.0
OLD = NOW - 4 * DAY
FRESH = NOW - 1 * DAY


def _dir(root, name, mtime):
    path = os.path.join(root, name)
    os.makedirs(path, exist_ok=True)
    os.utime(path, (mtime, mtime))
    return path


def _file(path, text="", mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
        # Creating a file bumps the parent mtime; restore the fixture's age.
        os.utime(os.path.dirname(path), (mtime, mtime))
    return path


def _sqlite(path, script):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(script)
        conn.commit()
    finally:
        conn.close()


def _registry(path):
    _sqlite(path, """
        CREATE TABLE jobs (
            service TEXT NOT NULL, job_id TEXT NOT NULL, owner TEXT DEFAULT '',
            user_uid TEXT DEFAULT '', title TEXT DEFAULT '',
            status TEXT DEFAULT 'queued', message TEXT DEFAULT '',
            url TEXT DEFAULT '', public INTEGER DEFAULT 0,
            created REAL NOT NULL, updated REAL NOT NULL,
            meta TEXT DEFAULT '{}',
            PRIMARY KEY (service, job_id));
    """)


def _row(path, service, job_id, status, created):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO jobs(service,job_id,status,created,updated) VALUES(?,?,?,?,?)",
            (service, job_id, status, created, created))
        conn.commit()
    finally:
        conn.close()


def _rows(path, service):
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute(
            "SELECT job_id FROM jobs WHERE service=?", (service,))]
    finally:
        conn.close()


def _config(tmp):
    return {
        "days": 3,
        "registry": os.path.join(tmp, "registry", "jobs.sqlite"),
        "taxablast": {
            "jobs": os.path.join(tmp, "tax", "jobs"),
            "db": os.path.join(tmp, "tax", "taxablast.db"),
        },
        "evolution": {
            "root": os.path.join(tmp, "evo"),
            "legacy": os.path.join(tmp, "evo_legacy"),
        },
        "identify": {
            "jobs": os.path.join(tmp, "identify"),
            "protect": ["primer_design"],
        },
        "orf": {"jobs": os.path.join(tmp, "orf")},
        "primer": {"jobs": [os.path.join(tmp, "primer"),
                            os.path.join(tmp, "identify", "primer_design")]},
        "fold": {
            "jobs": os.path.join(tmp, "fold", "jobs"),
            "db": os.path.join(tmp, "fold", "fold_jobs.db"),
        },
        "docking": {"jobs": os.path.join(tmp, "docking")},
        "ncbi": {
            "packages": os.path.join(tmp, "ncbi", "packages"),
            "pipelines": os.path.join(tmp, "ncbi", "pipelines"),
            "batches": os.path.join(tmp, "ncbi", "batches"),
        },
    }


def _build(tmp):
    cfg = _config(tmp)
    _registry(cfg["registry"])

    # ---- TaxaBLAST: terminal old, active old, fresh
    _sqlite(cfg["taxablast"]["db"], """
        CREATE TABLE jobs(id TEXT PRIMARY KEY, status TEXT, created REAL,
                          owner TEXT DEFAULT '');
    """)
    conn = sqlite3.connect(cfg["taxablast"]["db"])
    conn.execute("INSERT INTO jobs VALUES('tax_old','complete',?,'g_owner')", (OLD,))
    conn.execute("INSERT INTO jobs VALUES('tax_run','running',?,'g_owner')", (OLD,))
    conn.execute("INSERT INTO jobs VALUES('tax_new','complete',?,'g_owner')", (FRESH,))
    conn.commit()
    conn.close()
    _dir(cfg["taxablast"]["jobs"], "tax_old", OLD)
    _dir(cfg["taxablast"]["jobs"], "tax_run", OLD)
    _dir(cfg["taxablast"]["jobs"], "tax_new", FRESH)
    _row(cfg["registry"], "taxablast", "tax_old", "complete", OLD)
    _row(cfg["registry"], "taxablast", "tax_run", "running", OLD)
    _row(cfg["registry"], "taxablast", "tax_new", "complete", FRESH)

    # ---- Evolution: terminal old + public output, active old, fresh
    _sqlite(os.path.join(cfg["evolution"]["root"], "db", "evolution.sqlite"), """
        CREATE TABLE jobs(id TEXT PRIMARY KEY, owner TEXT, state TEXT, created REAL);
    """)
    conn = sqlite3.connect(os.path.join(cfg["evolution"]["root"], "db", "evolution.sqlite"))
    conn.execute("INSERT INTO jobs VALUES('evo_old','g_owner','done',?)", (OLD,))
    conn.execute("INSERT INTO jobs VALUES('evo_run','g_owner','running',?)", (OLD,))
    conn.commit()
    conn.close()
    _dir(os.path.join(cfg["evolution"]["root"], "jobs", "g_owner"), "evo_old", OLD)
    _dir(os.path.join(cfg["evolution"]["root"], "jobs", "g_owner"), "evo_run", OLD)
    _file(os.path.join(cfg["evolution"]["root"], "public", "mul", "evo_old.tree.json"),
          "{}", OLD)
    _row(cfg["registry"], "evolution", "evo_old", "complete", OLD)

    # ---- Identify: old job, fresh job, protected primer_design parent older
    _dir(cfg["identify"]["jobs"], "aaaaaaaaaaaa", OLD)
    _dir(cfg["identify"]["jobs"], "bbbbbbbbbbbb", FRESH)
    _dir(os.path.join(cfg["identify"]["jobs"], "primer_design"), "cccccccccccc", OLD)
    _file(os.path.join(cfg["identify"]["jobs"], "primer_design", "cccccccccccc",
                       "job.json"), json.dumps({"status": "completed"}), OLD)
    _row(cfg["registry"], "identify", "aaaaaaaaaaaa", "complete", OLD)
    import datetime as _dt
    hist = os.path.join(cfg["identify"]["jobs"], "task_history.jsonl")
    _file(hist,
          json.dumps({"id": "aaaaaaaaaaaa", "ts": _dt.datetime.fromtimestamp(OLD).isoformat()}) + "\n" +
          json.dumps({"id": "bbbbbbbbbbbb", "ts": _dt.datetime.fromtimestamp(FRESH).isoformat()}) + "\n",
          OLD)

    # ---- ORF: old and fresh
    _dir(cfg["orf"]["jobs"], "orf_old", OLD)
    _file(os.path.join(cfg["orf"]["jobs"], "orf_old", "meta.json"), "{}", OLD)
    _dir(cfg["orf"]["jobs"], "orf_new", FRESH)
    _file(os.path.join(cfg["orf"]["jobs"], "orf_new", "meta.json"), "{}", FRESH)

    # ---- Primer: completed old, pending old (kept), fresh
    _dir(cfg["primer"]["jobs"][0], "pr_old", OLD)
    _file(os.path.join(cfg["primer"]["jobs"][0], "pr_old", "job.json"),
          json.dumps({"status": "completed"}), OLD)
    _dir(cfg["primer"]["jobs"][0], "pr_pending", OLD)
    _file(os.path.join(cfg["primer"]["jobs"][0], "pr_pending", "job.json"),
          json.dumps({"status": "pending"}), OLD)
    _dir(cfg["primer"]["jobs"][1], "pr_meta_old", OLD)
    _file(os.path.join(cfg["primer"]["jobs"][1], "pr_meta_old", "job.json"),
          json.dumps({"status": "completed"}), OLD)

    # ---- Fold: done old, running old, fresh
    fold_db = cfg["fold"]["db"]
    _sqlite(fold_db, """
        CREATE TABLE jobs(id INTEGER PRIMARY KEY, status TEXT, created TEXT,
                          workdir TEXT, owner TEXT DEFAULT '');
    """)
    import datetime
    stamp = lambda ts: datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")
    conn = sqlite3.connect(fold_db)
    conn.execute("INSERT INTO jobs VALUES(1,'done',?,?,'g_owner')",
                 (stamp(OLD), os.path.join(cfg["fold"]["jobs"], "job0001")))
    conn.execute("INSERT INTO jobs VALUES(2,'running',?,?,'g_owner')",
                 (stamp(OLD), os.path.join(cfg["fold"]["jobs"], "job0002")))
    conn.execute("INSERT INTO jobs VALUES(3,'done',?,?,'g_owner')",
                 (stamp(FRESH), os.path.join(cfg["fold"]["jobs"], "job0003")))
    conn.commit()
    conn.close()
    for name, when in (("job0001", OLD), ("job0002", OLD), ("job0003", FRESH)):
        _dir(cfg["fold"]["jobs"], name, when)
    _row(cfg["registry"], "fold", "1", "complete", OLD)

    # ---- Docking: done old, running old, fresh done
    _dir(cfg["docking"]["jobs"], "dock_old", OLD)
    _file(os.path.join(cfg["docking"]["jobs"], "dock_old", "result.json"),
          json.dumps({"status": "done", "finished": OLD}), OLD)
    _dir(cfg["docking"]["jobs"], "dock_run", OLD)
    _file(os.path.join(cfg["docking"]["jobs"], "dock_run", "result.json"),
          json.dumps({"status": "running", "created": OLD}), OLD)
    _dir(cfg["docking"]["jobs"], "dock_new", FRESH)
    _file(os.path.join(cfg["docking"]["jobs"], "dock_new", "result.json"),
          json.dumps({"status": "done", "finished": FRESH}), FRESH)
    _row(cfg["registry"], "docking", "dock_old", "complete", OLD)

    # ---- NCBI: old package/batch/pipeline, active old pipeline, fresh package
    _dir(cfg["ncbi"]["packages"], "pkg_old", OLD)
    _dir(cfg["ncbi"]["packages"], "pkg_new", FRESH)
    _file(os.path.join(cfg["ncbi"]["packages"], "pkg_old", "package.json"), "{}", OLD)
    _file(os.path.join(cfg["ncbi"]["packages"], "pkg_new", "package.json"), "{}", FRESH)
    _dir(cfg["ncbi"]["batches"], "batch_old", OLD)
    _file(os.path.join(cfg["ncbi"]["batches"], "batch_old", "batch.json"), "{}", OLD)
    _file(os.path.join(cfg["ncbi"]["pipelines"], "pl_old.json"),
          json.dumps({"status": "done", "updated": "2026-01-01 00:00:00"}), OLD)
    _file(os.path.join(cfg["ncbi"]["pipelines"], "pl_run.json"),
          json.dumps({"status": "running", "updated": "2026-01-01 00:00:00"}), OLD)
    _row(cfg["registry"], "ncbi", "pl_old", "complete", OLD)

    return cfg


def test_sweeper_deletes_only_expired_terminal_results(tmp_path):
    tmp = str(tmp_path)
    cfg = _build(tmp)
    summary = retention.Sweeper(cfg, now=NOW, dry_run=False, verbose=False).run()

    # TaxaBLAST
    assert not os.path.exists(os.path.join(cfg["taxablast"]["jobs"], "tax_old"))
    assert os.path.exists(os.path.join(cfg["taxablast"]["jobs"], "tax_run"))
    assert os.path.exists(os.path.join(cfg["taxablast"]["jobs"], "tax_new"))
    conn = sqlite3.connect(cfg["taxablast"]["db"])
    ids = {r[0] for r in conn.execute("SELECT id FROM jobs")}
    conn.close()
    assert ids == {"tax_run", "tax_new"}

    # Evolution
    evo_jobs = os.path.join(cfg["evolution"]["root"], "jobs", "g_owner")
    assert not os.path.exists(os.path.join(evo_jobs, "evo_old"))
    assert os.path.exists(os.path.join(evo_jobs, "evo_run"))
    assert not os.path.exists(os.path.join(
        cfg["evolution"]["root"], "public", "mul", "evo_old.tree.json"))

    # Identify + protected primer_design parent
    assert not os.path.exists(os.path.join(cfg["identify"]["jobs"], "aaaaaaaaaaaa"))
    assert os.path.exists(os.path.join(cfg["identify"]["jobs"], "bbbbbbbbbbbb"))
    assert os.path.isdir(os.path.join(cfg["identify"]["jobs"], "primer_design"))
    assert not os.path.exists(os.path.join(
        cfg["identify"]["jobs"], "primer_design", "cccccccccccc"))
    with open(os.path.join(cfg["identify"]["jobs"], "task_history.jsonl"),
              encoding="utf-8") as fh:
        history = fh.read()
    assert "bbbbbbbbbbbb" in history and "aaaaaaaaaaaa" not in history

    # ORF
    assert not os.path.exists(os.path.join(cfg["orf"]["jobs"], "orf_old"))
    assert os.path.exists(os.path.join(cfg["orf"]["jobs"], "orf_new"))

    # Primer: pending is never deleted; completed old is
    assert not os.path.exists(os.path.join(cfg["primer"]["jobs"][0], "pr_old"))
    assert os.path.exists(os.path.join(cfg["primer"]["jobs"][0], "pr_pending"))
    assert not os.path.exists(os.path.join(cfg["primer"]["jobs"][1], "pr_meta_old"))

    # Fold
    assert not os.path.exists(os.path.join(cfg["fold"]["jobs"], "job0001"))
    assert os.path.exists(os.path.join(cfg["fold"]["jobs"], "job0002"))
    assert os.path.exists(os.path.join(cfg["fold"]["jobs"], "job0003"))
    conn = sqlite3.connect(cfg["fold"]["db"])
    ids = {r[0] for r in conn.execute("SELECT id FROM jobs")}
    conn.close()
    assert ids == {2, 3}

    # Docking
    assert not os.path.exists(os.path.join(cfg["docking"]["jobs"], "dock_old"))
    assert os.path.exists(os.path.join(cfg["docking"]["jobs"], "dock_run"))
    assert os.path.exists(os.path.join(cfg["docking"]["jobs"], "dock_new"))

    # NCBI
    assert not os.path.exists(os.path.join(cfg["ncbi"]["packages"], "pkg_old"))
    assert os.path.exists(os.path.join(cfg["ncbi"]["packages"], "pkg_new"))
    assert not os.path.exists(os.path.join(cfg["ncbi"]["batches"], "batch_old"))
    assert not os.path.exists(os.path.join(cfg["ncbi"]["pipelines"], "pl_old.json"))
    assert os.path.exists(os.path.join(cfg["ncbi"]["pipelines"], "pl_run.json"))

    # Registry: only active old rows survive
    assert sorted(_rows(cfg["registry"], "taxablast")) == ["tax_new", "tax_run"]
    assert _rows(cfg["registry"], "evolution") == []
    assert _rows(cfg["registry"], "docking") == []

    assert summary["errors"] == 0
    assert summary["skipped_active"] >= 4


def test_sweeper_dry_run_does_not_touch_files(tmp_path):
    tmp = str(tmp_path)
    cfg = _build(tmp)
    summary = retention.Sweeper(cfg, now=NOW, dry_run=True, verbose=False).run()

    assert os.path.exists(os.path.join(cfg["taxablast"]["jobs"], "tax_old"))
    assert os.path.exists(os.path.join(cfg["primer"]["jobs"][0], "pr_old"))
    assert os.path.exists(os.path.join(cfg["fold"]["jobs"], "job0001"))
    assert os.path.exists(os.path.join(cfg["ncbi"]["pipelines"], "pl_old.json"))
    assert summary["deleted_dirs"] > 0
    assert summary["deleted_rows"] > 0

    conn = sqlite3.connect(cfg["registry"])
    n = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    conn.close()
    assert n > 0


def test_retention_config_coerces_days():
    cfg = retention.load_config(None, "2.5")
    assert cfg["days"] == 2.5


def test_registry_cleanup_keeps_active_jobs(tmp_path, monkeypatch):
    import time
    import pvdb_jobs

    path = str(tmp_path / "jobs.sqlite")
    monkeypatch.setenv("PVDB_JOB_REGISTRY", path)
    _registry(path)
    now = time.time()
    _row(path, "svc", "old_done", "complete", now - 4 * DAY)
    _row(path, "svc", "old_run", "running", now - 4 * DAY)
    _row(path, "svc", "new_done", "complete", now - DAY)

    removed = pvdb_jobs.cleanup(3)
    assert removed == 1
    assert sorted(_rows(path, "svc")) == ["new_done", "old_run"]


def test_sweeper_handles_per_owner_directories(tmp_path):
    tmp = str(tmp_path)
    cfg = _config(tmp)
    _registry(cfg["registry"])
    owner = "g_" + "a" * 32
    od = retention.owner_component(owner)

    # TaxaBLAST
    _sqlite(cfg["taxablast"]["db"],
            "CREATE TABLE jobs(id TEXT PRIMARY KEY,status TEXT,created REAL,owner TEXT);")
    conn = sqlite3.connect(cfg["taxablast"]["db"])
    conn.execute("INSERT INTO jobs VALUES(?, 'complete', ?, ?)",
                 ("a" * 32, OLD, owner))
    conn.commit()
    conn.close()
    _dir(os.path.join(cfg["taxablast"]["jobs"], od), "a" * 32, OLD)

    # Identify (12-hex job id)
    _dir(os.path.join(cfg["identify"]["jobs"], od), "b" * 12, OLD)

    # ORF
    _dir(os.path.join(cfg["orf"]["jobs"], od), "orftest", OLD)
    _file(os.path.join(cfg["orf"]["jobs"], od, "orftest", "meta.json"), "{}", OLD)

    # Primer
    _dir(os.path.join(cfg["primer"]["jobs"][0], od), "primer123456", OLD)
    _file(os.path.join(cfg["primer"]["jobs"][0], od, "primer123456", "job.json"),
          json.dumps({"status": "completed", "owner": owner}), OLD)

    # Fold
    fold_db = cfg["fold"]["db"]
    _sqlite(fold_db, "CREATE TABLE jobs(id INTEGER PRIMARY KEY,status TEXT,created TEXT,"
                     "workdir TEXT,owner TEXT);")
    wd = os.path.join(cfg["fold"]["jobs"], od, "job0042")
    import datetime as _dt
    conn = sqlite3.connect(fold_db)
    conn.execute("INSERT INTO jobs VALUES(42,'done',?,?,?)",
                 (_dt.datetime.fromtimestamp(OLD).isoformat(timespec="seconds"), wd, owner))
    conn.commit()
    conn.close()
    _dir(os.path.join(cfg["fold"]["jobs"], od), "job0042", OLD)

    # Docking
    _dir(os.path.join(cfg["docking"]["jobs"], od), "c" * 10, OLD)
    _file(os.path.join(cfg["docking"]["jobs"], od, "c" * 10, "result.json"),
          json.dumps({"status": "done", "finished": OLD}), OLD)

    # NCBI package / pipeline / batch
    _dir(os.path.join(cfg["ncbi"]["packages"], od), "pkg1", OLD)
    _file(os.path.join(cfg["ncbi"]["packages"], od, "pkg1", "package.json"), "{}", OLD)
    _file(os.path.join(cfg["ncbi"]["pipelines"], od, "pl1.json"),
          json.dumps({"status": "done", "updated": "2026-01-01 00:00:00", "owner": owner}), OLD)
    _dir(os.path.join(cfg["ncbi"]["batches"], od), "batch1", OLD)
    _file(os.path.join(cfg["ncbi"]["batches"], od, "batch1", "batch.json"), "{}", OLD)

    retention.Sweeper(cfg, now=NOW, dry_run=False, verbose=False).run()

    for path in (
        os.path.join(cfg["taxablast"]["jobs"], od, "a" * 32),
        os.path.join(cfg["identify"]["jobs"], od, "b" * 12),
        os.path.join(cfg["orf"]["jobs"], od, "orftest"),
        os.path.join(cfg["primer"]["jobs"][0], od, "primer123456"),
        os.path.join(cfg["fold"]["jobs"], od, "job0042"),
        os.path.join(cfg["docking"]["jobs"], od, "c" * 10),
        os.path.join(cfg["ncbi"]["packages"], od, "pkg1"),
        os.path.join(cfg["ncbi"]["pipelines"], od, "pl1.json"),
        os.path.join(cfg["ncbi"]["batches"], od, "batch1"),
    ):
        assert not os.path.exists(path), path
    # Empty owner dirs are removed as well (pipelines only removes the file).
    assert not os.path.exists(os.path.join(cfg["taxablast"]["jobs"], od))
    assert not os.path.exists(os.path.join(cfg["identify"]["jobs"], od))
