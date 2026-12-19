"""knowledge_gain.py

Count what the literature pass actually added to the database, in three currencies: viruses
with new evidence, virus-host associations that are not already in the reference table, and
symptom statements (a field the reference table does not have at all).

Host names are checked against the hosts already recorded in Plant_Virus_Ref.Info.tsv. A name
the table has never seen is reported separately rather than counted as new: laboratory systems
(Nicotiana benthamiana, Agrobacterium) and spelling variants would otherwise inflate the total.
A host is only counted for a virus when the two are named in the same sentence, which is the
closest thing to an explicit association a regex can establish.

Usage:
    python knowledge_gain.py
    python knowledge_gain.py --tsv knowledge_gain.tsv
"""

from __future__ import annotations

import argparse
import collections
import csv
import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_gapfill as EX  # noqa: E402

HERE = Path(__file__).resolve().parent
REF = HERE.parent.parent.parent / "data" / "site" / "Plant_Virus_Ref.Info.tsv"

# Plants that are almost always the experimental host in a molecular paper, not the host of
# record for the virus.
LAB_SYSTEMS = {
    "nicotiana benthamiana", "nicotiana tabacum", "nicotiana glutinosa", "nicotiana",
    "arabidopsis thaliana", "agrobacterium tumefaciens", "agrobacterium",
    "escherichia coli", "saccharomyces cerevisiae", "solanum lycopersicum",
}


def load_results() -> list[dict]:
    best: dict[str, dict] = {}
    files = glob.glob(str(HERE / "fetch_results_part*.jsonl"))
    for extra in ("fetch_results.jsonl", "fetch_results_retry.jsonl"):
        p = HERE / extra
        if p.exists():
            files.append(p)
    for f in files:
        for line in Path(f).read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            key = r.get("key") or r.get("query") or str(len(best))
            if key not in best or r.get("status") == "completed":
                best[key] = r
    return list(best.values())


def load_reference() -> tuple[set[str], set[tuple[str, str]]]:
    hosts: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    if not REF.exists():
        return hosts, pairs
    with REF.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            host = (row.get("Host") or "").strip()
            sp = (row.get("Species_ICTV") or "").strip()
            if host:
                hosts.add(host.lower())
            if host and sp:
                pairs.add((sp.lower(), host.lower()))
    return hosts, pairs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", default="")
    ap.add_argument("--symptom-tsv", default="symptom_named.tsv",
                    help="where to write symptom sentences that name the virus")
    args = ap.parse_args()

    rows = [r for r in load_results()
            if r.get("status") == "completed" and r.get("body_path")
            and r.get("source") != "metadata_only"]
    ref_hosts, ref_pairs = load_reference()
    print(f"papers with full text : {len(rows)}")
    print(f"reference hosts known : {len(ref_hosts)}")

    new_pairs: set[tuple[str, str]] = set()
    seen_pairs: set[tuple[str, str]] = set()
    unknown_hosts: collections.Counter = collections.Counter()
    virus_hosts: dict[str, set[str]] = collections.defaultdict(set)
    virus_sym: collections.Counter = collections.Counter()
    virus_sym_named: collections.Counter = collections.Counter()
    virus_fig: collections.Counter = collections.Counter()
    host_pairs_detail: list[tuple[str, str, str]] = []
    sym_rows: list[tuple[str, str, str]] = []

    for r in rows:
        body = Path(r["body_path"])
        if not body.exists():
            continue
        name = r["ictv_name"]
        ext = EX.extract(body, name, None)
        if ext["symptom_figures"]:
            virus_fig[name] += len(ext["symptom_figures"])
        for s in ext["symptom_sentences"]:
            virus_sym[name] += 1
            if s.get("virus_named"):
                virus_sym_named[name] += 1
                sym_rows.append((name, s["sentence"], r.get("query", "")))
        for h in ext["host_candidates"]:
            host = h["name"].strip()
            low = host.lower()
            if not host or len(host) < 5:
                continue
            if low in LAB_SYSTEMS:
                continue
            # A host mentioned three paragraphs away from the virus is not an association.
            # Requiring the same sentence is what stops one review article from donating
            # every plant it names to every virus it mentions.
            if not h.get("same_sentence_as_virus"):
                continue
            if low not in ref_hosts:
                unknown_hosts[host] += 1
                continue
            pair = (name, host)
            seen_pairs.add(pair)
            virus_hosts[name].add(host)
            if (name.lower(), low) not in ref_pairs:
                new_pairs.add(pair)
                host_pairs_detail.append((name, host, r.get("query", "")))

    with_sym = {v for v, n in virus_sym_named.items() if n > 0}
    with_host = set(virus_hosts)
    with_fig = set(virus_fig)
    touched = with_sym | with_host | with_fig

    print(f"\nvirus species with any new evidence : {len(touched)}")
    print(f"  with a symptom statement          : {len(with_sym)}")
    print(f"  with a host association           : {len(with_host)}")
    print(f"  with a candidate figure           : {len(with_fig)}")

    print(f"\nnew virus-host pairs (not in reference) : {len(new_pairs)}")
    print(f"  distinct viruses involved             : {len({p[0] for p in new_pairs})}")
    print(f"  distinct hosts involved               : {len({p[1] for p in new_pairs})}")
    print(f"host names outside the reference list   : {len(unknown_hosts)} "
          f"({sum(unknown_hosts.values())} mentions)")

    print(f"\nsymptom statements : {sum(virus_sym.values())} "
          f"(virus named in the sentence: {sum(virus_sym_named.values())})")

    print("\ntop viruses by new host pairs:")
    cnt = collections.Counter(p[0] for p in new_pairs)
    for name, n in cnt.most_common(8):
        print(f"  {n:3d}  {name}")

    if args.symptom_tsv:
        sp = HERE / args.symptom_tsv
        with sp.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["virus", "sentence", "doi"])
            for row in sorted(set(sym_rows)):
                w.writerow(list(row))
        print(f"wrote {sp.name}  ({len(set(sym_rows))} sentences)")

    if args.tsv:
        out = HERE / args.tsv
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["virus", "host", "doi", "status"])
            for name, host, doi in sorted(set(host_pairs_detail)):
                w.writerow([name, host, doi, "new_pair"])
        print(f"\nwrote {out.name}")


if __name__ == "__main__":
    main()
