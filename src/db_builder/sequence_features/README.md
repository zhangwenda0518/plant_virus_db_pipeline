# src/db_builder/sequence_features — 序列特征层（统一残基级特征）

把多来源残基级特征整合为**同一 schema、同一 API、同一轨道渲染器**：

| 层 | 来源 | 状态 |
|---|---|---|
| 参考层 (curated_reference) | UniProtKB reviewed（Swiss-Prot REST） | ✅ 已接入（3 条包膜科糖蛋白，34 条参考轨道） |
| 预测层 (prediction) | ViralMap（ESM-2 多标签，MIT） | ⏳ 适配器就绪，GPU 推理待跑（pending_inference） |
| 规划 | RNA 二级/三级（structRFM, 34 模块） | schema 已预留（entity_type=protein/segment） |

统一轨道 schema：`{type, start, end, label, prob, evidence_class}`；
VMAP 适配：HMM 解码列（SP/TM/CY/EX/CC/DR）→ 区间轨道，阈值列（NG/FR/CH/DB）→ 点位轨道。

## 页面 / API

- 页面（双层轨道渲染器）：`/features/`（参考层浅色/上层真实渲染，预测层深色轨道随 GPU 产出自动出现）
- API：`/api/v1/features/proteins`（registry 数据集 features.proteins，pk=entity_id）

## 全链复现

```bash
# 1) 参考层：拉 UniProt 注释 + 序列
python src/db_builder/sequence_features/build_features.py --fetch-fastas
# 2) 特征层 JSON（含 VMAP 适配：把 *_vmap_preds.csv 放 data/vmap_runs/ 后重跑）
python src/db_builder/sequence_features/build_features.py
# 3) VMAP 推理（GPU 主机上）：
bash src/db_builder/sequence_features/run_vmap_gpu.sh src/db_builder/sequence_features/data/targets.fasta
# 4) 回传 vmap_run_out/plant_glyco_20261116_vmap_out/*_vmap_preds.csv
#    -> src/db_builder/sequence_features/data/vmap_runs/ -> 重跑步骤 2 -> 部署 data/site/sequence_features.json
```

## 口径

- 预测层为**计算预测，非实验验证**；与参考层分轨展示、永不混层。
- VMAP 训练域为真核病毒（案例为动物包膜病毒）；植物包膜科（弹状/番茄斑萎类群）为迁移使用，
  methods 表述须注明训练域差异。
- O55647 (TSWV M polyprotein, 1135aa) 超出 VMAP 建议 ≤1024aa，推理时按 README 分块策略处理。
