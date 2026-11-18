# -*- coding: utf-8 -*-
"""Small HTTP helper for public-page ingestion.

No authentication, no proxy, no retry storm. The adapters are deliberately
polite: identified user agent, short delay between requests, and small retries.
"""
from __future__ import annotations

import time
import urllib.error
import urllib.request

UA = ("PlantVirusDB-ContextBot/1.0 "
      "(+https://github.com/zhangwenda0518/plant_virus_db_pipeline; contact via repository)")

DEFAULT_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en,zh-CN;q=0.8",
}


class FetchError(RuntimeError):
    def __init__(self, url, status, message=""):
        self.url = url
        self.status = status
        self.message = message
        super().__init__("HTTP %s for %s %s" % (status, url, message))


def fetch(url, timeout=30, retries=2, delay=0.35, headers=None):
    """Fetch a public URL as text. Raises FetchError on non-2xx."""
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={**DEFAULT_HEADERS, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                try:
                    text = raw.decode(charset, errors="replace")
                except LookupError:
                    text = raw.decode("utf-8", errors="replace")
                if delay:
                    time.sleep(delay)
                return text
        except urllib.error.HTTPError as exc:
            last = FetchError(url, exc.code, exc.reason or "")
            if exc.code in (403, 404, 429):
                break
        except Exception as exc:  # URLError, timeout, TLS, ...
            last = FetchError(url, 0, str(exc))
        if attempt < retries and delay:
            time.sleep(delay * (attempt + 1))
    raise last or FetchError(url, 0, "unknown error")


def soup(html):
    from bs4 import BeautifulSoup
    return BeautifulSoup(html, "lxml")


def clean_text(value):
    import re
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&quot;", '"').replace("&#x27;", "'").replace("&eacute;", "é")
                .replace("&egrave;", "è").replace("&agrave;", "à").replace("&ccedil;", "ç"))
    return re.sub(r"\s+", " ", text).strip()
