#!/usr/bin/env python3
"""Download PMC full-text PDFs for relevant papers. Resume-safe, rate-limited."""
import json, os, re, time, argparse, glob
from pathlib import Path
from urllib.request import urlopen, Request
from xml.etree import ElementTree as ET

BASE = Path(os.path.dirname(os.path.abspath(__file__)))
PDF_DIR = BASE / "pubmed_records" / "pdfs"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def get_pmcids(xml_dir: str) -> dict:
    """Map PMID → PMCID from downloaded PubMed XML. Only first PMCID per paper."""
    pmid_to_pmcid = {}
    xml_files = sorted(glob.glob(os.path.join(xml_dir, "batch_*.xml")))
    print(f"  Scanning {len(xml_files)} XML files...")
    for fpath in xml_files:
        try:
            tree = ET.parse(fpath)
            for art in tree.findall(".//PubmedArticle"):
                pmid = art.findtext(".//PMID", "")
                for aid in art.findall(".//ArticleId"):
                    if aid.get("IdType") == "pmc":
                        pmcid = (aid.text or "").replace("PMC", "")
                        if pmid and pmcid:
                            pmid_to_pmcid[pmid] = pmcid
                        break
        except Exception:
            continue
    return pmid_to_pmcid


def download_one(pmcid: str, out_dir: str) -> bool:
    """Download single PMC PDF. Returns True on success."""
    fname = f"PMC{pmcid}.pdf"
    fpath = os.path.join(out_dir, fname)
    if os.path.exists(fpath) and os.path.getsize(fpath) > 5000:
        return True

    for attempt in range(3):
        try:
            # Get PMC page
            req = Request(f"https://www.ncbi.nlm.nih.gov/pmc/articles/PMC{pmcid}/",
                          headers={"User-Agent": UA})
            with urlopen(req, timeout=20) as resp:
                html = resp.read().decode("utf-8", errors="replace")

            # Extract PDF URL
            m = re.search(rf'PMC{pmcid}/pdf/([^\"]+\.pdf)', html)
            if not m:
                return False

            pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/PMC{pmcid}/pdf/{m.group(1)}"
            req2 = Request(pdf_url, headers={"User-Agent": UA, "Referer": f"https://www.ncbi.nlm.nih.gov/pmc/articles/PMC{pmcid}/"})
            with urlopen(req2, timeout=30) as resp:
                content = resp.read()

            if len(content) > 5000 and content[:4] == b"%PDF":
                with open(fpath, "wb") as f:
                    f.write(content)
                return True
            elif b"Too Many Requests" in content or resp.status == 429:
                wait = 5 * (attempt + 1)
                print(f"    Rate-limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            else:
                return False
        except Exception as e:
            err = str(e)
            if "Too Many" in err or "429" in err:
                time.sleep(5)
                continue
            if attempt < 2:
                time.sleep(2)
    return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", default=str(BASE / "data" / "papers.json"))
    p.add_argument("--xml-dir", default=str(BASE / "pubmed_records"))
    p.add_argument("--output-dir", default=str(PDF_DIR))
    p.add_argument("--max-papers", type=int, default=None)
    p.add_argument("--delay", type=float, default=2.0, help="Seconds between requests")
    args = p.parse_args()

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    papers = [p for p in data["papers"] if p.get("relevant") is True]
    if args.max_papers:
        papers = papers[:args.max_papers]

    pmids = [p["pmid"] for p in papers if p.get("pmid")]
    print(f"Papers: {len(pmids)}")

    os.makedirs(args.output_dir, exist_ok=True)

    # Map PMID→PMCID from XML
    pmid_to_pmcid = get_pmcids(args.xml_dir)
    pmcids = []
    for pmid in pmids:
        if pmid in pmid_to_pmcid:
            pmcids.append((pmid, pmid_to_pmcid[pmid]))
    print(f"  PMCID found: {len(pmcids)}/{len(pmids)} ({len(pmcids)/len(pmids)*100:.1f}%)")

    # Already downloaded?
    existing = set()
    for f in glob.glob(os.path.join(args.output_dir, "PMC*.pdf")):
        m = re.search(r'PMC(\d+)\.pdf', f)
        if m:
            existing.add(m.group(1))

    to_download = [(pmid, pc) for pmid, pc in pmcids if pc not in existing]
    print(f"  Already downloaded: {len(existing)} | To download: {len(to_download)}")

    # Download
    ok = len(existing)
    for i, (pmid, pmcid) in enumerate(to_download):
        success = download_one(pmcid, args.output_dir)
        if success:
            ok += 1
            if (ok % 20 == 0):
                print(f"  {ok}/{len(pmcids)} PDFs ({ok/len(pmcids)*100:.0f}%)")
        time.sleep(args.delay)

    print(f"\nDownloaded: {ok}/{len(pmcids)} PDFs → {args.output_dir}")


if __name__ == "__main__":
    main()
