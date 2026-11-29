# 非标准 CDS 归因（2,268 条）

`ALL_START_CORRECTION.md` 之后仍有 7,207 条 CDS 与 GenBank 不一致。按"能否被任何
ORF 枚举器还原"拆开：5,045 条可以（已被证据补全吃掉），**2,268 条（11.0%）结构上
不是标准 ORF**。本文件说明这 2,268 条到底是什么，以及为什么"多聚蛋白成熟蛋白
坐标映射"不是处理它们的主要工具。

## 对金标准蛋白逐条比对

| 类别 | 数量 | 占比 | 含义 |
|---|---:|---:|---|
| `exact_protein` | 867 | 38.2% | **蛋白本身完全正确**，只是 CDS 起始密码子不是 ATG/GTG/TTG |
| `diverges_later` | 799 | 35.2% | N 端 20 aa 一致，下游分叉 → 程序性移码或读通 |
| `other` | 413 | 18.2% | 首残基被 GenBank 强制为 M，或 CDS 从 contig 边界起（partial） |
| `first_residue_diff` | 189 | 8.3% | 仅首残基不同 |

## 起始密码子分布（蛋白可还原的 1,056 条）

| 密码子 | 数量 | 说明 |
|---|---:|---|
| ATG | 314 | 标准起始，但坐标仍不合规（多因 CDS 长度非 3 的倍数或含内部终止） |
| CTG | 109 | 公认的替代起始 |
| ATA | 55 | 公认的替代起始 |
| AAT / AAA / AAG / GGG | 147 | **不是起始密码子**：多为 contig 边界起的 partial CDS |
| ATT | 28 | 替代起始 |
| 其他 | 约 300 | 同上，多为 partial |

## 按科

| 科 | 非标准 CDS | 主要类型 |
|---|---:|---|
| Geminiviridae | 429 | exact_protein 240 / diverges_later 103 |
| Solemoviridae | 394 | diverges_later 267（P1-P2 −1 移码） |
| Potyviridae | 328 | exact_protein 254（partial / 非 ATG 起始） |
| Tombusviridae | 253 | diverges_later 171（读通） |
| Caulimoviridae | 108 | other 61 |
| Virgaviridae | 106 | diverges_later 74（读通） |
| Closteroviridae | 101 | exact_protein 46 / diverges_later 38 |
| Amalgaviridae | 98 | diverges_later 89 |

## 结论

1. **多聚蛋白成熟蛋白坐标映射不是这里的主力**。植物病毒的多聚蛋白（potyvirus 等）
   GenBank 本来就注释成一条 CDS，没有"拆开的成熟蛋白"需要拼回去；蛋白层面的
   成熟片段已经在 `db/polyprotein_segments.tsv`（6,848 段），基因组坐标换算由
   `24.orf_annotation/segment_orfs.py` 负责，且已接入 `annotate_engine`。
2. 真正的两块是：
   - **起始密码子口径**（1,056 条，46.6%）：蛋白已经对了，差的是 GenBank 允许
     CTG/ATA 甚至把 contig 边界的任意三联体当起点。放宽起点集合能提高坐标一致率，
     但 partial CDS 的"起点"本质上不存在，无法还原。
   - **移码/读通**（799 条 + 部分 other，约 40%）：Solemoviridae 的 P1-P2 −1 移码、
     Tombusviridae/Virgaviridae 的通读。这需要按移码/读通翻译产物，而不是改坐标。
3. 因此 `exact` 的架构上限约 **89%**（5,045 可枚举 + 13,424 已精确 = 89.5%）；
   当前 86.8% 已接近该上限，剩余差距属于注释语义，不是调用器能力。

## 如果要把这 2,268 条也做进去

按收益排序：

1. **读通扩展**（Tombusviridae / Virgaviridae / Solemoviridae，约 300 条）：
   内部终止密码子处不停，继续翻译到下一个同框终止；产物与金标准比对即可验证。
2. **−1 移码翻译**（Solemoviridae，约 267 条）：在参考蛋白比对的断点处切换读框。
3. **替代起始密码子集合**（CTG/ATA/ATT/ATC，约 190 条）：补全枚举时放开起点，
   但必须保留同源证据过滤，否则候选数会再涨一个量级。

这三项都会改变"产物"的语义，需要单独一层产物表（protein product），
不应直接改 CDS 坐标表。
