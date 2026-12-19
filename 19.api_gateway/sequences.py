# -*- coding: utf-8 -*-
"""Accession -> sequence index over the platform FASTA snapshots.

The API exposes sequence *metadata* through ``reference.sequences``; this module
adds the actual residues without loading 400 MB into memory. A lazy SQLite
offset index is built once per FASTA (and rebuilt when mtime/size changes):

    seq(acc, base, header, start, end, length)

``start``/``end`` are byte offsets of the sequence block (header excluded);
reads seek straight to the block and strip newlines. The index lives in
``PVDB_API_CACHE`` next to the dataset caches, so it survives restarts.

Public entry: ``SequenceIndex(root, cache_dir).get(accession, source='auto')``
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time

# Only accession-shaped input reaches the index; the endpoint is public.
ACC_RE = re.compile(r'^[A-Za-z]{1,6}_?[0-9]{4,9}(?:\.[0-9]+)?$')

# Order matters for source='auto': curated non-redundant refs first, then the
# full GenBank snapshot.
SOURCES = {
    'ref': 'docs/data/Plant_Virus_Ref.nr.fasta',
    'full': 'docs/data/Plant_Virus_Full.fasta',
}

MAX_BLOCK = 5_000_000          # 5 MB of FASTA bytes; viral genomes are far smaller


def norm_acc(accession):
    """Normalize an accession for exact lookup (case/whitespace only)."""
    return str(accession or '').strip().upper()


def base_acc(accession):
    """Versionless form: MW365399.1 -> MW365399."""
    return norm_acc(accession).split('.', 1)[0]


class SequenceIndex:
    def __init__(self, root, cache_dir):
        self.root = os.path.abspath(root)
        self.cache_dir = os.path.abspath(cache_dir)
        os.makedirs(self.cache_dir, exist_ok=True)
        self._lock = threading.Lock()
        self._build_lock = threading.Lock()

    # -- paths -------------------------------------------------------------
    def _src(self, key):
        return os.path.join(self.root, SOURCES[key])

    def _db(self, key):
        return os.path.join(self.cache_dir, 'seq_%s.db' % key)

    # -- build -------------------------------------------------------------
    def _needs_build(self, key):
        src, db = self._src(key), self._db(key)
        if not os.path.exists(db):
            return True
        try:
            st = os.stat(src)
            con = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
            try:
                row = con.execute(
                    "SELECT value FROM meta WHERE key='signature'").fetchone()
            finally:
                con.close()
            return not row or row[0] != '%d:%d' % (st.st_size, int(st.st_mtime))
        except (OSError, sqlite3.Error):
            return True

    def _build(self, key):
        src, db = self._src(key), self._db(key)
        if not os.path.exists(src):
            raise FileNotFoundError(src)
        st = os.stat(src)
        tmp = '%s.tmp.%d' % (db, os.getpid())
        if os.path.exists(tmp):
            os.remove(tmp)
        t0 = time.time()
        con = sqlite3.connect(tmp)
        try:
            con.execute('PRAGMA journal_mode=OFF')
            con.execute('PRAGMA synchronous=OFF')
            con.execute('CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)')
            con.execute('CREATE TABLE seq (acc TEXT PRIMARY KEY, base TEXT, '
                        'header TEXT, start INTEGER, end INTEGER, length INTEGER)')
            batch, n = [], 0
            with open(src, 'rb') as fh:
                line = fh.readline()
                while line:
                    if not line.startswith(b'>'):
                        line = fh.readline()
                        continue
                    header = line[1:].strip().decode('ascii', 'replace')
                    acc = norm_acc(header.split(None, 1)[0] if header else '')
                    start = fh.tell()
                    length = 0
                    while True:
                        prev = fh.tell()
                        nxt = fh.readline()
                        if not nxt or nxt.startswith(b'>'):
                            end = prev
                            line = nxt
                            break
                        length += len(nxt.strip())
                    if acc and end > start:
                        batch.append((acc, base_acc(acc), header, start, end, length))
                        n += 1
                    if len(batch) >= 5000:
                        con.executemany('INSERT OR REPLACE INTO seq VALUES (?,?,?,?,?,?)', batch)
                        batch = []
            if batch:
                con.executemany('INSERT OR REPLACE INTO seq VALUES (?,?,?,?,?,?)', batch)
            con.execute('CREATE INDEX idx_seq_base ON seq(base)')
            con.executemany('INSERT INTO meta VALUES (?,?)', [
                ('signature', '%d:%d' % (st.st_size, int(st.st_mtime))),
                ('source', SOURCES[key]),
                ('records', str(n)),
                ('built_at', time.strftime('%Y-%m-%dT%H:%M:%S')),
                ('build_ms', str(int((time.time() - t0) * 1000))),
            ])
            con.commit()
        finally:
            con.close()
        # Atomic publish: readers see either the old index or the new one.
        os.replace(tmp, db)

    def _ensure(self, key):
        if key not in SOURCES:
            raise KeyError('unknown sequence source %r' % key)
        if not self._needs_build(key):
            return
        with self._build_lock:
            if self._needs_build(key):
                self._build(key)

    # -- query -------------------------------------------------------------
    def _lookup(self, key, acc):
        self._ensure(key)
        db = self._db(key)
        con = sqlite3.connect('file:%s?mode=ro' % db, uri=True, timeout=30)
        try:
            row = con.execute(
                'SELECT acc, header, start, end, length FROM seq WHERE acc=?',
                (acc,)).fetchone()
            if not row:
                # Versionless input: return the highest version available.
                row = con.execute(
                    'SELECT acc, header, start, end, length FROM seq WHERE base=? '
                    'ORDER BY length(acc) DESC, acc DESC LIMIT 1',
                    (base_acc(acc),)).fetchone()
        finally:
            con.close()
        if not row:
            return None
        found, header, start, end, length = row
        with open(self._src(key), 'rb') as fh:
            fh.seek(start)
            block = fh.read(min(end - start, MAX_BLOCK))
        seq = block.replace(b'\n', b'').replace(b'\r', b'').decode('ascii', 'replace')
        return {'accession': found, 'header': header, 'length': length,
                'sequence': seq, 'source': key}

    def get(self, accession, source='auto'):
        """Return {'accession','header','length','sequence','source'} or None."""
        acc = norm_acc(accession)
        if not ACC_RE.match(acc):
            raise ValueError('invalid accession: %r' % accession)
        keys = ['ref', 'full'] if source == 'auto' else [source]
        for key in keys:
            hit = self._lookup(key, acc)
            if hit:
                return hit
        return None

    def stats(self):
        """Index state per source (read-only, cheap)."""
        out = {}
        for key, rel in SOURCES.items():
            src, db = self._src(key), self._db(key)
            item = {'source': rel, 'indexed': os.path.exists(db),
                    'file_bytes': os.path.getsize(src) if os.path.exists(src) else None}
            if item['indexed']:
                try:
                    con = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
                    try:
                        item.update(dict(con.execute('SELECT key, value FROM meta')))
                    finally:
                        con.close()
                except sqlite3.Error as exc:
                    item['error'] = str(exc)
            out[key] = item
        return out
