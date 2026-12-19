# Numbers ledger

One ledger for every count the platform, the figures and the manuscripts are allowed
to quote.

## Why it exists

The same number used to live in three places and drift apart:

1. hand-written module cards on the front page,
2. per-module JSON snapshots in `data/site/`, each written on a different day,
3. whatever was in a chat log or in somebody's memory.

Reconciling them then became an argument about which copy was right. A number now
has one definition, one computation and one place it is declared, and any consumer
looks it up by id instead of copying a value.

## Files

| Path | Role |
|---|---|
| `metrics/registry.py` | the ledger: every metric with its definition, method and sources |
| `metrics/compute.py` | runs the ledger, writes `data/site/metrics.json` |
| `data/site/metrics.json` | the machine-readable output (values, sources, mtimes, freshness, conflicts) |
| `src/web/site/numbers/index.html` | the human-readable page (`/numbers/` once deployed) |
| `/api/v1/metrics` in `src/knowledge/rag/api_server.py` | the same data over HTTP |

## Three kinds of metric

| kind | meaning | recomputed? |
|---|---|---|
| `computed` | derived from files on disk | every run |
| `frozen` | a human-ratified release figure, with `frozen_at` and a note | no, by design |
| `external` | lives in another system, e.g. a platform card | no; paired with a `computed` twin when one exists |

`frozen` and `external` are not second-class: `ref.nonredundant` is 8,575 because the
release layer is a curated decision, while `ref.clustered` is 8,785 because that is
what the parent file holds right now. Both are true. They are two ids on purpose.

## Paired metrics

`pair` links a card value to its recomputed twin, e.g.

```
seq.genbank_records      213,111   computed from Plant_Virus_Full.Info.tsv
seq.genbank_records.card 213,112   read from the platform card
```

`compute.py` compares the pair and reports a conflict with the absolute and relative
gap. The page shows both values side by side. Nothing is averaged, rounded or
silently picked.

## Running it

```bash
python -m metrics.compute              # write data/site/metrics.json
python -m metrics.compute --only knowledge
python -m metrics.compute --check      # exit 1 while any pair disagrees (use in CI)
```

A metric that throws reports `status: "error"` with the exception and never falls back
to a remembered value. `fresh` turns false when a source file is newer than the run,
so a stale snapshot announces itself instead of pretending to be current.

## Adding a metric

```python
dict(id="primer.species", section="primer", kind="computed",
     label="Species with a primer pair",
     unit="species", compute=_c_primer_species,
     sources=["data/site/primers/primer_reference.tsv"],
     definition="Distinct species names carrying at least one pair.",
     method="nunique over Species.")
```

Rules:

1. `definition` and `method` are mandatory and must be one sentence each. If the
   method cannot be written down, it is not a metric yet.
2. Two numbers that are both true but measure different layers get two ids. Do not
   add a footnote to hide a mismatch.
3. `compute` must read a file; it must not call a network service, and it must not
   read `data/site/metrics.json` (no metric may depend on the ledger itself).
4. Metric ids are stable. Renaming one breaks every figure and page that cites it.

## Consuming it

Figures, cards and answers should cite the id, not the number:

```python
import json
led = json.load(open("data/site/metrics.json", encoding="utf-8"))
value = {m["id"]: m["value"] for m in led["metrics"]}["ref.rna2d_windows"]
```

Over HTTP:

```
GET /api/v1/metrics                       full ledger
GET /api/v1/metrics?id=kb.passages        one metric
GET /api/v1/metrics?section=knowledge     one section
GET /api/v1/metrics?conflicts=1           conflicts only
```

## Deploying

Ship these four paths, then restart the API service:

```
metrics/registry.py
metrics/compute.py
metrics/__init__.py
data/site/metrics.json        # after running compute on the server
src/web/site/numbers/index.html
src/knowledge/rag/api_server.py # serves /api/v1/metrics
```

`/numbers/` is static and needs nothing beyond the existing `src/web/site/` web root. The JSON
endpoint needs the Flask service restarted, since the route is new.

## Known conflicts to settle

Six pairs disagree today. Each one is a decision, not a bug to be patched by hand:

| pair | card | data | what to decide |
|---|---|---|---|
| `seq.genbank_records` | 213,112 | 213,111 | one record off; fix whichever counter is wrong |
| `ref.nonredundant` / `ref.clustered` | 8,575 | 8,785 | different layers, keep both ids, never merge |
| `lamp.sets` | 7,235 | 21,740 | the card is three designs old; needs a refresh |
| `photo.gallery` | 7,273 | 7,820 | the card lags the gallery by 547 photos |
| `quarantine.entries` | 1,954 | 3,658 | card counts a curated subset, data counts every list |
| `taxa.species` | 5,512 | 5,165 | card and platform_stats use different species scopes |
