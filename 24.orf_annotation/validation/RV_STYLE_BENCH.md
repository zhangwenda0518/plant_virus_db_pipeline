# RV 风格 ORF 基准（含 orfipy）

面板：100 个 complete genome / 382 条 GenBank CDS。
方法对齐 pyrodigal-rv 仓库：closed 模式（orfipy 除外）、pyrodigal 固定遗传密码 1；
指标：exact = 起止完全一致；start/stop_diff = 仅一端不同；recall90 = 覆盖 ≥90%。

| 工具 | gold | exact | exact% | start_diff | stop_diff | both_diff | missed | recall90% | locus%(≥50%) | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| pyrodigal_meta_c1 | 382 | 216 | 56.5% | 64 | 15 | 65 | 22 | 76.2% | 90.1% | 334 | 46 |
| pyrodigal_rv | 382 | 252 | 66.0% | 37 | 12 | 64 | 17 | 79.3% | 92.7% | 313 | 21 |
| pyrodigal_gv | 382 | 218 | 57.1% | 64 | 14 | 64 | 22 | 76.4% | 90.1% | 333 | 45 |
| orfipy_open_min90 | 382 | 225 | 58.9% | 125 | 17 | 14 | 1 | 92.4% | 99.5% | 5462 | 5072 |
| orfipy_open_min300 | 382 | 203 | 53.1% | 114 | 17 | 34 | 14 | 85.9% | 93.2% | 667 | 322 |

说明：

- pyrodigal-rv 原仓库只比较 prodigal/pyrodigal-gv/pyrodigal-rv，未包含 orfipy；本表补上 orfipy。
- orfipy 没有 closed 模式，这里用 `--min 90 --table 1` 的 open 模式，多余预测即 open 模式的代价。
- GenBank CDS 未必全部正确（存在翻译表/边界注释问题），exact% 是“与注释一致率”，不是绝对真值。
- 面板只取 complete genome，且 N≤0.5%，与 RV 仓库口径一致。

## recall90 为什么低（重要）

- recall90 要求预测与 gold 的覆盖 ≥90%；对短基因，起点差 30–60 nt 就会从 90% 掉到 60–70%。
- 20 个基因组的抽查：pyrodigal-rv 的 **locus 召回（≥50%）是 89.9%，recall90 只有 75.4%，完全漏掉仅 5/69**。
  也就是说它基本都找到了基因位点，差的是边界（起点选择）。
- 按长度分层：<100 aa 的 recall90 只有 33.3%，100–300 aa 74.1%，≥300 aa 83.3%。短基因是主要失分点。
- orfipy 的 92.4% 是 open 模式把**所有 ORF**都报出来（5,341 条预测 / 382 个基因，14 倍），
  其中必然包含与 gold 完全一致的 ORF；它的高 recall 是用极低 precision 换来的，不能与 closed 的 gene caller 直接比。
- 结论：pyrodigal-rv 的模型不差，低的是“边界完全一致率”；对需要精确 CDS 的场景（提交/表达）仍应使用它，
  对“找到基因位点”的场景应看 locus 召回。
