# 两层聚类修正版（2026-11-08）

独立交付包复现：安装 requirements.txt 中的依赖后运行 `python reproduce.py`。
图片、交互版和表格均写入本包目录；无需再次连接服务器。

每个点代表病毒属；不再绘制宿主节点。外层为病毒科，科内的浅色子簇为宿主类别。
两张图都严格限定同一42科清单。仅01–42编号的实线外圈代表科；
科内彩色虚线小圈是宿主子簇，不应计作额外的科。逐科编号见各图的 _families.tsv。
同一属存在多个宿主类别时按类别重复显示；独立属数与显示点数分别报告。
绿色表示当前清洗记录仅见于植物；紫色表示同时有植物和非植物记录。
紫线仅连接同一个属在植物簇与非植物簇中的显示点，不表示不同属之间的生物学关系。
其他宿主类别各自形成子簇；宿主模式来自清洗表，不等于分类器预测的对错。

## 数据与版本核查

- 服务器 Plant.tsv 共 201,488 行，修改时间为 2026-06-01 14:07（北京时间），
  SHA256 与上一版绘图输入一致。2026-11-08 重新读取不等于数据更新至该日期。
- 官网当前 MSL 为 2025 MSL41.v1；当前 VMR 为 2026-07-29 发布版本。
  下载原件、官网页面快照及校验和均保留在 network_audit_20261108。
- 本项目植物病毒属基线为42科、200属；不使用 Plant.tsv 中是否出现来替代这个分类基线。
- 依据当前 MSL 按唯一现行属名修正所属科，保留原始科字段和逐条修正表。
  Ourmiavirus 从 Botourmiaviridae 归入 Ourmiaviridae；
  Betarhizoulivirus / Rhizoulivirus 归入 Rhizouliviridae，不属于42科范围。
- Nucleorhabdovirus 为非现行属名，在缺少种级映射时不猜测其新属；保留在待核对表。
- 42科内当前清洗表中有植物记录的现行属为 193；
  它与项目200属基线是不同集合，差异见 plant_genus_reconciliation.tsv。
- 基线中 7 个属在本次全部纳入的清洗关联中都没有记录，图2以灰色点、
  No clean records 子簇显示，不虚构植物—其他宿主连线。
- Magoulivirus 属于项目植物病毒属基线，当前仅有真菌分表记录：
  其点的宿主记录颜色不表示“该属不是植物病毒”，悬停与核对表保留基线归属。
- 新版 VMR 有 Guaicovirus culicis 的 exemplar 标注 plants，
  同种另有 invertebrates 记录；该条与项目既定42科范围不同，列入待复核表，
  没有直接更改项目基线或声称其生物学归属已核实。

## 约93%的含义

27.acvirus_plant/pipeline/REVIEW.md（2026-11-02）记录属级分类器 5折准确率：
分类器准确率未在本发布包独立验证（REVIEW 记录 HMM 训练集泄漏、开集 false-call 46-54%）。
这是独立评估指标，不是植物独占属比例，也不是图中绿色点的比例。
本图不将共享属或非植物宿主记录判为分类错误，也不把绿色比例强制调整成93%。

## 两张图

图1：严格限定既定42科，只展示植物、细菌、真菌类别的记录；科内按宿主类别分簇。
No records in these hosts 表示基线属在这三个展示类别中没有记录，并非断言全库无记录。
本次这42科范围内没有匹配到可绘制的细菌宿主属记录，故图1实际显示植物、真菌子簇。
图2：既定42科内全部纳入宿主类别；包含非植物属，并补上200属基线中缺少清洗记录的7个属。
灰色外圈表示分类分组，内部距离是布局，不是进化距离、预测置信度或聚类准确率。
cross_species/miss 未混入主图；Unknown/Environmental_NCBI/Algae/拆分前Animal 仍排除。
当前宿主类别取自清洗后文件名，不使用遗留 Host_Category=Animal 标签覆盖细分。
未对原始服务器数据做修改；仅转换绘图副本中的现行属—科对应关系。

图1统计：{"families": 42, "unique_genera": 219, "membership_dots": 225, "purple_same_genus_bridges": 6, "status_counts": {"Plant records only": 187, "Non-Plant records only": 19, "No clean records": 7, "Plant/non-Plant shared": 6}}

图2统计：{"families": 42, "unique_genera": 316, "membership_dots": 429, "purple_same_genus_bridges": 31, "status_counts": {"Plant records only": 171, "Non-Plant records only": 116, "No clean records": 7, "Plant/non-Plant shared": 22}}
