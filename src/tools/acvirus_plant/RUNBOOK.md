# 植物病毒分类/新病毒识别：生产运行手册

本手册对应“ACVirus 引擎 + 植物专用后处理”的生产配置，所有路径相对仓库根目录。

## 0. 依赖

| 组件 | 位置/版本 | 用途 |
|---|---|---|
| ACVirus（改造版） | `src/tools/acvirus_plant/upstream/cli.py` | 建库、分类、新病毒识别 |
| DIAMOND | `D:/tmp/tools/diamond/diamond.exe`（2.2.8） | 比对 |
| seqkit | `D:/tmp/tools/seqkit/seqkit.exe`（2.14.0） | ORF 长度统计 |
| Prodigal 兼容层 | `D:/tmp/acvirus_db/prodigal_shim.py`（默认 **pyrodigal-rv** 模型，高 GC 自动回退 pyrodigal） | ACVirus 调用 |
| pyrodigal / pyhmmer / leidenalg | pip | ORF 预测、HMM、聚类 |
| graph_tool | **不需要** | 只有 `draw` 用，已懒加载 |

环境变量（每次调用 ACVirus 都要带）：

```bash
export PATH="/d/tmp/tools/diamond:/d/tmp/tools/seqkit:$PATH"
export ACVIRUS_PRODIGAL_SHIM="D:/tmp/acvirus_db/prodigal_shim.py"
```

## 1. 建库（参考库变化时重跑）

```bash
# 1) 生成 ACVirus custom 模式输入（taxa.txt + all_virus.fna）
python src/tools/acvirus_plant/prepare_plant_db.py --outdir D:/tmp/acvirus_db

# 2) 建库（约 24 分钟，16 线程）
cd D:/tmp/acvirus_db
python -u "<repo>/src/tools/acvirus_plant/upstream/cli.py" create_db \
  --dbtaxa taxa.txt --dbfna all_virus.fna --dbpath db -t 16
```

产物：`db/database.dmnd`、`db/all_virus.faa`、`db/database_network.tsv`、`db/taxon_min_coverage.csv`。

## 2. 分类（每个批次）

```bash
python -u "<repo>/src/tools/acvirus_plant/upstream/cli.py" classify \
  --contigs <batch.fna> --data_path D:/tmp/acvirus_db/db \
  --out D:/tmp/acvirus_db/batch_out -t 16
```

输出：`final_result_with_confidence.tsv`（科/属/种 + 三档置信度）、`diamond_result.tsv`、`contigs.faa`。

## 3. 植物专用后处理（每条 contig 一行证据卡）

```bash
# 3a) 单源（只有 ACVirus）
python src/tools/acvirus_plant/postprocess_plant.py \
  --classify-out D:/tmp/acvirus_db/batch_out \
  --ref-db D:/tmp/acvirus_db/db \
  --hmm-scan-family \
  --out D:/tmp/acvirus_db/batch_out/plant_enriched.tsv

# 3b) 双源（同时跑了自建管线，推荐）
python analysis/acvirus_plant/classify.py --query-proteins <batch.faa> \
  --db D:/tmp/acvirus_plant/refprot --out out/batch/ours_calls.tsv
python src/tools/acvirus_plant/postprocess_plant.py \
  --classify-out out/batch --ref-db D:/tmp/acvirus_db/db \
  --ours out/batch/ours_calls.tsv --out out/batch/plant_final.tsv
```

`--ours` 列要求：`contig, family, genus, family_confidence, genus_confidence, family_identity, genus_identity`
（`analysis/acvirus_plant/classify.py` 的输出直接满足）。

仲裁结果列：`final_family` / `final_genus` / `arbitration_family` / `arbitration_genus`
（`agree` / `single_acv` / `single_ours` / `resolved_acv` / `resolved_ours` / `resolved_hmm_id` / `conflict`）。
`conflict` 为弃判，保留两个候选供人工复核。

读取的植物层（自动优先新版本）：

| 文件 | 内容 | 版本说明 |
|---|---|---|
| `analysis/acvirus_plant/db/expansion2/species_cutoffs_expanded2.tsv` | 196 属种界（两轮补株） | 首选；缺失时回退 `expansion/…expanded.tsv`，再回退 `species_cutoffs.tsv` |
| `analysis/acvirus_plant/db/taxon_hmm_cutoffs.tsv` | 90 个属 HMM 切点 + `tier` | 只有 `core/core_long/extended_long` 参与改判 |
| `analysis/acvirus_plant/db/confidence_v2_model.json` | identity isotonic 校准 | 用于 `family_calibrated_p` / `genus_calibrated_p` |

关键输出列：

- `species_verdict`：`known_species` / `candidate_new_species` / `candidate_new_genus`
- `species_flag`：`acvirus_species_below_demarcation`（ACVirus 给了种名但低于种界）、
  `acvirus_species_but_genus_divergent`
- `hmm_support`：`pass` / `below` / `no_hit`（`no_hit` 不是负证据）
- `hmm_suggested_genus` / `hmm_override`：同科 HMM 的第二意见（仅对非 High 的属判定）
- `near_duplicate`：identity ≥99%，不作为泛化证据

## 4. 与自建实现仲裁（可选，交叉验证）

```bash
python analysis/acvirus_plant/arbitrate.py   # 读取 src/tools/acvirus_plant/results/acvirus_vs_ours.tsv 做单元测试
```

生产规则（已实现）：

| 情形 | 决策 |
|---|---|
| 两边一致 | 采用，置信度取高 |
| 一边有判定 | 采用该边，按其概率分档 |
| 不一致，\|Δp\| ≥ 0.15 | 取概率高者 |
| 不一致，\|Δp\| < 0.15 | 标 `conflict`，不给 high |
| 任一方 near_duplicate | 标记，不作为泛化证据 |

## 5. 验收清单（每批必查）

1. **自匹配**：若 query 在参考库内，最佳命中会是自身；生产必须用库外序列，或剔除同种后重建库。
2. **近重复比例**：`near_duplicate=1` 的比例；高比例说明这批是重复样本，不能当新病毒证据。
3. **冲突率**：`conflict` 占比；>10% 说明两套判定的难度/口径不一致，需人工抽检。
4. **HMM no_hit 比例**：>50% 说明该批基因组不带 HMM 标记蛋白，HMM 层无效。
5. **种级候选**：`candidate_new_species` 里与种界差值 ≤5pp 的优先人工复核。

## 5b. 源码级注意事项（pyrodigal-rv / orfipy）

- `pyrodigal-rv` 按 **GC 窗口**选模型；模型 GC 上界约 0.613，序列 GC ≥0.70 时可能返回 **0 个基因**（无内部 fallback）。
  shim 已在单条序列 0 基因时自动回退 `pyrodigal`，无需人工干预；如要强制回退，设 `ACVIRUS_PRODIGAL_MODE=pyrodigal`。
- `pyrodigal-rv` 的 CLI **忽略 `-g`**（实测 -g 1/4/11 输出逐字节相同）：翻译表由所选模型决定，不能像 prodigal 那样强制表 1。
- `pyrodigal-gv` 的 62 个模型里 **0 个使用遗传密码 1**（多数为细菌/古菌表 11），不适合植物病毒；不要用它替代 rv。
- `orfipy --table` 是**内部字典 key，不是 NCBI 表号**：key `9` = NCBI 11，key `11` = NCBI 13（海鞘线粒体）。
  我们统一用 `--table 1`（标准表）是正确的。
- `orfipy --bed12` 输出有 bug（block 覆盖整条序列而非 ORF），不要用；解析 BED 时注意默认**不含终止密码子**。

## 6. 已知限制

1. 种界已做两轮补株：第一轮 29/30 属升级，第二轮 39/40 属升级（3 high / 29 medium / 7 low）。
   `insufficient` 属从 96 降到 **57**；仍未覆盖的属是 NCBI 只有参考本身 1 条记录。
2. 属级 HMM 只覆盖 90/196 属（库结构上限：75 属有某功能 ≥8 条序列）。
3. 3Di 未进入生产（与序列冗余，Spearman 0.851）；仅对 5 个补位属（Potexvirus、Potyvirus、Allexivirus、Luteovirus、Umbravirus）建议启用。
4. 多聚蛋白非 CP 片段依赖 Pfam 检出（60–87%），成熟蛋白 HMM 正在补（见 `MATURE_HMM.md`）。
5. 开集属级 false-call 46–54%，新属场景必须结合 `hmm_override` 与人工复核。
