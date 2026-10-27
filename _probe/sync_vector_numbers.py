# -*- coding: utf-8 -*-
"""把介体库最新口径同步到站内文案（2026-10-27 第二轮 facts 落库后）。

真值来源：
  docs/network/network.json  meta.stats   （vh_triplets/vh_no_host/vh_viruses/vh_vectors/vh_hosts）
  8.plant-insect/virus_vector_merged.json stats（total_viruses/vh_relationships）
  8.plant-insect/virus_vector_host.tsv     （virus-vector 对 / virus-host 对）
只替换已知旧值 token，改前备份 *.bak_before_sync2。
"""
from __future__ import annotations

import csv
import json
import pathlib
import sys

ROOT = pathlib.Path(".")
DOCS = ROOT / "docs"


def tsv_pairs():
    with (ROOT / "8.plant-insect/virus_vector_host.tsv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    vv = {(r["Virus Name"].strip().lower(), r["Vector"].strip().lower()) for r in rows}
    vh = {(r["Virus Name"].strip().lower(), (r.get("Virus Host") or "").strip().lower())
          for r in rows if (r.get("Virus Host") or "").strip()}
    return len(rows), len(vv), len(vh)


def main() -> int:
    net = json.loads((DOCS / "network/network.json").read_text(encoding="utf-8"))["meta"]["stats"]
    mer = json.loads((ROOT / "8.plant-insect/virus_vector_merged.json").read_text(encoding="utf-8"))["stats"]
    n_rows, n_vv, n_vh = tsv_pairs()
    new = {
        "triplets": n_rows, "viruses": net["vh_viruses"], "vectors": net["vh_vectors"],
        "hosts": net["vh_hosts"], "no_host": net["vh_no_host"],
        "entries": mer["total_viruses"], "vv_pairs": n_vv, "vh_pairs": n_vh,
    }
    print("真值:", new)

    # 旧值（上一轮已写进 docs 的数） -> 新值
    mapping = [
        ("2,083", "{:,}".format(new["triplets"])),
        ("674", "{:,}".format(new["viruses"])),
        ("158", "{:,}".format(new["vectors"])),
        ("247", "{:,}".format(new["no_host"])),
        ("1,858", "{:,}".format(new["entries"])),
        ("889", "{:,}".format(new["vv_pairs"])),
        ("1,228", "{:,}".format(new["vh_pairs"])),
    ]
    mapping = [(a, b) for a, b in mapping if a != b]
    print("替换规则:", mapping)

    # 只在"与介体库有关"的行里替换，且要求 token 前后不是数字/逗号，避免误伤 1,158 之类
    import re
    ctx = re.compile(r"triplet|\bvector\b|vector-|VIP-DB|媒介|介体|virus.virus|transmission"
                     r"|virus.vector|merged virus entries|WUR", re.I)
    changed, applied = [], 0
    for p in sorted(DOCS.rglob("*.html")):
        lines = p.read_text(encoding="utf-8").split("\n")
        o = "\n".join(lines)
        n_local = 0
        for i, line in enumerate(lines):
            if not ctx.search(line):
                continue
            for a, b in mapping:
                pat = re.compile(r"(?<![\d,])" + re.escape(a) + r"(?![\d])")
                line, k = pat.subn(b, line)
                n_local += k
            lines[i] = line
        s = "\n".join(lines)
        if s != o:
            p.with_suffix(p.suffix + ".bak_before_sync2").write_text(o, encoding="utf-8")
            p.write_text(s, encoding="utf-8")
            changed.append(p)
            applied += n_local
    print("改动文件 %d，替换 %d 处" % (len(changed), applied))
    for p in changed:
        print("  ", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
