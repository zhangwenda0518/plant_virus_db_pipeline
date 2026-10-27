# -*- coding: utf-8 -*-
"""FIXES.md 追加「部署与审查」章节（幂等）。"""
import pathlib

P = pathlib.Path("analysis/audit_20261027/FIXES.md")
s = P.read_text(encoding="utf-8")
if "## 8. 部署与生产审查" in s:
    print("already")
    raise SystemExit

sec = """
## 8. 部署与生产审查（2026-10-27 16:35-16:50）

### 8.1 部署方式
服务器 `39.106.101.94`（`/opt/plant_virus_db/plant_virus_db_pipeline`，nginx 静态根 = `docs/`，`/vector/` 反代 `127.0.0.1:5005` gunicorn `vector-host.service`）。服务器上另有一份停在 `d89fe14` 的旧 git 仓库且有 231 个本地改动，**故不用 git pull**，改用 tar 包按文件清单覆盖（`_probe/deploy_files.txt`，41 个文件）：
- 站点数据：`platform_stats.json`、`site_stats.json`、`global_search_index.json`、`species_crosswalk.tsv`、`species_crosswalk_excluded.tsv`、`nonplant_species.tsv`、`symptom_table.json`、`unified_gallery.json`、`NUMBERS.md`、`plant_virus_taxonomy_crosswalk.tsv`、`host_analysis/*`
- 站点页面：`index.html`、`resources.html`、`photos.html`、`download.html`、`relations/`、`network/`（含 `network.json`）、`association/`、`help/` 六页
- 介体库：`virus_vector_host.tsv`、`vector_page.html`、`virus_vector_merged.json`、`vector_merge_review.tsv`、`build_vector_db.py`、`api_server.py`、`supplement/*`

### 8.2 备份
- 生产旧文件：`/root/prod_backup_20261027_predeploy.tgz`（1.79MB），并已拉回本地 `_backup/prod_backup_20261027_predeploy.tgz`
- 本地改动前：每个被改文件均有同名 `.bak_*`（`species_crosswalk.tsv.bak_before_scope`、`virus_vector_host.tsv.bak_before_facts2`、`network.json.bak_before_vector_sync`、`COVERAGE_REPORT.md.bak_before_tables`、各 HTML `.bak_before_sync2` 等）

### 8.3 生产验证（全部通过）
- 路由冒烟：`index.html` 200 / 38KB、`relations/` 200、`network/` 200 / 109KB、`resources.html` 200、`photos.html` 200、`help/*` 200、`association/` 200、`download.html` 200、`/vector/` 200 / 9.67MB
- `data/platform_stats.json` 线上实际值：`species 5131`、`vector_triplets 2092`、`vector_assoc_viruses 682`、`vector_virus_entries 1866`、`symptom_photos 3104`、`full_sequences 210886`
- `/vector/` 渲染含证据分级徽章与图例（`ev-legend`、`复核·全文`、`All evidence levels` 命中 6 处）
- `/relations/` 页面文案含 `2,092`

### 8.4 本地审查
- `_probe/verify_consistency.py`：20 项跨表口径检查全 PASS（tsv = network = platform_stats；crosswalk = 审计分母 5,098；nonplant = excluded = 79；gallery = symptom_photos）
- `8.plant-insect/supplement/test_*.py` 7 个全部 PASS；`20.coverage_audit/supplement/test_pipeline_offline.py` rc=0
- `git log`：本地 9 个提交（`df628468`…`7c84d8c5`），未 push
"""
P.write_text(s.rstrip("\n") + "\n" + sec, encoding="utf-8")
print("appended; lines", s.count("\n") + sec.count("\n"))
