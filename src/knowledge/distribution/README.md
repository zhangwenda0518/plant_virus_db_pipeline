# PVDP 历史分布、植物名录与适生性评估

## 使用与重建

从项目根目录执行（Python 3.10+，日常重建只用标准库）：

~~~powershell
python src/knowledge/distribution/build.py
python -m pytest -q tests/test_distribution_atlas.py tests/test_plant_atlas.py
~~~

- 站点目录：src/web/site/distribution/，直接打开 index.html，或通过 /distribution/?v=Babuvirus%20musae 访问。支持中英文、别名检索、年份与数据源切换、原始通报、国家/地区表、物种 JSON 与筛选后的 CSV。使用网址参数时优先传目录标准名称。
- 单文件：data/out/distribution/PVDP-atlas.html。可离线打开，只有访问原始来源与平台其他页面时需要联网。
- 全量表：data/out/distribution/evidence.zip。coverage.tsv 每行是一个目录条目。samples.tsv 按物种、ISO3、采样年聚合；eppo.tsv 保留原状态、州省、代码和来源；reports.tsv 以 event_id 为单位；qpd.tsv 是分期数字摘要。sources.json 存国家代码、版本日期、QPD 来源；audit.json 保存排除和冲突计数。TSV 使用 UTF-8 BOM；年和国家缺失留空，浏览器内的年份 0 也表示未知。

## 口径

1. 目录以 data/site/virus_directory.json 为边界。优先匹配标准名，其次规范化名称或 virus_aliases.json 单目标别名；不对多目标别名做模糊分配。Full Info 以 Species_ICTV 为主，空值才用 Species_NCBI。同一 Accession 只计一次，物种、ISO3、采样年冲突时不计入统计。基因组分段和同一研究的重复采样仍会造成偏倚，记录不是独立疫情。仅使用 Collection_Date，不用 Release_Date；跨年区间不分摊。无坐标，不生成质心点。
2. [EPPO Global Database](https://gd.eppo.int/)：从 eppo_taxonomy.json 和 eppo_extras 快照读取物种级分布表。只有 State 为空的行进入国家图层，州省只在明细中出现。历史国家不拆分。快照不含统一判定日期，不能按样本年回推。空白不是缺席；Absent 包括已根除等不同状态，须看原文。简化矢量底图不能独立表示的地区保留在表中（audit.json 的 table_only）。
3. outbreak_context.json 仅计已匹配的 official_report / official_alert 中 first_report、outbreak、report、official_report、eradication 五类，按 event_id 去重；没有国家的仍可读原文。采用发布、报告或来源日期，不当作采样年。国家沿用来源标签，不从标题补猜。法规通知、截获、候选信号不作为发生。覆盖差额 extra_areas = (国家级 EPPO ∪ 有地区通报) − 有采样记录地区，**包含明确缺席**；sample_absent_iso3 表示历史采样和 EPPO 缺席并存，便于核对，不自动更改状态。
4. 可选 SRA：若运行环境有原监测模块的 sra_detail.db，在重建命令末尾添加 --sra-db 和该文件路径。只读 run_meta × run_virus × virus_tax 中与既有监测标准一致的植物侧物种记录，优先按 plant_virus_taxonomy_crosswalk.tsv 唯一 TaxID 匹配，保留 theyear 为监测记录年。也可用 --runs 读取经复核 TSV（Run、Species_ICTV、Country_ISO3、Collection_Date）。按物种和 Run 去重、单列展示，非感染确认；没有明细时不从三方共现或科属汇总拆算，不计入 extra_areas。
5. [QPD 论文](https://doi.org/10.1093/nar/gkag1112) 与[公开汇总](https://qpests.insect-genome.com/projection-maps/?pest_search=virus)：采用 qpd_virus_taxa.json 中植物范围与名称对照；Maize streak virus 通过本库单目标别名映射到 Mastrevirus storeyi。基线和四个未来时期均为 BCC-CSM2-MR / SSP2-4.5。按原页面保留纬度带像元、总像元、中心纬度、阈值及模型指标。zero_threshold 表示有非正阈值，tss_range 表示超出理论范围，variable_threshold 表示各期阈值不同。不可将像元视作平方公里或将这些变化视作传播、扩张和确认出现。没有开展本地 MaxEnt 拟合、GBIF 坐标采集或 QPD 图像复制。本模块不是官方法规数据库。

刷新外部汇总（可选，需 requests 和 beautifulsoup4）：先运行 python src/knowledge/distribution/refresh_qpd.py，再重建。仅提取网页已发布数字；五期不全、异常重复、纬度带与总数不符、已有条目消失时停止替换。覆盖取决于本次检索和本库匹配，不代表全球全部可用研究。

## 两层证据及空间精度

metadata_quality.tsv 按目录条目统计 Full Info 在登录号去重后的地理精度：country、subdivision、territory、historical、unlocated 五类互斥。subdivision 仅代表存在行政区描述，不代表有坐标。不会把国家、行政区中心赋给样本。host_filled 为寄主字段非空数（可包含模糊描述），host_located_dated 还要求有效地区和采样年。host_labels、literature_edges 与 host_origin 来自 host_analysis/virus_host_range.tsv；缺失留空。名称数不是已验证寄主种数，关联数不是独立论文数；不以此推算寄主适生区或病毒与寄主的联合适宜性。

[QPD 官方手册](https://qpests.insect-genome.com/static/documents/quarantine_pest_base_help_page.pdf) 第 7 页描述分布点和资料来源，第 26 页描述 MaxEnt 五个时期的气候适宜性。两页未说明以行政区中心补点，未说明将寄主分布用作气候预测变量。

## 植物名录、双图与独立的适生性评估

站点及离线版的「历史分布与寄主」并列呈现两套独立记录，不能叠加解读为同一地区的共同发生。左图为病毒证据，默认按登录号统计，支持全部年份、单年及年份未知；右图为植物的原生区与引入区，按 TDWG 植物地理三级分区展示。植物资料未分年。灰区表示没有显示记录。选取不同植物可切换右图。关联来自目录，不是对感染的独立验证。未作联合模型或未来预测。

首次从源文件构建，或本库寄主名称表更新后，从项目根目录依次执行：

~~~powershell
python src/knowledge/distribution/botany.py --fetch
python src/knowledge/distribution/plant_fit.py
python src/knowledge/distribution/build.py
python -m pytest -q tests/test_distribution_atlas.py tests/test_plant_atlas.py
~~~

前两步分别生成 plant_profiles.json、plant_fit.json，原始文件只在缺失时下载到 data/external/botany/。第二步需要 Rscript（仅 base R）。后续使用两个 JSON 缓存重建无需下载或运行 R；输入指纹不同会终止重建。外部来源可能更新；复现实验须核对压缩包中的 plant_sources.json 和 response_sources.json 的 SHA256，并保留同一快照。官方资料版本以来源快照为准。

- [Govaerts R (ed.), 2026. World Checklist of Vascular Plants, Royal Botanic Gardens, Kew](https://doi.org/10.34885/egs6-cp24)，2026-06-04 快照，源文件说明为 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)。结合本库 host_taxonomy.tsv 与 virus_host_range.tsv 的非歧义植物二名法条目，经科名校验，精确接受名或指向唯一接受种的异名才入表。属名、栽培品种及不唯一的匹配均不推断。生境和生活型为原始文献资料描述，统计按接受种去重。右图区分原生/引入，排除灭绝、存疑、状态冲突、分区缺失；没有用病毒记录填补。地图几何由 [TDWG WGSRPD](https://github.com/tdwg/wgsrpd) Level 3 转换为 SVG。植物地理分区不等同于政治国界、种植面积或生境预测。
- [Recocrop 0.4-2](https://cran.r-project.org/package=Recocrop)，R.J. Hijmans、R. Manners，GPL ≥3；FAO EcoCrop 衍生专家参数，保留原始编号、名称和来源。只接受唯一种名匹配且三组阈值完整有序的植物；不插补。植物名匹配和阈值并未逐种人工复核。独立计算而非调用 Recocrop 的时序模型。三个因子为平均温度 °C、年降水 mm、土壤 pH，各用四个原始界值 a < b ≤ c < d。分数为 max(0,min(1,(x−a)/(b−a),(d−x)/(d−c)))；总分取三个因子最小值。缺失不等于零。参考输入 20°C、1000 mm、pH 6.5 仅用于对照软件计算，不是任一地点实测资料，不是栅格模型、存活概率或产量。未考虑灌溉、积温、霜冻、土壤其他特征、季节性或品种差异，无田间验证。
- plant_habitat.tsv 为植物接受种与 WCVP 已发表生境；habitat_summary.tsv 按接受种统计生境构成，未知计入分母；botanical_checklist.tsv 是原生/引入分区长表；name_resolution.tsv 记录名称映射；plant_response.tsv 为统一示例条件下的三项匹配及限制因子分数。交互界面按实际输入重算，可下载单次评估 JSON。该计算模块只使用植物专家参数和用户输入，不使用地理位置、病毒出现记录或 QPD 结果。
