"""Fail-closed request identity for private PVDP Agent workspaces.

The browser scope is a namespace / stale-page guard, never a credential.
Only the server SSO helper decides which owner can read or change data.
"""

import hashlib
import re

from flask import abort, jsonify, request


def browser_scope(owner):
    return hashlib.sha256(("pvdp-browser-preferences-v1:" + owner).encode("utf-8")).hexdigest()[:32]


def _stop(status, code, message):
    response = jsonify(ok=False, code=code, error=message)
    response.status_code = status
    response.headers["X-PVDP-Session"] = code
    response.headers["Cache-Control"] = "no-store"
    abort(response)


def private_identity(sso):
    # Use a request-local value, including for a guest receiving their first cookie.
    cached = request.environ.get("pvdp.agent.identity")
    if cached is not None:
        return cached
    try:
        owner, user, cookie = sso.owner_and_user(request)
        if not isinstance(owner, str) or not owner.strip() or owner == "web_anonymous":
            raise ValueError("no owner")
        if user is not None:
            if not isinstance(user, dict) or user.get("uid") != owner or cookie is not None:
                raise ValueError("inconsistent account")
        elif not re.fullmatch(r"g_[0-9a-f]{32}", owner) or (cookie is not None and cookie != owner):
            raise ValueError("inconsistent guest")
    except Exception:
        _stop(503, "identity_unavailable", "Workspace identity unavailable. Please try again.")
    expected = request.headers.get("X-PVDP-Workspace")
    if expected is not None and expected != browser_scope(owner):
        _stop(409, "identity_changed", "Workspace session changed. Reopen the Agent.")
    identity = owner, user, cookie
    request.environ["pvdp.agent.identity"] = identity
    return identity


def install_privacy(app):
    if app.extensions.get("pvdp_private_responses"):
        return
    app.extensions["pvdp_private_responses"] = True

    @app.after_request
    def private_responses(response):
        if request.path.startswith("/api/agent/"):
            response.cache_control.no_store = True
            response.vary.add("Cookie")
        return response
