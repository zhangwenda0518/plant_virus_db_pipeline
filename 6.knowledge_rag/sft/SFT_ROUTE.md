# SFT 路线存档（2026-11-23，已暂停）

生成端监督微调（SFT）这条路线已完整跑通并产出可用模型，但**因算力全部依赖租用机器、
无法长期承载，路线暂停**。本文档记录全部过程、结果、资产位置与恢复方法，便于以后有
自有 GPU 时直接接续。

## 1. 为什么做

594 题全集评测定位到瓶颈已从检索层转移到生成层：

| 层 | 指标 | 数值 |
|---|---|---:|
| 检索 | 正确文档进入上下文 | 95.8% |
| 生成 | 答案被引用来源支持 | 90.2% |
| 生成 | 最终完全正确 | 72.7% |

即：文档已经找到了，但模型在“逐句标引用、只依据证据、证据不足才拒答”这三件事上不稳定。
SFT 是针对这个行为缺口的对症手段（提示词只能请求，SFT 改输出习惯）。

## 2. 数据（已在仓库）

`6.knowledge_rag/sft/`

| 文件 | 内容 |
|---|---|
| `train.jsonl` | 4,530 条（single 3,032 / multihop 959 / refusal 539） |
| `val.jsonl` | 178 条（single 149 / refusal 29） |
| `test.jsonl` | 239 条 |
| `dataset_info.json` | LLaMA Factory 注册（train/val/test） |
| `audit.json` / `audit_sample.tsv` | 引用/泄漏/重复审计（0 悬空引用、0 泄漏） |

格式：Alpaca，`system` + `instruction`（含编号片段）+ `output`（带 `[n]` 引用的答案）。
文档级切分 90/5/5，同一文档不跨 split，评测集文档已排除。

## 3. 训练过程（实测）

### 环境问题（摩尔线程 GPU，MUSA 栈，非 NVIDIA）

踩到并解决两个兼容性问题，均已沉淀到 `~/.zcode/memories/global/memory/seetacloud-gpu-box.md`：

1. **优化器**：Trainer 默认 `AdamW(fused=True)`，MUSA 不支持；报错提示的
   `torch_musa.optim.FusedAdamW` 也不存在。解法：自建 `fused=False` 的 AdamW，
   经 `Trainer(optimizers=(opt, None))` 传入（该版 transformers 的
   `TrainingArguments(optim=)` 只收枚举名）。
2. **存 checkpoint**：Trainer 调 `torch.cuda.random.get_rng_state()`，MUSA 无此子模块。
   解法：运行前给 `torch.cuda.random` 挂别名命名空间（函数在 `torch.cuda` 上都有），
   不改库文件。

另：该机 SFTP 不能往数据盘写，传输改用 `exec_command("cat > dst")` 写 stdin。

### 训练配置

```
基座 Qwen2.5-3B-Instruct（ModelScope 下载，bf16）
LoRA r=16 alpha=32 dropout=0.05, target=all-linear（7 个线性层）
29,933,568 可训练参数 / 3,115,872,256（0.96%）
有效 batch 16（4 × grad_accum 4）, lr 1e-4 cosine, warmup 25, 3 epochs
cutoff 1024，prompt 掩码 -100，答案含 <|im_end|>
```

### 训练结果

| 项 | 值 |
|---|---|
| 总步数 | 849（283/epoch × 3） |
| 耗时 | 81 分钟（约 10.4 步/分钟） |
| 显存 | 39.2 GB |
| train_loss | 0.174（首步 1.65） |
| 产物 | adapter 120 MB |

## 4. 效果验证（验证集，训练时未见过的文档）

24 条样本（single 12 + refusal 12）基座 vs 微调后对比：

| 指标 | 基座 | 微调后 |
|---|---:|---:|
| single 带正确 `[n]` 引用 | 8/12 | **12/12** |
| refusal 带正确 `[n]` 引用 | 9/12 | **12/12** |
| 拒答格式统一 | 否（有 `[n]` 字面、只吐 `[1]`） | **是**（12/12 标准格式） |

典型差异：

- 问登录号：基座输出 `[n]`（未填数字）→ 微调后 `MG457779.1，长度 277 [1]`
- 问防效：基座泛泛“显著降低”→ 微调后给出 `2.2–17% vs 42.7%` 具体数字
- 拒答：基座各式各样 → 微调后统一“无法回答 + 说明每个片段实际讲什么”

**注意**：这是 24 条人工观察，不是统计结论；且微调输出与训练示范高度相似，需在
160 题探针或 594 全集上跑判官方能定论（当时因算力决策暂停，未做）。

## 5. 资产位置

**已在仓库（本地，不依赖租用机）**：`6.knowledge_rag/sft/adapter/`

- `adapter_model.safetensors`（120 MB，LoRA 权重）
- `adapter_config.json`（r=16, target_modules 7 层）
- tokenizer / chat_template / training_args / README
- `train_sft_gpu.py`（GPU 版训练脚本，含两处 MUSA 补丁）
- `compare_val.py`（基座 vs 微调对比生成脚本）
- `compare_val.jsonl`（24 条对比结果）
- `train_full.log`（完整训练日志）

**基座模型**（不入库，重新下载即可）：`Qwen/Qwen2.5-3B-Instruct`，ModelScope 约 6.17 GB。

**推理链**（脚本在 yun280 `~/pvrag_sft/`，需一并拷贝）：`merge_lora.py`、`serve_openai.py`、
`eval_hallucination.py`。

## 6. 恢复方法（有 GPU 时）

```bash
# 1) 装环境（GPU 机）
pip install torch transformers peft trl datasets accelerate modelscope  # 清华源
modelscope download --model Qwen/Qwen2.5-3B-Instruct --local_dir ./models/qwen2.5-3b-instruct

# 2) 传数据与本仓库的 sft/ 目录到机器
# 3) 训练（GPU 版脚本已含 MUSA 兼容补丁，NVIDIA 上可直接用）
cd <workdir>/sft && python train_sft_gpu.py        # 全量 849 步
#    冒烟：SMOKE=1 python train_sft_gpu.py
#    续训：RESUME=1 python train_sft_gpu.py

# 4) 合并 LoRA → 起 OpenAI 兼容服务
python merge_lora.py    # 产出合并后完整模型
python serve_openai.py --model <merged> --port 8100

# 5) 评测：同一批 160 题探针，对比当前线上（C1: 正确 69.4% / 幻觉 5.0%）
```

## 7. 暂停原因与后续判断

- **算力**：训练 81 分钟可接受，但**推理部署也需要长期算力**。yun280 与 GPU 机都是租用，
  不可长期占用；39.106 生产机只有 3.5GB 内存，装不下 3B 模型（bf16 约 6GB）。
- **收益未定论**：验证集信号正面（引用 100% 规范），但尚未在探针/全集上测出正确率与
  幻觉率的确切增益。
- **恢复条件（任一）**：自有 GPU 或长期可用的推理机；或 39.106 扩容到 ≥16GB 内存
  （可 CPU 跑 3B 推理，约 5–15 秒/答案）。

## 8. 同期结论：不走 SFT 也能改进的地方

SFT 暂停后先做了两件事，都已落在检索侧与评测侧（详见 `eval/README.md`
“过度拒答治理”“证据召回诊断”两节）：

1. **纠正误判**：初版把 594 题中 41 条（6.9%）判为“锚点命中却拒答”，复核发现锚点是
   chunk 段落集合、any-hit 口径过松（cited 覆盖率均值 0.31），且判官看不到片段正文。
   实测显式拒答只有 31 条（5.2%）；soft 提示词 A/B 反而更差（65.0% vs 69.4%），已回退。
2. **真正瓶颈是段落级检索**：DPV 条目平均 31 段、ICTV 70 段，而 `per_doc_limit=2`
   把答案所在章节挤出上下文（JGMV 的 Relationships、Pyrstoviridae 的 Summary 均在库里
   却未进 top-k）。修复后 594 全集的内容型证据完整率 79.8%→86.4%（DPV +12.4pp、
   ICTV +16.3pp），端到端正确率 **72.7%→79.8%**（+7.1pp，McNemar p=1.7×10⁻⁵）。

这两项都不依赖租用 GPU，也不改变生成模型；SFT 若恢复，应在上述检索基线上再评估。
