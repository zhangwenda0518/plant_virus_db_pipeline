"""Public intake for the Submit Data page.

The static page (``src/web/site/submit.html``) posts one JSON document here.  Every
submission is stored as ``pending`` in the ``submissions`` table and reviewed
by an administrator at ``/admin/submissions``; nothing reaches the reference
tables until it is approved.  The GitHub issue flow stays available as a
fallback for file attachments (FASTA / PDB / photos), which this endpoint
deliberately does not transport.

Endpoints (``/submit/api`` prefix)::

    POST /submissions          create a pending submission
    GET  /submissions/<id>     status lookup for the submitter

Spam control is layered: nginx rate limiting in front, an in-store per-IP /
per-guest / per-account quota here, and a honeypot field in the form.
"""
from __future__ import annotations

import re
import time
import urllib.parse
import uuid

from flask import Blueprint, jsonify, request, session

import pvdb_sso

# Field rules per submission type.  The required keys are the same ones the
# static form marks with ``data-required="1"``.
TYPES = {
    "sequence": {
        "label": "Sequence",
        "required": ("Accession",),
        "title_keys": ("Accession", "Species_NCBI", "Species_ICTV"),
    },
    "photo": {
        "label": "Photo",
        "required": ("Virus",),
        "title_keys": ("Virus", "Symptom_EN"),
    },
    "structure": {
        "label": "Structure",
        "required": ("Virus_protein",),
        "title_keys": ("Virus_protein", "PDB_ID"),
    },
    "primer": {
        "label": "Primer",
        "required": ("Virus", "Forward", "Reverse"),
        "title_keys": ("Virus", "Primer_name"),
    },
}

KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
ID_RE = re.compile(r"^sub_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_BODY = 64 * 1024
MAX_FIELDS = 48
MAX_VALUE = 4000
MAX_TITLE = 240
MAX_CONTRIBUTOR = 120
MAX_EMAIL = 254
MAX_NOTE = 2000
# Deliberately generous for a human, tight enough to blunt scripted spam.
DEFAULT_LIMITS = {
    "ip_hour": 30,
    "ip_day": 120,
    "guest_day": 30,
    "user_day": 60,
}


def _clean_text(value, limit):
    text = "" if value is None else str(value)
    text = "".join(ch for ch in text
                   if ch in "\n\t" or ord(ch) >= 32)
    return text.strip()[:limit]


def _client_ip():
    forwarded = (request.headers.get("X-Real-IP")
                 or request.headers.get("X-Forwarded-For") or "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.remote_addr or "")[:64]


def _same_origin():
    """Reject JSON POSTs triggered by another site.  No Origin is fine for
    same-origin navigations and the test client."""
    origin = request.headers.get("Origin") or ""
    if not origin:
        return True
    try:
        origin_host = urllib.parse.urlsplit(origin).hostname or ""
        req_host = urllib.parse.urlsplit("//" + (request.host or "")).hostname or ""
    except ValueError:
        return False
    return bool(origin_host and req_host and origin_host == req_host)


def make_submissions_blueprint(ctx):
    bp = Blueprint("pvdb_submissions", __name__, url_prefix="/submit/api")
    store = ctx["store"]
    guest_owner = ctx["guest_owner"]
    limits = dict(DEFAULT_LIMITS)
    limits.update(ctx.get("limits") or {})

    @bp.after_request
    def _no_store(resp):
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def _err(message, status, code):
        return jsonify({"ok": False, "error": message, "code": code}), status

    def current_user():
        uid = session.get("uid")
        if not uid:
            sso = pvdb_sso.current_user(request) or {}
            uid = sso.get("uid")
        if not uid:
            return None
        user = store.get_user(uid)
        if not user or (user.get("status") or "active") != "active":
            return None
        return user

    @bp.route("/submissions", methods=["POST"])
    def create_submission():
        if not _same_origin():
            return _err("Cross-origin submissions are not accepted.",
                        403, "cross_origin")
        if not request.is_json:
            return _err("Send application/json.", 415, "bad_content_type")
        length = request.content_length or 0
        if length > MAX_BODY:
            return _err("Submission is too large (limit 64 KB).",
                        413, "too_large")
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _err("Malformed JSON body.", 400, "bad_payload")

        # Honeypot: real users never fill a field named "website".  Pretend
        # success so bots do not learn the field is a trap.
        if _clean_text(data.get("website"), 200):
            return jsonify({"ok": True, "id": "", "status": "pending"}), 201

        stype = _clean_text(data.get("type"), 32).lower()
        spec = TYPES.get(stype)
        if not spec:
            return _err("Unknown submission type.", 400, "bad_type")

        raw_fields = data.get("fields")
        if raw_fields is None:
            raw_fields = {k: v for k, v in data.items()
                          if k not in ("type", "contributor", "email", "website")}
        if not isinstance(raw_fields, dict):
            return _err("fields must be an object.", 400, "bad_payload")

        fields = {}
        for key, value in raw_fields.items():
            if not isinstance(key, str) or not KEY_RE.match(key):
                continue
            if key in ("type", "contributor", "email", "website"):
                continue
            if isinstance(value, (dict, list, tuple, set)):
                return _err("Field %s must be a string." % key,
                            400, "bad_payload")
            text = _clean_text(value, MAX_VALUE)
            if text:
                fields[key] = text
        if not fields:
            return _err("The submission has no fields.", 400, "empty")
        if len(fields) > MAX_FIELDS:
            return _err("Too many fields (limit %d)." % MAX_FIELDS,
                        400, "too_many_fields")

        missing = [k for k in spec["required"] if not fields.get(k)]
        if missing:
            return _err("Missing required field(s): " + ", ".join(missing),
                        400, "missing_required")

        contributor = _clean_text(
            data.get("contributor") or fields.pop("Contributor", ""),
            MAX_CONTRIBUTOR)
        email = _clean_text(
            data.get("email") or fields.pop("Email", ""), MAX_EMAIL).lower()
        if email and not EMAIL_RE.match(email):
            return _err("Invalid email address.", 400, "bad_email")

        title = ""
        for key in spec["title_keys"]:
            if fields.get(key):
                title = fields[key][:MAX_TITLE]
                break
        title = title or spec["label"]

        user = current_user()
        guest = "" if user else guest_owner()
        ip = _client_ip()

        if ip and store.count_submissions(
                3600, ip=ip) >= int(limits["ip_hour"]):
            return _err("Too many submissions from this address; try again later.",
                        429, "rate_limited")
        if ip and store.count_submissions(86400, ip=ip) >= int(limits["ip_day"]):
            return _err("Daily submission limit reached for this address.",
                        429, "rate_limited")
        if guest and store.count_submissions(
                86400, guest=guest) >= int(limits["guest_day"]):
            return _err("Daily submission limit reached for this browser.",
                        429, "rate_limited")
        if user and store.count_submissions(
                86400, user_id=user["id"]) >= int(limits["user_day"]):
            return _err("Daily submission limit reached for this account.",
                        429, "rate_limited")

        now = time.strftime("%Y%m%d_%H%M%S", time.localtime())
        sid = "sub_%s_%s" % (now, uuid.uuid4().hex[:8])
        store.insert_submission(
            sid=sid, stype=stype, title=title, payload=fields,
            contributor=contributor, email=email,
            user_id=user["id"] if user else "", guest=guest, ip=ip)
        return jsonify({
            "ok": True, "id": sid, "status": "pending", "type": stype,
            "message": "Submission received. An administrator will review it.",
        }), 201

    @bp.route("/submissions/<sid>", methods=["GET"])
    def submission_status(sid):
        if not ID_RE.match(sid or ""):
            return _err("Bad submission id.", 400, "bad_id")
        sub = store.get_submission(sid)
        if not sub:
            return _err("Submission not found.", 404, "not_found")
        note = (sub.get("review_note") or "")[:MAX_NOTE]
        return jsonify({
            "ok": True,
            "id": sub["id"],
            "type": sub["type"],
            "title": sub.get("title") or "",
            "status": sub.get("status") or "pending",
            "created": sub.get("created"),
            "reviewed_at": sub.get("reviewed_at"),
            "review_note": note,
        })

    return bp
