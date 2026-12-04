# -*- coding: utf-8 -*-
"""Batch VARNA SVG rendering for selected full-length 2D structures."""
import io, json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

JAR = "/root/autodl-tmp/varna/VARNA.jar"
OUT = "/root/autodl-tmp/varna/svg"
TARGETS = "/root/autodl-tmp/varna_targets.jsonl"
SEQFA = "/root/autodl-tmp/rna_full.fasta"

def read_fasta_keys(path, keys):
    out = {}
    name = None; buf = []
    for line in io.open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith(">"):
            if name and name in keys: out[name] = "".join(buf)
            name = line[1:].strip(); buf = []
        elif line: buf.append(line)
    if name and name in keys: out[name] = "".join(buf)
    return out

def render(item, seq):
    name = item["name"]; dbn = item["dbn"]
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:150]
    outp = os.path.join(OUT, safe + ".svg")
    if os.path.exists(outp) and os.path.getsize(outp) > 1000:
        return (name, safe, "skip", 0)
    t0 = time.time()
    cmd = ["java", "-cp", JAR, "fr.orsay.lri.varna.applications.VARNAcmd",
           "-sequenceDBN", seq.strip(), "-structureDBN", dbn.strip(),
           "-o", outp, "-format", "svg", "-resolution", "1.5"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    ok = os.path.exists(outp) and os.path.getsize(outp) > 1000
    return (name, safe, "ok" if ok else "fail", time.time() - t0)

def main():
    os.makedirs(OUT, exist_ok=True)
    targets = [json.loads(l) for l in io.open(TARGETS, encoding="utf-8") if l.strip()]
    names = {t["name"] for t in targets}
    seqs = read_fasta_keys(SEQFA, names)
    print("targets:", len(targets), "seqs:", len(seqs), flush=True)
    done = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(render, t, seqs.get(t["name"], "")) for t in targets if seqs.get(t["name"])]
        for i, f in enumerate(futs, 1):
            try:
                rec = f.result()
                done.append(rec)
                if i % 10 == 0: print(i, rec, flush=True)
            except Exception as e:
                print("ERR", e, flush=True)
    ok = sum(1 for d in done if d[2] in ("ok", "skip"))
    print("rendered_ok:", ok, "of", len(done), flush=True)
    io.open("/root/autodl-tmp/varna/svg_index.jsonl", "w", encoding="utf-8").write(
        "\n".join(json.dumps({"name": n, "svg": s + ".svg"}) for n, s, st, _ in done if st in ("ok", "skip")) + "\n")

if __name__ == "__main__":
    main()
