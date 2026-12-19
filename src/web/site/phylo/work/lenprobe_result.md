# 长度代理实验：保守区长度下的 MAFFT 内存（2026-09-22 实测）

**目的**：验证「换成 ~1.2 kb 的保守区后，那台 2 核 / 3.5 GB 的服务器能不能跑」。
**做法**：把 105 条 Caulimoviridae 全长基因组各截到 1,200 bp（长度代理），
同机同参数跑 MAFFT `--auto`，用 `/usr/bin/time -v` 量峰值 RSS。
**执行环境**：WSL `Ubuntu-24.04`，20 核 / 31 GB，MAFFT v7.526。

## 结果

| 输入 | 线程 | 峰值 RSS | 墙钟 | 输出 | rc |
|:---|---:|---:|---:|---:|---:|
| 全长（平均 7,735 bp） | 2 | 2.93 GB | 8:29 | — | 被内核 OOM 杀（服务器） |
| 全长（平均 7,735 bp） | 20 | 12.4 GB | 10:55 | 2,747,115 B | 0 |
| **1,200 bp** | **2** | **269 MB** | **26.02 s** | 524,550 B | 0 |
| **1,200 bp** | 20 | **965 MB** | **12.50 s** | 509,430 B | 0 |

## 结论

**那台 2 核 / 3.5 GB 的服务器完全能跑保守区比对（269 MB / 26 秒）。**
"必须换机器"是**输入区域选错**造成的假象 —— ICTV 建同一棵树用的是
1,674 列 / 每条去间隙 1,158–1,512 bp（中位 1,227）的保守区，不是全长基因组。
（初版此处写「1,194–1,227 bp」有误，1,227 是中位数不是上界；复核见 `measure_ictv_aligns.py`。）
详细证据见 `REPRODUCE.md` 第 8 节。

## 复现

```bash
export PATH=~/plantvirus-tools/env/bin:$PATH
seqkit subseq -r 1:1200 Caulimoviridae.fa > lenprobe_1200.fa
/usr/bin/time -v mafft --auto --thread 2 lenprobe_1200.fa > out.aln 2> err.txt
grep 'Maximum resident set size' err.txt
```

原始 `/usr/bin/time -v` 输出保留在同目录的 `lenprobe_T2.err` / `lenprobe_T20.err`。
比对产物（`lenprobe_1200*.fa`、`lenprobe_1200_T*.aln`）无科学价值，已按项目约定
移入 `C-host_classify/archive/_pending_delete_20260922/`（本环境无回收站，归档而非删除）。
