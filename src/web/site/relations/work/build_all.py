# -*- coding: utf-8 -*-
"""Rebuild every Relations artifact in dependency order.

    python src/web/site/relations/work/build_all.py

1. build_assertions.py  → src/web/site/relations/data/relations_assertions.json
2. build_entity_pages.py → src/web/site/relations/{vector,host}/…
3. build_mode_pages.py   → src/web/site/relations/mode/…
4. build_evidence_index.py → data/site/relation_evidence.json
   （②curated + ③audited 合并去重；宿主树/网图/四轴弹窗共用）
5. build_axis_index.py → data/site/relation_axis_index.json
   （四轴浏览器的紧凑表数据：病毒/宿主/媒介/传播方式）

The assertion builder is the only source of numbers; the entity and mode page
builders read the JSON it writes.  Run this after changing the merged data,
the classifier, or the page templates.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3].parent.parent
WORK = Path(__file__).resolve().parent
PY = sys.executable


def run(script: str, *args: str) -> None:
    print(f"\n=== {script} {' '.join(args)}", flush=True)
    subprocess.run([PY, str(WORK / script), *args], cwd=str(ROOT), check=True)


def main() -> None:
    run("build_assertions.py")
    run("build_entity_pages.py")
    run("build_mode_pages.py")
    run("build_evidence_index.py")
    run("build_axis_index.py")
    # keep generated pages i18n-annotated after any regeneration
    subprocess.run([PY, str(ROOT / "src/web/tools" / "i18n_fix.py")], cwd=str(ROOT), check=False)
    print("\nAll relation artifacts rebuilt.")


if __name__ == "__main__":
    main()
