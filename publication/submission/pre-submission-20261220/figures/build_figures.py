#!/usr/bin/env python3
# Render four internal draft schematic figures for the PVDP manuscript.
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image

HERE = Path(__file__).resolve().parent
BASE_CSS = """
*{box-sizing:border-box} html,body{margin:0;padding:0;background:#fff}
body{font-family:'Segoe UI',Arial,sans-serif;color:#142f42}
.fig{width:1600px;height:1000px;padding:58px 66px 48px;background:linear-gradient(180deg,#fbfefd 0%,#ffffff 56%)}
.kicker{font-size:18px;letter-spacing:.12em;font-weight:750;color:#087463;text-transform:uppercase;border-bottom:2px solid #b9d9d2;padding-bottom:18px;display:flex;justify-content:space-between}
h1{font-size:44px;line-height:1.12;margin:24px 0 30px;max-width:1420px;color:#123747;letter-spacing:-.02em}
.footer{position:absolute;left:66px;right:66px;bottom:36px;border-top:2px solid #b9d9d2;padding-top:14px;display:flex;justify-content:space-between;color:#087463;font-size:16px;font-weight:700}
.small{font-size:18px;color:#526b76;line-height:1.35}
.card{background:#fff;border:2px solid #b9d9d2;border-radius:18px;padding:20px 22px;box-shadow:0 7px 24px rgba(18,55,71,.07)}
.card h3{font-size:23px;margin:0 0 12px;color:#14394a}.card p,.card li{font-size:19px;line-height:1.36;margin:0}
.badge{display:inline-block;padding:4px 11px;border-radius:999px;font-size:15px;font-weight:750;background:#e8f5f2;color:#087463;margin-bottom:10px}
.teal{background:#eef9f6;border-color:#7ac2b5}.blue{background:#eef6fb;border-color:#8dbbd6}.amber{background:#fff8ea;border-color:#e2b15b}.rose{background:#fff1ef;border-color:#df9a8e}
.arrow{display:flex;align-items:center;justify-content:center;font-size:46px;color:#75afa5;font-weight:400}
.flex{display:flex;align-items:stretch}.col{flex:1;display:flex;flex-direction:column;gap:14px}.mid{display:flex;align-items:center;min-height:450px}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:#0b8b78;margin-right:9px}.dot.b{background:#2e83b7}.dot.a{background:#cf8a2b}.dot.r{background:#bf5b4d}
ul{margin:0;padding-left:25px}li{margin:7px 0}
"""
FIGURES = {}

FIGURES[1] = """
<div class="fig" id="fig1" style="position:relative">
  <div class="kicker"><span>PVDP · MANUSCRIPT FIGURE 1</span><span>DRAFT · 20 DEC 2026</span></div>
  <h1>PVDP connects independent resources to a shared virus record and multiple access routes</h1>
  <div class="flex" style="gap:22px;height:620px">
    <div class="col" style="width:30%">
      <div class="badge">PUBLIC SOURCES</div>
      <div class="card teal"><h3>Sequence &amp; structure</h3><p>Nucleotide archives, reference proteins, experimental and predicted structures</p></div>
      <div class="card blue"><h3>Taxonomy &amp; hosts</h3><p>Viral taxonomy, host links and curation resources</p></div>
      <div class="card amber"><h3>Disease &amp; management</h3><p>Host, vector, disease, control and regulatory records</p></div>
      <div class="card rose"><h3>Literature</h3><p>Publications, citations and indexed domain documents</p></div>
    </div>
    <div class="arrow" style="width:60px">→</div>
    <div class="col" style="width:36%">
      <div class="badge">INDEPENDENTLY MAINTAINED PVDP LAYERS</div>
      <div class="card" style="border-color:#65ae9f"><h3>Record-management framework</h3><p><span class="dot"></span>Archival entries<br><span class="dot"></span>Non-redundant reference collection<br><span class="dot"></span>Species-representative records</p></div>
      <div class="card"><h3>Virus-centred profiles</h3><p>Sequence, taxonomy, host/vector, transmission, disease, control and literature context</p></div>
      <div class="card"><h3>Release &amp; provenance</h3><p>Layer-specific units, source dates, versioned snapshots, checksums and known exceptions</p></div>
    </div>
    <div class="arrow" style="width:60px">→</div>
    <div class="col" style="width:32%">
      <div class="badge">ACCESS ROUTES</div>
      <div class="card teal"><h3>Browser workbench &amp; reports</h3><p>User-supplied records → interactive result → documented files</p></div>
      <div class="card blue"><h3>Virus profiles &amp; search</h3><p>Browsable, linked resources for plant-virus interpretation</p></div>
      <div class="card amber"><h3>AI assistant &amp; Agent</h3><p>Retrieval-grounded answers and task-oriented access</p></div>
      <div class="card rose"><h3>Programmatic access</h3><p>REST API · MCP service · documented agent skills</p></div>
    </div>
  </div>
  <div class="footer"><span>Contributions are separated: external sources and algorithms, PVDP record framework, user-facing reporting and access interfaces.</span><span>1 / 4</span></div>
</div>
"""

FIGURES[2] = """
<div class="fig" id="fig2" style="position:relative">
  <div class="kicker"><span>PVDP · MANUSCRIPT FIGURE 2</span><span>DRAFT · 20 DEC 2026</span></div>
  <h1>A report distinguishes what was computed from what was retrieved</h1>
  <div class="flex" style="gap:18px;height:610px">
    <div class="col" style="width:23%">
      <div class="badge">1 · USER INPUT</div>
      <div class="card blue"><h3>Record + task</h3><p>Nucleotide or related data</p><ul><li>Input record</li><li>Selected workflow</li><li>Visible parameters</li></ul></div>
      <div class="small" style="margin-top:10px">Public demo inputs are separate from private tasks.</div>
    </div>
    <div class="arrow" style="width:42px">→</div>
    <div class="col" style="width:24%">
      <div class="badge">2 · ANALYSIS</div>
      <div class="card teal"><h3>Browser workbench</h3><p>Identification, consensus, classification, annotation, comparative or structural analysis</p></div>
      <div class="small" style="margin-top:10px">Reused algorithms are named as such; the report exposes available tool context.</div>
    </div>
    <div class="arrow" style="width:42px">→</div>
    <div class="col" style="width:32%">
      <div class="badge">3 · EVIDENCE-AWARE REPORT</div>
      <div class="card blue"><h3>Computed from input</h3><p>Matches, predictions, figures and fields produced in this task</p></div>
      <div class="card teal" style="margin-top:12px"><h3>Retrieved from PVDP</h3><p>Catalogue records, virus profiles and linked context</p></div>
      <div class="card amber" style="margin-top:12px"><h3>Source &amp; limitation panel</h3><p>Dates, missing coverage, definitions and cited publications where available</p></div>
    </div>
    <div class="arrow" style="width:42px">→</div>
    <div class="col" style="width:22%">
      <div class="badge">4 · USE</div>
      <div class="card rose"><h3>Inspect &amp; reuse</h3><ul><li>Filter and sort results</li><li>Open source/context links</li><li>Download documented tables</li><li>Interpret with limits visible</li></ul></div>
    </div>
  </div>
  <div class="footer"><span>Interpretation rule: a match or linked publication does not automatically validate every field or the user's sample.</span><span>2 / 4</span></div>
</div>
"""

FIGURES[3] = """
<div class="fig" id="fig3" style="position:relative">
  <div class="kicker"><span>PVDP · MANUSCRIPT FIGURE 3</span><span>DRAFT · 20 DEC 2026</span></div>
  <h1>Layer definition is part of the data-management method</h1>
  <div class="flex" style="gap:22px;height:610px">
    <div class="col" style="width:24%">
      <div class="badge">INGEST</div>
      <div class="card blue"><h3>Public sources</h3><p>Archives, taxonomy, host links, disease/control and literature</p></div>
      <div class="card"><h3>Source-native fields</h3><p>Accessions, names, dates, associations, citations and source links</p></div>
    </div>
    <div class="arrow" style="width:48px">→</div>
    <div class="col" style="width:28%">
      <div class="badge">RECONCILE</div>
      <div class="card teal"><h3>Identity &amp; nomenclature</h3><p>Shared keys connect records; aliases and unresolved mappings are recorded explicitly</p></div>
      <div class="card amber"><h3>Unit &amp; scope rules</h3><p>An accession, a taxon, a literature link and a disease record remain distinct objects</p></div>
      <div class="card rose"><h3>Missingness</h3><p>No record = not present at this layer; not a negative biological finding</p></div>
    </div>
    <div class="arrow" style="width:48px">→</div>
    <div class="col" style="width:34%">
      <div class="badge">LAYERED OUTPUTS</div>
      <div class="card teal"><h3><span class="dot"></span>Archival layer</h3><p>Source-facing records for traceability</p></div>
      <div class="card blue" style="margin-top:12px"><h3><span class="dot b"></span>Reference collection</h3><p>Reduced redundancy for reusable reference records</p></div>
      <div class="card amber" style="margin-top:12px"><h3><span class="dot a"></span>Species-representative layer</h3><p>Compact entry point for profiles and summaries</p></div>
      <div class="card" style="margin-top:12px"><h3>Virus profile</h3><p>Links the layers and source-specific context without collapsing their units</p></div>
    </div>
  </div>
  <div class="footer"><span>Counting rule: report each layer with its own unit and date. Published fixed editions are separated from the live service.</span><span>3 / 4</span></div>
</div>
"""

FIGURES[4] = """
<div class="fig" id="fig4" style="position:relative">
  <div class="kicker"><span>PVDP · MANUSCRIPT FIGURE 4</span><span>DRAFT · 20 DEC 2026</span></div>
  <h1>Validation is reported by component and by claim</h1>
  <div style="display:grid;grid-template-columns:1fr 1fr;gap:20px;height:610px">
    <div class="card teal"><div class="badge">DATA &amp; RELEASE</div><h3>Checks belong to a fixed edition</h3><ul><li>File digests and inventory fields</li><li>Record-to-metadata consistency</li><li>Mapping and audit alignment</li><li>Release gate: unresolved exceptions stay on hold</li></ul><p class="small" style="margin-top:12px">A continuously updated service is not itself a frozen manuscript snapshot.</p></div>
    <div class="card blue"><div class="badge">KNOWLEDGE QA · ARCHIVED INTERNAL PAIR</div><h3>594 paired questions</h3><ul><li>Full-credit automatic score: 432/594 → 474/594</li><li>+7.07 percentage points; McNemar p = 1.73 × 10⁻⁵</li><li>68 improved, 26 regressed</li><li>Citation-anchor matches: 569/594 → 566/594</li></ul><p class="small" style="margin-top:10px">Machine-generated and machine-scored within one model family; not independent expert accuracy.</p></div>
    <div class="card amber"><div class="badge">RETRIEVAL &amp; ENGINEERING</div><h3>Component-scoped checks</h3><ul><li>Retrieval: 558 top-ten hits / 596 archived queries</li><li>Agent: 155-case functional smoke test</li><li>Browser, render, API/MCP and documentation checks</li></ul><p class="small" style="margin-top:10px">Different corpus versions and interface logs do not establish comparative accuracy or user benefit.</p></div>
    <div class="card rose"><div class="badge">PROSPECTIVE INDEPENDENT EVALUATION</div><h3>Reported only after real returns</h3><ul><li>Independent expert scoring</li><li>User task comparison</li><li>Human–agent evaluation</li></ul><p class="small" style="margin-top:12px">No completed independent result is asserted in this draft. Protocol, recruitment and complete returns govern what can be claimed.</p></div>
  </div>
  <div class="footer"><span>Evidence boundary: public reachability, internal automation and independent validation answer different questions.</span><span>4 / 4</span></div>
</div>
"""

def page_html(body):
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{BASE_CSS}</style></head><body>{body}</body></html>"

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width":1600,"height":1000}, device_scale_factor=1)
    for i, body in FIGURES.items():
        hp = HERE / f"figure-{i}.html"
        hp.write_text(page_html(body), encoding="utf-8")
        page.goto(hp.as_uri(), wait_until="load")
        png = HERE / f"Figure{i}.png"
        page.locator(f"#fig{i}").screenshot(path=str(png))
        Image.open(png).convert("RGB").save(HERE / f"Figure{i}.pdf", "PDF", resolution=150.0)
        print(f"Figure{i}", Image.open(png).size, png.stat().st_size, (HERE/f"Figure{i}.pdf").stat().st_size)
    browser.close()
