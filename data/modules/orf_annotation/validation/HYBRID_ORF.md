# 混合 ORF 调用：closed + open + 同源证据

面板：100 个 complete genome / 382 条 GenBank CDS。
规则：rv closed ∪ 有 DIAMOND 同源证据的 open ORF（与 rv 重叠 ≥50% 的 open ORF 丢弃）；
oracle_union = rv ∪ 全部 open ORF（上限，不可实现）。

| 方法 | exact% | recall90% | locus% | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|
| pyrodigal_rv | 66.0% | 79.3% | 92.7% | 313 | 21 |
| orfipy_supported | 58.9% | 92.4% | 99.5% | 425 | 51 |
| hybrid | 67.5% | 84.3% | 98.2% | 339 | 24 |
| hybrid_start_corrected | 75.1% | 85.9% | 98.2% | 339 | 24 |
| oracle_union | 68.6% | 84.3% | 97.9% | 788 | 469 |

读法：

- `pyrodigal_rv`：精确、漏短基因；`orfipy_supported`：只保留有同源证据的 open ORF，召回高但仍有冗余；
- `hybrid`：rv 打底 + 证据 ORF 补漏，目标是在不显著增加 FP 的前提下把 recall90/locus 拉上去；
- `oracle_union` 不是可实现方案，只用来量化“上限还有多少”。
