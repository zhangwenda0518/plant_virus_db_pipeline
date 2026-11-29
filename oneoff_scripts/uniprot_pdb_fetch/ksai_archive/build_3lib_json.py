# -*- coding: utf-8 -*-
"""三库合并组装器：uniref90 + uniprot + small_bfd 的 per-query a3m 合并 → 11,010 个三库版 AF3 JSON。

平铺文件结构（已验证）：空 entry（seq 长度 0）= 段分隔，其 header = 下一段的 query id；
段内首条满 entry 与空 entry 同 header（query 自身），其余为 hits。

输出：/root/pv/premsa_json3/{qid}.json（三库合并版，hit 按 header 去重）。
"""
import json
import os

FILES = [
    ("/root/pv/msa_out/msa_uniref90_db.a3m", "uniref90"),
    ("/root/pv/msa_out/msa_uniprot_cluster_annot_db.a3m", "uniprot"),
    ("/root/pv/msa_out/msa_small_bfd_db.a3m", "small_bfd"),
]
OUT = "/root/pv/premsa_json3"
os.makedirs(OUT, exist_ok=True)


def parse_flat(path):
    """流式产出 (qid, [(hit_header, seq), ...])——空 entry 分段。"""
    f = open(path)
    line = f.readline()
    qid = None
    seg = []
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
                if qid is not None:
                    yield qid, seg
                qid = h
                seg = []
            else:
                seg.append((h, ''.join(ss)))
            line = line2
        else:
            line = f.readline()
    f.close()
    if qid is not None:
        yield qid, seg


# 逐库解析到内存 dict（机器 1TB 内存，无压力）
stores = {}
for path, tag in FILES:
    d = {}
    for qid, seg in parse_flat(path):
        d[qid] = seg
    stores[tag] = d
    print(f'{tag}: {len(d)} queries', flush=True)

all_qids = set(stores['uniref90'])
for tag in ('uniprot', 'small_bfd'):
    all_qids |= set(stores[tag])
print('union qids:', len(all_qids), flush=True)

n_json = 0
n_skipped = 0
for qid in sorted(all_qids):
    merged = {}
    qseq = None
    for tag, d in stores.items():
        seg = d.get(qid)
        if not seg:
            continue
        for h, s in seg:
            if h not in merged:
                merged[h] = s
    if not merged:
        n_skipped += 1
        continue
    # query 序列取自任一库的自身条目（优先 uniref90）
    for tag, d in stores.items():
        seg = d.get(qid)
        if seg:
            for h, s in seg:
                if h == qid:
                    qseq = s.upper().replace('-', '')
            break
    if not qseq or len(qseq) < 20:
        n_skipped += 1
        continue
    a3m = '\n'.join('>' + h + '\n' + s for h, s in merged.items())
    j = {'name': qid,
         'sequences': [{'protein': {'id': 'A', 'sequence': qseq,
                                    'unpairedMsa': a3m, 'pairedMsa': '', 'templates': []}}],
         'modelSeeds': [1], 'dialect': 'alphafold3', 'version': 1}
    with open(f'{OUT}/{qid}.json', 'w') as f:
        json.dump(j, f)
    n_json += 1

print('3-lib JSONs written:', n_json, '| skipped:', n_skipped, flush=True)
