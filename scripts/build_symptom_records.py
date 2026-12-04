#!/usr/bin/env python3
"""Build docs/data/symptom_records.json from symptom_table.json + local lookups.

Inputs:
  docs/data/symptom_table.json                     5,598 virus x host x symptom rows
  docs/data/symptom_supplement.json                1,125 evidence_ok web rows (2026-11-25)
  docs/data/symptom_supplement_needs_review.json   2,341 review-flagged web rows
  docs/data/virus_aliases.json                     common name -> canonical ICTV name
  docs/data/virus_profile_compact.json             family / genus / hosts / vector
  docs/data/host_analysis/host_name_bridge.tsv     host name -> resolved Latin name
  docs/data/openi_gallery.json                     Open-i figure URLs (ref join)
  scripts/data/pvdcdb_virus_family.json            PVDCDB virus -> family/genus (build-time only)

What it does:
  1. Enrichment (original values always win):
       family     : local virus profile -> PVDCDB taxonomy      marker fx
       host_latin : host-name bridge, splitting multi-host strings
                    ("barley; maize; sorghum" -> three Latin names) marker hx
  2. De-duplication into one row per virus x host x symptom x tissue:
       n_entries : how many source rows were merged
       sources   : every distinct source in the group ("DPV; EPPO")
       evidence_grade : best grade in the group (A > B > C > legacy)
       caption   : longest caption in the group
       refs      : up to 3 source links (DPV datasheet / EPPO taxon / web URL /
                   Open-i figure), each {t: label, u: url, q: quote, s: site}
       review    : 1 only when every merged row came from the review layer
       n_review  : how many merged rows were review-flagged

  2026-11-25: the /differential/ page's symptom+tissue layer is merged here so
  /diseases/ is the single place these records appear. Supplement rows carry no
  host (host_source=none) and are resolved through virus or ictv name.

PVDCDB virus-disease relations are intentionally NOT used as a column: their
disease names are generated as "<host> <symptom> disease" from the same pairs,
so they restate the row instead of adding a disease entity (only 178/5,598 rows
matched one of our 379 curated diseases).
"""
import csv
import json
import os
import re
import sys
from collections import OrderedDict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "docs", "data")
PVD_FAMILY = os.path.join(ROOT, "scripts", "data", "pvdcdb_virus_family.json")
GRADE_RANK = {"A": 4, "B": 3, "C": 2, "legacy": 1}


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def kspace(s):
    return re.sub(r"\s+", " ", str(s or "").lower()).strip()


def main():
    rows = json.load(open(os.path.join(DATA, "symptom_table.json"), encoding="utf-8"))
    n_table = len(rows)

    # ---- 2026-11-25: merge the /differential/ supplement layers ----
    # The differential index already reads these two files; folding them in here
    # is what makes /diseases/ the only place the symptom/tissue data appears.
    supp_rows = []
    for fname, layer in (("symptom_supplement.json", "supplement"),
                         ("symptom_supplement_needs_review.json", "supplement_review")):
        path = os.path.join(DATA, fname)
        if not os.path.exists(path):
            continue
        for r in json.load(open(path, encoding="utf-8")):
            if isinstance(r.get("needs_review"), str):
                review = r["needs_review"].strip().lower() == "true"
            else:
                review = bool(r.get("needs_review"))
            supp_rows.append({
                "source": "deepseek_search",
                "entry": str(r.get("entry") or ""),
                "virus": (r.get("virus") or "").strip(),
                "host_cn": r.get("host_cn") or "",
                "host_latin": r.get("host_latin") or "",
                "family": r.get("family") or "",
                "symptoms": r.get("symptoms") or "",
                "parts": r.get("parts") or "",
                "symptoms_std": r.get("symptoms_std") or "",
                "parts_std": r.get("parts_std") or "",
                "ictv": r.get("ictv") or "",
                "source_url": r.get("source_url") or "",
                "source_site": r.get("source_site") or "",
                "source_title": r.get("source_title") or "",
                "quote": r.get("quote") or "",
                "confidence": r.get("confidence") or "",
                "needs_review": review,
                "layer": layer,
            })
    rows = rows + supp_rows

    aliases = json.load(open(os.path.join(DATA, "virus_aliases.json"), encoding="utf-8"))
    canon = aliases["canon"]
    canon_idx = {norm(x): i for i, x in enumerate(canon)}
    alias = {norm(k): v for k, v in aliases["alias"].items()}
    prof = {norm(k): v for k, v in
            json.load(open(os.path.join(DATA, "virus_profile_compact.json"), encoding="utf-8"))["v"].items()}
    pvd = {}
    if os.path.exists(PVD_FAMILY):
        pvd = {norm(k): v for k, v in json.load(open(PVD_FAMILY, encoding="utf-8")).items()}
    bridge = {}
    with open(os.path.join(DATA, "host_analysis", "host_name_bridge.tsv"), encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            k = (r.get("target_raw") or "").strip().lower()
            v = (r.get("resolved_host") or "").strip()
            if k and v:
                bridge[k] = v

    def resolve(name):
        n = norm(name)
        if not n:  # non-ASCII names normalise to '' -> never map through the alias table
            return None
        if n in canon_idx:
            return canon[canon_idx[n]]
        i = alias.get(n)
        if isinstance(i, int) and 0 <= i < len(canon):
            return canon[i]
        if isinstance(i, list) and i:
            return canon[i[0]]
        return None

    # ---- 2026-11-25: per-row reference for the tissue / symptom cells ----
    # The /differential/ page used to render evidence in its own column. The
    # links now ride on the record so /diseases/ can make each symptom or
    # tissue token clickable without adding another column.
    openi = {}
    _p = os.path.join(DATA, "openi_gallery.json")
    if os.path.exists(_p):
        for it in json.load(open(_p, encoding="utf-8")):
            k = re.sub(r"[^a-z0-9]+", " ", (it.get("title") or "").lower()).strip()
            u = it.get("full") or it.get("thumb") or ""
            if k and u and k not in openi:
                openi[k] = u
    book = {}
    _p = os.path.join(DATA, "book_gallery.json")
    if os.path.exists(_p):
        for it in json.load(open(_p, encoding="utf-8")):
            c = str(it.get("code") or "")
            u = it.get("full") or it.get("thumb") or ""
            if c and u:
                book.setdefault(c, []).append(it)

    # ---- 2026-11-25: host range fallback -------------------------------------
    # 4,271 of the merged rows have no host of their own (web/supplement layers
    # never carried one). Leaving them blank was wrong: show the virus host
    # range instead, explicitly tagged as range-derived, never as record host.
    host_range, host_pop = {}, {}
    _p = os.path.join(DATA, "host_analysis", "virus_host_range.tsv")
    if os.path.exists(_p):
        with open(_p, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                sp = (row.get("Species") or "").strip()
                hosts = [h.strip() for h in (row.get("Host_List") or "").split(";") if h.strip()]
                if sp and hosts:
                    host_range[norm(sp)] = hosts
                    for h in hosts:
                        host_pop[h.lower()] = host_pop.get(h.lower(), 0) + 1
    disp2bino, bino2disp = {}, {}
    _p = os.path.join(DATA, "symptom_differential.json")
    if os.path.exists(_p):
        for rec in json.load(open(_p, encoding="utf-8")).get("records") or []:
            b, d = rec.get("virus") or "", rec.get("display") or ""
            if b and d:
                disp2bino.setdefault(norm(d), b)
                bino2disp.setdefault(norm(b), d)

    def clean_url(u):
        u = str(u or "").strip()
        return re.sub(r"(?:\s*#\d+)+$", "", u)  # ".../#symptoms#1" -> ".../#symptoms"

    def refs_of(r):
        out = []
        src = r.get("source") or ""
        url = clean_url(r.get("source_url"))
        if url:
            out.append({"t": r.get("source_site") or "web", "u": url,
                        "q": (r.get("quote") or "").strip()[:120],
                        "s": r.get("source_site") or ""})
        elif src == "DPV":
            m = re.search(r"(\d+)", str(r.get("entry") or ""))
            if m:
                out.append({"t": "DPV " + m.group(1),
                            "u": "https://www.dpvweb.net/dpv/showdpv/?dpvno=" + m.group(1),
                            "q": (r.get("caption") or "").strip()[:120]})
        elif src == "EPPO":
            code = str(r.get("entry") or "").strip()
            if re.fullmatch(r"[A-Z0-9]{3,10}", code):
                out.append({"t": "EPPO " + code, "u": "https://gd.eppo.int/taxon/" + code})
        elif src == "verified_evidence":
            ev = r.get("evidence") or []
            if isinstance(ev, str):
                try:
                    ev = json.loads(ev)
                except ValueError:
                    ev = []
            for e in ev if isinstance(ev, list) else []:
                if isinstance(e, dict) and e.get("url"):
                    out.append({"t": e.get("site") or "web", "u": clean_url(e["url"]),
                                "q": (e.get("sentence") or "").strip()[:120],
                                "s": e.get("site") or ""})
                    break
        elif src == "Open-i":
            k = re.sub(r"[^a-z0-9]+", " ", (r.get("caption") or "").lower()).strip()
            if k and openi:
                for key, u in openi.items():
                    if k == key or (len(k) > 30 and (k in key or key in k)):
                        out.append({"t": "Open-i", "u": u,
                                    "q": (r.get("caption") or "").strip()[:120]})
                        break
        if not out:
            # Book / PDF captions have no upstream URL; Book entries can point at
            # the mirrored plate in docs/data/book_images/.
            lab = {"Book": "Book", "PDF": "PDF caption"}.get(src)
            if not lab and str(src).startswith("PDF"):
                lab = "PDF caption"
            if lab:
                label = str(r.get("entry") or "").strip()
                ref = {"t": lab + (" #" + label if label else ""),
                       "q": (r.get("caption") or "").strip()[:120]}
                if src == "Book" and label.isdigit():
                    items = book.get("BOOK%03d" % int(label)) or []
                    pick = None
                    nv = norm(r.get("virus"))
                    for it in items:
                        hay = norm(" ".join([it.get("caption") or "",
                                             it.get("virus_latin") or "",
                                             it.get("virus") or ""]))
                        if nv and nv in hay:
                            pick = it
                            break
                    if not pick and items:
                        pick = items[0]
                    if pick and pick.get("full"):
                        ref["u"] = "/" + str(pick["full"]).lstrip("/")
                out.append(ref)
        return out

    # ---- 2026-11-24: clean sentence-fragment virus fields -------------------
    # e.g. "and Tomato spotted wilt virus", "antibodies specific to
    # odontoglossum ringspot virus", "the potexvirus Plantago asiatica mosaic
    # virus". Rule: take the longest *known* virus name appearing inside the
    # string (candidate names come from virus_aliases.json), reject bare/generic
    # tokens like "virus" and candidates that start with a stopword.
    SUSPICIOUS_STARTS = (
        "and ", "or ", "the ", "of ", "in ", "on ", "by ", "to ", "for ", "with ",
        "from ", "infected", "antibod", "antiserum", "base", "based", "using ",
        "detected", "detection", "against", "raised", "produced", "symptoms",
        "lesions", "this ", "these ", "both ", "only ", "following ",
    )
    FIRST_WORD_STOP = {
        "and", "or", "the", "of", "in", "on", "by", "to", "for", "with", "from",
        "infected", "antibodies", "antibody", "antiserum", "base", "based",
        "using", "detected", "detection", "against", "raised", "produced",
        "symptoms", "lesions", "this", "these", "both", "only", "following",
        "specific", "induced", "plant", "plants", "leaves", "leaf", "virus",
    }
    GENERIC = {
        "virus", "viruses", "viroid", "viroids", "both virus", "following virus",
        "the virus", "this virus", "a virus", "plant virus", "same virus",
        "unknown virus", "new virus",
    }

    def suspicious(v):
        low = (v or "").strip().lower()
        return bool(low) and (
            low.startswith(SUSPICIOUS_STARTS) or "specific to" in low
            or "induced by" in low or len(low) > 70)

    cands = []
    _seen = set()
    for x in canon:
        n = norm(x)
        if n and n not in _seen:
            _seen.add(n)
            cands.append(n)
    for k in alias:
        if k and k not in _seen:
            _seen.add(k)
            cands.append(k)
    cands.sort(key=len, reverse=True)

    def target_of(c):
        if c in canon_idx:
            return canon[canon_idx[c]]
        i = alias.get(c)
        if isinstance(i, int) and 0 <= i < len(canon):
            return canon[i]
        if isinstance(i, list) and i:
            names = {canon[j] for j in i if 0 <= j < len(canon)}
            return names.pop() if len(names) == 1 else None
        return None

    def find_names(raw, limit=4):
        """All known virus names inside raw, longest first, non-overlapping."""
        n = norm(raw)
        if not n:
            return []
        padded = " " + n + " "
        used = [False] * len(padded)
        out = []
        for c in cands:
            words = c.split()
            if len(words) < 2 or c in GENERIC or words[0] in FIRST_WORD_STOP:
                continue
            idx = padded.find(" " + c + " ")
            if idx < 0 or any(used[idx:idx + len(c) + 2]):
                continue
            for i in range(idx, idx + len(c) + 2):
                used[i] = True
            rx = re.compile(r"\b" + r"\s+".join(re.escape(w) for w in words) + r"\b", re.I)
            m = rx.search(raw)
            display = m.group(0).strip() if m else c
            if len(display) > 90:
                continue
            out.append((display, target_of(c)))
            if len(out) >= limit:
                break
        return out

    def clean_virus(raw):
        """Return (display_name, canonical_or_None) or None."""
        hits = find_names(raw, limit=1)
        return hits[0] if hits else None

    def composite_parts(raw):
        """Split 'A and B' / 'A; B' into readable labels (>=2 required).

        Every side must either resolve to a known virus or be a generic taxon
        word such as "viroid"; otherwise the string is a fragment, not a pair.
        """
        segs = [s.strip() for s in re.split(r"\s+(?:and|or)\s+|;", raw, flags=re.I) if s.strip()]
        if len(segs) < 2:
            return []
        generic_side = {"viroid", "viroids", "virus", "viruses"}
        parts = []
        for s in segs:
            hits = find_names(s, limit=1)
            if hits:
                parts.append(hits[0][0])
            elif s.lower() in generic_side:
                parts.append(s)
            else:
                return []
        return parts if len(parts) >= 2 else []

    n_clean = n_clean_fail = n_comp = 0

    # ---- 2026-11-25: Chinese source names & abbreviations -> English name ----
    RAW_ALIAS = aliases.get("alias") or {}
    ZH_PAIRS = sorted(
        [(k, v) for k, v in RAW_ALIAS.items() if re.search(r"[一-鿿]", k)],
        key=lambda kv: len(kv[0]), reverse=True)
    ZH_MANUAL = {
        "葡萄浆果内坏死病毒": "Grapevine berry inner necrosis virus",
        "番木瓜致死黄化病毒": "Papaya lethal yellowing virus",
        "玫瑰黄花叶病毒": "Rose yellow mosaic virus",
        "烟草轻绿花叶病毒": "Tobacco mild green mosaic virus",
        "旱金莲花叶病毒": "Nasturtium mosaic virus",
        "小西葫芦黄化花叶病毒": "Zucchini yellow mosaic virus",
        "大丽花普通花叶病毒": "Dahlia common mosaic virus",
        "中国番木瓜曲叶病毒": "Papaya leaf curl China virus",
        "班加罗尔棉曲叶病毒": "Cotton leaf curl Bangalore virus",
        "中国胜红蓟黄脉病毒": "Ageratum yellow vein China virus",
        "刺槐的病毒有刺槐花叶病毒": "Robinia mosaic virus",
    }

    def zh_resolve(name):
        for k, v in ZH_PAIRS:
            if k in name:
                i = v if isinstance(v, int) else (v[0] if isinstance(v, list) and v else None)
                if i is not None and 0 <= i < len(canon):
                    return canon[i]
        return ZH_MANUAL.get(name)

    def abbr_resolve(name):
        if not re.fullmatch(r"[A-Za-z]{2,10}", str(name or "").strip()):
            return None
        return resolve(name)

    def map_host(raw):
        """Return (latin, quality): quality 2 = every part mapped, 1 = partial."""
        s = str(raw or "").strip()
        if not s:
            return None, 0
        parts = [p.strip() for p in re.split(r"[;；,，/]", s) if p.strip()]
        if len(parts) <= 1:
            parts = [s]
        out, hit = [], 0
        for p in parts:
            key = p.lower()
            key2 = re.sub(r"\s*\(.*?\)\s*", "", key).strip()
            v = bridge.get(key) or bridge.get(key2)
            out.append(v)
            if v:
                hit += 1
        if not hit:
            return None, 0
        if hit == len(parts):
            return "; ".join(out), 2
        return "; ".join(x for x in out if x), 1

    n_local = n_pvd = n_host_full = n_host_part = n_range = 0
    for r in rows:
        # 2026-11-25: Chinese source names and abbreviations -> English display
        raw_v = (r.get("virus") or "").strip()
        if raw_v and re.search(r"[一-鿿]", raw_v):
            zh = zh_resolve(raw_v)
            r["virus_raw"] = raw_v
            if zh:
                r["virus"] = zh
                r["vx"] = "zh"
            else:
                r["virus"] = "unidentified virus"
                r["vx"] = "zh-unresolved"
        elif raw_v:
            ab = abbr_resolve(raw_v)
            if ab and not re.fullmatch(r"[A-Za-z]{2,10}", ab):
                r["virus_raw"] = raw_v
                r["virus"] = ab
                r["vx"] = "abbr"
            elif re.fullmatch(r"[A-Za-z]{2,10}", str(raw_v)):
                r["virus_raw"] = raw_v
                r["virus"] = "unidentified virus"
                r["vx"] = "abbr-unresolved"
        # 2026-11-24: composite names ("A and B" / "A; B") -> keep as-is, list parts
        v = (r.get("virus") or "").strip()
        if v and re.search(r"\s+(and|or)\s+|;", v, re.I):
            parts = composite_parts(v)
            if len(parts) >= 2:
                r["vx"] = "composite"
                r["virus_split"] = parts
                n_comp += 1
        # 2026-11-25: prose prefixes ("mutants of X", "sap from X") -> X.
        # Only when the known name does not start at token 0, so a valid long
        # name with an extra qualifier ("... Sardinia virus") is never truncated.
        if not r.get("vx"):
            vv = (r.get("virus") or "").strip()
            if vv:
                hits = find_names(vv, limit=1)
                if hits:
                    display, tgt = hits[0]
                    cn = norm(display)
                    vn = norm(vv)
                    if cn and cn != vn and len(cn) / max(1, len(vn)) >= 0.6 and not vn.startswith(cn):
                        r["virus_raw"] = vv
                        r["virus"] = display
                        r["vx"] = "cleaned"
                        n_clean += 1
        # 2026-11-24: sentence-fragment virus names -> longest known virus name
        if r.get("vx") != "composite" and suspicious(r.get("virus")):
            cleaned = clean_virus(r.get("virus"))
            if cleaned:
                display, target = cleaned
                r["virus_raw"] = r.get("virus")
                r["virus"] = display
                r["vx"] = "cleaned"
                n_clean += 1
                if target:
                    r["canon"] = target
            else:
                r["vx"] = "unresolved"
                n_clean_fail += 1
        c = resolve(r.get("virus")) or resolve(r.get("ictv"))
        if c:
            r["canon"] = c
        if not (r.get("family") or "").strip():
            p = prof.get(norm(c or r.get("virus")))
            if p and p.get("f"):
                r["family"] = p["f"]
                r["fx"] = "local"
                n_local += 1
            else:
                pv = pvd.get(norm(r.get("virus"))) or pvd.get(norm(c))
                if pv and pv.get("f"):
                    r["family"] = pv["f"]
                    r["fx"] = "pvdcdb"
                    n_pvd += 1
        if not (r.get("host_latin") or "").strip():
            for raw in (r.get("host_cn"), r.get("host")):
                latin, q = map_host(raw)
                if latin:
                    r["host_latin"] = latin
                    r["hx"] = "bridge" if q == 2 else "bridge-partial"
                    if q == 2:
                        n_host_full += 1
                    else:
                        n_host_part += 1
                    break
        if not (r.get("host_latin") or "").strip() and not (r.get("host_cn") or "").strip():
            key = None
            for cand in (r.get("canon"), r.get("ictv"),
                         disp2bino.get(norm(r.get("virus")))):
                if cand and norm(cand) in host_range:
                    key = norm(cand)
                    break
            if key:
                hosts = sorted(host_range[key],
                               key=lambda h: (-host_pop.get(h.lower(), 0), h.lower()))[:12]
                r["host_latin"] = "; ".join(hosts)
                r["host_source"] = "range"
                r["host_range_n"] = len(host_range[key])
                n_range += 1
        if r.get("confidence"):
            r["conf"] = r["confidence"]
        # 2026-11-25: canonical ICTV name -> common display name (e.g.
        # Tobamovirus fructirugosum -> Tomato brown rugose fruit virus), used by
        # the page's name-based symptom/tissue inference.
        if not r.get("display"):
            for cand in (r.get("canon"), r.get("virus"), r.get("ictv")):
                if cand and norm(cand) in bino2disp:
                    disp = bino2disp[norm(cand)]
                    if disp and norm(disp) != norm(cand):
                        r["display"] = disp
                        break
        refs = refs_of(r)
        if refs:
            r["refs"] = refs

    # ---- de-duplicate: one row per virus x host x symptom x tissue ----
    groups = OrderedDict()
    for r in rows:
        k = (kspace(r.get("canon") or r.get("virus")),
             kspace(r.get("host_latin") or r.get("host_cn")),
             kspace(r.get("symptoms_std") or r.get("symptoms")),
             kspace(r.get("parts_std") or r.get("parts")))
        groups.setdefault(k, []).append(r)

    merged = []
    for grp in groups.values():
        base = dict(grp[0])
        srcs = []
        for r in grp:
            s = (r.get("source") or "").strip()
            if s and s not in srcs:
                srcs.append(s)
        base["n_entries"] = len(grp)
        if len(srcs) > 1:
            base["sources"] = "; ".join(srcs)
        best = max((r.get("evidence_grade") for r in grp),
                   key=lambda g: GRADE_RANK.get(g, 0), default=None)
        if best:
            base["evidence_grade"] = best
        base["caption"] = max((r.get("caption") or "" for r in grp), key=len)
        refs = []
        for r in grp:
            for ref in (r.get("refs") or []):
                key = (ref.get("t"), ref.get("u"))
                if not any((x.get("t"), x.get("u")) == key for x in refs):
                    refs.append(ref)
        if refs:
            base["refs"] = refs[:3]
        base.pop("needs_review", None)
        base.pop("confidence", None)
        disps = [r.get("display") for r in grp if r.get("display")]
        if disps:
            base["display"] = disps[0]
        confs = [r.get("conf") for r in grp if r.get("conf")]
        if confs:
            base["conf"] = max(confs, key=lambda c: {"high": 3, "medium": 2, "low": 1}.get(c, 0))
        n_review = sum(1 for r in grp if r.get("needs_review"))
        if n_review:
            base["n_review"] = n_review
            base["review"] = 1 if n_review == len(grp) else 0
        layers = sorted({r.get("layer") for r in grp if r.get("layer")})
        if layers:
            base["layers"] = "; ".join(layers)
        merged.append(base)

    out = os.path.join(DATA, "symptom_records.json")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        json.dump(merged, fh, ensure_ascii=False, separators=(",", ":"))
    print("source rows: %d (table %d + supplement %d) -> unique records: %d (merged %d)"
          % (len(rows), n_table, len(supp_rows), len(merged), len(rows) - len(merged)))
    print("supplement review-flagged rows: %d"
          % sum(1 for r in supp_rows if r.get("needs_review")))
    n_refs = sum(1 for m in merged if m.get("refs"))
    n_url = sum(1 for m in merged if any(x.get("u") for x in (m.get("refs") or [])))
    print("records with refs: %d (clickable URL %d) | review-only records: %d"
          % (n_refs, n_url, sum(1 for m in merged if m.get("review"))))
    print("family filled: local %d + PVDCDB %d | host_latin: full %d + partial %d + range %d"
          % (n_local, n_pvd, n_host_full, n_host_part, n_range))
    print("virus names cleaned: %d | left as-is (no known name inside): %d | composite: %d"
          % (n_clean, n_clean_fail, n_comp))
    print("wrote %s (%.1f MB)" % (out, os.path.getsize(out) / 1048576))


if __name__ == "__main__":
    sys.exit(main())
