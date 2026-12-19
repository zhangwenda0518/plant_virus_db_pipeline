"""build_inventory.py

Bulk-build the literature inventory for every gap species, with resumable output.

One JSONL line per species, appended as soon as that species finishes, so an interrupted run
can be resumed without re-querying what is already done. Only the phrase sources (PubMed and
PMC) are queried: Crossref's fuzzy search produced false positives at scale and is left to
the single-species probe when needed.

Output (default ./inventory/):
    inventory.jsonl     one record per species: counts + graded hit lists
    inventory.tsv       flat summary, one row per species (for sorting in Excel/pandas)
    run.log             progress log

Record shape:
    {"ictv_name", "family", "ref_records", "n_S", "n_O", "n_G", "n_oa", "queries",
     "S": [{"doi","title","year","source"}...], "O": [...], "OA": [...]}

Usage:
    python build_inventory.py                      # full gap pool, resumable
    python build_inventory.py --limit 50           # smoke test
    python build_inventory.py --gap symptom        # other gap type
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_literature as P  # noqa: E402

DEFAULT_OUT = Path(__file__).resolve().parent / "inventory"


def load_done(jsonl: Path) -> set[str]:
    done: set[str] = set()
    if not jsonl.exists():
        return done
    with jsonl.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                done.add(json.loads(line)["ictv_name"])
            except Exception:
                continue
    return done


def aggregate(recs: list[dict]) -> dict:
    S, O, G, OA, queries = [], [], [], [], set()
    seen: dict[str, set[str]] = {"S": set(), "O": set(), "G": set(), "OA": set()}

    def add(bucket: list, key: str, rec: dict) -> None:
        k = (rec.get("doi") or rec.get("pmcid") or rec.get("pmid") or rec.get("title") or "")[:120]
        if not k.strip() or k in seen[key]:
            return
        seen[key].add(k)
        bucket.append({"doi": rec.get("doi", ""), "pmcid": rec.get("pmcid", ""),
                       "title": rec.get("title", ""), "year": rec.get("year", ""),
                       "source": rec.get("source", "")})

    for r in recs:
        if r.get("query"):
            queries.add(r["query"])
        kind = r.get("kind")
        if kind in ("S", "O", "G"):
            add({"S": S, "O": O, "G": G}[kind], kind, r)
            if r.get("source") == "pmc":
                add(OA, "OA", r)
    return {"n_S": len(S), "n_O": len(O), "n_G": len(G), "n_oa": len(OA),
            "queries": sorted(queries), "S": S, "O": O, "G": G, "OA": OA}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gap", choices=["photo", "symptom", "vector", "host"], default="photo")
    ap.add_argument("--names", nargs="*", default=None,
                    help="explicit ICTV names; bypasses pool selection (used to patch gaps)")
    ap.add_argument("--limit", type=int, default=0, help="0 = whole pool")
    ap.add_argument("--sample", choices=["all", "top", "random"], default="all")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--pause", type=float, default=0.35, help="seconds between API calls")
    ap.add_argument("--shard", default="0/1",
                    help="i/n: run only every n-th species starting at i. NCBI allows about "
                         "3 requests/s without an API key, so n=3 is the useful ceiling.")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / "inventory.jsonl"
    tsv = out_dir / "inventory.tsv"
    logfh = (out_dir / "run.log").open("a", encoding="utf-8")

    rows = P.load_matrix()
    if args.names:
        want = {n.lower() for n in args.names}
        pool = [r for r in rows if (r.get("ictv_name") or "").lower() in want]
        done = load_done(jsonl)
        todo = [r for r in pool if r["ictv_name"] not in done]
        print(f"[names] requested={len(pool)} todo={len(todo)}")
        with jsonl.open("a", encoding="utf-8") as fh:
            for row in todo:
                recs: list[dict] = []
                P.probe_species(row, recs, per_alias_pause=args.pause, field="ta",
                                sources=("pubmed", "pmc"))
                agg = aggregate(recs)
                rec = {"ictv_name": row["ictv_name"], "family": row.get("family") or "",
                       "ref_records": row.get("ref_records") or 0,
                       "vector_status": row.get("vector_status") or "", **agg}
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                print(f"  + {row['ictv_name']} S={agg['n_S']} O={agg['n_O']} OA={agg['n_oa']}")
        logfh.close()
        return
    pool = P.pick_gap(rows, args.gap, args.limit or 10 ** 9,
                      sample="random" if args.sample == "random" else "top", seed=args.seed)
    if args.sample == "all":
        pool = [r for r in rows if (r.get(f"gap_{args.gap}") or 0) == 1 and (r.get("ref_records") or 0) > 0]
        pool.sort(key=lambda r: r["ictv_name"])
    if args.limit:
        pool = pool[: args.limit]

    try:
        shard_i, shard_n = (int(x) for x in args.shard.split("/"))
    except Exception:
        sys.exit("--shard must look like 0/3")
    if shard_n > 1:
        pool = pool[shard_i::shard_n]

    done = load_done(jsonl)
    todo = [r for r in pool if r["ictv_name"] not in done]
    msg = f"[start] pool={len(pool)} done={len(done)} todo={len(todo)}"
    print(msg)
    logfh.write(msg + "\n")
    logfh.flush()

    t0 = time.time()
    with jsonl.open("a", encoding="utf-8") as fh:
        for i, row in enumerate(todo, 1):
            name = row["ictv_name"]
            recs: list[dict] = []
            try:
                P.probe_species(row, recs, per_alias_pause=args.pause, field="ta",
                                sources=("pubmed", "pmc"))
            except Exception as exc:
                logfh.write(f"[error] {name}: {exc}\n")
                logfh.flush()
                continue
            agg = aggregate(recs)
            rec = {"ictv_name": name, "family": row.get("family") or "",
                   "ref_records": row.get("ref_records") or 0,
                   "vector_status": row.get("vector_status") or "",
                   **agg}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            if i % 25 == 0 or i == len(todo):
                rate = (time.time() - t0) / i
                eta = rate * (len(todo) - i) / 60
                msg = (f"[{i}/{len(todo)}] {name[:44]} S={agg['n_S']} O={agg['n_O']} "
                       f"OA={agg['n_oa']} | {rate:.1f}s/species, ETA {eta:.0f} min")
                print(msg)
                logfh.write(msg + "\n")
                logfh.flush()

    # rebuild the flat summary from the full jsonl (covers resumed runs)
    records = []
    with jsonl.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except Exception:
                    pass
    records.sort(key=lambda r: (-r["n_S"], -r["n_oa"], r["ictv_name"]))
    cols = ["ictv_name", "family", "ref_records", "vector_status", "n_S", "n_O", "n_G", "n_oa",
            "top_S_title", "top_S_doi"]
    with tsv.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in records:
            top = (r.get("S") or [{}])[0]
            fh.write("\t".join([
                r["ictv_name"], r.get("family", ""), str(r.get("ref_records", "")),
                r.get("vector_status", ""), str(r["n_S"]), str(r["n_O"]), str(r["n_G"]),
                str(r["n_oa"]), (top.get("title", "") or "")[:160].replace("\t", " "),
                top.get("doi", "") or top.get("pmcid", ""),
            ]) + "\n")
    msg = f"[done] species={len(records)} -> {tsv}"
    print(msg)
    logfh.write(msg + "\n")
    logfh.close()


if __name__ == "__main__":
    main()
