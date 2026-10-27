# -*- coding: utf-8 -*-
"""A/B：把 audit_coverage.py 的"新增口径"代码剥掉，跑一份 old 版，
new 版是当前文件。两者在同一份上游数据上跑，比较原 54 列与 10 项指标是否一致。

目的：证明 host_domain/vector_domain 的输出是纯增量，没有触碰既有判定式。
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\桌面\C-host_classify\plant_virus_db_pipeline")
AB = ROOT / "20.coverage_audit" / "out" / "_abtest"
AB.mkdir(parents=True, exist_ok=True)
SRC = ROOT / "20.coverage_audit" / "audit_coverage.py"
text = SRC.read_text(encoding="utf-8")

# ROOT 由文件位置推导，搬到子目录后会算错，先钉死
text = text.replace('ROOT = Path(__file__).resolve().parents[2]',
                    f'ROOT = Path(r"{ROOT}")', 1)

ASSEMBLY_START = "        # ---- 宿主/介体口径（新增列；不参与任何 has_*/gap_* 判定）----"
ASSEMBLY_END = '        plant_scope = 1 if h_domain in ("plant", "mixed") else 0\n'
SUMMARY_START = "    # ---- 15b. plant-scope coverage (口径标注，不改上面的判定式) ----"
SUMMARY_END = '    (out_dir / "coverage_summary.json")'
LOG_START = '    ds = summary["domain_scope"]'
LOG_END = '    log("Top 20 priority gaps:", logfh)'

EXTRA_KEYS = """            # 新增口径列（追加在末尾，既有列位置与判定式不变）
            "host_domain": h_domain,
            "vector_domain": v_domain,
            "plant_scope": plant_scope,
            "host_plant_recs": host_counts["plant"],
            "host_animal_recs": host_counts["animal"],
"""


def cut(s, start, end, keep_end=True):
    i = s.index(start)
    j = s.index(end, i)
    return s[:i] + (end if keep_end else "") + s[j + len(end):]


old = text
old = cut(old, ASSEMBLY_START, ASSEMBLY_END, keep_end=False)
old = cut(old, SUMMARY_START, SUMMARY_END, keep_end=True)
old = cut(old, LOG_START, LOG_END, keep_end=True)
old = old.replace(EXTRA_KEYS, "", 1)
assert '"host_domain": h_domain' not in old, "剥离不干净: 行内列"
assert 'summary["domain_scope"]' not in old, "剥离不干净: summary 块"
assert "植物口径 coverage" not in old, "剥离不干净: 日志块"
(AB / "old_audit.py").write_text(old, encoding="utf-8", newline="\n")
(AB / "new_audit.py").write_text(text, encoding="utf-8", newline="\n")

py = r"C:\Python312\python.exe"
for tag in ("old", "new"):
    out = AB / f"out_{tag}"
    r = subprocess.run([py, "-X", "utf8", str(AB / f"{tag}_audit.py"),
                        "--root", str(ROOT), "--out", str(out)],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    print(f"[{tag}] rc={r.returncode} last={r.stdout.strip().splitlines()[-1:]}")
    if r.returncode != 0:
        print(r.stderr[-2000:])
        sys.exit(1)
print("OK")
