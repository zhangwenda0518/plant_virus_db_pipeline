---
name: wisp-ontology-lookup
description: 使用 EBI OLS 核对术语、PO 本体和标准标识符
keywords: 本体查询,植物本体,术语标准化,术语映射,本体术语,标准术语,plant ontology,ontology lookup,ebi ols
---

只用公开术语查询，不发送附件正文。识别实体类别，中文术语先给出英文候选。用 ols_terms 查询；植物解剖或发育阶段可指定 ontology=po。需要核对版本或范围时调用 ols_ontologies。用「原词、标准名、标识符、本体、定义、IRI、匹配依据」展示结果。多义词保留候选并说明差异，不能直接把首个结果当作唯一映射。
