# ref_virus_lit_batch — ref 植物病毒全量文献批量检索

为 ref 库中每个植物病毒物种检索其全部文献（病毒 × 论文明细 + 每病毒汇总）。

## 关键事实（2026-11 实测）

- **PubMed E-utils 的 txid[Organism] / "名称"[Organism] 当前失效**（静默降级 All Fields，
  连 txid562 E. coli 都返回 0；网页版一致）。不可用。
- **Europe PMC `ORGANISM:"名称" + synonym=true` 可靠**：名称→NCBI 分类映射 + 同义词
  扩展 + 子节点包含，TMV 10,138 篇。本脚本主检索。
- PubMed 引号短语检索作为补充（`--with-phrase`）：文献"提及"面（title/abstract 内
  短语），内置**塌缩防护**——短语在 querytranslation 中塌缩成单词（如 "Janusivirus
  portis"→"portis"）时丢弃结果，防止垃圾命中。
- 双名称兜底：Species_NCBI 名 → Species_ICTV 名（不同时都查）。

## 用法

    python ref_virus_lit_batch.py --list <Plant_Virus.complete_ref_info.tsv> \
        [--outdir out] [--with-phrase] [--sleep 0.4] [--max-per-virus 0] \
        [--limit N] [--merge-only] [--retry-errors] [--api-key NCBI_KEY]

- 断点续跑：`results/<key>.json` 落盘后跳过；error/partial 记录需 `--retry-errors` 重跑
  （单源失败不丢另一源结果，状态记 partial 并保留已有命中）。
- `--merge-only`：只从 results/ 重建两个 TSV。
- Windows 下 SSL EOF 瞬断常见，已内置 5 次重试（4/8/16/30s 退避）；仍失败的单源标 partial，
  改天再 `--retry-errors` 即可。

## 输入

1) ref info TSV（列：Taxid / Species_NCBI / Species_ICTV / Accession，按 taxid 聚合）；
2) 或纯文本名单（每行一个病毒名）。

## 输出

| 文件 | 内容 |
|---|---|
| `results/<taxid>.json` | 每病毒原始命中（断点续跑单元） |
| `ref_virus_literature.tsv` | 病毒×论文：match_type(epmc/pubmed_phrase/并) pmid pmcid doi 标题 期刊 年份 作者 被引 OA/PMC 标记 |
| `ref_virus_lit_summary.tsv` | 每病毒：n_epmc / n_pubmed_phrase / n_union / status / 完整性标记 / 用了哪些名称 |
| `errors.log` | 失败记录 |

## 验证记录

- Tobacco mosaic virus: EPMC 10,138 + PubMed phrase 5,920 → 并集 12,418，双源完整
- Janusivirus portis: EPMC 0（无文献，诚实 0）+ phrase 塌缩跳过（防护生效）

## 摘要补充层（主跑收敛后执行）

    python -I ref_lit_abstracts.py --outdir out
    python -I ref_virus_lit_batch.py --list ref_level_union.tsv --outdir out --merge-only

- `ref_lit_abstracts.py`：收集 results/ 全部命中 → MED 走 PubMed efetch（200/批），
  PPR 预印本走 EPMC core（40/批）；增量写 `out/abstracts.tsv`（ext_id/src/abstract），
  断点续跑。
- merge 时自动 join 注入明细表 `abstract` 列（8/8 冒烟通过）。
