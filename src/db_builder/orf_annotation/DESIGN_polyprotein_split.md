# 注释层同源分段（homology segmentation）设计

模块：`src/db_builder/orf_annotation`　**状态：已实现并上线（2026-11-01）**

> **实现与设计的差异（重要）**：设计稿写作时假设的主要场景"GenBank 拆开的多聚蛋白"
> 被实测推翻——29,053 条 CDS 里 251 对相邻同读框 CDS 中 248 对含终止密码子（独立基因），
> 真多聚蛋白≈0。真正落地后的实际场景：
> ① 起点纠正（NC_009759.1 端到端验证 corrected_start=7099 与金标准一致）；
> ② 融合 ORF 成分揭示（300 条 ≥800aa 抽样 2.3% 分解成 ≥2 段，起点纠正 2.0%）。
> 回归测试 `tests/test_segment_orfs.py` 10/10。

---

## 1. 要解决什么

ORF 层是"无终止六框扫描"，它输出的是**一段没有终止密码子的连续读框**。
但生物学上的"基因"和它并不总是一一对应，实测有两类偏差：

### 1.1 多聚蛋白：一个 ORF，多个产物

GenBank 把一条连续 ORF 拆成多个 CDS（翻译后切割或翻译偶联）。

全库扫描（29,053 条 CDS / 7,474 个基因组）：

| 判据 | 结果 |
|---|---|
| 同基因组内、同链、同读框、间距 ≤ 6 nt 的相邻 CDS 对 | **251 对 / 161 个基因组** |
| 占 CDS 比例 | 0.86% |

实例：

| 基因组 | CDS 对 | 间距 |
|---|---|---|
| NC_040564.1 Grapevine virus J | Coat protein (6416-7009) → RNA binding protein (7010-7321) | 0 nt |
| NC_077040.1 Grapevine foveavirus A | TGB1 → TGB2 | 3 nt |
| NC_043107.1 Cordyline virus 3 | coat protein → minor coat protein | 3 nt |

### 1.2 起始密码子选错：ORF 起点比真实基因早

orfipy 每个终止区只留**最长**的 ORF，如果上游有一个同框 ATG，就会把真实的
起点吞掉。

实测 2 例（60 基因组 / 188 金标准 CDS）：

| 基因组 | 真实 CDS | 我们的 ORF | 起点早 |
|---|---|---|---|
| NC_009759.1 | coat protein 7099-8013 | 6565-8010 | 534 nt（178 aa） |
| NC_038379.1 | 4 protein 3035-3379 | 2969-3376 | 66 nt（22 aa） |

---

## 2. 核心思路

**按同源证据把 ORF 蛋白切成若干不重叠的段，每段是一个独立产物。**

关键洞察：这两类问题用**同一个机制**解决——

- 多聚蛋白：切出多段 → 每段一个产物
- 起点错：第一段的起点就是真实起点

因为参考库里存的是**成熟蛋白**（GenBank 把多聚蛋白拆开注释），
所以一个融合 ORF 会分别命中每一个成熟蛋白，HSP 天然落在各自的区间上。

---

## 3. 算法

```
输入: 一个 ORF 的蛋白序列 + 核苷酸坐标 (orf.start, orf.end, strand)

1. DIAMOND blastp vs refprot，保留多 HSP
     --max-hsps 8  --max-target-seqs 50  --evalue 1e-5
   （不需要额外跑一遍搜索：--max-hsps 只是保留同一批搜索里的更多 HSP）

2. 贪心选段
   按 bitscore 降序排列 HSP
   依次接受与已选段不重叠的 HSP
   → 得到一组覆盖 query 的候选段

3. 过滤
   段长 ≥ 40 aa
   段 identity ≥ 30%
   选中段总覆盖 ≥ 80% 的 ORF 长度   ← 否则不拆，按普通蛋白处理

4. 触发条件
   段数 ≥ 2 才拆分；只有 1 段 → 原样返回

5. 坐标映射（蛋白坐标 → 核苷酸坐标）
   正链: nt_start = orf.start + (qstart-1)*3
         nt_end   = orf.start + qend*3 - 1
   负链: nt_start = orf.end - qend*3 + 1
         nt_end   = orf.end - (qstart-1)*3

6. 命名
   每段取该段最佳 HSP 的 reference product（DIAMOND stitle）
```

---

## 4. 已验证

### 4.1 多聚蛋白切分

构造 Grapevine virus J 的融合蛋白（Coat protein 197 aa + RNA binding protein 103 aa = 300 aa），
跑 DIAMOND `--max-hsps 8`，贪心选段结果：

| 段 | 区间 | 长度 | identity | 命中 |
|---|---|---:|---:|---|
| 1 | q1-197 | 197 aa | **100.0%** | YP_009551970.1 Coat protein [Grapevine virus J] |
| 2 | q198-300 | 103 aa | **100.0%** | YP_009551971.1 RNA binding protein [Grapevine virus J] |

切点 197/198 与 GenBank 的 CDS 边界完全一致。

### 4.2 起始密码子纠正

NC_009759.1 的长 ORF 6565-8010（482 aa），跑同一套：

| 段 | 区间 | identity | 命中 |
|---|---|---:|---|
| 1 | **q179-482** | **100.0%** | YP_001429589.1 coat protein [Potato virus P] |

q179 → 核苷酸偏移 178×3 = 534 nt → 真实起点 6565+534 = **7099**，
与金标准 CDS 7099-8013 完全吻合。

**注意**：这段只有 1 段，不触发"多聚蛋白拆分"，但**起点被纠正了**。
所以输出逻辑要分开：

- 段数 ≥ 2 → 多产物
- 段数 = 1 且段起点 > ORF 起点 + 阈值 → 起点纠正

---

## 5. 输出结构

保留 ORF 作为主实体，段作为子行（向后兼容）：

```
orf_id            genome        strand start end   length ... is_gene_call
NC_040564.1_2+_6416_7321  NC_040564.1  +  6416 7321  906  ...  1

# 新增子行
orf_id                     parent_orf                  seg  seg_start seg_end  product
NC_040564.1_2+_6416_7321#1 NC_040564.1_2+_6416_7321    1    6416      7009     Coat protein
NC_040564.1_2+_6416_7321#2 NC_040564.1_2+_6416_7321    2    7010      7321     RNA binding protein
```

新增列：`parent_orf`、`seg_index`、`seg_start`、`seg_end`、`seg_pident`、`seg_evalue`。

Web 表格默认按 ORF 折叠显示，展开看段；GFF3 输出段（`Parent=` 属性），
gbdraw 直接画成多个 CDS 箭头。

---

## 6. 风险与对策

| 风险 | 说明 | 对策 |
|---|---|---|
| **参考库冗余** | 同一条目既有多聚蛋白又有成熟肽记录，贪心会选 bitscore 高的长条，吞掉短的 | 若一段被另一段**完全包含**且长度差 >50%，优先保留短的（更具体） |
| **新病毒无近缘** | 段边界粗略 | 要求段 identity ≥30% 且总覆盖 ≥80%，否则不拆 |
| **短段噪声** | 40 aa 以下误命中 | 段长下限 40 aa |
| **起点误纠正** | 参考蛋白 N 端不完整导致段起点偏后 | 只有段起点**恰好落在同框 ATG 上**才接受纠正 |
| **负链坐标** | 容易算错（我今天已经踩过一次） | 单元测试覆盖负链，用 NC_040564.1 和一条负链案例做回归 |

---

## 7. 落地改动

| 文件 | 改动 | 行数 |
|---|---|---|
| `segment_orfs.py`（新增） | 分段算法 + 坐标映射 | ~200 |
| `annotate_engine.py` | DIAMOND 调用加 `--max-hsps 8`；调 `segment_orfs` | ~30 |
| `app.py` | 输出列 + 表格折叠显示 | ~50 |
| `gff3_from_annot.py` | 段输出为 CDS，带 `Parent=` | ~20 |
| `tests/` | 两个已验证案例做成回归测试 | ~80 |

**不需要额外的搜索开销**：`--max-hsps` 只是让 DIAMOND 保留同一批搜索里更多
HSP，不增加比对量。

---

## 8. 预期效果

| 指标 | 现状 | 分段后 |
|---|---|---|
| 边界精确（60 基因组 / 188 CDS） | 96.3% | 预计 **98%+**（2 例起点错被纠正） |
| 多聚蛋白基因组 | 161 个基因组输出 1 个长蛋白 | 输出 251 个正确产物 |
| 下游影响 | 长 ORF 的 domain 架构混在一起 | 每段独立做 domain/HMM 注释 |

---

## 9. 实施顺序

1. `segment_orfs.py` —— 算法 + 坐标映射（含负链单元测试）
2. 两个已验证案例做回归（Grapevine virus J 融合蛋白、NC_009759.1 起点）
3. 接 `annotate_engine`（DIAMOND 加 `--max-hsps 8`）
4. 输出列 + Web 折叠
5. 全库跑一遍，统计触发率（预期 ~0.86% 的 CDS 触发多段）
