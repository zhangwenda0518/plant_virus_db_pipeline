# -*- coding: utf-8 -*-
"""把回源重建（reground.py）切成 N 片并行跑，日志写 logs/rg<N>.log，聚合进度写 out/rg_progress.json。

中断后重跑即可：分片带 --resume，已完成的病毒跳过。
用法：python run_reground.py [prefix] [nshards] [max_pages]
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / 'out'
LOGS = HERE / 'logs'
PY = sys.executable


def main(prefix: str = 'rg', nshards: int = 16, max_pages: int = 5):
    LOGS.mkdir(parents=True, exist_ok=True)
    batch = json.loads((HERE / 'batch/all_uncovered.json').read_text(encoding='utf-8'))
    total = len(batch)
    print('回源重建 %d 个病毒，%d 片，每片约 %d 个，每病毒最多抓 %d 页'
          % (total, nshards, total // nshards, max_pages), flush=True)
    procs = []
    for i in range(nshards):
        tag = '%s%d' % (prefix, i)
        log = LOGS / ('%s.log' % tag)
        fh = open(log, 'ab')
        cmd = [PY, str(HERE / 'reground.py'), '--tag', tag,
               '--shard', '%d/%d' % (i, nshards), '--max-pages', str(max_pages), '--resume']
        procs.append((tag, subprocess.Popen(cmd, cwd=str(HERE), stdout=fh,
                                            stderr=subprocess.STDOUT), fh))
        print('  启动 %s → %s' % (tag, log.name), flush=True)
        time.sleep(1.2)
    t0 = time.time()
    while True:
        alive = [(t, p) for t, p, _ in procs if p.poll() is None]
        done = withv = 0
        for tag, _p, _fh in procs:
            d = OUT / ('rg_' + tag)
            for fn, keys in (('summary.json', ('viruses', 'with_verified')),
                             ('progress.json', ('done', 'with_verified'))):
                f = d / fn
                if f.exists():
                    j = json.loads(f.read_text(encoding='utf-8'))
                    done = max(done, 0)
                    break
            f = d / 'summary.json'
            if f.exists():
                j = json.loads(f.read_text(encoding='utf-8'))
                done += j.get('viruses') or 0
                withv += j.get('with_verified') or 0
            else:
                f = d / 'regrounded.jsonl'
                if f.exists():
                    n = v = 0
                    with open(f, encoding='utf-8') as fh:
                        for line in fh:
                            if not line.strip():
                                continue
                            n += 1
                            try:
                                if (json.loads(line).get('n_verified') or 0) > 0:
                                    v += 1
                            except Exception:
                                pass
                    done += n
                    withv += v
        agg = {'updated': datetime.now().isoformat(timespec='seconds'),
               'total_viruses': total, 'done': done, 'with_verified': withv,
               'pct_verified': round(100.0 * withv / max(done, 1), 1),
               'elapsed_min': round((time.time() - t0) / 60, 1),
               'running_shards': len(alive)}
        (OUT / 'rg_progress.json').write_text(json.dumps(agg, ensure_ascii=False, indent=1),
                                              encoding='utf-8')
        print('[%s] 完成 %d/%d，有可核对症状 %d（%.0f%%），运行中 %d 片，已用 %.0f min'
              % (datetime.now().strftime('%H:%M'), done, total, withv, agg['pct_verified'],
                 len(alive), agg['elapsed_min']), flush=True)
        if not alive:
            break
        time.sleep(45)
    for tag, p, fh in procs:
        fh.close()
        print('%s exit=%s' % (tag, p.returncode))
    print('全部结束，耗时 %.1f 分钟' % ((time.time() - t0) / 60))


if __name__ == '__main__':
    prefix = sys.argv[1] if len(sys.argv) > 1 else 'rg'
    nshards = int(sys.argv[2]) if len(sys.argv) > 2 else 16
    max_pages = int(sys.argv[3]) if len(sys.argv) > 3 else 5
    main(prefix, nshards=nshards, max_pages=max_pages)
