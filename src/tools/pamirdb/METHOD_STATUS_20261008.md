# PAmiRDB 分析方法核查报告

**日期**：2026-10-08
**对象**：线上 `http://39.106.101.94/pamirdb/` ↔ 本地 `src/tools/pamirdb/` ↔ `D:\桌面\植物病毒分析平台`
**本次未改动任何源文件**（只读核查：curl + ssh 读文件 + md5 对拍）

> **2026-11-17 更新**：链方向与能量方向已修复，并在 246 全量重跑 v7；当前预测为 **218,466** 条，旧 11,006 条数字为修复前状态。详见 `README.md` 与 `src/tools/mirna_targets/CMV_ESIRNA_GKAF136.md`。

---

## 0. 一句话结论

| 问题 | 结论 |
|---|---|
| 上次指出的「分析方法不对」 | = **用自写的 Python 近似脚本冒充 miRanda / psRNATarget / RNAhybrid 出预测结果**，并把这些自研层直接标成那三款标准工具的名字 |
| 线上 pamirdb 改了吗 | ❌ **没改**。而且**交互预测接口当前是坏的**（版本错配，见 §3） |
| 本地 `src/tools/pamirdb` 改了吗 | ⚠️ **只改了「说法」，没改「方法」**，且**从未部署** |
| 平台怎么做的 | ✅ **平台才是真正把方法补上的地方**：自研引擎降级为「快速层」，另加**官方二进制交叉验证层**（miRanda v3.3a / RNAhybrid / PITA） |

> 说明：历史会话检索工具在可检索窗口内返回 0 条命中，**未能取回上次对话原文**。
> 但仓库内留有明确书面记录（`src/tools/pamirdb/README.md` 的「方法与诚实性说明（2026-10-03 修订）」、
> `scripts/consensus.py` 顶部的 `HONESTY NOTE`、平台 `bin_engines.py` 的「用户 2026-09-19 指定改用官方二进制出结果」），
> 下面所有结论均以这些**落盘证据 + 本次实测**为准。

---

## 1. 上次说的问题是什么（方法学层面）

`src/tools/pamirdb/scripts/` 下曾有一套**用 Python 手写复刻**的标准工具：

```
psrnatarget.py  psrobot.py  rnahybrid.py  rna22.py  tapir.py  alignment.py
```

它们被当成 miRanda / psRNATarget / RNAhybrid / RNA22 / TAPIR / psRobot **本体**使用：
数据库字段叫 `miranda_score` / `psrna_score` / `rnahybrid_mfe`，前端标签直接写
`miRanda Score` / `psRNATarget` / `RNAhybrid`，并对外宣称是「多工具共识」。

**为什么这站不住**（不是我保守，是口径问题）：

1. **不是官方工具**。miRanda v3.3a 的 `-sc/-en` 打分、RNAhybrid 的热力学 MFE、PITA 的 `dGopen`
   都有既定算法与参数；手写近似给不出可比的绝对数值。
2. **却顶着它们的名字**。结果无法与文献/其它数据库对拍，别人按「miRanda score ≥ 某阈值」筛选会得到错的东西。
3. **「共识」是自造的**。所谓多引擎共识，其实全部来自同一套自研 DP 比对 + 启发式复核，
   引擎之间**不独立**，共识等级（LOW→VERY HIGH）失去统计意义。

---

## 2. 三层现状对照

### 2.1 线上 `http://39.106.101.94/pamirdb/` —— ❌ 没改

线上服务目录是 **`/opt/pamirdb`**（不是镜像目录 `/opt/plant_virus_db/plant_virus_db_pipeline/src/tools/pamirdb`）。
服务最后一次重启：**Sep 19 05:51**，此后未再部署。

- 首页仍是 `index_new.html`（**Sep 13** 版，102,314 B）→ 仍展示 `miRanda Score` / `psRNATarget` / `RNAhybrid`
  标签与 `num_algorithms||3`；**「自研 / 启发式 / 非外部工具」等诚实化文案出现 0 次**。
- 引擎仍是 7 月版自写近似脚本（`scripts/consensus.py` **Jul 13**，12,470 B），
  `HONESTY NOTE` / `custom SW-DP` 出现 **0 次**。
- 库内 **11,006** 条预测（3,833 miRNA × 2,442 病毒）仍是修复前的旧口径产物
  —— README 自己写明：含前体命中、>10 gap 命中、旧 `miRanda+psRNATarget+RNAhybrid` 字样。

### 2.2 本地 `src/tools/pamirdb/` —— ⚠️ 只改说法，未部署

2026-10-03 做了一轮**诚实化修订**，但**只动描述、不动引擎**：

| 文件 | 改动 |
|---|---|
| `README.md` | 新增「方法与诚实性说明（2026-10-03 修订）」整节 |
| `scripts/consensus.py` | 顶部加 `HONESTY NOTE`：明说「does NOT call miRanda, psRNATarget or RNAhybrid」，是单一自研引擎 |
| `backend/index.html` | 新增 `honestAlgos()`，把历史字段名重标注为 `custom SW-DP` / `local heuristic recheck` / `local MFE heuristic` |
| `backend/index_new.html` | 前端文案改为「自研比对 + 启发式复核（非外部工具）」 |

**关键：这套修改一个字节都没上线。** 逐文件 md5 全不相同（见 §5）。

也就是说：**「诚实」了，但「方法」没换** —— 引擎依旧是 `alignment.py` 的单条 Smith-Waterman 式 DP。

### 2.3 `D:\桌面\植物病毒分析平台` —— ✅ 方法真补上了

平台的 `Virus_Platform_Core/mirna_target/`（2026-09-18 从 pamirdb 原样移植 7 个文件）之后**做了 pamirdb 没做的事**：

1. **引入官方二进制**（`mirna_target/bin_engines.py`，2026-09-19）：
   - miRanda **v3.3a**（`-sc 100 -en -15`）、RNAhybrid（`-s 3utr_human`）、PITA Perl 管线
   - 随包 vendored 于 `3rd/tools/srna-target/`（`miranda.exe` / `RNAhybrid.exe` / PITA 全套 exe **实测存在**）
   - 序列 U/T 字母表归一、PITA 空格路径规避等工程细节都处理了
2. **接进产品**（`web/tool_jobs.py::_tool_job_mirna`，注册为工具箱 `mirna` 工具）：
   - 先跑自研共识层（快 3 引擎 / 完整 6 引擎）
   - **再跑官方二进制批量重扫做交叉验证层**，命中按 `(miRNA, 目标)` 合并进结果（`*_bin_*` 字段）
   - 产出 `mirna_targets_merged.csv`（含「官方二进制交叉验证列」）+ HTML 报告
   - 二进制缺失时整层优雅跳过，不影响共识结果
3. 有回归测试：`tests/test_mirna_alignment.py`

平台的定位很清楚：**自研引擎保留（快、离线、无依赖），但绝不再冒充标准工具**；
标准工具以官方二进制为准，作为独立交叉验证列并列展示。这是可辩护的口径。

---

## 3. ⚠️ 线上新发现的 P0 缺陷：`/api/predict` 当前报错（实测）

线上 `backend/server.py`（**Sep 19** 版）第 825–827 行调用：

```python
algorithms = body.get('algorithms', ['miranda', 'psrna', 'rnahybrid'])
run_consensus_prediction(..., fast_mode=fast, algorithms=algorithms)
```

而线上 `scripts/consensus.py`（**Jul 13** 版）的签名是：

```python
def run_consensus_prediction(mirna_id, mirna_seq, target_id, target_name,
                             target_family, target_seq, fast_mode=True):
```

**没有 `algorithms` 参数** → 版本错配。实测：

```
POST http://39.106.101.94/pamirdb/api/predict
{"error": "run_consensus_prediction() got an unexpected keyword argument 'algorithms'"}
```

即**线上交互式预测功能是坏的**（`/api/stats` 正常，说明服务本身活着，只有 predict 这条路径死）。
本地 `src/tools/pamirdb/scripts/consensus.py` 已经有 `algorithms=None` 参数，**部署后即可修复**。

---

## 4. 证据清单

### 4.1 本地 ↔ 线上 逐文件指纹（全部不同）

| 文件 | 本地 `src/tools/pamirdb` | 线上 `/opt/pamirdb` | 一致？ |
|---|---|---|---|
| `backend/index.html` | `4f825bac…` (10,153 B, Oct 3) | `461d2231…` (9,674 B, Jul 17) | ❌ |
| `backend/index_new.html` | `573a5d54…` (105,923 B, Oct 3) | `41e7de07…` (102,314 B, Sep 13) | ❌ |
| `backend/server.py` | `9e828d9e…` (Oct 3) | `4061a9e8…` (Sep 19) | ❌ |
| `scripts/consensus.py` | `bae64b4e…` (Oct 3, 含 HONESTY NOTE) | `1574771f…` (Jul 13, 无) | ❌ |
| `scripts/alignment.py` | `3bfba0b5…` (Oct 3) | `57d0ad7f…` (Jul 12) | ❌ |

### 4.2 线上首页实测

- `GET /pamirdb/` → HTTP 200，102,314 B，`<title>PAmiRDB — Plant Antiviral miRNA Prediction Workbench</title>`
- 含 `miRanda Score` / `psRNATarget` / `RNAhybrid` 标签；`自研|启发式|honestAlgos|custom SW-DP` 命中 **0**

### 4.3 线上 API 实测

- `GET /pamirdb/api/stats` → `total_predictions: 11006, total_mirnas: 3833, total_viruses: 2442`
- `POST /pamirdb/api/predict` → **报错**（见 §3）

### 4.4 平台侧

- `3rd/tools/srna-target/{miranda/miranda.exe, rnahybrid/RNAhybrid.exe, pita/RNAddG4.exe, pita/RNAduplex.exe}` 实测存在
- `web/tools_api.py:136` 注册 `'mirna'` 工具 → `_tool_job_mirna`
- `web/tool_jobs.py:2704-2840` 自研共识层 + 官方二进制交叉验证层

---

## 5. 建议（**方向请老师定，我不自行决定**）

| 选项 | 内容 | 代价 / 影响 |
|---|---|---|
| **A. 最小修复（推荐先做）** | 只把本地 `src/tools/pamirdb` 的 `backend/` + `scripts/` 部署上线，修掉 §3 的 predict 报错 + 诚实化文案 | 低风险；但引擎仍是自研，**旧 11,006 条数据口径不变** |
| **B. 对齐平台口径** | 照平台的 `bin_engines.py` 思路，给 pamirdb 也加官方二进制交叉验证层（或直接把 pamirdb 的线上入口改成引导到平台工具） | 中；需要决定 pamirdb 是「独立站」还是「平台的一个镜像」 |
| **C. 重跑数据** | 跑 `run_v7.sh` 用新口径重生成预测（剔除前体命中、>10 gap、改标签），替换线上 11,006 条 | 高；会改变线上展示的全部数字，需老师确认是否可接受数据变动 |

另有 2 个**必须先确认的口径问题**：

1. pamirdb 与平台的 `mirna_target` 是**同一套引擎的两份拷贝**，已开始分叉（平台 20,571 B vs pamirdb 16,641 B 的 consensus.py）。
   **要不要收敛为单一上游？** 否则以后两边共识等级会不可比。
2. 线上 `/opt/pamirdb/scripts/` 下有个畸形目录 `D:\桌面\C-host_classify\...\src/tools/pamirdb\scripts\`
   （Windows 路径被 scp 到 Linux 时未转义而创建），内含 `miranda_binary.py` / `pita.py` / `deep_target.py` 等。
   **要不要清理？** 它不在 import 路径上，但会污染目录。

---

_报告生成：2026-10-08 · 本次为只读核查，未修改任何源文件_
