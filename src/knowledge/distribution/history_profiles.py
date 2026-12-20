"""Year marginals for the virus overview. No location-host joins."""

import argparse, csv, json, re, zipfile
from pathlib import Path
from collections import Counter, defaultdict

if __package__:
    from .build import Atlas, DATA, OUT, read, year, load_sra
else:
    from build import Atlas, DATA, OUT, read, year, load_sra


def save(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf8"
    )
    tmp.replace(p)


def main():
    parser = argparse.ArgumentParser()
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--sra-db", type=Path)
    sources.add_argument("--annual", type=Path)
    args = parser.parse_args()
    db = args.sra_db
    annual = args.annual or (OUT / "sra-years.json" if not db else None)
    snapshot = read(annual) if annual and (args.annual or annual.exists()) else {}
    names = read(DATA / "country_names.json")["names"]
    if __package__:
        from .profile_catalog import catalog
    else:
        from profile_catalog import catalog
    directory, entities = catalog(DATA)
    a = Atlas(
        directory,
        read(DATA / "virus_aliases.json"),
        names,
    )
    hosts = defaultdict(lambda: defaultdict(Counter))
    qc = Counter()
    labels = {}
    cross = defaultdict(list)
    classification = {}
    with (DATA / "plant_virus_taxonomy_crosswalk.tsv").open(encoding="utf-8-sig") as f:
        for item in csv.DictReader(f, delimiter=chr(9)):
            classification[item["Species_ICTV"]] = [
                item["ICTV_ID"],
                item["Family"],
                item["Genus"],
            ]
            for tid in set(item["NCBI_Taxids"].split(";")):
                if tid.strip():
                    cross[tid.strip()].append(item)
    rescue = []

    def rows():
        with (DATA / "Plant_Virus_Full.Info.tsv").open(
            encoding="utf-8-sig", newline=""
        ) as f:
            for r in csv.DictReader(f, delimiter="	"):
                label = (r["Species_ICTV"] or r["Species_NCBI"]).strip()
                matches = cross.get(r["Taxid"].strip(), [])
                if len(matches) == 1 and not a.resolve(label):
                    item = matches[0]
                    target = item["Species_ICTV"]
                    if (
                        item["In_strict_baseline"] == "1"
                        and target in a.data
                        and label == r["Species_NCBI"].strip()
                        and label in {v.strip() for v in item["NCBI_Names"].split(";")}
                    ):
                        rescue.append([r["Accession"], label, target])
                        r["Species_ICTV"] = target
                h = " ".join(r["Host"].split())
                labels.setdefault(h.casefold(), h)
                if not r["Collection_Date"].strip():
                    qc["empty_date"] += 1
                elif not year(r["Collection_Date"]):
                    qc["unusable_date"] += 1
                yield r

    a.records(rows(), host_years=hosts)
    notices = read(DATA / "outbreak_context.json")
    a.reports(notices)
    if db:
        load_sra(a, db, DATA / "plant_virus_taxonomy_crosswalk.tsv")
    hist = defaultdict(
        lambda: defaultdict(lambda: [Counter(), Counter(), Counter(), Counter()])
    )
    for name, y, n in snapshot.get("rows", []):
        if name not in a.data or not (y == 0 or 1900 <= y <= 2100) or n < 1:
            raise ValueError((name, y, n))
        hist[name][y][3]["SRA"] += n
    for name, d in a.data.items():
        for _, y, n in d["runs"]:
            hist[name][y][3]["SRA"] += n
        for country, y, n in d["samples"]:
            hist[name][y][0][names.get(country, "?")] += n
        for e in d["events"]:
            hist[name][e["year"]][1][e["source"] or "?"] += 1
        for y, counts in hosts[name].items():
            for k, n in counts.items():
                if k not in (
                    "",
                    "unknown",
                    "na",
                    "n/a",
                    "none",
                    "not available",
                    "not applicable",
                    "missing",
                    "-",
                    "unidentified",
                    "not provided",
                    "unspecified",
                    "null",
                ):
                    hist[name][y][2][labels.get(k, k)] += n
    data = {}
    links = {}
    by_name = {e["i"]: e["s"] for e in entities}
    for name, legacy in [
        ("Miraophiovirus freesiae", "Ophiovirus freesiae"),
        ("Miraophiovirus mirafioriense", "Ophiovirus mirafioriense"),
        ("Miraophiovirus ranunculi", "Ophiovirus ranunculi"),
        ("Mastrevirus croci", "Mastrevirus sp. 'croci'"),
    ]:
        if name in by_name and legacy in by_name:
            links[by_name[legacy]] = [by_name[name], name]
            links[by_name[name]] = [by_name[legacy], legacy]
    seen = set()
    unlinked = []
    for e in entities:
        name = a.resolve(e["i"] or e["n"])
        if not name:
            unlinked.append(e["s"])
            continue
        seen.add(name)
        data[e["s"]] = hist.get(name, {})
    totals = Counter()
    for name, years in hist.items():
        for y, (geo, ev, h, runs) in years.items():
            totals["sra_runs"] += sum(runs.values())
            assert sum(h.values()) <= sum(geo.values())
            totals["sequences"] += sum(geo.values())
            totals["reports"] += sum(ev.values())
            totals["host_labeled"] += sum(h.values())
            if y:
                totals["reports_dated"] += sum(ev.values())
            if name not in seen:
                totals["unlinked_records"] += sum(geo.values()) + sum(ev.values())
    assert (
        totals["sequences"] == a.audit["samples"]
        and totals["reports"] == a.audit["events"]
    )
    if __package__:
        from .botany import resolve
    else:
        from botany import resolve
    archive = {e["s"]: e["catalog_hosts"] for e in entities if e.get("catalog_hosts")}
    for hosts_in_profile in archive.values():
        for h in hosts_in_profile:
            labels.setdefault(h.casefold(), h)
    eligible = {}
    with (DATA / "host_analysis/host_taxonomy.tsv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter=chr(9)):
            h = r["Host"]
            if (
                r["Group"] == "Plant"
                and r["Ambiguous"] == "0"
                and h.casefold() in labels
                and re.fullmatch("[A-Z][a-z-]+ [a-z][a-z-]+", h)
            ):
                eligible[h] = r["Family"]
    with zipfile.ZipFile(DATA.parent / "external/botany/wcvp.zip") as z:
        matched, profiles, ambiguous = resolve(z, eligible)
        edition = "-".join(f"{x:02}" for x in z.getinfo("wcvp_names.csv").date_time[:3])
    tax = {
        labels[h.casefold()]: [pid, profiles[pid]["name"], profiles[pid]["family"]]
        for h, pid in matched.items()
    }
    matched_n = sum(
        n
        for years in data.values()
        for _, _, hs, _ in years.values()
        for h, n in hs.items()
        if h in tax
    )
    folded = {k.casefold(): v for k, v in tax.items()}
    for hs in archive.values():
        for h in hs:
            if h.casefold() in folded:
                tax[h] = folded[h.casefold()]
    paths = [
        [names.get(a.iso.get(label), ""), path]
        for label, path in read(DATA / "visitor_world_paths.json").items()
    ]
    source = {k: v for k, v in snapshot.items() if k != "rows"}
    audit = dict(
        taxid_rescues=rescue,
        stats=a.audit,
        raw_qc=qc,
        totals=totals,
        profiles=len(entities),
        linked=len(data),
        with_records=sum(bool(v) for v in data.values()),
        unlinked=unlinked,
        unmatched_labels=a.missing,
        notice_types=Counter(r["event_type"] for r in notices),
        sra_loaded=bool(db or snapshot),
        sra_meta=source,
        sra_profiles=sum(
            any(row[3] for row in years.values()) for years in data.values()
        ),
        wcvp=dict(
            edition=edition,
            eligible=len(eligible),
            matched=len(tax),
            accepted=len(profiles),
            ambiguous=ambiguous,
            records=matched_n,
        ),
    )
    save(OUT / "profile-history-audit.json", audit)
    save(
        DATA / "virus_pages/history/records.json",
        dict(
            sra=bool(db or snapshot),
            source=source,
            profiles=data,
            classification={
                e["s"]: classification[e["i"]]
                for e in entities
                if e["i"] in classification
            },
            archive=archive,
            moves={
                e["s"]: e["reclassified"] for e in entities if e.get("reclassified")
            },
            links=links,
            tax=tax,
            edition=edition,
            paths=paths,
        ),
    )
    print(
        a.audit,
        qc,
        totals,
        len(entities),
        len(data),
        audit["with_records"],
        sum(a.missing["samples"].values()),
    )


if __name__ == "__main__":
    main()
