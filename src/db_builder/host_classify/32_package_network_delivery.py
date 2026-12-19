"""Package frozen evidence and an offline, password-free reproduction entry point."""
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import zipfile
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "network_corrected_20261108"
AUDIT = HERE / "network_bridge_audit_20261108"
validation = json.loads((OUT / "independent_validation.json").read_text(encoding="utf-8"))
assert validation["failed"] == 0
shutil.copytree(AUDIT, OUT / "audit", dirs_exist_ok=True,
    ignore=shutil.ignore_patterns("核查报告.md", "bridge_evidence_31.tsv", "bridge_audit_summary.json"))
(OUT / "audit/README.md").write_text(
    "本目录保存原始快照、分类查询响应和来源证据。最终统计、判读和逐条处置见上一级README.md及"
    "all31_bridges_corrected_decisions.tsv；原始源表中的类别不是已确认感染结论。\n",
    encoding="utf-8")
runtime = OUT / "reproduction/src/db_builder/host_classify"
runtime.mkdir(parents=True, exist_ok=True)
for name in ["13_plot_host_taxonomy_clusters.py", "15_plot_two_level_genus_clusters.py",
             "22_correct_and_redraw_network.py"]:
    shutil.copy2(HERE / name, runtime / name)
ref = runtime / "network_audit_20261108"
ref.mkdir(exist_ok=True)
for name in ["ICTV_Master_Species_List_2025_MSL41.v1.xlsx", "VMR_MSL41.v1.20260729.xlsx"]:
    shutil.copy2(HERE / "network_audit_20261108" / name, ref / name)
old = runtime / "network_two_level_20261108"
old.mkdir(exist_ok=True)
shutil.copy2(HERE / "network_two_level_20261108/figure2_plant42_two_levels_bridges.tsv", old)
crosswalk_dir = OUT / "reproduction/data/site"
crosswalk_dir.mkdir(parents=True, exist_ok=True)
shutil.copy2(HERE.parent.parent.parent / "data/site/plant_virus_taxonomy_crosswalk.tsv", crosswalk_dir)
(OUT / "reproduce.py").write_text('''"""Offline redraw: python reproduce.py (writes reproduced/)."""
import importlib.util
from pathlib import Path
root=Path(__file__).resolve().parent
path=root/"reproduction/src/db_builder/host_classify/22_correct_and_redraw_network.py"
spec=importlib.util.spec_from_file_location("audited_network",path)
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.AUDIT=root/"audit"
module.OUT=root/"reproduced"
module.OUT.mkdir(exist_ok=True)
module.main()
''', encoding="utf-8")
packages = ["numpy", "pandas", "matplotlib", "openpyxl"]
versions = {name: importlib.metadata.version(name) for name in packages}
(OUT / "requirements.txt").write_text("\n".join(f"{name}=={version}" for name, version in versions.items()) + "\n", encoding="utf-8")
(OUT / "reproduction/README.md").write_text(
    "离线重绘：在交付包根目录安装requirements.txt中的依赖，运行 python reproduce.py。\n"
    "结果写入reproduced/；不访问网络，不要求SSH密码，也不改服务器源表。\n"
    "audit/保留GenBank和NCBI分类查询快照。第三方来源重新抓取与离线重绘是不同操作。\n",
    encoding="utf-8")
manifest = []
for path in sorted(OUT.rglob("*")):
    if path.is_file() and path.name != "manifest_sha256.tsv" and "__pycache__" not in path.parts and "reproduced" not in path.parts:
        manifest.append(dict(path=path.relative_to(OUT).as_posix(), bytes=path.stat().st_size,
                             sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
pd.DataFrame(manifest).to_csv(OUT / "manifest_sha256.tsv", sep="\t", index=False)
archive = HERE / "network_corrected_20261108.zip"
temp = archive.with_suffix(".tmp")
with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as z:
    for path in sorted(OUT.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and "reproduced" not in path.parts:
            z.write(path, Path(OUT.name) / path.relative_to(OUT))
with zipfile.ZipFile(temp) as z:
    assert z.testzip() is None
temp.replace(archive)
print(json.dumps(dict(files=len(manifest), archive=str(archive.resolve()),
    zip_megabytes=round(archive.stat().st_size / 1024**2, 2),
    zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(), packages=versions),
    ensure_ascii=False, indent=2))
