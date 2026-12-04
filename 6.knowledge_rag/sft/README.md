# 植物病毒引用式 SFT 数据集

面向植物病毒知识库的检索增强问答微调集：模型只能依据编号片段回答，每个事实结论必须带 `[n]` 引用；片段不足时必须明确拒答，而不是凭参数记忆猜测。中英双语，按文档隔离训练/验证/测试。

- 总量：**4,947** 条
- 训练/验证/测试：**4,530 / 178 / 239**
- 文档数：2,200（按文档哈希 90/5/5 划分，同一文档不会跨 split）
- 评测集泄漏：**0**；跨 split 文档：**0**；悬空引用：**0**；同任务重复问题：**0**

## 组成

| 任务 | 英文 | 中文 | 合计 | 说明 |
| --- | ---: | ---: | ---: | --- |
| single | 2,953 | 397 | 3,350 | 单片段问答，答案只引用 `[1]` |
| multihop | 800 | 200 | 1,000 | 国家检疫文件 + DPV 宿主范围，两片段 `[1][2]` |
| refusal | 497 | 100 | 597 | 问题相关片段缺失，答案明确说明无法回答 |
| 合计 | 4,250 | 697 | 4,947 | |

按来源（以第一条片段计）：Papers 2,084、CountryRegs 1,591、DPV 799、ViroidDB 307、Antivirals 87、ICTV 79。

中文集从 400 条 single、200 条 multihop、100 条 refusal 翻译而来；最终存留 397 条 single（3 条非植物 ICTV 在组装时被过滤）、200 条 multihop、100 条 refusal。片段仍为英文原文，训练的是"中文提问 + 英文证据"的跨语言 grounding。

## 格式

JSONL，Alpaca 风格，`system` 字段单独存放（`dataset_info.json` 已做列映射）：

```json
{
  "system": "You are a plant virology assistant. Answer ONLY from the numbered fragments...",
  "instruction": "Fragments:\n[1] [DPV] Tomato bushy stunt virus — Host Range...\n\nQuestion: ...",
  "input": "",
  "output": "Particles of the artichoke strain occur in the cytoplasm ... [1]",
  "task": "single",
  "lang": "en",
  "doc_key": "DPV|Tomato bushy stunt virus"
}
```

约束：`output` 中的每个 `[n]` 都必须能在 `instruction` 的 `[n]` 片段头中找到；single 样本只有一个片段，因此只允许 `[1]`。组装阶段已把早期缓存里的批次编号（`[2]/[3]`）统一重编号为 `[1]`。

## 构建方式

源库：`D:/acdrun/kb_sag2.sqlite`（45,596 文档 / 130,454 段落）。所有阶段缓存于本目录 `raw_*.jsonl`，可单独重跑。

1. **single（3,000 英文）**
   - 第一遍 `raw_single.jsonl`：每个合格文档取 1 段，覆盖 DPV/ICTV/CountryRegs/ViroidDB/Antivirals/Papers，产出 1,581 条。
   - 第二遍 `raw_single2.jsonl`：结构化来源的合格文档不足配额，改为每文档取第 2–4 段，并只保留信息型章节（DPV 排除 Contents/Figures；ICTV 仅 Summary/Genome/Biology/Morphology/Proteins 等；ViroidDB 只取 `Species:`/`Host:` 元数据块），补足 1,419 条。
   - 排除 `eval/manifest.json` 中 480 个评测 section 对应的 `(source, title)`。
   - ICTV 全库含动物/噬菌体病毒，已按植物病毒科白名单过滤（白名单在 `build_sft_dataset.py:PLANT_ICTV_FAMILIES`），组装时再丢弃 50 条非植物 ICTV 记录。
2. **multihop（800 英文）**
   - 国家检疫文件中的病毒条目 + DPV `Host Range and Symptomatology`，两个片段分别引用。
   - 宿主名只从 DPV 斜体拉丁名提取，过滤 "Range and" 这类行文碎片；国家片段匹配只认完整病毒名、缩写或种加词，避免 "Potato Mottle" 误命中 "Andean potato mottle comovirus"。
3. **refusal（500 英文）**
   - 问题取自 single，证据取两个与问题文档无关且互不相同的片段。
   - 若答案中的病毒名出现在证据里则丢弃，保证"确实无法回答"。
4. **zh（700）**
   - 400 single + 200 multihop + 100 refusal，DeepSeek 翻译，病毒名/宿主拉丁名/数字/`[n]` 保持不变。

## 审计

```bash
python 6.knowledge_rag/audit_sft_dataset.py
```

输出 `audit.json` 与 20 条人工抽检 `audit_sample.tsv`。当前结果：`dangling_citation=0`、`single_not_cite1=0`、`within_task_duplicate_questions=0`、`eval_doc_leak=0`、`split_doc_overlap=0`。另有 488 个问题同时出现在 single 与 refusal 中，这是刻意构造的"同一问题、不同证据"对照，不是重复。

原始样本溯源校验（`raw_provenance`）：

- multihop 800 条：宿主名不在 DPV 片段中 0 条，国家名与检疫文档标题不符 0 条，两段证据来自同一文档 0 条；45 条检疫片段使用 ICTV 异名（如 `Closterovirus tristezae`）而答案用 DPV 名，属于刻意的别名映射，不算错误。
- refusal 500 条：`source_id` 找不到原始 single 0 条，答案中的病毒名出现在证据片段 0 条，两段证据来自同一文档 0 条。

## 复现

```bash
python 6.knowledge_rag/build_sft_dataset.py single
python 6.knowledge_rag/build_sft_dataset.py single2
python 6.knowledge_rag/build_sft_dataset.py multihop --force
python 6.knowledge_rag/build_sft_dataset.py refusal --force
python 6.knowledge_rag/build_sft_dataset.py zh
python 6.knowledge_rag/build_sft_dataset.py assemble
python 6.knowledge_rag/audit_sft_dataset.py
```

生成阶段调用 DeepSeek `deepseek-chat`，key 从 `21.symptom_harvest/harvest_symptoms.py` 的 `DEFAULT_KEY` 读取；已有缓存时加 `--force` 才会重跑。

## LLaMA Factory 微调

以 Qwen2.5-7B-Instruct + LoRA 为例（单卡 24 GB 可跑；显存不足把 batch 降到 1、梯度累积加到 16）。

```bash
git clone https://github.com/hiyouga/LLaMA-Factory.git
cd LLaMA-Factory && pip install -e ".[torch,metrics]"

mkdir -p data/plant_virus
cp /path/to/plant_virus_db_pipeline/6.knowledge_rag/sft/{train,val,test}.jsonl data/plant_virus/
cp /path/to/plant_virus_db_pipeline/6.knowledge_rag/sft/dataset_info.json data/plant_virus/
```

`dataset_info.json` 已注册三个条目：`plant_virus_sft`（train）、`plant_virus_sft_val`、`plant_virus_sft_test`。

LoRA 训练：

```bash
llamafactory-cli train \
  --stage sft \
  --do_train \
  --model_name_or_path Qwen/Qwen2.5-7B-Instruct \
  --dataset_dir data/plant_virus \
  --dataset plant_virus_sft \
  --eval_dataset plant_virus_sft_val \
  --template qwen \
  --finetuning_type lora \
  --lora_target all \
  --lora_rank 16 \
  --lora_alpha 32 \
  --lora_dropout 0.05 \
  --cutoff_len 4096 \
  --overwrite_cache \
  --output_dir saves/qwen2.5-7b/plant-virus-lora \
  --logging_steps 10 \
  --save_steps 200 \
  --eval_strategy steps \
  --eval_steps 200 \
  --per_device_train_batch_size 2 \
  --per_device_eval_batch_size 2 \
  --gradient_accumulation_steps 8 \
  --learning_rate 1.0e-4 \
  --num_train_epochs 3.0 \
  --lr_scheduler_type cosine \
  --warmup_ratio 0.03 \
  --bf16 \
  --plot_loss
```

全参数 SFT 把 `--finetuning_type` 改为 `full`、`--learning_rate 1e-5`、`--num_train_epochs 2`，7B 建议配合 DeepSpeed ZeRO-3。

评估与导出：

```bash
# 在 test 上生成预测
llamafactory-cli train \
  --stage sft --do_predict \
  --model_name_or_path Qwen/Qwen2.5-7B-Instruct \
  --adapter_name_or_path saves/qwen2.5-7b/plant-virus-lora \
  --dataset_dir data/plant_virus \
  --dataset plant_virus_sft_test \
  --template qwen --finetuning_type lora \
  --cutoff_len 4096 --per_device_eval_batch_size 2 \
  --predict_with_generate true \
  --output_dir saves/qwen2.5-7b/predict-test

# 合并 LoRA 并导出完整模型
llamafactory-cli export \
  --model_name_or_path Qwen/Qwen2.5-7B-Instruct \
  --adapter_name_or_path saves/qwen2.5-7b/plant-virus-lora \
  --template qwen --finetuning_type lora \
  --export_dir saves/qwen2.5-7b/plant-virus-merged
```

部署后把 `6.knowledge_rag` 的生成端指向该 OpenAI 兼容端点，重跑 `eval_e2e_rag.py`，对比基座与微调模型在同一条 RAG 管线上的引用准确率、拒答准确率和答案忠实度。

## 训练要点

- 这套数据教的是**行为**：只用给定证据、逐句引用、证据不足时拒答。领域知识仍由检索库提供，SFT 不会把 130k 段落背进权重。
- 建议 2–3 epoch；4.5k 条上 3 epoch 后若 val loss 回升就停在 2 epoch。
- `cutoff_len 4096` 足够：single 约 1–2k tokens，multihop 两段约 2–3k tokens。
- 学习率：LoRA `1e-4`，全参 `1e-5`；cosine + 3% warmup。
- 不要在训练时开启 packing，否则多片段样本的引用编号会被拼接错位。
- 若后续要做继续预训练（DAPT），先 DAPT 再重跑本 SFT；当前 KB 约 1.13 亿字符，量级适合轻量 DAPT，但知识更新仍应走 RAG。
