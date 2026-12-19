"""Package the 36 published Gardner et al. v1 rasters as a standalone crop viewer."""

import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import zipfile
import zlib

import numpy as np
from PIL import Image
from pyproj import Transformer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CACHE = ROOT / ".cache/plant-exhibit"
OUT = ROOT / "data/out/distribution"
# Common crop labels are from the archive. Scientific names are search aids, not cultivar claims.
CROPS = [
    ("Rice", "水稻", "Oryza sativa", "大米 稻米 稻谷 shuidao"),
    ("Maize", "玉米", "Zea mays", "corn 苞米 玉蜀黍 yumi"),
    ("Wheat", "小麦", "Triticum spp.", "Triticum aestivum 麦子 xiaomai"),
    ("Soyabean", "大豆", "Glycine max", "soy soybeans soybean soya bean 黄豆 dadou"),
    ("Potato", "马铃薯", "Solanum tuberosum", "土豆 洋芋 malingshu tudou"),
    ("Tomato", "番茄", "Solanum lycopersicum", "西红柿 蕃茄 fanqie xihongshi"),
    ("Sugarcane", "甘蔗", "Saccharum spp.", "sugar cane Saccharum officinarum ganzhe"),
    ("Cotton", "棉花", "Gossypium spp.", "Gossypium hirsutum mianhua"),
    ("Grape", "葡萄", "Vitis spp.", "Vitis vinifera grapevine grapes putao"),
    ("Tea", "茶树", "Camellia sinensis", "茶叶 chashu"),
    ("Cassava", "木薯", "Manihot esculenta", "manioc yuca tapioca mushu"),
    ("Banana", "香蕉", "Musa spp.", "Musa acuminata xiangjiao"),
]
STAGES = ["historic", "RCP4.5", "RCP8.5"]
W, H = 1486, 621


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    Path(f.name).replace(path)


def geography(grid):
    (x0, y0), (dx, dy) = grid
    forward = Transformer.from_crs(4326, 6933, always_xy=True)
    reverse = Transformer.from_crs(6933, 4326, always_xy=True)

    def pixel(lon, lat):
        x, y = forward.transform(lon, lat)
        return (round((x - x0) / dx, 2), round((y0 - y) / dy, 2))

    paths = []
    for f in json.loads((CACHE / "world.geojson").read_text(encoding="utf8"))[
        "features"
    ]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for polygon in polys:
            for ring in polygon:
                last = None
                for lon, lat in ring:
                    x, y = pixel(lon, lat)
                    paths.append(
                        ("M" if last is None or abs(x - last) > 730 else "L")
                        + f"{x} {y}"
                    )
                    last = x
    return dict(
        lats=[reverse.transform(0, y0 - (i + 0.5) * dy)[1] for i in range(H)],
        lons=[reverse.transform(x0 + (i + 0.5) * dx, 0)[0] for i in range(W)],
        area=dx * dy / 1e6,
        gridX=[pixel(i, 0)[0] for i in range(-150, 180, 30)],
        gridY=[pixel(0, i)[1] for i in range(-60, 61, 30)],
        lines="".join(paths),
    )


def read_group(z, prefix, ref):
    """Read one crop's three co-registered layers using the same grid as the tea example."""
    layers = []
    for stage in STAGES:
        filename = "importantcrops/" + prefix + stage + ".tif"
        with Image.open(io.BytesIO(z.read(filename))) as img:
            tags = img.tag_v2
            if (
                img.size != (W, H)
                or img.mode != "F"
                or "EASE-Grid 2.0 Global" not in tags[34737]
                or tags[42113] != "nan"
                or tags[33922][:2] != (0, 0)
            ):
                raise ValueError("Unexpected GeoTIFF metadata: " + filename)
            grid = (tags[33922][3:5], tags[33550][:2])
            if ref is not None and grid != ref:
                raise ValueError("Layer grid mismatch: " + filename)
            ref = grid
            a = np.array(img, dtype="<f4")
            if not 0 <= np.nanmin(a) <= np.nanmax(a) <= 1:
                raise ValueError("Unexpected range: " + filename)
            layers.append(a)
    return np.stack(layers), ref


def summarize(arr, geo):
    valid = np.isfinite(arr)
    mask = valid.all(axis=0)
    lat = np.abs(np.array(geo["lats"]))
    # Sorted Float64 comparisons match JS Number thresholds, including near-boundary Float32s.
    bins = np.arange(1, 20) / 20
    zone = np.searchsorted([30, 60], lat, side="right")
    counts = []
    for a in arr:
        totals = []
        for j in range(3):
            values = np.sort(a[mask & (zone == j)[:, None]].astype("float64"))
            totals.append(
                [0]
                + (len(values) - np.searchsorted(values, bins, side="left")).tolist()
            )
        counts.append(totals)
    return dict(
        coverage=valid.sum(axis=(1, 2)).tolist(), common=int(mask.sum()), counts=counts
    )


def main():
    archive = (CACHE / "importantcrops.zip").read_bytes()
    if hashlib.md5(archive).hexdigest() != "37a0f647c3ab2fba8e4df4ce912ebe20":
        raise ValueError(
            "Expected importantcrops.zip from DOI 10.5281/zenodo.8407962, v1"
        )
    crops = []
    grid = None
    summary = io.StringIO(newline="")
    rows = csv.writer(summary)
    rows.writerow(
        [
            "作物",
            "数据集名称",
            "文件",
            "时期",
            "情景",
            "有效像元",
            "三图层共同有效像元",
            "参考阈值",
            "达标像元",
            "达标网格面积_km2",
        ]
    )
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for i, (name, cn, latin, alias) in enumerate(CROPS, 1):
            prefix = f"{i:02}_{name}"
            arr, grid = read_group(z, prefix, grid)
            if i == 1:
                geo = geography(grid)
            stats = summarize(arr, geo)
            for k, stage in enumerate(STAGES):
                total = sum(part[12] for part in stats["counts"][k])
                rows.writerow(
                    [
                        cn,
                        name,
                        prefix + stage + ".tif",
                        "2008–2019" if k == 0 else "2050–2061",
                        stage,
                        stats["coverage"][k],
                        stats["common"],
                        0.60,
                        total,
                        round(total * geo["area"], 2),
                    ]
                )
            binary = base64.b64encode(zlib.compress(arr.tobytes(), 6)).decode("ascii")
            crops.append(
                dict(
                    name=name,
                    cn=cn,
                    latin=latin,
                    alias=alias,
                    prefix=prefix,
                    packed=binary,
                    **stats,
                )
            )
    html = (HERE / "index.html").read_text(encoding="utf8")
    for key, content in [
        ("__STYLE__", (HERE / "atlas.css").read_text(encoding="utf8")),
        ("__APP__", (HERE / "atlas.js").read_text(encoding="utf8")),
        ("__GEO__", json.dumps(geo, separators=(",", ":"))),
        ("__CROPS__", json.dumps(crops, ensure_ascii=False, separators=(",", ":"))),
    ]:
        if html.count(key) != 1:
            raise ValueError(key)
        html = html.replace(key, content)
    write(OUT / "crop-atlas.html", html.encode("utf8"))
    write(OUT / "crop-atlas-areas.csv", summary.getvalue().encode("utf-8-sig"))
    print(
        len(crops),
        "crops,",
        len(crops) * 3,
        "layers;",
        (OUT / "crop-atlas.html").stat().st_size,
        "bytes",
    )


if __name__ == "__main__":
    main()
