# src/tools/docking — 抗病毒化合物 × 病毒蛋白分子对接模块

用 [Anyone Can Dock (ACD)](https://github.com/nyelidl/anyone-docking)(MIT 许可)把
src/tools/chemistry 的抗病毒化合物与 src/tools/uniprot_structures 的病毒蛋白结构对接,
产出化合物-蛋白结合评分排名,作为"化合物 ↔ 病毒蛋白"关联证据。

## 快速用法

```bash
cd src/tools/docking

# 1. 生成配体集(从 src/tools/chemistry 化合物库, MW<=650 可对接子集)
venv/Scripts/python.exe -I build_ligand_set.py

# 2. 批量对接(可一次传多个受体结构)
venv/Scripts/python.exe run_batch.py \
  --receptors ../src/tools/uniprot_structures/structures_pdb/7XCD.cif \
  --limit 0 --cpu 8
```

输出:
- `results/docking_results_<date>.tsv` — 全部化合物×受体的 Vina 亲和力排名(kcal/mol,越负越好)
- `results/batch_scores_<receptor>.csv` — 每受体排名明细
- `D:/acdrun/batch_<id>/` — 各受体完整对接产物(poses SDF/PDBQT、日志)
- `D:/acdrun/rec_<id>/rec.pdb` — 清洗后受体

## 环境组成(Windows 原生)

| 组件 | 来源 | 说明 |
| --- | --- | |
| anyonecandock 1.4.2 | PyPI | 对接工作流(受体/配体准备、Vina、评分) |
| venv | Python 3.12.10 | 独立虚拟环境 |
| vina.exe 1.2.7 | forlilab/AutoDock-Vina releases `vina_1.2.7_win.exe` | 手动放入 `venv/Scripts/`(ACD 优先从 PATH 找 `vina`) |
| obabel 3.1.1 | PyPI `openbabel-wheel` | 受体/配体准备的 Open Babel 后备路径 |
| gemmi / numpy / rdkit / prody | 随 anyonecandock 安装 | 结构转换、构象生成等 |

## Windows 原生部署的坑(均已解决,记录备查)

1. **Open Babel 缺失** → `pip install openbabel-wheel`(免安装,自带 obabel.exe);
2. **编码崩**:`PYTHONUTF8=1` 全局 UTF-8 模式下,ACD 的 `subprocess.run(text=True)`
   用 UTF-8 解码 obabel 的 GBK 输出会炸 → 已给 venv 内
   `anyonecandock/core.py:run_cmd` 与 `engines.py` 打 `errors="replace"` 补丁;
   **重装 venv 后必须重打补丁**;
3. **BABEL_DATADIR**:openbabel-wheel 的数据文件在
   `venv/Lib/site-packages/openbabel/bin/data`,必须设 `BABEL_DATADIR`(run_batch.py 已注入);
4. **Vina 下载 404**:ACD 1.4.2 内置下载 URL 引用不存在的资产名
   `vina_1.2.7_windows_x86_64.exe`(实际资产名为 `vina_1.2.7_win.exe`),
   手动下载 `vina_1.2.7_win.exe` 改名 `vina.exe` 放进 `venv/Scripts/` 即可;
5. **RDKit 不支持中文路径**:对接工作区放 `D:/acdrun`(纯 ASCII),结果再拷回仓库;
6. **非标准残基**(如 7XCD 链首 MSE 硒代甲硫氨酸):Open Babel Gasteiger 电荷无 Se 参数,
   会把整条链转成空 PDBQT → `prep_receptor.py` 只保留标准 20 氨基酸;
7. **ACD CLI `--blind` 只算盒子不套用**:需把打印的 CENTER/SIZE 手动传给
   `--center manual --cx.. --cz.. --bx.. --bz..`(run_batch.py 自动完成)。

## 科学注意

- Vina 亲和力(kcal/mol)是打分函数估计值,**不等于实验结合力**;
- 盲对接盒覆盖全蛋白,老结构缺环区/侧链会引入误差,后续可按口袋对接精修;
- 不同引擎/制备协议的分数不可直接互比;
- 引用时引用 ACD(J. Cheminformatics 2026, DOI: 10.1186/s13321-026-01306-2)与
  AutoDock Vina 1.2.0(JCIM 2021, DOI: 10.1021/acs.jcim.1c00203)。

## 后续扩展

- 全库跑法:346 化合物 × 40 个 PDB 结构 ≈ 数天 CPU 时间,建议分批/夜间跑,
  或上 Colab 笔记本用 Vina-GPU 2.1(Vina-GPU 未随标准 CLI 发布);
- 无实验结构的蛋白可用 AlphaFold 模型(`structures_alphafold/`,原子完整,
  无口袋信息则盲对接即可);预测模型对接需谨慎解读;
- 排名靠前的化合物-蛋白对可进一步做口袋对接、MD 或文献验证。

## 出版级图形管线(2026-11-16 增)

| 脚本 | 作用 |
| --- | --- |
| `pubfigure_pymol.py` | PyMOL 3.2 渲染:全景(黑框口袋)+ 口袋放大(径向外推标签、极性虚线) |
| `ds2d.py` | DS 风格 2D 相互作用图:配体 2D 居中 + 残基气泡(H-bond/疏水/π/离子分色) |
| `compose_pubfigure.py` | 拼版:style1 全景+虚线引出+放大;style2 多面板+BE 字幕 |
| `receptor_lookup.py` | PDB ID → Uniprot 蛋白全名(字幕自动标注) |
| `make_viewer.py` + `viewer_template.html` | 3Dmol.js 交互查看器(10 pose 切换) |

依赖: `pymol-open-source`(PyPI, cp312 wheel)、`svglib reportlab rlPyCairo pycairo`、`matplotlib`。

## AI 对话绘图网站(webapp/)

```bash
cd src/tools/docking/webapp
cp config.example.json config.json   # 填入 api_key(OpenAI 兼容端点, 默认智谱 GLM)
../venv/Scripts/python.exe -m uvicorn server:app --host 127.0.0.1 --port 8600
# 浏览器打开 http://127.0.0.1:8600
```

- 自然语言要图 → LLM 工具调用 → 本地管线执行 → 图片内嵌返回
- 6 个工具:list_available_data / get_top_scores / draw_affinity_ranking /
  draw_2d_diagram(DS 风格)/ render_3d_figure(PyMOL)/ compose_publication_figure(出版组合)
- 工具在子进程执行(tools_runner.py),PyMOL/RDKit 崩溃不影响服务
- 已验证:工具执行、静态图片服务、UI 对话链路(无 key 时给出配置提示)

## 任务队列与隔离(2026-11-16 增)

所有分析工具(绘图 + 批量对接)统一经 `webapp/jobqueue.py` 全局队列执行:

- **子进程隔离**: 每个任务独立 venv 子进程 + 低于正常优先级(`BELOW_NORMAL_PRIORITY_CLASS`),
  PyMOL/RDKit 崩溃不影响服务, 不抢占系统资源;
- **限并发**: `config.json → queue.max_workers`(默认 1), 多人请求 FIFO 排队,
  服务器不会被并发任务压垮;
- **超时**: 每任务独立超时(绘图默认 900s, 对接可传 timeout 至 7200s), 超时自动 fail;
- **取消**: 排队中任务可取消(`POST /api/jobs/{id}/cancel` 或网页队列面板点"取消");
- **监控**: `GET /api/jobs` 全量快照, `GET /api/job/{id}` 单任务详情(含队列位置),
  网页底部任务面板 4s 轮询;
- **程序化直投**: `POST /api/run {"tool", "args", "user", "timeout"}` 绕过 LLM 直接入队,
  立即返回 job_id, 适合脚本批量投任务;
- 新增工具 `run_docking_batch`(LLM 也可调用): 把批量对接作为长任务入队,
  `{"pdb_id": "7XCD", "limit": 10, "cpu": 8}`。

配置示例(config.json):
```json
{
  "api_key": "...", "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4.6",
  "queue": {"max_workers": 1, "tool_timeout": 900, "chat_wait": 1700}
}
```
实测: 3 并发提交 → 位置 1/2/3, 顺序执行, 图正常返回; 排队任务取消生效。

## 在线对接服务（生产：39.106.101.94）

- 页面：`/docking/run/`（上传 PDB/mmCIF + SDF/MOL/MOL2/SMILES，单文件 ≤20 MB，批量 ≤10）
- 后端：`/opt/docking/app.py`（FastAPI，systemd `docking-api`，127.0.0.1:8700）
- 反代：nginx `location /docking-api/`（`client_max_body_size 25m`，读超时 900s）
- 依赖：conda env `dock`（Python 3.11 + RDKit + Open Babel + gemmi + matplotlib）+ Vina 1.2.7 CLI
- 格式归一化：mmCIF 走 gemmi（只保留 20 种标准氨基酸，剔除 MSE/水/配体）、MOL/MOL2/SMILES 走 obabel；
  2D 配体自动 `--gen3d`
- 后处理：`/api/job/{id}/diagram2d`（2D 相互作用图 PNG）、`/api/job/{id}/complex.pdb`（受体+Top pose 复合物）
- 任务结果持久化（`result.json` / `steps.json`），服务重启后仍可查询与下载

## 数据库选择器（2026-11-19 增）

在线对接页支持不传文件、直接从库中选：
- **受体目录** `GET /api/catalog/receptors`：扫描 src/tools/uniprot_structures 三个目录
  生成 3,717 条可选结构——实验 PDB 77 / AlphaFold 203 / 同源模型（按 protein_id 匹配病毒名）；
  支持 `?q=` 搜索 accession/病毒名/PDB ID，`?source=` 过滤来源。
- **配体目录** `GET /api/catalog/ligands`：来自 data/site/compound_chem.json 的 385 个
  可对接化合物（名称/CID/SMILES/分子式/MW），`?q=` 搜索。
- **结构文件** `GET /api/receptor_file?src=&id=`：白名单校验后返回 cif/pdb。
- 前端：表单上方「或直接从数据库选择」两个按钮 → 弹层搜索选择；受体单选下载即填入，
  化合物可多次「加入」累积为批量（≤10），SMILES 由前端生成 .smi 交给后端 3D 化。

## 手动输入配体 + 序列同源建模（2026-11-26 增）

在线对接页两侧输入框改为标签页：

- **配体侧「手动输入（SMILES / 绘制）」**：
  - SMILES 文本框每行一个（≤10 个），「校验 / 预览」逐条调 `POST /api/depict`
    （obabel gen2d SVG + formula/MW）；「使用这些分子作为配体」把每行生成为 .smi 文件，
    单个走 `/api/dock`、多个走 `/api/dock_batch`；
  - 「分子编辑器绘制」弹层内嵌 JSME（`src/web/site/lib/jsme/`，来自官方
    jsme-editor.github.io dist，2.6 MB 自托管），「使用此结构」把 `applet.smiles()`
    回填文本框。
- **受体侧「序列同源建模」**：粘贴氨基酸序列（FASTA/纯文本，30–3000 aa）→
  `POST /api/homology` 排队（复用 dock 任务队列，kind=homology）→ RCSB MMseqs2
  序列搜索模板（≥30% 一致性，无命中放宽 20%）→ 下载模板 cif（≤80 MB 上限，失败换下一个候选）
  → `homology_model.py`（modeller conda 环境）gemmi 提取命中 entity 的单链 + MODELLER
  align2d/automodel → model.pdb + DOPE；完成后前端自动拉取 model.pdb 设为受体，直接对接。
- 新端点：`POST /api/homology`（body {name, sequence}）、`POST /api/depict`
  （body {smiles}→svg/formula/mw）、`GET /api/job/{id}` 增 kind/homology 字段、
  任务文件白名单增 model.pdb / template.pdb / seq.ali / homology.log。
- 示例站点页（/docking/ 主页）示例结果 / 示例图表 / 3D 查看器 / AI 对话四个面板改为
  `<details>` 默认折叠，工作流与方法与局限保持展开。
