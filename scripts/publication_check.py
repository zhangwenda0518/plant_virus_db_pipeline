"""Read-only inventory of the local editorial candidate; never edits source datasets.

--write creates a versioned aggregate receipt, not a public data release.
Without --write, fail on receipt or displayed-count drift. --strict also
rejects unpaired resources and stale previous-build metadata.
"""
import argparse
from collections import Counter
from hashlib import file_digest, sha256
import json
import os
import re
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"
DATA = ROOT / "data" / "site"
EDITION = "2026-12-17-rc2"
OUT = DOCS / "release" / EDITION


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(content.encode("utf-8"))
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def compare(a, b):
    return bool(a) and a == b and len(a) == len(set(a)) and "" not in a


def inspect(data=DATA):
    files, blocked, tables = {}, [], {}

    def account(name):
        path = data / name
        with path.open("rb") as f:
            files[name] = {"sha256": file_digest(f, "sha256").hexdigest(),
                           "bytes": path.stat().st_size}
        return path

    for key in ("Ref", "Ref.nr", "Ref.species_rep", "Full"):
        stem = "Plant_Virus_" + key
        f, t = stem + ".fasta", stem + ".Info.tsv"
        with account(f).open("rb") as src:
            ids = [line[1:].split(maxsplit=1)[0].decode("utf-8")
                   for line in src if line.startswith(b">")]
        rows, labels, taxids = [], set(), set()
        with account(t).open(encoding="utf-8-sig") as src:
            fields = next(src).rstrip("\n").split("\t")
            ix = [fields.index(name) for name in ("Accession", "Species_ICTV", "Taxid")]
            for i, line in enumerate(src, 2):
                row = line.rstrip("\n").split("\t")
                if len(row) != len(fields):
                    raise ValueError(f"{t}:{i}: inconsistent field count")
                rows.append(row[ix[0]])
                labels.add(row[ix[1]])
                taxids.add(row[ix[2]])
        match = compare(ids, rows)
        if not match:
            blocked.append(key + ": exact ordered identifier check failed")
        tables[key] = dict(headers=len(ids), rows=len(rows), columns=len(fields),
                           species_labels=len(labels - {""}), taxids=len(taxids - {""}),
                           ordered_unique_id_match=match)
    mapping = "Plant_Virus_Ref.accession_map.tsv"
    with account(mapping).open("rb") as f:
        mapped = sum(1 for line in f) - 1
    if mapped != tables["Ref"]["headers"]:
        blocked.append("Prior accession map: different number of rows from parent")
    audit = json.loads(account("Plant_Virus_Ref.nr.audit.json").read_text(encoding="utf8"))
    if (audit["records_in"], audit["records_out"]) != (tables["Ref"]["headers"], tables["Ref.nr"]["headers"]):
        blocked.append("Prior duplicate audit: different input/output counts")
    prev = dict(line.split("=", 1) for line in account("DATA_VERSION").read_text(encoding="utf8").splitlines()
                if line and not line.startswith("#") and "=" in line)
    if any(prev.get(k) != str(tables[n][col]) for k, n, col in [
            ("REF_NR_RECORDS", "Ref.nr", "headers"), ("CLUSTER_COUNT", "Ref", "headers"),
            ("RECORDS_PLANT", "Full", "rows")]):
        blocked.append("DATA_VERSION: earlier pipeline stamp, not this candidate")
    cov = json.loads(account("coverage_matrix.json").read_text(encoding="utf8"))
    cs = json.loads(account("coverage_summary.json").read_text(encoding="utf8"))
    ev = json.loads(account("evidence.json").read_text(encoding="utf8"))
    es = json.loads(account("evidence_summary.json").read_text(encoding="utf8"))
    states = dict(sorted(Counter(x["status"] for x in ev).items()))
    if not cov or len(cov) != cs["species_total"]:
        raise ValueError("coverage count mismatch")
    if not ev or len(ev) != es["total"] or states != es["by_status"] or len({x["id"] for x in ev}) != len(ev):
        raise ValueError("evidence count, state or identifier mismatch")
    linked = sum(any(str(x.get(k) or "").strip() for k in ("source_url", "doi", "pmid")) for x in ev)
    return dict(edition=EDITION, scope="Local editorial inventory, not a released dataset",
                previous_pipeline_stamp=prev["VERSION"], tables=tables, map_rows=mapped,
                coverage=dict(entries=len(cov), plant_scope=cs["plant_scope_true"], generated=cs["generated_at"]),
                evidence=dict(entries=len(ev), by_status=states, source_field_present=linked,
                              generated=es["generated_at"], beta=es["beta"]),
                exclusions=blocked, files=files)


def gallery_receipt():
    """Count fields, never infer redistribution permission from text presence."""
    raw = (DATA / "unified_gallery.json").read_bytes()
    records = json.loads(raw)
    def row(source, subset):
        notices = [str(r.get("license") or "").strip() for r in subset]
        return [source, len(subset), sum(bool(str(r.get("doi") or "").strip()) for r in subset),
                notices.count(""), notices.count("no reuse licence found"),
                sum(v not in ("", "no reuse licence found") for v in notices)]
    rows = [["source", "records", "doi_field", "blank_license", "no_reuse_licence_found",
             "other_license_text_not_verified"]]
    for src in sorted({x["source"] for x in records}):
        rows.append(row(src, [x for x in records if x["source"] == src]))
    rows.append(row("TOTAL", records))
    return {"gallery.tsv": "".join("\t".join(map(str,r))+"\n" for r in rows),
            "gallery-source.sha256": sha256(raw).hexdigest()+"  unified_gallery.json\n"}


def documents(m):
    receipt = json.dumps(m, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    rows = ["edition\tlayer\tunit\tvalue"]
    for key, item in m["tables"].items():
        for unit, n in item.items():
            if type(n) is int:
                rows.append(f"{EDITION}\t{key}\t{unit}\t{n}")
    for layer in ("coverage", "evidence"):
        for unit, n in m[layer].items():
            if type(n) is int:
                rows.append(f"{EDITION}\t{layer}\t{unit}\t{n}")
    for unit, n in m["evidence"]["by_status"].items():
        rows.append(f"{EDITION}\tevidence.status\t{unit}\t{n}")
    artifacts = {"manifest.json": receipt, "counts.tsv": "\n".join(rows) + "\n"}
    artifacts["SHA256SUMS.txt"] = "".join(f"{sha256(v.encode()).hexdigest()}  {k}\n" for k,v in artifacts.items())
    return artifacts


def ledger_evidence_matches(html, count):
    # The scoped count belongs to the inventory, not the general help page.
    cells = re.findall(r'<tr data-field="evidence_entries">(.*?)</tr>', html, re.S)
    return len(cells) == 1 and cells[0].rstrip().endswith(f'<td>{count:,}</td>')


def check_copy(m):
    nr = m["tables"]["Ref.nr"]
    failures = []
    expected = {
        "index.html": [nr["headers"]],
        "numbers.html": [nr["headers"], nr["taxids"], nr["species_labels"], m["coverage"]["entries"]],
        "coverage/index.html": [m["coverage"]["entries"], m["coverage"]["plant_scope"]],
        "help/index.html": [nr["headers"]],
        "download.html": [nr["headers"], m["tables"]["Full"]["headers"], m["tables"]["Full"]["rows"]],
    }
    for file, counts in expected.items():
        text = (DOCS / file).read_text(encoding="utf8")
        if file == "numbers.html" and not ledger_evidence_matches(text, m["evidence"]["entries"]):
            failures.append("numbers.html: inconsistent or missing evidence_entries row")
        for n in counts:
            if f"{n:,}" not in text:
                failures.append(f"{file}: missing {n:,}")
        if file == "download.html" and 'href="data/Plant_Virus_Ref.accession_map.tsv"' in text:
            failures.append("download.html: previous-build mapping must not be advertised")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    m = inspect()
    artifacts = {**documents(m), **gallery_receipt()}
    errors = check_copy(m)
    if not args.write:
        from publication_channels import check as check_channels
        errors.extend(check_channels(DOCS, EDITION))
    for name, content in artifacts.items():
        p = OUT / name
        if p.exists() and p.read_bytes() != content.encode():
            errors.append(f"{name} changed: use a new edition instead of overwriting")
        elif not p.exists() and not args.write:
            errors.append(f"{name} missing")
    if args.write and not errors:
        for name, content in artifacts.items():
            if not (OUT / name).exists():
                atomic(OUT / name, content)
    for msg in errors:
        print("ERROR:", msg)
    holds = list(m["exclusions"])
    platform = json.loads((DATA / "platform_stats.json").read_text(encoding="utf8"))
    meta = json.loads((DATA / "global_search_index.json").read_text(encoding="utf8"))["meta"]
    sizes = re.fullmatch(r"(\d+) rows, (\d+) unresolved", meta["sources"]["full_info"])
    if (not sizes or meta["generated"] != platform["generated"]
            or int(sizes[1]) != m["tables"]["Full"]["rows"]
            or int(sizes[1]) - int(sizes[2]) != platform["stats"]["full_sequences"]):
        holds.append("Search index totals or build dates do not reconcile")
    else:
        print("Index:", sizes[1], "rows less", sizes[2], "unresolved =", platform["stats"]["full_sequences"])
    for msg in holds:
        print("HOLD:", msg)
    if errors or (args.strict and holds):
        return 1
    print("PASS: editorial inventory only", EDITION, len(m["files"]), "source files plus gallery")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
