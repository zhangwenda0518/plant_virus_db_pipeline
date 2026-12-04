#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对拍「重新生成的 molecular_trees.json」与线上旧产物。

纪律（见 MEMORY.md §6）：
  1. 逐棵树算结构哈希，确认**只有该变的三棵**变了，其余逐字节不变；
  2. 差分**按父节点分组看**，不能只看总数 —— 否则看不出删掉的是哪一类节点。

用法：
    # 先把重生成结果写到临时路径，再对拍（两个路径都必须显式给）
    python build_molecular.py --out /tmp/molecular_trees.new.json
    python work/diff_molecular_regen.py molecular_trees.json /tmp/molecular_trees.new.json

注：2026-09-22 那次执行的中间文件已归档到
`../archive/_pending_delete_20260922/phylo_regen_noempty/`，故**不再有默认路径** ——
默认值会指向一个已经不存在的目录，属于静默陷阱，所以改成必须显式传参。
"""
import hashlib
import json
import sys
from collections import Counter, defaultdict

if len(sys.argv) < 3:
    raise SystemExit('用法: python work/diff_molecular_regen.py <旧.json> <新.json>\n'
                     '  （无默认值：临时目录会被归档，默认路径会失效）')

OLD, NEW = sys.argv[1], sys.argv[2]


def struct_hash(node):
    """树的结构哈希：把 (名, 支持度, 枝长, 子节点哈希) 规范化后哈希。

    与前端无关，只用来判断"这棵树的解析结果变了没有"。
    """
    h = hashlib.sha1()
    h.update((node.get("n") or "").encode("utf-8"))
    h.update(b"\x1f")
    h.update(str(node.get("s")).encode("ascii"))
    h.update(b"\x1f")
    h.update(str(node.get("bl")).encode("ascii"))
    for c in node.get("ch", []):
        h.update(struct_hash(c))
    return h.digest()


def index(doc):
    """{(family, treeId): tree}"""
    out = {}
    for fam in doc["families"]:
        for t in fam["trees"]:
            out[(fam["family"], t["id"])] = t
    return out


def leaves(node, acc):
    ch = node.get("ch", [])
    if not ch:
        acc.append(node)
    else:
        for c in ch:
            leaves(c, acc)


def empty_leaf_groups(node, groups, path):
    """把「空名叶」按其父节点分组计数。"""
    ch = node.get("ch", [])
    if not ch:
        return
    for c in ch:
        if not c.get("ch") and not (c.get("n") or "").strip():
            groups[path].append(c)
        else:
            empty_leaf_groups(c, groups, path + "/" + (c.get("n") or "·"))


def parent_names(node, out):
    """收集所有内部节点的名字（用于定位空叶挂在哪）。"""
    if node.get("ch"):
        out[node.get("n") or "(无名)"] += 1
        for c in node["ch"]:
            parent_names(c, out)


def main():
    old = json.load(open(OLD, encoding="utf-8"))
    new = json.load(open(NEW, encoding="utf-8"))

    print("=" * 78)
    print("总体")
    print("=" * 78)
    for k in ("familiesWithTrees", "trees", "leavesTotal"):
        print("  %-20s 旧=%-8s 新=%-8s %s" % (
            k, old["meta"][k], new["meta"][k],
            "一致" if old["meta"][k] == new["meta"][k] else "**变了**"))

    oi, ni = index(old), index(new)
    print("\n  旧 %d 棵 / 新 %d 棵" % (len(oi), len(ni)))
    only_old = sorted(set(oi) - set(ni))
    only_new = sorted(set(ni) - set(oi))
    if only_old:
        print("  仅旧有:", only_old)
    if only_new:
        print("  仅新有:", only_new)

    print("\n" + "=" * 78)
    print("逐棵树：结构哈希 + 叶数")
    print("=" * 78)
    print("%-24s %-26s %6s %6s %6s  %s"
          % ("科", "树 id", "旧叶", "新叶", "Δ叶", "结构哈希"))
    changed, same = [], []
    for key in sorted(set(oi) & set(ni)):
        o, n = oi[key], ni[key]
        ol, nl = o["stats"]["leaves"], n["stats"]["leaves"]
        oh, nh = struct_hash(o["tree"]).hex()[:12], struct_hash(n["tree"]).hex()[:12]
        tag = "同" if oh == nh else "**变了**"
        if oh == nh:
            same.append(key)
        else:
            changed.append(key)
        if oh != nh or ol != nl:
            print("%-24s %-26s %6d %6d %6d  %s -> %s  %s"
                  % (key[0], key[1], ol, nl, nl - ol, oh, nh, tag))
    print("\n  未变 %d 棵，变化 %d 棵" % (len(same), len(changed)))
    print("  变化的树：")
    for k in changed:
        print("    - %s | %s" % k)

    print("\n" + "=" * 78)
    print("变化树：空叶按【父节点】分组（这才是差分的关键）")
    print("=" * 78)
    for key in changed:
        print("\n  ### %s | %s" % key)
        og, ng = defaultdict(list), defaultdict(list)
        empty_leaf_groups(oi[key]["tree"], og, "root")
        empty_leaf_groups(ni[key]["tree"], ng, "root")
        allp = sorted(set(og) | set(ng))
        print("  %-44s %8s %8s" % ("父节点路径", "旧空叶", "新空叶"))
        for p in allp:
            print("  %-44s %8d %8d" % (p[:44], len(og[p]), len(ng[p])))
        # 该树里其它非空叶是否原样
        olv, nlv = [], []
        leaves(oi[key]["tree"], olv)
        leaves(ni[key]["tree"], nlv)
        on = Counter((x.get("n") or "") for x in olv)
        nn = Counter((x.get("n") or "") for x in nlv)
        print("  非空叶：旧 %d / 新 %d" % (sum(v for k, v in on.items() if k),
                                        sum(v for k, v in nn.items() if k)))
        print("  空叶  ：旧 %d / 新 %d" % (on.get("", 0), nn.get("", 0)))
        removed = on - nn
        added = nn - on
        if removed:
            print("  被删除的叶名: %s" % dict(removed))
        if added:
            print("  **新增的叶名**: %s" % dict(added))

    print("\n" + "=" * 78)
    print("结论")
    print("=" * 78)
    expected = {"Metaviridae", "Pseudoviridae", "Phenuiviridae"}
    got = {k[0] for k in changed}
    print("  变化的科 = %s" % sorted(got))
    print("  预期      = %s" % sorted(expected))
    print("  完全吻合 : %s" % ("PASS" if got == expected else "**FAIL**"))
    if only_old or only_new:
        print("  树集合有增减 : **FAIL**")
    else:
        print("  树集合无增减 : PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
