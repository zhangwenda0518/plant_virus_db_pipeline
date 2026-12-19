# -*- coding: utf-8 -*-
"""Unit tests for the shared capability-link access helpers."""
import os
import sys

from flask import Flask, request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src', 'web', 'tools'))

import pvdb_sso


def _ctx(monkeypatch, cookie=""):
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret")
    app = Flask(__name__)
    headers = {"Cookie": cookie} if cookie else {}
    return app.test_request_context("/", headers=headers)


def test_guest_cookie_can_read_any_job_but_only_manage_own(monkeypatch):
    guest = "g_" + "a" * 32
    with _ctx(monkeypatch, "pvdb_guest=" + guest):
        assert pvdb_sso.can_access_job(request, owner=guest)
        assert pvdb_sso.can_access_job(request, owner="g_" + "b" * 32)
        assert pvdb_sso.can_manage_job(request, owner=guest)
        assert not pvdb_sso.can_manage_job(request, owner="g_" + "b" * 32)


def test_account_uid_can_read_any_job_but_only_manage_own(monkeypatch):
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret")
    cookie = "pvdb_sso=" + pvdb_sso.sign_session("u_123", "u@example.com")
    with _ctx(monkeypatch, cookie):
        assert pvdb_sso.can_access_job(request, owner="u_123", user_id="u_123")
        assert pvdb_sso.can_access_job(request, owner="u_456", user_id="u_456")
        assert pvdb_sso.can_manage_job(request, owner="u_123", user_id="u_123")
        assert not pvdb_sso.can_manage_job(request, owner="u_456", user_id="u_456")


def test_legacy_job_is_capability_only(monkeypatch):
    with _ctx(monkeypatch):
        assert pvdb_sso.can_access_job(request, allow_legacy=True)
        assert pvdb_sso.can_access_job(request, allow_legacy=False)
        assert pvdb_sso.can_manage_job(request, allow_legacy=True)
        assert not pvdb_sso.can_manage_job(request, allow_legacy=False)


def test_owner_dir_name_is_safe_and_stable():
    assert pvdb_sso.owner_dir_name("g_" + "a" * 32) == "g_" + "a" * 32
    assert pvdb_sso.owner_dir_name("") == "_anonymous"
    assert "/" not in pvdb_sso.owner_dir_name("../evil")
    assert "\\" not in pvdb_sso.owner_dir_name("..\evil")
    first = pvdb_sso.owner_dir_name("a/b")
    second = pvdb_sso.owner_dir_name("a_b")
    assert first != second  # sanitising must not collide
