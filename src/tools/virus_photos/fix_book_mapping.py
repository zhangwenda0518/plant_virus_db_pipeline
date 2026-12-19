# -*- coding: utf-8 -*-
"""Repair the Book gallery: image <-> entry mapping was scrambled.

Background
----------
rebuild_book.py assigned images to species entries with a "nearest figure
caption" heuristic while mixing two different paragraph index spaces
(doc.element.body vs doc.paragraphs), so cover/front-matter images landed in
BOOK001 (27 images) and every following entry got a shifted set.  This script
re-derives the mapping from document order and rewrites the Book records.

What it does
------------
1. Parses the DOCX in body order; images belong to the most recent species
   entry header.  Images before entry 1 are front matter (cover/ornaments).
2. Recovers which physical file (book_img_XXXX) came from which relationship
   by deterministically replaying the old algorithm.
3. Rewrites data/site/book_gallery.json and the Book records in
   data/site/unified_gallery.json, keyed by the stable `thumb` path:
     code, photo_id, host_cn, hosts, hosts_latin, caption,
     suspect_viruses, book_fig_caption, book_entry, book_frontmatter
   and assigns `virus`/`virus_raw` only when the source is unambiguous:
     a. the entry mentions exactly one virus, or
     b. the figure caption's disease name uniquely matches one virus name.
4. Front-matter images keep their files but are tagged book_frontmatter=true
   and carry no host.

Run (before build_virus_canon.py):
    python fix_book_mapping.py --report   # dry run
    python fix_book_mapping.py
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
from collections import Counter, defaultdict

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DOCX = os.path.join(HERE, "15587070.docx")
DATA = os.path.join(ROOT, "data", "site")
GALLERY = os.path.join(DATA, "unified_gallery.json")
BOOK_GALLERY = os.path.join(DATA, "book_gallery.json")

ENTRY_RE = re.compile(r"^(\d+)\s*[.．]\s*(\S+?)\s*[（(]种拉丁名[：:]\s*([^)）]+)")
CAP_RE = re.compile(r"^图\s*(\d+)")
EN_PAREN_RE = re.compile(r"[（(]\s*([A-Za-z][^)）]{3,140}?)[)）]")
PANEL_RE = re.compile(r"[（(][^)）]*[a-eA-E～~\-、,，][^)）]*[)）]")

# characters that end a lead-in phrase inside the Chinese run before a name
_CN_CONN = "为有和及与括现道等上下从由被是含"


def _cn_name_before(text: str, pos: int) -> str:
    """Chinese virus name immediately before `pos` (a parenthesis).

    Takes the maximal CJK run, trims the lead-in at the last connective
    character and keeps at most 12 chars: "...在美国鸭跖草上发现雀麦花叶病毒("
    -> "雀麦花叶病毒"; "病害相关病毒为黄瓜花叶病毒(" -> "黄瓜花叶病毒".
    """
    i = pos
    while i > 0 and text[i - 1] in " \u3000":
        i -= 1
    j = i
    while j > 0 and "\u4e00" <= text[j - 1] <= "\u9fff":
        j -= 1
    run = text[j:i]
    cut = -1
    for idx, ch in enumerate(run):
        if ch in _CN_CONN:
            cut = idx
    if cut >= 0:
        run = run[cut + 1:]
    if len(run) > 12:
        run = run[-12:]
    return run.strip()


def parse_viruses(text: str):
    """Named viruses of an entry.

    Returns (named, abbr_only): `named` mentions carry an English virus name
    inside the parentheses ("...病毒( cucumber mosaic virus,CMV)"); mentions
    that only carry an abbreviation or isolate code ("(CraYVV-Jinghong)",
    "TSWV") are counted as `abbr_only` identities but never assigned.
    """
    named, abbr_only = [], []
    for m in EN_PAREN_RE.finditer(text):
        cn = _cn_name_before(text, m.start())
        if (not cn.endswith("病毒") or cn.endswith(("病毒属", "病毒科", "病毒目", "病毒病"))
                or "病毒属" in cn or len(cn) < 4
                or cn.startswith(("相关", "以及", "包括", "和", "及"))):
            continue
        parts = [p.strip() for p in re.split(r"[,，;；]", m.group(1)) if p.strip()]
        en = next((p for p in parts if re.search(r"\b(?:virus|viroid)\b", p, re.I)), "")
        ab = next((p for p in parts if re.fullmatch(r"[A-Za-z0-9\-]{2,12}", p)), "")
        if en:
            named.append({"cn": cn, "en": re.sub(r"\s+", " ", en), "abbr": ab})
        else:
            abbr_only.append({"cn": cn, "en": "", "abbr": ab or m.group(1).strip()[:20]})
    # de-duplicate
    def uniq(items, key):
        seen, out = set(), []
        for v in items:
            k = re.sub(r"[^0-9a-z一-鿿]", "", (v["en"] or v["cn"]).lower())
            if k and k not in seen:
                seen.add(k)
                out.append(v)
        return out
    return uniq(named, "en"), uniq(abbr_only, "cn")


def caption_disease(cap: str, host_cn: str) -> str:
    """Figure caption -> disease stem ('鳢肠黄脉病症状' -> '黄脉')."""
    cap = re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿])", "", cap or "")
    c = re.sub(r"^图\s*\d+\s*", "", cap)
    c = PANEL_RE.sub("", c)
    for token in ("病毒病", "病症状", "症状", "病害", "病"):
        c = c.replace(token, "")
    c = c.replace(host_cn, "")          # drop every host mention
    c = re.sub(r"^[\s和及、，,。.]*(健康|表现|上的|植株)*", "", c)
    c = re.sub(r"[\s和及、，,。.（）()～~\-]+", "", c)
    return c


def load_old_mapping(doc):
    """Replay rebuild_book.py exactly -> rid -> book_img_XXXX filename."""
    paragraphs = [(i, p.text.strip()) for i, p in enumerate(doc.paragraphs)]
    species = []
    for idx, text in paragraphs:
        if not text:
            continue
        m1 = ENTRY_RE.match(text)
        if m1:
            num = int(m1.group(1))
            if 1 <= num <= 100 and not any(e[1] == num for e in species):
                species.append((idx, num))
                continue
        m2 = re.match(r"^(\d+)\.\s*(\S.+)$", text)
        if m2:
            num = int(m2.group(1))
            if 1 <= num <= 100 and not any(e[1] == num for e in species):
                species.append((idx, num))
    rels = {rel.rId: rel for rel in doc.part.rels.values() if "image" in rel.reltype}
    nsmap = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    rid_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
    para_to_imgs = {}
    for pi, el in enumerate(doc.element.body):
        for blip in el.findall(".//a:blip", nsmap):
            rid = blip.get(rid_ns)
            if rid and rid in rels:
                para_to_imgs.setdefault(pi, []).append(rid)
    fig_caps = []
    for (sidx, num) in species:
        nxt = next((s for s, n in species if n > num), len(paragraphs))
        for pi, text in paragraphs:
            if sidx <= pi < nxt and text:
                m = CAP_RE.match(text)
                if m:
                    fig_caps.append((pi, num))
    fig_caps.sort()
    entry_imgs = {num: [] for (_, num) in species}
    for pi, rids in sorted(para_to_imgs.items()):
        best_en, best_d = None, 10 ** 9
        for fpi, en in fig_caps:
            d = abs(pi - fpi)
            if d < best_d:
                best_d, best_en = d, en
        if best_en:
            entry_imgs[best_en].extend(rids)
    rid_to_file = {}
    count = 0
    for en, rids in entry_imgs.items():
        for rid in rids:
            if rid not in rid_to_file:
                ext = os.path.splitext(rels[rid].target_ref)[1] or ".png"
                if ext.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".bmp"):
                    ext = ".png"
                rid_to_file[rid] = f"book_img_{count:04d}{ext}"
                count += 1
    return rid_to_file


BOOK_RID_MAP = os.path.join(DATA, "book_img_rid_map.tsv")


def _ahash(im, size=16):
    im = im.convert("L").resize((size, size), Image.LANCZOS)
    px = list(im.getdata())
    avg = sum(px) / len(px)
    return "".join("1" if p >= avg else "0" for p in px)


def _hamming(a, b):
    return sum(1 for x, y in zip(a, b) if x != y)


def build_file_to_rid(doc, img_dir):
    """Ground-truth file -> relationship id mapping via perceptual hashes.

    The historical book_img_XXXX numbering was produced by a buggy
    nearest-caption run and does not follow document order, so the only
    reliable link between a file on disk and the DOCX is the image content.
    Cached in data/site/book_img_rid_map.tsv.
    """
    from PIL import Image
    rels = {r.rId: r for r in doc.part.rels.values() if "image" in r.reltype}
    cached = {}
    if os.path.exists(BOOK_RID_MAP):
        with open(BOOK_RID_MAP, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="	"):
                if row.get("file") and row.get("rid"):
                    cached[row["file"]] = row["rid"]
    files = sorted(f for f in os.listdir(img_dir) if f.startswith("book_img_"))
    todo = [f for f in files if f not in cached]
    if todo:
        import io
        blob_fp = {}
        for rid, rel in rels.items():
            try:
                blob_fp[rid] = _ahash(Image.open(io.BytesIO(rel.target_part.blob)))
            except Exception:  # noqa: BLE001
                continue
        for f in todo:
            try:
                fp = _ahash(Image.open(os.path.join(img_dir, f)))
            except Exception:  # noqa: BLE001
                continue
            best, best_d = None, 10 ** 9
            for rid, bfp in blob_fp.items():
                d = _hamming(fp, bfp)
                if d < best_d:
                    best_d, best = d, rid
            if best and best_d <= 6:
                cached[f] = best
        tmp = BOOK_RID_MAP + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["file", "rid"])
            for f in files:
                if f in cached:
                    w.writerow([f, cached[f]])
        os.replace(tmp, BOOK_RID_MAP)
    return cached


def parse_docx_correct(doc):
    """Body order -> entries with ordered image rIds, caption, virus list."""
    rels = {rel.rId: rel for rel in doc.part.rels.values() if "image" in rel.reltype}
    rid_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
    entries, front = [], []
    cur = None
    last_num = 0
    for el in doc.element.body:
        tag = el.tag.split("}")[-1]
        if tag not in ("p", "tbl"):
            continue
        if tag == "p":
            p = Paragraph(el, doc)
            txt = re.sub(r"\s+", " ", p.text).strip()
        else:
            txt = ""
        embeds = [b.get(rid_ns) for b in el.findall(".//" + qn("a:blip")) if b.get(rid_ns)]
        m = ENTRY_RE.match(txt) if txt else None
        if m and 1 <= int(m.group(1)) <= 100 and int(m.group(1)) == last_num + 1:
            last_num = int(m.group(1))
            cur = {"num": last_num, "cn": m.group(2).strip(),
                   "latin": m.group(3).strip().rstrip(")）"), "imgs": [],
                   "cap": "", "text": []}
            entries.append(cur)
            continue
        m2 = re.match(r"^(\d+)\s*[.．]\s*(\S.+)$", txt) if txt else None
        if m2 and int(m2.group(1)) == last_num + 1 and 1 <= int(m2.group(1)) <= 100:
            # two headers carry no latin name ("18. 蜜本南瓜", "91.堇菜属植物")
            last_num = int(m2.group(1))
            cur = {"num": last_num, "cn": m2.group(2).strip(), "latin": "",
                   "imgs": [], "cap": "", "text": []}
            entries.append(cur)
            continue
        if cur is None:
            front.extend(embeds)
            continue
        cur["imgs"].extend(embeds)
        if txt:
            if not cur["cap"] and CAP_RE.match(txt):
                cur["cap"] = txt
            else:
                cur["text"].append(txt)
    # Word justification leaves spaces between CJK characters
    # ("苜 蓿 花 叶 病 毒"); collapse them before name parsing.
    for e in entries:
        joined = " ".join(e["text"])
        e["text_clean"] = re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿])", "", joined)

    # first pass: parse bilingual name mentions per entry
    for e in entries:
        named, abbr_only = parse_viruses(e["text_clean"])
        e["viruses"] = named
        e["abbr_only"] = abbr_only

    # second pass: Chinese-only name mentions.  The book gives full
    # bilingual pairs for some entries ("黄瓜花叶病毒( cucumber mosaic
    # virus,CMV)") but only Chinese names for others ("病害相关病毒为烟草
    # 花叶病毒、西瓜花叶病毒和莴苣花叶病毒").  Learn the cn->en pairs from
    # the whole book and reuse them.
    cn2en = {}
    for e in entries:
        for v in e["viruses"]:
            cn2en.setdefault(v["cn"], v)
    NEG = ("未见", "尚未", "没有", "无报道", "未报道")

    def neg_context(text, pos):
        return any(text[max(0, pos - 8):pos].find(n) >= 0 for n in NEG)

    _BOUND = set(_CN_CONN) | set("，。、；：（）()【】《》和与及")
    for e in entries:
        text = e["text_clean"]
        have = {v["cn"] for v in e["viruses"]}
        for cn, v in cn2en.items():
            if cn in have:
                continue
            pos = text.find(cn)
            if pos < 0 or neg_context(text, pos):
                continue
            if pos > 0 and "一" <= text[pos - 1] <= "鿿" and text[pos - 1] not in _BOUND:
                continue     # inside a longer Chinese name -> fragment
            # skip genus-level mentions ("番茄斑萎病毒属")
            if text[pos + len(cn):pos + len(cn) + 1] == "属":
                continue
            e["viruses"].append({"cn": cn, "en": v["en"], "abbr": v["abbr"]})

    for e in entries:
        named, abbr_only = e["viruses"], e["abbr_only"]
        e["suspects"] = [v["en"] or v["abbr"] or v["cn"] for v in named + abbr_only][:6]
        assign = None
        # (a) exactly one named virus and nothing else mentioned
        if len(named) == 1 and not abbr_only:
            assign = named[0]
            e["assign_reason"] = "entry mentions exactly one virus"
        # (b) caption disease name resolves to exactly one named virus
        elif named and e["cap"]:
            stem = caption_disease(e["cap"], e["cn"])
            if stem:
                exact = [v for v in named
                         if v["cn"] in (stem + "病毒", e["cn"] + stem + "病毒")]
                starts = [v for v in named
                          if v["cn"].startswith(stem) or v["cn"].startswith(e["cn"] + stem)]
                pick = exact if len(exact) == 1 else (starts if len(starts) == 1 else [])
                if pick:
                    assign = pick[0]
                    e["assign_reason"] = f"caption disease '{stem}' -> {pick[0]['cn']}"
        e["assign"] = assign
    return entries, front


def symptoms_parts(text: str):
    """Bilingual symptom/part extraction for Chinese captions (SYM_MAP)."""
    import sys
    sys.path.insert(0, HERE)
    from normalize_symptoms import SYM_MAP
    syms, std = [], []
    for k, (en, cn) in SYM_MAP.items():
        if k in text:
            pair = f"{cn} {en}"
            if pair not in std:
                std.append(pair)
            if en not in syms:
                syms.append(en)
    PART_CN = {"叶": "leaf", "果": "fruit", "茎": "stem", "根": "root",
               "花": "flower", "种子": "seed", "荚": "pod", "芽": "shoot",
               "块茎": "tuber"}
    parts, parts_std = [], []
    for cn, en in PART_CN.items():
        if cn in text and en not in parts:
            parts.append(en)
            parts_std.append(en)
    return syms, std, parts, parts_std


def is_ornament(path: str) -> bool:
    """Page-number / divider ornaments are tiny or extremely elongated
    (e.g. 153x80 page numbers, 25x286 rules); real plates are >=300 px."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
    except Exception:  # noqa: BLE001
        return False
    mx, mn = max(w, h), min(w, h)
    if mx < 300 or mn < 40:
        return True
    if mx < 700 and mn and mx / mn > 4.5:
        return True
    # chapter header strips carrying the section title + page number
    # ("一、菊科 1", "104"): tall and narrow, never a symptom photo
    if w <= 230 and h >= 290:
        return True
    # long thin banners
    if h <= 130 and w >= 400:
        return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    doc = Document(DOCX)
    rels = {rel.rId: rel for rel in doc.part.rels.values() if "image" in rel.reltype}
    entries, front_rids = parse_docx_correct(doc)
    rid_to_entry = {}
    for e in entries:
        for i, rid in enumerate(e["imgs"]):
            rid_to_entry[rid] = (e, i)

    IMG = os.path.join(DATA, "book_images")
    file_to_rid = build_file_to_rid(doc, IMG)
    file_meta = {}
    for fname, rid in file_to_rid.items():
        m = rid_to_entry.get(rid)
        if m:
            file_meta[fname] = {"entry": m[0], "idx": m[1], "front": False}
        else:
            file_meta[fname] = {"entry": None, "idx": 0, "front": True}

    stats = Counter()
    for fname, m in file_meta.items():
        if m["front"]:
            stats["front"] += 1
            continue
        if is_ornament(os.path.join(IMG, fname)):
            stats["ornament"] += 1
            continue
        stats["plate"] += 1
        if m["entry"]["assign"]:
            stats["assigned"] += 1
    print(f"entries: {len(entries)} | files: {len(file_meta)} | "
          f"front matter: {stats['front']} | ornaments: {stats['ornament']} | "
          f"plates: {stats['plate']} | assignable plates: {stats['assigned']}")

    gal = json.load(open(GALLERY, encoding="utf-8"))
    book = [r for r in gal if r.get("source") == "Book"]

    # ---- dedupe: one gallery record per underlying image (rid) ----------
    keep, drop = [], []
    by_rid = defaultdict(list)
    no_rid = []
    for r in book:
        rid = file_to_rid.get(os.path.basename(r.get("thumb") or ""))
        if rid:
            by_rid[rid].append(r)
        else:
            no_rid.append(r)
    for rid, rs in by_rid.items():
        if len(rs) == 1:
            keep.append(rs[0])
            continue
        rs.sort(key=lambda x: os.path.getsize(os.path.join(IMG, os.path.basename(x["thumb"])))
                if os.path.exists(os.path.join(IMG, os.path.basename(x["thumb"]))) else 0,
                reverse=True)
        keep.append(rs[0])
        drop.extend(rs[1:])
    keep.extend(no_rid)
    drop_ids = {id(r) for r in drop}
    gal[:] = [r for r in gal if id(r) not in drop_ids]
    print(f"duplicates removed: {len(drop)} (kept the larger file of each image)")

    # ---- pull in entry images that were never extracted ------------------
    have_rids = {file_to_rid.get(os.path.basename(r.get("thumb") or "")) for r in keep}
    template = next((r for r in keep if r.get("source") == "Book"), None)
    added = 0
    for e in entries:
        for rid in dict.fromkeys(e["imgs"]):
            if rid in have_rids or rid not in rels:
                continue
            ext = os.path.splitext(rels[rid].target_ref)[1] or ".jpeg"
            fname = f"book_add_{rid}{ext}"
            path = os.path.join(IMG, fname)
            if not args.report and not os.path.exists(path):
                with open(path, "wb") as fh:
                    fh.write(rels[rid].target_part.blob)
            rec = dict(template) if template else {
                "source": "Book", "photographer": "Yang Caixia", "page": "",
            }
            rec.update({
                "full": f"data/book_images/{fname}",
                "thumb": f"data/book_images/{fname}",
                "photo_id": f"book_{e['num']:03d}_99.{ext.lstrip('.')}",
                "caption": "", "hosts": [], "hosts_latin": [],
                "symptoms": [], "symptoms_std": [], "parts": [], "parts_std": [],
                "virus": "", "virus_latin": "", "virus_ictv": "", "virus_raw": "",
                "suspect_viruses": [],
            })
            gal.append(rec)
            keep.append(rec)
            have_rids.add(rid)
            # register the new file so the metadata pass can resolve it
            file_to_rid[fname] = rid
            file_meta[fname] = {"entry": e, "idx": e["imgs"].index(rid), "front": False}
            added += 1
    print(f"missing entry images extracted: {added}")

    # ---- rewrite metadata for every Book record --------------------------
    updates = 0
    for r in keep:
        fname = os.path.basename(r.get("thumb") or "")
        rid = file_to_rid.get(fname)
        m = file_meta.get(fname)
        if m is None and rid in rid_to_entry:
            e, idx = rid_to_entry[rid]
            m = {"entry": e, "idx": idx, "front": False}
        if not m:
            r.setdefault("book_frontmatter", True)
            continue
        updates += 1
        if m["front"]:
            r.update({"book_frontmatter": True, "book_entry": None, "book_fig_caption": "",
                      "host_cn": "", "caption": "书籍封面与版式图（非症状照片）",
                      "code": "BOOK000", "photo_id": f"book_000_01.{fname.rsplit('.', 1)[-1]}",
                      "virus": "", "virus_latin": "", "virus_ictv": "", "virus_raw": "",
                      "suspect_viruses": [], "hosts": [], "hosts_latin": []})
            continue
        e = m["entry"]
        if is_ornament(os.path.join(IMG, fname)):
            r.update({"book_frontmatter": True, "book_entry": None, "book_fig_caption": "",
                      "host_cn": "", "caption": "书籍页码/装饰图（非症状照片）",
                      "code": "BOOK000", "photo_id": f"book_{e['num']:03d}_decor.{fname.rsplit('.', 1)[-1]}",
                      "virus": "", "virus_latin": "", "virus_ictv": "", "virus_raw": "",
                      "suspect_viruses": [], "hosts": [], "hosts_latin": []})
            continue
        cap_text = (e["cn"] + " - " + " ".join(e["text"]))[:800]
        r["book_frontmatter"] = False
        r["book_entry"] = e["num"]
        r["book_fig_caption"] = e["cap"]
        r["host_cn"] = e["cn"]
        r["code"] = f"BOOK{e['num']:03d}"
        r["photo_id"] = f"book_{e['num']:03d}_{m['idx'] + 1:02d}.{fname.rsplit('.', 1)[-1]}"
        r["caption"] = cap_text
        r["hosts"] = [e["cn"]]
        r["hosts_latin"] = [{"latin": e["latin"]}] if e["latin"] else []
        r["suspect_viruses"] = e["suspects"]
        syms, std, parts, parts_std = symptoms_parts(cap_text + " " + e["cap"])
        r["symptoms"] = syms
        r["symptoms_std"] = std
        r["parts"] = parts
        r["parts_std"] = parts_std
        if e["assign"]:
            r["virus"] = e["assign"]["en"]
            r["virus_latin"] = e["assign"]["en"]
            r["virus_ictv"] = ""
            r["virus_raw"] = e["assign"]["en"]
            r["virus_assign_reason"] = e["assign_reason"]
        else:
            r["virus"] = ""
            r["virus_latin"] = ""
            r["virus_ictv"] = ""
            r["virus_raw"] = ""
            r.pop("virus_assign_reason", None)

    # ---- drop cover/page-number decoration cards from the gallery -------
    front_ids = {id(r) for r in keep if r.get("book_frontmatter")}
    gal[:] = [r for r in gal if id(r) not in front_ids]
    keep = [r for r in keep if id(r) not in front_ids]
    print(f"records updated: {updates} | decoration cards dropped: {len(front_ids)} | "
          f"Book plates now: {len(keep)}")
    if args.report:
        print("dry run: no files written")
        return

    for path in (GALLERY, BOOK_GALLERY):
        bak = path + ".bak_before_bookfix"
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
    tmp = GALLERY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(gal, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, GALLERY)
    bg_tmp = BOOK_GALLERY + ".tmp"
    with open(bg_tmp, "w", encoding="utf-8") as f:
        json.dump(keep, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(bg_tmp, BOOK_GALLERY)
    print("written:", GALLERY, "and", BOOK_GALLERY)


if __name__ == "__main__":
    main()
