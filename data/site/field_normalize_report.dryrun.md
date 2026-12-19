# 字段规范层报告（节段名 / 非节段 / 分子类型）

- 输入：`Plant_Virus_Ref.Info.tsv`，8782 行 × 29 列
- 属内主导风格：66 个属有段名

| 项目 | 条数 |
|---|---:|
| 节段名按属统一 | 48 |
| 注释性标签置空（非段名） | 3 |
| 跨族/无法解析（待人工） | 181 |
| 非节段却带段名（违例，仅报告） | 0 |
| 分子类型重算 | 1 |
| 分子类型保留继承值（raw=unknown/空） | 122 |

## 节段名统一分布

- `RNA#→S#`：42
- `bare-letter→DNA#`：5
- `RNA#→DNA#`：1

## 按属统计

- Fijivirus：37
- Phytoreovirus：5
- Begomovirus：5
- Potyvirus：1

## 待人工确认（跨族映射/无法解析）

- Nanovirus｜跨族映射需人工：38
- ｜bare-letter 无确认别名/属主导非 DNA#：22
- Begomovirus｜无法解析为段名：19
- ｜无法解析为段名：13
- Betasatellite｜无法解析为段名：11
- Hordeivirus｜无法解析为段名：9
- Babuvirus｜跨族映射需人工：9
- Babuvirus｜无法解析为段名：7
- Potyvirus｜无法解析为段名：6
- Rubodvirus｜跨族映射需人工：6
- Colecusatellite｜无法解析为段名：5
- Orthotospovirus｜跨族映射需人工：5
- Rubodvirus｜无法解析为段名：4
- Nanovirus｜无法解析为段名：3
- Deltapartitivirus｜降级改写被拒(dsRNA# rank4 > RNA# rank3)：3

