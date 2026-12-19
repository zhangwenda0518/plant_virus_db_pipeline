# wasm_kernels — 比较基因组 / 进化动力学内核（Rust → WASM）

同一份 Rust 内核，构建成两个 WASM 产物：

| 产物 | 目标 | 大小 | 用途 |
|:--|:--|--:|:--|
| `pvdb-kernels.wasm` | `wasm32-wasip1` bin | 202,955 B | 服务器 / Python 插件（wasmtime-py、pwasm） |
| `kernels.wasm`（站点副本） | `wasm32-wasip1` cdylib | 201,246 B | 浏览器 `/tools/analyze/`（2026-12-03 页面下线，产物归档于 `_archive/tools_analyze_20261203/`），`worker.js` 提供 5 个 WASI import 的 shim |

浏览器产物只 import `random_get / environ_get / environ_sizes_get / fd_write /
proc_exit` 五个 WASI 函数，不需要 WASI 运行时、不需要 COOP/COEP，也不上传序列。

## 算什么

输入：**已比对**的多序列 FASTA（等长；按最短序列截断），可选 `#META`（name、date、
location）与 `#WINDOW`（默认 200 nt）。输出：一个 JSON。

| 类别 | 指标 |
|:--|:--|
| 比较基因组 | 成对 identity 矩阵（SDT 口径）、min/max/mean、A/C/G/T、GC、GC3、Ts/Tv、16 种二核苷酸 odds、64 密码子计数、RSCU、ENC（Wright）、Ka/Ks（Nei-Gojobori 1986，含通路平均与 stop 路径排除） |
| 进化动力学 | S、π（pairwise deletion）、Watterson θw（绝对值 + 每 site）、Tajima's D（scikit-allel 同式）、Fu's Fs（Ewens 递推）、单倍型数、Hd、k、mismatch histogram、折叠 SFS、Fst（按 location 分组）、Shannon 熵、滑窗 π/S/熵 |

口径（与 MMPV-RNA 对齐）：

- identity = `match / comparable × 100`；`comparable` 排除任一侧为 `-` 或 `.` 的列。
- π = 逐对比较（pairwise deletion）的每 site 差异均值；S = 至少 2 个 ACGT 等位基因的列数。
- θw = S / a1（绝对值）；Tajima's D = `(Σ site-mpd − S/a1) / sqrt(e1·S + e2·S(S−1))`，
  与 `popgen_analysis._diversity_core` / `scikit-allel.tajima_d` 同式。
- Ka/Ks：S/N sites 取两密码子均值；差异用 NG86 全通路平均，排除经过 stop 的通路；
  JC 校正 p ≥ 0.75 记 null；`mean_omega = mean(dN) / mean(dS)`（DnaSP/MMPV 口径）。
- 矩阵在 `n > 200` 时省略（`matrix_omitted: true`）。
- 仅核酸；SDT 的 AA 模式未实现。输入必须已比对；Ka/Ks 还要求**单读框 CDS**。

## 构建

```bash
rustup target add wasm32-wasip1
cd tools/wasm_kernels

# 服务器 bin
cargo build --release --target wasm32-wasip1 --bin pvdb-kernels
# 浏览器 cdylib（页面已于 2026-12-03 下线，产物归档，不再随站点发布）
cargo build --release --target wasm32-wasip1 --lib

cp target/wasm32-wasip1/release/pvdb-kernels.wasm pvdb-kernels.wasm
cp target/wasm32-wasip1/release/pvdb_kernels.wasm ../../_archive/tools_analyze_20261203/kernels.wasm
```

仓库已带两份构建好的产物，不装 Rust 也能直接跑。

## 运行（服务器 / Python）

```bash
pip install wasmtime            # 生产路径
python tools/wasm_kernels/run_kernels.py aligned.fa wasmtime

pip install pwasm               # 纯 Python 兜底
python tools/wasm_kernels/run_kernels.py aligned.fa pwasm
```

```python
import sys
sys.path.insert(0, "tools/wasm_kernels")
from run_kernels import run_wasmtime

result, elapsed_s = run_wasmtime(open("aligned.fa", "rb").read())
print(result["diversity"]["tajima_d"], result["ka_ks"]["mean_omega"])
```

## 运行（浏览器，页面已下线）

`src/web/site/tools/analyze/` 已于 2026-12-03 下线并归档到 `_archive/tools_analyze_20261203/`，
以下仅作技术记录：

- `worker.js`：`WebAssembly.instantiate(bytes, {wasi_snapshot_preview1: shim})`
- 数据通过 `alloc / run(ptr,len) / result_ptr / result_len` 线性内存 ABI 传递
- 页面：`/tools/analyze/`（比较基因组 / 进化动力学两个 Tab）

## 实测与校验（2026-12-01）

| 数据 | wasmtime | pwasm | 浏览器端到端 |
|:--|--:|--:|--:|
| 15 seq × 1,200 nt（平台 `example_phylogeo.fasta`） | **5.4 ms** | 13,867 ms（约 2570×） | — |
| 32 seq × 16,078 nt（平台 `analysis/gcva_phylogeo/gcva_32.fasta`） | **200.3 ms** | 未跑（>分钟级） | **0.56 s**（含 JSON 解析与绘图） |

与 MMPV-RNA 参考实现逐项一致：

| 指标 | 本内核 | MMPV `popgen_analysis._diversity_core` |
|:--|--:|--:|
| S（15 × 1,200） | 301 | 301 |
| π | 0.108437 | 0.108437 |
| θw | 92.570884 | 92.570884 |
| Tajima's D | 1.7998 | 1.7998 |
| Hd / k | 1.0 / 130.1238 | 1.0 / 130.1238 |
| S（32 × 16,078） | 1631 | 1631 |
| π / θw / D | 0.01582 / 404.991482 / -1.4042 | 0.01582 / 404.991482 / -1.4042 |

Ka/Ks（15 × 1,200）与 MMPV `utils.dnasp.compute_ka_ks` 一致：
`mean dN = 0.1148`、`mean dS = 0.1280`、`ω = 0.8968`（MMPV：0.11476 / 0.12797 / 0.89677）。

## 能吸收什么、不能吸收什么

**适合抽成 WASM（纯数值、O(n²) 或 O(n·L) 热点）：**

- `seq_identity.py` / `sdt_exact.py` 的成对 identity 矩阵（SDT 热图数据）
- `seq_stats.py` 的组成 / GC3 / 密码子计数；`utils/dnasp.py` 的 RSCU/ENC/Ka-Ks
- `popgen_analysis.py` 的 π/θ/Tajima/Fu's Fs/Hd/mismatch（已对齐）
- `phylodyn_alignqc.py` 的比对级多样性统计
- 可继续加：Fu & Li D/F、AMOVA/Fst（分组）、SFS、Rogers-Harpending raggedness

**不适合 WASM 化（保持原生或 Pyodide）：**

- `treetime_ml.py` / `treetime_rtt.py`：依赖 `phylo-treetime`（纯 Python，但 numpy/scipy 迭代优化）；
  浏览器端用 Pyodide 复用现成代码比 Rust 重写便宜
- `bsp.py` / `mjrm.py` / `phylogeo.py`：BEAST 日志、XML 生成、R/subprocess、地理动画，I/O 与编排为主
- `compare_suite.py`：本质是 MAFFT → trimAl → IQ-TREE/FastTree → SDT 的调度器，外部二进制不在 WASM 里
- `phylodyn_trees.py` 的树解析/遍历：CPU 很轻，WASM 收益小

**结论：WASM 适合“吸收内核”，不适合“整体搬迁平台”。** 用 wasmtime-py 把内核挂成
Python 侧插件（沙箱、跨平台、单二进制），TreeTime/BEAST/IQ-TREE/RDP5 继续原生跑。

## 相关：浏览器 `/tools/analyze/`（已下线）

- 页面已于 2026-12-03 下线，旧 URL 301 → `/tools/evolution/`；资产归档于 `_archive/tools_analyze_20261203/`
- 比对：MUSCLE 5.2 WASM（`muscle.js` + `muscle.wasm`）
- 建树：FastTree 2.1.11 WASM（`fasttree/`，wasm-bindgen web glue）
- 定年预览：RTT 根扫描 + “Download RTT-dated tree”（枝长=年）
- 完整 TreeTime：`tools/treetime_runner.py`（phylo-treetime，服务器/本机）
- 第三方许可见 `_archive/tools_analyze_20261203/NOTICE.md`（MUSCLE GPL-3.0、FastTree GPL-2.0-or-later）

## 许可

本目录代码为项目自研，随仓库 `LICENSE`。运行时依赖：wasmtime-py（Apache-2.0）、
pwasm（Apache-2.0）。
