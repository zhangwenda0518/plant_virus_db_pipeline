# -*- coding: utf-8 -*-
"""平铺 a3m → 11,017 AF3 JSON（手动顺序读取状态机，无迭代器嵌套问题）。"""
import json
import os

OUT = "/root/pv/premsa_json"
os.makedirs(OUT, exist_ok=True)

n_json = 0
skipped = 0
qid = None
seg = []

def flush(qid, seg):
    global n_json, skipped
    seqs = [(h, ''.join(ss)) for h, ss in seg if ''.join(ss)]
    qseq = None
    for h, s in seqs:
        if h == qid:
            qseq = s
            break
    if qseq is None or len(qseq) < 20:
        skipped += 1
        return
    qseq = qseq.upper().replace('-', '')
    a3m = '\n'.join('>' + h + '\n' + s for h, s in seqs)
    j = {'name': qid,
         'sequences': [{'protein': {'id': 'A', 'sequence': qseq,
                                    'unpairedMsa': a3m, 'pairedMsa': '', 'templates': []}}],
         'modelSeeds': [1], 'dialect': 'alphafold3', 'version': 1}
    with open(f'{OUT}/{qid}.json', 'w') as f:
        json.dump(j, f)
    n_json += 1

f = open('/root/pv/msa_out/msa_uniref90_db.a3m')
line = f.readline()
while line:
    line = line.rstrip('\n')
    if line.startswith('>'):
        h = line[1:]
        ss = []
        line2 = f.readline()
        while line2 and not line2.startswith('>'):
            ss.append(line2.rstrip('\n'))
            line2 = f.readline()
        if len(ss) == 0:
            flush(qid, seg)
            qid = h
            seg = []
        else:
            seg.append((h, ss))
        line = line2
    else:
        line = f.readline()
f.close()
flush(qid, seg)

print('JSONs written:', n_json, '| skipped:', skipped)
import glob
print('files on disk:', len(glob.glob(OUT + '/*.json')))
