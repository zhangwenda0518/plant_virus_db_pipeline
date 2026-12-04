# -*- coding: utf-8 -*-
"""RNAfold full-length folding over the 8,787 reference records. Resumable."""
import io, os, re, json, subprocess
NL = chr(10)

SRC = "/root/autodl-tmp/rna_full.fasta"
OUT = "/root/autodl-tmp/rna_out/full"
os.makedirs(OUT, exist_ok=True)
JSON_F = OUT + "/rnafold_full.json"

def main():
    recs = json.load(io.open(JSON_F, encoding="utf-8")) if os.path.exists(JSON_F) else []
    done = {r["name"] for r in recs}
    blocks = [b for b in io.open(SRC, encoding="utf-8").read().split(">")[1:] if b.strip()]
    todo = []
    for b in blocks:
        lines = b.strip().splitlines()
        if not lines:
            continue
        name = lines[0].strip()
        if name in done:
            continue
        todo.append((name, "".join(lines[1:]).replace("U", "T")))
    print("resume done=%d todo=%d" % (len(done), len(todo)), flush=True)
    BATCH = 20
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        pool = OUT + "/pool_%d.fa" % i
        with io.open(pool, "w", encoding="utf-8") as f:
            for name, seq in chunk:
                note = ""
                if len(seq) > 20000:
                    seq = seq[:5000] + "N" * 20 + seq[-5000:]
                    note = "truncated_10kb_ends"
                f.write(">" + name + "||" + note + NL + seq + NL)
        r = subprocess.run(["RNAfold", "--noPS", "--noLP", "-i", pool],
                           capture_output=True, text=True)
        lines = r.stdout.splitlines()
        j = 0
        while j < len(lines):
            if lines[j].startswith(">"):
                hdr = lines[j][1:].strip()
                name, _, note = hdr.partition("||")
                seq = lines[j + 1].strip() if j + 1 < len(lines) else ""
                dl = lines[j + 2].strip() if j + 2 < len(lines) else ""
                m = re.match(r"^([.()\[\]{}<>]+)\s+\(\s*(-?\d+\.\d+)\s*\)\s*$", dl)
                if m:
                    recs.append({"name": name, "len": len(seq), "mfe": float(m.group(2)),
                                 "dbn": m.group(1), "note": note})
                j += 3
            else:
                j += 1
        os.remove(pool)
        json.dump(recs, io.open(JSON_F, "w"))
        if (i // BATCH) % 10 == 0:
            print("[rnafold] %d/%d" % (len(recs), len(blocks)), flush=True)
    print("RNAFOLD_DONE %d" % len(recs), flush=True)

if __name__ == "__main__":
    main()
