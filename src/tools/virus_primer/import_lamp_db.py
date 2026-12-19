#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立导入 LAMP 设计到已有 primer_database.db（不依赖 polars/Bio）。

用法:
  python import_lamp_db.py --db primer_database.db \
      --tsv designed_lamp/lamp_sets_merged.tsv [--replace]

作用:
- 建 `lamp_primers` 表（若不存在）；
- 清空旧 LAMP 行（--replace，默认 true）；
- 导入合并后的 LAMP TSV（含 accession / recommendation）；
- 为 LAMP-only 物种补 taxonomy 行（INSERT OR IGNORE）。
"""
import argparse
import csv
import sqlite3
import time

SCHEMA = '''
CREATE TABLE IF NOT EXISTS taxonomy (
    species_id INTEGER PRIMARY KEY AUTOINCREMENT,
    species_name TEXT NOT NULL UNIQUE,
    genus TEXT DEFAULT '',
    family TEXT DEFAULT '',
    order_name TEXT DEFAULT '',
    priority TEXT DEFAULT 'MEDIUM',
    num_sequences INTEGER DEFAULT 0,
    genome_length INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS species_alias (
    alias_name TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    source TEXT DEFAULT 'NCBI'
);
CREATE TABLE IF NOT EXISTS lamp_primers (
    lamp_id INTEGER PRIMARY KEY AUTOINCREMENT,
    species_name TEXT NOT NULL,
    segment TEXT DEFAULT '',
    accession TEXT DEFAULT '',
    set_id TEXT NOT NULL,
    rank INTEGER DEFAULT 0,
    score REAL DEFAULT 0,
    recommendation TEXT DEFAULT 'UNVALIDATED',
    product_bp INTEGER DEFAULT 0,
    n_isolates INTEGER DEFAULT 0,
    consensus_len INTEGER DEFAULT 0,
    method TEXT DEFAULT '',
    family TEXT DEFAULT '',
    genus TEXT DEFAULT '',
    f3_seq TEXT DEFAULT '', f3_pos INTEGER DEFAULT 0,
    f3_tm REAL DEFAULT 0, f3_gc REAL DEFAULT 0, f3_cov REAL DEFAULT 0,
    f2_seq TEXT DEFAULT '', f2_pos INTEGER DEFAULT 0,
    f2_tm REAL DEFAULT 0, f2_gc REAL DEFAULT 0, f2_cov REAL DEFAULT 0,
    f1_seq TEXT DEFAULT '', f1_pos INTEGER DEFAULT 0,
    f1_tm REAL DEFAULT 0, f1_gc REAL DEFAULT 0, f1_cov REAL DEFAULT 0,
    b1_seq TEXT DEFAULT '', b1_pos INTEGER DEFAULT 0,
    b1_tm REAL DEFAULT 0, b1_gc REAL DEFAULT 0, b1_cov REAL DEFAULT 0,
    b2_seq TEXT DEFAULT '', b2_pos INTEGER DEFAULT 0,
    b2_tm REAL DEFAULT 0, b2_gc REAL DEFAULT 0, b2_cov REAL DEFAULT 0,
    b3_seq TEXT DEFAULT '', b3_pos INTEGER DEFAULT 0,
    b3_tm REAL DEFAULT 0, b3_gc REAL DEFAULT 0, b3_cov REAL DEFAULT 0,
    fip_seq TEXT DEFAULT '', fip_tm REAL DEFAULT 0,
    bip_seq TEXT DEFAULT '', bip_tm REAL DEFAULT 0,
    lf_seq TEXT DEFAULT '', lf_pos INTEGER DEFAULT 0,
    lf_tm REAL DEFAULT 0, lf_cov REAL DEFAULT 0,
    lb_seq TEXT DEFAULT '', lb_pos INTEGER DEFAULT 0,
    lb_tm REAL DEFAULT 0, lb_cov REAL DEFAULT 0,
    cov_min REAL DEFAULT 0, cov_mean REAL DEFAULT 0,
    max_cross_pct REAL DEFAULT 0, max_self_pct REAL DEFAULT 0,
    f3_dg REAL DEFAULT 0, f2_dg REAL DEFAULT 0, f1_dg REAL DEFAULT 0,
    b1_dg REAL DEFAULT 0, b2_dg REAL DEFAULT 0, b3_dg REAL DEFAULT 0,
    lf_dg REAL DEFAULT 0, lb_dg REAL DEFAULT 0,
    context_start INTEGER DEFAULT 0, context_seq TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (species_name) REFERENCES taxonomy(species_name)
);
CREATE INDEX IF NOT EXISTS idx_lamp_species ON lamp_primers(species_name);
CREATE INDEX IF NOT EXISTS idx_lamp_score ON lamp_primers(score);
'''


def f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def i(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default='primer_database.db')
    ap.add_argument('--tsv',
                    default='designed_lamp/lamp_sets_merged.tsv')
    ap.add_argument('--no-replace', action='store_true')
    ap.add_argument('--alias-tsv', default=None,
                    help='NCBI 同义名映射 (alias_name, canonical_name)')
    ap.add_argument('--alias-only', action='store_true',
                    help='只导入同义名，不动 lamp_primers')
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    c = con.cursor()
    c.executescript(SCHEMA)
    # 旧表补展示列（3'DG / 序列上下文）
    for col, typ in [
            ('f3_dg', 'REAL DEFAULT 0'), ('f2_dg', 'REAL DEFAULT 0'),
            ('f1_dg', 'REAL DEFAULT 0'), ('b1_dg', 'REAL DEFAULT 0'),
            ('b2_dg', 'REAL DEFAULT 0'), ('b3_dg', 'REAL DEFAULT 0'),
            ('lf_dg', 'REAL DEFAULT 0'), ('lb_dg', 'REAL DEFAULT 0'),
            ('context_start', 'INTEGER DEFAULT 0'),
            ('context_seq', "TEXT DEFAULT ''")]:
        try:
            c.execute('ALTER TABLE lamp_primers ADD COLUMN %s %s'
                      % (col, typ))
        except sqlite3.OperationalError:
            pass
    if args.alias_tsv:
        c.execute('DELETE FROM species_alias')
        na = 0
        with open(args.alias_tsv, encoding='utf-8', errors='replace',
                  newline='') as af:
            for r in csv.DictReader(af, delimiter='\t'):
                a = (r.get('alias_name') or '').strip()
                can = (r.get('canonical_name') or '').strip()
                if a and can:
                    c.execute('INSERT OR REPLACE INTO species_alias '
                              '(alias_name, canonical_name, source) '
                              'VALUES (?,?,?)',
                              (a, can, r.get('source') or 'NCBI'))
                    na += 1
        print('aliases', na)
    if args.alias_only:
        con.commit()
        c.execute('SELECT COUNT(*) FROM species_alias')
        print('alias rows', c.fetchone()[0])
        con.close()
        return
    if not args.no_replace:
        c.execute('DELETE FROM lamp_primers')

    roles = ('f3', 'f2', 'f1', 'b1', 'b2', 'b3')
    n = 0
    t0 = time.time()
    with open(args.tsv, encoding='utf-8', errors='replace',
              newline='') as fh:
        rd = csv.DictReader(fh, delimiter='\t')
        for r in rd:
            sp = (r.get('species') or '').strip()
            if not sp:
                continue
            seg = (r.get('segment') or '').strip()
            rank = i(r.get('rank'))
            rec = (r.get('recommendation') or '').strip().upper()
            if rec not in ('RECOMMENDED', 'USABLE', 'NOT_RECOMMENDED'):
                sc, cov = f(r.get('score')), f(r.get('cov_min'))
                cross = f(r.get('max_cross_pct'))
                selfp = f(r.get('max_self_pct'))
                if sc >= 80 and cov >= 0.9 and cross < 60 and selfp < 60:
                    rec = 'RECOMMENDED'
                elif sc >= 60 and cov >= 0.8:
                    rec = 'USABLE'
                else:
                    rec = 'NOT_RECOMMENDED'
            c.execute(
                'INSERT OR IGNORE INTO taxonomy (species_name, family, '
                'genus, num_sequences, genome_length) VALUES (?,?,?,?,?)',
                (sp, (r.get('family') or '').strip(),
                 (r.get('genus') or '').strip(),
                 i(r.get('n_isolates')), i(r.get('consensus_len'))))
            set_id = (r.get('set_id') or '').strip()
            if not set_id:
                import hashlib
                h = hashlib.md5(
                    (sp + '|' + seg + '|' + str(rank)).encode('utf-8')
                ).hexdigest()[:6].upper()
                set_id = 'LM%02d-%s' % (rank, h)
            vals = []
            for role in roles:
                vals.extend([
                    (r.get('%s_seq' % role) or '').strip(),
                    i(r.get('%s_pos' % role)),
                    f(r.get('%s_tm' % role)),
                    f(r.get('%s_gc' % role)),
                    f(r.get('%s_cov' % role)),
                ])
            c.execute('''
                INSERT INTO lamp_primers (
                    species_name, segment, accession, set_id, rank, score,
                    recommendation, product_bp, n_isolates, consensus_len,
                    method, family, genus,
                    f3_seq, f3_pos, f3_tm, f3_gc, f3_cov,
                    f2_seq, f2_pos, f2_tm, f2_gc, f2_cov,
                    f1_seq, f1_pos, f1_tm, f1_gc, f1_cov,
                    b1_seq, b1_pos, b1_tm, b1_gc, b1_cov,
                    b2_seq, b2_pos, b2_tm, b2_gc, b2_cov,
                    b3_seq, b3_pos, b3_tm, b3_gc, b3_cov,
                    fip_seq, fip_tm, bip_seq, bip_tm,
                    lf_seq, lf_pos, lf_tm, lf_cov,
                    lb_seq, lb_pos, lb_tm, lb_cov,
                    cov_min, cov_mean, max_cross_pct, max_self_pct,
                    f3_dg, f2_dg, f1_dg, b1_dg, b2_dg, b3_dg,
                    lf_dg, lb_dg, context_start, context_seq, notes
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,
                          ?,?,?,?,?, ?,?,?,?,?, ?,?,?,?,?,
                          ?,?,?,?,?, ?,?,?,?,?, ?,?,?,?,?,
                          ?,?,?,?, ?,?,?,?, ?,?,?,?, ?,?,?,?,?,
                          ?,?,?,?,?,?,?,?,?,?)
            ''', (
                sp, seg, (r.get('accession') or '').strip(),
                set_id, rank, f(r.get('score')), rec,
                i(r.get('product_bp')), i(r.get('n_isolates')),
                i(r.get('consensus_len')), (r.get('method') or '').strip(),
                (r.get('family') or '').strip(),
                (r.get('genus') or '').strip(),
            ) + tuple(vals) + (
                (r.get('fip_seq') or '').strip(), f(r.get('fip_tm')),
                (r.get('bip_seq') or '').strip(), f(r.get('bip_tm')),
                (r.get('lf_seq') or '').strip(), i(r.get('lf_pos')),
                f(r.get('lf_tm')), f(r.get('lf_cov')),
                (r.get('lb_seq') or '').strip(), i(r.get('lb_pos')),
                f(r.get('lb_tm')), f(r.get('lb_cov')),
                f(r.get('cov_min')), f(r.get('cov_mean')),
                f(r.get('max_cross_pct')), f(r.get('max_self_pct')),
                f(r.get('f3_dg')), f(r.get('f2_dg')), f(r.get('f1_dg')),
                f(r.get('b1_dg')), f(r.get('b2_dg')), f(r.get('b3_dg')),
                f(r.get('lf_dg')), f(r.get('lb_dg')),
                i(r.get('context_start')),
                (r.get('context_seq') or '').strip(),
                (r.get('notes') or '').strip(),
            ))
            n += 1
    con.commit()
    c.execute('SELECT COUNT(*), COUNT(DISTINCT species_name) '
              'FROM lamp_primers')
    total, nsp = c.fetchone()
    c.execute('SELECT COUNT(*) FROM taxonomy')
    ntax = c.fetchone()[0]
    print('imported', n, 'lamp rows', total, 'species', nsp,
          'taxonomy', ntax, 'elapsed %.1fs' % (time.time() - t0))
    con.close()


if __name__ == '__main__':
    main()
