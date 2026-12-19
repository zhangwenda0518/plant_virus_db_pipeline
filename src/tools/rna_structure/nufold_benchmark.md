# NuFold 植物病毒 RNA 基准（有实验结构，2026-11-18）

同一套 NuFold（761 MB 权重、RTX 4090、recycle=3）对 7 个有 PDB 实验结构的植物病毒 RNA 元件实测；
MSA 来自 Rfam seed 比对（RF00390 / RF04326）或本地 RefSeq 病毒库 BLAST 同源段，不是 rMSA 宏基因组库。
评估：C1' 原子、Kabsch 叠合、TM-score（d0=0.6√(L−0.5)−2.5）；配对 = C1'–C1' ≤10.5 Å 且 |i−j|≥4；±1 = 参考配对在预测中平移 1 位以内。

| PDB | 病毒 | 元件 | 长度 | MSA 行数 | 最佳 TM（4 ranks） | RMSD | rank1 ±1 配对 |
|---|---|---|---|---|---|---|---|
| 1KPZ | PEMV-1 | frameshift pseudoknot | 33 | 7 | **0.012** | 11.9 Å | 15/53 |
| 1A60 | TYMV | upstream pseudoknot | 44 | 8 | **0.101** | 6.8 Å | 47/53 |
| 7JJU | PLRV | xrRNA | 51 | 354 | **0.100** | 7.4 Å | 41/47 |
| 9CFN | Tombusvirus-like | xrRNA | 59 | 354 | **0.060** | 21.6 Å | 34/78 |
| 4P5J | TYMV | tRNA-like structure | 86 | 7 | **0.095** | 10.8 Å | 34/126 |
| 6MJ0 | TYMV | 3' UTR | 104 | 6 | **0.251** | 9.6 Å | 113/142 |
| 8ZMH | BMV | tRNA-like structure | 169 | 9 | **0.152** | 27.2 Å | 121/231 |

对照：2DER_C（76 nt tRNA 类，34,186 行 MSA）TM **0.479**、RMSD 4.33 Å——说明在“深 MSA + 代表性 RNA 类”条件下方法能给出接近天然的全局折叠；
而本表 7 个病毒元件（MSA 6–354 行）最佳 TM 仅 0.012–0.251，即使 51 nt + 354 行 MSA 也只有 0.10。

## 结论

1. **局部对、全局错**：多个目标 ±1 配对回收 70–90%（如 6MJ0 113/142、7JJU 41/47），但 TM 0.06–0.25，说明螺旋本身大体正确、整体排布错误。
2. **pLDDT 不可信**：pLDDT 71–84 与 TM 不相关（7JJU pLDDT 75.9 / TM 0.10）。
3. **“其他病毒”不能默认行**：只要没有深 MSA + 同源模板类，NuFold 输出只能当草稿；不能作为平台对外发布的真实 3D 结构。
4. **MSA 深度仍是主因之一**：2DER 的 34k 行 MSA 与病毒元件的 ≤354 行差距明显；但 7JJU 354 行仍失败，说明全局组装本身也有上限。

数据与脚本：`/root/autodl-tmp/bench3/`、`/root/autodl-tmp/nufold_out_bench/`（AutoDL 4090）。