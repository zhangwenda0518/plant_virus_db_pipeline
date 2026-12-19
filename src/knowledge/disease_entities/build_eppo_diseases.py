#!/usr/bin/env python3
"""Build the EPPO disease-entity layer (official disease taxa + virus links).

Accuracy contract
-----------------
* An entity is accepted only when it is an EPPO Global Database taxon whose
  *preferred name* ends with "disease" (case-insensitive).  Nothing is
  inferred from symptoms, and no name is synthesised or back-derived from a
  symptom list.
* A disease<->virus link is written only through one of two verifiable rules:

    name_transformation
        disease name == an official EPPO name of the virus with the trailing
        " virus" replaced by " disease" (case-insensitive, whitespace
        collapsed).  The exact source name is kept in the audit TSV.

    datasheet_reference
        the disease datasheet page explicitly names the virus (EPPO code or a
        scientific name of that virus).

  Anything else is collected as an entity with no link and counted in
  ``unmatched_diseases``.  Candidates that *look* linkable but fail the
  entity test are written to the audit TSV with a rejection note, never into
  the data file.

Why this source (measured 2026-11-03, see EPPO_SCOUT.md)
--------------------------------------------------------
There is no usable bulk download: data.eppo.int/downloads/, /download,
/services and /docs all return 404, the REST API requires an X-Api-Key and
the guessed eppocodes.csv / eplists.zip URLs are 404.  Two public,
server-rendered endpoints do work:

    /ajax/search?k=<CODE>&s=4&m=1&t=0    every name of a taxon (p=true is
                                         the preferred name)
    /ajax/search?k=disease&s=1&m=3&t=0   the disease-name index
    /taxon/<CODE>  /taxon/<CODE>/hosts   HTML for the entity page and hosts

Note: EPPO disease entities do **not** use "D0"-suffixed codes.  They carry
ordinary 5-6 character codes (BSV000 = "Banana streak disease",
CILV00 = "Citrus leprosis disease").  TYLCD0 does not exist (HTTP 404 and a
zero-hit search); TYLCV0's preferred name is "Begomovirus coheni".

Usage
-----
    python src/knowledge/disease_entities/build_eppo_diseases.py
    python src/knowledge/disease_entities/build_eppo_diseases.py --no-cache --delay 1.2
    python src/knowledge/disease_entities/build_eppo_diseases.py --offline   # cache only
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_mod
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent.parent.parent
GALLERY = ROOT / "data" / "site" / "eppo_gallery.json"
OUT_JSON = ROOT / "data" / "site" / "disease_eppo.json"
COPY_JSON = ROOT / "src/knowledge/disease_entities" / "data" / "disease_eppo.json"
AUDIT_TSV = ROOT / "src/knowledge/disease_entities" / "data" / "disease_eppo_audit.tsv"

BASE = "https://gd.eppo.int"
UA = ("plant-virus-db-pipeline/1.0 (academic research; plant virus database "
      "assembly; contact: pipeline@example.org)")
SOURCE = "EPPO Global Database"
CACHE_DIR = Path(tempfile.gettempdir()) / "eppo_gd_cache_v1"

DISEASE_RE = re.compile(r"\bdisease\s*$", re.I)
VIRUS_SUFFIX_RE = re.compile(r"^(.*?)\s+virus\s*$", re.I)


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def norm(name: str) -> str:
    """Casefold + collapse whitespace + drop a trailing period."""
    return re.sub(r"\s+", " ", (name or "").strip().rstrip(".")).casefold()


def html_to_text(raw: str) -> str:
    raw = re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.S | re.I)
    txt = html_mod.unescape(re.sub(r"<[^>]+>", " ", raw))
    return re.sub(r"\s+", " ", txt).strip()


def is_disease(name: str) -> bool:
    return bool(DISEASE_RE.search((name or "").strip()))


def to_disease(name: str):
    """'Tomato yellow leaf curl virus' -> 'Tomato yellow leaf curl disease'."""
    m = VIRUS_SUFFIX_RE.match((name or "").strip())
    if not m or not m.group(1).strip():
        return None
    return f"{m.group(1).strip()} disease"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------
# polite fetcher
# --------------------------------------------------------------------------
class Fetcher:
    def __init__(self, delay: float, use_cache: bool, offline: bool,
                 deadline: float):
        self.delay = max(0.6, delay)
        self.use_cache = use_cache
        self.offline = offline
        self.deadline = deadline
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": UA,
            "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
            "X-Requested-With": "XMLHttpRequest",
        })
        self.failures: list[tuple[str, str]] = []
        self.network_calls = 0
        self.cache_hits = 0

    def _cache_path(self, url: str) -> Path:
        return CACHE_DIR / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".txt")

    def _throttle(self) -> None:
        wait = self.delay - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last = time.time()

    def get(self, url: str, want_json: bool = False):
        cp = self._cache_path(url)
        if self.use_cache and cp.exists():
            self.cache_hits += 1
            body = cp.read_text(encoding="utf-8", errors="replace")
            if want_json:
                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    return None
            return body
        if self.offline or time.time() > self.deadline:
            return None

        backoff = 3.0
        for attempt in range(3):  # 1 try + 2 retries
            self._throttle()
            try:
                self.network_calls += 1
                r = self.session.get(url, timeout=40, allow_redirects=True)
                if r.status_code == 200:
                    body = r.text
                    if self.use_cache:
                        try:
                            cp.parent.mkdir(parents=True, exist_ok=True)
                            cp.write_text(body, encoding="utf-8")
                        except OSError:
                            pass
                    if want_json:
                        try:
                            return r.json()
                        except ValueError:
                            return None
                    return body
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(30 if r.status_code == 429 else backoff)
                    backoff *= 2.5
                    continue
                self.failures.append((url, f"HTTP {r.status_code}"))
                return None
            except requests.RequestException as exc:
                time.sleep(backoff)
                backoff *= 2.5
                self.failures.append((url, type(exc).__name__))
        return None

    # ---- EPPO endpoints ---------------------------------------------------
    def taxon_names(self, code: str):
        """Every name of a taxon, via the public search endpoint."""
        url = f"{BASE}/ajax/search?k={code}&s=4&m=1&t=0"
        data = self.get(url, want_json=True)
        if not isinstance(data, list):
            return None
        rows = [r for r in data if str(r.get("e", "")).upper() == code.upper()
                and r.get("f")]
        return rows or None

    def disease_index(self):
        url = f"{BASE}/ajax/search?k=disease&s=1&m=3&t=0"
        data = self.get(url, want_json=True)
        if not isinstance(data, list):
            return {}
        idx: dict[str, str] = {}
        for r in data:
            name, code = r.get("f"), str(r.get("e", "")).upper()
            if not name or not code or not is_disease(name):
                continue
            idx.setdefault(norm(name), code)
        return idx

    def taxon_page(self, code: str):
        return self.get(f"{BASE}/taxon/{code}")

    def hosts(self, code: str):
        raw = self.get(f"{BASE}/taxon/{code}/hosts")
        if not raw:
            return []
        out, seen = [], set()
        for m in re.finditer(
                r'<a[^>]+href="/taxon/([A-Z0-9]{5,6})"[^>]*>(.*?)</a>',
                raw, re.S | re.I):
            hcode = m.group(1).upper()
            label = html_to_text(m.group(2))
            if not label or hcode == code or hcode.startswith("1"):
                continue
            if hcode in seen:
                continue
            seen.add(hcode)
            out.append(label)
        return out

    def datasheet_text(self, code: str) -> str:
        raw = self.get(f"{BASE}/taxon/{code}/datasheet")
        return html_to_text(raw) if raw else ""


def preferred_of(rows) -> str:
    for r in rows or []:
        if r.get("p"):
            return (r.get("f") or "").strip()
    return (rows[0].get("f") or "").strip() if rows else ""


def scientific_names(rows) -> list[str]:
    return [r["f"].strip() for r in rows or []
            if str(r.get("l", "")).lower() == "scientific" and r.get("f")]


# --------------------------------------------------------------------------
# main build
# --------------------------------------------------------------------------
def load_viruses() -> dict[str, list[str]]:
    data = json.loads(GALLERY.read_text(encoding="utf-8"))
    out: dict[str, list[str]] = {}
    for row in data:
        code = (row.get("code") or "").strip().upper()
        if not code:
            continue
        for key in ("virus_latin", "virus", "virus_ictv"):
            name = (row.get(key) or "").strip()
            if name and name not in out.setdefault(code, []):
                out[code].append(name)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build EPPO disease-entity layer")
    ap.add_argument("--delay", type=float, default=1.05,
                    help="seconds between HTTP requests (default 1.05)")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--offline", action="store_true",
                    help="no network; reuse the on-disk cache only")
    ap.add_argument("--max-seconds", type=float, default=300.0,
                    help="network time budget for the whole run")
    args = ap.parse_args(argv)

    started = time.time()
    fetcher = Fetcher(args.delay, not args.no_cache, args.offline,
                      started + args.max_seconds)

    viruses = load_viruses()
    print(f"[1/4] gallery viruses: {len(viruses)} codes")

    index = fetcher.disease_index()
    print(f"[2/4] EPPO disease-name index: {len(index)} names ending in 'disease'")

    # ---- step 3: resolve every virus code to its official names ----------
    resolved: dict[str, dict] = {}
    for i, (code, gallery_names) in enumerate(sorted(viruses.items()), 1):
        rows = fetcher.taxon_names(code)
        resolved[code] = {
            "preferred": preferred_of(rows),
            "scientific": scientific_names(rows),
            "gallery": gallery_names,
            "ok": bool(rows),
        }
        if i % 25 == 0 or i == len(viruses):
            print(f"      names resolved {i}/{len(viruses)}")

    # ---- step 4: collect disease entities and links ----------------------
    diseases: dict[str, dict] = {}
    audit: list[dict] = []
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rejected = 0

    def ensure_entity(code: str, name: str) -> dict:
        ent = diseases.get(code)
        if ent is None:
            ent = {
                "disease_name": name,
                "eppo_code": code,
                "eppo_url": f"{BASE}/taxon/{code}",
                "virus_links": [],
                "host_crops": [],
                "source": SOURCE,
                "fetched_at": fetched_at,
            }
            diseases[code] = ent
        return ent

    def add_link(ent: dict, virus_name: str, virus_code: str, rule: str,
                 basis: str, note: str) -> bool:
        vname = norm(virus_name)
        if any(norm(l["virus_name"]) == vname and
               l["virus_eppo_code"] == virus_code for l in ent["virus_links"]):
            return False
        ent["virus_links"].append({
            "virus_name": virus_name,
            "virus_eppo_code": virus_code,
            "match_rule": rule,
        })
        audit.append({
            "disease_name": ent["disease_name"],
            "disease_eppo_code": ent["eppo_code"],
            "virus_name": virus_name,
            "virus_eppo_code": virus_code,
            "match_rule": rule,
            "basis_name": basis,
            "note": note,
        })
        return True

    # 4a. entity set = official disease index + any resolved taxon whose own
    #     preferred name is a disease.  Preferred name is re-checked against
    #     EPPO for every candidate; nothing else is admitted.
    candidates = set(index.values())
    candidates.update(c for c, r in resolved.items() if is_disease(r["preferred"]))
    checked = 0
    for i, dcode in enumerate(sorted(candidates), 1):
        rec = resolved.get(dcode)
        if rec is not None:
            pref = rec["preferred"]
        else:
            pref = preferred_of(fetcher.taxon_names(dcode))
        checked += 1
        if pref and is_disease(pref):
            ensure_entity(dcode, pref)
        if i % 10 == 0 or i == len(candidates):
            print(f"      disease candidates checked {i}/{len(candidates)} "
                  f"({len(diseases)} entities)")

    # 4b. rule i - name_transformation ------------------------------------
    for dcode, ent in sorted(diseases.items()):
        for vcode, vrec in sorted(resolved.items()):
            for name in [*vrec["gallery"], *vrec["scientific"]]:
                cand = to_disease(name)
                if cand and norm(cand) == norm(ent["disease_name"]):
                    add_link(ent, name, vcode, "name_transformation", name,
                             "same EPPO taxon"
                             if vcode == dcode else "transformed virus name")
                    break

    # 4c. rule ii - datasheet_reference (disease page names the virus) -----
    for dcode, ent in sorted(diseases.items()):
        if ent["virus_links"]:
            continue
        text = norm(fetcher.datasheet_text(dcode))
        if not text:
            continue
        for vcode, vrec in sorted(resolved.items()):
            if vcode == dcode:
                continue        # the taxon's own code is on its own page
            vnames = [n for n in [*vrec["gallery"], *vrec["scientific"]]
                      if len(n) >= 10]
            if vcode.lower() in text or any(norm(n) in text for n in vnames):
                add_link(ent,
                         vrec["gallery"][0] if vrec["gallery"] else vcode,
                         vcode, "datasheet_reference", vcode,
                         "disease datasheet names the virus")
                break

    # 4d. one audit row per entity that stayed unlinked -------------------
    for dcode, ent in sorted(diseases.items()):
        if ent["virus_links"]:
            continue
        audit.append({
            "disease_name": ent["disease_name"],
            "disease_eppo_code": dcode,
            "virus_name": "", "virus_eppo_code": "", "match_rule": "",
            "basis_name": "",
            "note": "entity accepted (preferred name ends with 'disease'); "
                    "no rule-i / rule-ii link",
        })

    # 4e. rejected rule-i candidates (audit only, never in the data file) --
    for vcode, vrec in sorted(resolved.items()):
        for name in [*vrec["gallery"], *vrec["scientific"]]:
            cand = to_disease(name)
            if not cand:
                continue
            dcode = index.get(norm(cand))
            if not dcode:
                continue
            pref = (resolved.get(dcode) or {}).get("preferred") or ""
            if not pref:
                pref = preferred_of(fetcher.taxon_names(dcode))
            if is_disease(pref) and norm(pref) == norm(cand):
                continue        # a genuine link, already handled in 4b
            rejected += 1
            audit.append({
                "disease_name": cand,
                "disease_eppo_code": dcode,
                "virus_name": name,
                "virus_eppo_code": vcode,
                "match_rule": "",
                "basis_name": name,
                "note": (f"rejected: EPPO preferred name is '{pref}', "
                         f"not a disease entity"),
            })
            break

    # ---- hosts -----------------------------------------------------------
    for dcode, ent in sorted(diseases.items()):
        if time.time() > fetcher.deadline:
            break
        ent["host_crops"] = fetcher.hosts(dcode)

    # ---- assemble --------------------------------------------------------
    out_diseases = sorted(diseases.values(), key=lambda d: d["disease_name"])
    links = sum(len(d["virus_links"]) for d in out_diseases)
    by_rule = {"name_transformation": 0, "datasheet_reference": 0}
    for d in out_diseases:
        for l in d["virus_links"]:
            by_rule[l["match_rule"]] = by_rule.get(l["match_rule"], 0) + 1

    stats = {
        "diseases": len(out_diseases),
        "virus_links": links,
        "matched_by_rule_i": by_rule.get("name_transformation", 0),
        "matched_by_rule_ii": by_rule.get("datasheet_reference", 0),
        "unmatched_diseases": sum(1 for d in out_diseases if not d["virus_links"]),
    }
    payload = {
        "generated": fetched_at,
        "source": SOURCE,
        "stats": stats,
        "diseases": out_diseases,
        "diagnostics": {
            "virus_codes_input": len(viruses),
            "virus_names_resolved": sum(1 for r in resolved.values() if r["ok"]),
            "disease_index_names": len(index),
            "disease_candidates_checked": checked,
            "rule_i_candidates_rejected": rejected,
            "http_requests": fetcher.network_calls,
            "cache_hits": fetcher.cache_hits,
            "http_failures": len(fetcher.failures),
            "elapsed_s": round(time.time() - started, 1),
        },
    }

    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    atomic_write(OUT_JSON, text + "\n")
    atomic_write(COPY_JSON, text + "\n")

    cols = ["disease_name", "disease_eppo_code", "virus_name",
            "virus_eppo_code", "match_rule", "basis_name", "note"]
    lines = ["\t".join(cols)]
    for row in audit[:200]:
        lines.append("\t".join(str(row.get(c, "")).replace("\t", " ")
                               .replace("\n", " ") for c in cols))
    atomic_write(AUDIT_TSV, "\n".join(lines) + "\n")

    print("[4/4] written:")
    print("      ", OUT_JSON)
    print("      ", COPY_JSON)
    print("      ", AUDIT_TSV)
    print("stats:", json.dumps(stats, ensure_ascii=False))
    print("diagnostics:", json.dumps(payload["diagnostics"], ensure_ascii=False))
    if fetcher.failures:
        print("first failures:", fetcher.failures[:3], file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
