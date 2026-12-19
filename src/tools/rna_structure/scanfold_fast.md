# ScanFold 2.0 fast-screen（2026-11-30）

在 ScanFold 2.0 原版基础上做的**结果等价加速**，用于全库长 RNA 扫描。
脚本：`src/tools/rna_structure/ScanFoldScanFast.py`（需放在 ScanFold2.0 仓库目录内，依赖其 `MeanMFE`/`StdDev` 模型与 `ScanFoldFunctions.py`）。

## 改了什么（只动调度，不动 z/结构）

1. **只算 `mfe()`，不默认算 `pf()`/ED/centroid**：ED/centroid 仅用于输出列，z 和结构不依赖。需要 ED 时用 `--ed` 两遍法，只对 `z < --ed-threshold` 的窗口补算。
2. **窗口级持久进程池**：每个 120 nt 窗口一个任务，`ProcessPoolExecutor` 复用，不逐窗口建池。
3. **模型只加载一次**：一个进程可连续处理多条 FASTA 记录。
4. 复刻原版的两个“怪行为”，保证逐位一致：
   - 末尾窗口 `Start=len-w+1` 但实际片段是 `seq[len-w+1:]`（长度 w-1）；
   - 所有窗口的 `Length` 特征都填 `window_size`（末尾 119 nt 也填 120）；
   - 末尾窗口用默认 `RNA.md()`（37 °C），忽略 `-t`。

## 用法

```bash
cd ~/sf2/ScanFold2.0-main          # 246 上已装好的 2.0 仓库
~/venv_sf2/bin/python ScanFoldScanFast.py input.fa \
  -w 120 -s 10 -r 100 --workers 16 --outdir out
# 需要 ED/centroid（仅 z<-2 的窗口）：
~/venv_sf2/bin/python ScanFoldScanFast.py input.fa \
  -w 120 -s 10 -r 100 --workers 16 --ed --ed-threshold -2 --outdir out_ed
```

## 验证（246，Python 3.10 / TF 2.15 / ViennaRNA 2.7.2）

| 序列 | 原版 2.0 | fast-screen | 加速 | 一致性 |
|---|---|---|---|---|
| 2,766 nt (266 窗口, s=10) | 11.99 s（scan ~8 s） | **1.17 s**（总 5.28 s，含 TF 加载） | ~7–10× | z/MFE/结构/序列/End **266/266 全同** |
| 24,205 nt (2,410 窗口, s=10) | 100.91 s | **3.10 s**（总 7.19 s） | **32.5×** | **2410/2410 全同** |

ED 全窗口（`--ed-all`）：
- 2,766 nt：**ED 与 centroid 266/266 与原版完全一致**，scan 1.63 s（总 5.26 s），原版 11.99 s。
- 24,205 nt：**ED 与 centroid 2410/2410 全同**，scan **4.95 s**（总 8.67 s），原版 100.91 s，**20.4×**。

ED 两遍法（`--ed --ed-threshold -2`，2,766 nt）：z<-2 的 35 个窗口，ED 与 centroid **35/35 与原版完全一致**；其余窗口 ED=NA；z/结构仍 266/266 全同。

## 全库估算

6,640 条 >1,500 nt 记录，平均 2,754 nt：fast-screen 约 **1.2 s/条** → **2.2 CPU-hours**；16 个 chunk 并行约 **10–15 分钟**。24 kb 最长植物病毒记录 3.1 s。

## 边界

- ED/centroid 默认不输出；需要时用 `--ed`，非候选窗口为 NA。
- 2.0 的 z 是 ML 估计（与 1.0 相关 ~0.986），fast-screen 不改变 2.0 内部的任何数值，只改变“算不算 pf”。
- `-s`/`-r` 未改；改这两个会改变结果。
