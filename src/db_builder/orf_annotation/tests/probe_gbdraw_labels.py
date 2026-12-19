"""一次性试验：gbdraw 加不加 --show_labels，SVG 里有没有基因名。"""
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, "/opt/plant_virus_db/plant_virus_db_pipeline/src/db_builder/orf_annotation")
import app  # noqa: E402

GID = sys.argv[1] if len(sys.argv) > 1 else "JN032736.1"

s, gid = app.find_set(GID)
if s is None or not gid:
    print("genome not found"); sys.exit(1)
g = s.genomes[gid]
seq = g.get("seq") or ""
rows = g["rows"]
names = [(r.get("canonical_function") or r.get("verbatim") or "")
         for r in rows]
names = [n for n in names if n]
print("genome:", gid, len(seq), "bp,", len(rows), "ORFs")
print("sample names:", names[:3])

td = tempfile.mkdtemp(prefix="gbtest_")
fa = os.path.join(td, "g.fa")
gff = os.path.join(td, "g.gff3")
with open(fa, "w") as fh:
    fh.write(">%s\n" % gid)
    for i in range(0, len(seq), 70):
        fh.write(seq[i:i + 70] + "\n")
app._write_gff3(rows, gff, gid)

variants = [
    ("plain", []),
    ("labels_all", ["--show_labels", "all"]),
    ("labels_all_font", ["--show_labels", "all", "--label_font_size", "9",
                         "--resolve_overlaps"]),
]
for tag, extra in variants:
    out = os.path.join(td, tag)
    cmd = [app.GBDRAW_BIN, "linear", "--fasta", fa, "--gff", gff,
           "--output", out, "--format", "svg"] + extra
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    svg = out + ".svg"
    if p.returncode != 0 or not os.path.isfile(svg):
        print("%-16s FAILED rc=%s %s" % (tag, p.returncode,
                                         (p.stderr or "")[-200:]))
        continue
    body = open(svg, encoding="utf-8").read()
    texts = re.findall(r">([^<>]{3,60})</text>", body)
    hit = [t for t in texts if any(n[:12] in t for n in names[:40])]
    print("%-16s %7d B  texts=%-4d gene-name-hits=%d  %s"
          % (tag, len(body), len(texts), len(hit), hit[:3]))
