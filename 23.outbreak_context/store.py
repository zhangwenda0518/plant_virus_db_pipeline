# -*- coding: utf-8 -*-
"""SQLite store with immutable revision history for outbreak-context events."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone

from normalize import norm_key

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
DB_PATH = os.path.join(OUT_DIR, "context.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  source_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  tier TEXT NOT NULL,
  access TEXT NOT NULL,
  method TEXT,
  homepage TEXT,
  license_note TEXT,
  update_note TEXT,
  last_run_at TEXT,
  last_status TEXT,
  last_error TEXT,
  n_events INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  source_url TEXT,
  title TEXT,
  summary TEXT,
  pest_name_raw TEXT,
  pest_norm TEXT,
  virus_ictv_name TEXT,
  host_name_raw TEXT,
  host_norm TEXT,
  country_raw TEXT,
  country_iso3 TEXT,
  category TEXT,
  event_type TEXT,
  status TEXT,
  official INTEGER DEFAULT 0,
  date_observed TEXT,
  date_reported TEXT,
  date_published TEXT,
  lang TEXT,
  source_updated_at TEXT,
  fetched_at TEXT,
  content_hash TEXT,
  revision INTEGER DEFAULT 1,
  first_seen_at TEXT,
  last_seen_at TEXT,
  is_current INTEGER DEFAULT 1,
  cluster_key TEXT
);

CREATE TABLE IF NOT EXISTS event_revisions (
  event_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  content_hash TEXT,
  payload_json TEXT,
  seen_at TEXT,
  PRIMARY KEY (event_id, revision)
);

CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  status TEXT,
  fetched INTEGER DEFAULT 0,
  inserted INTEGER DEFAULT 0,
  updated INTEGER DEFAULT 0,
  unchanged INTEGER DEFAULT 0,
  error TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_current ON events(is_current, date_published);
CREATE INDEX IF NOT EXISTS idx_events_source ON events(source_id);
CREATE INDEX IF NOT EXISTS idx_events_virus ON events(virus_ictv_name);
CREATE INDEX IF NOT EXISTS idx_events_country ON events(country_iso3);
CREATE INDEX IF NOT EXISTS idx_events_cluster ON events(cluster_key);
"""

_UPDATE_FIELDS = [
    "source_url", "title", "summary", "pest_name_raw", "pest_norm", "virus_ictv_name",
    "host_name_raw", "host_norm", "country_raw", "country_iso3", "category",
    "event_type", "status", "official", "date_observed", "date_reported",
    "date_published", "lang", "source_updated_at", "cluster_key",
]


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def cluster_key(ev):
    pest = ev.get("pest_norm") or norm_key(ev.get("pest_name_raw") or ev.get("title"))[:80]
    date = (ev.get("date_published") or ev.get("date_reported") or "")[:7]
    etype = ev.get("event_type") or "report"
    group = "outbreak" if etype in ("outbreak", "first_report", "new_host") else etype
    return "|".join([pest, ev.get("country_iso3") or "-", date or "-", group])


class ContextStore:
    def __init__(self, path=DB_PATH):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.close()

    def seed_sources(self, sources):
        for s in sources:
            self.conn.execute(
                """INSERT INTO sources(source_id,name,tier,access,method,homepage,license_note,update_note,last_status)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(source_id) DO UPDATE SET
                     name=excluded.name, tier=excluded.tier, access=excluded.access,
                     method=excluded.method, homepage=excluded.homepage,
                     license_note=excluded.license_note, update_note=excluded.update_note""",
                (s["source_id"], s["name"], s["tier"], s["access"], s.get("method"),
                 s.get("homepage"), s.get("license_note"), s.get("update_note"),
                 "link-only" if s["access"] != "live" else "pending"),
            )
        self.conn.commit()

    def upsert(self, ev):
        ev = dict(ev)
        ev["cluster_key"] = cluster_key(ev)
        ev["fetched_at"] = _now()
        key_src = "%s|%s" % (ev["source_id"], ev.get("source_record_id") or ev.get("source_url"))
        event_id = _sha1(key_src)[:20]
        stable = {k: v for k, v in ev.items() if k != "fetched_at"}
        content_hash = _sha1(json.dumps(stable, ensure_ascii=False, sort_keys=True))
        payload = json.dumps(ev, ensure_ascii=False, sort_keys=True)
        now = _now()

        row = self.conn.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
        if row is None:
            self.conn.execute(
                """INSERT INTO events(event_id,source_id,source_record_id,source_url,title,summary,
                   pest_name_raw,pest_norm,virus_ictv_name,host_name_raw,host_norm,country_raw,country_iso3,
                   category,event_type,status,official,date_observed,date_reported,date_published,lang,
                   source_updated_at,fetched_at,content_hash,revision,first_seen_at,last_seen_at,is_current,cluster_key)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,1,?)""",
                (event_id, ev["source_id"], ev.get("source_record_id"), ev.get("source_url"),
                 ev.get("title"), ev.get("summary"), ev.get("pest_name_raw"), ev.get("pest_norm"),
                 ev.get("virus_ictv_name"), ev.get("host_name_raw"), ev.get("host_norm"),
                 ev.get("country_raw"), ev.get("country_iso3"), ev.get("category"),
                 ev.get("event_type"), ev.get("status"), ev.get("official", 0),
                 ev.get("date_observed"), ev.get("date_reported"), ev.get("date_published"),
                 ev.get("lang"), ev.get("source_updated_at"), ev["fetched_at"], content_hash,
                 now, now, ev["cluster_key"]),
            )
            self.conn.execute(
                "INSERT INTO event_revisions(event_id,revision,content_hash,payload_json,seen_at) VALUES(?,?,?,?,?)",
                (event_id, 1, content_hash, payload, now),
            )
            self.conn.commit()
            return "inserted"

        if row["content_hash"] == content_hash:
            self.conn.execute("UPDATE events SET last_seen_at=? WHERE event_id=?", (now, event_id))
            self.conn.commit()
            return "unchanged"

        revision = int(row["revision"] or 1) + 1
        sets = ", ".join("%s=?" % f for f in _UPDATE_FIELDS)
        values = [ev.get(f) for f in _UPDATE_FIELDS]
        self.conn.execute(
            "UPDATE events SET %s, revision=?, content_hash=?, last_seen_at=?, fetched_at=?, is_current=1 WHERE event_id=?" % sets,
            values + [revision, content_hash, now, ev["fetched_at"], event_id],
        )
        self.conn.execute(
            "INSERT INTO event_revisions(event_id,revision,content_hash,payload_json,seen_at) VALUES(?,?,?,?,?)",
            (event_id, revision, content_hash, payload, now),
        )
        self.conn.commit()
        return "updated"

    def record_run(self, source_id, status, fetched=0, inserted=0, updated=0,
                   unchanged=0, error="", started_at=None):
        run_id = _sha1("%s|%s|%s" % (source_id, started_at or _now(), _now()))[:20]
        self.conn.execute(
            """INSERT INTO runs(run_id,source_id,started_at,finished_at,status,fetched,inserted,updated,unchanged,error)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (run_id, source_id, started_at or _now(), _now(), status, fetched, inserted,
             updated, unchanged, error[:2000]),
        )
        self.conn.execute(
            "UPDATE sources SET last_run_at=?, last_status=?, last_error=? WHERE source_id=?",
            (_now(), status, error[:2000] or None, source_id),
        )
        self.conn.commit()

    def refresh_counts(self):
        self.conn.execute(
            """UPDATE sources SET n_events=(
                 SELECT COUNT(*) FROM events e WHERE e.source_id=sources.source_id AND e.is_current=1
               )"""
        )
        self.conn.commit()

    def events(self, limit=50000):
        rows = self.conn.execute(
            """SELECT * FROM events WHERE is_current=1
               ORDER BY COALESCE(NULLIF(date_published,''), NULLIF(date_reported,''), fetched_at) DESC
               LIMIT ?""", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def sources(self):
        rows = self.conn.execute("SELECT * FROM sources ORDER BY tier, name").fetchall()
        return [dict(r) for r in rows]

    def revisions(self, event_id):
        rows = self.conn.execute(
            "SELECT revision,content_hash,seen_at FROM event_revisions WHERE event_id=? ORDER BY revision",
            (event_id,),
        ).fetchall()
        return [dict(r) for r in rows]
