# src/knowledge/virus_profiles — 病毒全档（五模块）

把原先分散在 Diseases / Photos / Quarantine / Control / Relations / Primers / DPV / EPPO
各模块里的记录，按**病毒实体**归并，再拆成五个独立页面：

```
src/web/site/viruspage/
  index.html                    Overview · 总览
  sequence.html                 Sequence · 序列
  dossier.html                  Dossier · 档案
  regulation.html               Regulation · 监管
  control.html                  Control · 防治
  app.css / app.js              五页共用前端
src/web/site/virus/                     兼容入口：/virus/<name> → /viruspage/?q=<name>
data/site/virus_pages/          主 bundle
data/site/virus_omics/          genome + sequences（含 CDS/PEP、参考 FASTA、trends）
data/site/virus_variation/      预计算变异位点
data/site/virus_rna/            RNA 二级结构 / BPfold 末端窗口
data/site/virus_control/        化合物 / 诱导剂 / 抗性 / RNAi / 引物 / LAMP
```

页面入口：

- `/viruspage/`、`/viruspage/?v=<slug>` — Overview
- `/viruspage/sequence.html?v=<slug>` — 参考序列 / 结构 / 趋势 / 变异
- `/viruspage/dossier.html?v=<slug>` — 病害 / 传播 / 媒介 / 宿主 / 症状 / 照片
- `/viruspage/regulation.html?v=<slug>` — 各国规定 / 检疫事件
- `/viruspage/control.html?v=<slug>` — 防治 / 抗性基因化合物 / 引物
- `/viruspage/?q=CTV`、`?q=番茄黄化曲叶病毒` — 任意入口支持检索
- `/virus/<name>` — 兼容旧链接，跳转到 `?q=`

## 页面包含的分区

| 分区 | 主要字段 | 本库来源 |
|---|---|---|
| Basic Information 基本信息 | 学名、通用名、中文名、缩写、异名、科属、基因组、长度、EPPO/NCBI/DPV 编号、RefSeq、国家数 | `virus_directory.json`、`coverage_matrix.json`、`virus_entity_lookup.json` |
| AI Summary 智能综述 | 优先读预生成静态缓存；未命中时调 Explorer 的 `/explorer/api/virus-summary`（DB facts + knowledge RAG）并写回缓存 | `data/site/virus_ai_summaries/<slug>.<lang>.json`；生成依赖 `knowledge-rag`（默认 :5002） |
| Diseases 病害 | 病害名、Disease ID、证据等级、原文句、DOI/PMID、PVDCDB 症状类、PlantPAD 模块 | `disease_index_curated_v5.json` |
| Host Plants 宿主 | 宿主、科、目、作物类别、记录数、来源（GenBank/curated） | `virus_host_full.json`、`host_tree.json` |
| Vectors & Transmission 媒介与传播 | 媒介、目/科、传播方式、持久性、关联宿主、DOI、三元组 | `src/tools/plant_insect/virus_vector_merged.json`、`relations_assertions.json` |
| Plant Parts & Symptoms 部位与症状 | 宿主 × 部位 × 双语症状 × 证据等级 × 来源 | `symptom_records.json`、`symptom_table.json`、`symptom_supplement.json` |
| Symptom Photos 图片 | EPPO / DPV / 专著 / 论文图版、宿主、部位、来源页 | `unified_gallery.json` |
| Country Regulations 各国规定 | 国家/辖区、主管机构、状态原文/分组、年份、条款、植物材料、QPests 来源；另列各国法规文件原文提及 | `virus_regulatory_status.json`、`country_virus_mentions.json` |
| Quarantine & Outbreak Reports 检疫事件 | 日期、国家、来源、类型、标题、摘要、明确匹配/文本提及 | `outbreak_context.json` |
| Control Measures 防控 | 12 类策略、证据等级、EPPO/DPV 原文句、措施记录 | `control_strategies.json`、`control_index_v2.json` |
| Detection Assays 检测 | PCR/qPCR/简并/叠瓦引物、LAMP、血清学、测序、EPPO 规程 | `control_strategies.json`、`primers/primer_reference.tsv`、`src/tools/virus_primer/designed_lamp/lamp_sets_display.tsv` |
| DPV Record | DPV 编号、作者、日期、全文分节 | `dpv_descriptions.json` |
| EPPO Record | EPPO code、分类位置、异名、datasheet 分节 | `eppo_datasheets.json` |
| Literature & Evidence | 本地文献索引计数、Europe PMC 计数、Top DOI/PMID | `litmin_entity_index.json`、`coverage_matrix.json` |

没有记录的分区不会渲染空表；页面底部会列出“本库暂无记录的分区”并给出对应模块入口。

`AI Summary` 优先读预生成缓存 `data/site/virus_ai_summaries/<slug>.<lang>.json`；
没有缓存时才调用 `/explorer/api/virus-summary`，由 Explorer 进程注入库内事实、调用本机
`knowledge-rag`（默认 `127.0.0.1:5002/query`）并原子写入缓存。缓存可由
`build_ai_summaries.py` 批量生成。RAG 不可用时只有 AI 区块显示错误，不影响其他分区。

## 构建

```bash
# 全量（约 10–20 秒，输出 ~73 MB）
python src/knowledge/virus_profiles/build_profiles.py

# 只构建几个样例，输出到临时目录（不碰 data/site）
python src/knowledge/virus_profiles/build_profiles.py \
  --only "Citrus tristeza virus,Tomato yellow leaf curl virus,Cucumber mosaic virus" \
  --out .tmp_virus_pages

# 跳过检疫事件的文本匹配（更快，只保留明确命名该病毒的事件）
python src/knowledge/virus_profiles/build_profiles.py --no-outbreak-text

# 只构建前 N 个实体
python src/knowledge/virus_profiles/build_profiles.py --limit 50 --out .tmp_virus_pages
```

构建脚本只读本地文件，不访问网络。它会在输出目录里清理旧的 `*.json`  bundle，但保留
`index.json`、`index_lite.json`、`landing.json`、`aliases.json`、`meta.json`，以及
`related/` 子目录。

### 近缘病毒（related/）

总览页的「近缘病毒」按同属/同科各取前 10 个（按记录丰富度排序），每个病毒一个文件：

```
data/site/virus_pages/related/<slug>.json   # ~2 KB：genus_peers / family_peers
```

页面只取自己那一个文件，不再为了这一段下载 1.2 MB 的 `index.json`。`build_profiles.py`
全量构建时会一并写出；只刷新这些文件时用：

```bash
python src/knowledge/virus_profiles/build_related.py
```

## Omics：genome / CDS / structures / sequences / trends

病毒主 bundle 只放摘要；组学与全量序列单独生成，页面打开时按需加载：

```
data/site/virus_omics/<slug>.genome.json      # GFF3/GB 注释、CDS、CDS/PEP 序列、structures、下载链接
data/site/virus_omics/<slug>.sequences.json   # 全部 GenBank 记录 + reference FASTA + 趋势
data/site/virus_omics/meta.json
```

```bash
python src/knowledge/virus_profiles/build_omics.py
python src/knowledge/virus_profiles/build_omics.py --only "Cucumovirus CMV,TYLCV"
python src/knowledge/virus_profiles/build_omics.py --no-genome
```

> 基因组圈图/线图（SVG，按节段拆分）由 **`src/tools/genome_maps`** 批量生成，
> 清单见 `data/site/genome_maps/index.json`（`segments[].svg`），不要在这里重复画。

数据源：

- `data/data/genome_annotations/<species>/*.gff3|*.gb`（服务器 4,726 个物种目录 / 41,367 个文件）
- `src/tools/rvpsd_structures/webapp/data/structures_index.json`（4,252 物种 / 53,240 模型）
- `data/site/Plant_Virus_Full.Info.tsv`（213,112 条 GenBank 记录）
- `data/site/Plant_Virus_Ref.fasta`（参考序列，按 accession 附加到 `sequences.json`）
- `data/data/genome_annotations/<species>/*_cds.fasta` / `*_protein.fasta`（CDS 核苷酸 / PEP 蛋白）

页面展示：每个 annotated accession 的 genome map、全部 CDS 表（坐标 + 产物 + Protein ID）、
CDS 核苷酸与 PEP 蛋白序列（点 View NT/PEP 在表下打开，可复制/下载 FASTA）、全部蛋白模型表、
全部 accession 记录（分页 + 过滤）、参考序列（可展开/下载）、年份/国家/宿主/片段/完整性汇总。
注释下载链接走 `/virus/files/<species>/<file>`。

## RNA 二级结构 / 防治模块数据

`build_modules.py` 生成两个独立层：

```
data/site/virus_rna/<slug>.json       # RNAfold dot-bracket、BPfold 末端窗口、VARNA/RNAplot SVG
data/site/virus_control/<slug>.json   # 化合物/诱导剂/抗性/RNAi/全部引物/LAMP
data/site/virus_modules_meta.json
```

```bash
python src/knowledge/virus_profiles/build_modules.py
python src/knowledge/virus_profiles/build_modules.py --only "Cucumovirus CMV,CTV" --out .tmp_modules
python src/knowledge/virus_profiles/build_modules.py --no-rna
python src/knowledge/virus_profiles/build_modules.py --no-control
```

- RNA：`rna_2d_structures.json`（≤1,500 nt 全长 dot-bracket）、`rna_structure_full.json`
  （全部 8,787 条记录的末端窗口 MFE/BPfold 统计）、`rna_2d_svg_index.json` /
  `rna_2d_rnaplot_index.json`（预渲染 SVG）。
- 防治：`compound_index.json` + `antivirals.json` + `pvdcdb_compounds.json`、
  `inducer_index.json`、`resistance_literature.json`、`sirna_virus_index.json`、
  `primers/primer_reference.tsv`（全量，不截断）、
  `src/tools/virus_primer/designed_lamp/lamp_sets_display.tsv`（全量，不截断）。

## 变异预计算

```bash
python src/knowledge/virus_profiles/build_variation.py --limit 200 --max-seqs 30
python src/knowledge/virus_profiles/build_variation.py --only "Cucumovirus CMV" --refresh
python src/knowledge/virus_profiles/build_variation.py --all
```

- 每个病毒取最多 `--max-seqs` 条同片段 complete 序列（默认 30）
- 以第一条为参考做全局比对，输出全部 variable sites（位置、ref、A/T/G/C 频率、变异率）
- 少于 2 条 complete 序列的病毒跳过，页面显示“未预计算/数据不足”
- 输出 `data/site/virus_variation/<slug>.json`，页面只读结果，不需要交互

## 预生成 AI Summary

`AI Summary` 不放在 bundle 里预生成（太大且需要运行时事实注入）。它走独立的静态缓存：

```
data/site/virus_ai_summaries/<slug>.<lang>.json
```

- `/viruspage/` 打开时**先读这个文件**；有就直接渲染，不调用模型。
- 没有时才调 `/explorer/api/virus-summary` 生成一次，API 原子写入缓存。
- 用户手动勾选 `Regenerate` 才覆盖；普通访问不会重复调用。
- 缓存文件与 `virus_pages/` 一样加入 `.gitignore`，服务器上生成/保留。

批量填充（可断点续跑，已有文件自动跳过）：

```bash
# 先做记录最丰富的 100–200 个，中文；3.5 GB 内存机器建议 workers=1
python src/knowledge/virus_profiles/build_ai_summaries.py --limit 200 --workers 1

# 中断后重跑同一条命令即可续跑（已有缓存自动跳过）
python src/knowledge/virus_profiles/build_ai_summaries.py --limit 200 --workers 1

# 指定几个病毒
python src/knowledge/virus_profiles/build_ai_summaries.py --only CTV,TYLCV --refresh

# 全量（很慢，建议 tmux/nohup；约 5,512 条）
python src/knowledge/virus_profiles/build_ai_summaries.py --all --workers 1

# 英文版（不推荐：英文 guide 现在由中文摘要翻译，见下节）
python src/knowledge/virus_profiles/build_ai_summaries.py --limit 200 --lang en
```

> 并发不是越大越好：RAG 服务常驻约 1.6 GB，3 个并发就可能触发内存监控把服务停掉；
> 本机实测 `--workers 1` 稳定。脚本对 429/5xx 自带 3 次重试，单条失败不会中断整批。

前提：Explorer 服务（:8050）与本地 `knowledge-rag`（:5002）在运行。批量脚本直连
`127.0.0.1:8050`；生产 `/knowledge/query` 的 nginx 限流为 30 r/min、burst 5。

### 中文 → 英文翻译（推荐）

英文 guide 不重新检索，而是把中文 v7 摘要逐篇翻译，保留标题、表格、`[n]`、`[E#]`。
脚本直连生产同款 OpenAI-compatible 端点，密钥只从 env 文件读取：

```bash
python src/knowledge/virus_profiles/translate_ai_summaries.py --all --workers 10 \
  --input /opt/plant_virus_db/ai_translate/zh \
  --output /opt/plant_virus_db/ai_translate/en \
  --env-file /opt/plant_virus_db/.env
```

- 输出 `<slug>.en.json`，`translation.source_sha256` 支持增量：源摘要不变就跳过。
- `translation.qa` 记录标题/引文/证据标记数，`finish_reason=length` 会自动二分重译。
- 本机无密钥时不要跑；密钥不要写进仓库或命令行。

进度写入 `data/site/virus_ai_summaries/meta.json`；单条失败不会中断整批，最后返回非 0
并列出最近错误。优先级按分区覆盖数 + 记录总数排序。

## 实体归并规则

1. 以 `virus_directory.json` 的 5,512 个物种名（ICTV/参考库名）为实体骨架。
2. 用 `name_mapping.tsv`、`virus_aliases.json`、`virus_entity_lookup.json`、EPPO
   `other_names`、DPV `species/acronym`、关系库 `canonical_name/ictv_name` 等补别名。
3. 同一条记录如果同时命中多个实体（例如 Cucumber mosaic virus 与它的 RNA1/RNA2/RNA3
   条目），优先选 `name_mapping.tsv` 里明确标注的物种级实体；无法唯一化时跳过，不硬塞。
4. 通用名优先于 ICTV 双名作为页面标题；ICTV 名保留在副标题、Basic Information 和
   `?q=` 检索里。中文名只覆盖本地有 curated/Wikidata 记录的约 300 个实体。
5. 检疫事件的“文本提及”只作为弱证据：页面用 `explicit` / `text mention` 标签区分，
   不把文本共现当成官方疫情。

## 截断上限

为了避免单页过大，bundle 对长表做上限截断（`meta.json` 会记录）：

- hosts 90 行、vectors 60 行、triplets 40 行、diseases 60 行、symptoms 120 行
- photos 36 张、regulations 300 行、mentions 80 行、outbreaks 60 行
- control records 80 行、primers 每类型 6/6/4/2 行、LAMP 3 套
- EPPO 文本 80,000 字符、DPV 文本 90,000 字符

计数（KPI、分区 badge）使用**截断前的真实条数**，不是显示行数。

## 部署

### 静态文件

`src/web/site/viruspage/`、`src/web/site/virus/`、`data/site/virus_pages/` 都随 `src/web/site/` 一起部署即可。
数据目录较大，建议在服务器上直接跑构建脚本，而不是把 73 MB JSON 塞进 git：

```bash
ssh root@39.106.101.94
cd /opt/plant_virus_db/plant_virus_db_pipeline
python3 src/knowledge/virus_profiles/build_profiles.py
```

### nginx

`deploy/nginx_full.conf` 与 `deploy/_new_conf_staging.conf` 已包含：

```nginx
location /virus/files/ { proxy_pass http://127.0.0.1:8050; }
location = /virus { return 301 /virus/; }
location /virus/ {
    root /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site;
    index index.html;
    try_files $uri $uri/ /virus/index.html;
    add_header Cache-Control "no-cache, must-revalidate";
}
location /viruspage/ {
    root /opt/plant_virus_db/plant_virus_db_pipeline/src/web/site;
    index index.html;
    try_files $uri $uri/ =404;
    add_header Cache-Control "no-cache, must-revalidate";
}
```

`/virus/<name>` 由 `src/web/site/virus/index.html` 读出路径中的名字并跳到
`/viruspage/?q=<name>`；`/virus/files/...` 仍由 Explorer 进程提供基因组注释下载。

### Flask 兼容路由

`src/tools/virus_explorer/app.py` 的 `/virus/<path:sub>` 已改为 302 到
`/viruspage/?q=<name>`。如果线上仍跑旧进程，重启 `virus-explorer` 后生效。

## 验证清单

```bash
# 1. 构建产物存在且 JSON 可解析
python - <<'PY'
import json
for f in ['data/site/virus_pages/index.json','data/site/virus_pages/aliases.json',
          'data/site/virus_pages/closterovirus-tristezae.json']:
    json.load(open(f, encoding='utf-8')); print('ok', f)
PY

# 2. 页面与数据可访问（本地 docs 根目录起服务）
cd docs && python -m http.server 8088
# /viruspage/?q=CTV
# /viruspage/?q=番茄黄化曲叶病毒
# /viruspage/?v=closterovirus-tristezae
# /virus/Closterovirus%20tristezae  → /viruspage/?q=...

# 3. 抽查分区
python - <<'PY'
import json
b=json.load(open('data/site/virus_pages/closterovirus-tristezae.json',encoding='utf-8'))
print(b['name'], b['counts'])
print('sections', [k for k in ('diseases','hosts','vectors','symptoms','photos',
      'regulations','outbreaks','control','detection','dpv','eppo','literature') if b.get(k)])
PY
```

## 已知口径

- 所有计数都是**本库记录数**，不是田间发病率或官方分布估计。
- 宿主层是 GenBank host metadata + curated host range 的并集，不等于传播途径确认。
- 媒介层保留 `legacy_unverified` 等证据状态；页面按原样展示，不升级证据等级。
- 检测层是 in-silico 设计/ curated 条目，除非行内明确标注为 EPPO 诊断规程；不是湿实验验证。
- 法规登记行来自 QPests entry-level list + 官方补录；各国法规文件提及只是名称命中，
  不是 validated legal status。引用前请打开每行 source。
- 检疫事件的 `text mention` 是弱证据，不能当作“该国发生该病毒”的结论。
## 变异参考序列回填

```bash
python src/knowledge/virus_profiles/backfill_variation_reference.py
```

- 给已生成的 `data/site/virus_variation/<slug>.json` 补 `reference_sequence`（流式扫描 Ref/Full FASTA，只保留需要的 accession）。
- `build_variation.py` 新版本已直接输出 `reference_sequence`；该脚本用于旧数据回填，可重复执行。

## 口径补充（2026-11-29）

### 变异预计算方法学

- 比对：`Bio.Align.PairwiseAligner`，`mode=global`（全局比对），match=2、mismatch=-1、gap open=-3、extend=-1；每条序列分别与参考比对，不做多序列联配。
- 取样：只取 `completeness` 含 `complete`/`full` 的记录，按 `segment` 分组，选 complete 记录最多的片段；组内按长度降序（同长按 accession）取前 `--max-seqs` 条，默认 30 条。
- 参考：排序后的第一条（实际是最长的一条），不是随机/RefSeq 指定；JSON 的 `reference` 字段记录其 accession。
- 缺口：比对时参考序列的插入列被丢弃，最终按无 gap 的参考位点逐列统计；查询序列中的 gap/N 不计入该位点 A/T/G/C 的分母（页面文案 "Gaps are excluded."）。
- 热点：`rate = 1 - max(A,T,G,C 频率)`，`hotspots` 按 rate 降序取前 50；位点编号与热点都相对所选参考，换一条参考会改变可变位点集合与热点排序，跨病毒比较时先核对 `reference`。
- 少于 2 条可用 complete 序列的病毒跳过，不生成 JSON，页面显示“未预计算/数据不足”。

### DPV / EPPO 分节摘要政策

- DPV 描述与 EPPO datasheet 受版权限制，bundle 只保留**每节 ≤600 字符**的正文摘要（`CAP_DPV_SECTION_CHARS` / `CAP_EPPO_SECTION_CHARS` = 600）。
- 每节保留完整 `title`；正文按词边界截断并追加省略号，同时写入 `excerpted`（是否截断）与 `full_text_chars`（截断前字符数），`meta.json` 的 `caps.dpv_section_chars` / `caps.eppo_section_chars` 记录上限。
- 摘要不是全文；完整正文通过每节的来源外链（DPVweb / EPPO Global Database）阅读，并按其版权与引用要求使用。旧 bundle 可能还没有 `excerpted`/`full_text_chars`，重新运行 `build_profiles.py` 后写入。

### `n_full` 的历史命名

- `n_full` 是历史字段名，实际含义是**该病毒的 GenBank 记录总数**（`Plant_Virus_Full.Info.tsv` 中归并到该实体的行数），不是“全长基因组数”。
- 并列字段里 `n_complete` 才是 `Nuc_Completeness=complete` 的记录数；`ref_records`/`n_refseq` 是参考集/RefSeq 计数。
- 页面文案已按 records 处理：模块 tab/KPI/分区 badge/GenBank Records 计数都用该值表示记录数，不写“full genomes”。

### 实体归并未匹配计数

- 无法唯一映射到实体的记录不做硬塞，按来源分桶写入 `data/site/virus_pages/meta.json` 的 `unmatched`：`host_pairs`、`symptom_records`、`symptom_table`、`symptom_supplement`、`regulatory`、`country_mentions`、`control_records`。
- 这些是“未归并记录数”，不是错误数；引用覆盖率时应同时给出各来源总记录数作分母。页面 Basic Information 的 "Data build & match rates / 构建与匹配率" 折叠块直接读取同一份 `unmatched`。
## 完整性与 QA 工具（2026-11-29）

- `build_omics.py`：CDS/PEP 字母表/翻译校验（ACGTUNRYKMSWBDHV-，长度≥30，X<20%，拒绝 0 坐标），坏行回退 GenBank 解析或清空；参考序列附 `species_ncbi/species_ictv/species_mismatch`。
- `build_profiles.py`：冲突 slug 用 `sha1(ictv)[:6]`（确定性）；媒介过滤宿主植物与 viroid；viroid topology=circular；畸形实体名清洗；DPV/EPPO 仅保留节标题+`external_only`（版权）；`--only/--limit` 必须显式 `--out`，防止误删线上 bundle。
- `build_modules.py`：DNA 病毒 RNA bundle 写 `not_applicable:true`，不再输出 DNA 折叠。
- `build_photo_thumbs.py`：生成 320/640 WebP 缩略图 + `manifest.json`（4,228 张，9.7× 体积下降）。
- `audit_ai_summaries.py`：校验 AI 摘要 `[n]` 与来源 `ref`、来源相关性，写 `quality` 与 `audit.json`；不重生成。
- `tests/viruspage_smoke.py`：18 项前端冒烟（本地/线上）。

