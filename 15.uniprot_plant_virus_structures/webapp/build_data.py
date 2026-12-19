# -*- coding: utf-8 -*-
"""兼容入口：2026-12-03 起使用 build_data_newu.py 的修正口径。

旧脚本读 structures_index.tsv（9,618 条 UniProt 旧索引）且 sources 只按逗号切分，
与线上 structures_index_newu.tsv（16,869 条）不一致，已停用。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_data_newu import main

if __name__ == "__main__":
    main()
