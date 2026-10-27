# -*- coding: utf-8 -*-
"""修复 CHANGELOG.md 里被 PowerShell 转义吃掉的字符（\x1b \x07 \x0b 等）。

背景：早前用 `python -c "..."` 在 PowerShell 里写中文条目，`\a \v \e` 之类被解释成
控制字符，导致 `extract_assertions.py` 变成 `\x1bxtract_assertions.py`。
"""
import pathlib
import re

p = pathlib.Path("CHANGELOG.md")
s = p.read_text(encoding="utf-8")
p.with_suffix(".md.bak_before_ctrlfix").write_text(s, encoding="utf-8")

FIX = {
    "\x1bxtract_assertions.py": "extract_assertions.py",
    "\x07econcile_internal.py": "reconcile_internal.py",
    "\x0birus_vector_host.tsv": "virus_vector_host.tsv",
    "\x1bpply_facts.py": "apply_facts.py",
    "\x07vidence_status": "evidence_status",
}
for a, b in FIX.items():
    s = s.replace(a, b)

# 剩下的控制字符（除 \n \r \t）一律清掉，避免渲染出怪字符
s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
p.write_text(s, encoding="utf-8")

left = [(i, hex(ord(ch))) for i, ch in enumerate(s) if ord(ch) < 32 and ch not in "\n\r\t"]
print("ctrl chars left:", len(left))
for w in ("extract_assertions.py", "reconcile_internal.py", "apply_facts.py",
          "virus_vector_host.tsv", "evidence_status"):
    print(w, s.count(w))
