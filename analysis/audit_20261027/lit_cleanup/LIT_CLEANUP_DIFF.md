# Literature 数据清理与新老版本 diff（2026-10-27）

## 结论

1. **清理**：按要求删除 24 条矛盾边、50 条动物/人靶标边、80 条泛称靶标边。三类互不重叠，共 **154 行 / 153 个键**。清理后：
   - 保持原粒度：**10,033 行** → `vector_host_lit.live.cleaned.json`
   - 大小写去重 + 修正 `n_papers`：**9,806 行** → `vector_host_lit.deduped.cleaned.json`（推荐作为上线候选）
   - 新版直接清理：**9,805 行** → `vector_host_lit.new.cleaned.json`（保留用于对比）
2. **Diff**：本地新版 9,958 条与线上 10,187 条是**同一组关系键**，不是两套数据。
   - 9,958 个键全部匹配，**0 个新增键、0 个丢失键**。
   - 线上多出的 229 行全部是**大小写变体重复**（223 组），新版把它们合并成一行。
   - 新版的关系键没有变化，变化在 `virus_ictv` / `known` / `virus_known` 元数据和 `n_papers`。
3. **重要 bug**：新版 9,958 条的 `n_papers` **不能用于表示支持论文数**。
   - 9,735/9,958 条边的 `n_papers = 1`。
   - 1,183 个键的新版 `n_papers` 小于线上合计；0 个大于。
   - 原因：`build_lit_edges.py` 的 `_add()` 只把每条输入行的**主 PMID** 放进 `_papers`，没有累加该行的 `n_papers`。线上 JSON 每条边只存一个主 PMID，所以合并后旧行里的其余支持论文全部丢失。
   - 典型：TYLCV → tomato 从 67 掉到 1；RSV → rice 从 70 掉到 3；TMV → *N. benthamiana* 从 52 掉到 1。
   - 新版 `n_papers` 分布：{1: 9735, 2: 217, 3: 6}。它只等于“合并进来的输入行数”，不是支持论文数。
   - 新版 `papers` 统计（4,687）也因此低于线上（6,205），是同一原因。
   - 全库 `n_papers` 合计：线上 13,906；新版 10,187；清理后 deduped **13,714** vs new.cleaned **10,032**（新版少记 **3,682** 次支持）。

## 1. 清理明细

| 类别 | 行数 | 判定 |
|---|---:|---|
| 矛盾边 | 24 | 证据句含 not transmitted / nonhost / unable to infect / detection failed 等 |
| 动物/人靶标 | 50 | `infects_host` 的 target 命中 cattle/bats/humans/mice/... |
| 泛称靶标 | 80 | `infects_host` 的 target 为 plants/plant/weeds/plant species/... |
| **合计（去重）** | **154** | 153 个唯一键；`viroids → plants` 一行两变体；`BPMV → soybean` 只删阴性那一行 |

> 删除口径是“证据句与断言相反 / 靶标类型不属于植物宿主 / 靶标为泛称”，不等于原关系一定为假（例如 CTV → sour orange 可能涉及株系差异，BPMV → soybean 另有阳性证据）。台账保留 `live_row`、PMID、DOI、evidence，可逐条回滚。

逐条台账：

- `removed_contradictions.tsv`（24）
- `removed_animal_targets.tsv`（50）
- `removed_generic_targets.tsv`（80）
- `removed_unique.tsv`（154，含 `categories` / `subtypes`）

清理后统计：

| 文件 | 行数 | transmission | host | viruses | targets |
|---|---:|---:|---:|---:|---:|
| live 原快照 | 10,187 | 1,605 | 8,582 | 3,568 | 3,711 |
| live.cleaned | 10,033 | 1,599 | 8,434 | 3,533 | 3,675 |
| deduped.cleaned（修正 n_papers） | 9,806 | 1,545 | 8,261 | 3,492 | 3,667 |
| new.cleaned（保留 bug 口径） | 9,805 | 1,545 | 8,260 | 3,492 | 3,666 |

> 为什么 deduped.cleaned 是 9,806 而 new.cleaned 是 9,805：`BPMV → soybean` 在线上有两条证据（一条“failed to identify BPMV”的阴性句、一条阳性句）。只删阴性行后，deduped 版保留了阳性行；新版在合并时只剩阴性句，按 153 个键整键删除后该关系消失。这不是数据丢失，而是新版合并策略的副作用，建议人工复核这一条。
>
> 清理后剩余 **221 个重复组 / 227 条重复行**，`deduped.cleaned.json` 已合并；`live.cleaned.json` 保留原粒度。
>
> 按行删除涉及 153 个键；最终 `live.cleaned.json` / `deduped.cleaned.json` 少 152 个键（BPMV 保留阳性行），`new.cleaned.json` 少 153 个键（BPMV 整键消失）。

## 2. 新旧逐条 diff

| 指标 | 数值 |
|---|---:|
| 线上总行数 | 10,187 |
| 线上唯一键（大小写不敏感） | 9,958 |
| 新版总行数 | 9,958 |
| 匹配键 | 9,958 |
| 仅线上有 | 0 |
| 仅新版有 | 0 |
| 重复组 | 223 |
| 被合并的线上重复行 | 229 |

`n_papers` 对比：

- 相等：8,775 个键
- 新版更小：1,183 个键
- 新版更大：0
- 新版 `n_papers = 1`：9,735 / 9,958

支持数损失最大的边：

| 病毒 | 关系 | 靶标 | 线上 n_papers | 新版 n_papers | 差 |
|---|---|---|---:|---:|---:|
| rice stripe virus | infects_host | rice | 70 | 3 | -67 |
| tomato yellow leaf curl virus | infects_host | tomato | 67 | 1 | -66 |
| potato virus x | infects_host | nicotiana benthamiana | 53 | 1 | -52 |
| tobacco mosaic virus | infects_host | nicotiana benthamiana | 52 | 1 | -51 |
| tobacco mosaic virus | infects_host | tobacco | 52 | 2 | -50 |
| potato virus y | infects_host | potato | 48 | 2 | -46 |
| rice stripe virus | transmitted_by | laodelphax striatellus | 41 | 2 | -39 |
| tomato brown rugose fruit virus | infects_host | tomato | 40 | 1 | -39 |
| tomato yellow leaf curl virus | transmitted_by | bemisia tabaci | 36 | 1 | -35 |
| turnip mosaic virus | infects_host | arabidopsis thaliana | 33 | 1 | -32 |
| tomato yellow leaf curl virus-israel | infects_host | tomato | 32 | 1 | -31 |
| tomato yellow leaf curl virus (tylcv) | infects_host | tomato | 32 | 2 | -30 |

证据/DOI 保留：

- 229 条被合并的重复行中，证据句在 `evidence_all` 中保留 **229/229**，缺失 **0**。
- DOI：229 条中 **225 条原本有 DOI，非空 DOI 丢失 0 条**；其余 **4 条原记录本身没有 DOI**：
- live row 1232: `pea enation mosaic virus` → `pea aphid` (PMID 6108064)
- live row 4567: `Rice stripe virus` → `Rice (Oryza sativa)` (PMID 26363817)
- live row 4032: `Tomato Spotted Wilt Virus (TSWV)` → `tomato` (PMID 26080477)
- live row 4031: `Tomato Spotted Wilt Virus (TSWV)` → `Thrips (unspecified)` (PMID 26080477)

字段变化（每个键的“最强行” vs 新版代表行）：

- `virus` 大小写变化：0
- `target` 大小写变化：0
- 主 `evidence` 变化：0
- 主 `doi` 变化：1
- 主 `pmid` 变化：0
- 主 `year` 变化：0

> 新版的主引用选择是对的：9,958 个键里，主 `evidence` / `pmid` / `year` 与线上最强行一致；只有 1 个键的主 DOI 不同——`Rice grassy stunt virus` → `Rice (Oryza sativa)`：live DOI `（空）` → 新版 `10.1111/mpp.13211`。229 条重复行的 evidence 全部保留，225 条非空 DOI 也全部保留；4 条原记录本身没有 DOI。真正的问题仍然是 `n_papers` 被压低，而不是引用句选错。

新版真正有价值的改进：

- `virus_ictv`：原新版 6,991 条边有 ICTV 名；清理后 deduped 版 6,893 条。
- `virus_known`：原新版 6,113 条边的病毒端能 join 上 curated 库（61.4%）；清理后 deduped 版 6,050 条。
- `known`：原新版 2,089 条边的 target 命中 curated VH 名录；清理后 deduped 版 2,078 条。
- `evidence_all` / `doi_all`：229 条重复行的 evidence 全部保留；225 条非空 DOI 全部保留，4 条原记录本身无 DOI。

## 3. 建议

1. **不要把 2026-10-26 的 9,958 版直接上线**：关系键没问题，但 `n_papers` 会把 67 篇支持的边显示成 1 篇，对外是严重误导。
2. **修 `build_lit_edges.py`**：在 `_add()` 里改为 `ent["n_papers"] += int(ed.get("n_papers") or 0)`（或输出 `pmid_all` 后再按 distinct PMID 计数），不要只数主 PMID。
3. **上线候选**：`vector_host_lit.deduped.cleaned.json`（9,806 条）已经同时做到：
   - 删除三类问题边；
   - 大小写去重；
   - `n_papers` 按线上原值求和；
   - 保留 `evidence_all` / `doi_all` / `pmid_all`；
   - 附带新版 `virus_ictv` / `known` / `virus_known` 元数据。
4. **仍需人工复核的同类问题**（本次未删，避免超出“24+50+80”的范围）：
   - `transmitted_by` 里指向动物/人的 12 条（Rabies → bats/dogs/cats 等）；
   - `infects_host` 里指向媒介的 12 条（如 TSWV → *Frankliniella occidentalis*，这是媒介被感染，不是植物宿主）；
   - `Aphids (unspecified)` / `Whiteflies (unspecified)` 等泛称媒介边（约 300+ 条），建议在 UI 上单独标记，不要和物种级媒介混在一起。

## 4. 文件

| 文件 | 内容 |
|---|---|
| `removed_contradictions.tsv` | 24 条矛盾边 |
| `removed_animal_targets.tsv` | 50 条动物/人靶标边 |
| `removed_generic_targets.tsv` | 80 条泛称靶标边 |
| `removed_unique.tsv` | 154 条去重删除台账 |
| `vector_host_lit.live.cleaned.json` | 10,033 行，原粒度清理版 |
| `vector_host_lit.deduped.cleaned.json` | 9,806 行，去重 + 修正 `n_papers` + 清理（推荐） |
| `vector_host_lit.new.cleaned.json` | 9,805 行，新版直接清理（保留 bug 口径，用于对比） |
| `diff_live_vs_new.tsv` | 9,958 个键的逐条 diff |
| `diff_redundant_rows.tsv` | 229 条被合并的线上重复行 |
| `diff_summary.json` | 机器可读汇总 |

## 5. 复现

```bash
python analysis/audit_20261027/lit_cleanup/build_cleanup_diff.py
```

脚本只读两个输入 JSON，所有输出写在本目录；不修改线上文件、不修改 `8.plant-insect/vector_host_lit.json`。
