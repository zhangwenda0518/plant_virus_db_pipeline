#!/usr/bin/env python3
# Render the one-page PVDP NAR proposal to PDF and editable DOCX.
from __future__ import annotations
import html, re
from pathlib import Path

import fitz
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
SCRATCH = ROOT / "build-scratch"
SCRATCH.mkdir(exist_ok=True)

def blocks(md: str):
    return [b.strip() for b in re.split(r"\n\s*\n", md) if b.strip()]

def linkify(text: str) -> str:
    esc = html.escape(text)
    return re.sub(r"https?://[^\s<|]+", lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', esc)

def make_html(md: str) -> str:
    b = blocks(md)
    title = b[0][2:].strip()
    parts=[]
    for raw in b[1:]:
        if raw.startswith("## "):
            parts.append(f"<h2>{html.escape(raw[3:].strip())}</h2>")
        elif "http" in raw:
            pairs = re.findall(r'(?:(?<=\|)|(?<=\n)|\A)\s*([^|\n]+?)\s*\|\s*(https?://[^\s|]+)', raw)
            items=[]
            for label, url in pairs:
                items.append(f"<span><b>{html.escape(label.strip())}</b> <a href=\"{html.escape(url)}\">{html.escape(url)}</a></span>")
            parts.append('<div class="links">'+"".join(items)+"</div>")
        else:
            parts.append(f"<p>{linkify(raw)}</p>")
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>
@page {{ size:A4; margin:11mm 12mm 10mm 12mm; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; color:#16313e; font-family:"Segoe UI",Arial,sans-serif; font-size:8.95pt; line-height:1.32; }}
.top {{ display:flex; justify-content:space-between; border-bottom:1.2pt solid #a9cec5; padding-bottom:3mm; color:#087261; font-weight:700; font-size:7.6pt; letter-spacing:.03em; }}
h1 {{ margin:2.6mm 0 2.2mm; color:#123747; font-size:17.2pt; line-height:1.14; max-width:172mm; }}
h2 {{ margin:2.3mm 0 .65mm; color:#087261; font-size:9.35pt; line-height:1.12; }}
p {{ margin:0 0 1.25mm; text-align:justify; }}
a {{ color:#087261; text-decoration:none; }}
.links {{ display:grid; grid-template-columns:1fr 1fr; gap:.7mm 7mm; margin-top:1.4mm; padding-top:1.7mm; border-top:.6pt solid #b9d4ce; font-size:8.05pt; line-height:1.24; }}
.links b {{ color:#183b4b; }}
.foot {{ display:flex; justify-content:space-between; margin-top:2.3mm; padding-top:1.3mm; border-top:1.2pt solid #a9cec5; color:#087261; font-size:7.4pt; font-weight:700; }}
</style></head><body>
<div class="top"><span>NUCLEIC ACIDS RESEARCH&nbsp;&nbsp; /&nbsp;&nbsp; WEB SERVER ISSUE</span><span>PROPOSAL · INTERNAL REVIEW</span></div>
<h1>{html.escape(title)}</h1>{''.join(parts)}
<div class="foot"><span>PVDP · INTERNAL REVIEW · AUTHORS TO BE CONFIRMED BY CORRESPONDING AUTHOR</span><span>20 DEC 2026 · 1 / 1</span></div>
</body></html>'''

def render_pdf(md: str, out: Path) -> None:
    html_path = SCRATCH / "proposal-v5.html"
    html_path.write_text(make_html(md), encoding="utf-8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(html_path.as_uri(), wait_until="load")
        page.pdf(path=str(out), format="A4", print_background=True, prefer_css_page_size=True,
                 margin={"top":"0","bottom":"0","left":"0","right":"0"})
        browser.close()
    with fitz.open(out) as doc:
        if len(doc) != 1:
            raise SystemExit(f"proposal PDF rendered {len(doc)} pages; expected 1")
        links=[x.get("uri") for x in (doc[0].get_links() or [])]
        text=doc[0].get_text()
        required=["plantvirusdb.top/","github.com/zhangwenda0518/plant_virus_db_pipeline","WEB SERVER ISSUE"]
        missing=[x for x in required if x not in text]
        if missing:
            raise SystemExit(f"proposal PDF missing text: {missing}")
        print(f"PDF: {len(doc)} page, {len(links)} links, {out.stat().st_size} bytes")

def add_hyperlink(paragraph, text: str, url: str, color="087261", underline=False):
    part = paragraph.part
    r_id = part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    new_run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    c = OxmlElement("w:color"); c.set(qn("w:val"), color); rPr.append(c)
    if underline:
        u = OxmlElement("w:u"); u.set(qn("w:val"), "single"); rPr.append(u)
    new_run.append(rPr)
    t = OxmlElement("w:t"); t.text = text; new_run.append(t)
    hyperlink.append(new_run); paragraph._p.append(hyperlink)

def render_docx(md: str, out: Path) -> None:
    b=blocks(md); title=b[0][2:].strip()
    doc=Document()
    sec=doc.sections[0]
    sec.top_margin=Inches(.48); sec.bottom_margin=Inches(.45); sec.left_margin=Inches(.52); sec.right_margin=Inches(.52)
    normal=doc.styles["Normal"]; normal.font.name="Calibri"; normal.font.size=Pt(8.4)
    normal.paragraph_format.space_after=Pt(2); normal.paragraph_format.line_spacing=1.0
    head=doc.add_paragraph(); head.alignment=WD_ALIGN_PARAGRAPH.LEFT
    r=head.add_run("NUCLEIC ACIDS RESEARCH  /  WEB SERVER ISSUE"); r.bold=True; r.font.size=Pt(7.5); r.font.color.rgb=RGBColor(8,114,97)
    head.add_run("                                              PROPOSAL · INTERNAL REVIEW")
    tp=doc.add_paragraph(); tr=tp.add_run(title); tr.bold=True; tr.font.size=Pt(15.5); tr.font.color.rgb=RGBColor(18,55,71)
    for raw in b[1:]:
        if raw.startswith("## "):
            p=doc.add_paragraph(); r=p.add_run(raw[3:].strip()); r.bold=True; r.font.size=Pt(9); r.font.color.rgb=RGBColor(8,114,97)
            p.paragraph_format.space_before=Pt(3); p.paragraph_format.space_after=Pt(1)
        elif "http" in raw:
            p=doc.add_paragraph(); p.paragraph_format.space_before=Pt(2)
            pairs = re.findall(r'(?:(?<=\|)|(?<=\n)|\A)\s*([^|\n]+?)\s*\|\s*(https?://[^\s|]+)', raw)
            for j,(label,url) in enumerate(pairs):
                rr=p.add_run(("   " if j else "")+label.strip()+" "); rr.bold=True; rr.font.size=Pt(7.4)
                add_hyperlink(p,url,url); p.add_run("   ").font.size=Pt(7.2)
        else:
            p=doc.add_paragraph(); pos=0
            for m in re.finditer(r"https?://\S+", raw):
                if m.start()>pos: p.add_run(raw[pos:m.start()])
                add_hyperlink(p,m.group(0),m.group(0)); pos=m.end()
            if pos<len(raw): p.add_run(raw[pos:])
    foot=doc.add_paragraph(); foot.paragraph_format.space_before=Pt(5)
    fr=foot.add_run("PVDP · INTERNAL REVIEW · AUTHORS TO BE CONFIRMED BY CORRESPONDING AUTHOR                                  20 DEC 2026 · 1 / 1")
    fr.bold=True; fr.font.size=Pt(6.8); fr.font.color.rgb=RGBColor(8,114,97)
    doc.core_properties.title=title
    doc.core_properties.subject="NAR Web Server Issue internal proposal"
    doc.save(out)
    print(f"DOCX: {out.stat().st_size} bytes")

if __name__ == "__main__":
    md=(ROOT/"PVDP-proposal-v5-internal.md").read_text(encoding="utf-8")
    render_pdf(md,ROOT/"PVDP-proposal-v5-internal.pdf")
    render_docx(md,ROOT/"PVDP-proposal-v5-internal.docx")
