#!/usr/bin/env python3
"""VHIRPrimerLab web app: page + JSON APIs.

Serves the full upstream feature set on top of the external GPL-3.0
VHIRPrimerLab CLI (design / region design / gene tiling / primer check).
"""

import io
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from Bio import SeqIO
from flask import jsonify, redirect, request, send_file, send_from_directory

SERVICE_DIR = Path(__file__).resolve().parent
STATIC_DIR = SERVICE_DIR / "static"
CACHE_DIR = Path(os.environ.get("PVDB_VHIR_CACHE") or (SERVICE_DIR / "cds_cache" / "vhir"))
SSO_QUOTA_DB = str(SERVICE_DIR / "_sso.sqlite")
SSO_DAILY_JOBS = int(os.environ.get("PVDB_VHIR_DAILY_JOBS", "50"))

MAX_SEQS = 500
MAX_SEQ_LEN = 35_000
MAX_BACKGROUND_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
DOWNLOAD_FILES = {"primers.tsv", "amplicons.tsv", "pairs.tsv", "scheme.bed", "report.txt",
                  "alignment.fasta", "check.tsv", "results.tsv"}
_JOB_RE = re.compile(r"^[0-9a-f]{12}$")
_ACC_RE = re.compile(r"^[A-Za-z]{1,2}_?[A-Za-z0-9]{2,}\.[0-9]+$")
_EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

_search_cache = {}
_search_lock = threading.Lock()

# Same short catalogue as the upstream web app (organisms.json).
CATALOGUE = [
    "NC_039199.1", "NC_038235.1", "NC_001781.1",
    "NC_045512.2", "NC_026433.1", "NC_026434.1",
]


def _sso_user(req):
    try:
        import pvdb_sso
        return pvdb_sso.current_user(req) or {}
    except Exception:
        return {}


def _sso_owner(req):
    """SSO uid when signed in, otherwise the shared pvdb_guest cookie."""
    uid = _sso_user(req).get("uid") or ""
    if uid:
        return uid
    try:
        return req.cookies.get("pvdb_guest") or ""
    except Exception:
        return ""


def _can_read_status(status):
    """Primer/VHIR job reads are capability links: job ID grants access."""
    return bool(status)


def _quota_gate(req):
    user = _sso_user(req)
    if not user.get("uid"):
        return None
    try:
        import pvdb_sso
        ok, used = pvdb_sso.quota_consume(SSO_QUOTA_DB, "vhir", user["uid"], SSO_DAILY_JOBS)
    except Exception:
        return None
    if not ok:
        return jsonify({"error": "daily VHIRPrimerLab limit reached for this account",
                        "used": used, "limit": SSO_DAILY_JOBS}), 429
    return None


def _fasta_stats(text):
    n, longest, cur = 0, 0, 0
    for line in text.splitlines():
        if line.startswith(">"):
            n += 1
            longest = max(longest, cur)
            cur = 0
        else:
            cur += len(line.strip())
    return n, max(longest, cur)


def _job_dir(app, job_id):
    mgr = app.config.get("design_mgr")
    if not mgr or not _JOB_RE.match(job_id or ""):
        return None
    try:
        path = (Path(mgr.job_dir(job_id)) if hasattr(mgr, "job_dir")
                else Path(mgr.jobs_dir) / job_id).resolve()
        path.relative_to(Path(mgr.jobs_dir).resolve())
        return path if path.is_dir() else None
    except (ValueError, OSError):
        return None


def _species_fasta(app, name):
    mgr = app.config.get("design_mgr")
    if not mgr:
        return None
    root = Path(mgr.species_dir)
    if not root.exists():
        return None
    candidate = (root / (name + ".fasta")).resolve()
    try:
        candidate.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    if not candidate.exists():
        matches = sorted(root.glob("*%s*.fasta" % name[:30]))
        candidate = matches[0] if matches else None
    if not candidate or not candidate.exists():
        return None
    return candidate.read_text(encoding="utf-8", errors="replace")


def _ncbi_get(url, params, timeout=25):
    resp = requests.get(url, params=params, timeout=timeout,
                        headers={"User-Agent": "PlantVirusDB-VHIR/1.0"})
    resp.raise_for_status()
    return resp.text


def _ncbi_search(query):
    q = (query or "").strip()
    if not q:
        return []
    key = q.lower()
    now = time.time()
    with _search_lock:
        hit = _search_cache.get(key)
        if hit and now - hit[1] < 3600:
            return hit[0]

    if _ACC_RE.match(q):
        term = q
    else:
        term = '"%s"[Organism] AND (complete genome[Title] OR RefSeq[filter])' % q
    data = json.loads(_ncbi_get(_EUTILS + "/esearch.fcgi", {
        "db": "nuccore", "term": term, "retmax": 10, "retmode": "json"}))
    ids = data.get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []
    summ = json.loads(_ncbi_get(_EUTILS + "/esummary.fcgi", {
        "db": "nuccore", "id": ",".join(ids), "retmode": "json"}))
    out = []
    for uid in ids:
        item = summ.get("result", {}).get(uid, {})
        if not item:
            continue
        out.append({
            "id": uid,
            "accession": item.get("accessionversion") or item.get("caption", ""),
            "title": item.get("title", ""),
            "length": int(item.get("slen") or 0),
        })
    with _search_lock:
        _search_cache[key] = (out, now)
    return out


def _record_payload(rec):
    """Genome FASTA + CDS features from one Biopython SeqRecord."""
    genes = []
    for index, feature in enumerate(rec.features, 1):
        if feature.type != "CDS" or len(feature.location.parts) == 0:
            continue
        quals = feature.qualifiers
        start = int(feature.location.start) + 1
        end = int(feature.location.end)
        strand = 1 if feature.location.strand != -1 else -1
        name = (quals.get("gene") or quals.get("locus_tag") or
                quals.get("product") or ["CDS %d" % index])[0]
        genes.append({
            "name": str(name),
            "product": str((quals.get("product") or [""])[0]),
            "start": start, "end": end, "strand": strand, "length": end - start + 1,
        })
    seq = str(rec.seq).upper().replace("U", "T")
    return {
        "accession": rec.id,
        "title": rec.description,
        "length": len(seq),
        "fasta": ">%s %s\n%s\n" % (rec.id, rec.description.replace("\n", " "), seq),
        "genes": genes,
    }


def _ncbi_fetch(accession):
    acc = (accession or "").strip()
    if not _ACC_RE.match(acc):
        raise ValueError("invalid accession")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / (re.sub(r"[^A-Za-z0-9._-]", "_", acc) + ".json")
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    text = _ncbi_get(_EUTILS + "/efetch.fcgi", {
        "db": "nuccore", "id": acc, "rettype": "gb", "retmode": "text"})
    records = list(SeqIO.parse(io.StringIO(text), "genbank"))
    if not records:
        raise ValueError("no GenBank record for %s" % acc)
    payload = _record_payload(records[0])
    cache_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def _kmers(seq, k=21):
    seq = "".join(ch for ch in seq.upper() if ch in "ACGT")
    if len(seq) < k:
        return set()
    step = max(1, (len(seq) - k) // 2_000_000 + 1)
    return {seq[i:i + k] for i in range(0, len(seq) - k + 1, step)}


def _fasta_seq(text):
    return "".join(line.strip() for line in (text or "").splitlines()
                   if line and not line.startswith(">"))


def _best_match(reference, accessions):
    """Rank GenBank records by the fraction of reference k-mers they contain."""
    ref = _kmers(reference)
    if not ref:
        return []

    def score(acc):
        payload = _ncbi_fetch(acc)
        cand = _kmers(_fasta_seq(payload.get("fasta", "")))
        if not cand:
            return None
        return (len(ref & cand) / len(ref), payload)

    hits = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(score, acc) for acc in dict.fromkeys(accessions)]
        for future in as_completed(futures):
            try:
                hit = future.result()
            except Exception:
                continue
            if hit:
                hits.append(hit)
    hits.sort(key=lambda x: x[0], reverse=True)
    return hits


def _xlsx_rows(data):
    """Read the first worksheet of an .xlsx file without third-party packages."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        names = book.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(book.read("xl/sharedStrings.xml"))
            for si in root.findall(ns + "si"):
                shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
        sheets = sorted(n for n in names
                        if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheets:
            return []
        root = ET.fromstring(book.read(sheets[0]))
        rows = []
        for row in root.iter(ns + "row"):
            cells = []
            for cell in row.findall(ns + "c"):
                kind = cell.get("t")
                value = cell.find(ns + "v")
                if kind == "inlineStr":
                    text = "".join(t.text or "" for t in cell.iter(ns + "t"))
                elif value is None:
                    text = ""
                elif kind == "s":
                    try:
                        text = shared[int(value.text)]
                    except (IndexError, ValueError):
                        text = ""
                else:
                    text = value.text or ""
                cells.append(str(text).strip())
            if any(cells):
                rows.append(cells)
        return rows


def _primers_text_from_rows(rows):
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return ""
    first = " ".join(rows[0]).lower()
    if ("forward" in first or "fwd" in first) and len(rows[0]) >= 3:
        rows = rows[1:]
    lines = []
    for row in rows:
        cells = [c for c in row if c]
        if len(cells) >= 3:
            lines.append("\t".join(cells[:3]))
        elif len(cells) == 2:
            lines.append("\t".join(cells[:2]))
    return "\n".join(lines)


def register_vhir_routes(app):
    """Register the VHIRPrimerLab page and API endpoints."""

    @app.route("/vhir")
    def vhir_page():
        return send_from_directory(str(STATIC_DIR), "vhir.html")

    @app.route("/api/vhir/limits")
    def vhir_limits():
        return jsonify({"max_seqs": MAX_SEQS, "max_seq_len": MAX_SEQ_LEN,
                        "max_amplicons": 200, "max_background_bytes": MAX_BACKGROUND_BYTES})

    @app.route("/api/vhir/species")
    def vhir_species():
        mgr = app.config.get("design_mgr")
        if not mgr:
            return jsonify({"species": [], "error": "design service unavailable"}), 503
        return jsonify({"species": mgr.list_known_species(
            query=request.args.get("q", "").strip(), limit=80)})

    @app.route("/api/vhir/species-fasta/<path:species>")
    def vhir_species_fasta(species):
        fasta = _species_fasta(app, species)
        if not fasta:
            return jsonify({"error": "species FASTA not found"}), 404
        ids = [line[1:].strip().split()[0] for line in fasta.splitlines()
               if line.startswith(">") and line[1:].strip()]
        n, longest = _fasta_stats(fasta)
        return jsonify({"species": species, "fasta": fasta, "accession": ids[0] if ids else "",
                        "ids": ids, "n": n, "max_len": longest})

    @app.route("/api/vhir/ncbi")
    def vhir_ncbi_search():
        try:
            return jsonify({"results": _ncbi_search(request.args.get("q", ""))})
        except Exception as exc:
            return jsonify({"error": "NCBI search failed: %s" % exc}), 502

    @app.route("/api/vhir/ncbi/<path:accession>")
    def vhir_ncbi_fetch(accession):
        try:
            return jsonify(_ncbi_fetch(accession))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"error": "NCBI fetch failed: %s" % exc}), 502

    @app.route("/api/vhir/genbank", methods=["POST"])
    def vhir_genbank():
        upload = request.files.get("file")
        if not upload:
            return jsonify({"error": "GenBank file is required"}), 400
        raw = upload.read()
        if len(raw) > MAX_UPLOAD_BYTES:
            return jsonify({"error": "file larger than 20 MB"}), 400
        try:
            records = list(SeqIO.parse(io.StringIO(raw.decode("utf-8", errors="replace")),
                                       "genbank"))
        except Exception as exc:
            return jsonify({"error": "could not parse GenBank: %s" % exc}), 400
        if not records:
            return jsonify({"error": "no GenBank record found"}), 400
        return jsonify(_record_payload(records[0]))

    @app.route("/api/vhir/best-match", methods=["POST"])
    def vhir_best_match():
        data = request.get_json(silent=True) or {}
        reference = (data.get("reference") or "").strip()
        if not reference or not re.fullmatch(r"[ACGTNacgtn\s-]+", reference):
            return jsonify({"error": "a nucleotide reference sequence is required"}), 400
        query = (data.get("query") or "").strip()
        accessions = list(CATALOGUE)
        if query:
            if _ACC_RE.match(query):
                accessions.insert(0, query)
            else:
                try:
                    accessions += [hit["accession"] for hit in _ncbi_search(query)[:6]]
                except Exception:
                    pass
        hits = _best_match(reference, accessions)
        if not hits:
            return jsonify({"error": "no reference record could be compared"}), 404
        score, payload = hits[0]
        if score < 0.05:
            return jsonify({"error": "no reference record shares enough sequence with your reference"}), 404
        result = dict(payload)
        result["score"] = round(score, 3)
        result["shared_pct"] = round(score * 100, 1)
        return jsonify(result)

    @app.route("/api/vhir/primers-parse", methods=["POST"])
    def vhir_primers_parse():
        upload = request.files.get("file")
        if not upload:
            return jsonify({"error": "file is required"}), 400
        raw = upload.read()
        if len(raw) > MAX_UPLOAD_BYTES:
            return jsonify({"error": "file larger than 20 MB"}), 400
        name = (upload.filename or "").lower()
        if name.endswith((".xlsx", ".xlsm")):
            try:
                text = _primers_text_from_rows(_xlsx_rows(raw))
            except Exception as exc:
                return jsonify({"error": "could not read Excel file: %s" % exc}), 400
        else:
            text = raw.decode("utf-8", errors="replace")
        if not text.strip():
            return jsonify({"error": "no primer rows found"}), 400
        return jsonify({"text": text})

    @app.route("/api/vhir/example.fasta")
    def vhir_example():
        return send_from_directory(str(STATIC_DIR), "vhir_example.fasta",
                                   mimetype="text/plain")

    @app.route("/api/vhir/submit", methods=["POST"])
    def vhir_submit():
        mgr = app.config.get("design_mgr")
        if not mgr:
            return jsonify({"error": "design service unavailable"}), 503
        denied = _quota_gate(request)
        if denied:
            return denied

        mode = (request.form.get("mode") or "tile").lower()
        if mode not in ("tile", "regions", "genes", "check"):
            return jsonify({"error": "unknown mode"}), 400
        try:
            settings = json.loads(request.form.get("settings") or "{}")
        except ValueError:
            return jsonify({"error": "settings must be JSON"}), 400

        fasta_text = request.form.get("fasta_text") or ""
        upload = request.files.get("fasta")
        if upload:
            fasta_text = upload.read().decode("utf-8", errors="replace")
        if not fasta_text.strip():
            return jsonify({"error": "FASTA sequences are required"}), 400
        if len(fasta_text.encode("utf-8")) > MAX_UPLOAD_BYTES:
            return jsonify({"error": "FASTA larger than 20 MB"}), 400
        n_seqs, longest = _fasta_stats(fasta_text)
        if n_seqs < 1:
            return jsonify({"error": "no FASTA records found"}), 400
        if n_seqs > MAX_SEQS:
            return jsonify({"error": "too many sequences: %d (limit %d)" % (n_seqs, MAX_SEQS)}), 400
        if longest > MAX_SEQ_LEN:
            return jsonify({"error": "sequence too long: %d bp (limit %d)" % (longest, MAX_SEQ_LEN)}), 400

        primers_text = request.form.get("primers_text") or ""
        primers_file = request.files.get("primers_file")
        if primers_file:
            primers_text = primers_file.read().decode("utf-8", errors="replace")
        if mode == "check" and not primers_text.strip():
            return jsonify({"error": "primer pairs are required for check mode"}), 400

        background_bytes = None
        background = request.files.get("background")
        if background:
            background_bytes = background.read()
            if len(background_bytes) > MAX_BACKGROUND_BYTES:
                return jsonify({"error": "background FASTA larger than 10 MB"}), 400

        try:
            job_id = mgr.submit(
                fasta_text=fasta_text,
                species_name=request.form.get("species_name") or "",
                design_mode="CONSENSUS",
                options={"mode": mode, "settings": settings},
                primers_text=primers_text,
                background_bytes=background_bytes,
                user_id=_sso_user(request).get("uid", ""),
                owner=_sso_owner(request),
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"job_id": job_id, "status": "submitted"})

    @app.route("/api/vhir/status/<job_id>")
    def vhir_status(job_id):
        mgr = app.config.get("design_mgr")
        status = mgr.status(job_id) if mgr else None
        if not status:
            return jsonify({"error": "job not found"}), 404
        if not _can_read_status(status):
            return jsonify({"error": "forbidden"}), 403
        return jsonify(status)

    @app.route("/api/vhir/results/<job_id>")
    def vhir_results(job_id):
        mgr = app.config.get("design_mgr")
        if not mgr:
            return jsonify({"error": "design service unavailable"}), 503
        status = mgr.status(job_id)
        if not status:
            return jsonify({"error": "job not found"}), 404
        if not _can_read_status(status):
            return jsonify({"error": "forbidden"}), 403
        if status.get("status") != "completed":
            return jsonify({"error": "job not completed", "status": status.get("status")}), 400
        job_dir = _job_dir(app, job_id)
        if not job_dir:
            return jsonify({"error": "job directory not found"}), 404
        results_file = Path(status.get("results_json") or (job_dir / "results.json"))
        if not results_file.exists():
            results_file = job_dir / "results.json"
        if not results_file.exists():
            return jsonify({"error": "results not found"}), 404
        payload = json.loads(results_file.read_text(encoding="utf-8"))
        payload["job_id"] = job_id
        payload["species_name"] = status.get("species_name", "")
        payload["files"] = sorted(DOWNLOAD_FILES & {
            p.name for p in job_dir.iterdir() if p.is_file()})
        return jsonify(payload)

    @app.route("/api/vhir/download/<job_id>/<path:name>")
    def vhir_download(job_id, name):
        if name not in DOWNLOAD_FILES:
            return jsonify({"error": "unknown file"}), 404
        mgr = app.config.get("design_mgr")
        status = mgr.status(job_id) if mgr else None
        if not status:
            return jsonify({"error": "job not found"}), 404
        if not _can_read_status(status):
            return jsonify({"error": "forbidden"}), 403
        job_dir = _job_dir(app, job_id)
        if not job_dir:
            return jsonify({"error": "job not found"}), 404
        path = job_dir / name
        if not path.exists():
            return jsonify({"error": "file not found"}), 404
        return send_file(path, as_attachment=True, download_name=name)
