# -*- coding: utf-8 -*-
"""Headless phylodynamics endpoints for the Evolution Analysis workbench.

Adds, on top of the existing vgv_jobs Flask service:

  POST /jobs/<job_id>/temporal     run EvoTempo Mantel + RTT and DeepPoW Mode A on a job
  GET  /jobs/<job_id>/temporal     fetch result JSON (?format=csv|pdf for downloads)
  POST /phylo/bets                 EvoTempo BETS log-marginal-likelihood comparison
  POST /phylo/drt                  EvoTempo DRT randomized BEAST XML generator (zip)
  GET  /phylo/drt/<id>/download    download generated XML zip
  POST /phylo/deeppow/mode-b       DeepPoW Mode B posterior-ensemble PoW calibration
  GET  /phylo/jobs/<id>            status/result of an async phylo upload job
  GET  /phylo/jobs/<id>/download   download calibrated trees / result JSON
  GET  /phylo/catalog              machine-readable tool catalogue (MCP/agent docs)
  GET  /phylo/health               R runtime readiness

All heavy work runs through Rscript (`tools/phylo_temporal_runner.R`) using the
vendored MIT-licensed DeepPoW / EvoTempo cores in `tools/phylo_vendor/`.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, Response, jsonify, request, send_file

VGV_JOB_RE = re.compile(r"^vgv_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$")
PHYLO_JOB_RE = re.compile(r"^phylo_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$")

MAX_BETS_TEXT = 2 * 1024 * 1024
MAX_DRT_XML = 5 * 1024 * 1024
MAX_DRT_CLUSTERS = 1 * 1024 * 1024
MAX_MODE_B_RATE = 12 * 1024 * 1024
MAX_MODE_B_TREES = 35 * 1024 * 1024
MAX_MODE_B_HKY = 12 * 1024 * 1024
PHYLO_UPLOAD_TTL = float(os.environ.get("VGV_PHYLO_UPLOAD_TTL_DAYS", "3")) * 86400
MODE_B_FILES = {
    "calibrated_trees.nexus", "calibrated_trees.nwk",
    "calibrated_trees.trees", "result.json",
}
VIRUS_MUMAX = {"RNA": 3.65e-2, "ssDNA": 2.0e-2, "dsDNA": 3.0e-3}


def _error(message, status=400, **extra):
    body = {"ok": False, "error": message}
    body.update(extra)
    return jsonify(body), status


def _clean_text(value, limit, name, required=True):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError("%s must be a text string" % name)
    raw = value.encode("utf-8")
    if len(raw) > limit:
        raise ValueError("%s is too large (limit %d bytes)" % (name, limit))
    if required and not value.strip():
        raise ValueError("%s is required" % name)
    return value


def _clamp_int(value, lo, hi, default):
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _extract_mle(text):
    """Same logic as EvoTempo mod04_BETS extract_mle_from_log()."""
    lines = text.splitlines()[:5000]
    matches = [ln for ln in lines if re.search(r"marginal\s*(likelihood|L)", ln, re.I)]
    if not matches:
        return None
    m = re.search(r"[-+]?[0-9]+\.?[0-9]*([eE][-+]?[0-9]+)?", matches[-1])
    return float(m.group(0)) if m else None


def _bet_evidence(log_bf):
    if log_bf > 5:
        return "very_strong", "Very strong support for temporal signal (heterochronous model favored)"
    if log_bf > 3:
        return "strong", "Strong support for temporal signal (heterochronous model favored)"
    if log_bf > 1:
        return "positive", "Positive support for temporal signal"
    if log_bf > 0:
        return "weak", "Weak / inconclusive evidence for temporal signal"
    if log_bf == 0:
        return "equal", "Equal marginal-likelihood support for both models"
    return "against", "Evidence against temporal signal (isochronous model favored)"


def _write_json_atomic(path, obj):
    tmp = path + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _prune_upload_dirs(root):
    """Drop async upload jobs older than the TTL (mirrors 3-day job retention)."""
    if not os.path.isdir(root):
        return
    cutoff = time.time() - PHYLO_UPLOAD_TTL
    for name in os.listdir(root):
        if not PHYLO_JOB_RE.match(name):
            continue
        d = os.path.join(root, name)
        try:
            st = os.stat(d)
            if st.st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _temporal_csv(doc):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["section", "metric", "value"])
    def add(section, key, value):
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        w.writerow([section, key, "" if value is None else value])
    m = doc.get("mantel") or {}
    for k in ("ok", "r", "p", "confounded", "n_pairs", "n_tips", "nreps", "method", "error"):
        if k in m:
            add("mantel", k, m.get(k))
    r = doc.get("rtt") or {}
    for k in ("ok", "r_value", "r_squared", "clock_rate", "tmrca", "rms", "p_value", "n_tips", "nreps", "method", "error"):
        if k in r:
            add("rtt", k, r.get(k))
    p = doc.get("deeppow") or {}
    for k in ("ok", "mu_0", "mu_infty", "k", "delta_aic", "delta_bic", "aic_pow", "aic_const",
              "bic_pow", "bic_const", "rss_pow", "rss_const", "n_branches", "n_branches_raw",
              "status", "label", "message", "source", "error"):
        if k in p:
            add("deeppow", k, p.get(k))
    rob = p.get("robustness") or {}
    for k in ("ok", "lambda_shift"):
        if k in rob:
            add("deeppow_robustness", k, rob.get(k))
    add("meta", "generated", doc.get("generated"))
    add("meta", "n_tips", doc.get("n_tips"))
    return out.getvalue()


def make_phylo_blueprint(ctx):
    """Build the blueprint; ctx carries host app helpers from app.py."""
    job_dir = ctx["job_dir"]
    set_stage = ctx["set_stage"]
    read_status = ctx["read_status"]
    phylo_jobs_root = ctx.setdefault(
        "phylo_jobs_root", os.path.join(ctx["EVO_ROOT"], "phylo_jobs"))
    rscript = ctx.get("rscript") or os.environ.get(
        "VGV_PHYLO_RSCRIPT", "/opt/miniconda3/envs/phylo_temporal/bin/Rscript")
    runner = ctx.get("runner") or os.path.join(ctx["ROOT"], "tools", "phylo_temporal_runner.R")
    pool = ThreadPoolExecutor(max_workers=2)
    ctx["pool"] = pool

    bp = Blueprint("phylo_api", __name__)

    # ------------------------------------------------------------------
    # Existing evolution job: temporal signal + TDRP (EvoTempo + DeepPoW A)
    # ------------------------------------------------------------------
    def _run_temporal_job(job_id, nreps, rtt_nreps):
        try:
            d = job_dir(job_id)
            tree = os.path.join(d, "tree.nwk")
            aln = os.path.join(d, "aligned.fa")
            dates = os.path.join(d, "dates.tsv")
            timetree = os.path.join(d, "timetree.nwk")
            if not os.path.exists(timetree):
                timetree = os.path.join(d, "treetime", "timetree.nwk")
            divtree = os.path.join(d, "treetime", "divergence_tree.nwk")
            rates = os.path.join(d, "branch_rates.tsv")
            # EvoTempo Mantel/RTT run on aligned.fa (TN93 + NJ, independent of
            # the clock tree); fall back to divergence_tree.nwk if alignment is absent.
            genetic_tree = divtree if os.path.exists(divtree) else tree
            if not ((os.path.exists(aln) or os.path.exists(genetic_tree))
                    and os.path.exists(dates) and os.path.exists(timetree)):
                raise ValueError("TreeTime dating outputs missing; run Date first")
            out_tmp = os.path.join(d, "temporal.json.tmp")
            pdf_tmp = os.path.join(d, "temporal.pdf.tmp")
            cmd = [rscript, runner, "evolution",
                   "--tree", genetic_tree, "--timetree", timetree, "--dates", dates,
                   "--out", out_tmp, "--pdf", pdf_tmp,
                   "--nreps", str(nreps), "--rtt-nreps", str(rtt_nreps)]
            if os.path.exists(aln):
                cmd += ["--alignment", aln]
            if os.path.exists(divtree):
                cmd += ["--divtree", divtree]
            if os.path.exists(rates):
                cmd += ["--rates", rates]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            if not os.path.exists(out_tmp):
                raise RuntimeError("R runner produced no result: " + (proc.stderr or proc.stdout)[-600:])
            doc = _read_json(out_tmp)
            if not doc:
                raise RuntimeError("R runner result is not valid JSON")
            if not doc.get("ok"):
                raise RuntimeError(doc.get("error") or "temporal analysis failed")
            if os.path.exists(pdf_tmp):
                os.replace(pdf_tmp, os.path.join(d, "temporal.pdf"))
            os.replace(out_tmp, os.path.join(d, "temporal.json"))
            try:
                with open(os.path.join(d, "temporal_summary.csv"), "w", encoding="utf-8", newline="") as fh:
                    fh.write(_temporal_csv(doc))
            except Exception:
                pass
            compact = {
                "generated": doc.get("generated"),
                "n_tips": doc.get("n_tips"),
                "mantel": {k: v for k, v in (doc.get("mantel") or {}).items() if k != "points"},
                "rtt": {k: v for k, v in (doc.get("rtt") or {}).items() if k != "points"},
                "deeppow": {k: v for k, v in (doc.get("deeppow") or {}).items()
                            if k not in ("points", "curve")},
                "has_pdf": os.path.exists(os.path.join(d, "temporal.pdf")),
            }
            set_stage(job_id, "temporal", "done",
                      message="Temporal & TDRP analysis done", temporal=compact)
        except Exception as exc:
            set_stage(job_id, "temporal", "error", message=str(exc)[:600])
            try:
                for tmp in ("temporal.json.tmp", "temporal.pdf.tmp"):
                    p = os.path.join(job_dir(job_id), tmp)
                    if os.path.exists(p):
                        os.remove(p)
            except Exception:
                pass

    @bp.route("/jobs/<job_id>/temporal", methods=["GET", "POST", "OPTIONS"])
    def job_temporal(job_id):
        if request.method == "OPTIONS":
            return ("", 204)
        if not VGV_JOB_RE.match(job_id):
            return _error("bad job id", 400)
        st = read_status(job_id)
        if not st:
            return _error("job not found", 404)
        d = job_dir(job_id)
        if request.method == "POST":
            stages = st.get("stages") or {}
            if stages.get("temporal") == "running":
                return _error("temporal analysis already running", 409)
            payload = request.get_json(silent=True) or {}
            nreps = _clamp_int(payload.get("nreps"), 50, 10000, 1000)
            rtt_nreps = _clamp_int(
                payload.get("rtt_nreps") if payload.get("rtt_nreps") is not None else nreps,
                0, 10000, nreps)
            if not os.path.exists(os.path.join(d, "tree.nwk")) or not os.path.exists(os.path.join(d, "dates.tsv")):
                return _error("TreeTime dating outputs missing; run Date first", 409)
            set_stage(job_id, "temporal", "running", message="EvoTempo + DeepPoW Mode A")
            pool.submit(_run_temporal_job, job_id, nreps, rtt_nreps)
            return jsonify({"ok": True, "job_id": job_id, "status": "running"}), 202
        fmt = (request.args.get("format") or "json").lower()
        result_path = os.path.join(d, "temporal.json")
        if fmt == "csv":
            if not os.path.exists(result_path):
                return _error("temporal result not found", 404)
            doc = _read_json(result_path) or {}
            return Response(_temporal_csv(doc), mimetype="text/csv",
                            headers={"Content-Disposition": 'attachment; filename="%s.temporal.csv"' % job_id})
        if fmt == "pdf":
            pdf = os.path.join(d, "temporal.pdf")
            if not os.path.exists(pdf):
                return _error("temporal pdf not found", 404)
            return send_file(pdf, mimetype="application/pdf", as_attachment=True,
                             download_name="%s.temporal.pdf" % job_id)
        if os.path.exists(result_path):
            doc = _read_json(result_path)
            if doc:
                return jsonify(doc)
        return jsonify({"ok": False, "status": (st.get("stages") or {}).get("temporal") or "not_run"})

    # ------------------------------------------------------------------
    # Upload tools
    # ------------------------------------------------------------------
    def _new_upload_id():
        return "phylo_" + time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]

    @bp.route("/phylo/catalog", methods=["GET"])
    def phylo_catalog():
        return jsonify({
            "ok": True,
            "tools": [
                {
                    "name": "evolution_temporal_signal",
                    "kind": "job_stage",
                    "endpoint": "POST /tools/evolution/api/jobs/<job_id>/temporal",
                    "result_endpoint": "GET /tools/evolution/api/jobs/<job_id>/temporal",
                    "requires": "existing evolution job with TreeTime dating done",
                    "does": "EvoTempo Mantel test + root-to-tip regression with permutation",
                    "downloads": ["?format=json", "?format=csv", "?format=pdf"],
                },
                {
                    "name": "evolution_tdrp",
                    "kind": "job_stage",
                    "endpoint": "POST /tools/evolution/api/jobs/<job_id>/temporal",
                    "requires": "existing evolution job with TreeTime dating done",
                    "does": "DeepPoW Mode A TDRP diagnostics (mu0, mu_infty, k, Delta AIC/BIC, robustness, traffic light) using TreeTime branch rates",
                },
                {
                    "name": "deeppow_mode_b",
                    "kind": "async_job",
                    "endpoint": "POST /tools/evolution/api/phylo/deeppow/mode-b",
                    "status_endpoint": "GET /tools/evolution/api/phylo/jobs/<id>",
                    "download_endpoint": "GET /tools/evolution/api/phylo/jobs/<id>/download?file=calibrated_trees.nexus",
                    "requires": "BEAST rate .log (meanRate), posterior .trees, HKY .log (for HKY85)",
                    "limits": {"rate_log_bytes": MAX_MODE_B_RATE, "trees_bytes": MAX_MODE_B_TREES,
                               "hky_log_bytes": MAX_MODE_B_HKY, "sample_size": [10, 200]},
                },
                {
                    "name": "evotempo_drt_xml",
                    "kind": "sync",
                    "endpoint": "POST /tools/evolution/api/phylo/drt",
                    "download_endpoint": "GET /tools/evolution/api/phylo/drt/<id>/download",
                    "requires": "BEAST 1.x/2.x XML template; optional clusters CSV",
                    "limits": {"xml_bytes": MAX_DRT_XML, "nreps": [1, 100]},
                    "note": "Generates randomized-date XMLs only; run BEAST externally.",
                },
                {
                    "name": "evotempo_bets",
                    "kind": "sync",
                    "endpoint": "POST /tools/evolution/api/phylo/bets",
                    "requires": "BEAST path-sampling/stepping-stone log files or explicit log MLE values",
                    "does": "log(BF) = logML_heterochronous - logML_isochronous (Kass & Raftery scale)",
                },
            ],
            "runtime": {
                "rscript": rscript,
                "runner": runner,
                "ready": os.path.exists(rscript) and os.path.exists(runner),
            },
            "citations": [
                "EvoTempo: Li et al. 2026 (manuscript in preparation); Murray et al. 2016 MEE",
                "DeepPoW: Zhang et al. 2026 (manuscript in preparation); Ghafari et al. 2021 Current Biology",
            ],
        })

    @bp.route("/phylo/health", methods=["GET"])
    def phylo_health():
        ok = os.path.exists(rscript) and os.path.exists(runner)
        return jsonify({"ok": ok, "rscript": rscript, "rscript_exists": os.path.exists(rscript),
                        "runner": runner, "runner_exists": os.path.exists(runner),
                        "upload_dir": phylo_jobs_root})

    @bp.route("/phylo/bets", methods=["POST", "OPTIONS"])
    def evotempo_bets():
        if request.method == "OPTIONS":
            return ("", 204)
        payload = request.get_json(silent=True) or {}
        try:
            het_log = _clean_text(payload.get("het_log"), MAX_BETS_TEXT, "het_log", required=False) or ""
            iso_log = _clean_text(payload.get("iso_log"), MAX_BETS_TEXT, "iso_log", required=False) or ""
            het = payload.get("het_mle")
            iso = payload.get("iso_mle")
            if het is None and het_log:
                het = _extract_mle(het_log)
            if iso is None and iso_log:
                iso = _extract_mle(iso_log)
            if het is None or iso is None:
                return _error("provide het_mle/iso_mle or log files containing 'marginal likelihood'", 400)
            het = float(het); iso = float(iso)
            if not (abs(het) < 1e12 and abs(iso) < 1e12):
                return _error("MLE values out of range", 400)
        except ValueError as exc:
            return _error(str(exc), 400)
        log_bf = het - iso
        evidence, conclusion = _bet_evidence(log_bf)
        return jsonify({
            "ok": True,
            "tool": "evotempo_bets",
            "het_mle": het,
            "iso_mle": iso,
            "log_bf": log_bf,
            "evidence": evidence,
            "conclusion": conclusion,
            "method": "log(BF) = logML(heterochronous) - logML(isochronous); Kass & Raftery (1995) scale",
            "note": "Compare alongside model adequacy, sampling design and marginal-likelihood estimation uncertainty; this alone does not prescribe a clock model.",
        })

    @bp.route("/phylo/drt", methods=["POST", "OPTIONS"])
    def evotempo_drt():
        if request.method == "OPTIONS":
            return ("", 204)
        payload = request.get_json(silent=True) or {}
        try:
            xml = _clean_text(payload.get("xml"), MAX_DRT_XML, "xml")
            clusters = _clean_text(payload.get("clusters_csv"), MAX_DRT_CLUSTERS, "clusters_csv", required=False) or ""
            nreps = _clamp_int(payload.get("nreps"), 1, 100, 20)
            prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(payload.get("prefix") or "DRT"))[:40] or "DRT"
            method = str(payload.get("cluster_method") or "murray").lower()
            if method not in ("murray", "tipdatingbeast"):
                raise ValueError("cluster_method must be murray or tipdatingbeast")
        except ValueError as exc:
            return _error(str(exc), 400)
        _prune_upload_dirs(phylo_jobs_root)
        pid = _new_upload_id()
        d = os.path.join(phylo_jobs_root, pid)
        os.makedirs(d, exist_ok=True)
        xml_path = os.path.join(d, "input.xml")
        with open(xml_path, "w", encoding="utf-8") as fh:
            fh.write(xml)
        cmd = [rscript, runner, "drt", "--xml", xml_path, "--outdir", os.path.join(d, "xmls"),
               "--prefix", prefix, "--nreps", str(nreps), "--out", os.path.join(d, "result.json"),
               "--cluster-method", method]
        if clusters.strip():
            cl_path = os.path.join(d, "clusters.csv")
            with open(cl_path, "w", encoding="utf-8") as fh:
                fh.write(clusters)
            cmd += ["--clusters-csv", cl_path]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except Exception as exc:
            return _error("DRT runner failed: %s" % str(exc)[:300], 500, id=pid)
        res = _read_json(os.path.join(d, "result.json"))
        if not res:
            return _error("DRT runner produced no result", 500, id=pid,
                          detail=(proc.stderr or proc.stdout)[-400:])
        if not res.get("ok"):
            return _error(res.get("error") or "DRT generation failed", 400, id=pid)
        zpath = os.path.join(d, "drt_xmls.zip")
        xdir = os.path.join(d, "xmls")
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in sorted(os.listdir(xdir)):
                if name.endswith(".xml"):
                    zf.write(os.path.join(xdir, name), arcname=name)
        res.update({
            "id": pid,
            "download_path": "/phylo/drt/%s/download" % pid,
            "filename": "%s_DRT_xml.zip" % prefix,
            "zip_bytes": os.path.getsize(zpath),
            "note": "Run the generated XMLs externally with BEAST to complete the date-randomisation test.",
        })
        _write_json_atomic(os.path.join(d, "result.json"), res)
        return jsonify(res)

    @bp.route("/phylo/drt/<jid>/download", methods=["GET"])
    def evotempo_drt_download(jid):
        if not PHYLO_JOB_RE.match(jid):
            return _error("bad job id", 400)
        zpath = os.path.join(phylo_jobs_root, jid, "drt_xmls.zip")
        if not os.path.exists(zpath):
            return _error("DRT zip not found", 404)
        res = _read_json(os.path.join(phylo_jobs_root, jid, "result.json")) or {}
        return send_file(zpath, mimetype="application/zip", as_attachment=True,
                         download_name=res.get("filename") or ("%s_DRT_xml.zip" % jid))

    @bp.route("/phylo/drt/<jid>", methods=["GET"])
    def evotempo_drt_status(jid):
        if not PHYLO_JOB_RE.match(jid):
            return _error("bad job id", 400)
        res = _read_json(os.path.join(phylo_jobs_root, jid, "result.json"))
        if not res:
            return _error("DRT job not found", 404)
        return jsonify(res)

    # ---------------- DeepPoW Mode B (async) ----------------
    def _run_modeb_job(pid, d, sub_model, mumax, sample_size, seed, cores):
        status_path = os.path.join(d, "status.json")
        started = time.time()
        try:
            cmd = [rscript, runner, "modeb",
                   "--rate-log", os.path.join(d, "rate.log"),
                   "--trees", os.path.join(d, "trees.trees"),
                   "--sub-model", sub_model,
                   "--mumax", str(mumax),
                   "--sample-size", str(sample_size),
                   "--seed", str(seed), "--cores", str(cores),
                   "--outdir", d, "--out", os.path.join(d, "result.json")]
            hky = os.path.join(d, "hky.log")
            if os.path.exists(hky):
                cmd += ["--hky-log", hky]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
            res = _read_json(os.path.join(d, "result.json"))
            if not res:
                raise RuntimeError("R runner produced no result: " + (proc.stderr or proc.stdout)[-500:])
            if not res.get("ok"):
                raise RuntimeError(res.get("error") or "Mode B failed")
            files = {}
            for name in MODE_B_FILES - {"result.json"}:
                if os.path.exists(os.path.join(d, name)):
                    files[name] = "/phylo/jobs/%s/download?file=%s" % (pid, name)
            res["downloads"] = files
            res["download_paths"] = files
            _write_json_atomic(os.path.join(d, "result.json"), res)
            st = {"id": pid, "tool": "deeppow_mode_b", "status": "done",
                  "created": started, "finished": time.time(), "result": res}
        except Exception as exc:
            st = {"id": pid, "tool": "deeppow_mode_b", "status": "error",
                  "created": started, "finished": time.time(), "error": str(exc)[:600]}
        _write_json_atomic(status_path, st)

    @bp.route("/phylo/deeppow/mode-b", methods=["POST", "OPTIONS"])
    def deeppow_mode_b():
        if request.method == "OPTIONS":
            return ("", 204)
        payload = request.get_json(silent=True) or {}
        try:
            rate_log = _clean_text(payload.get("rate_log"), MAX_MODE_B_RATE, "rate_log")
            trees = _clean_text(payload.get("trees"), MAX_MODE_B_TREES, "trees")
            hky_log = _clean_text(payload.get("hky_log"), MAX_MODE_B_HKY, "hky_log", required=False) or ""
            sub_model = str(payload.get("sub_model") or "HKY").upper()
            if sub_model not in ("HKY", "JC69"):
                raise ValueError("sub_model must be HKY or JC69")
            if sub_model == "HKY" and not hky_log.strip():
                raise ValueError("hky_log is required when sub_model is HKY")
            if payload.get("mu_max") not in (None, ""):
                mumax = float(payload.get("mu_max"))
            else:
                vt = str(payload.get("virus_type") or "RNA").strip()
                if vt not in VIRUS_MUMAX:
                    raise ValueError("virus_type must be RNA, ssDNA, dsDNA or supply mu_max")
                mumax = VIRUS_MUMAX[vt]
            if not (0 < mumax <= 1):
                raise ValueError("mu_max must be in (0, 1]")
            sample_size = _clamp_int(payload.get("sample_size"), 10, 200, 50)
            seed = _clamp_int(payload.get("seed"), 1, 2**31 - 1, 42)
            cores = _clamp_int(payload.get("cores"), 1, 2, 2)
        except ValueError as exc:
            return _error(str(exc), 400)
        _prune_upload_dirs(phylo_jobs_root)
        pid = _new_upload_id()
        d = os.path.join(phylo_jobs_root, pid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "rate.log"), "w", encoding="utf-8") as fh:
            fh.write(rate_log)
        with open(os.path.join(d, "trees.trees"), "w", encoding="utf-8") as fh:
            fh.write(trees)
        if hky_log.strip():
            with open(os.path.join(d, "hky.log"), "w", encoding="utf-8") as fh:
                fh.write(hky_log)
        _write_json_atomic(os.path.join(d, "status.json"), {
            "id": pid, "tool": "deeppow_mode_b", "status": "running",
            "created": time.time(),
            "params": {"sub_model": sub_model, "mu_max": mumax,
                       "sample_size": sample_size, "seed": seed, "cores": cores},
        })
        pool.submit(_run_modeb_job, pid, d, sub_model, mumax, sample_size, seed, cores)
        return jsonify({
            "ok": True, "job_id": pid, "status": "running", "tool": "deeppow_mode_b",
            "status_path": "/phylo/jobs/%s" % pid,
        }), 202

    @bp.route("/phylo/jobs/<jid>", methods=["GET"])
    def phylo_job_status(jid):
        if not PHYLO_JOB_RE.match(jid):
            return _error("bad job id", 400)
        st = _read_json(os.path.join(phylo_jobs_root, jid, "status.json"))
        if not st:
            return _error("phylo job not found", 404)
        return jsonify(st)

    @bp.route("/phylo/jobs/<jid>/download", methods=["GET"])
    def phylo_job_download(jid):
        if not PHYLO_JOB_RE.match(jid):
            return _error("bad job id", 400)
        name = os.path.basename(request.args.get("file") or "")
        if name not in MODE_B_FILES:
            return _error("file not allowed", 400)
        path = os.path.join(phylo_jobs_root, jid, name)
        if not os.path.exists(path):
            return _error("file not found", 404)
        mime = "application/json" if name.endswith(".json") else "text/plain"
        return send_file(path, mimetype=mime, as_attachment=True,
                         download_name="%s.%s" % (jid, name))

    return bp


def register_phylo_blueprint(app, ctx):
    """Register the phylodynamics blueprint on the vgv_jobs Flask app.

    Mode B accepts up to ~60 MB of BEAST text in one JSON body; nginx caps
    /tools/evolution/api/phylo/ separately, so raising Flask's own ceiling here
    does not widen any other route.
    """
    try:
        cur = int(app.config.get("MAX_CONTENT_LENGTH") or 0)
        app.config["MAX_CONTENT_LENGTH"] = max(cur, 64 * 1024 * 1024)
    except Exception:
        pass
    bp = make_phylo_blueprint(ctx)
    app.register_blueprint(bp)
    return bp
