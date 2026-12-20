"""Recheck saved account metadata only; never access artifact bodies or change baselines."""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from urllib.request import urlopen
from functools import lru_cache


@lru_cache(maxsize=128)
def current(key):
    if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}',key):
        return None
    url = '5010/api/v1/stats/dashboard' if key=='dashboard' else '5000/api/agent/counts/'+key
    try:
        with urlopen('http://127.0.0.1:'+url, timeout=12) as res:
            obj=json.load(res)
        if key=='dashboard':
            return obj['generated_at']
        d=obj['counts']
        return ':'.join('' if d[x] is None else str(d[x]) for x in ('cache_version','rows','distinct','missing'))
    except (OSError,KeyError,ValueError):
        return None


def review(path, lookup=current):
    if not path.is_file():
        raise FileNotFoundError(path)
    db=sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=10)
    try:
        if 'snapshot' not in {r[1] for r in db.execute('pragma table_info(agent_artifacts)')}:
            return 0
        db.execute('CREATE TABLE IF NOT EXISTS artifact_reviews(file_id TEXT PRIMARY KEY, checked INTEGER, state TEXT, changes TEXT)')
        db.execute('CREATE TRIGGER IF NOT EXISTS clear_file_reviews AFTER DELETE ON agent_artifacts BEGIN DELETE FROM artifact_reviews WHERE file_id=OLD.id; END')
        db.execute('DELETE FROM artifact_reviews WHERE file_id IN (SELECT id FROM agent_artifacts WHERE deleted=1)')
        db.commit()
        rows=db.execute("SELECT id,snapshot FROM agent_artifacts WHERE deleted=0 AND snapshot!=''").fetchall()
        for fid,raw in rows:
            try:
                old=json.loads(raw)
                if not isinstance(old,dict) or not 1<=len(old)<=5:
                    continue
            except ValueError:
                continue
            delta={k:v for k,v in ((k,lookup(k)) for k in old) if not v or (v!=old[k] and v.split(':')[0]!=old[k])}
            state='changed' if any(delta.values()) else 'unavailable' if delta else 'current'
            with db:
                db.execute('INSERT OR REPLACE INTO artifact_reviews SELECT id,?,?,? FROM agent_artifacts WHERE id=? AND deleted=0 AND snapshot=?',
                           (int(time.time()),state,json.dumps(delta),fid,raw))
        return len(rows)
    finally:
        db.close()


if __name__=='__main__':
    print('Checked:',review(Path(sys.argv[1]).resolve()))
