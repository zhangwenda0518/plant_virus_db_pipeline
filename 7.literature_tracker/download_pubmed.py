#!/usr/bin/env python3
"""Download PubMed XML records for papers in papers.json (relevant only by default)."""
import json, os, time, argparse
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.parse import urlencode

BASE = Path(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = BASE / "pubmed_records"


def efetch_pubmed(pmids: list, api_key: str = "") -> str:
    """Fetch PubMed XML for a batch of PMIDs (max 200)."""
    params = {
        "db": "pubmed",
        "id": ",".join(pmids),
        "retmode": "xml",
        "rettype": "abstract",
    }
    if api_key:
        params["api_key"] = api_key
    req = Request(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
        data=urlencode(params).encode(),
        headers={"User-Agent": "PlantVirusDB/1.0 (x@x.com)"},
    )
    for attempt in range(3):
        try:
            with urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8")
        except Exception as e:
            if attempt < 2:
                time.sleep(2 ** attempt)
    return ""


def main():
    p = argparse.ArgumentParser(description="Download PubMed records for papers")
    p.add_argument("--input", default=str(BASE / "data" / "papers.json"))
    p.add_argument("--output-dir", default=str(OUT_DIR))
    p.add_argument("--api-key", default=os.environ.get("NCBI_API_KEY", ""))
    p.add_argument("--max-papers", type=int, default=None, help="Limit for testing")
    p.add_argument("--all", dest="all_papers", action="store_true",
                   help="Download all papers, not just relevant ones")
    p.add_argument("--batch-size", type=int, default=200)
    args = p.parse_args()

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)

    papers = data["papers"]
    if not args.all_papers:
        papers = [p for p in papers if p.get("relevant") is True]
    if args.max_papers:
        papers = papers[:args.max_papers]

    pmids = [p["pmid"] for p in papers if p.get("pmid")]
    print(f"Papers to download: {len(pmids)}")

    os.makedirs(args.output_dir, exist_ok=True)
    failed = []

    for i in range(0, len(pmids), args.batch_size):
        batch = pmids[i:i + args.batch_size]
        xml_content = efetch_pubmed(batch, args.api_key)
        if xml_content:
            fname = f"batch_{i // args.batch_size + 1:04d}_{batch[0]}_{batch[-1]}.xml"
            fpath = os.path.join(args.output_dir, fname)
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(xml_content)
            print(f"  [{i+1}-{min(i+args.batch_size, len(pmids))}] → {fname} "
                  f"({len(xml_content)//1024} KB)")
        else:
            failed.extend(batch)
            print(f"  [{i+1}-{min(i+args.batch_size, len(pmids))}] FAILED")

        time.sleep(0.5)

    if failed:
        print(f"\nFailed: {len(failed)} PMIDs → {args.output_dir}/failed_pmids.txt")
        with open(os.path.join(args.output_dir, "failed_pmids.txt"), "w") as f:
            f.write("\n".join(failed))
    else:
        print(f"\nAll {len(pmids)} records saved to {args.output_dir}/")

    # Also save a PMID list for reference
    with open(os.path.join(args.output_dir, "pmids.json"), "w", encoding="utf-8") as f:
        json.dump(pmids, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
