# 病害层链接准确性审计（2026-11-03）

对象：`data/site/disease_index.json`（469 名 / 10,830 链接；confident 401 / needs_review 68）。
抽样：`seed=20261103`，150 条链接 + 40 个病害名实体；脚本 `audit_disease_links.py`，产物 `data/site/disease_audit.json`。
`data/site/disease_index_scoped.json` 在本仓库**不存在**，未做 scoped 交叉核对；动物病毒用 `data/site/nonplant_species.tsv` 辅助，样本中 0 例。

## 1. 方法

- **分层**：按 `source` 分层。比例分配，但 ≥5 条的层保底 5 条，<5 条的层全取，余数归最大层（literature_pvtext）。

| 层 | 总体 | 抽样 | 比例 |
|---|---:|---:|---:|
| literature_pvtext | 10,773 | 138 | 1.28% |
| DPV | 47 | 5 | 10.6% |
| EPPO_gallery | 8 | 5 | 62.5% |
| literature (antivirals) | 2 | 2 | 100% |
| EPPO | 0 链接（仅 6 名） | 0 | — |

- **判定**（逐条阅读 snippet；`reason` 见 JSON）：
  - `supported`：snippet（或来源页语境）同时含病名与该病毒，语义为“该病毒引起/关联该病”；
  - `weak`：同句/同摘要共现但无因果，或病名仅作为同名病毒名前缀出现；
  - `wrong`：病名非真病名、所挂病毒与该病无病原关系、或阴性/“不同于”表述；
  - `no_snippet`：无出处句（本次 0 条）。
- **DPV / EPPO_gallery 的 document 链接**按“病毒专页 / 图注”语境判定：`ref` 即该病毒的 DPV 页，caption 即该病症状图；snippet 本身常不含病毒名。若严格要求 snippet 同时出现病毒名，这 10 条降为 weak，总体严格精度降至 7/150=4.7%，结论不变。
- 未联网；所有判定仅基于索引内 `snippet` / `first_seen` 与来源元数据，未核 DOI 原文。

## 2. 结果

| 指标 | 数值 |
|---|---:|
| 抽样链接 | 150 |
| supported / weak / wrong / no_snippet | **17 / 69 / 64 / 0** |
| 严格精度 supported/total（95% CI） | **11.3%**（7.2–17.4%） |
| 宽松精度 (supported+weak)/total | **57.3%** |
| 名称抽样 / 有效 / 无效 | 40 / **38 (95%)** / 2 |

按来源（严格精度，Wilson 95% CI）：

| source | 总体 | n | S/W/Wr | 精度 | CI |
|---|---:|---:|---|---:|---|
| literature_pvtext | 10,773 | 138 | 5 / 69 / 64 | **3.6%** | 1.6–8.2% |
| DPV | 47 | 5 | 5 / 0 / 0 | 100% | 56.6–100% |
| EPPO_gallery | 8 | 5 | 5 / 0 / 0 | 100% | 56.6–100% |
| literature | 2 | 2 | 2 / 0 / 0 | 100% | 34.2–100% |

设计加权外推：全库仅约 **447 / 10,830（4.1%）** 链接满足 supported；含 weak 的宽松口径约 **5,834（53.9%）**。
`weak` 不等于错配：多数 weak 是“同名病毒但句中没有病害语义”（如 CaMV 启动子用法），其病原关系可能成立；`wrong` 才是病毒与病害对不上。因此 11.3% 是**证据强度精度**，57.3% 更接近**病原关系正确率**；两者都低于 85%。
这不是抽样噪声：全库 **5,849/10,830（54.0%）** 的病名是病毒名的子串；**6,921/10,830（63.9%）** 的 snippet 在去掉病毒名后不再出现病名。

## 3. 错误模式 Top 5（合计 121/133 = 91%）

**P1 病名在病毒名内被匹配，却挂到同句另一病毒（44 条，全部 wrong）**
多病毒检测/抗血清/列名句中，抽取器先在 `X virus` 里命中病名 `X`，再把病名配给句中另一个病毒。
- `PVDB-D00138` Cowpea mosaic → Bean common mosaic virus：五种病毒检出列表；病名来自 Cowpea mosaic virus，却挂 BCMV。
- `PVDB-D00321` Rice stripe → Rice black streaked dwarf virus：“rice stripe virus (RSV), and rice black-streaked dwarf virus (RBSDV)”。
- `PVDB-D00145` Cucumber mosaic → Carnation mottle virus：ELISA 抗血清列名；CMV 与 CarMV 无病原关系。

**P2 病名仅作为同名病毒名前缀，无独立病害语义（50 条，全部 weak）**
- `PVDB-D00096` Cauliflower mosaic → CaMV：“under the control of the cauliflower mosaic virus 19S promoter”。
- `PVDB-D00313` Red clover necrotic mosaic → RCNMV：“plant virus nanoparticles synthesized from RCNMV”。
- `PVDB-D00418` Tomato spotted wilt → TSWV：蓟马传播 TSWV 分离物，全句无“病”。

**P3 所挂病毒与病害无已知病原关系（12 条，全部 wrong）**
- `PVDB-D00014` Apple chlorotic leaf spot → apple hammerhead viroid（AHSVd 不是该病病原）。
- `PVDB-D00185` Indian cassava mosaic → African cassava mosaic virus（ICMD 病原是 ICMV）。
- `PVDB-D00408` Tomato infectious chlorosis → Tomato chlorosis virus（TICV 才是该病病原）。

**P4 阴性检测或仅分类比较（8 条：3 wrong + 5 weak）**
- `PVDB-D00145` Cucumber mosaic → PRSV：“negative for Cucumber mosaic virus … Papaya ringspot virus type W”。
- `PVDB-D00124` Clover yellow mosaic → ClVMV：“TRMV is closely related to but distinct from Clover yellow mosaic virus”。
- `PVDB-D00300` Potato leafroll → PLRV：仅比较 TV2 与 PLRV 的序列同源性。

**P5 同句共现但无因果（7 条，全部 weak）**
- `PVDB-D00003` African cassava mosaic → ACMV：田间样品列出 ACMV/EACMV/EACMKV 检出。
- `PVDB-D00030` Barley yellow dwarf → BYDV：virome 分析“发现一个 luteovirus (BYDV PAV variant IIIa)”。
- `PVDB-D00159` East African cassava mosaic → EACMV：仅列田间检出。

名称层 2 个无效：`PVDB-D00125` “Clump”（裸症状词/截断，真名应为 Peanut clump）、`PVDB-D00248` “Papaya leaf curl-a”（冠词残片）。

## 4. 规则修正建议（可直接落到 build_diseases.py）

1. **同义自证门控**：若 `norm(name) in norm(virus)`，仅当 snippet 在病毒名之外再次出现病名，且 30 字符内出现因果词才收；因果词正则
   `(?i)\b(caused by|associated with|infected (?:by|with)|induced by|incited by|responsible for|causal agent)\b`。
2. **多病毒句禁止交叉配对**：一句中出现 ≥2 个已知病毒名时，只允许“病名同名病毒”自身建链；其他病毒一律不挂（可消掉 P1 的 44/64 wrong）。
3. **病名独立出现**：`match=sentence` 要求病名在 snippet 中至少一次**不被病毒名包含**；否则降为 `candidate`。
4. **document 降权**：170 条 document 链接（DPV 47 + EPPO_gallery 8 + literature_pvtext 115）不计入 precision 分子；文献 document 只作候选。
5. **黑名单/合并**：`^(clump|leaf roll|leaf pucker|frog ?skin|papaya leaf curl a)$` 加入 single_generic；`Fiji`、`Augusta`、`Cotton blue` 单独人工复核（Cotton blue 是真实病名，不应误删）；`Frog Skin`/`Frogskin`、`Papaya ring spot`/`Papaya ringspot`、`Pea seed-borne`/`Pea seedborne` 合并；`Papaya leaf curl-a` 截断冠词。
6. **来源权重**：DPV/EPPO_gallery/literature 权重 1.0，`literature_pvtext` 仅作 `literature candidate`；发布页默认只显示 supported + DPV/EPPO document。
7. **snippet 取整句**：当前固定 200 字符截断常切掉因果动词；改为按句边界取整句（≤300 字符），病名与病毒分处两句时给两句。

## 5. 系统性错误与剔除情景

`literature_pvtext` 是系统性不合格层：严格精度 3.6%（5/138），64 条 wrong 全部来自该层；DPV/EPPO_gallery/literature 12/12 supported。
若整体剔除该来源：仅剩 **57 链接 / 42 名 / 46 病毒**（占现有链接 0.5%），无法支撑 469 名，**不可行**。
可行路径是修正而非剔除：仅保留 supported ≈ 447 链接；保留 supported+weak ≈ 5,834 链接。P1 修正后 wrong 可从 64 降到约 20（剩余为异病毒/近名混淆，需人工）。

## 6. 发布结论

**需修正后再发布。** 严格精度 11.3%（CI 7.2–17.4%）远低于 85%；即使按宽松口径（supported+weak）也只有 57.3%，仍低于 85%。当前 469 名中名称层可用（95% 有效），但 10,830 条链接的绝大多数只是“病名藏在病毒名里”的同句共现，不能作为“病毒—病害”关系对外发布。
建议发布门槛：完成 §4 的 1–3 项后重新抽 150 条，严格精度 ≥85% 且 wrong ≤5% 才发布；在此之前只发布 DPV/EPPO_gallery/literature 的 57 条人工核验链接（附名称列表），文献层标为 candidate。

## 7. 复现

```bash
C:/Python312/python.exe -I src/knowledge/disease_entities/audit_disease_links.py            # 写 data/site/disease_audit.json
C:/Python312/python.exe -I src/knowledge/disease_entities/audit_disease_links.py --report   # 只打印
C:/Python312/python.exe -m py_compile src/knowledge/disease_entities/audit_disease_links.py
```
同 seed 同样本（脚本对层内池按稳定键排序）；`generated` 时间戳除外，其余字段逐字节一致。
