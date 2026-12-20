"""Build the public statistics snapshot from aggregate fields, never individual jobs."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import os
from tempfile import NamedTemporaryFile

LAYERS = {
    'archive_headers': ('Archive · file headers', '全量归档 · 文件标题', 'records'),
    'archive_rows': ('Archive · metadata rows', '全量归档 · 元数据行', 'records'),
    'reference_records': ('Parent inventory · headers', '父集 · 文件标题', 'records'),
    'nr_records': ('Non-redundant · headers', '非冗余集 · 文件标题', 'records'),
    'representative_records': ('Representatives · headers', '代表集 · 文件标题', 'records'),
    'parent_species_labels': ('Parent inventory · distinct labels', '父集 · 不同标签', 'labels'),
    'taxids': ('Parent inventory · distinct TaxIDs', '父集 · 不同分类标识符', 'entries'),
    'full_sequences': ('Search index · indexed entries', '检索索引 · 已编入条目', 'entries')
}


def aggregate(path, now):
    dates = [(now.date()-timedelta(days=i)).isoformat() for i in reversed(range(7))]
    if not path.is_file():
        return {'available': False}
    # Group in SQLite. Neither account IDs, titles, job IDs nor service names are read.
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)) as conn:
        conn.execute('BEGIN')
        totals = dict(all=0, done=0, active=0, error=0, other=0)
        for status, n in conn.execute('SELECT lower(trim(status)), count(*) FROM jobs GROUP BY 1'):
            if status in ('finished','completed','complete','done','success','succeeded'):
                k='done'
            elif status in ('failed','error'):
                k='error'
            elif status in ('queued','pending','running','active','processing'):
                k='active'
            else:
                k='other'
            totals['all']+=n
            totals[k]+=n
        days=dict(conn.execute("SELECT date(created,'unixepoch'), count(*) FROM jobs "
                               "WHERE created>=? AND created<=? GROUP BY 1",
                               (datetime.fromisoformat(dates[0]).replace(tzinfo=timezone.utc).timestamp(),now.timestamp())))
    return dict(available=True, totals=totals, last7=dict(dates=dates, total=[days.get(d,0) for d in dates],series=[]),
                source='PVDP · UTC', by_service=[],top_last7=[])


def data_root(docs):
    if docs.parts[-3:] == ('src', 'web', 'site'):
        return docs.parents[2] / 'data' / 'site'
    return docs / 'data'


def build(docs, registry):
    now=datetime.now(timezone.utc).replace(microsecond=0)
    inv=json.loads((data_root(docs)/'platform_stats.json').read_bytes())['inventory']
    scale=[]
    for key,(label,zh,unit) in LAYERS.items():
        value=inv['fields'][key]['value']
        if type(value) is not int or value<0:
            raise ValueError('Invalid inventory count: '+key)
        scale.append(dict(key=key,label=label,label_zh=zh,value=value,unit=unit,page='/help/releases.html#counts'))
    result=dict(schema='pvdp.public-statistics/1',generated_at=now.isoformat(),as_of_date=now.date().isoformat(),
                data_scale=scale,inventory_timestamp=inv['statistics_generated'],
                candidate_edition=dict(edition=inv['edition'],status=inv['status']),
                usage=aggregate(registry,now),visitors={'available':False})
    return result


def write_snapshot(path,result):
    if path.is_symlink() or any(Path(str(path)+s).exists() for s in ('.gz','.br')):
        raise ValueError('Unexpected alias or compressed copy')
    if path.exists() and json.loads(path.read_bytes()).get('schema') != result['schema']:
        raise ValueError('Do not overwrite an independent statistics build')
    with NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write((json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode())
            f.flush();os.fsync(f.fileno());f.close()
            tmp.chmod(0o644);os.replace(tmp,path)
        finally:
            f.close();tmp.unlink(missing_ok=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--docs',type=Path,required=True)
    cli.add_argument('--registry',type=Path,required=True)
    cli.add_argument('--write',action='store_true')
    args=cli.parse_args()
    doc=build(args.docs,args.registry)
    if args.write:
        write_snapshot(data_root(args.docs)/'statistics.json',doc)
    print(doc['generated_at'],len(doc['data_scale']),'layers; registry available:',doc['usage']['available'])
