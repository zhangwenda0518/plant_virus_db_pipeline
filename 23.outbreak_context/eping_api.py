# -*- coding: utf-8 -*-
"""WTO ePing SPS notifications — official REST API adapter.

API:   GET https://api.wto.org/eping/notifications/search
Auth:  Ocp-Apim-Subscription-Key header (free key from apiportal.wto.org).
Docs:  https://apiportal.wto.org/api-details#api=eping

The WTO notification stream covers animal health and food safety as well, so a
row is kept only when the subject names plant-health subject matter (and is
not clearly animal-side), or a pest name matches the shared lookup table used
by the other adapters (normalize.match_pest).

With no API key configured this module is inert: run() returns [] and the
source stays link-only in the pipeline.
"""
from __future__ import annotations

import json as _json
import os as _os
import re as _re

from adapters import _ev, fetch, SOURCES_BY_ID
from normalize import match_pest

_PLANT_KEYWORDS = _re.compile(
    r"\bplant\b|\bseeds?\b|\bnursery|phytosanitary|planting material|"
    r"propagative|\bornamental\b|tomato|potato|pepper|fruit|vegetable|grain|cereal",
    _re.I,
)
_DROPPED = _re.compile(
    r"animal|beef|pork|poultry|dairy|bovine|swine|porcine|avian|aquatic|fish|"
    r"feed additive|veterinary|apiary|honey",
    _re.I,
)


def run(api_key=None, max_pages=40, page_size=100, **kwargs):
    key = api_key or _os.environ.get("WTO_API_KEY") or ""
    if not key:
        print("  ePing SPS: no API key (--wto-key / WTO_API_KEY); skipping "
              "(free key at apiportal.wto.org)")
        return []
    source = SOURCES_BY_ID["eping"]
    events = []
    scanned = kept = 0
    page = 1
    while page <= max_pages:
        url = ("https://api.wto.org/eping/notifications/search"
               "?language=1&page=%d&limit=%d" % (page, page_size))
        try:
            raw = fetch(url, headers={
                "Ocp-Apim-Subscription-Key": key,
                "Accept": "application/json",
            })
        except Exception as exc:
            print("  ePing page %d failed: %s" % (page, exc))
            break
        try:
            data = _json.loads(raw)
        except ValueError:
            print("  ePing page %d returned non-JSON "
                  "(key invalid or endpoint changed): %s" % (page, raw[:160]))
            break
        items = data.get("items") or data.get("notifications") or data.get("value") or []
        if not items:
            break
        for it in items:
            scanned += 1
            title = " | ".join(x for x in (
                it.get("title") or it.get("subject") or "",
                it.get("symbol") or "",
            ) if x) or "SPS notification"
            body = " ".join(str(it.get(k) or "") for k in (
                "description", "summary", "content", "measures", "text",
                "title", "subject", "symbol",
            ))
            hay = title + " " + body
            if _DROPPED.search(hay) and not _PLANT_KEYWORDS.search(hay):
                continue
            if not (_PLANT_KEYWORDS.search(hay) or match_pest(hay)[1]):
                continue
            kept += 1
            events.append(_ev(
                "eping",
                source_record_id="eping:%s" % (
                    it.get("id") or it.get("notificationId")
                    or it.get("symbol") or scanned
                ),
                source_url=it.get("url") or it.get("link") or source["homepage"],
                title=title[:300],
                summary=body[:1200],
                pest_name_raw=it.get("pest") or "",
                country_raw=it.get("notifyingMember") or it.get("member") or "",
                country_iso3=it.get("notifyingMemberCode") or "",
                event_type="regulatory",
                status="unknown",
                official=1,
                category="eping_sps",
                date_published=str(it.get("distributionDate")
                                   or it.get("dateNotified") or "")[:10],
                lang="en",
            ))
        if len(items) < page_size:
            break
        page += 1
    print("  ePing SPS: scanned %d, kept %d" % (scanned, kept))
    return events
