# -*- coding: utf-8 -*-
"""把全量症状采集切成 N 个分片并行跑（每个分片一个独立进程，日志写文件）。

子进程 stdout 直接重定向到文件（不用 PIPE，避免 Windows 沙箱下管道受限）。
中断后直接重跑本脚本即可：各分片带 --resume，已抓到症状句的病毒会跳过。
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


def shards_done(tag: str) -> int:
    n = 0
    for p in OUT.glob('sym_%s*/symptoms.jsonl' % tag):
        with open(p, encoding='utf-8') as f:
            n += sum(1 for line in f if line.strip())
    return n


def main(prefix: str = 'full', nshards: int = 8, fetches: int = 2):
    LOGS.mkdir(parents=True, exist_ok=True)
    batch = json.loads((HERE / 'batch/all_uncovered.json').read_text(encoding='utf-8'))
    total = len(batch)
    print('批次 %d 个病毒，分成 %d 片，每片约 %d 个' % (total, nshards, total // nshards), flush=True)
    procs, logs = [], []
    for i in range(nshards):
        tag = '%s%d' % (prefix, i)
        log = LOGS / ('%s.log' % tag)
        logs.append(log)
        fh = open(log, 'ab')
        cmd = [PY, str(HERE / 'harvest_symptoms.py'), '--tag', tag,
               '--batch', '--shard', '%d/%d' % (i, nshards),
               '--fetches', str(fetches), '--resume']
        procs.append((tag, subprocess.Popen(cmd, cwd=str(HERE), stdout=fh,
                                            stderr=subprocess.STDOUT), fh))
        print('  启动 %s → %s' % (tag, log.name), flush=True)
        time.sleep(1.5)          # 错开启动，避免同时打 API
    t0 = time.time()
    while True:
        alive = [(t, p) for t, p, _ in procs if p.poll() is None]
        agg = {'updated': datetime.now().isoformat(timespec='seconds'),
               'total_viruses': total, 'shards': {}}
        sents = ok = 0
        for tag, _p, _fh in procs:
            d = OUT / ('sym_' + tag)
            s = d / 'summary.json'
            pr = d / 'progress.json'
            if s.exists():
                agg['shards'][tag] = json.loads(s.read_text(encoding='utf-8'))
            elif pr.exists():
                agg['shards'][tag] = json.loads(pr.read_text(encoding='utf-8'))
            if s.exists():
                j = json.loads(s.read_text(encoding='utf-8'))
                ok += j.get('with_sentences') or 0
                sents += j.get('sentences') or 0
            elif pr.exists():
                j = json.loads(pr.read_text(encoding='utf-8'))
                ok += j.get('ok') or 0
                sents += j.get('sentences') or 0
        agg['with_sentences'] = ok
        agg['sentences'] = sents
        agg['elapsed_min'] = round((time.time() - t0) / 60, 1)
        agg['running_shards'] = [t for t, _ in alive]
        (OUT / 'full_progress.json').write_text(json.dumps(agg, ensure_ascii=False, indent=1),
                                                encoding='utf-8')
        print('[%s] 完成 %d/%d，有症状句 %d，句数 %d，运行中 %d 片'
              % (datetime.now().strftime('%H:%M'), agg.get('with_sentences', 0), total, ok, sents,
                 len(alive)), flush=True)
        if not alive:
            break
        time.sleep(60)
    for tag, p, fh in procs:
        fh.close()
        print('%s exit=%s' % (tag, p.returncode))
    print('全部结束，耗时 %.1f 分钟' % ((time.time() - t0) / 60))


if __name__ == '__main__':
    prefix = sys.argv[1] if len(sys.argv) > 1 else 'full'
    nshards = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    fetches = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    main(prefix, nshards=nshards, fetches=fetches)
