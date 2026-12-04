#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch English Wikipedia pages for plant-virus families and genera.

The output is a static, sanitised JSON bundle used by the /taxa page:

  docs/data/taxa/wiki/index.json
  docs/data/taxa/wiki/pages/<pageid>.json
  docs/data/taxa/wiki/media/<pageid>/<file>
  docs/data/taxa/wiki/missing.json

Design notes
------------
* Wikipedia is only reachable from this Windows host through the Sangfor
  proxy configured in the Windows Internet Settings (127.0.0.1:17891 at the
  time of writing).  ``--proxy auto`` reads that registry value; Python's
  requests also honours it through ``trust_env``.
* Wikimedia requires a descriptive User-Agent.  Requests without one get
  HTTP 403 even when the network path works.
* Full article HTML is fetched with ``action=parse`` so tables, figures and
  the reference list survive.  The HTML is sanitised with a small allow-list
  (no bleach dependency) and images are downloaded locally because
  upload.wikimedia.org is not reachable from the production server.
* Pages are cached.  Re-running the script without ``--refresh`` only fills
  missing pages, which makes a 46-family + 112-genus batch resumable.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TAXA = ROOT / "docs" / "data" / "taxa"
OUT = TAXA / "wiki"
PAGES = OUT / "pages"
MEDIA = OUT / "media"
API = "https://en.wikipedia.org/w/api.php"
ARTICLE_BASE = "https://en.wikipedia.org/wiki/"
UA = "PlantVirusDB/1.0 (https://39.106.101.94; contact: admin@example.org)"
LICENSE = "CC BY-SA 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"

ALLOWED_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "cite", "code", "dd",
    "div", "dl", "dt", "em", "figcaption", "figure", "h2", "h3", "h4", "hr",
    "i", "img", "li", "ol", "p", "pre", "q", "s", "small", "span", "strong",
    "sub", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u",
    "ul",
}
DROP_TAGS = {
    "script", "style", "link", "meta", "noscript", "iframe", "form", "input",
    "button", "select", "textarea", "svg", "math", "audio", "video", "source",
}
DROP_SELECTORS = (
    ".mw-editsection", ".navbox", ".vertical-navbox", ".navbox-styles",
    ".sistersitebox", ".portal", ".authority-control", ".catlinks",
    ".printfooter", ".mw-jump-link", ".hatnote", ".ambox", ".metadata",
    ".noprint", ".mw-empty-elt", ".sidebar", ".shortdescription",
    ".mw-cite-backlink", ".thumbcaption .magnify", ".mw-indicators",
    ".mw-references-columns > .mw-references-wrap > .mw-references-columns",
)
KEEP_CLASSES = {"reference", "references", "reflist", "infobox", "wikitable",
                "thumb", "thumbinner", "thumbcaption", "thumbimage", "gallery",
                "gallerytext", "mw-file-description"}


def norm(value: str) -> str:
    value = unicodedata.normalize("NFC", value or "")
    value = value.replace("_", " ")
    value = re.sub(r"\s+", " ", value).strip()
    return value.casefold()


def detect_proxy() -> str | None:
    if os.name == "nt":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
            )
            try:
                enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
                server, _ = winreg.QueryValueEx(key, "ProxyServer")
            finally:
                winreg.CloseKey(key)
            if enabled and server:
                # "host:port" or "http=host:port;https=host:port"
                if "=" in server:
                    parts = dict(
                        item.split("=", 1) for item in server.split(";") if "=" in item
                    )
                    server = parts.get("https") or parts.get("http") or ""
                server = server.strip()
                if server and not server.startswith("http"):
                    server = "http://" + server
                return server or None
        except Exception:
            pass
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        value = os.environ.get(key)
        if value:
            return value if "://" in value else "http://" + value
    return None


def make_session(proxy: str | None, trust_env: bool = False) -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "en"})
    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})
        session.trust_env = trust_env
    else:
        session.trust_env = True
    return session


def api_get(session: requests.Session, params: dict, retries: int = 4):
    params = dict(params)
    params.setdefault("format", "json")
    params.setdefault("formatversion", 2)
    params.setdefault("maxlag", 5)
    last = None
    for attempt in range(retries):
        try:
            response = session.get(API, params=params, timeout=45)
            if response.status_code == 403:
                raise RuntimeError("HTTP 403: Wikimedia requires a descriptive User-Agent")
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                raise RuntimeError("API error: %s" % data["error"])
            return data
        except Exception as exc:  # noqa: BLE001 - retry all transport errors
            last = exc
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError("API request failed: %s" % last)


def load_taxa(ranks: set[str]):
    index = json.load(open(TAXA / "index.json", encoding="utf-8"))
    rows = []
    for row in index.get("taxa", []):
        if row.get("rank") not in ranks:
            continue
        if row.get("name") in ("Unassigned",):
            continue
        if row.get("rank") == "family" and row.get("name", "").lower().startswith("unclassified"):
            continue
        rows.append(row)
    return rows


def load_name_sets():
    """Names used to tell whether a Wikipedia page is species-, genus- or
    family-level.  Many taxon pages redirect to their type species or to a
    higher rank; the UI must say so instead of implying a dedicated page."""
    sets = {"family": set(), "genus": set(), "species": set()}
    index = json.load(open(TAXA / "index.json", encoding="utf-8"))
    for row in index.get("taxa", []):
        if row.get("rank") in ("family", "genus") and row.get("name"):
            sets[row["rank"]].add(norm(row["name"]))
    try:
        species = json.load(open(TAXA / "species_index.json", encoding="utf-8"))
    except Exception:
        species = {}
    for row in species.get("species", []):
        values = [row.get("name"), row.get("ictv"), row.get("ncbi"), row.get("abbr")]
        values += list(row.get("aliases") or [])
        for value in values:
            if isinstance(value, str) and value.strip():
                sets["species"].add(norm(value))
    return sets


def page_kind(title: str, name_sets: dict) -> str:
    key = norm(title)
    # Higher ranks win: a stray "species" record named after a family must not
    # turn the family page into a species-level page.
    for kind in ("family", "genus", "species"):
        if key in name_sets.get(kind, set()):
            return kind
    return ""


def resolve_batch(session: requests.Session, names: list[str]):
    params = {
        "action": "query",
        "prop": "info|pageprops|pageimages|extracts",
        "redirects": 1,
        "exintro": 1,
        "explaintext": 1,
        "exlimit": "max",
        "piprop": "thumbnail",
        "pithumbsize": 640,
        "titles": "|".join(names),
    }
    data = api_get(session, params)
    query = data.get("query", {})
    pages = query.get("pages", [])
    if isinstance(pages, dict):  # formatversion=1 safety
        pages = list(pages.values())
    normalized = {norm(x["from"]): x["to"] for x in query.get("normalized", [])}
    redirects = {norm(x["from"]): x["to"] for x in query.get("redirects", [])}
    by_title = {norm(p.get("title", "")): p for p in pages}
    return by_title, normalized, redirects


def find_page(taxon_name: str, by_title: dict, normalized: dict, redirects: dict):
    key = norm(taxon_name)
    if key in by_title:
        return by_title[key], "exact"
    key2 = norm(normalized.get(key, key))
    if key2 in by_title:
        return by_title[key2], "normalized"
    target = redirects.get(key)
    if target:
        page = by_title.get(norm(target))
        if page:
            return page, "redirect"
    return None, "missing"


def image_url(src: str) -> str:
    src = (src or "").strip()
    if not src:
        return ""
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return "https://en.wikipedia.org" + src
    return src


def download_image(session: requests.Session, url: str, page_id: int,
                   referer: str, max_bytes: int = 4_000_000):
    if not url or url.startswith("data:"):
        return None
    try:
        response = session.get(
            url,
            headers={"Referer": referer, "User-Agent": UA},
            timeout=40,
            stream=True,
        )
        if response.status_code != 200:
            return None
        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip()
        if not content_type.startswith("image/"):
            return None
        chunks = []
        size = 0
        for chunk in response.iter_content(65536):
            if not chunk:
                continue
            size += len(chunk)
            if size > max_bytes:
                return None
            chunks.append(chunk)
        body = b"".join(chunks)
        if len(body) < 1500:
            return None
        if content_type != "image/svg+xml":
            try:
                with Image.open(BytesIO(body)) as probe:
                    if probe.width < 40 or probe.height < 40:
                        return None
            except Exception:
                return None
        ext = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/gif": ".gif",
            "image/webp": ".webp",
            "image/svg+xml": ".svg",
        }.get(content_type)
        if not ext:
            suffix = Path(urlparse(url).path).suffix.lower()
            ext = suffix if suffix in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg") else ".img"
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
        folder = MEDIA / str(page_id)
        folder.mkdir(parents=True, exist_ok=True)
        name = digest + ext
        (folder / name).write_bytes(body)
        return "/data/taxa/wiki/media/%s/%s" % (page_id, name)
    except Exception:
        return None


def clean_attrs(tag):
    allowed = {"href", "src", "alt", "title", "colspan", "rowspan", "id",
               "class", "lang", "dir", "cite", "datetime"}
    for attr in list(tag.attrs):
        if attr not in allowed:
            del tag.attrs[attr]
    if tag.name == "a":
        href = (tag.get("href") or "").strip()
        if href.startswith("#"):
            pass
        elif href.startswith("/wiki/"):
            tag["href"] = "https://en.wikipedia.org" + href
        elif href.startswith("//"):
            tag["href"] = "https:" + href
        elif href.startswith("/"):
            tag["href"] = "https://en.wikipedia.org" + href
        elif href.startswith("http"):
            pass
        else:
            del tag["href"]
        if tag.get("href", "").startswith("http"):
            tag["target"] = "_blank"
            tag["rel"] = "noopener"
    if tag.name == "img":
        for attr in ("srcset", "width", "height", "class"):
            tag.attrs.pop(attr, None)
        tag["loading"] = "lazy"
    if tag.name == "table":
        classes = tag.get("class") or []
        if "wiki-table" not in classes:
            classes.append("wiki-table")
        tag["class"] = classes
    if tag.name in ("figure", "div"):
        classes = tag.get("class") or []
        if tag.name == "figure":
            classes.append("wiki-figure")
        tag["class"] = sorted(set(classes))
    if tag.name in ("sup", "span", "div"):
        classes = [c for c in (tag.get("class") or []) if c in KEEP_CLASSES]
        if classes:
            tag["class"] = classes
        else:
            tag.attrs.pop("class", None)
    # strip inline styles and event handlers
    for attr in list(tag.attrs):
        if attr.startswith("on") or attr == "style":
            del tag.attrs[attr]


def sanitize_and_localise(soup: BeautifulSoup, page_id: int, page_url: str,
                          session: requests.Session, image_budget: dict,
                          max_images: int, download: bool) -> list[dict]:
    images = []
    for tag in list(soup.find_all(True)):
        name = tag.name
        if name in DROP_TAGS:
            tag.decompose()
            continue
        if name not in ALLOWED_TAGS:
            tag.unwrap()
            continue
        clean_attrs(tag)
        if name == "img":
            if not download or image_budget["n"] >= max_images:
                tag.decompose()
                continue
            src = image_url(tag.get("src", ""))
            if not src or "/static/" in src or "Special:CentralAutoLogin" in src:
                tag.decompose()
                continue
            local = download_image(session, src, page_id, page_url)
            if not local:
                tag.decompose()
                continue
            tag["src"] = local
            image_budget["n"] += 1
            images.append({"src": local, "alt": tag.get("alt", ""), "source": src})
    # drop empty figures/thumbs
    for tag in list(soup.select("figure, div.thumb")):
        if not tag.find("img"):
            tag.decompose()
    # remove empty paragraphs
    for tag in list(soup.find_all("p")):
        if not tag.get_text(" ", strip=True) and not tag.find("img"):
            tag.decompose()
    return images


def clean_page(html: str, page_id: int, page_url: str, session: requests.Session,
               max_images: int, download: bool) -> dict:
    soup = BeautifulSoup(html, "lxml")
    for selector in DROP_SELECTORS:
        for node in soup.select(selector):
            node.decompose()

    # infobox is rendered separately
    infobox_html = ""
    infobox_images = []
    infobox = soup.select_one("table.infobox")
    if infobox:
        infobox_soup = BeautifulSoup(str(infobox), "lxml")
        container = infobox_soup.body or infobox_soup
        image_budget = {"n": 0}
        infobox_images = sanitize_and_localise(
            container, page_id, page_url, session, image_budget, max_images, download
        )
        infobox_html = str(container.decode_contents())
        infobox.decompose()

    body = soup.body or soup
    image_budget = {"n": 0}
    body_images = sanitize_and_localise(body, page_id, page_url, session,
                                        image_budget, max_images, download)
    seen = set()
    images = []
    for item in infobox_images + body_images:
        if item["src"] in seen:
            continue
        seen.add(item["src"])
        images.append(item)
    # remove leftover navbox-like tables (they are noisy and not article content)
    for table in list(body.find_all("table")):
        classes = " ".join(table.get("class") or [])
        if "navbox" in classes:
            table.decompose()

    sections = []
    for i, heading in enumerate(body.find_all(["h2", "h3", "h4"])):
        title = heading.get_text(" ", strip=True)
        if not title:
            heading.decompose()
            continue
        hid = "wiki-sec-%d" % i
        heading["id"] = hid
        sections.append({"id": hid, "title": title, "level": int(heading.name[1])})

    references = len(body.select("ol.references li"))
    tables = len(body.select("table"))
    body_html = str(body.decode_contents() if hasattr(body, "decode_contents") else body)
    return {
        "infobox_html": infobox_html,
        "html": body_html,
        "sections": sections,
        "images": images,
        "references": references,
        "tables": tables,
    }


def fetch_page(session: requests.Session, pageid: int, title: str, args):
    params = {
        "action": "parse",
        "pageid": pageid,
        "prop": "text|sections|revid|displaytitle",
        "disableeditsection": 1,
        "disabletoc": 1,
    }
    data = api_get(session, params)
    parsed = data["parse"]
    page_url = ARTICLE_BASE + parsed["title"].replace(" ", "_")
    cleaned = clean_page(parsed["text"], pageid, page_url, session,
                         args.max_images, not args.no_images)
    return {
        "schema": "pvdb-wikipedia-page/1",
        "pageid": pageid,
        "title": parsed["title"],
        "url": page_url,
        "revid": parsed.get("revid"),
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "license": LICENSE,
        "license_url": LICENSE_URL,
        "summary": "",
        "sections": cleaned["sections"],
        "infobox_html": cleaned["infobox_html"],
        "html": cleaned["html"],
        "images": cleaned["images"],
        "references": cleaned["references"],
        "tables": cleaned["tables"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ranks", default="family,genus")
    ap.add_argument("--only", default="", help="comma-separated taxon names")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--proxy", default="auto", help="auto, none, or http://host:port")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--max-images", type=int, default=6)
    ap.add_argument("--sleep", type=float, default=0.4)
    args = ap.parse_args()

    out = OUT
    pages_dir = out / "pages"
    (out / "media").mkdir(parents=True, exist_ok=True)
    pages_dir.mkdir(parents=True, exist_ok=True)

    proxy = detect_proxy() if args.proxy == "auto" else (None if args.proxy == "none" else args.proxy)
    session = make_session(proxy)
    print("proxy:", proxy or "(direct)", flush=True)

    ranks = {x.strip() for x in args.ranks.split(",") if x.strip()}
    taxa = load_taxa(ranks)
    only = {norm(x) for x in args.only.split(",") if x.strip()}
    if only:
        taxa = [t for t in taxa if norm(t["name"]) in only]
    if args.limit:
        taxa = taxa[: args.limit]
    print("taxa:", len(taxa), flush=True)

    # Resolve in small batches so extracts are returned for every title.
    resolved = {}
    missing = []
    batch_size = 20
    for start in range(0, len(taxa), batch_size):
        chunk = taxa[start:start + batch_size]
        names = [t["name"] for t in chunk]
        try:
            by_title, normalized, redirects = resolve_batch(session, names)
        except Exception as exc:  # noqa: BLE001
            print("resolve failed:", names[0], exc, flush=True)
            for t in chunk:
                missing.append({"rank": t["rank"], "name": t["name"],
                                "slug": t["slug"], "reason": "resolve failed"})
            continue
        for t in chunk:
            page, match = find_page(t["name"], by_title, normalized, redirects)
            if not page or page.get("missing"):
                missing.append({"rank": t["rank"], "name": t["name"],
                                "slug": t["slug"], "reason": "no page"})
                continue
            if page.get("pageprops", {}).get("disambiguation"):
                missing.append({"rank": t["rank"], "name": t["name"],
                                "slug": t["slug"], "reason": "disambiguation"})
                continue
            resolved[t["slug"]] = {
                "taxon": t,
                "page": page,
                "match": match,
            }
        print("resolved", min(start + batch_size, len(taxa)), "/", len(taxa), flush=True)
        time.sleep(args.sleep)

    name_sets = load_name_sets()
    index = {
        "schema": "pvdb-wikipedia-taxa/1",
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": "https://en.wikipedia.org",
        "license": LICENSE,
        "license_url": LICENSE_URL,
        "api": API,
        "pages": {},
        "taxa": {},
    }
    for slug, item in sorted(resolved.items()):
        taxon = item["taxon"]
        page = item["page"]
        pageid = int(page["pageid"])
        title = page.get("title", taxon["name"])
        url = ARTICLE_BASE + title.replace(" ", "_")
        page_file = pages_dir / ("%d.json" % pageid)
        if page_file.exists() and not args.refresh:
            payload = json.load(open(page_file, encoding="utf-8"))
        else:
            try:
                payload = fetch_page(session, pageid, title, args)
                payload["summary"] = (page.get("extract") or "").strip()
                thumb = (page.get("thumbnail") or {}).get("source")
                if thumb and not args.no_images:
                    local = download_image(session, image_url(thumb), pageid, url)
                    payload["thumbnail"] = local or ""
                page_file.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
                print("fetched", pageid, title, "sections", len(payload["sections"]),
                      "images", len(payload["images"]), "refs", payload["references"], flush=True)
            except Exception as exc:  # noqa: BLE001
                print("fetch failed", pageid, title, exc, flush=True)
                missing.append({"rank": taxon["rank"], "name": taxon["name"],
                                "slug": taxon["slug"], "reason": "fetch failed: %s" % exc})
                continue
        kind = page_kind(payload.get("title", title), name_sets)
        index["pages"][str(pageid)] = {
            "title": payload.get("title", title),
            "url": payload.get("url", url),
            "file": "pages/%d.json" % pageid,
            "summary": payload.get("summary", ""),
            "sections": len(payload.get("sections") or []),
            "images": len(payload.get("images") or []),
            "references": payload.get("references", 0),
            "tables": payload.get("tables", 0),
            "thumbnail": payload.get("thumbnail", ""),
            "page_kind": kind,
            "revid": payload.get("revid"),
        }
        index["taxa"]["%s/%s" % (taxon["rank"], taxon["slug"])] = {
            "pageid": pageid,
            "name": taxon["name"],
            "rank": taxon["rank"],
            "title": payload.get("title", title),
            "url": payload.get("url", url),
            "match": item["match"],
            "page_kind": kind,
            "note": "",
        }
        time.sleep(args.sleep)

    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    (out / "missing.json").write_text(json.dumps(missing, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print("done. pages=%d taxa=%d missing=%d" % (
        len(index["pages"]), len(index["taxa"]), len(missing)), flush=True)


if __name__ == "__main__":
    main()
