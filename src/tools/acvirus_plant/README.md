# src/tools/acvirus_plant — ACVirus 植物病毒参考库

把 ACVirus 引擎（v1.4，upstream 源码见 `upstream/cli.py`）切到植物病毒参考库，作为现有 `analysis/acvirus_plant/`（5 折留出实现）之外的对照实现。

## 补丁清单

vendor 源码上共 5 处改动（前 3 处为此前已完成，后 2 处为本次运行补齐）：

1. **graph_tool 懒加载**：Windows 无 graph-tool，改为 try/except 导入；只有 `draw` 需要它，`draw_network` 入口用 `_require_graph_tool()` 明确报错。
2. **prodigal 兼容层**：环境变量 `ACVIRUS_PRODIGAL_SHIM` 指向 pyrodigal 实现的 shim（`bin/prodigal_shim.py`），无原生 prodigal 时也能基因预测。
3. **accession 归一化**：新增 `normalize_acc()`（去版本、去下划线、大写），用于 custom taxa 与 fna 的匹配。
4. **custom taxa 列数自适应**：`merge()` 和 `process_data()` 原来写死 VMR 的 12 列结构（accession 取 `row[11]`），4 列的 custom `taxa.txt` 会被整表跳过、所有分类变成 Unknown；现在按表头决定分类层级列（除最后一列外），最后一列为 accession。
5. **min coverage 归一化**：`calculate_min_coverage_final_robust()` 原来把 network 的 ID 去版本后与带版本的 taxa accession 比较，custom 库永远匹配不上，`taxon_min_coverage.csv` 只剩表头、置信度全变 Low；现在两侧都过 `normalize_acc()`。

## 输入与 DB 规模

输入由 `prepare_plant_db.py` 从 `analysis/acvirus_plant/db/taxa_genome.tsv` + `src/db_builder/orf_annotation/static_data/reference_genomes.fna` 生成到 `D:/tmp/acvirus_db`（ASCII 路径，避免外部二进制打不开中文路径）：

| 项 | 值 |
| --- | --- |
| 基因组 | 7,309 |
| 科 | 39 |
| ORF（prodigal/pyrodigal） | 18,325 |
| `all_virus.fna` | 31,474,064 B |
| `all_virus.faa` | 9,185,715 B |
| `database.dmnd` | 9,442,377 B |
| `database_network.tsv` | 231,077 条边 |
| `taxon_min_coverage.csv` | 5,285 行 |

## 建库记录

```bash
export PATH="/d/tmp/tools/diamond:/d/tmp/tools/seqkit:$PATH"
export ACVIRUS_PRODIGAL_SHIM="D:/tmp/acvirus_db/prodigal_shim.py"
python -u src/tools/acvirus_plant/upstream/cli.py create_db \
  --dbtaxa taxa.txt --dbfna all_virus.fna --dbpath db -t 16
```

- 工具：DIAMOND v2.2.8、seqkit v2.14.0、pyrodigal（shim）。
- 耗时：**约 24 分 10 秒**（03:00:46 → 03:24:56，16 线程）。主要开销是 7,309 基因组的自比对与 23 万条边的流式建网，纯 Python 单线程阶段约 9 分钟。
- `taxon_min_coverage.csv` 在打补丁 5 后用 `database_network.tsv` 单独重算，无需重跑建库。

## classify smoke test

```bash
python -u src/tools/acvirus_plant/upstream/cli.py classify \
  --contigs D:/tmp/acvirus_db/test_contigs.fna \
  --data_path D:/tmp/acvirus_db/db \
  --out D:/tmp/acvirus_db/test_out -t 16
```

- 输入：seed=42 从 `all_virus.fna` 随机抽 50 个基因组（`D:/tmp/acvirus_db/test_contigs.fna`）。
- 耗时：**14 秒**（16 线程），含 prodigal、DIAMOND、自比对、建网与置信度打分。
- 判出率：科 50/50，属 47/50（3 条真值本身无属）；科/属置信度全部 High-confidence。
- 输出齐全：`final_result.tsv`、`final_result_with_confidence.tsv`、`final_node.csv`、`final_network.csv`。

## 与现有实现的对比

同批 50 条、同一真值（`analysis/acvirus_plant/db/eval_calls.tsv`）：

| 指标 | ACVirus | 现有实现（5 折留出） |
| --- | --- | --- |
| 科 top-1 | 50/50 (100%) | 49/50 (98%) |
| 属 top-1（47 条有属真值） | 47/47 (100%) | 41/47 (87.2%) |
| 科/属判出率 | 50/50、47/50 | 50/50、50/50 |

**口径警告**：ACVirus 的参考库包含这 50 条 query，49/50 的最佳命中是自身（覆盖度 ≥99.45%），所以 100% 主要是自匹配。排除自身后取最佳近邻，ACVirus 仍为科 50/50、属 46/47，说明库标签与检索在本批近重复样本上可靠，但新病毒场景仍需真正的留出评估。

明细见 `results/acvirus_vs_ours.tsv` 与 `results/COMPARISON.md`。

## 公平留出（剔除测试种后重建库）

上面的 100% 含自匹配，不能当作新病毒场景的成绩。为此另建了一套公平库：把 50 条测试基因组所属的**整个种**（含同种其他株系）连同同种近重复株从参考库剔除，重建库后再跑同一批 50 条。

| 项 | 值 |
| --- | --- |
| 剔除 | **373 个基因组**（种名归一化匹配 264 + 近重复补 109） |
| 涉及种 | 50 个 Species 字面值 / 49 个归一化种 |
| 公平库 | **6,936 / 7,309 基因组（-5.1%）**，39 科 |
| 属变化 | 223 → 222；`Geminiviridae/Cobecusvirus` 消失（原本只有测试基因组 1 条） |
| 重建耗时 | 21.1 分钟（16 线程）；`database_network.tsv` 213,014 条边；`taxon_min_coverage.csv` 4,970 行 |
| classify | 14 秒（50 条） |

| 指标 | ACVirus（公平库） | 现有实现（5 折留出） |
| --- | --- | --- |
| 科 top-1 | **50/50 (100%)** | 49/50 (98%) |
| 属 top-1（47 条有属真值） | **42/47 (89.4%)** | 41/47 (87.2%) |
| 属 top-1（严格，无属真值算错） | 42/50 (84%) | 41/50 (82%) |
| 科 / 属判出率 | 50/50、46/50 | 50/50、50/50 |
| 科 / 属不一致 | 1 条、7 条 | — |

结论：

- 剔除同种后科准确率仍是 **50/50**，说明科级不靠自匹配；属级从含自匹配时的 47/47 掉到 **42/47**，掉下来的正是必须靠近缘种才能判的条目。
- 自匹配已排除干净：最佳命中为自身或其他测试基因组的 **0/50**；仍有 3 条 ≥95% 蛋白命中，但都指向**不同种**（如 `AB439842.1`→`HG941641.1` 99.0%，Tomato yellow leaf curl Al-Batinah virus）。
- 置信度：属级 High-confidence 42/45 判对；唯一的 Low-confidence 是错的（`OQ921098.1`）。
- 近重复层纠了一处隐性泄漏：只按种名删时 `OQ921098.1` 还能找到 100% 相同的 `OR483877.1`（标签不同），近重复层删掉后它改判 Poacevirus（Low-confidence）。

明细见 `results/FAIR_COMPARISON.md` 与 `results/fair_vs_ours.tsv`；只按种名删的对照运行留在 `D:/tmp/acvirus_db_fair/species_only/`。

### 公平留出 200 条（统计扩展，2026-11-02）

为让结论有统计意义，把同一套方法扩到 **200 条**：从 `analysis/acvirus_plant/db/eval_calls.tsv` 有真值的 7,162 条中按科分层抽取（seed 20261103，37 科，每科最多 10 条、至少 1 条），其中 174 条有属真值。

| 项 | 值 |
| --- | --- |
| 涉及种 | 197 个 Species 字面值 / 193 个归一化种 |
| 剔除 | **925 个基因组**（归一化种 751 + 近重复补 174；只按字面值 555） |
| 公平库 | **6,384 / 7,309 基因组（-12.7%）**，37 科 / 217 属 |
| 消失的科 | `Metaxyviridae`、`Sedoreoviridae`（整科被剔除，科级只能靠跨科近邻） |
| 消失的属 | 6 个（Amesuviridae/Temfrudevirus、Geplanaviridae/Stupevirus、Metaxyviridae/Cofodevirus、Sedoreoviridae/Phytoreovirus、Solemoviridae/Polemovirus、Tombusviridae/Tralespevirus） |
| 重建 / classify | 约 17 分钟（16 线程）/ 25 秒（200 条） |

| 指标 | ACVirus（公平库） | 现有实现（5 折留出） |
| --- | --- | --- |
| 科 top-1（all / called） | **188/200 (94.0%) / 188/193 (97.4%)** | 192/200 (96.0%) / 192/197 (97.5%) |
| 属 top-1（all / called） | **151/200 (75.5%) / 151/179 (84.4%)** | 151/200 (75.5%) / 151/195 (77.4%) |
| 属 top-1（174 条有属真值） | **151/174 (86.8%)** | 151/174 (86.8%) |
| 科 / 属判出率 | 96.5% / 89.5% | 98.5% / 97.5% |
| 科 独对（ACVirus / 我们） | 2 / 6 | — |
| 属 独对（ACVirus / 我们） | 12 / 12 | — |
| 科 / 属双方都错 | 6 / 11（属级限 174 条） | — |

结论：

- 科级 `called` 口径基本打平（97.4% vs 97.5%）；`all` 口径 ACVirus 低 2 个百分点，原因是它对 7 条完全不判（5 条最近邻被剔除、2 条属于被整科删除的科）、另有 5 条判错；我们侧 3 条不判、5 条判错。
- 属级 `all` 两边同为 151/200；但 ACVirus 判出 179 条、判对 151 条（84.4%），我们判出 195 条、判对 151 条（77.4%）。ACVirus 更保守，`called` 精度更高；双方各独对 12 条，174 条有属真值中双方都错 11 条。
- 自匹配已排除干净：200 条测试基因组在公平库中 0 条，最佳命中为自身或另一条测试基因组 0/200；仅 2 条最佳命中 ≥95%，逐条核对均为**不同种**（`HG793000.1`→`FM164938.1` 97.9%；`OQ168370.1`→`DQ116877.1` 96.5%）。
- 与 50 条版本比，科 50/50→188/200、属 42/47→151/174 有所下降：200 条按科分层纳入了更多小科，且 `Metaxyviridae`、`Sedoreoviridae` 整科消失；两组难度不同，不能直接当作退化。
- 难度口径仍不对等：自建侧 5 折只删同 fold，200 条中仍有 38 条至少保留 1 条同种株系、44 条至少保留 1 条 ≥95% 近邻；ACVirus 侧这些全部被删。只能看相对高低。

明细见 `results/FAIR200_COMPARISON.md` 与 `results/fair200_vs_ours.tsv`。

## 未做 / 限制

- `tree`：本机无 mafft/iqtree/trimal，未运行。
- `draw`：无 graph-tool，入口会明确报错，未运行。
- 未跑全量 7,309 条 classify（只做 50 / 200 条 smoke test + 对比）。
- `analysis/acvirus_plant/` 下的现有脚本与结果未改动，仅作为对照读取。

## 复现脚本

- `prepare_plant_db.py`：生成 `taxa.txt` / `all_virus.fna`。
- 抽样与对比脚本（ASCII 路径）：`D:/tmp/acvirus_db/scripts/sample_contigs.py`、`D:/tmp/acvirus_db/scripts/compare_calls.py`。
- 公平留出 50 条：`D:/tmp/acvirus_fair_work/build_fair2.py`（剔种 + 近重复）、`analyze_fair.py`（对比）、`make_report.py`（生成 `FAIR_COMPARISON.md`）。
- 公平留出 200 条：`D:/tmp/acvirus_fair200_work/sample200.py`（分层抽样）、`build_fair200.py`（剔种 + 近重复）、`analyze_fair200.py`（对比）、`make_report200.py`（生成 `FAIR200_COMPARISON.md`）、`leakage200.py`（5 折口径难度差）。
- 运行日志：`D:/tmp/acvirus_db/create_db2.log`、`D:/tmp/acvirus_db/classify50.log`、`D:/tmp/acvirus_db_fair/create_db_fair.log`、`D:/tmp/acvirus_db_fair/classify_fair.log`、`D:/tmp/acvirus_db_fair200/create_db_fair200.log`、`D:/tmp/acvirus_db_fair200/classify_fair200.log`。
