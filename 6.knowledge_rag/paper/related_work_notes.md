# 植物病毒学领域 RAG 系统：相关工作调研笔记

调研日期：2026-11-22。检索方式：WebSearch + arXiv / ACL Anthology / 期刊 DOI 页面核对。除标注 [待核实] 者外，标题、作者、年份与 venue 均已逐条核对。关系标注中，“支撑”指为我们的设计或结论提供依据，“对比”指结果可与我们的数字直接比较，“划界”指必须说明差异以避免新颖性冲突。

## 1. 生物/农业领域 RAG 与 QA

- **An overview of the BioASQ large-scale biomedical semantic indexing and question answering competition** — Tsatsaronis G.、Balikas G.、Malakasiotis P. 等，2015，BMC Bioinformatics 16:138。首届 BioASQ 把 PubMed 语义索引与专家撰写问答题结合，确立了“权威语料 + 专家题集 + 理想答案”的生物医学 QA 评测范式。关系：支撑。我们的知识库构建与人工题集评测沿用这一范式，但语料换成植物病毒学多源数据库，并增加中文查询维度。
- **Benchmarking Retrieval-Augmented Generation for Medicine (MIRAGE/MedRAG)** — Xiong G.、Jin Q.、Lu Z.、Zhang A.，2024，Findings of ACL 2024，6233–6251。在 7,663 道医学题、41 种语料/检索器/LLM 组合上系统评测，RAG 最高较 CoT 提升 18%，多语料多检索器组合最佳，并观察到 log-linear scaling 与 lost-in-the-middle。关系：支撑。支持“领域多源语料 + 混合检索”的路线；我们的差异是更窄、更专业的植物病毒学语料与中文查询。
- **Language agents achieve superhuman synthesis of scientific knowledge (PaperQA2)** — Skarlinski M. D.、Cox S.、Laurent J. M. 等，2024，arXiv:2409.13740。科学文献 RAG agent 在 LitQA2 上达 66.0% 准确率，引用式摘要优于 Wikipedia，矛盾检测约 70% 经专家验证。关系：支撑/划界。证明科学文献 RAG 可达到专家级；但其语料是通用英文文献，不覆盖分类报告、病毒描述与检疫法规等权威结构化文本，也未处理中文查询。
- **An open access repository of images on plant health to enable the development of mobile disease diagnostics (PlantVillage)** — Hughes D. P.、Salathé M.，2015，arXiv:1511.08060。发布 5 万余张专家标注的健康/染病叶片图像，推动移动端植物病害诊断。关系：支撑/划界。代表农业 AI 以视觉诊断为主；我们补足文本知识密集的病毒鉴定、生物学描述与法规查询，二者互补而非竞争。
- **Crop GraphRAG: pest and disease knowledge base Q&A system for sustainable crop protection** — Wu H.、Xie N.、Wang X.、Fan J.、Li Y.、Meng Z.，2025，Frontiers in Plant Science 16:1696872（在线 2026-01）。构建 28 类作物、96 种作物、3,100+ 病虫害记录的知识图谱，用领域提示抽取实体关系、Leiden 社区摘要与多粒度图检索降低幻觉。关系：对比。这是与我们最接近的农业 RAG；差异在于它依赖离线图谱与社区摘要，我们不做图谱，而用实体配额在扁平索引上约束多跳，并以病毒分类/检疫法规为核心。
- **PlantScience.ai: an LLM-powered virtual scientist for plant science** — Yu H.、Zhou S.、Huang M. 等，2026，Molecular Plant 19(5):1117–1123（bioRxiv 2025）。AutoSKG 构建约 490 万实体、1,350 万边的植物科学知识图谱，图遍历 RAG + 引用溯源，约 150 位科学家试用，在基因/实体查询上优于通用 LLM。关系：支撑/划界。证明植物科学知识图谱 RAG 可被领域期刊接受；其对象是基因、蛋白、通路，我们是病毒分类、诊断与法规，且以轻量检索实现多跳。

领域知识源（非 RAG 文献，但是数据基础）：ICTV 病毒分类数据库（Lefkowitz E. J. 等，2018，Nucleic Acids Research 46(D1):D708–D717）与 ViroidDB（Lee B. D.、Neri U.、Oh C. J.、Simmonds P.、Koonin E. V.，2022，Nucleic Acids Research 50(D1):D432–D438）。二者提供分类阶元与类病毒序列的权威底稿；我们在此之上做检索层，而不是重建分类数据库。

## 2. 检索后重排与混合检索

- **Passage Re-ranking with BERT (monoBERT)** — Nogueira R.、Cho K.，2019，arXiv:1901.04085。把 query 与候选段落拼接后送入 BERT，用 [CLS] 打分重排，在 MS MARCO 上显著优于 BM25。关系：支撑。我们 cross-encoder 重排的方法论源头；R@10 0.847→0.906 的增益方向与文献一致。
- **Document Ranking with a Pretrained Sequence-to-Sequence Model (monoT5)** — Nogueira R.、Jiang Z.、Pradeep R.、Lin J.，2020，Findings of EMNLP 2020，708–718。用 seq2seq 生成相关性目标 token 做重排，零样本迁移优于同规模 encoder 分类器。关系：支撑/备选。说明重排器可替换；我们选 cross-encoder 是延迟与效果的折中，应在消融中说明。
- **BEIR: A Heterogeneous Benchmark for Zero-shot Evaluation of Information Retrieval Models** — Thakur N.、Reimers N.、Rücklé A.、Srivastava A.、Gurevych I.，2021，NeurIPS Datasets and Benchmarks。18 个异构数据集上，BM25 仍为第三强；MS MARCO 训练的稠密模型域外可相对 BM25 下降 7.4%。关系：关键支撑。为“术语/实体密集的植物病毒学语料必须保留 BM25 词法通道”提供依据。
- **An Analysis of Fusion Functions for Hybrid Retrieval** — Bruch S.、Gai S.、Ingber A.，2024，ACM TOIS 42(1):20。归一化分数的凸组合优于 RRF，调参只需少量标注查询；RRF 丢弃分数分布、域外泛化较差。关系：对比。若我们采用分数融合，应引用其凸组合结论；若采用 RRF，需说明为何在其结论不利时仍选择 RRF。
- **The Fusion Tax: A Diagnostic Analysis of When Hybrid Retrieval Hurts** — Chauhan A.、Agarwal A.，2026，arXiv:2610.30612（检索结果称将刊 IEEE Access，[待核实]）。在 7 个 BEIR 数据集上，最优融合仍在 13–48% 的查询上把相关文档排到优于其最强单路之后，8–21% 低于纯稠密；稠密明显更强时 RRF 的“税”更高，融合决策应依据语料的稀疏-稠密平衡。关系：直接对比。我们的“稠密弱时融合掉分”并非孤例；应引用其 per-query 诊断，报告失败率而非只报 aggregate，避免审稿人质疑。

补充说明：截至本次检索，没有找到比 Fusion Tax 更直接支持“稠密弱时融合反而掉分”的同行评议论文；BEIR 支持“稠密域外弱”，Fusion Tax 支持“融合的 per-query 反噬”，二者组合足以支撑我们的对比段落。

## 3. 多跳检索

- **HotpotQA: A Dataset for Diverse, Explainable Multi-hop Question Answering** — Yang Z.、Qi P.、Zhang S.、Bengio Y.、Cohen W.、Salakhutdinov R.、Manning C. D.，2018，EMNLP 2018，2369–2380。11.3 万 Wikipedia 多跳问答，提供句级支撑事实，要求跨文档推理。关系：支撑。我们的多跳评测借鉴“支撑证据”思路；但跳由实体配额驱动，不依赖 Wikipedia 链接结构。
- **Measuring and Narrowing the Compositionality Gap in Language Models (Self-Ask)** — Press O.、Zhang M.、Min S.、Schmidt L.、Smith N. A.、Lewis M.，2023，Findings of EMNLP 2023（arXiv 2022）。显式生成后续子问题并逐一回答，缩小组合性差距，且可直接接搜索引擎。关系：支撑。我们的查询分解属于同一思路；区别是我们用实体配额约束候选，而非让 LLM 自由生成子问题，降低不可控性。
- **IRCoT: Interleaving Retrieval with Chain-of-Thought Reasoning for Knowledge-Intensive Multi-Step Questions** — Trivedi H.、Balasubramanian N.、Khot T.、Sabharwal A.，2023，ACL 2023，10014–10037。检索与 CoT 交替，检索最高提升 21 点、QA 最高提升 15 点（HotpotQA/2Wiki/MuSiQue/IIRC），并降低幻觉。关系：对比。迭代检索强但延迟高；我们单轮 + 实体配额，以 0.13→0.50 的可控提升换取在线可服务性。
- **HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models** — Gutiérrez B. J.、Shu Y.、Gu Y.、Yasunaga M.、Su Y.，2024，NeurIPS 2024。LLM + 知识图谱 + Personalized PageRank 做单步多跳，较 IRCoT 便宜 10–30 倍、快 6–13 倍，多跳 QA 最高提升 20%。关系：对比/划界。图索引是强基线；我们无离线图谱构建成本，需在讨论中承认其效果上限，并报告成本-效果差异。
- **From Local to Global: A Graph RAG Approach to Query-Focused Summarization** — Edge D.、Trinh H.、Cheng N. 等，2024，arXiv:2404.16130。LLM 抽实体图 + 社区摘要，面向百万 token 级语料的全局总结，综合性与多样性优于 naive RAG。关系：划界。GraphRAG 解决“全局主题”问题，我们解决精确事实/法规查询；不声称图推理，只声称实体约束的检索覆盖。

## 4. LLM-as-judge 可靠性

- **Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena** — Zheng L.、Chiang W.-L.、Sheng Y. 等，2023，NeurIPS 2023 Datasets and Benchmarks。强 LLM 评审与人类一致率可超 80%，但存在 position、verbosity、self-enhancement 偏差。关系：支撑。我们用 LLM 评生成质量时，必须同时报告偏差控制与人工抽检，不能把 judge 分数当 ground truth。
- **Large Language Models are not Fair Evaluators** — Wang P.、Li L.、Chen L. 等，2024，ACL 2024，9440–9450。仅交换两个回答的顺序，就可使 Vicuna-13B 在 66/80 个查询上“击败”ChatGPT；提出多证据校准、平衡位置校准与人在回路校准。关系：直接支撑。若做 pairwise 评审，必须 swap-and-average；这是审稿人最可能追问的点。
- **LLM Evaluators Recognize and Favor Their Own Generations** — Panickssery A.、Bowman S. R.、Feng S.，2024，NeurIPS 2024，37:68772–68802。LLM 能非平凡地识别自己的生成，自识别能力与自偏好偏差呈线性相关。关系：支撑/风险。若生成与评审用同一模型，需换 judge、做作者匿名化或人工复核。
- **G-Eval: NLG Evaluation using GPT-4 with Better Human Alignment** — Liu Y.、Iter D.、Xu Y.、Wang S.、Xu R.、Zhu C.，2023，EMNLP 2023，2511–2522。CoT + 表单填充式 LLM 评审在摘要任务上与人类 Spearman 达 0.514，优于先前方法，但评审偏好 LLM 生成文本。关系：支撑。为我们的评审提示设计提供依据，同时提示需加入人工锚点与跨模型复核。

## 5. 领域微调与引用式生成

- **Attributed Question Answering: Evaluation and Modeling for Attributed Large Language Models** — Bohnet B.、Tran V. Q.、Verga P. 等，2022，arXiv:2212.08037。提出可复现的归因 QA 评测框架，以人工标注为金标准并给出相关自动指标，系统比较多种架构。关系：支撑。我们的带引用 SFT 与引用评测沿用其“答案 + 支撑证据”框架；应报告 attribution 而不只报答案准确率。
- **RARR: Researching and Revising What Language Models Say, Using Language Models** — Gao L.、Dai Z.、Pasupat P. 等，2023，ACL 2023，16477–16508。用检索 + LLM 后编辑为生成文本补归因并修正无支撑内容，显著提升 attribution 且尽量保留原意，只需少量示例。关系：对比。我们是“生成时引用”，RARR 是“生成后修订”；可作为引用链路的后处理基线。
- **Enabling Large Language Models to Generate Text with Citations (ALCE)** — Gao T.、Yen H.、Yu J.、Chen D.，2023，EMNLP 2023，6465–6488。首个自动引用评测基准，覆盖 fluency、correctness、citation quality；最强模型在 ELI5 上仍有约 50% 答案引用不完整。关系：直接支撑。我们的 4,947 条引用 SFT 与在线引用展示应对齐其 citation precision/recall 思路，并报告不完整引用率。
- **FActScore: Fine-grained Atomic Evaluation of Factual Precision in Long Form Text Generation** — Min S.、Krishna K.、Lyu X. 等，2023，EMNLP 2023，12076–12100。把长文本拆成原子事实，计算被可靠知识源支持的比例；ChatGPT 仅 58%。关系：支撑。用于我们答案的事实精度评测，弥补“有引用但内容不被支持”的空引用。
- **Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection** — Asai A.、Wu Z.、Wang Y.、Sil A.、Hajishirzi H.，2024，ICLR 2024。用 reflection token 让模型按需检索并自评相关性、支持性与有用性，提升事实性与引用准确率。关系：对比/划界。Self-RAG 需训练模型的检索决策；我们用 SFT + 外部重排/实体配额，不改 base model 的检索策略，工程上更可控但自适应能力较弱。

## 6. 新颖性定位建议

### 可以声称

1. 据截至 2026-11 的检索，尚未发现专门面向植物病毒学、同时整合 ICTV 分类报告、DPV 病毒描述、ViroidDB、国家检疫法规与 33k 文献摘要的公开 RAG 系统。可写“to our knowledge, the first domain-specific RAG system for plant virology covering these sources”，但必须限定检索范围与时间，避免无限定的“first”。
2. 资源贡献：49,087 文档的多源知识库、4,947 条带引用 SFT 数据、在线服务与可复现评测协议（重排、多跳、中文、引用四个维度）。这是 Database 类期刊最看重的内容。
3. 领域实证贡献：在术语/实体密集的植物病毒学语料上，量化 BM25→cross-encoder 重排（R@10 0.847→0.906）、实体配额多跳（0.13→0.50）与中文查询翻译后检索（0.510→0.915）的收益。这些是“领域证据 + 工程配方”，不是新算法。
4. 轻量多跳：不做离线知识图谱，用实体配额在扁平索引上约束检索，取得可解释、可在线服务的多跳覆盖；与 HippoRAG/GraphRAG 形成成本-效果对照。

### 不能声称

1. 不能声称 cross-encoder 重排、BM25+稠密混合、多跳检索、引用式生成的方法新颖性——monoBERT/monoT5、BEIR、IRCoT/HippoRAG、RARR/ALCE 已覆盖。
2. 不能声称“首个农业/植物领域 RAG”——Crop GraphRAG 与 PlantScience.ai 已占位；只能限定到“植物病毒学 + 多源权威文本 + 检疫法规”。
3. 不能把 aggregate 提升写成“每个查询都更好”——Fusion Tax 明确提示 per-query 反噬；需报告失败率与置信区间。
4. 不能声称中文翻译检索是方法创新——tRAG 已是跨语言 RAG 的常见基线（Ranaldi L.、Haddow B.、Birch A.，2026，Findings of EACL 2026，arXiv:2504.03616）；我们的贡献是该策略在“全英文权威语料 + 中文查询”场景下的强实证，而非新算法。该文同时指出 tRAG 受英语语料覆盖限制，我们应说明本系统语料本身即英文权威源，因此该限制不构成主要瓶颈。
5. 不能声称知识库“完整/权威”——ICTV/DPV/ViroidDB 有版本与更新周期，检疫法规有时效与属地差异；必须写版本号、检索日期与更新策略。
6. 不能把 LLM-as-judge 分数当唯一证据——MT-Bench、Fair Evaluators、Panickssery 已证明位置偏差与自偏好；需 swap-and-average、跨模型评审与人工抽检。

### 必须引用划界

- 与 Crop GraphRAG、PlantScience.ai 划清“农业/植物 RAG”占位；
- 与 HippoRAG、GraphRAG、IRCoT 划清“多跳/图检索”方法边界；
- 与 BEIR、Fusion Tax、Bruch 等划清“混合检索收益”的适用条件；
- 与 ALCE、RARR、FActScore、Self-RAG 划清“引用式生成”的方法边界；
- 与 MT-Bench、Fair Evaluators、Panickssery 划清“LLM 评审”的可靠性边界；
- 与 Ranaldi 等划清“翻译后检索”的方法边界。

## 7. 三个候选期刊的 scope 匹配分析

### Database (Oxford)

Scope：生物数据库与生物策展（biocuration），包括新数据库/资源描述、更新、方法与工具、AI/LLM 方法、评测、本体/标准/溯源；要求给出 Database URL，强调贡献、可用性与质量证据；生物发现不是硬性要求。匹配度：最高。我们的多源整合、策展流程、SFT 数据与在线服务正好对应“资源 + 策展 + LLM 接口”；49,087 文档与版本/来源说明可写成数据可用性小节。风险：检索算法增益不是该刊核心，需把叙事重心放在“知识库如何构建、如何策展、如何被使用”，把 R@10/多跳/中文数字作为可用性证据而非主贡献。建议作为首选。

### NAR Web Server issue

Scope：面向生物界的 Web 软件，强调对用户提交数据做计算、网站完整可用、无需登录、至少支持 5 年、与现有方法比较、用案例展示新的生物学洞见；每年一期，需先交一页预审摘要；仅作为单一数据库界面的服务器通常不受理，但整合多个数据库的可以。匹配度：较高。我们整合多个数据库并提供计算（检索、重排、多跳、引用），不是单一库界面；在线服务与中文查询是差异化。风险：审稿人可能把它视为“LLM 聊天界面”而非新计算；需要设计一个“用户提交病毒序列/症状/寄主 → 返回分类地位、相似病毒、检疫状态与引用”的用例，证明新的生物学洞见；还需在预审前准备好与 Crop GraphRAG/PlantScience.ai 的对比。建议作为第二选择，前提是能补一个强生物学用例。

### Computers and Electronics in Agriculture

Scope：农业中计算机硬件/软件、电子仪器与控制系统的开发与应用，覆盖 AI、传感器、机器视觉、机器人、网络与模拟；强调新颖性与创新程度；明确说明“把现有技术首次用于某种作物”不算创新，使用现成软硬件且无自研工具的工作应投 Smart Agricultural Technology；用已有数据集做原型被视为初步。匹配度：中等偏高。我们的系统属于农业 AI 软件，且有自研检索配方与领域语料；若定位为“植物病毒诊断与检疫决策支持”，并补充推广/用户评估，匹配度会提高。风险：该刊可能认为“把 RAG 用于植物病毒学”是现有技术的新领域应用，不足以构成创新；需要把实体配额多跳、中文查询、法规覆盖写成方法贡献，并给出田间/推广场景的可用性证据。建议作为第三选择；若团队有农业推广用户数据，可提到第二。

### 推荐顺序

Database (Oxford) > NAR Web Server > Computers and Electronics in Agriculture。理由：我们的核心资产是“多源权威知识库 + 策展 + 可用服务”，与 Database 的 scope 最同构；NAR WS 需要额外补生物学洞见与预审；CEA 需要额外补农业应用与推广证据。若时间窗口优先于期刊匹配，可先投 CEA（审稿周期可能更可控），但需接受“应用创新”框架。

## 核实说明

- 已通过 arXiv / ACL Anthology / 期刊 DOI 页面核对：BioASQ、MIRAGE、PaperQA2、PlantVillage、Crop GraphRAG、PlantScience.ai、ICTV、ViroidDB、monoBERT、monoT5、BEIR、Bruch、Fusion Tax（arXiv 页面）、HotpotQA、Self-Ask、IRCoT、HippoRAG、GraphRAG、MT-Bench、Fair Evaluators、Panickssery、G-Eval、Attributed QA、RARR、ALCE、FActScore、Self-RAG、Ranaldi。
- [待核实]：Fusion Tax 的正式 venue（检索结果为 IEEE Access 2026，但仅 arXiv 页面可直接确认）；Crop GraphRAG 的正式出版日期为 2026-01，但卷/DOI 为 2025。
- 未收录：仅出现在二手综述、无法确认作者/年份的农业 RAG 工作；避免把会议摘要或未评审预印本当作定论。
