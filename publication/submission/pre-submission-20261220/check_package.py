#!/usr/bin/env python3
"""Validate and package the PVDP NAR pre-submission working materials."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PUB = ROOT.parent
BASE = "https://plantvirusdb.top"
ZIP_PATH = PUB / "PVDP-pre-submission-20261220.zip"
ZIP_SHA_PATH = ZIP_PATH.with_suffix(ZIP_PATH.suffix + ".sha256")
REPORT_PATH = PUB / "pre-submission-20261220-package.json"
REQUIRED = [
    "README.zh-CN.md", "NAR-policy-check-20261220.md",
    "PVDP-proposal-v5-internal.md", "PVDP-proposal-v5-internal.pdf",
    "PVDP-proposal-v5-internal.docx", "PVDP-proposal-v5-preview.png",
    "Manuscript-working-draft-v0.1.md", "Comparison-table.md",
    "Data-availability.md", "Supplementary-materials-plan.md",
    "Cover-letter-draft.en.txt", "preflight-web-expanded-20261220.json",
    "preflight_web.py", "Author-and-submission-intake.md",
    "Submission-readiness-20261220.md", "Evidence-ledger.md",
    "Deployment-20261220.md", "GitHub-CI-impact-assessment.md",
    "figures/Figure1.png", "figures/Figure1.pdf",
    "figures/Figure2.png", "figures/Figure2.pdf",
    "figures/Figure3.png", "figures/Figure3.pdf",
    "figures/Figure4.png", "figures/Figure4.pdf",
    "figures/Figures-overview.png", "output-formats-en-live.png",
]
LIVE_URLS = ["/", "/analyze/", "/examples/", "/examples/output/end_to_end/report.html", "/help/",
    "/help/output-formats.html", "/help/api-tools.html", "/help/literature-check.html",
    "/help/review-example.html", "/privacy.html", "/license.html", "/agent/"]

def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def check_live(urls: list[str]) -> list[dict]:
    rows = []
    for path in urls:
        url = BASE + path
        req = urllib.request.Request(url, headers={"User-Agent": "PVDP-package-check/1.0"})
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read()
            rows.append({"url": url, "status": r.status, "bytes": len(body), "sha256": sha256_bytes(body)})
    return rows

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args()
    errors: list[str] = []
    warnings: list[str] = []
    for rel in REQUIRED:
        p = ROOT / rel
        if not p.is_file() or p.stat().st_size == 0:
            errors.append("missing required file: " + rel)
    cover = (ROOT / "Cover-letter-draft.en.txt").read_text(encoding="utf-8")
    manuscript = (ROOT / "Manuscript-working-draft-v0.1.md").read_text(encoding="utf-8")
    availability = (ROOT / "Data-availability.md").read_text(encoding="utf-8")
    if "[Corresponding author name, affiliation and institutional email" not in cover:
        errors.append("cover letter no longer carries the visible corresponding-author placeholder")
    if "Author names, affiliations, corresponding author, prior-work identifiers" not in manuscript:
        errors.append("manuscript no longer carries the author-information warning")
    if "not submission-ready until" not in availability:
        errors.append("data-availability draft no longer marks its release dependency")
    metrics_path = PUB.parent / "webserver-review" / "metrics.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    qa = metrics["paired_internal_llm_grades"]
    ret = metrics["retrieval_only_archived_not_rerun"]
    evidence_text = manuscript + "\n" + (ROOT / "figures" / "figure-4.html").read_text(encoding="utf-8")
    expected = {"paired n": str(qa["n"]), "paired baseline": f'{qa["baseline_full"]}/{qa["n"]}',
        "paired later": f'{qa["later_full"]}/{qa["n"]}', "paired improved": str(qa["improved"]),
        "paired regressed": str(qa["regressed"]), "retrieval n": str(ret["n"]),
        "retrieval hits": str(ret["hits"]), "agent cases": "155"}
    haystack = evidence_text.replace(",", "")
    for label, value in expected.items():
        if value.replace(",", "") not in haystack:
            errors.append(f"evidence value not found in draft/figure sources: {label}={value}")
    preflight = json.loads((ROOT / "preflight-web-expanded-20261220.json").read_text(encoding="utf-8"))
    pages = preflight.get("pages", [])
    if len(pages) != 43:
        errors.append(f"expected 43 pages in expanded preflight, found {len(pages)}")
    bad = [x["path"] for x in pages if x.get("status") != 200 or x.get("http_status") != 200 or x.get("visible_cjk_count") != 0]
    if bad:
        errors.append("preflight failures: " + ", ".join(bad))
    required_email = [x["path"] for x in pages if x.get("requiredEmailInputs")]
    if required_email:
        errors.append("pages with required email input: " + ", ".join(required_email))
    if not any(c.get("name") == "pvdb_guest" for c in preflight.get("browser_cookies", [])):
        warnings.append("pvdb_guest cookie was not observed in expanded preflight receipt")
    try:
        import pymupdf
        proposal = pymupdf.open(ROOT / "PVDP-proposal-v5-internal.pdf")
        if len(proposal) != 1:
            errors.append(f"proposal PDF has {len(proposal)} pages, expected 1")
        uris = [x.get("uri") for x in (proposal[0].get_links() or []) if x.get("uri")]
        for required_url in ["https://plantvirusdb.top/", "https://plantvirusdb.top/analyze/",
                             "https://plantvirusdb.top/help/output-formats.html",
                             "https://github.com/zhangwenda0518/plant_virus_db_pipeline"]:
            if required_url not in uris:
                errors.append("proposal PDF missing link: " + required_url)
        for name in ["Figure1.pdf", "Figure2.pdf", "Figure3.pdf", "Figure4.pdf"]:
            doc = pymupdf.open(ROOT / "figures" / name)
            if len(doc) != 1:
                errors.append(f"{name} has {len(doc)} pages, expected 1")
            if doc[0].rect.width < 600 or doc[0].rect.height < 300:
                errors.append(f"{name} page size is unexpectedly small")
    except ImportError:
        warnings.append("pymupdf unavailable; PDF checks skipped")
    except Exception as exc:
        errors.append(f"PDF check error: {exc}")
    live_rows = []
    if args.live:
        try:
            live_rows = check_live(LIVE_URLS)
            bad_live = [x for x in live_rows if x["status"] != 200]
            if bad_live:
                errors.append("live URL failures: " + ", ".join(x["url"] for x in bad_live))
        except Exception as exc:
            errors.append(f"live URL check error: {exc}")
    excluded_parts = {"build-scratch", "__pycache__"}
    files = sorted(p for p in ROOT.rglob("*") if p.is_file()
        and not any(part in excluded_parts for part in p.relative_to(ROOT).parts)
        and p.name != "CHECKSUMS.sha256")
    checksum_lines = [f"{sha256_file(p)}  {p.relative_to(ROOT).as_posix()}" for p in files]
    checksum_path = ROOT / "CHECKSUMS.sha256"
    checksum_path.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8", newline="\n")
    files = files + [checksum_path]
    zip_info = {}
    if not args.no_zip:
        tmp = ZIP_PATH.with_suffix(".zip.tmp")
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for p in files:
                rel = p.relative_to(ROOT).as_posix()
                zi = zipfile.ZipInfo(f"{ROOT.name}/{rel}", date_time=(2026, 12, 20, 3, 30, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = (0o644 & 0xFFFF) << 16
                zf.writestr(zi, p.read_bytes())
        tmp.replace(ZIP_PATH)
        with zipfile.ZipFile(ZIP_PATH) as zf:
            bad_member = zf.testzip()
            if bad_member:
                errors.append("corrupt ZIP member: " + bad_member)
            if len(zf.namelist()) != len(files):
                errors.append(f"ZIP contains {len(zf.namelist())} files; expected {len(files)}")
        zip_info = {"path": str(ZIP_PATH), "bytes": ZIP_PATH.stat().st_size,
                    "sha256": sha256_file(ZIP_PATH), "members": len(files)}
        ZIP_SHA_PATH.write_text(f"{zip_info['sha256']}  {ZIP_PATH.name}\n", encoding="utf-8", newline="\n")
    report = {"checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "ok": not errors, "errors": errors, "warnings": warnings, "required_files": len(REQUIRED),
        "package_files": len(files), "preflight_pages": len(pages), "preflight_passed": not bad,
        "language_switch_only_han_pages": [x["path"] for x in pages if x.get("legacyLangButton")],
        "live_urls": live_rows, "zip": zip_info, "evidence": expected}
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"ok": report["ok"], "files": len(files), "pages": len(pages), "errors": errors,
                      "warnings": warnings, "zip": zip_info}, ensure_ascii=False))
    return 0 if not errors else 1

if __name__ == "__main__":
    raise SystemExit(main())
