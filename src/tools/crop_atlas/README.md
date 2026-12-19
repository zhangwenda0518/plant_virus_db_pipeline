# 全球作物气候适宜性图谱

用近期版本 Edge 或 Chrome 直接打开 `data/out/distribution/crop-atlas.html`，不需要联网或启动服务。可用 `?crop=Tea` 指定起始作物。原有茶树页面不变。

搜索支持中英文、部分别名、拼音和学名。点击地图固定像元；切换作物时保留视图及固定位置。用“卷帘对比”或“差值图”选择两个图层；再次点当前模式回到右侧的单图。差值为右减左，色带在 ±0.30 截止，读数不截断。固定图例用于不同作物的视觉对比。

## 数据与复现

- 在项目根目录的 `.cache/plant-exhibit/` 放置 [Gardner et al. 2023 v1](https://doi.org/10.5281/zenodo.8407962) 的原始 `importantcrops.zip`（不解压），以及 [Natural Earth 1:110m 国家边界 GeoJSON](https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_admin_0_countries.geojson)（命名为 `world.geojson`）。本地已具备这两个输入。
- 历史均值 2008–2019，未来均值 2050–2061（RCP4.5 和 RCP8.5）。原始等面积网格 EPSG:6933，1,486 × 621，Float32；仅打包展示，不重新拟合。展示名称及别名不改变原始作物分类。
- 数值为气候适宜性评分，不是实际种植面积或产量。差值使用两图都有效的像元。面积表按同一作物三图层的有效交集，计算评分 ≥ 阈值的格数乘单格面积；海岸格未裁剪。默认 0.60 为浏览参考，非作物专属判定标准。
- 页面内含原始数据，供本地查看；对外发布前核实数据再分发许可。

在项目根目录执行（前两行仅在缺依赖时需要）：

```powershell
python -m pip install numpy Pillow pyproj playwright
python -m playwright install chromium
python src/tools/crop_atlas/build.py
python src/tools/crop_atlas/verify.py
```

构建输出独立 HTML 及默认阈值面积表 `crop-atlas-areas.csv`。验证脚本离线打开 HTML，核对 36 个图层的原始浮点字节、三个测试阈值的面积以及交互与导出，并保存卷帘和差值预览图。
