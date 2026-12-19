# -*- coding: utf-8 -*-
"""Attach WTO ePing SPS documents to the QPD country/region file index.

Inputs
------
data/site/qpd_country_files.json   (from fetch_qpd_country_files.py)
data/site/outbreak_context.json    (ePing notifications from src/knowledge/outbreak_context)
data/site/plant_virus_names.json   (plant-virus whitelist)

For every QPD country/region the script records the matched WTO notifying
member, that member's notification count and up to five recent documents
(plant-virus-linked first). Where QPD hosts no regulation file this gives the
country a WTO-document fallback.

Usage:
    python src/knowledge/quarantine_registry/enrich_qpd_country_wto.py
"""
from __future__ import annotations

import collections
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
FILES = ROOT / "data" / "site" / "qpd_country_files.json"
EVENTS = ROOT / "data" / "site" / "outbreak_context.json"
PLANT = ROOT / "data" / "site" / "plant_virus_names.json"

ALIAS = {
    "usa": "unitedstatesofamerica", "republicofkorea": "republicofkorea", "korea": "republicofkorea",
    "southkorea": "republicofkorea", "russianfederation": "russianfederation", "russia": "russianfederation",
    "islamicrepublicofiran": "iran", "laos": "laopeoplesdemocraticrepublic",
    "republicofmoldova": "moldova", "czechrepublic": "czechia", "turkey": "turkiye",
    "viet nam": "vietnam", "unitedrepublicoftanzania": "tanzania", "eu": "europeanunion",
}


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def main() -> int:
    qpd = json.loads(FILES.read_text(encoding="utf-8"))
    events = json.loads(EVENTS.read_text(encoding="utf-8"))
    plant = set(json.loads(PLANT.read_text(encoding="utf-8"))["names"])

    by_member = collections.defaultdict(list)
    for e in events:
        if e.get("source_id") == "eping" and e.get("country_raw"):
            by_member[e["country_raw"]].append(e)

    def doc(r):
        parts = (r.get("title") or "").split(" · ")
        return {"symbol": parts[0].strip() if parts else "",
                "title": " · ".join(parts[2:]),
                "date": r.get("date") or "",
                "type": parts[1].strip() if len(parts) > 1 else "",
                "url": r.get("source_url") or "",
                "plant": r.get("virus_ictv_name") in plant}

    matched = 0
    for c in qpd["countries"]:
        n = ALIAS.get(norm(c["country"]), norm(c["country"]))
        member = next((m for m in by_member if norm(m) == n or ALIAS.get(norm(m)) == n), "")
        c["wto_member"] = member
        rows = sorted(by_member.get(member, []), key=lambda x: x.get("date") or "", reverse=True)
        c["n_wto"] = len(rows)
        if member:
            matched += 1
        if not rows:
            c["wto_docs"] = []
            continue
        pick = [r for r in rows if r.get("virus_ictv_name") in plant][:5]
        if len(pick) < 5:
            picked = {id(r) for r in pick}
            for r in rows:
                if id(r) in picked:
                    continue
                pick.append(r)
                if len(pick) >= 5:
                    break
        c["wto_docs"] = [doc(r) for r in pick]

    qpd["generated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    qpd["wto_note"] = ("WTO ePing SPS notification documents per notifying member, used as a "
                       "fallback where QPD hosts no regulation file.")
    FILES.write_text(json.dumps(qpd, ensure_ascii=False), encoding="utf-8")
    print("matched WTO members:", matched, "/", len(qpd["countries"]))
    print("countries with QPD file or WTO docs:",
          sum(1 for c in qpd["countries"] if c["files"] or c["wto_docs"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
