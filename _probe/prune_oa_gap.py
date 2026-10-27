# -*- coding: utf-8 -*-
"""人工复核后剔除 OA 图里的"地图/图表主体"混装图（自动门禁挡不住的那一类）。

理由逐条写在 REASONS 里，可审计；只删图库行，不动图片文件（便于复查）。
"""
import json
import pathlib

GAL = pathlib.Path("docs/data/unified_gallery.json")
REASONS = {
    "oa_gap_9d1d4902f9bd": "Cilevirus leprosis：半张是拉丁美洲采集地点地图（herbarium samples），主体非症状照片",
    "oa_gap_ac91dc94131d": "Colecusatellite gossypimultanense：主体是印度西北各邦地图 + 分布标注",
    "oa_gap_ae707f034b91": "Polerovirus TVDV：下半张是 qPCR/累积量柱状图与折线图",
    "oa_gap_6fbcbd078574": "Polerovirus TVDV：下半张是柱状图（沉默载体实验定量），主体是图表",
}

g = json.loads(GAL.read_text(encoding="utf-8"))
keep, dropped = [], []
for r in g:
    pid = r.get("photo_id") or ""
    if pid in REASONS and REASONS[pid]:
        dropped.append((pid, r.get("virus"), REASONS[pid]))
    else:
        keep.append(r)

GAL.with_suffix(".json.bak_before_prune").write_text(GAL.read_text(encoding="utf-8"), encoding="utf-8")
GAL.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
print("删除 %d 行，图库 %d 行" % (len(dropped), len(keep)))
for d in dropped:
    print("  -", d[0], d[1], "|", d[2])
