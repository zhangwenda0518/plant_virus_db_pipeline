"""只刷新 species_crosswalk.tsv 的三个标志列（in_vector_db / in_photo_db / in_symptom_db）。

为什么不用 deploy/audit_species_crosswalk.py 全量重建：
  - 全量重建会把 5,177 行变成 5,172 行（394 个旧名消失、389 个新名出现），分母断档；
  - 它依赖引物库，本机找不到时 in_primer_taxonomy 会从 4,799 全部掉成 0（回归）。

这里复用同一个脚本的 bridges / load_photos / load_vector 语义，只改三列，其余列与行序保持
100% 不变。写盘前自动备份。
"""
import csv
import importlib.util
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CW = ROOT / "docs" / "data" / "species_crosswalk.tsv"

spec = importlib.util.spec_from_file_location(
    "asc", ROOT / "deploy" / "audit_species_crosswalk.py")
asc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(asc)

ref = asc.load_ref(ROOT)
# load_vector / load_photos 依赖模块级 ref_species_cache（由 main() 填充）
asc.ref_species_cache = set(ref)
name_map = asc.load_name_map(ROOT)
bridges = asc.canonical_bridges(ref, name_map)
media = asc.load_photos(ROOT, bridges)
vector = asc.load_vector(ROOT, bridges)
print(f"[load] ref_species={len(ref)} photos={len(media['photos'])} "
      f"symptoms={len(media['symptoms'])} vector={len(vector)}")

with open(CW, encoding="utf-8", newline="") as f:
    reader = csv.DictReader(f, delimiter="\t")
    fieldnames = reader.fieldnames
    rows = list(reader)
print(f"[read] {CW.name} rows={len(rows)} cols={len(fieldnames)}")

changed = {"in_vector_db": 0, "in_photo_db": 0, "in_symptom_db": 0}
for r in rows:
    ictv = r["ictv_name"]
    for col, src in (("in_vector_db", vector),
                     ("in_photo_db", media["photos"]),
                     ("in_symptom_db", media["symptoms"])):
        new = 1 if ictv in src else 0
        if int(float(r.get(col) or 0)) != new:
            changed[col] += 1
            r[col] = str(new)

for col in changed:
    print(f"[delta] {col}: {changed[col]} flags flipped; "
          f"total now {sum(1 for r in rows if r[col] == '1')}")

if len(sys.argv) > 1 and sys.argv[1] == "--dry-run":
    print("[dry-run] not written")
    raise SystemExit(0)

bak = CW.with_suffix(".tsv.bak_before_flagrefresh")
shutil.copy2(CW, bak)
with open(CW, "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t",
                       lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
print(f"[write] {CW} (backup: {bak.name})")
