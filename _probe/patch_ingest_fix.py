# -*- coding: utf-8 -*-
"""修 ingest_oa_gap 的两个坑：
1) 图注里常有连字（proﬁle 的 ﬁ = U+FB01），正则匹配不到 → 先做 NFKC 归一。
2) 去重时拿 40 位 sha1 去比图库里 12 位的 photo_id 后缀 → 永远不相等，重复入库。
"""
import pathlib

p = pathlib.Path("_probe/ingest_oa_gap.py")
s = p.read_text(encoding="utf-8")

s = s.replace("import re\nimport shutil", "import re\nimport unicodedata\nimport shutil")

s = s.replace(
    '''        cap = r.get("caption") or r.get("caption_part") or ""
        if not cap:''',
    '''        cap = unicodedata.normalize("NFKC", r.get("caption") or r.get("caption_part") or "")
        if not cap:''')

s = s.replace(
    '''        if sha in seen or sha in have_sha:''',
    '''        if sha in seen or sha[:12] in have_sha:''')

p.write_text(s, encoding="utf-8")
print("patched ingest")
