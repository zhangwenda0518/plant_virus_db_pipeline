"""export_review.py

Turn fetch_results.jsonl into something a human can audit quickly: one row per candidate
symptom figure, with the image copied next to it so nothing has to be opened by DOI.

Outputs (all under review/):
    review.tsv      one row per candidate figure, ready to mark keep / drop
    index.html      thumbnail grid, opens offline, checkboxes export a TSV of the picks
    assets/         de-duplicated copies of every candidate image

The extractor only proposes; every caption here is a guess until a person looks at the
picture. Rows whose asset could not be located are kept with an empty image so the caption
can still be judged.

Usage:
    python export_review.py
    python export_review.py --only-reviewed
"""

from __future__ import annotations

import argparse
import collections
import csv
import glob
import hashlib
import html
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_gapfill as EX  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "fetch_results.jsonl"
LICENSE_CACHE = HERE / "license_cache.json"
OUT = HERE / "review"
ASSETS = OUT / "assets"
THUMBS = OUT / "thumbs"
SELECTION = OUT / "selection.tsv"


def license_index() -> tuple[dict, dict]:
    """Return (crossref urls per doi, unpaywall record per doi)."""
    if not LICENSE_CACHE.exists():
        return {}, {}
    data = json.loads(LICENSE_CACHE.read_text(encoding="utf-8"))
    up = data.pop("_unpaywall", {}) or {}
    return data, up


def license_brief(doi: str, cr: dict, up: dict) -> tuple[str, str]:
    """Collapse the licence signals into one reusable label plus the OA status."""
    u = up.get(doi) or {}
    oa = u.get("oa_status") or ""
    cc = (u.get("license") or "").lower()
    if cc.startswith("cc"):
        label = cc.upper().replace("CC-", "CC ")
        if "NC" in label:
            label += " (non-commercial only)"
        return label, oa
    urls = cr.get(doi) or []
    if any("creativecommons" in x for x in urls):
        return "CC (see crossref)", oa
    if urls:
        return "no reuse licence (publisher TDM only)", oa
    return "no reuse licence found", oa


def load_rows() -> list[dict]:
    """Merge every result file, newest complete record winning per paper key.

    The batch writes one file per worker, so reading only fetch_results.jsonl would miss
    everything the current run has produced since the last merge.
    """
    files = sorted(HERE.glob("fetch_results_part*.jsonl"))
    for extra in ("fetch_results.jsonl", "fetch_results_retry.jsonl"):
        p = HERE / extra
        if p.exists():
            files.append(p)
    best: dict[str, dict] = {}
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            key = r.get("key") or r.get("query") or str(len(best))
            if key not in best or r.get("status") == "completed":
                best[key] = r
    return list(best.values())


def slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    return s[:n]


def make_thumb(src: Path, dst: Path, max_w: int = 620) -> bool:
    """Write a small preview. A 400-card page of full-size figures will not load."""
    if dst.exists() and dst.stat().st_size > 0:
        return True
    try:
        from PIL import Image
    except Exception:
        return False
    try:
        with Image.open(src) as im:
            im = im.convert("RGB")
            if im.width > max_w:
                h = int(im.height * max_w / im.width)
                im = im.resize((max_w, h), Image.LANCZOS)
            im.save(dst, "JPEG", quality=82, optimize=True)
        return True
    except Exception:
        return False


def resolve_asset(body: Path, asset: str) -> Path | None:
    """Asset links in body.md are relative to the body file; search the tree as fallback."""
    if not asset:
        return None
    p = Path(asset)
    if p.is_absolute() and p.exists():
        return p
    cand = body.parent / asset
    if cand.exists():
        return cand
    name = p.name
    for hit in body.parent.rglob(name):
        return hit
    root = body.parents[2] if len(body.parents) > 2 else body.parent
    for hit in root.rglob(name):
        return hit
    return None


def file_md5(path: Path, cache: dict[str, str]) -> str:
    key = str(path)
    if key not in cache:
        cache[key] = hashlib.md5(path.read_bytes()).hexdigest()
    return cache[key]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only-reviewed", action="store_true",
                    help="keep only rows whose asset resolved to a real file")
    ap.add_argument("--record-selection", action="store_true",
                    help="treat what is currently left in assets/ as the verdict and record it")
    args = ap.parse_args()

    if args.record_selection:
        record_selection()
        return

    rows = [r for r in load_rows()
            if r.get("status") == "completed" and r.get("body_path")
            and r.get("source") != "metadata_only"]
    if not rows:
        print("no completed papers with a body yet")
        return

    OUT.mkdir(exist_ok=True)
    ASSETS.mkdir(exist_ok=True)
    # stale copies from an earlier grading would otherwise linger and mislead the reviewer
    for old in ASSETS.glob("*"):
        if old.is_file():
            old.unlink()
    THUMBS.mkdir(exist_ok=True)
    # thumbs are keyed by candidate filename, so a rebuild can reuse what is already there

    records = []
    missing = 0
    cr, up = license_index()
    selection = load_selection()
    md5_cache: dict[str, str] = {}
    # A paper that reports three viruses shares one figure, and the same figure can reappear
    # under a second species. Copy it once and note the other species on the surviving card,
    # otherwise the reviewer judges identical images two or three times.
    kept_by_md5: dict[str, str] = {}
    for img, dec in selection.items():
        if dec == "keep" and "/" not in img and (ASSETS / img).exists():
            kept_by_md5[file_md5(ASSETS / img, md5_cache)] = img
    seen_md5: dict[str, dict] = {}
    for r in rows:
        body = Path(r["body_path"])
        if not body.exists():
            continue
        ext = EX.extract(body, r["ictv_name"], None)
        src = ext.get("source") or {}
        for f in ext["symptom_figures"]:
            local = resolve_asset(body, f.get("asset", ""))
            fname = ""
            thumb = ""
            dropped = False
            also: list[str] = []
            dup_of = ""
            md5 = ""
            if local and local.exists():
                md5 = file_md5(local, md5_cache)
                stem = f"{slug(r['ictv_name'], 34)}__{slug(r.get('query',''))[:18]}__{slug(f['figure'],8)}{local.suffix}"
                if md5 in kept_by_md5:
                    # already kept under another species name; reuse that file
                    fname = kept_by_md5[md5]
                    thumb = Path(fname).stem + ".jpg"
                elif md5 in seen_md5:
                    # same picture, same run: fold it into the first card
                    host = seen_md5[md5]
                    host.setdefault("also_species", [])
                    if r["ictv_name"] != host["ictv_name"]:
                        host["also_species"].append(r["ictv_name"])
                    fname = host["image"]
                    dup_of = host["image"]
                    dropped = True
                else:
                    fname = stem
                    if selection.get(fname) == "drop":
                        dropped = True
                    else:
                        target = ASSETS / fname
                        if not target.exists():
                            shutil.copy2(local, target)
                        tname = Path(fname).stem + ".jpg"
                        if make_thumb(target, THUMBS / tname):
                            thumb = tname
            else:
                missing += 1
            doi = src.get("doi", "") or r.get("query", "")
            lic_label, oa = license_brief(doi, cr, up)
            rec_obj = {
                "candidate": len(records) + 1,
                "ictv_name": r["ictv_name"],
                "figure": f["figure"],
                "tier": f.get("tier", ""),
                "caption": re.sub(r"\s+", " ", f["caption"])[:300],
                "image": fname,
                "thumb": thumb,
                "dropped": dropped,
                "dup_of": dup_of,
                "also_species": [],
                "md5": md5,
                "decision": ("drop" if dropped else
                             ("keep" if selection.get(fname) == "keep" else "pending")),
                "license": lic_label,
                "oa_status": oa,
                "journal": src.get("journal", ""),
                "doi": doi,
                "title": re.sub(r"\s+", " ", src.get("title", ""))[:160],
                "source_route": r.get("source", ""),
            }
            records.append(rec_obj)
            if md5 and not dup_of and md5 not in seen_md5:
                seen_md5[md5] = rec_obj

    records.sort(key=lambda r: ({"high": 0, "mixed": 1, "weak": 2}.get(r["tier"], 3),
                                 r["ictv_name"]))
    for i, rec in enumerate(records, 1):
        rec["candidate"] = i
        rec["also"] = " / ".join(sorted(set(rec.get("also_species") or [])))

    tsv = OUT / "review.tsv"
    cols = ["candidate", "decision", "tier", "ictv_name", "figure", "image", "also",
            "dup_of", "license", "oa_status",
            "journal", "doi", "title", "caption", "source_route"]
    with tsv.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for rec in records:
            fh.write("\t".join(str(rec[c]).replace("\t", " ") for c in cols) + "\n")

    page = build_html(records)
    (OUT / "index.html").write_text(page, encoding="utf-8")

    print(f"papers         : {len(rows)}")
    print(f"candidate figs : {len(records)}  ({missing} without a located image)")
    tiers = {}
    for rec in records:
        tiers[rec["tier"]] = tiers.get(rec["tier"], 0) + 1
    print(f"  by tier      : {tiers}")
    print(f"species covered: {len({r['ictv_name'] for r in records})}")
    print(f"wrote {tsv} and {OUT / 'index.html'}")


def record_selection() -> None:
    """Freeze the reviewer's keep/drop decision as data, taken from what is left in assets/.

    Deleting a file is a perfectly good verdict, but it is not durable: the next export
    clears assets/ and copies every candidate back. Recording the deleted filenames makes
    the decision survive, and keeps a record of which species lost their only candidate.
    """
    tsv = OUT / "review.tsv"
    if not tsv.exists():
        print("review.tsv missing; export first")
        return
    rows = list(csv.DictReader(tsv.open(encoding="utf-8"), delimiter="\t"))
    keep, drop = [], []
    for r in rows:
        img = r.get("image") or ""
        if not img:
            continue
        (keep if (ASSETS / img).exists() else drop).append(r)

    with SELECTION.open("w", encoding="utf-8", newline="") as fh:
        cols = ["image", "decision", "tier", "ictv_name", "figure", "doi"]
        fh.write("\t".join(cols) + "\n")
        for dec, group in (("keep", keep), ("drop", drop)):
            for r in group:
                fh.write("\t".join([r["image"], dec, r.get("tier", ""), r["ictv_name"],
                                    r.get("figure", ""), r.get("doi", "")]) + "\n")

    print(f"recorded selection: keep {len(keep)}  drop {len(drop)}  -> {SELECTION.name}")
    print(f"  keep by tier: {dict(collections.Counter(r['tier'] for r in keep))}")
    print(f"  drop by tier: {dict(collections.Counter(r['tier'] for r in drop))}")
    print(f"  species kept: {len({r['ictv_name'] for r in keep})}")


def load_selection() -> dict[str, str]:
    if not SELECTION.exists():
        return {}
    out: dict[str, str] = {}
    for i, line in enumerate(SELECTION.read_text(encoding="utf-8").splitlines()):
        p = line.split("\t")
        if i == 0 or len(p) < 2:
            continue
        out[p[0]] = p[1]
    return out


def load_verdicts() -> dict[str, str]:
    p = OUT / "review_verdict.tsv"
    out: dict[str, str] = {}
    if not p.exists():
        return out
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines()):
        parts = line.split("\t")
        if i == 0 or len(parts) < 4:
            continue
        cid, name, fig, verdict = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip()
        if verdict in ("keep", "drop"):
            out[f"{name}|{fig}"] = verdict
            out[cid] = verdict
    return out


def build_html(records: list[dict]) -> str:
    cards = []
    verdicts = load_verdicts()
    for rec in records:
        if rec.get("dropped"):
            continue
        prev = verdicts.get(f"{rec['ictv_name']}|{rec['figure']}") or verdicts.get(str(rec["candidate"]))
        keep = " checked" if prev == "keep" else ""
        drop = " checked" if prev == "drop" else ""
        if rec.get("thumb"):
            img = (f'<a href="assets/{html.escape(rec["image"])}" target="_blank">'
                   f'<img src="thumbs/{html.escape(rec["thumb"])}" loading="lazy" alt=""></a>')
        elif rec["image"]:
            img = (f'<a href="assets/{html.escape(rec["image"])}" target="_blank">'
                   f'<img src="assets/{html.escape(rec["image"])}" loading="lazy" alt=""></a>')
        else:
            img = '<div class="noimg">image not located</div>'
        cards.append(f"""
<article class="card t-{rec['tier']}" data-id="{rec['candidate']}">
  <div class="pic">{img}</div>
  <div class="meta">
    <div class="sp"><i>{html.escape(rec['ictv_name'])}</i> <span class="fig">{html.escape(rec['figure'])}</span>
      <span class="tier">{html.escape(rec['tier'])}</span></div>
    <p class="cap">{html.escape(rec['caption'])}</p>
    <p class="src">{html.escape(rec['journal'])} &middot; {html.escape(rec['doi'])}</p>
    <p class="lic">license: {html.escape(rec['license'] or 'unknown')}
      {('&middot; ' + html.escape(rec['oa_status'])) if rec.get('oa_status') else ''}</p>
    <label class="vote"><input type="radio" name="v{rec['candidate']}" value="keep"{keep}> 保留
      <input type="radio" name="v{rec['candidate']}" value="drop"{drop}> 排除</label>
  </div>
</article>""")

    return f"""<!doctype html>
<meta charset="utf-8">
<title>候选症状图审核</title>
<style>
  :root {{ --ink:#1a1a1a; --dim:#6b6b6b; --line:#e3e3e3; }}
  body {{ font: 14px/1.55 -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
         color: var(--ink); margin: 0; padding: 20px 24px 80px; background: #fff; }}
  h1 {{ font-size: 18px; margin: 0 0 4px; }}
  .hint {{ color: var(--dim); margin: 0 0 18px; }}
  .grid {{ display: grid; gap: 18px; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); }}
  .card {{ border: 1px solid var(--line); border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; }}
  .card.t-high {{ border-left: 4px solid #0072B2; }}
  .card.t-mixed {{ border-left: 4px solid #E69F00; }}
  .card.t-weak {{ border-left: 4px solid #999999; }}
  .tier {{ font-size: 10px; text-transform: uppercase; letter-spacing: .04em;
            padding: 1px 5px; border-radius: 3px; background: #f0f0f0; color: #555; font-weight: 600; }}
  .t-high .tier {{ background: #0072B2; color: #fff; }}
  .t-mixed .tier {{ background: #E69F00; color: #fff; }}
  .t-weak .tier {{ background: #999; color: #fff; }}
  .pic {{ background: #fafafa; display: flex; align-items: center; justify-content: center; min-height: 160px; }}
  .pic img {{ max-width: 100%; max-height: 320px; display: block; }}
  .noimg {{ color: #b33; font-size: 12px; padding: 40px; }}
  .meta {{ padding: 10px 12px 12px; }}
  .sp {{ font-weight: 600; }}
  .fig {{ font-weight: 400; color: var(--dim); font-size: 12px; }}
  .cap {{ margin: 6px 0; font-size: 12.5px; color: #333; }}
  .src, .lic {{ margin: 2px 0; font-size: 11.5px; color: var(--dim); word-break: break-all; }}
  .vote {{ display: block; margin-top: 8px; font-size: 12.5px; }}
  .vote input {{ margin-right: 4px; }}
  .bar {{ position: fixed; left: 0; right: 0; bottom: 0; background: #fff;
          border-top: 1px solid var(--line); padding: 10px 24px; display: flex; gap: 16px; align-items: center; }}
  .filters {{ position: sticky; top: 0; background: #fff; padding: 8px 0 12px; z-index: 5;
              display: flex; gap: 8px; border-bottom: 1px solid var(--line); margin-bottom: 16px; }}
  .filters .f {{ background: #fff; color: var(--ink); border: 1px solid var(--line); }}
  .filters .f.active {{ background: var(--ink); color: #fff; border-color: var(--ink); }}
  button {{ font-size: 13px; padding: 6px 14px; border: 1px solid var(--ink);
            background: var(--ink); color: #fff; border-radius: 6px; cursor: pointer; }}
</style>
<h1>候选症状图审核</h1>
<p class="hint">共 {len(records)} 张候选。图注是机器判读结果，请以图片本身为准；点图片看原图。
high = 图注有具体症状词且无示意图信号；mixed = 复合图（可能一张里既有病叶照片又有分子实验）；
weak = 只有 "symptom" 泛词但有健康/接种对照。</p>
<div class="filters">
  <button class="f active" data-t="all">全部 {len(records)}</button>
  <button class="f" data-t="high">high</button>
  <button class="f" data-t="mixed">mixed</button>
  <button class="f" data-t="weak">weak</button>
</div>
<div class="grid">{''.join(cards)}</div>
<div class="bar">
  <span id="count">已判定 0 / {len(records)}</span>
  <button onclick="dump()">导出审核结果</button>
</div>
<a id="dl" style="display:none"></a>
<script>
function tally() {{
  let n = 0;
  document.querySelectorAll('input[type=radio]:checked').forEach(() => n++);
  document.getElementById('count').textContent = '已判定 ' + n + ' / {len(records)}';
}}
document.addEventListener('change', tally);
document.querySelectorAll('.filters .f').forEach(b => b.addEventListener('click', () => {{
  document.querySelectorAll('.filters .f').forEach(x => x.classList.remove('active'));
  b.classList.add('active');
  const t = b.dataset.t;
  document.querySelectorAll('article.card').forEach(c => {{
    c.style.display = (t === 'all' || c.classList.contains('t-' + t)) ? '' : 'none';
  }});
}}));
function dump() {{
  const rows = ['candidate\\tictv_name\\tfigure\\tverdict'];
  document.querySelectorAll('article.card').forEach(c => {{
    const id = c.dataset.id;
    const pick = c.querySelector('input[type=radio]:checked');
    const sp = c.querySelector('.sp').textContent.trim().replace(/\\s+/g, ' ');
    rows.push([id, sp.split(' ').slice(0, -1).join(' '), sp.split(' ').slice(-1)[0],
               pick ? pick.value : 'undecided'].join('\\t'));
  }});
  const blob = new Blob([rows.join('\\n')], {{type: 'text/tab-separated-values'}});
  const a = document.getElementById('dl');
  a.href = URL.createObjectURL(blob);
  a.download = 'review_verdict.tsv';
  a.click();
}}
</script>
"""


if __name__ == "__main__":
    main()
