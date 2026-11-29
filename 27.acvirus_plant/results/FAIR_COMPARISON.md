# 公平留出对比：剔除测试基因组所属种后重建 ACVirus 库

对象：`D:/tmp/acvirus_db/test_contigs.fna` 的 50 个植物病毒基因组。做法是把这些基因组所属的**整个种**（含同种其他株系与近重复株）从参考库中剔除，重建 ACVirus 库后再 classify，与真值和我们自己的 5 折留出实现对比。

## 方法

1. 用 `D:/tmp/acvirus_db/taxa.txt` 的 `Species` 列把 50 条 test genome 映射到种，得到 **50 个 Species 字面值 / 49 个归一化种**。
2. 剔除集合 = 种匹配 ∪ 近重复：
   - **种匹配**：`Species` 归一化后（去 `[isolate]`、`(variant)`、`- Strain` 等后缀）与测试种相同；
   - **近重复**：在全库 classify 的蛋白比对结果里，与某测试基因组 identity ≥ 95% 且覆盖其 ≥ 80% 蛋白的库基因组。
3. 在 `D:/tmp/acvirus_db_fair` 重建库，只对 50 条做 classify。

> 为什么要加近重复这一层：本库 `Species` 列抓自 GenBank 定义行，同一个种常有几十种写法
> （`Bhendi yellow vein India virus [India:...]`、`... - [Hn19]`、`...-Mild`）。只按字面值删会漏掉大量同种株系；
> 只按归一化种删仍会漏掉标签完全不同的同种记录（例如测试种 `Potyvirus glycitessellati` 与库内 `Soybean mosaic virus N` 蛋白 100% 相同）。

## 剔除规模

| 项 | 值 |
| --- | --- |
| 测试基因组 | 50 |
| 涉及种（Species 字面值 / 归一化组） | 50 / 49 |
| 仅按字面值删（不够） | 88 个基因组 |
| 按归一化种删 | 264 个基因组 |
| 近重复额外删 | 109 个基因组 |
| **合计剔除** | **373 个基因组** |
| 公平库剩余 | 6,936 / 7,309 个基因组（-5.1%） |
| 科 | 39（剔除前 39） |
| 属 | 222（剔除前 223） |
| 消失的科 | 无 |
| 消失的属 | Geminiviridae/Cobecusvirus |

## 建库

| 项 | 值 |
| --- | --- |
| `create_db` | 成功（exit 0） |
| 建库耗时 | 21.1 分钟（16 线程） |
| `database_network.tsv` | 213,014 条边 |
| `taxon_min_coverage.csv` | 4,970 行 |
| `classify` 耗时 | 14 秒（50 条，16 线程） |

## 结果

真值取 `analysis/acvirus_plant/db/eval_calls.tsv` 的 `true_family` / `true_genus`。50 条中 47 条有属真值，其余 3 条真值本身无属。

| 指标 | ACVirus（公平库） | 现有实现（5 折留出） |
| --- | --- | --- |
| 科 top-1 | **50/50 (100.0%)** | 49/50 (98.0%) |
| 属 top-1（严格，无属真值算错） | **42/50 (84.0%)** | 41/50 (82.0%) |
| 属 top-1（仅 47 条有属真值） | **42/47 (89.4%)** | 41/47 (87.2%) |
| 科判出率（结果非空） | 50/50 (100.0%) | 50/50 (100.0%) |
| 属判出率（结果非空） | 46/50 (92.0%) | 50/50 (100.0%) |
| 科不一致 | 1 条 | — |
| 属不一致 | 7 条 | — |

**置信度分布**

- ACVirus 科：High-confidence 50
- 我们 科：high 36、medium 10、low 4
- ACVirus 属：High-confidence 45、Low-confidence 1、空 4
- 我们 属：high 16、medium 9、low 24、below_threshold 1

**谁对谁错**

| 情形 | 科 | 属 |
| --- | --- | --- |
| ACVirus 对、我们错 | 1 | 4 |
| 我们对、ACVirus 错 | 0 | 3 |
| 双方都错 | 0 | 5 |

**置信度是否可信（属级）**

| 输出置信度 | ACVirus 判对数/总数 | 我们 判对数/总数 |
| --- | --- | --- |
| High-confidence | 42/45 | — |
| high | — | 13/16 |
| Low-confidence | 0/1 | — |
| medium | — | 8/9 |
| low | — | 20/24 |
| below_threshold | — | 0/1 |
| (空) | 0/4 | — |

## 不一致案例（7 条）

| genome | 真值（科/属） | ACVirus（科/属，置信度） | 我们（科/属，置信度） |
| --- | --- | --- | --- |
| LC863184.1 | Benyviridae / Benyvirus | Benyviridae / Benyvirus（High-confidence / High-confidence） | Virgaviridae / Pomovirus（medium / below_threshold） |
| NC_037095.1 | Partitiviridae / Deltapartitivirus | Partitiviridae / (空)（High-confidence / -） | Partitiviridae / Deltapartitivirus（high / low） |
| NC_076631.1 | Betaflexiviridae / Trichovirus | Betaflexiviridae / Trichovirus（High-confidence / High-confidence） | Betaflexiviridae / Tepovirus（high / low） |
| KJ957192.1 | Geminiviridae / Mastrevirus | Geminiviridae / (空)（High-confidence / -） | Geminiviridae / Mastrevirus（low / low） |
| MW328736.1 | Betaflexiviridae / Citrivirus | Betaflexiviridae / Citrivirus（High-confidence / High-confidence） | Betaflexiviridae / Prunevirus（medium / medium） |
| OQ921098.1 | Potyviridae / Potyvirus | Potyviridae / Poacevirus（High-confidence / Low-confidence） | Potyviridae / Potyvirus（high / high） |
| MK377388.1 | Virgaviridae / Hordeivirus | Virgaviridae / Hordeivirus（High-confidence / High-confidence） | Virgaviridae / Pecluvirus（high / low） |

## 自匹配是否排除干净

- 50 条测试基因组在公平库中的最佳命中：identity 中位数 **82.8%**，最高 **99.0%**，最低 **24.2%**；
- 最佳命中覆盖度中位数 **76.5%**，最低 **20.4%**；
- 最佳命中的库基因组等于自身或另一条测试基因组的条数：**0 / 50**；
- 仍有 ≥95% identity 蛋白命中的条数：**3**（NC_009549.1→NC_075109.1 97.5%；GU112051.1→GU112070.1 97.7%；AB439842.1→HG941641.1 99.0%）
- 这些 ≥95% 命中都指向**不同种**的库基因组（如 `AB439842.1`→`HG941641.1` 是 Tomato yellow leaf curl Al-Batinah virus），属于同属近缘，不是同种残留；
- 逐条数值见 `results/fair_vs_ours.tsv` 的 `best_db_hit` / `best_db_hit_identity` / `best_db_hit_coverage_pct`。

## 与只按种名剔除的差异

| 指标 | 只按归一化种剔除（264 条） | 种 + 近重复剔除（373 条，本报告） |
| --- | --- | --- |
| 科 top-1 | 50/50 (100.0%) | 50/50 (100.0%) |
| 属判对数（47 条） | 42/47 (89.4%) | 42/47 (89.4%) |
| 属判出率 | 45/50 (90.0%) | 46/50 (92.0%) |
| 科不一致 | 1 | 1 |
| 属不一致 | 7 | 7 |

两处翻转，总数互相抵消：

- `OQ921098.1`：只按种名删时库里还留着 100% 相同的 `OR483877.1`（标成 Alfalfa vein mottling virus），ACVirus 判对 Potyvirus；近重复层把它删掉后，最佳命中掉到 Poacevirus（24.2% identity），ACVirus 改判 Poacevirus（Low-confidence）。
- `NC_075049.1`：只按种名删时 ACVirus 属为空；近重复层删掉 `HE806446.1`（Peristrophe mosaic virus，98.4% identity，属名缺失）后，ACVirus 改判对 Begomovirus。

## 限制

1. 公平库比原库小 5.1%（7,309 → 6,936），近邻密度下降，ACVirus 的网络投票整体变难。
2. 属 `Geminiviridae/Cobecusvirus` 剔除后完全消失（原本只有该测试基因组 1 条），该条属级判定只能靠科内其他属，天然吃亏。
3. 真值就是 `taxa.txt` 的标签，与 ACVirus 建库同源，两者共享标签错误。例：`NC_076430.1` 真值 Nucleorhabdovirus，但库里 100% 相同的 `MN273311.1` 被标成 Betanucleorhabdovirus——ACVirus 的“错”其实是命中了另一条记录的标签。
4. 我们侧是 5 折留出（只移除同 fold 的基因组，不移除同种其他株系），口径比本报告的种级/近重复级留出**更宽松**；两组不是同一难度，只看相对高低。
5. ACVirus 的 `Coverage(%)` 是“当前库 + DIAMOND top-N 报出”下算出来的量，库变稀疏后同一对序列的覆盖度会明显变大（`AB439842.1`×`HG941641.1`：全库 10.5% → 公平库 86.6%），因此覆盖度与置信度不能跨库比较。
6. 近重复阈值（identity ≥95%、覆盖 ≥80% 蛋白）是经验值：更严会连近缘种一起删、库更小；更松会残留同种株系。

## 产物

- 公平库输入：`D:/tmp/acvirus_db_fair/taxa_fair.txt`、`all_virus_fair.fna`
- 剔除清单（含 `removal_reason`）：`D:/tmp/acvirus_db_fair/removed_genomes.tsv`
- 建库报告：`D:/tmp/acvirus_db_fair/fair_build_report.json`
- DB：`D:/tmp/acvirus_db_fair/db/`；classify 输出：`D:/tmp/acvirus_db_fair/test_out/`
- 逐条对比：`27.acvirus_plant/results/fair_vs_ours.tsv`
- 只按种名剔除的对照运行：`D:/tmp/acvirus_db_fair/species_only/`
- 日志：`D:/tmp/acvirus_db_fair/create_db_fair.log`、`classify_fair.log`
