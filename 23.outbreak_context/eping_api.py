# -*- coding: utf-8 -*-
"""WTO ePing SPS notifications — official REST API adapter.

API:   GET https://api.wto.org/eping/notifications/search
Auth:  Ocp-Apim-Subscription-Key header (free key from apiportal.wto.org).
Docs:  https://apiportal.wto.org/api-details#api=eping

The WTO notification stream covers animal health and food safety as well, so a
row is kept only when the subject names plant-health subject matter (and is
not clearly animal-side), or a pest name matches the shared lookup table used
by the other adapters (normalize.match_pest).

Pages are fetched in parallel batches (the product allows 10 calls/second);
processing stays single-threaded so output order and the date cutoff stay
deterministic. With no API key configured this module is inert: run() returns
[] and the source stays link-only in the pipeline.
"""
from __future__ import annotations

import html as _html
import json as _json
import os as _os
import re as _re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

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


def _plain(v):
    txt = _re.sub(r"<[^>]+>", " ", str(v or ""))
    return _re.sub(r"\s+", " ", _html.unescape(txt)).strip()


def run(api_key=None, max_pages=180, page_size=100, min_date="2021-01-01",
        strict_before=None, workers=4, min_interval=0.5, **kwargs):
    key = api_key or _os.environ.get("WTO_API_KEY") or ""
    if not key:
        print("  ePing SPS: no API key (--wto-key / WTO_API_KEY); skipping "
              "(free key at apiportal.wto.org)")
        return []
    source = SOURCES_BY_ID["eping"]
    headers = {"Ocp-Apim-Subscription-Key": key, "Accept": "application/json"}
    gate_lock = threading.Lock()
    gate = {"next": 0.0}

    def throttle():
        # product allows 10 calls/s, but the server 429s well below that;
        # keep a global start-to-start interval so parallel workers stay polite.
        with gate_lock:
            now = time.time()
            wait = max(0.0, gate["next"] - now)
            gate["next"] = max(now, gate["next"]) + min_interval
        if wait:
            time.sleep(wait)

    def fetch_page(page):
        url = ("https://api.wto.org/eping/notifications/search"
               "?language=1&page=%d&pageSize=%d" % (page, page_size))
        for attempt in range(6):
            throttle()
            try:
                raw = fetch(url, headers=headers)
                data = _json.loads(raw)
                return data.get("items") or data.get("notifications") or data.get("value") or []
            except Exception as exc:
                status = getattr(exc, "status", None)
                if status == 429 and attempt < 5:
                    time.sleep(2 ** attempt)
                    continue
                print("  ePing page %d failed: %s" % (page, exc), flush=True)
                return []
        return []

    events = []
    scanned = kept = 0
    stop = False
    batch = max(1, int(workers))
    pages = list(range(1, max_pages + 1))
    for i in range(0, len(pages), batch):
        chunk = pages[i:i + batch]
        with ThreadPoolExecutor(max_workers=len(chunk)) as pool:
            results = list(pool.map(fetch_page, chunk))
        for page, items in zip(chunk, results):
            if stop or not items:
                stop = True
                break
            oldest = ""
            for it in items:
                scanned += 1
                date = str(it.get("distributionDate") or "")[:10]
                oldest = date or oldest
                kws = it.get("spsKeywords") or []
                kw_txt = " ".join(str(k.get("name") if isinstance(k, dict) else k) for k in kws)
                title_plain = _plain(it.get("title") or it.get("titlePlain") or "")
                desc_plain = _plain(it.get("description") or it.get("descriptionPlain") or "")
                products = _plain(it.get("productsFreeText") or "")
                symbol = _plain(it.get("documentSymbol") or "")
                ntype = _plain(it.get("notificationType") or "")
                symbol = _plain(it.get("documentSymbol") or "")
                ntype = _plain(it.get("notificationType") or "")
                area = _plain(it.get("area") or "").upper()
                if area and area != "SPS":
                    continue   # ePing search returns TBT too; this layer is SPS-only
                if symbol.upper().startswith("G/TBT"):
                    continue
                title = " · ".join(x for x in (symbol, ntype, title_plain) if x) or "SPS notification"
                body = " ".join(x for x in (title_plain, desc_plain, products, kw_txt) if x)
                hay = title + " " + body
                if _DROPPED.search(hay) and not _PLANT_KEYWORDS.search(hay):
                    continue
                if not (_PLANT_KEYWORDS.search(hay) or match_pest(hay)[1]):
                    continue
                canonical = match_pest(hay)[1]
                if strict_before and date and date < strict_before and not canonical:
                    continue   # older window: keep only named-virus rows
                kept += 1
                notif_id = it.get("id") or it.get("notificationId")
                link = it.get("linkToNotification") or ""
                if not link:
                    docs_link = (it.get("notifiedDocumentLink") or "").replace(chr(13), chr(10))
                    link = docs_link.split(chr(10))[0].strip()
                if not link and notif_id:
                    link = "https://eping.wto.org/en/Notifications/%s" % notif_id
                if not link:
                    link = source["homepage"]
                events.append(_ev(
                    "eping",
                    source_record_id="eping:%s" % (notif_id or symbol or scanned),
                    source_url=link,
                    title=title[:300],
                    summary=(body[:600] if (strict_before and date and date < strict_before)
                             else body[:1200]),
                    country_raw=_plain(it.get("notifyingMember") or ""),
                    event_type="regulatory",
                    status="unknown",
                    official=1,
                    category="eping_sps",
                    date_published=date,
                    lang="en",
                ))
            if page % 25 == 0:
                print("  ePing page %d: scanned %d, kept %d, oldest %s"
                      % (page, scanned, kept, oldest), flush=True)
            if len(items) < page_size or (min_date and oldest and oldest < min_date):
                stop = True
                break
        if stop:
            break
    print("  ePing SPS: scanned %d, kept %d" % (scanned, kept), flush=True)
    return events
