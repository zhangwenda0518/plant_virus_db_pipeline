# -*- coding: utf-8 -*-
"""SQLite-backed dataset store for the read-only REST API gateway.

每个数据集第一次被请求时，从源文件（TSV/CSV/JSON）构建一张 SQLite 表
（cache/<id>.db，先写临时文件再 os.replace，多 worker 竞争安全），之后全部
查询走 SQL。源文件 mtime 变化则自动重建 —— 数据月更后无需手动清理缓存。

查询能力：列过滤（精确匹配，COLLATE NOCASE）、多值 IN、q 模糊搜索、
排序（可声明数值列）、分页、字段裁剪。
"""
import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import tempfile
import threading


# ── 共享病毒名索引（ICTV / NCBI / 缩写 / 模糊）──
def _load_virus_names():
    try:
        import importlib.util as _ilu
        for _cand in (os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                                   'virus_names.py'),
                      '/opt/plant_virus_db/plant_virus_db_pipeline/virus_names.py'):
            if os.path.exists(_cand):
                _spec = _ilu.spec_from_file_location('pv_virus_names', _cand)
                _mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)
                return _mod
    except Exception as _e:  # pragma: no cover
        try:
            print('virus name index unavailable:', _e)
        except Exception:
            pass
    return None


_VIRUS_NAMES = _load_virus_names()

# SQLite LIKE ESCAPE '' written with chr() so the source stays escape-clean
_LIKE_ESCAPE_SQL = "ESCAPE " + chr(39) + chr(92) + chr(39)


def like_escape(term):
    """Escape LIKE wildcards; the SQL clauses use ESCAPE '\'."""
    bs = chr(92)
    return str(term).replace(bs, bs + bs).replace('%', bs + '%').replace('_', bs + '_')


def q_terms(q):
    """Query -> SQL needles. Adds ICTV/NCBI cross-names and typo fallbacks."""
    terms = [q]
    idx = getattr(_VIRUS_NAMES, 'names', None) if _VIRUS_NAMES is not None else None
    if idx is not None and idx.ready:
        for t in idx.expand(q, limit=8):
            if t and t not in terms:
                terms.append(t)
        if len(terms) == 1:
            for t in idx.close_terms(q, limit=5):
                if t not in terms:
                    terms.append(t)
    return terms[:8]


_PAGE_DEFAULT = 50
_PAGE_MAX = 1000


def canon(name):
    """列名 -> 查询参数规范名：小写，非字母数字折叠为下划线。"""
    return re.sub(r'[^a-z0-9]+', '_', str(name).lower()).strip('_')


def _coerce(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v)
    if s == '':
        return None
    if s.lower() == 'true':
        return 1
    if s.lower() == 'false':
        return 0
    if re.fullmatch(r'-?\d+', s) and abs(int(s)) < 2**62:
        return int(s)
    try:
        f = float(s)
        if math.isfinite(f):
            return f
    except (ValueError, OverflowError):
        pass
    return s


def _is_scalar(v):
    return v is None or isinstance(v, (str, int, float, bool))


class DatasetStore:
    def __init__(self, root, cache_dir):
        self.root = os.path.abspath(root)
        self.cache_dir = os.path.abspath(cache_dir)
        os.makedirs(self.cache_dir, exist_ok=True)
        self._local = threading.local()
        self._meta = {}          # ds_id -> {'columns': [...], 'count': int, 'built_for': mtime}
        self._build_locks = {}   # ds_id -> Lock
        self._locks_guard = threading.Lock()

    # ---------- 源数据迭代 ----------

    def _src_path(self, ds):
        return os.path.join(self.root, ds['path'])

    def _src_mtime(self, ds):
        if not ds.get('path'):  # custom 生成器没有单一源文件
            return 0.0
        try:
            return os.path.getmtime(self._src_path(ds))
        except OSError:
            return 0.0

    def iter_records(self, ds):
        """按注册格式产出扁平 dict 行。list/dict 值 JSON 编码进同名列。"""
        fmt = ds.get('format', 'tsv')
        path = self._src_path(ds) if ds.get('path') else None
        if fmt in ('tsv', 'csv'):
            # VMR 等来源文件不是纯 UTF-8：先按 UTF-8 解，失败退 Latin-1（保住重音字符）
            with open(path, 'rb') as fh:
                raw = fh.read()
            try:
                text = raw.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = raw.decode('latin-1')
            reader = csv.DictReader(io.StringIO(text, newline=''),
                                    delimiter='\t' if fmt == 'tsv' else ',')
            for row in reader:
                yield {k: v for k, v in row.items() if k is not None}
        elif fmt == 'json_list':
            with open(path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            for k in ds.get('record_path', []):
                data = data[k]
            for item in data:
                yield {k: (v if _is_scalar(v) else json.dumps(v, ensure_ascii=False))
                       for k, v in item.items()}
        elif fmt == 'json_dict':
            with open(path, 'r', encoding='utf-8') as fh:
                data = json.load(fh)
            for k in ds.get('record_path', []):
                data = data[k]
            for key, item in data.items():
                row = {'_key': key}
                if isinstance(item, dict):
                    for k, v in item.items():
                        row[k] = v if _is_scalar(v) else json.dumps(v, ensure_ascii=False)
                else:
                    row['value'] = item
                yield row
        elif fmt == 'custom':
            yield from ds['records'](self.root)
        else:
            raise ValueError('unknown format %r' % fmt)

    # ---------- 构建 ----------

    def _db_path(self, ds_id):
        return os.path.join(self.cache_dir, 'ds_%s.db' % ds_id)

    def _lock_for(self, ds_id):
        with self._locks_guard:
            if ds_id not in self._build_locks:
                self._build_locks[ds_id] = threading.Lock()
            return self._build_locks[ds_id]

    def _build(self, ds):
        ds_id = ds['id']
        src_mtime = self._src_mtime(ds)
        fd, tmp_path = tempfile.mkstemp(prefix='build_%s.' % ds_id, suffix='.db',
                                        dir=self.cache_dir)
        os.close(fd)
        columns, count = [], 0
        try:
            con = sqlite3.connect(tmp_path)
            try:
                first = True
                batch = []
                for row in self.iter_records(ds):
                    if first:
                        columns = list(row.keys())
                        cols_sql = ', '.join('"%s"' % c for c in columns)
                        con.execute('CREATE TABLE t (%s)' % cols_sql)
                        first = False
                    batch.append([_coerce(row.get(c)) for c in columns])
                    if len(batch) >= 5000:
                        con.executemany('INSERT INTO t VALUES (%s)'
                                        % ','.join('?' * len(columns)), batch)
                        count += len(batch)
                        batch = []
                if batch:
                    con.executemany('INSERT INTO t VALUES (%s)'
                                    % ','.join('?' * len(columns)), batch)
                    count += len(batch)
                if first:  # 空数据也要有表
                    con.execute('CREATE TABLE t (x)')
                    columns = ['x']
                for col in ds.get('filter', []):
                    con.execute('CREATE INDEX "ix_%s" ON t ("%s")' % (canon(col), col))
                con.commit()
            finally:
                con.close()
            # 元数据写进库自身，避免重启后重扫
            meta_con = sqlite3.connect(tmp_path)
            try:
                meta_con.execute('CREATE TABLE _meta (k TEXT PRIMARY KEY, v TEXT)')
                meta_con.executemany('INSERT INTO _meta VALUES (?,?)', [
                    ('columns', json.dumps(columns, ensure_ascii=False)),
                    ('count', str(count)),
                    ('src_mtime', repr(src_mtime)),
                ])
                meta_con.commit()
            finally:
                meta_con.close()
            os.replace(tmp_path, self._db_path(ds_id))
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        self._meta[ds_id] = {'columns': columns, 'count': count,
                             'built_for': src_mtime}

    def _ensure(self, ds):
        ds_id = ds['id']
        cached = self._meta.get(ds_id)
        src_mtime = self._src_mtime(ds)
        if cached and cached['built_for'] == src_mtime and os.path.exists(self._db_path(ds_id)):
            return
        with self._lock_for(ds_id):
            cached = self._meta.get(ds_id)
            if cached and cached['built_for'] == src_mtime and os.path.exists(self._db_path(ds_id)):
                return
            if ds.get('path') and not os.path.exists(self._src_path(ds)):
                raise FileNotFoundError('source missing: %s' % ds['path'])
            self._build(ds)

    def meta(self, ds):
        """返回 {'columns', 'count', 'exists'}；库未构建时 count 为 None（不触发构建）。"""
        ds_id = ds['id']
        cached = self._meta.get(ds_id)
        src_mtime = self._src_mtime(ds)
        if cached and cached['built_for'] == src_mtime:
            return {'columns': cached['columns'], 'count': cached['count'], 'exists': True}
        db = self._db_path(ds_id)
        if os.path.exists(db):
            try:
                con = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
                try:
                    rows = dict(con.execute('SELECT k, v FROM _meta').fetchall())
                finally:
                    con.close()
                if rows.get('src_mtime') == repr(src_mtime):
                    cols = json.loads(rows['columns'])
                    self._meta[ds_id] = {'columns': cols, 'count': int(rows['count']),
                                         'built_for': src_mtime}
                    return {'columns': cols, 'count': int(rows['count']), 'exists': True}
            except sqlite3.Error:
                pass
        return {'columns': ds.get('filter', []) + ds.get('search', []), 'count': None,
                'exists': False}

    # ---------- 查询 ----------

    def _conn(self, ds):
        self._ensure(ds)
        attr = 'con_%s' % ds['id']
        con = getattr(self._local, attr, None)
        db = self._db_path(ds['id'])
        if con is not None:
            try:
                con.execute('SELECT 1 FROM _meta')
                return con
            except sqlite3.Error:
                try:
                    con.close()
                except Exception:
                    pass
        con = sqlite3.connect('file:%s?mode=ro' % db, uri=True, timeout=30)
        setattr(self._local, attr, con)
        return con

    def _resolve_col(self, columns, name):
        want = canon(name)
        for c in columns:
            if canon(c) == want:
                return c
        return None

    def query(self, ds, args):
        """args: {canon_param: [values]}；返回 (rows, total, columns, notes)。"""
        con = self._conn(ds)
        columns = self.meta(ds)['columns']
        notes = []
        where, params = [], []
        for param, values in args.items():
            if param in ('q', 'sort', 'order', 'page', 'page_size', 'fields', 'exclude', 'pretty'):
                continue
            col = self._resolve_col(columns, param)
            if col is None:
                notes.append('ignored unknown filter: %s' % param)
                continue
            ph = ','.join('?' for _ in values)
            where.append('"%s" = ? COLLATE NOCASE' % col if len(values) == 1
                         else '"%s" IN (%s) COLLATE NOCASE' % (col, ph))
            params.extend(_coerce(v) for v in values)
        q = args.get('q', [None])[0]
        if q:
            search_cols = [self._resolve_col(columns, s) for s in ds.get('search', [])]
            search_cols = [c for c in search_cols if c]
            if search_cols:
                # 每个扩展词独立 OR：ICTV 名能命中 NCBI 命名列，反之亦然；
                # 别名没命中时 q_terms 还会补模糊近似名（拼写错误）。
                needles = ['%' + like_escape(t) + '%' for t in q_terms(q)]
                per_term = ' OR '.join(('"%s" LIKE ? ' + _LIKE_ESCAPE_SQL + ' COLLATE NOCASE') % c
                                       for c in search_cols)
                where.append('(' + ' OR '.join('(%s)' % per_term for _ in needles) + ')')
                for needle in needles:
                    params.extend([needle] * len(search_cols))
            else:
                notes.append('no searchable columns declared; q ignored')
        where_sql = (' WHERE ' + ' AND '.join(where)) if where else ''

        total = con.execute('SELECT COUNT(*) FROM t' + where_sql, params).fetchone()[0]

        sort = args.get('sort', [None])[0]
        order = 'DESC' if str(args.get('order', ['asc'])[0]).lower() == 'desc' else 'ASC'
        # 2026-11-29 P0: sort_sql 预初始化 —— 此前 sort 传未知列名时走 notes.append
        # 分支未赋值 sort_sql，UnboundLocalError → 所有数据集端点 500（已复现）。
        sort_sql = ''
        if sort:
            col = self._resolve_col(columns, sort)
            if col is None:
                notes.append('ignored unknown sort: %s' % sort)
            else:
                val = ('CAST("%s" AS REAL)' % col) if col in ds.get('numeric', []) \
                    else ('"%s" COLLATE NOCASE' % col)
                sort_sql = ' ORDER BY ("%s" IS NULL) ASC, %s %s' % (col, val, order)
        else:
            sort_sql = ''
        page = max(1, int(args.get('page', [1])[0] or 1))
        page_size = min(_PAGE_MAX, max(1, int(args.get('page_size', [_PAGE_DEFAULT])[0] or _PAGE_DEFAULT)))
        sql = 'SELECT * FROM t%s%s LIMIT ? OFFSET ?' % (where_sql, sort_sql)
        rows = con.execute(sql, params + [page_size, (page - 1) * page_size]).fetchall()

        keep = args.get('fields', [None])[0]
        drop = set(args.get('exclude', [None])[0].split(',')) if args.get('exclude', [None])[0] else set()
        drop |= set(ds.get('default_exclude', []))
        if keep:
            want = {canon(f) for f in keep.split(',')}
            idx = [i for i, c in enumerate(columns) if canon(c) in want] or None
            if idx is None:
                notes.append('fields matched nothing; returning defaults')
        else:
            idx = [i for i, c in enumerate(columns) if canon(c) not in {canon(d) for d in drop}] \
                if drop else None
        out = []
        for r in rows:
            if idx is not None:
                out.append({columns[i]: r[i] for i in idx})
            else:
                out.append(dict(zip(columns, r)))
        return out, total, columns, notes, page, page_size

    def aggregate(self, ds, args):
        """Grouped counts for one dataset.

        args: {canon_param: [values]} — group_by=col1[,col2[,col3]], optional
        filters (same semantics as query), q=, limit= (1..200, default 50).
        Returns (rows, total_groups, dims, notes); each row is
        {<group col>: value, ..., "count": n}, ordered by count desc.
        """
        con = self._conn(ds)
        columns = self.meta(ds)['columns']
        notes = []
        skip = ('group_by', 'limit', 'q', 'sort', 'order', 'page', 'page_size',
                'fields', 'exclude', 'pretty')
        raw = args.get('group_by', [''])
        raw = raw[0] if isinstance(raw, list) else raw
        requested = [d.strip() for d in str(raw or '').split(',') if d.strip()]
        if not requested:
            raise ValueError('group_by is required (1-3 comma-separated columns)')
        if len(requested) > 3:
            raise ValueError('group_by accepts at most 3 columns')
        dims = []
        for d in requested:
            col = self._resolve_col(columns, d)
            if col is None:
                raise ValueError('unknown group_by column: %s' % d)
            if col not in dims:
                dims.append(col)

        where, params = [], []
        for param, values in args.items():
            if param in skip:
                continue
            col = self._resolve_col(columns, param)
            if col is None:
                notes.append('ignored unknown filter: %s' % param)
                continue
            ph = ','.join('?' for _ in values)
            where.append('"%s" = ? COLLATE NOCASE' % col if len(values) == 1
                         else '"%s" IN (%s) COLLATE NOCASE' % (col, ph))
            params.extend(_coerce(v) for v in values)
        q = args.get('q', [None])[0]
        if q:
            search_cols = [self._resolve_col(columns, s) for s in ds.get('search', [])]
            search_cols = [c for c in search_cols if c]
            if search_cols:
                needles = ['%' + like_escape(t) + '%' for t in q_terms(q)]
                per_term = ' OR '.join(('"%s" LIKE ? ' + _LIKE_ESCAPE_SQL + ' COLLATE NOCASE') % c
                                       for c in search_cols)
                where.append('(' + ' OR '.join('(%s)' % per_term for _ in needles) + ')')
                for needle in needles:
                    params.extend([needle] * len(search_cols))
            else:
                notes.append('no searchable columns declared; q ignored')
        where_sql = (' WHERE ' + ' AND '.join(where)) if where else ''
        group_sql = ', '.join('"%s"' % c for c in dims)
        try:
            limit = int(args.get('limit', [50])[0] or 50)
        except (TypeError, ValueError):
            raise ValueError('limit must be an integer 1..200')
        if limit < 1 or limit > 200:
            raise ValueError('limit must be between 1 and 200')
        total_groups = con.execute(
            'SELECT COUNT(*) FROM (SELECT 1 FROM t%s GROUP BY %s)' % (where_sql, group_sql),
            params).fetchone()[0]
        order_sql = ', '.join('"%s" ASC' % c for c in dims)
        rows = con.execute(
            'SELECT %s, COUNT(*) AS count FROM t%s GROUP BY %s ORDER BY count DESC, %s LIMIT ?'
            % (group_sql, where_sql, group_sql, order_sql),
            params + [limit]).fetchall()
        out = []
        for r in rows:
            item = {c: r[i] for i, c in enumerate(dims)}
            item['count'] = r[-1]
            out.append(item)
        return out, total_groups, dims, notes

    def get_by_pk(self, ds, key):
        pk = ds.get('pk')
        if not pk:
            return None, None
        con = self._conn(ds)
        columns = self.meta(ds)['columns']
        col = self._resolve_col(columns, pk)
        if col is None:
            return None, None
        row = con.execute('SELECT * FROM t WHERE "%s" = ? COLLATE NOCASE' % col,
                          (key,)).fetchone()
        if row is None:
            return None, columns
        return dict(zip(columns, row)), columns

    def invalidate(self, ds_id=None):
        if ds_id:
            self._meta.pop(ds_id, None)
        else:
            self._meta.clear()
