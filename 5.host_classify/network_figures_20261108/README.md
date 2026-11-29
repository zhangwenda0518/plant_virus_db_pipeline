# 病毒—宿主科属网络图

数据来源：`/home/zhangwenda/plant_virus_db/1.virus-host_db/C-host_classify/classified_clean`，读取日期：2026-11-08。

本次使用清洗后主表，沿用已有跨宿主分析口径，排除 Unknown、Environmental_NCBI、
Algae 与拆分前的 Animal 类别。miss 不纳入；cross_species 独立保留核查，不混入主图。
两张图都是按病毒科、属分组的真实关联网络，布局距离不表示进化距离或宿主相似度，
没有添加推断的病毒—病毒边，也没有执行 K-means、UMAP 或社区检测。

## 图1

植物、细菌、真菌各一个面板。灰色岛为病毒科，深蓝菱形为病毒属，
彩色节点为宿主属。宿主属节点按“类别、病毒科、病毒属、宿主属”上下文重复显示，
以便把同一病毒属的宿主聚在一起。因此图中节点总数不是独立宿主属数。
连线代表表内存在的关联；所有节点大小固定，不代表感染能力或序列数量。
仅有完整病毒科、属的记录进入主图；缺失分类的覆盖率见 figure1_coverage.tsv。
宿主缺失属显示为 Unclassified host genus，并非一个真实属。
静态图仅标注每个面板最大的16个科，完整名称在交互图及节点表中。

## 图2

采用项目 docs/data/plant_virus_taxonomy_crosswalk.tsv 内 In_strict_baseline=1 的 **42 科**。
当前 Plant.tsv 实际出现 50 个已命名病毒科；两者差异见 plant_family_scope_comparison.tsv。
先选基线科，再从所有纳入的宿主类别中取出这些科的属；空岛表示无可分配科、属的记录。
中心菱形为病毒属：绿色=仅植物，紫色=植物/非植物共享，橙色=仅非植物。
彩色卫星节点为宿主类别，而非宿主物种；仅非植物宿主的属也保留。
Plant only：172 属；
Shared Plant/non-Plant：22 属；
Non-Plant only：118 属。
“only”仅表示当前纳入数据内的记录分布，不是生物学上的宿主专一性结论。
右侧条形图分别显示植物独有、植物/非植物共享及仅非植物宿主的属数。
这些统计不使用交叉衍生目录，也不代表已经证实的跨界感染。
缺少病毒属的 8,400 条记录保留在聚合表中。

## 去重与计数

在各来源内，按 accession、病毒taxid、宿主taxid、类别及病毒科属去除重复行；
每个聚合单元的 unique_taxon_pairs 按病毒taxid与宿主taxid去重，缺失taxid时回退名称。
跨不同科属/宿主分类上下文的计数相加是关联计数，不是全库独立病毒数或宿主数。
records 为去重后的 accession 关联记录数，不用于布局或节点大小。
病毒谱系按项目既有固定列位解析：Family=5、Genus=6；宿主同样按项目8级谱系取列位。
未引入新的在线分类学修订。

## 文件

figure1_three_host_groups 与 figure2_plant_family_host_diversity 均有 PNG（300 dpi）、PDF、SVG。
figure1_interactive.html / figure2_interactive.html 无需联网，支持搜索、悬停、缩放与平移。
节点表中的 x/y 是确定性布局坐标；不同图、不同面板之间不应比较坐标距离。
source_file_audit.tsv 记录源文件行数、保留行数、重复行数和 SHA256。
宿主类别以清洗后文件名为准；原表 Host_Category 有遗留 Animal 汇总标签，未用其覆盖细分类别。
all_aggregated_associations.tsv 包含缺失分类及交叉目录的独立标记。

在本项目根目录复现绘图：

```powershell
python 5.host_classify/13_plot_host_taxonomy_clusters.py
```

若使用独立交付包，可直接在包目录运行 `python 13_plot_host_taxonomy_clusters.py`。
Python依赖见 requirements.txt；绘图从 aggregated_data.json 读取，不需要连接服务器。

刷新服务器汇总数据：

```powershell
python 5.host_classify/collect_network_data.py
```

SSH密码交互输入或通过 SSH_PASSWORD 环境变量提供，脚本不保存密码。
