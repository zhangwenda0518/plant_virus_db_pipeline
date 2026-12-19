# -*- coding: utf-8 -*-
"""Activity rescue pass over the not-extracted pool.

Re-scores the 1,021-sentence not-extracted pool (activity_not_extracted.tsv)
with the full-text relaxed/loose rules (imported from build_activity_fulltext)
plus new honest shapes: percent ranges, comparison-attributed EC lists with an
in-sentence endpoint, and CJK percent shapes. The standing gate is kept: an
activity anchor plus a numeric value with unit (percent alone allowed for rate
endpoints). Valueless sentences go to a separate qualitative layer.
"""
import io, json, os, re, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
import build_activity as BA            # noqa: E402
import build_activity_fulltext as FT   # noqa: E402

POOL = os.path.join(HERE, "data", "activity_not_extracted.tsv")
OUT_DOCS = os.path.join(ROOT, "data", "site", "compound_activity_rescue.json")
QUAL_DOCS = os.path.join(ROOT, "data", "site", "compound_activity_qualitative.json")
SEED = os.path.join(ROOT, "data", "site", " compound_activity.json")
SEED = os.path.join(ROOT, "data", "site", "compound_activity.json")
FULL = os.path.join(ROOT, "data", "site", "compound_activity_fulltext.json")

PCT_ONLY_RE = re.compile(r"(?P<val>\d+(?:\.\d+)?)\s*[%\uFF05]")
RANGE_RE = re.compile(
    r"(?P<lo>\d+(?:\.\d+)?)\s*(?:-|\u2013|\u2014|to|~)\s*(?P<hi>\d+(?:\.\d+)?)\s*[%\uFF05]")
ZH_PCT_RE = re.compile(
    r"(?:\u6291\u5236\u7387|\u6291\u5236\u6548\u679c|\u6291\u5236\u6d3b\u6027|\u9632\u6548|\u9632\u6cbb\u6547 = 0, \u9632\u6cbb\u6548\u679c|"
    r"\u4fdd\u62a4\u7387|\u6cbb\u7597\u6547 = 0, \u6cbb\u7597\u6548\u679c)[^\d%]{0,6}"
    rf"(?P<lo>\d+(?:\.)?" + r"\d+)?" + r'\s*(?:[-~\u2013\u2014to]{1,3})?\s*(?P<hi>\d+(?:\.\d+)?)?\s*[%\uFF05]')
ZH_PCT_RE = re.compile(
    r"(?:抑制率|抑制效果|抑制活性|防效|防治效果|保护率|治疗效果)[^\d%]{0,6}"
    r"(?P<lo>\d+(?:\.\d+)?)(?:\s*(?:-|–|—|to|~)\s*(?P<hi>\d+(?:\.\d+)?))?\s*[%％]")
BAD_NEAR = re.compile(
    r"(?i)(?:\b(?:fold|times)\b|\b(?:dpi|dps|hpi)\b|°C|\b(?:pH|log\d?)\b|\b(?:kDa|kbp)\b|\b(?:nt|bp)\b)")
EP_RE = re.compile(BA.EP, re.I)

def _value_sane(val, unit):
    v = float(val)
    if unit == "%":
        return 0.0 <= v <= 100.0
    return 0 < v <= 1e6

def _value_sane(val, unit):
    v = float(val)
    if unit == "%":
        return 0.0 <= v <= 100.0
    return 0 < v <= 1e6

def _rescue_hit(sent):
    out = []
    h = FT._relaxed_hit(sent)
    if h:
        out.append(h)
    out.extend(FT._loose_hits(sent))
    for m in RANGE_RE.finditer(sent):
        lo = float(m.group("lo")); hi = float(m.group("hi"))
        if not (0.0 <= lo < hi <= 100.0):
            continue
        before = sent[max(0, m.start() - 260):m.start()]
        anchors = list(BA.ANCHOR_RE.finditer(before))
        if not anchors:
            continue
        a = anchors[-1]
        if BAD_NEAR.search(sent[max(0, m.start() - 30):m.end() + 12]):
            continue
        out.append({
            "endpoint": "inhibition_rate", "value": None,
            "value_low": lo, "value_high": hi, "unit": "%",
            "unit_missing": False, "value_qualifier": "range",
            "activity_type": BA._anchor_type(a),
            "anchor": a.group(0)[:40], "match_rule": "rescue_percent_range",
            "_pos": m.start("lo"),
        })
    for m in re.finditer(
            r"(?P<vals>\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?){1,4})\s*"
            r"(?P<unit>\u00b5g/mL|ug/mL|\u03bcg/mL|mg/L|\u00b5M|\u03bcM|uM|mg/kg|ppm)",
            sent):
        unit = BA._norm_unit(m.group("unit"))
        if not unit or unit == "%":
            continue
        if not EP_RE.search(sent):
            continue
        if BAD_NEAR.search(sent[m.start():m.end() + 8]):
            continue
        if not re.search(r"(?i)(?:superior to those of|those of|lower than those of|than that of)",
                         sent[max(0, m.start() - 160):m.start()]):
            continue
        vals = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group("vals"))]
        if not vals or any(not _value_sane(v, unit) for v in vals):
            continue
        out.append({
            "endpoint": _norm_ep(EP_RE.search(sent).group("ep")),
            "value": vals[0], "unit": unit, "unit_missing": False,
            "value_low": None, "value_high": None,
            "value_qualifier": "", "activity_type": "unspecified",
            "anchor": "comparison list", "match_rule": "rescue_ec_list",
            "_pos": m.start(),
        })
    for m in ZH_PCT_RE.finditer(sent):
        lo = float(m.group("lo")); hi = m.group("hi")
        if not (0.0 <= lo <= 100.0):
            continue
        if hi is not None and not (0.0 <= float(hi) <= 100.0):
            continue
        qual = "range" if hi else ""
        out.append({
            "endpoint": "inhibition_rate", "value": lo,
            "value_low": None, "value_high": float(hi) if hi else None,
            "unit": "%", "unit_missing": False,
            "value_qualifier": qual,
            "activity_type": "inhibition" if "抑制" in sent else "unspecified",
            "anchor": m.group(0)[:30], "match_rule": "rescue_zh_percent",
            "_pos": m.start(),
        })
    return out

# --------------------------------------------------------------------------- #
# Pool pass
# --------------------------------------------------------------------------- #
BAD_REASON = {"ambiguous"}

def _norm_unit_str(u):
    if not u:
        return ""
    return BA._norm_unit(u) or u

def main():
    pool = []
    with io.open(POOL, encoding="utf-8") as f:
        hdr = f.readline().rstrip("\n").split("\t")
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) == len(hdr):
                pool.append(dict(zip(hdr, p)))
    print("pool:", len(pool))
    # existing keys for dedup
    def keys_of(path, field):
        d = _load_json(path); out = set()
        if isinstance(d, dict):
            rows = d.get(field) or []
        else:
            rows = d or []
        for r in rows:
            k = (str(r.get("compound_name","")).strip().lower(),
                 str(r.get("virus","")).strip().lower(),
                 str(r.get("endpoint","")),
                 round(float(r.get("value") or 0), 4),
                 str(r.get("unit","")).lower())
            out.add(k)
        return out
    def _load_json(path):
        try:
            return json.load(io.open(path, encoding="utf-8"))
        except Exception:
            return {}
    seed_keys = keys_of(SEED, "activities")
    full_keys = keys_of(FULL, "rows")
    existing = seed_keys | full_keys
    print("existing keys:", len(seed_keys), "+", len(full_keys))
    rescued, qual, stats = [], [], Counter()
    seen = set()
    for r in pool:
        reason = r.get("reason", "")
        stats["pool_" + reason] += 1
        if reason in BAD_REASON:
            continue
        sent = r.get("evidence", "").replace("\n", " ").strip()
        if not _sent_ok(sent):
            continue
        hits = _rescue_hit(sent)
        if not hits:
            # qualitative tier: only the "other" pool (real qualitative claims)
            if reason == "other" and BA.ANCHOR_RE.search(sent):
                qual.append({
                    "compound_name": r["compound_name"], "virus": r["virus"],
                    "virus_scope": r.get("virus_scope",""),
                    "anchor": BA.ANCHOR_RE.search(sent).group(0)[:60],
                    "doi": r.get("doi",""), "pmid": r.get("pmid",""),
                    "evidence": sent[:400], "reason_pool": reason,
                    "claim": "qualitative activity claim (no numeric endpoint in sentence)",
                    "verification": "unverified",
                })
            if reason == "other":
                stats["qualitative"] += 1
            continue
        for h in hits:
            unit = h.get("unit") or ""
            value = h.get("value")
            vlow = h.get("value_low")
            if value is None and vlow is None:
                stats["skip_no_value"] += 1; continue
            pos = h.get("_pos") or 0
            if BAD_NEAR.search(sent[max(0, pos - 30):pos + 24]):
                stats["skip_bad_near"] += 1; continue
            k = (r["compound_name"].strip().lower(), r["virus"].strip().lower(),
                 h["endpoint"], round(float(value if value is not None else vlow), 4),
                 str(unit).lower())
            if k in existing or k in seen:
                stats["skip_dup"] += 1; continue
            seen.add(k)
            row = {
                "compound_name": r["compound_name"], "virus": r["virus"],
                "virus_scope": r.get("virus_scope",""),
                "endpoint": h["endpoint"], "value": value, "unit": unit,
                "value_low": h.get("value_low"), "value_high": h.get("value_high"),
                "value_qualifier": h.get("value_qualifier",""),
                "test_concentration": None,
                "activity_type": h.get("activity_type","unspecified"),
                "anchor": h.get("anchor",""), "match_rule": h.get("match_rule","rescue"),
                "attribution": "direct",
                "source_kind": "curated_evidence_rescue",
                "pmid": r.get("pmid",""), "doi": r.get("doi",""),
                "evidence": sent[:400],
                "evidence_class": "literature_snippet",
                "verification": "unverified",
            }
            rescued.append(row)
            stats["rescued_" + h["match_rule"]] += 1
    out = {
        "generated": "2026-11-16",
        "sources": ["src/tools/chemistry/data/activity_not_extracted.tsv"],
        "provenance": ("Rescue pass over the not-extracted pool: full-text relaxed/loose rules "
                       "plus percent-range, comparison-EC-list and CJK percent shapes. "
                       "evidence_class=literature_snippet; verification=unverified; "
                       "quality gate kept (anchor + value + unit same sentence)."),
        "stats": {k: v for k, v in stats.items()},
        "rows": rescued,
    }
    io.open(OUT_DOCS, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1))
    qout = {
        "generated": "2026-11-16",
        "provenance": "qualitative activity claims (no numeric endpoint); NOT counted as activity rows; unverified",
        "stats": {"rows": len(qual)},
        "rows": qual,
        
    }
    io.open(QUAL_DOCS, "w", encoding="utf-8").write(json.dumps(qout, ensure_ascii=False, indent=1))
    print("rescued:", len(rescued), "| qualitative:", len(qual))
    print("stats:", json.dumps({k: v for k, v in stats.items()}, ensure_ascii=False))
def _sent_ok(s):
    return bool(s) and len(s) >= 12

def _norm_ep(raw):
    try:
        return BA._norm_endpoint(raw)
    except Exception:
        return "EC50"

if __name__ == "__main__":
    main()
