# PVDP 数据库审稿式复核与核心层修复

**日期**：2026-12-20（北京时间）  
**对象**：本地核心数据 `data/site/`、2026-12-17-rc2 候选层、相关发布检查与静态实体入口  
**基准提交**：`9dd1b8dbd4`；审查时工作区含未提交改动，因此本报告只把实际读到的本地文件作为证据  
**审稿结论**：**Major revision / 维持 HOLD**。问题不是单一页面计数，而是核心父层与派生层来自不同清点。现已生成一个通过核心一致性门禁的 `2026-12-20-rc3` 候选副本，但在重建所有引用 accession 的下游层之前，不应替换正式发布或用于论文定量分析。

本次按 `data-auditor`、`wisp-integrity-review`、`wisp-evidence-audit`、`pvdp-result-audit` 与 `plant-virus-evidence` 的口径执行：先复算原始记录，再把“记录完整”“派生关系”“生物学正确性”和“文献证据强度”分开；没有把空记录解释为不存在，也没有把高置信标签当作人工确认。

## 1. 阻断性问题

### R1（严重）Ref.nr 与 Ref.species_rep 不是当前 Ref 父层的派生结果

当前 `Plant_Virus_Ref.Info.tsv` / `.fasta` 有 8,798 条唯一记录；按实际核酸序列计算，父层有 **8,589** 个唯一序列。然而：

- `Plant_Virus_Ref.nr.Info.tsv` 只有 **8,567** 条，其中 **69** 条 accession 根本不在当前父层；父层另有 **300** 条 accession 不在旧 NR 层（其中 209 条是精确重复成员，91 条是新唯一序列）。
- `Plant_Virus_Ref.species_rep.Info.tsv` 有 **7,083** 条，同样包含这 **69** 条父层外 accession。
- 因而，旧 NR 层的 `records_out=8567` 不能写成“从当前 8,798 条父层精确去重所得”；旧物种代表层也不能写成当前父层的物种代表集。

这是同一清点内无法自洽的派生链，直接使 8,567 / 7,083 及相关覆盖数字不能用于版本化定量叙述。证据见 `docs/reports/pvdp_core_release_audit_baseline_20261220.json` 的 `relationships`，由 `scripts/audit_core_release.py` 对实际 FASTA、TSV 和序列 MD5 重算。

### R2（严重）Full 的 FASTA 与元数据不能建立一一对应

当前 Full 层有 **213,195** 个 FASTA 标识符，却只有 **213,194** 行元数据：

- `S68164.1` 与 `QP747006.1` 有序列而无主元数据行；
- `KJ619376.1` 在主元数据中出现两次：一条是 1,690 nt 的非分节段序列元数据，另一条是无长度、标为 `Segmented_Complete` 的重复行；
- 因此剔除版本号后仍不是一一对应：FASTA 端多 2 个键，元数据端多 1 个重复出现。

这两个缺行并非需要外部猜测：`QP747006.1` 可在 `Plant_Virus_Full.NonSegmented.Info.tsv` 找到，`S68164.1` 可在仓库内旧 `Plant_Virus_Info.full.tsv` 找到。前者长度为 792 nt，后者为 1,537 nt，与 FASTA 一致。

### R3（高）Ref 的 8,798 对文件只做到“去版本号后双射”，没有做到位置一致

Ref FASTA 与元数据数量相等，剥离版本后缀后的 accession 也一一对应，但：

- 有 308 个标识符的写法不同（其中 246 个 FASTA header 无版本后缀）；
- 只有 94 个位置恰好相同，8,704 个位置不一致。

因此它目前不是“记录缺失 308 条”，而是**顺序和版本后缀契约失效**。任何按 FASTA 第 n 条读取 TSV 第 n 行的下游代码都会错配，严格发布门也应继续阻断。候选修复没有改动核酸或元数据值，只把记录按元数据顺序重排并将 header 写成同一 accession。

### R4（高）下游资源仍绑定旧 NR / 代表集，不能与新候选混用

从当前父层重建后的候选与旧派生层相比：

| 层 | 旧记录 | 候选记录 | 被移除 accession | 新增 accession |
|---|---:|---:|---:|---:|
| Ref.nr | 8,567 | 8,589 | 69 | 91 |
| Ref.species_rep | 7,083 | 7,088 | 87 | 92 |

对 `*.json/*.tsv/*.csv/*.txt/*.faa` 做被移除 accession 的固定字符串扫描，在排除核心表后仍于 **95** 个文件中命中；其中包括当前站点的 `global_search_index.json`、`dashboard_stats.json`、`isolate_accessions.tsv`、蛋白 FASTA、RNA 结构索引、`ref_host_source.json` 与文献补缺文件，也包含应单独标注为历史的基线文件。因而即使当前候选本身通过核心门禁，也必须区分活跃层与历史层、重建活跃引用层并核对孤儿数，才能发布；不能只替换四个核心文件。

## 2. 重要但非核心阻断的问题

### R5（中）57 个静态病毒实体页已不在当前实体索引中

`data/site/virus_pages/index.json` 当前列出 **4,928** 个 slug，但 `src/web/site/virus/` 有 **4,985** 个目录。多出的 **57** 个目录仍引用不存在的 `/data/virus_pages/<slug>.json`。示例：`actinidia-fungus-negative-stranded-rna-virus-1`、`astroviridae`、`chilli-leaf-curl-ahmedabad-virus-india`。

这些是旧构建遗留的静态产物，不是当前索引中的有效实体。应归档/下线，或生成明确的迁移页；不能继续以“当前快照实体数据”呈现。`scripts/check_site_quality.py` 同时存在对脚本字符串中动态 URL 的误报，后续应把真实断链与模板字符串区分，以免门禁噪声掩盖真实问题。

### R6（中）现有自动化门禁与测试未形成可放行信号

- 定向运行 4 个相关测试文件：**41 passed, 5 failed**。失败包括注册表工具数仍断言 47（实际 66）、agent 循环仍断言空答案、Skills README 仍写旧工具数、下载清单摘要/`pvdp-mcp.zip` 大小与当前文件不一致。
- `scripts/check_site_quality.py` 以失败退出；除上述 57 个真实缺失 JSON 外，还包含内联脚本字符串造成的伪断链。
- 这些失败多数是“代码/文档已更新而门禁预期未同步”，但在解决前，CI 不能证明发布包一致。

## 3. 已完成的优化

### 3.1 可重跑的只读审计

新增 `scripts/audit_core_release.py`，检查：

1. FASTA/TSV 的精确顺序、集合、唯一性和空标识符；
2. 仅剥离 accession 版本后缀后能否一一映射；
3. 用实际序列重算长度与 MD5，核对 `Length` / `Sequence_MD5`；
4. Ref → Ref.nr 的精确去重基数与序列集合关系；
5. Ref.nr / Ref.species_rep 是否仍含父层外 accession。

它只判断记录身份、序列校验与派生关系，不声称已证明分类或生物学正确。

### 3.2 在独立目录生成 rc3 候选

新增 `scripts/reconcile_core_tables.py`，从不改源目录地生成 `data/candidates/2026-12-20-rc3/`：

| 层 | 候选计数 | 一致性 |
|---|---:|---|
| Ref | 8,798 | FASTA/Info 逐一对应；长度与 MD5 零差异 |
| Ref.nr | 8,589 | 等于父层唯一序列数；无重复序列；全部属于父层 |
| Ref.species_rep | 7,088 | 全部属于新 Ref 与 NR |
| Full | 213,195 | 等于 FASTA 数；`QP747006.1`、`S68164.1` 已补齐；重复 `KJ619376.1` 行只保留长度匹配行 |

修复细节：

- Ref：重排 8,798 条并使 header 与元数据 accession 一致；核酸与元数据字段值未变。
- Full：补 2 行、移除 1 条重复行，统一 1,980 个版本号不同的 header；逐记录序列摘要核对未改变任何核酸。
- 随后从已对账父层重新运行精确去重与物种代表选择，而不是复用旧派生表。

机器回执在 `data/candidates/2026-12-20-rc3/reconciliation.json`，复核结果在 `data/candidates/2026-12-20-rc3/audit_core_release.json`：**passed=true, finding_count=0**。候选未复制到 `data/site/`，冻结的 2026-12-17-rc2 清单和正式发布状态均未改写。

### 3.3 自动测试

新增 `tests/test_core_reconciliation.py`，用小型夹具复现顺序错位、版本后缀、Full 缺行与重复 accession，并断言修复后四层通过审计；当前 **1 passed**。

## 4. 复核中确认的正常项

- `evidence.json`：793 条，`id` 无重复，793 条均有非空 `quote` 与 `source_url`。
- `coverage_matrix.json`：5,058 行，`ictv_name` 无重复，无负数值。
- `virus_vector_merged.json`：3,789 个病毒键，规范化名称无重复。
- `compound_index.json`：1,697 个化合物，compound ID 与名称无重复；2,082 条病毒关联。
- `disease_index_curated_v5.json`：379 个疾病，ID 与规范化名称无重复。
- `taxa/species_index.json`：5,478 个物种条目，slug 与规范化名称无重复。

证据状态仍需按原口径解释：793 条中 700 条标为 `confidence=high`，其中 302 条同时带 `review_flagged`；这不是“43.1% 错误率”，但再次说明高置信字段不能替代人工复核状态。

## 5. 发布前必须完成

1. **评审并接受 rc3 候选**：确认两个补回元数据行和 `KJ619376.1` 的保留规则符合数据治理政策。
2. **重建所有 accession 引用层**：至少包括蛋白、RNA 结构、宿主来源、引物、覆盖、结构、文献映射和静态病毒档案；重建后重跑本审计并单独核对下游连接率。
3. **创建新的版本清单**：使用新版本号发布，不改写 2026-12-17-rc2 的冻结回执；引用新版本时所有计数同时更新。
4. **处理 57 个孤立实体页**并区分站点门禁中的真断链与脚本模板伪路径。
5. **修复门禁和测试**，使发布包、工具描述、下载摘要与文件实际字节一致。
6. **开展领域级抽查**：本审计只证明记录/序列层一致；分类名、宿主证据、法规原文与照片许可仍需领域专家抽样复核。

## 6. 复现命令

```powershell
python -X utf8 scripts/audit_core_release.py data/site `
  --output docs/reports/pvdp_core_release_audit_baseline_20261220.json

python -X utf8 scripts/reconcile_core_tables.py `
  --source data/site `
  --out-dir data/candidates/2026-12-20-rc3 `
  --edition 2026-12-20-rc3

python -X utf8 scripts/audit_core_release.py data/candidates/2026-12-20-rc3 `
  --output data/candidates/2026-12-20-rc3/audit_core_release.json

python -X utf8 -m pytest -q tests/test_core_reconciliation.py
```

**最终判断**：修复脚本和候选解决了可定位的核心记录一致性问题，但数据库当前仍处于“分析就绪前的数据治理阶段”。只有完成下游重建和新版清单后，才适合把该候选用于论文数字或对外下载。
