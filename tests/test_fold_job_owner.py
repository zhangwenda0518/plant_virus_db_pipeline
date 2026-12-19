# -*- coding: utf-8 -*-
"""Fold Web job ownership persistence/filtering (SQLite only)."""
import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src/web/tools"))
sys.path.insert(0, os.path.join(ROOT, "src/tools/fold_web"))


def test_fold_job_owner_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLDWEB_MODULE_DIR", str(tmp_path))
    monkeypatch.setenv("FOLDWEB_DB", str(tmp_path / "fold_jobs.db"))
    monkeypatch.setenv("FOLDWEB_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PVDB_JOB_REGISTRY", str(tmp_path / "registry.sqlite"))

    import foldcore
    importlib.reload(foldcore)
    foldcore.DB_PATH = tmp_path / "fold_jobs.db"

    jid = foldcore.create_job("predict", {"accessions": ["P12345"]},
                              user_id="u1", owner="g_" + "a" * 32)
    row = foldcore.get_job(jid)
    assert row["owner"] == "g_" + "a" * 32
    assert row["user_id"] == "u1"

    assert [r["id"] for r in foldcore.list_jobs(owner="g_" + "a" * 32)] == [jid]
    assert foldcore.list_jobs(owner="g_" + "b" * 32) == []

    foldcore.update_job(jid, status="error", message="boom")
    new_id, err = foldcore.retry_job(jid)
    assert err is None
    new_row = foldcore.get_job(new_id)
    assert new_row["owner"] == "g_" + "a" * 32
    assert new_row["user_id"] == "u1"
