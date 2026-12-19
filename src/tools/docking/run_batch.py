#!/usr/bin/env python3
"""批量对接编排: 病毒蛋白受体 × 抗病毒化合物库 → 排名表.

用法:
    venv/Scripts/python.exe run_batch.py --receptors <pdb文件...> [--limit N] [--cpu 8]

流程(每个受体):
    1. prep_receptor.py 清洗结构 → D:/acdrun/rec_<id>/rec.pdb + 盲对接盒
    2. acd batch(venv 内, 注入 PATH/BABEL_DATADIR)→ D:/acdrun/batch_<id>/
    3. 收集 batch_scores.csv 聚合 → results/docking_results.tsv

说明:
    - 对接工作区必须为纯 ASCII 路径(RDKit Windows 不能写中文路径)
    - venv 打过补丁: subprocess 解码 errors=replace(core.py/engines.py)
    - vina.exe 放在 venv/Scripts/ 下(ACD 优先从 PATH 找 vina)
"""
import argparse
import csv
import os
import subprocess
import sys
import shutil
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV_SCRIPTS = HERE / 'venv' / 'Scripts'
RUN_ROOT = Path('D:/acdrun')
RESULTS = HERE / 'results'

def acd_env():
    env = os.environ.copy()
    env['PATH'] = f"{VENV_SCRIPTS}{os.pathsep}{env.get('PATH','')}"
    env['BABEL_DATADIR'] = str(HERE / 'venv' / 'Lib' / 'site-packages' / 'openbabel' / 'bin' / 'data')
    return env

def prep_receptor(struct_path: Path, tag: str):
    """清洗结构并计算盲对接盒, 返回 (rec.pdb 路径, center, size)."""
    rec_dir = RUN_ROOT / f'rec_{tag}'
    rec_dir.mkdir(parents=True, exist_ok=True)
    rec_pdb = rec_dir / 'rec.pdb'
    r = subprocess.run(
        [str(VENV_SCRIPTS / 'python.exe'), '-I', str(HERE / 'prep_receptor.py'),
         str(struct_path), '--out', str(rec_pdb)],
        capture_output=True, text=True, errors='replace', timeout=600,
    )
    if r.returncode != 0 or not rec_pdb.exists():
        raise RuntimeError(f"prep failed for {tag}: {r.stderr[-500:]}")
    center = size = None
    for line in r.stdout.splitlines():
        if line.startswith('CENTER'):
            center = tuple(float(v) for v in line.split()[1:4])
        elif line.startswith('SIZE'):
            size = tuple(int(v) for v in line.split()[1:4])
    if not (center and size):
        raise RuntimeError(f"no box computed for {tag}")
    return rec_pdb, center, size

def run_batch_for_receptor(rec_pdb, center, size, smi_file, outdir, cpu, limit):
    smi = Path(smi_file).resolve()
    lig_dir = RUN_ROOT / 'ligands'
    lig_dir.mkdir(parents=True, exist_ok=True)
    if limit:
        lines = [l for l in smi.read_text(encoding='utf-8').splitlines() if l.strip()][:limit]
        smi = lig_dir / smi.name
        smi.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    cmd = [
        str(VENV_SCRIPTS / 'acd.exe'), 'batch',
        '--receptor', str(rec_pdb),
        '--ligands', str(smi),
        '--center', 'manual',
        '--cx', str(center[0]), '--cy', str(center[1]), '--cz', str(center[2]),
        '--bx', str(size[0]), '--by', str(size[1]), '--bz', str(size[2]),
        '--cpu', str(cpu),
        '-o', str(outdir),
    ]
    print(f"[run] {' '.join(cmd)}", flush=True)
    t0 = time.time()
    r = subprocess.run(cmd, env=acd_env(), capture_output=True, text=True,
                       errors='replace', timeout=3600 * 12)
    dur = time.time() - t0
    log_path = outdir / 'acd_run.log'
    outdir.mkdir(parents=True, exist_ok=True)
    log_path.write_text((r.stdout or '') + '\n---STDERR---\n' + (r.stderr or ''), encoding='utf-8')
    print(f"[done] {outdir.name} in {dur/60:.1f} min, rc={r.returncode}", flush=True)
    return r.returncode == 0

def collect(outdir: Path, tag: str, acc: list):
    scores = outdir / 'batch_scores.csv'
    if not scores.exists():
        print(f"[warn] no batch_scores.csv in {outdir}")
        return
    with open(scores, encoding='utf-8') as f:
        for row in csv.DictReader(f):
            row['receptor_tag'] = tag
            acc.append(row)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--receptors', nargs='+', required=True, help='结构文件路径(.cif/.pdb)')
    ap.add_argument('--ligands', default=str(HERE / 'docking_inputs' / 'antiviral_compounds.smi'))
    ap.add_argument('--limit', type=int, default=0, help='只取前 N 个化合物(调试用)')
    ap.add_argument('--cpu', type=int, default=8)
    args = ap.parse_args()

    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    acc = []
    for struct in args.receptors:
        struct = Path(struct)
        tag = struct.stem
        outdir = RUN_ROOT / f'batch_{tag}'
        outdir.mkdir(parents=True, exist_ok=True)
        print(f"=== receptor {tag} ===", flush=True)
        try:
            rec_pdb, center, size = prep_receptor(struct, tag)
            ok = run_batch_for_receptor(rec_pdb, center, size, args.ligands, outdir, args.cpu, args.limit)
            if ok:
                collect(outdir, tag, acc)
        except Exception as e:
            print(f"[fail] {tag}: {e}", flush=True)

    # 聚合: 找 score 列
    if acc:
        fields = list(acc[0].keys())
        # 找 Vina 亲和力列(常见: affinity / score / binding)
        score_col = next((c for c in fields
                          if c != 'receptor_tag' and
                          ('affinity' in c.lower() or 'score' in c.lower())),
                         fields[-1])
        # join 化合物元数据(名称/关联病毒)
        meta_file = HERE / 'docking_inputs' / 'compound_metadata.tsv'
        meta = {}
        if meta_file.exists():
            with open(meta_file, encoding='utf-8') as f:
                for m in csv.DictReader(f, delimiter='\t'):
                    meta[m['dock_name']] = m
        for r in acc:
            m = meta.get(r.get('Name', ''), {})
            r['compound_name'] = m.get('compound_name', '')
            r['linked_viruses'] = m.get('viruses', '')
        fields += ['compound_name', 'linked_viruses']
        acc.sort(key=lambda r: float(r[score_col]))
        out_tsv = RESULTS / f'docking_results_{time.strftime("%Y%m%d")}.tsv'
        with open(out_tsv, 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=fields, delimiter='\t')
            w.writeheader()
            w.writerows(acc)
        print(f"[agg] {len(acc)} rows → {out_tsv}")
        # 拷回各受体批次分数
        for struct in args.receptors:
            tag = Path(struct).stem
            src = RUN_ROOT / f'batch_{tag}' / 'batch_scores.csv'
            if src.exists():
                shutil.copy2(src, RESULTS / f'batch_scores_{tag}.csv')
    else:
        print('[agg] no results')

if __name__ == '__main__':
    main()
