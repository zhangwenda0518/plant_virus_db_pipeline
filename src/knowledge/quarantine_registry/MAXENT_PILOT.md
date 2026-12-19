# MaxEnt pilot — priority list, preflight, protocol

This is a **preflight + protocol**, not a model result. The local environment has no `elapid` / `rasterio` / `geopandas`, no occurrence coordinate table, and no climate rasters; running a MaxEnt fit would be fabrication. The script therefore selects priority viruses and writes an explicit blocked status.

## Select priority viruses

```bash
python src/knowledge/quarantine_registry/maxent_pilot.py --select-only
```

Output: `out/maxent_priority.tsv` (30 viruses). Ranking: number of entry-level jurisdictions, then countries, then reported GenBank records.

Current top examples:

| Virus | Family | Jurisdictions | Countries | Reports |
|---|---|---:|---:|---:|
| Potyvirus plumpoxi (Plum pox) | Potyviridae | 6 | 32 | 2,747 |
| Pospiviroid fusituberis (PSTVd) | Pospiviroidae | 5 | 31 | 457 |
| Potyvirus vetuberosi (PVV) | Potyviridae | 4 | 30 | 137 |
| Stralarivirus fragariae (SLRSV) | Secoviridae | 4 | 30 | 89 |
| Nepovirus persicae (PRMV) | Secoviridae | 4 | 30 | 6 |

## Preflight

```bash
python src/knowledge/quarantine_registry/maxent_pilot.py --occurrences occ.csv --rasters env/
```

It checks:

- `elapid`, `rasterio`, `geopandas`;
- `occ.csv` with `species,lat,lon`;
- a directory of climate rasters (WorldClim/BCC `.tif`).

Current status: `MAXENT_PILOT_BLOCKED` (missing all three Python packages plus occurrence/raster data). See `out/maxent_status.txt`.

## Protocol (when inputs exist)

1. Choose **20–50** priority viruses from `maxent_priority.tsv`.
2. Occurrences: species, decimal latitude/longitude, source, year; deduplicate and spatially thin (e.g. 10 km) to reduce sampling bias.
3. Climate: one scenario first (e.g. BCC-CSM2-MR ssp245), historical baseline + future periods; same extent/resolution for all species.
4. Background: random points from the accessible area (not the whole globe); report the background definition.
5. Fit MaxEnt with `elapid` (linear/quadratic/hinge features, beta multiplier); use spatial block or buffered cross-validation.
6. Output: binary suitability at a fixed threshold + continuous logistic map; report AUC/partial AUC, occurrence count, spatial thinning, and extrapolation warnings.
7. **Do not** call the output a risk score. It is climate suitability under one scenario; pair it with host distribution, trade pathways, and regulatory status.
8. Publish per-species uncertainty notes and the exact raster/model versions.

## What not to do

- Do not scrape QPD's 13 virus maps or use them as ground truth.
- Do not run MaxEnt on occurrence points without spatial thinning.
- Do not present one GCM/one scenario as a consensus forecast.
- Do not put suitability maps into `/alerts/`; they belong in a separate risk-view page.
