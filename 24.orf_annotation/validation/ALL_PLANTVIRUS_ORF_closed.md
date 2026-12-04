# 全量植物病毒 ORF 分析

基因组：7319；GenBank CDS：20631；工具：pyrodigal-rv / pyrodigal（meta，closed）。

## 总体

| 指标 | pyrodigal-rv | pyrodigal |
|---|---:|---:|
| exact | 59.5% | 51.2% |
| recall90 | 73.4% | 71.5% |
| locus(≥50%) | 89.7% | 88.3% |

## 按科（rv locus 升序，最差在前）

| 科 | 基因组 | CDS | rv exact | rv recall90 | rv locus | pyrodigal exact |
|---|---:|---:|---:|---:|---:|---:|
| Pamosaviridae | 2 | 3 | 33.3% | 33.3% | 33.3% | 33.3% |
| Fusagraviridae | 2 | 4 | 50.0% | 50.0% | 50.0% | 50.0% |
| Metaxyviridae | 3 | 6 | 50.0% | 50.0% | 50.0% | 16.7% |
| Tonesaviridae | 5 | 8 | 50.0% | 62.5% | 62.5% | 37.5% |
| Amesuviridae | 2 | 10 | 30.0% | 40.0% | 70.0% | 40.0% |
| Betaflexiviridae | 365 | 1424 | 65.3% | 73.9% | 79.8% | 59.5% |
| Orthototiviridae | 29 | 51 | 64.7% | 76.5% | 82.4% | 52.9% |
| Alphaflexiviridae | 132 | 596 | 70.0% | 75.2% | 83.1% | 60.1% |
| Caulimoviridae | 240 | 697 | 69.4% | 79.8% | 84.8% | 65.7% |
| Tombusviridae | 230 | 929 | 49.2% | 63.3% | 84.8% | 38.8% |
| Solemoviridae | 218 | 1095 | 31.6% | 45.6% | 85.1% | 26.7% |
| Potyviridae | 578 | 704 | 37.1% | 82.4% | 86.2% | 38.1% |
| Alphasatellitidae | 189 | 233 | 76.0% | 85.8% | 87.6% | 62.2% |
| Partitiviridae | 320 | 320 | 81.9% | 86.9% | 88.1% | 79.4% |
| Closteroviridae | 174 | 1197 | 72.4% | 81.7% | 88.7% | 64.8% |
| Endornaviridae | 49 | 49 | 59.2% | 89.8% | 89.8% | 49.0% |
| Kitaviridae | 107 | 220 | 79.1% | 86.8% | 90.9% | 70.0% |
| Benyviridae | 27 | 67 | 64.2% | 77.6% | 91.0% | 59.7% |
| Virgaviridae | 148 | 436 | 62.6% | 68.3% | 91.1% | 51.8% |
| Geminiviridae | 1951 | 8515 | 50.3% | 66.2% | 91.3% | 40.3% |
| Konkoviridae | 33 | 35 | 82.9% | 91.4% | 91.4% | 82.9% |
| Tymoviridae | 96 | 203 | 55.2% | 81.3% | 91.6% | 40.4% |
| Botourmiaviridae | 89 | 89 | 75.3% | 88.8% | 92.1% | 57.3% |
| Rhabdoviridae | 285 | 1160 | 79.0% | 89.8% | 92.4% | 71.3% |
| Aspiviridae | 53 | 71 | 85.9% | 93.0% | 93.0% | 80.3% |
| Bromoviridae | 192 | 286 | 80.8% | 84.3% | 93.0% | 71.0% |
| Geplanaviridae | 8 | 22 | 63.6% | 95.5% | 95.5% | 50.0% |
| Fimoviridae | 246 | 247 | 87.4% | 96.0% | 96.0% | 76.5% |
| Amalgaviridae | 98 | 184 | 41.3% | 48.9% | 96.2% | 39.1% |
| Secoviridae | 456 | 520 | 76.7% | 96.0% | 96.9% | 63.7% |
| Phenuiviridae | 155 | 217 | 89.9% | 97.2% | 97.7% | 82.5% |
| Tolecusatellitidae | 299 | 302 | 81.5% | 97.0% | 98.3% | 72.5% |
| Spinareoviridae | 138 | 170 | 81.8% | 94.1% | 98.8% | 87.1% |
| Tospoviridae | 215 | 354 | 96.0% | 98.9% | 98.9% | 90.7% |
| Nanoviridae | 123 | 126 | 82.5% | 95.2% | 99.2% | 79.4% |
| Mahapunaviridae | 1 | 2 | 100.0% | 100.0% | 100.0% | 0.0% |
| Mayoviridae | 20 | 36 | 91.7% | 100.0% | 100.0% | 75.0% |
| Sedoreoviridae | 39 | 40 | 87.5% | 97.5% | 100.0% | 87.5% |
| Tomosaviridae | 2 | 3 | 100.0% | 100.0% | 100.0% | 100.0% |

## 读法

- 这是全库参考基因组上的“与 GenBank 注释一致率”，不是绝对真值；部分记录本身注释不全。
- `locus` 低说明该科连基因位点都难找（短基因/重叠/高变）；`exact` 低但 locus 高说明主要是起点差异。
- 全量未加 `-c`（closed），因为参考库含部分/边缘不完整的记录；完整基因组上的 closed 结果见 `RV_STYLE_BENCH.md`。
