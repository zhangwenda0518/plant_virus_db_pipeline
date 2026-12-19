# bio_tools —— 从 wisp-science 转换出的生物数据库 Python 客户端

来源：`C:\Users\17711\AppData\Local\wisp-science\mcp-servers\bio-tools\lib`
（wisp-science 桌面应用自带的 bio-tools 库，原版只有 `.pyc` 字节码、无源码）。

由 `tools/convert_bio_tools.py` 转换：把每个包 `__pycache__/*.cpython-312.pyc`
拷到包根、去掉版本中缀，即可按 PEP 3147 作为 sourceless 模块正常导入。
字节内容未修改；重新转换直接再跑一次该脚本。

## 环境要求

- **Python 3.12**（pyc 是 cpython-312 字节码，3.11/3.13 都加载不了）
- `requests` + `httpx` + `lxml` + **`mcp<2`**（注意：mcp 2.x 删除了
  `mcp.server.fastmcp`，会 ImportError；tier1 fleet 客户端需要 v1 API）
- 所有数据源均为免 API key 的公共 REST API；客户端内置限速（约 0.5s/请求）
  与重试，批量跑任务时不要绕过它

## 服务器部署（39.106.101.94，已部署并验证）

- 代码：`/opt/plant_virus_db/plant_virus_db_pipeline/tools/bio_tools/`
- 解释器：`/opt/plant_virus_db/venvs/biotools/bin/python`（独立 venv，
  基于 pv_rag 的 Python 3.12.13，已装 requests/httpx/lxml/mcp<2；
  **不要**往 pv_rag 生产环境里装这些依赖）
- 服务器系统默认 python3 是 3.14.6，加载不了这套 pyc，别用
- 用法：脚本头部 `sys.path.insert(0, "/opt/plant_virus_db/plant_virus_db_pipeline/tools/bio_tools")`
- 2026-10-16 已在服务器实测：PubMed 搜索/取题录、Europe PMC 全文章节抽取、
  RCSB 搜索+元数据、InterPro 注释全部通过
- 重新部署：本地改完 pyc 集合后
  `scp -r tools/bio_tools root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/tools/`

## 用法

```python
import sys
sys.path.insert(0, r"D:\桌面\C-host_classify\plant_virus_db_pipeline\tools\bio_tools")

# PubMed 搜索 + 批量取题录（src/knowledge/literature_tracker / papers.json 月更）
from pubmed_search.client import PubMedSearch
from pubmed_fetch import PubMedFetcher
s = PubMedSearch(email="you@example.com")          # 建议换成真实邮箱，NCBI 会限流宽松些
hits = s.search("tobamovirus AND plant", mindate="2026/09/01", maxdate="2026/10/01", datetype="pdat")
arts = PubMedFetcher(email="you@example.com").fetch_records(hits["pmids"])
# -> [{pmid, title, abstract, doi, journal, year, mesh_terms}, ...]

# Europe PMC OA 全文按章节抽取（src/knowledge/rag 语料管道）
from europepmc_fulltext import core as epmc
rec = epmc.fetch_articles(["PMC8948944"])[0]
# -> {title, abstract, doi, license, is_open_access, sections:[{title, text}],
#     figure_captions, table_captions, ...}

# RCSB PDB 搜索 + 元数据（14/15/16 结构目录）
from pdb_structures.client import PDBClient
from pdb_structures.search import search_structures
c = PDBClient()
r = search_structures(c, text="tombusvirus capsid", max_rows=10)   # records:[{pdb_id, score}]
entry = c.get_data("entry", "2TBV")                                 # 完整 mmCIF 元数据 dict

# InterPro 结构域注释（src/tools/antiviral_genes）
from interpro_domains.client import InterProClient
ip = InterProClient()
entries = ip.get_protein_entries("P03586")     # TMV 多聚蛋白 -> RdRP/MTR/解旋酶等 8 条

# STRING 互作网络（src/tools/pamirdb network.html）；需 NCBI 物种 taxid
from string_network import core as st

# 其余同构：openalex_works / arxiv_fetch / alphafold_structures / emdb_meta /
# intact_interactions / complexportal_fetch / quickgo_annotations /
# interpro_entry_search / ncbi_elink / mygene_query / rfam_families / kegg_link
```

## 包 → 项目目录对照

| 包 | 对应目录 | 典型用途 |
|---|---|---|
| pubmed_search / pubmed_fetch / openalex_works / arxiv_fetch | src/knowledge/literature_tracker | 论文发现、题录批量获取、引用图谱 |
| europepmc_fulltext | src/knowledge/rag / src/knowledge/literature_tracker | OA 全文 JATS 抽取，RAG 语料 |
| pdb_structures / alphafold_structures / emdb_meta | src/tools/rvpsd_structures、src/tools/uniprot_structures、src/tools/fold_web | PDB/AFDB/EMDB 条目检索与元数据 |
| string_network / intact_interactions / complexportal_fetch | src/tools/pamirdb | 蛋白互作网络数据源 |
| interpro_domains / interpro_entry_search / quickgo_annotations | src/tools/antiviral_genes | 结构域 / GO 注释 |
| ncbi_elink / mygene_query | src/tools/virus_explorer、src/tools/onekp_virus | NCBI 记录关联、基因 ID 归一化 |
| rfam_families | src/tools/onekp_virus 等 RNA 病毒库 | RNA 顺式元件/家族 |
| kegg_link | 边缘 | 通路关联 |

## 已知注意事项（实测）

- `pdb_structures.search_structures(taxonomy_id=…)` 会收到 RCSB 400（该属性
  未开放 text 检索）、`uniprot_accession=…` 当前返回 0 条（快照略旧于 RCSB
  现行 API）。**用 `text=` 搜索 + `get_data()` 取元数据是可靠的**；UniProt
  驱动的查询如需精确，可改调 RCSB sequence API 或直接用 accession 前缀文本。
- PubMed 客户端支持环境变量 `NCBI_EMAIL` / `NCBI_API_KEY`（有 key 时限速
  放宽到 10 req/s）；没有就传 `email=` 参数。
- pyc 无源码，`traceback` 里显示的 `lib\...\xxx.py` 路径是字节码内嵌的
  `co_filename` 元数据，并非实际加载位置，可忽略。
- mcp_* MCP 服务器层未转换：其工具 schema 由 wisp-science 运行时下发
  （本地无 schemas.json），脱离该应用无法启动。
