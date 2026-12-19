# 植物病毒分类 / 新病毒识别：主流程

```
原始数据（reference_cds / genomes / taxa）
   │
   ├─ S1 参考层：refprot.faa、taxa_protein、taxa_genome
   │
   ├─ S2 序列层：all-vs-all → 基因组网络 → 类群覆盖度阈值
   │        └→ 多指标切点（identity/coverage/similarity/jc69）
   │        └→ 196 属种界（两轮同种补株）
   │
   ├─ S3 模型层：90 个属 motif HMM、28 个种 HMM、60 个成熟蛋白 HMM
   │        └→ 全基因组 × HMM 打分
   │
   ├─ S4 结构层：92 属 3Di 切点（只对 5 个补位属启用）
   │
   ├─ S5 ACVirus 引擎：create_db（网络+阈值）→ classify（科/属/种+置信度）
   │
   ├─ S6 自建判定：覆盖度 + identity 切点（5 折评估）
   │
   ├─ S7 后处理：种界校验 / 新种标记 / HMM 证据 / 校准 p / near_duplicate
   │
   ├─ S8 仲裁：一致取高；|Δp|≥0.15 取高；<0.15 标 conflict
   │        └→ 冲突解决器：HMM + identity 投票
   │
   └─ S9 发现层：identify（回填/新种/新属/新科）+ 暗物质聚类
```

## 阶段表

| id | 内容 | 产物 | 重活 | profile |
|---|---|---|---|---|
| prepare_db | 生成 ACVirus custom 输入 | `D:/tmp/acvirus_db/{taxa.txt,all_virus.fna}` | 否 | db |
| acvirus_db | ACVirus 建库（约 24 分钟） | `database_network.tsv`、`taxon_min_coverage.csv` | **是** | db |
| allvsall | 参考蛋白全量比对（约 40 分钟） | `D:/tmp/acvirus_plant/allvsall.tsv` | **是** | — |
| network | 基因组网络 + 类群阈值 | `db/database_network.tsv`、`db/taxon_min_coverage.csv` | 否 | thresholds |
| multi_metric | 科/属/种多指标切点 | `db/multi_metric_cutoffs.tsv` | 否 | thresholds |
| species_cutoffs | 196 属种界 | `db/species_cutoffs.tsv` | 否 | thresholds |
| label_quality | 近重复 + ICTV 标签审计 | `db/label_quality/*` | **是** | labels |
| apply_fixes | 应用 AUTO 标签修复 | `db/label_quality/taxa_*_fixed.tsv` | 否 | labels |
| evaluate | 5 折按种留出（有真值口径） | `db/eval_calls.tsv`、`db/eval_report.md` | 否 | thresholds |
| calibrate | identity isotonic 校准 | `db/confidence_v2_model.json` | 否 | thresholds |
| genus_hmm | 90 个属 motif HMM | `db/taxon_hmm/*.hmm`、`db/taxon_hmm_cutoffs.tsv` | 否 | models |
| species_hmm | 种级 HMM 试点 | `db/species_hmm_cutoffs.tsv` | 否 | models |
| polyprotein | 多聚蛋白切分 | `db/polyprotein_segments.tsv` | 否 | models |
| mature_hmm | 成熟蛋白 HMM | `db/mature_hmm_cutoffs.tsv` | 否 | models |
| hmm_scores | 全基因组 × 90 HMM | `db/hmm_genome_scores_all.tsv` | 否 | models |
| identify | 新病毒识别 | `db/novelty_result.tsv`、`novelty_report.md` | 否 | novelty |
| merge_tables | 三层分界表合并 | `db/multi_level_cutoffs.tsv` | 否 | novelty |
| benchmark | 三种条件 benchmark | `db/benchmark_results.tsv`、`BENCHMARK.md` | 是 | eval |
| arbitrate | 仲裁规则单元测试（50 条） | `db/arbitration_test.tsv` | 否 | eval |
| combine_eval | 互补后性能复算（200 条） | `db/combine_eval.tsv` | 否 | eval |
| resolve | 冲突解决器评估 | `db/conflict_resolution.tsv` | 否 | eval |

## 运行

```bash
python src/tools/acvirus_plant/pipeline/orchestrate.py --list                 # 看阶段与状态
python src/tools/acvirus_plant/pipeline/orchestrate.py --profile thresholds   # 网络/阈值/评估/校准
python src/tools/acvirus_plant/pipeline/orchestrate.py --profile models       # HMM/多聚蛋白
python src/tools/acvirus_plant/pipeline/orchestrate.py --profile novelty      # 新病毒识别
python src/tools/acvirus_plant/pipeline/orchestrate.py --profile eval         # benchmark/仲裁/复算
python src/tools/acvirus_plant/pipeline/orchestrate.py --stage evaluate --force
python src/tools/acvirus_plant/pipeline/check_consistency.py                  # 一致性检查
```

日志在 `src/tools/acvirus_plant/pipeline/logs/`，状态在 `src/tools/acvirus_plant/pipeline/status.json`。

## 单批分类（生产）

```bash
export PATH="/d/tmp/tools/diamond:/d/tmp/tools/seqkit:$PATH"
export ACVIRUS_PRODIGAL_SHIM="D:/tmp/acvirus_db/prodigal_shim.py"

# 1) ACVirus 分类
python -u src/tools/acvirus_plant/upstream/cli.py classify \
  --contigs batch.fna --data_path D:/tmp/acvirus_db/db --out out/batch -t 16

# 2) 植物后处理
python src/tools/acvirus_plant/postprocess_plant.py \
  --classify-out out/batch --ref-db D:/tmp/acvirus_db/db \
  --hmm-scan-family --out out/batch/plant_enriched.tsv

# 3) 与自建仲裁（若同时跑了自建管线）
python analysis/acvirus_plant/classify.py --query-proteins batch.faa   --db D:/tmp/acvirus_plant/refprot --out out/batch/ours_calls.tsv
python src/tools/acvirus_plant/postprocess_plant.py   --classify-out out/batch --ref-db D:/tmp/acvirus_db/db   --ours out/batch/ours_calls.tsv --out out/batch/plant_final.tsv
```

## 版本与默认值（生产）

| 项 | 生产默认 | 备注 |
|---|---|---|
| 种界 | `db/expansion2/species_cutoffs_expanded2.tsv` | 两轮补株；insufficient 96→57 |
| 属 HMM | `db/taxon_hmm_cutoffs.tsv`，tier ∈ {core, core_long, extended_long} | 90 个，改判精确率 88.6% |
| 校准 | `db/confidence_v2_model.json`（identity isotonic） | AUC 0.81；旧 `calibration_map.json` 弃用 |
| 仲裁 | `arbitrate.py` + `resolve_conflicts.py` | 200 条实测属级 +4.6pp |
| 3Di | 只对 Potexvirus/Potyvirus/Allexivirus/Luteovirus/Umbravirus | 其余属与序列冗余 |
| 多聚蛋白 | CP 作 core 标记 | 非 CP 片段 HMM 未达 90% |

## 验收门槛（每批）

1. 自匹配：query 不得在参考库内；否则先剔除同种重建。
2. `near_duplicate` 比例 >30% → 该批不能作为新病毒证据。
3. `conflict` 比例 >10% → 人工抽检。
4. `hmm_no_hit` >50% → HMM 层对该批无效。
5. 新种候选按“距种界 ≤5pp”优先复核。
