#!/usr/bin/env python3
"""harvest_pmc.py — 给缺图病毒补「症状照片」，来源是 Europe PMC 开放获取论文插图。

为什么是这条通道
----------------
2026-11-29 实测：本地图库 3,076 张只覆盖 695 个病毒名；病害表 5,213 个病毒行里
4,580 行无图（其中 1,897 行是 mosaic/curl/spot 这类真的有症状描述的病毒）。
抽样 40 个缺图病毒跑 Europe PMC：约 55-60% 能拿到「图注同时含病毒名 + 症状词」的 OA 插图。
Wikimedia / Openverse 在当前网络不可达，PDF 本地语料已挖过，所以在线通道只剩 PMC。

取图链路（2026-11-29 实测可用）
------------------------------
1. GET /search?query="<virus>" AND OPEN_ACCESS:y AND HAS_FT:y   -> PMCID 列表
2. GET /{PMCID}/fullTextXML                                     -> <fig> 图注 + <graphic xlink:href>
3. GET /{PMCID}/supplementaryFiles                              -> zip（含 Fig*.webp/gif + 附件）
   （europepmc.org/articles/../bin/*.webp 返回 403，NCBI bin/ 返回 404，只有这个接口通）

质量闸门（宁可少收，不可乱收）
------------------------------
* 图注必须同时命中：症状词 + 病毒名主体词（>=2 个）或缩写（TYLCV 这种）
* 图片 >= 20 KB（滤掉图标/小色块）
* 记录 license：cc0 / cc-by 可用；cc-by-nc 标 nc；缺失标 unknown（进人工复核）
* 只写 staging，不碰 docs/data/*.json；入正式库前需要人工抽审

用法
----
    python harvest_pmc.py --names missing.txt --limit 200 --out staging/pmc_run1
    python harvest_pmc.py --names missing.txt --limit 200 --workers 3 --max-articles 2

产物
----
    <out>/images/*.webp|gif|png|jpg      抽出来的插图
    <out>/pmc_candidates.json            每条：virus/pmcid/doi/license/caption/file/...
    <out>/pmc_summary.json               汇总：多少病毒有图、许可分布、失败原因
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
UA = "pvdb-photo-harvest/1.0 (Plant Virus DB; academic use)"
HEADERS = {"User-Agent": UA}

SYMPTOM_RE = re.compile(
    r"(symptom|mosaic|mottl|chloros|chlorotic|yellow|necros|ringspot|ring spot|"
    r"leaf curl|stunt|dwarf|vein|blotch|streak|stripe|wrinkl|crinkl|distort|"
    r"lesion|spotting|bushy|shoot|enation|pucker|fleck|cleav|shrink|gall)",
    re.I,
)
STOP = {"of", "the", "and", "a", "an", "in", "on", "associated", "virus", "viruses",
        "satellite", "isolate", "strain", "sp", "spp", "like"}
# 图表/示意图的图注特征：症状列里混进柱状图、系统发育树是硬伤
NEG_RE = re.compile(
    r"(x[\s\-]?axis|y[\s\-]?axis|bar chart|bar plot|column chart|box ?plot|scatter|"
    r"phylogenetic|phylogeny|dendrogram|alignment|electrophoresis|gel\b|band pattern|"
    r"schematic|diagram|flow ?chart|workflow|heatmap|heat map|line graph|"
    r"genome organization|genome structure|schematic representation|"
    r"primer|detection limit|standard curve|correlation|principal component)", re.I)
IMG_WORDS = re.compile(r"(symptom|infected|infection|leaf|leaves|fruit|plant|shoot|seed|tuber|stem|root)", re.I)
# 只要出现，就必须有强症状描述才放行（系统发育树/凝胶图常带一句宿主名，绕不过这条）
HARD_NEG = re.compile(
    r"(phylogen|dendrogram|sequence alignment|multiple alignment|"
    r"electrophoresis|gel\b|rt-pcr|qpcr|standard curve|detection limit|"
    r"x[\s\-]?axis|y[\s\-]?axis|heat ?map|workflow|flow ?chart|"
    r"genome organization|genome structure|schematic|diagram)", re.I)
STRONG_VIS = re.compile(
    r"(symptom|show(?:ing|n|ed)?|exhibit(?:ing|ed)?|typical|display(?:ing|ed)?|"
    r"infected plants?|develop(?:ing|ed)?)", re.I)
LIC_OK = re.compile(r"\bcc[\s\-]?by[\s\-]?4|\bcc[\s\-]?by[\s\-]?3|\bcc0\b|creative commons attribution", re.I)
LIC_NC = re.compile(r"non[\s\-]?commercial|\bnc\b", re.I)

_print_lock = threading.Lock()


def log(*a):
    with _print_lock:
        print(*a, flush=True)


def fetch(url: str, timeout: int = 40, tries: int = 3) -> bytes:
    """带退避重试：EBI 在并发高时会回 429/502，直接失败会漏数据。"""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(min(30, 2 ** i * 3))
                continue
            raise
        except Exception as e:            # 超时 / 连接重置
            last = e
            time.sleep(min(20, 2 ** i * 2))
    raise last


def fetch_text(url: str, timeout: int = 40) -> str:
    return fetch(url, timeout).decode("utf-8", "replace")


def norm_name(name: str) -> str:
    """去掉 [India:...] 这类尾注、去标点、压空格。"""
    s = re.sub(r"[\[\]\(\)].*$", " ", name)
    s = re.sub(r"[^A-Za-z0-9\s\-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def name_tokens(name: str) -> list[str]:
    words = [w for w in re.split(r"[\s\-]+", norm_name(name).lower()) if w and w not in STOP]
    return [w for w in words if len(w) > 2]


def acronym(name: str) -> str:
    words = [w for w in re.split(r"[\s\-]+", norm_name(name)) if w and w.lower() not in STOP]
    if len(words) < 3:
        return ""
    ac = "".join(w[0] for w in words if w[0].isalpha()).upper()
    return ac if len(ac) >= 3 else ""


def caption_ok(caption: str, name: str, title: str = "") -> tuple[bool, str]:
    """图注必须有症状词；病毒归属走两级：
    1) strict —— 图注里点名该病毒（>=2 个主体词）或缩写（TYLCV）；
    2) doc    —— 图注没点名，但论文标题点名了该病毒（单病毒论文的症状图，
                 图注常写成 "Symptoms on infected plants"）。
    两级都记在 candidate 的 gate 字段，入库时可分别抽审。
    """
    if not SYMPTOM_RE.search(caption):
        return False, ""
    # 系统发育树 / 凝胶 / 坐标轴类图注：没有"症状/显示/感染植株"这种强描述就毙掉
    if HARD_NEG.search(caption) and not STRONG_VIS.search(caption):
        return False, ""
    # 泛泛的图表描述：既无植物器官词也无强症状描述，毙掉
    if NEG_RE.search(caption) and not STRONG_VIS.search(caption) and not IMG_WORDS.search(caption):
        return False, ""
    low = caption.lower()
    toks = name_tokens(name)
    hit = sum(1 for t in toks if re.search(r"\b" + re.escape(t), low))
    if hit >= 2:
        return True, "strict"
    ac = acronym(name)
    if ac and re.search(r"\b" + ac + r"\b", caption):
        return True, "strict"
    tlow = (title or "").lower()
    thit = sum(1 for t in toks if re.search(r"\b" + re.escape(t), tlow))
    if thit >= 2:
        return True, "doc-title"
    if ac and re.search(r"\b" + ac + r"\b", title or ""):
        return True, "doc-title"
    return False, ""


def parse_figs(xml: str, name: str, title: str = "") -> list[dict]:
    out = []
    for m in re.finditer(r"<fig\b.*?</fig>", xml, re.S):
        blk = m.group(0)
        g = re.search(r'xlink:href="([^"]+)"', blk)
        if not g:
            continue
        cap = re.sub(r"<[^>]+>", " ", blk)
        cap = re.sub(r"\s+", " ", cap).strip()
        ok, gate = caption_ok(cap, name, title)
        if not ok:
            continue
        out.append({"href": g.group(1).strip(), "caption": cap[:600], "gate": gate})
    return out


def license_of(xml: str) -> tuple[str, str]:
    """返回 (类别, 原始文本)。类别：cc-by / cc0 / cc-by-nc / unknown。"""
    blocks = re.findall(r"<license\b.*?</license>", xml, re.S) + \
             re.findall(r"<copyright-statement>.*?</copyright-statement>", xml, re.S)
    text = " ".join(re.sub(r"<[^>]+>", " ", b) for b in blocks)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "unknown", ""
    if LIC_OK.search(text) and not LIC_NC.search(text):
        return ("cc0" if re.search(r"\bcc0\b", text, re.I) else "cc-by"), text[:300]
    if LIC_OK.search(text) and LIC_NC.search(text):
        return "cc-by-nc", text[:300]
    if re.search(r"open access", text, re.I):
        return "cc-by", text[:300]
    return "unknown", text[:300]


def search(name: str, page_size: int = 10) -> tuple[int, list[dict]]:
    q = '"%s" AND OPEN_ACCESS:y AND HAS_FT:y' % norm_name(name)
    url = EPMC + "/search?" + urllib.parse.urlencode(
        {"query": q, "format": "json", "pageSize": page_size, "resultType": "core"})
    d = json.loads(fetch_text(url))
    res = (d.get("resultList") or {}).get("result") or []
    return d.get("hitCount", 0), [r for r in res if r.get("pmcid")]


def image_ok(path: Path) -> bool:
    """图像级闸门：把柱状图 / 系统发育树 / 凝胶图挡在症状照片之外。

    2026-11-29 在一批真实抓取结果上标定（64x64 缩略统计）：
    自然田间/叶片照片 uniq>=1200、白色占比<=0.55；图表类多为 white 0.6-0.95、uniq<1000。
    """
    try:
        from PIL import Image
    except ImportError:
        return True                      # 没装 Pillow 就只靠图注闸门
    try:
        im = Image.open(path)
        im.load()
        w, h = im.size
        if w < 400 or h < 250:
            return False
        ar = w / float(h)
        if ar > 4.0 or ar < 0.25:
            return False
        px = list(im.convert("RGB").resize((64, 64)).getdata())
        n = float(len(px))
        white = sum(1 for r, g, b in px if r > 238 and g > 238 and b > 238) / n
        gray = sum(1 for r, g, b in px if max(r, g, b) - min(r, g, b) < 12) / n
        uniq = len(set(px))
        if uniq < 1200 or white > 0.55:
            return False
        if gray > 0.97:
            return False
        return True
    except Exception:
        return False


def fetch_zip_images(pmcid: str, wanted: set[str], dest: Path, stem: str,
                     max_bytes: int = 20 * 1024 * 1024) -> list[Path]:
    """下载 supplementaryFiles zip，只解出 wanted 里的图（按 basename 匹配）。"""
    url = "%s/%s/supplementaryFiles" % (EPMC, pmcid)
    req = urllib.request.Request(url, headers=HEADERS)
    buf = io.BytesIO()
    with urllib.request.urlopen(req, timeout=150) as r:
        total = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return []
            buf.write(chunk)
    buf.seek(0)
    saved = []
    try:
        zf = zipfile.ZipFile(buf)
    except zipfile.BadZipFile:
        return []
    names = zf.namelist()
    for want in wanted:
        base = os.path.basename(want)
        hit = next((n for n in names if os.path.basename(n) == base), None)
        if not hit:
            stem_only = os.path.splitext(base)[0]
            hit = next((n for n in names if os.path.splitext(os.path.basename(n))[0] == stem_only), None)
        if not hit:
            continue
        info = zf.getinfo(hit)
        if info.file_size < 20 * 1024:
            continue
        ext = os.path.splitext(hit)[1].lower() or ".img"
        out = dest / (stem + "_" + os.path.basename(hit))
        out.write_bytes(zf.read(hit))
        if not image_ok(out):
            try:
                out.unlink()
            except OSError:
                pass
            continue
        saved.append(out)
    return saved


def harvest_one(name: str, out_dir: Path, max_articles: int, delay: float) -> list[dict]:
    rows = []
    try:
        hits, arts = search(name)
    except Exception as e:
        return [{"virus": name, "error": "search: %s" % e}]
    time.sleep(delay)
    used = 0
    for art in arts:
        if used >= max_articles:
            break
        pmcid = art["pmcid"]
        try:
            xml = fetch_text("%s/%s/fullTextXML" % (EPMC, pmcid), timeout=60)
        except Exception:
            continue
        time.sleep(delay)
        figs = parse_figs(xml, name, art.get("title") or "")
        if not figs:
            continue
        lic, lic_text = license_of(xml)
        wanted = {f["href"] for f in figs}
        stem = "%s_%s" % (pmcid, re.sub(r"[^A-Za-z0-9]+", "_", norm_name(name))[:60])
        try:
            saved = fetch_zip_images(pmcid, wanted, out_dir, stem)
        except Exception as e:
            rows.append({"virus": name, "pmcid": pmcid, "error": "zip: %s" % e})
            continue
        for p in saved:
            figs_for_file = next((f for f in figs if os.path.splitext(os.path.basename(f["href"]))[0]
                                  == os.path.splitext(p.name[len(stem) + 1:])[0]), None)
            rows.append({
                "virus": name,
                "pmcid": pmcid,
                "doi": art.get("doi", ""),
                "title": (art.get("title") or "")[:200],
                "journal": (art.get("journalTitle") or "")[:120],
                "year": art.get("pubYear", ""),
                "license": lic,
                "license_text": lic_text,
                "gate": (figs_for_file or {}).get("gate", ""),
                "caption": (figs_for_file or {}).get("caption", ""),
                "file": p.name,
                "page": "https://europepmc.org/article/PMC/%s" % pmcid.replace("PMC", ""),
            })
        used += 1
        time.sleep(delay)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", required=True, help="一行一个病毒名")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--out", default="staging/pmc_run1")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--max-articles", type=int, default=2)
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--offset", type=int, default=0)
    args = ap.parse_args()

    out_dir = Path(args.out)
    img_dir = out_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    names = [l.strip() for l in Path(args.names).read_text(encoding="utf-8").splitlines() if l.strip()]
    names = names[args.offset:args.offset + args.limit]
    # 断点续跑：同名目录里已完成的病毒直接跳过（夜间任务被打断也能接着跑）
    done_file = out_dir / "done.txt"
    done = set()
    if done_file.exists():
        done = {l.strip() for l in done_file.read_text(encoding="utf-8").splitlines() if l.strip()}
    if done:
        before = len(names)
        names = [n for n in names if n not in done]
        log("resume: %d already done, %d left" % (before - len(names), len(names)))
    log("harvest_pmc: %d viruses -> %s (workers=%d, max_articles=%d)"
        % (len(names), out_dir, args.workers, args.max_articles))

    results: list[dict] = []
    lock = threading.Lock()
    q = list(enumerate(names, 1))
    q.reverse()
    jsonl = out_dir / "candidates.jsonl"
    # 续跑时不能清空：已完成的病毒不会再跑，清了就永久丢元数据
    if jsonl.exists() and not done:
        jsonl.unlink()
    jl = open(jsonl, "a", encoding="utf-8")
    dn = open(done_file, "a", encoding="utf-8")

    def worker():
        while True:
            with lock:
                if not q:
                    return
                i, name = q.pop()
            rows = harvest_one(name, img_dir, args.max_articles, args.delay)
            with lock:
                results.extend(rows)
                for r in rows:
                    if r.get("file"):
                        jl.write(json.dumps(r, ensure_ascii=False) + "\n")
                jl.flush()
                dn.write(name + "\n")
                dn.flush()
            ok = [r for r in rows if r.get("file")]
            log("[%d/%d] %d img | %s" % (i, len(names), len(ok), name))

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(max(1, args.workers))]
    t0 = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    good = [r for r in results if r.get("file")]
    if not good and jsonl.exists():          # 进程被 timeout 打断时用增量文件兜底
        good = [json.loads(l) for l in jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]
    by_virus = defaultdict(int)
    for r in good:
        by_virus[r["virus"]] += 1
    lic = Counter(r.get("license", "unknown") for r in good)
    summary = {
        "viruses_requested": len(names),
        "viruses_with_photo": len(by_virus),
        "photos": len(good),
        "license": dict(lic),
        "errors": sum(1 for r in results if r.get("error")),
        "seconds": round(time.time() - t0, 1),
        "per_virus_top": sorted(by_virus.items(), key=lambda x: -x[1])[:20],
    }
    (out_dir / "pmc_candidates.json").write_text(
        json.dumps(good, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "pmc_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    log("\n== %d/%d viruses got photos · %d images · licenses %s · %.0fs"
        % (len(by_virus), len(names), len(good), dict(lic), time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
