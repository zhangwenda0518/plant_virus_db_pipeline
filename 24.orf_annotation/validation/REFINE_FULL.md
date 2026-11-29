# orf_refine 模块全库验证

基因组 7319；GenBank CDS 20631；用时 855s；新增 9034 ORF，纠正起点 7365 条。

| 方案 | exact | recall90 | locus | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|
| 基线（pyrodigal-rv） | 55.6% | 77.1% | 93.1% | 18105 | 2950 |
| 补全 + 起点纠正（模块） | 88.1% | 93.8% | 98.9% | 27139 | 4349 |

## 按科

| 科 | CDS | 基线 | 补全+纠正 | Δpp | 新增 |
|---|---:|---:|---:|---:|---:|
| Geminiviridae | 8515 | 49.3% | 94.9% | +45.5 | 6514 |
| Betaflexiviridae | 1424 | 61.5% | 91.9% | +30.4 | 346 |
| Solemoviridae | 1095 | 29.8% | 58.3% | +28.5 | 333 |
| Tombusviridae | 929 | 43.5% | 70.9% | +27.4 | 236 |
| Closteroviridae | 1197 | 71.9% | 89.6% | +17.6 | 137 |
| Alphaflexiviridae | 596 | 67.3% | 94.8% | +27.5 | 151 |
| Rhabdoviridae | 1160 | 80.2% | 92.5% | +12.3 | 71 |
| Alphasatellitidae | 233 | 42.1% | 94.8% | +52.8 | 131 |
| Secoviridae | 520 | 66.5% | 89.0% | +22.5 | 68 |
| Spinareoviridae | 170 | 33.5% | 95.9% | +62.4 | 72 |
| Caulimoviridae | 697 | 70.2% | 85.2% | +15.1 | 79 |
| Tospoviridae | 354 | 69.2% | 98.3% | +29.1 | 88 |
| Virgaviridae | 436 | 55.3% | 76.8% | +21.6 | 52 |
| Phenuiviridae | 217 | 58.1% | 95.9% | +37.8 | 12 |
| Bromoviridae | 286 | 62.6% | 90.9% | +28.3 | 40 |
| Tymoviridae | 203 | 52.2% | 82.3% | +30.0 | 61 |
| Tolecusatellitidae | 302 | 80.5% | 99.3% | +18.9 | 171 |
| Potyviridae | 704 | 46.7% | 54.1% | +7.4 | 328 |
| Partitiviridae | 320 | 71.9% | 86.9% | +15.0 | 27 |
| Fimoviridae | 247 | 78.9% | 95.1% | +16.2 | 6 |
| Kitaviridae | 220 | 76.4% | 94.1% | +17.7 | 25 |
| Botourmiaviridae | 89 | 42.7% | 80.9% | +38.2 | 4 |
| Nanoviridae | 126 | 73.8% | 97.6% | +23.8 | 16 |
| Amalgaviridae | 184 | 34.2% | 47.3% | +13.0 | 15 |
| Aspiviridae | 71 | 66.2% | 94.4% | +28.2 | 2 |
| Orthototiviridae | 51 | 56.9% | 72.5% | +15.7 | 4 |
| Benyviridae | 67 | 67.2% | 76.1% | +9.0 | 4 |
