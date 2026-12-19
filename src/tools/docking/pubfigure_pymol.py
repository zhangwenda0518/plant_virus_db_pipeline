#!/usr/bin/env python3
"""PyMOL 出版级 3D 图渲染: 全景(带黑框) + 口袋放大(残基标签+氢键虚线).

用法(模块调用):
    from pubfigure_pymol import render_pair
    render_pair(rec_pdb, lig_sdf, out_prefix, cartoon='grey80', lig_carbon='yellow')
输出: <out_prefix>_overview.png / <out_prefix>_zoom.png
"""
import pymol
from pymol import cmd

def render_pair(rec_pdb, lig_sdf, out_prefix,
                cartoon='grey80', lig_carbon='yellow',
                w=1400, h=1050):
    pymol.finish_launching(['pymol', '-cq'])
    cmd.reinitialize()
    cmd.bg_color('white')
    cmd.set('ray_opaque_background', 1)
    cmd.set('cartoon_side_chain_helper', 1)
    cmd.set('dash_color', 'yellow')      # 氢键/极性接触虚线颜色
    cmd.set('dash_width', 2)
    cmd.set('label_size', 22)
    cmd.set('label_color', 'black')
    cmd.set('float_labels')

    cmd.load(rec_pdb, 'rec')
    cmd.load(lig_sdf, 'lig')
    cmd.hide('everything')
    cmd.show('cartoon', 'rec')
    cmd.color(cartoon, 'rec')

    cmd.show('sticks', 'lig')
    cmd.color(lig_carbon, 'lig and elem C')
    cmd.color('red', 'lig and elem O')
    cmd.color('blue', 'lig and elem N')

    cmd.select('pocket', 'byres rec within 4.5 of lig')
    cmd.show('sticks', 'pocket')
    cmd.color('palecyan', 'pocket and elem C')
    cmd.color('red', 'pocket and elem O')
    cmd.color('blue', 'pocket and elem N')

    # 极性接触虚线(黄)
    cmd.distance('polar', 'lig', 'pocket', 3.6, mode=2)
    cmd.hide('labels', 'polar')

    # 残基标签(CA 原子上, "RESI-编号")
    cmd.label('pocket and name CA', '"%s-%s" % (resn, resi)')

    # 口袋包围盒 CGO 黑框
    model = cmd.get_model('lig')
    xs = [a.coord[0] for a in model.atom]
    xs = [a.coord[0] for a in model.atom]
    ys = [a.coord[1] for a in model.atom]
    zs = [a.coord[2] for a in model.atom]
    m = 1.5
    x0, x1 = min(xs)-m, max(xs)+m
    y0, y1 = min(ys)-m, max(ys)+m
    z0, z1 = min(zs)-m, max(zs)+m
    from pymol import cgo
    v = [(x0,y0,z0),(x1,y0,z0),(x1,y1,z0),(x0,y1,z0),(x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)]
    e = [(0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)]
    obj = [cgo.COLOR, 0.0, 0.0, 0.0, cgo.LINEWIDTH, 3.0, cgo.BEGIN, cgo.LINES]
    for i, j in e:
        obj += [cgo.VERTEX] + list(v[i])
        obj += [cgo.VERTEX] + list(v[j])
    obj += [cgo.END]
    cmd.load_cgo(obj, 'box')

    # --- 全景: 全蛋白视角, 无标签, 黑框口袋 ---
    cmd.hide('labels')
    cmd.orient('rec')
    cmd.zoom('rec', 5)
    cmd.ray(w, h)
    cmd.png(out_prefix + '_overview.png', dpi=300)

    # --- 放大: 口袋视角, 径向外推标签, 黑框隐藏, cartoon 半透明 ---
    import math as _m
    _lm = cmd.get_model('lig')
    _lx = sum(a.coord[0] for a in _lm.atom) / len(_lm.atom)
    _ly = sum(a.coord[1] for a in _lm.atom) / len(_lm.atom)
    _lz = sum(a.coord[2] for a in _lm.atom) / len(_lm.atom)
    _seen = set()
    for _a in cmd.get_model('pocket and name CA').atom:
        _key = (_a.chain, _a.resi)
        if _key in _seen:
            continue
        _seen.add(_key)
        _dx, _dy, _dz = _a.coord[0]-_lx, _a.coord[1]-_ly, _a.coord[2]-_lz
        _n = _m.sqrt(_dx*_dx + _dy*_dy + _dz*_dz) or 1.0
        _pname = 'lbl_%s_%s' % (_a.chain, _a.resi)
        cmd.pseudoatom(_pname, pos=[_a.coord[0]+_dx/_n*2.8,
                                    _a.coord[1]+_dy/_n*2.8,
                                    _a.coord[2]+_dz/_n*2.8],
                       label='%s-%s' % (_a.resn, _a.resi))
    cmd.disable('box')
    cmd.set('cartoon_transparency', 0.75)
    cmd.orient('pocket')
    cmd.zoom('pocket', 4)
    cmd.ray(w, h)
    cmd.png(out_prefix + '_zoom.png', dpi=300)
    cmd.reinitialize()
    return out_prefix + '_overview.png', out_prefix + '_zoom.png'

if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('rec')
    ap.add_argument('lig')
    ap.add_argument('prefix')
    ap.add_argument('--cartoon', default='grey80')
    ap.add_argument('--lig-carbon', default='yellow')
    a = ap.parse_args()
    render_pair(a.rec, a.lig, a.prefix, cartoon=a.cartoon, lig_carbon=a.lig_carbon)
