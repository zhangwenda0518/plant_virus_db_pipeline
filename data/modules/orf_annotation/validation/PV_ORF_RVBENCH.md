# pv_orf 的 RV 风格基准（留一参考库）

面板 100 个 complete genome / 382 条 GenBank CDS；参考库剔除面板自身 382 条蛋白后重建（20239 条）。
阈值 identity≥40%；用时 197s。
对照行用 closed=True（与 pyrodigal-rv 仓库口径一致：complete genome 视为环状闭合）。

| 工具 | gold | exact | exact% | start_diff | stop_diff | both_diff | missed | recall90% | locus% | 预测数 | 多余预测 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| pv_orf（留一参考库） | 382 | 239 | 62.6% | 27 | 15 | 22 | 79 | 70.9% | 73.8% | 340 | 33 |
| **pyrodigal-rv + orf_refine（同库）** | 382 | 284 | **74.3%** | 50 | 11 | 24 | 13 | **87.2%** | **95.5%** | 409 | 39 |
