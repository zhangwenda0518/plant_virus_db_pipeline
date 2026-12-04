#!/usr/bin/env python
"""生成/维护 docs/data/virus_names_zh.tsv，并把物种中文别名并入 docs/data/name_mapping.tsv。

背景：/api/chat 的物种解析只认 ASCII 别名（name_mapping.tsv 49k 行里零中文），
纯中文提问（如"番茄褐色皱果病毒"）解析不到物种，跨模块联动全部静默跳过。
本脚本维护的中文名典让中文提问与英文别名走同一条解析链路。

- 源表：本脚本内 ZH_NAMES（中文名 → 英文别名 / 拉丁属名 / 拉丁科名）
- Target 列由 name_mapping.tsv 回填：物种行 → ICTV 规范名；属/科行 → 拉丁名原样
- 解析不到英文名的行会列出并跳过（不影响已解析行），方便随 ICTV 更新后重跑
- name_mapping.tsv 追加物种中文别名行前先备份（.bak_before_zh，只建一次）；重跑幂等
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
NAME_MAP_TSV = DATA / "name_mapping.tsv"
ZH_TSV = DATA / "virus_names_zh.tsv"
BACKUP = DATA / "name_mapping.tsv.bak_before_zh"

# (中文名, 英文别名/拉丁名, kind)  kind: s=物种, g=属, f=科
# 物种行 Target=name_mapping.tsv 里的 ICTV_Name；属/科行 Target=拉丁名本身。
# 属名带"属"字、科名带"科"字，比对应物种名长，中文扫描时先命中并遮蔽，
# 避免"烟草花叶病毒属"被误解析成物种 TMV。
ZH_NAMES = [
    # ── Tobamovirus / Virgaviridae ──
    ("烟草花叶病毒", "tobacco mosaic virus", "s"),
    ("番茄花叶病毒", "tomato mosaic virus", "s"),
    ("番茄褐色皱果病毒", "tomato brown rugose fruit virus", "s"),
    ("黄瓜绿斑驳花叶病毒", "cucumber green mottle mosaic virus", "s"),
    ("辣椒轻斑驳病毒", "pepper mild mottle virus", "s"),
    ("齿兰环斑病毒", "odontoglossum ringspot virus", "s"),
    ("烟草脆裂病毒", "tobacco rattle virus", "s"),
    ("小麦土传花叶病毒", "soil-borne wheat mosaic virus", "s"),
    ("大麦条纹花叶病毒", "barley stripe mosaic virus", "s"),
    # 豌豆早枯病毒（PEBV）不在 name_mapping.tsv，解析不到规范名，暂不收
    ("高粱花叶病毒", "sorghum mosaic virus", "s"),
    ("辣椒斑驳病毒", "pepper mottle virus", "s"),
    # ── Potyvirus / Potyviridae ──
    ("马铃薯Y病毒", "potato virus Y", "s"),
    ("芜菁花叶病毒", "turnip mosaic virus", "s"),
    ("大豆花叶病毒", "soybean mosaic virus", "s"),
    ("西瓜花叶病毒", "watermelon mosaic virus", "s"),
    ("小西葫芦黄花叶病毒", "zucchini yellow mosaic virus", "s"),
    ("李痘病毒", "plum pox virus", "s"),
    ("甘蔗花叶病毒", "sugarcane mosaic virus", "s"),
    ("玉米矮花叶病毒", "maize dwarf mosaic virus", "s"),
    ("莴苣花叶病毒", "lettuce mosaic virus", "s"),
    ("豇豆蚜传花叶病毒", "cowpea aphid-borne mosaic virus", "s"),
    ("花生条纹病毒", "peanut stripe virus", "s"),
    ("马铃薯A病毒", "potato virus A", "s"),
    ("菜豆普通花叶病毒", "bean common mosaic virus", "s"),
    ("甘薯羽状斑驳病毒", "sweet potato feathery mottle virus", "s"),
    ("郁金香碎色病毒", "tulip breaking virus", "s"),
    ("水仙黄条病毒", "narcissus yellow stripe virus", "s"),
    ("芹菜花叶病毒", "celery mosaic virus", "s"),
    ("玉米褪绿斑驳病毒", "maize chlorotic mottle virus", "s"),
    # ── Begomovirus / Geminiviridae ──
    ("番茄黄化曲叶病毒", "tomato yellow leaf curl virus", "s"),
    ("中国番茄黄化曲叶病毒", "tomato yellow leaf curl China virus", "s"),
    ("番茄新德里曲叶病毒", "tomato leaf curl New Delhi virus", "s"),
    ("棉花曲叶木尔坦病毒", "cotton leaf curl Multan virus", "s"),
    ("非洲木薯花叶病毒", "african cassava mosaic virus", "s"),
    ("南瓜曲叶病毒", "squash leaf curl virus", "s"),
    ("玉米线条病毒", "maize streak virus", "s"),
    ("甜菜曲顶病毒", "beet curly top virus", "s"),
    ("绿豆黄花叶病毒", "mungbean yellow mosaic virus", "s"),
    ("木薯褐条病毒", "cassava brown streak virus", "s"),
    # ── Bromoviridae ──
    ("黄瓜花叶病毒", "cucumber mosaic virus", "s"),
    ("番茄不孕病毒", "tomato aspermy virus", "s"),
    ("花生矮化病毒", "peanut stunt virus", "s"),
    ("苜蓿花叶病毒", "alfalfa mosaic virus", "s"),
    ("雀麦花叶病毒", "brome mosaic virus", "s"),
    ("烟草线条病毒", "tobacco streak virus", "s"),
    ("苹果花叶病毒", "apple mosaic virus", "s"),
    ("李矮缩病毒", "prune dwarf virus", "s"),
    # ── Tospovirus ──
    ("番茄斑萎病毒", "tomato spotted wilt virus", "s"),
    ("凤仙花坏死斑病毒", "impatiens necrotic spot virus", "s"),
    ("花生芽坏死病毒", "peanut bud necrosis virus", "s"),
    ("西瓜芽坏死病毒", "watermelon bud necrosis virus", "s"),
    ("菊花茎坏死病毒", "chrysanthemum stem necrosis virus", "s"),
    # ── Luteoviridae ──
    ("大麦黄矮病毒", "barley yellow dwarf virus", "s"),
    ("马铃薯卷叶病毒", "potato leafroll virus", "s"),
    ("甜菜西方黄化病毒", "beet western yellows virus", "s"),
    ("芜菁黄化病毒", "turnip yellows virus", "s"),
    ("甘蔗黄叶病毒", "sugarcane yellow leaf virus", "s"),
    # ── Closteroviridae / Crinivirus ──
    ("柑橘衰退病毒", "citrus tristeza virus", "s"),
    ("番茄褪绿病毒", "tomato chlorosis virus", "s"),
    ("莴苣传染性黄化病毒", "lettuce infectious yellows virus", "s"),
    ("葡萄卷叶伴随病毒3", "grapevine leafroll-associated virus 3", "s"),
    ("瓜类褪绿黄化病毒", "cucurbit chlorotic yellows virus", "s"),
    ("甘薯褪绿矮化病毒", "sweet potato chlorotic stunt virus", "s"),
    # ── Secoviridae (nepo/como/faba/torradovirus) ──
    ("葡萄扇叶病毒", "grapevine fanleaf virus", "s"),
    ("烟草环斑病毒", "tobacco ringspot virus", "s"),
    ("番茄黑环病毒", "tomato black ring virus", "s"),
    ("番茄环斑病毒", "tomato ringspot virus", "s"),
    ("南芥菜花叶病毒", "arabis mosaic virus", "s"),
    ("樱桃卷叶病毒", "cherry leaf roll virus", "s"),
    ("草莓潜隐环斑病毒", "strawberry latent ringspot virus", "s"),
    ("豇豆花叶病毒", "cowpea mosaic virus", "s"),
    ("蚕豆萎蔫病毒", "broad bean wilt virus 2", "s"),  # BBWV1/2 已拆分，按文献主流指向 BBWV2
    ("番茄灼果病毒", "tomato torrado virus", "s"),
    # ── Tombusviridae ──
    ("番茄丛矮病毒", "tomato bushy stunt virus", "s"),
    ("芜菁皱缩病毒", "turnip crinkle virus", "s"),
    ("甜瓜坏死斑点病毒", "melon necrotic spot virus", "s"),
    # ── Sobemovirus ──
    ("南方菜豆花叶病毒", "southern bean mosaic virus", "s"),
    ("水稻黄斑驳病毒", "rice yellow mottle virus", "s"),
    # ── Reoviridae (fiji/phyto) ──
    ("水稻黑条矮缩病毒", "rice black streaked dwarf virus", "s"),
    ("玉米粗缩病毒", "maize rough dwarf virus", "s"),
    ("水稻矮缩病毒", "rice dwarf virus", "s"),
    # ── Tenuivirus ──
    ("水稻条纹病毒", "rice stripe virus", "s"),
    ("水稻草状矮化病毒", "rice grassy stunt virus", "s"),
    # ── Tungro ──
    ("水稻东格鲁球状病毒", "rice tungro spherical virus", "s"),
    ("水稻东格鲁杆状病毒", "rice tungro bacilliform virus", "s"),
    # ── Nanovirus ──
    ("香蕉束顶病毒", "banana bunchy top virus", "s"),
    # ── Caulimoviridae ──
    ("花椰菜花叶病毒", "cauliflower mosaic virus", "s"),
    ("香蕉线条病毒", "banana streak virus", "s"),
    # ── Potexvirus / Carlavirus / Tricho / Fovea ──
    ("马铃薯X病毒", "potato virus X", "s"),
    ("水仙花叶病毒", "narcissus mosaic virus", "s"),
    ("草莓轻型黄边病毒", "strawberry mild yellow edge virus", "s"),
    ("马铃薯S病毒", "potato virus S", "s"),
    ("马铃薯M病毒", "potato virus M", "s"),
    ("百合无症病毒", "lily symptomless virus", "s"),
    ("苹果茎沟病毒", "apple stem grooving virus", "s"),
    ("葡萄病毒A", "grapevine virus A", "s"),
    ("葡萄病毒B", "grapevine virus B", "s"),
    ("苹果茎痘病毒", "apple stem pitting virus", "s"),
    # ── 其它 ──
    ("甜菜坏死黄脉病毒", "beet necrotic yellow vein virus", "s"),
    ("柑橘鳞皮病毒", "citrus psorosis virus", "s"),
    ("莴苣坏死黄化病毒", "lettuce necrotic yellows virus", "s"),
    ("马铃薯黄矮病毒", "potato yellow dwarf virus", "s"),
    ("水稻黄矮病毒", "rice yellow stunt virus", "s"),
    ("豌豆耳突花叶病毒", "pea enation mosaic virus 1", "s"),  # PEMV1/2 复合病害，按病原主体指向 PEMV1
    # ── 属（拉丁名）──
    ("烟草花叶病毒属", "Tobamovirus", "g"),
    ("马铃薯Y病毒属", "Potyvirus", "g"),
    ("菜豆金黄花叶病毒属", "Begomovirus", "g"),
    ("黄瓜花叶病毒属", "Cucumovirus", "g"),
    ("雀麦花叶病毒属", "Bromovirus", "g"),
    ("等轴不稳环斑病毒属", "Ilarvirus", "g"),
    ("线虫传多面体病毒属", "Nepovirus", "g"),
    ("豇豆花叶病毒属", "Comovirus", "g"),
    ("番茄丛矮病毒属", "Tombusvirus", "g"),
    ("黄症病毒属", "Luteovirus", "g"),
    ("马铃薯卷叶病毒属", "Polerovirus", "g"),
    ("长线形病毒属", "Closterovirus", "g"),
    ("石竹潜隐病毒属", "Carlavirus", "g"),
    ("马铃薯X病毒属", "Potexvirus", "g"),
    ("烟草脆裂病毒属", "Tobravirus", "g"),
    ("花椰菜花叶病毒属", "Caulimovirus", "g"),
    ("纤细病毒属", "Tenuivirus", "g"),
    ("斐济病毒属", "Fijivirus", "g"),
    ("植物呼肠孤病毒属", "Phytoreovirus", "g"),
    ("南方菜豆花叶病毒属", "Sobemovirus", "g"),
    ("番茄斑萎病毒属", "Tospovirus", "g"),
    ("番茄灼果病毒属", "Torradovirus", "g"),
    ("甜菜坏死黄脉病毒属", "Benyvirus", "g"),
    # ── 科（拉丁名）──
    ("双生病毒科", "Geminiviridae", "f"),
    ("马铃薯Y病毒科", "Potyviridae", "f"),
    ("番茄丛矮病毒科", "Tombusviridae", "f"),
    ("雀麦花叶病毒科", "Bromoviridae", "f"),
    ("黄症病毒科", "Luteoviridae", "f"),
    ("长线形病毒科", "Closteroviridae", "f"),
    ("弹状病毒科", "Rhabdoviridae", "f"),
    ("呼肠孤病毒科", "Reoviridae", "f"),
    ("花椰菜花叶病毒科", "Caulimoviridae", "f"),
    ("番茄斑萎病毒科", "Tospoviridae", "f"),
    ("线虫传多面体病毒科", "Secoviridae", "f"),
    ("甜菜坏死黄脉病毒科", "Benyviridae", "f"),
]
_seen_zh = set()
ZH_NAMES = [e for e in ZH_NAMES if not (e[0] in _seen_zh or _seen_zh.add(e[0]))]


KIND_FULL = {"s": "species", "g": "genus", "f": "family"}


def load_name_map():
    lookup, by_common, by_abbr = {}, {}, {}
    with open(NAME_MAP_TSV, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            ictv = (row.get("ICTV_Name") or "").strip()
            if not ictv:
                continue
            rec = (ictv,
                   (row.get("Common_Name") or "").strip(),
                   (row.get("Abbreviation") or "").strip())
            lookup.setdefault((row.get("Lookup_Key") or "").strip().lower(), rec)
            if rec[1]:
                by_common.setdefault(rec[1].lower(), rec)
            if rec[2]:
                by_abbr.setdefault(rec[2].lower(), rec)
    return lookup, by_common, by_abbr


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    lookup, by_common, by_abbr = load_name_map()

    rows, unresolved = [], []
    for zh, en, kind in ZH_NAMES:
        target = ""
        abbr = ""
        if kind == "s":
            rec = (lookup.get(en.lower()) or by_common.get(en.lower())
                   or by_abbr.get(en.lower()))
            if rec is None:
                unresolved.append((zh, en))
                continue
            target, _, abbr = rec
        else:  # genus / family：拉丁名本身即 Target
            target = en
        rows.append({"Zh_Name": zh, "English_Key": en, "Kind": KIND_FULL[kind],
                     "Target": target})

    # 1) 写中文名典（源资产，含 Target，服务端启动时直接读）
    with open(ZH_TSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["Zh_Name", "English_Key", "Kind", "Target"],
                           delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"[zh] wrote {len(rows)} rows -> {ZH_TSV.relative_to(ROOT)}")

    # 2) 物种行并入 name_mapping.tsv（幂等：Lookup_Key 已存在即跳过）
    existing = set()
    with open(NAME_MAP_TSV, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            existing.add((row.get("Lookup_Key") or "").strip().lower())
    if not BACKUP.exists():
        BACKUP.write_bytes(NAME_MAP_TSV.read_bytes())
        print(f"[name_mapping] backup -> {BACKUP.name}")
    appended = skipped = 0
    with open(NAME_MAP_TSV, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        for r in rows:
            if r["Kind"] != "species":
                continue
            key = r["Zh_Name"].lower()
            if key in existing:
                skipped += 1
                continue
            w.writerow([key, r["Target"], r["English_Key"], r["Target"].split()[-1] if r["Target"].split() else ""])
            existing.add(key)
            appended += 1
    print(f"[name_mapping] appended {appended} zh species rows (skipped {skipped} existing)")

    if unresolved:
        print(f"[warn] {len(unresolved)} rows unresolved against name_mapping.tsv (not written):")
        for zh, en in unresolved:
            print(f"  - {zh}  <-  {en}")


if __name__ == "__main__":
    main()
