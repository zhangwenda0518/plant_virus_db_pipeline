#!/usr/bin/env python3
"""绘图工具执行器(server.py 以子进程调用, 隔离 PyMOL/RDKit 重依赖)."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
RUN = Path('D:/acdrun')
FIG_OUT = RUN / 'webfigs'
STATIC_FIGS = HERE / 'static' / 'figures'
VENV_PY = PKG / 'venv' / 'Scripts' / 'python.exe'

def env_with_acd():
    env = os.environ.copy()
    env['PATH'] = str(PKG / 'venv' / 'Scripts') + os.pathsep + env.get('PATH', '')
    env['BABEL_DATADIR'] = str(PKG / 'venv' / 'Lib' / 'site-packages' / 'openbabel' / 'bin' / 'data')
    return env

def publish(paths):
    STATIC_FIGS.mkdir(parents=True, exist_ok=True)
    urls = []
    for p in paths:
        p = Path(p)
        shutil.copy2(p, STATIC_FIGS / p.name)
        urls.append('/figures/' + p.name)
    return urls

def pose1_path(receptor, cid):
    src = RUN / ('batch_' + receptor) / cid / (cid + '_pv_ready.sdf')
    if not src.exists():
        raise SystemExit('pose not found: ' + str(src))
    FIG_OUT.mkdir(parents=True, exist_ok=True)
    one = FIG_OUT / (cid + '_pose1.sdf')
    if not one.exists():
        from rdkit import Chem
        supp = Chem.SDMolSupplier(str(src))
        mols = [m for m in supp if m is not None]
        w = Chem.SDWriter(str(one))
        w.write(mols[0])
        w.close()
    return one

def run_py(script, args):
    r = subprocess.run([str(VENV_PY), '-I', str(PKG / script)] + args,
                       capture_output=True, text=True, errors='replace', timeout=1200)
    if r.returncode != 0:
        raise SystemExit('tool failed: ' + script + '\n' + (r.stderr or r.stdout)[-800:])
    return r.stdout

def colors_for(k):
    return [('grey80', 'yellow'), ('marine', 'green'),
            ('forest', 'salmon'), ('pink', 'violet')][k % 4]

def main():
    tool = sys.argv[1]
    a = json.loads(sys.argv[2])
    images, text = [], ''
    FIG_OUT.mkdir(parents=True, exist_ok=True)

    if tool == 'list_available_data':
        sys.path.insert(0, str(PKG))
        from receptor_lookup import lookup as _lk
        items = []
        for d in sorted(RUN.glob('batch_*')):
            tag = d.name.replace('batch_', '')
            sc = d / 'batch_scores.csv'
            n, best = 0, None
            if sc.exists():
                import csv
                rows = list(csv.DictReader(open(sc, encoding='utf-8')))
                rows = list(csv.DictReader(open(sc, encoding='utf-8')))
                n = len(rows)
                best = min(float(r['Top Score']) for r in rows)
            items.append(dict(receptor=tag, label=_lk(tag), n=n, best=best))
        text = json.dumps(items, ensure_ascii=False)

    elif tool == 'get_top_scores':
        tag = a['receptor']
        import csv
        sc = RUN / ('batch_' + tag) / 'batch_scores.csv'
        meta = {}
        mp = PKG / 'docking_inputs' / 'compound_metadata.tsv'
        if mp.exists():
            # 同一 CID 可能有别名行(如 Berberine / Ber): 正名取活性证据最多的一行, 病毒取并集
            for m in csv.DictReader(open(mp, encoding='utf-8'), delimiter='	'):
                key = m['dock_name']
                old = meta.get(key)
                if old is None:
                    meta[key] = dict(m)
                    continue
                if int(m.get('n_activity_rows') or 0) > int(old.get('n_activity_rows') or 0):
                    vir = '; '.join(dict.fromkeys(x.strip() for x in (old.get('viruses', '') + '; ' + m.get('viruses', '')).split(';') if x.strip()))
                    meta[key] = dict(m, viruses=vir)
                else:
                    vir = '; '.join(dict.fromkeys(x.strip() for x in (old.get('viruses', '') + '; ' + m.get('viruses', '')).split(';') if x.strip()))
                    old['viruses'] = vir
        rows = list(csv.DictReader(open(sc, encoding='utf-8')))
        rows.sort(key=lambda r: float(r['Top Score']))
        n = int(a.get('n', 10))
        out = []
        for r in rows[:n]:
            m = meta.get(r['Name'], {})
            out.append(dict(id=r['Name'], name=m.get('compound_name', ''), score=float(r['Top Score']),
                            viruses=m.get('viruses', '')))
        text = json.dumps(out, ensure_ascii=False)

    elif tool == 'draw_affinity_ranking':
        tag = a['receptor']
        n = str(int(a.get('n', 15)))
        run_py('make_bar.py', ['--scores', str(RUN / ('batch_' + tag) / 'batch_scores.csv'),
                               '--meta', str(PKG / 'docking_inputs' / 'compound_metadata.tsv'),
                               '--out', str(FIG_OUT), '--top', n])
        src = FIG_OUT / 'affinity_ranking.png'
        dst = FIG_OUT / ('rank_%s.png' % tag)
        src.rename(dst)
        images = publish([dst])
        text = 'affinity ranking generated'

    elif tool == 'draw_2d_diagram':
        tag, cid = a['receptor'], a['compound_id']
        pose = pose1_path(tag, cid)
        out_png = FIG_OUT / ('ds2d_%s_%s.png' % (cid, tag))
        run_py('ds2d.py', ['--receptor', str(RUN / ('rec_' + tag) / 'rec.pdb'),
                           '--pose-sdf', str(pose), '--out', str(out_png),
                           '--title', '%s - %s' % (a.get('label', cid), tag)])
        images = publish([out_png])
        text = 'DS-style 2D interaction diagram generated'

    elif tool == 'render_3d_figure':
        tag, cid = a['receptor'], a['compound_id']
        pose = pose1_path(tag, cid)
        pfx = FIG_OUT / ('pub3d_%s_%s' % (cid, tag))
        cart = a.get('cartoon', 'grey80')
        ligc = a.get('lig_carbon', 'yellow')
        run_py('pubfigure_pymol.py', [str(RUN / ('rec_' + tag) / 'rec.pdb'),
                                      str(pose), str(pfx),
                                      '--cartoon', cart, '--lig-carbon', ligc])
        images = publish([Path(str(pfx) + '_overview.png'), Path(str(pfx) + '_zoom.png')])
        text = '3D overview + zoom rendered'

    elif tool == 'compose_publication_figure':
        tag = a['receptor']
        style = int(a.get('style', 2))
        sys.path.insert(0, str(PKG))
        from receptor_lookup import lookup
        rlab = lookup(tag)
        parts = []
        for k, item in enumerate(a['compound_ids']):
            if isinstance(item, dict):
                cid = item['cid']
                label = item.get('label', cid)
                score = item.get('score', '')
            else:
                cid = label = item
                score = ''
            pose = pose1_path(tag, cid)
            pfx = FIG_OUT / ('pub2_%s_%s' % (cid, tag))
            cart, ligc = colors_for(k)
            run_py('pubfigure_pymol.py', [str(RUN / ('rec_' + tag) / 'rec.pdb'),
                                          str(pose), str(pfx),
                                          '--cartoon', cart, '--lig-carbon', ligc])
            ds2d_png = FIG_OUT / ('ds2d_%s_%s.png' % (cid, tag))
            run_py('ds2d.py', ['--receptor', str(RUN / ('rec_' + tag) / 'rec.pdb'),
                               '--pose-sdf', str(pose), '--out', str(ds2d_png)])
            parts.append('%s,%s,%s,%s,%s' % ('ABC'[k], cid, label, score, ds2d_png))
        out_png = FIG_OUT / ('pubfig_%s_style%d.png' % (tag, style))
        cmd = [str(VENV_PY), '-I', str(PKG / 'compose_pubfigure.py'),
               'style2' if style == 2 else 'style1', '--out', str(out_png)]
        if style == 2:
            cmd += ['--pairs'] + parts + ['--receptor-label', rlab]
        else:
            cid0 = a['compound_ids'][0]
            cid0 = cid0['cid'] if isinstance(cid0, dict) else cid0
            label0 = a['compound_ids'][0].get('label', cid0) if isinstance(cid0, dict) else cid0
            cmd += ['--overview', str(FIG_OUT / ('pub2_%s_%s_overview.png' % (cid0, tag))),
                    '--zoom', str(FIG_OUT / ('pub2_%s_%s_zoom.png' % (cid0, tag)))]
        r = subprocess.run(cmd, capture_output=True, text=True, errors='replace', timeout=1200)
        if r.returncode != 0:
            raise SystemExit('compose failed: ' + (r.stderr or r.stdout)[-600:])
        images = publish([out_png])
        text = 'publication figure composed (style %d)' % style

    elif tool == 'run_docking_batch':
        tag = str(a['pdb_id']).upper()
        cif = PKG.parent.parent.parent / 'src/tools/uniprot_structures' / 'structures_pdb' / (tag + '.cif')
        if not cif.exists():
            raise SystemExit('structure not found: ' + str(cif))
        cmd = [str(VENV_PY), str(PKG / 'run_batch.py'),
               '--receptors', str(cif),
               '--cpu', str(int(a.get('cpu', 8)))]
        if int(a.get('limit', 0)) > 0:
            cmd += ['--limit', str(int(a['limit']))]
        r = subprocess.run(cmd, capture_output=True, text=True, errors='replace',
                           timeout=int(a.get('timeout', 0)) or 7200)
        tail = ((r.stdout or '') + ' | ' + (r.stderr or ''))[-600:]
        text = 'docking batch rc=%d %s' % (r.returncode, tail)
    else:
        raise SystemExit('unknown tool: ' + tool)

    print('RESULT_JSON: ' + json.dumps(dict(ok=True, images=images, text=text), ensure_ascii=False))

if __name__ == '__main__':
    main()
