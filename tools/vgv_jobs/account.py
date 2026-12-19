"""Optional user accounts for the evolution job service.

Guest use keeps working exactly as before.  Registering only adds continuity:
jobs created in the same browser before login are claimed by the account, and
later jobs can be found from any device under "My jobs".

Roles (2026-12-05): an account is ``user`` by default; ``admin`` accounts are
granted either by listing the email in ``VGV_ADMIN_EMAILS`` or by another
administrator in /admin/users.  The old client-side view switch is no
longer a separate identity: it is an admin-only view of the same login, and
the /admin console authenticates with the same account session (the legacy
admin password remains as a bootstrap fallback).
"""
from __future__ import annotations

import glob
import hmac
import os
import re
import shutil
import sqlite3
import time
import urllib.parse
import uuid
from functools import wraps

from flask import (Blueprint, jsonify, redirect, render_template_string, request,
                   session)
from markupsafe import escape
from werkzeug.security import check_password_hash, generate_password_hash

import pvdb_sso
import ui

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
MAX_PASSWORD = 256
MAX_EMAIL = 254
JOB_KINDS = {"date": "TreeTime", "phylogeo": "Phylogeography"}
STATE_LABELS = {
    "queued": ("Queued", "排队中"),
    "running": ("Running", "运行中"),
    "done": ("Done", "已完成"),
    "error": ("Error", "失败"),
    "cancelled": ("Cancelled", "已取消"),
}
# Compared against when the identifier is unknown, so a miss costs the same
# PBKDF2 work as a wrong password (no account-existence timing oracle).
DUMMY_HASH = generate_password_hash("pvdb-dummy-password", method="pbkdf2:sha256")

# --------------------------------------------------------------------------- #
# Layout
# --------------------------------------------------------------------------- #
SHELL = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ title }} · PVDP</title>
<style>{{ css|safe }}</style>
</head>
<body class="pvdb-console" data-i18n-doc="{{ title }} · PVDP|{{ title_zh }} · 植物病毒数据库">
<script src="/lib/site-nav.js?v=14" data-footer="off"></script>
<div class="app">
  <header class="topnav">
    <a class="top-brand" href="/" title="Platform home｜平台首页">
      <span class="brand-mark">PV</span>
      <span><b>PVDP</b><small data-i18n="Account console · platform home ↗|账号控制台 · 平台首页 ↗">Account console · platform home ↗</small></span>
    </a>
    <div class="crumb"><a href="/account/" data-i18n="Account|账号">Account</a><span class="sep">/</span><b>{{ crumb }}</b></div>
    <div class="topbar-right">
      {% if is_admin %}<span class="badge admin" data-i18n="Admin|管理员">Admin</span>{% endif %}
      <details class="user-menu">
        <summary aria-label="Account menu" data-i18n-aria="Account menu|账号菜单"><span class="avatar">{{ 'A' if is_admin else 'U' }}</span><span class="um-mail">{{ email }}</span><span class="caret">▼</span></summary>
        <div class="menu-pop">
          <div class="menu-who"><b>{{ email }}</b><span>{{ role_label(role) }}</span></div>
          <a href="/account/" data-i18n="My jobs|我的任务">My jobs</a>
          <a href="/task-center/" data-i18n="Task Center|任务中心">Task Center</a>
          <a href="/account/password" data-i18n="Change password|修改密码">Change password</a>
          {% if is_admin %}<a href="/admin/" data-i18n="Admin console|管理后台">Admin console</a>{% endif %}
          <form method="post" action="/account/logout"><button class="danger" type="submit" data-i18n="Sign out|退出登录">Sign out</button></form>
        </div>
      </details>
    </div>
  </header>
  <aside class="sidebar">
    <nav class="side-nav">
      <div class="side-group">
        <div class="side-label" data-i18n="Workspace|工作区">Workspace</div>
        <a class="side-link {{ 'active' if active == 'jobs' else '' }}" href="/account/">{{ icon('jobs')|safe }}<span data-i18n="My jobs|我的任务">My jobs</span><span class="side-count">{{ job_count }}</span></a>
        <a class="side-link" href="/task-center/">{{ icon('grid')|safe }}<span data-i18n="Task Center|任务中心">Task Center</span></a>
        <a class="side-link {{ 'active' if active == 'security' else '' }}" href="/account/password">{{ icon('shield')|safe }}<span data-i18n="Security|账号安全">Security</span></a>
      </div>
      {% if is_admin %}
      <div class="side-group">
        <div class="side-label" data-i18n="Administration|管理">Administration</div>
        <a class="side-link {{ 'active' if active == 'admin-jobs' else '' }}" href="/admin/">{{ icon('grid')|safe }}<span data-i18n="Jobs|任务">Jobs</span></a>
        <a class="side-link {{ 'active' if active == 'admin-users' else '' }}" href="/admin/users">{{ icon('users')|safe }}<span data-i18n="Users|用户">Users</span></a>
        <a class="side-link" href="/dev/">{{ icon('terminal')|safe }}<span data-i18n="Admin console|管理控制台">Admin console</span></a>
      </div>
      {% endif %}
    </nav>
    <div class="side-footer">
      <a class="side-link" href="/">{{ icon('home')|safe }}<span data-i18n="Platform home|平台首页">Platform home</span></a>
      <a class="side-link" href="/tools/evolution/">{{ icon('grid')|safe }}<span data-i18n="Virus-Evolution|病毒进化">Virus-Evolution</span></a>
      <form method="post" action="/account/logout"><button class="side-link as-btn" type="submit">{{ icon('logout')|safe }}<span data-i18n="Sign out|退出登录">Sign out</span></button></form>
    </div>
  </aside>
  <main class="main" id="main">
    <div class="content">
      <div class="page-head">
        <div><h1 class="page-title">{{ heading }}</h1><p class="sub">{{ subheading|safe }}</p></div>
        {% if actions %}<div class="page-actions">{{ actions|safe }}</div>{% endif %}
      </div>
      {% if error %}<div class="notice err">{{ error }}</div>{% endif %}
      {% if message %}<div class="notice ok">{{ message }}</div>{% endif %}
      {{ body|safe }}
    </div>
  </main>
</div>
<script>
document.addEventListener('click', function (e) {
  document.querySelectorAll('details.user-menu[open]').forEach(function (d) {
    if (!d.contains(e.target)) d.removeAttribute('open');
  });
});
</script>
</body>
</html>"""

LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · PVDP</title><style>{{ css|safe }}</style></head>
<body class="pvdb-auth" data-i18n-doc="Sign in · PVDP|登录 · PVDP"><script src="/lib/site-nav.js?v=14" data-footer="off"></script>
<div class="auth-page"><div class="auth-card">
  <div class="auth-brand"><span class="brand-mark">PV</span><span><b>PVDP</b><small data-i18n="Platform account|平台账号">Platform account</small></span></div>
  <h1 data-i18n="Sign in|登录">Sign in</h1>
  <p class="auth-sub" data-i18n-html="Accounts are optional. You can keep using guest mode without signing in; after signing in you can see your jobs on any device, and jobs submitted in this browser before sign-in are claimed automatically.<br>Administrators can sign in with the username <b>admin</b> and the administrator password.|账号为可选项。您不登录也可以继续使用访客模式；登录后可在任意设备查看自己的任务，并自动认领本浏览器之前提交的任务。<br>管理员可直接使用用户名 <b>admin</b> + 管理员密码登录。">Accounts are optional. You can keep using guest mode without signing in; after signing in you can see your jobs on any device, and jobs submitted in this browser before sign-in are claimed automatically.<br>Administrators can sign in with the username <b>admin</b> and the administrator password.</p>
  {% if error %}<div class="notice err">{{ error }}</div>{% endif %}
  {% if message %}<div class="notice ok">{{ message }}</div>{% endif %}
  <form method="post" class="auth-form">
    <div><label for="email" data-i18n="Email / admin username|邮箱 / 管理员用户名">Email / admin username</label><input id="email" type="text" inputmode="email" name="email" value="{{ email or '' }}" placeholder="you@example.com or admin" data-i18n-ph="you@example.com or admin|you@example.com 或 admin" maxlength="254" autocomplete="username" required autofocus></div>
    <div><label for="password" data-i18n="Password|密码">Password</label><input id="password" type="password" name="password" maxlength="256" autocomplete="current-password" required></div>
    <button class="btn primary block" type="submit" data-i18n="Sign in|登录">Sign in</button>
  </form>
  <div class="auth-links"><span><span data-i18n="No account?|还没有账号？">No account?</span> <a href="/account/register" data-i18n="Register|注册">Register</a></span><a href="/" data-i18n="Guest mode →|访客模式 →">Guest mode →</a><a href="/" data-i18n="Platform home →|平台首页 →">Platform home →</a></div>
  <div class="auth-divider"></div>
  <p class="auth-foot" data-i18n="Administrators sign in here too — the admin console appears in the account menu.|管理员使用同一入口登录；登录后可从账号菜单进入管理控制台。">Administrators sign in here too — the admin console appears in the account menu.</p>
</div></div></body></html>"""

REGISTER_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Create account · PVDP</title><style>{{ css|safe }}</style></head>
<body class="pvdb-auth" data-i18n-doc="Create account · PVDP|注册 · PVDP"><script src="/lib/site-nav.js?v=14" data-footer="off"></script>
<div class="auth-page"><div class="auth-card">
  <div class="auth-brand"><span class="brand-mark">PV</span><span><b>PVDP</b><small data-i18n="Platform account|平台账号">Platform account</small></span></div>
  <h1 data-i18n="Create account|注册">Create account</h1>
  <p class="auth-sub" data-i18n-html="Optional registration: cross-device job history, higher quotas and future notifications. You can submit jobs without registering. Password must be at least {{ min_password }} characters.|可选注册：用于跨设备任务历史、更高配额和后续通知。不注册也能正常提交任务。至少 {{ min_password }} 位密码。">Optional registration: cross-device job history, higher quotas and future notifications. You can submit jobs without registering. Password must be at least {{ min_password }} characters.</p>
  {% if error %}<div class="notice err">{{ error }}</div>{% endif %}
  <form method="post" class="auth-form">
    <div><label for="email" data-i18n="Email|邮箱">Email</label><input id="email" type="email" name="email" value="{{ email or '' }}" maxlength="254" autocomplete="username" required autofocus></div>
    <div><label for="password" data-i18n="Password|密码">Password</label><input id="password" type="password" name="password" autocomplete="new-password" minlength="{{ min_password }}" maxlength="256" required></div>
    <div><label for="password2" data-i18n="Confirm password|确认密码">Confirm password</label><input id="password2" type="password" name="password2" autocomplete="new-password" minlength="{{ min_password }}" maxlength="256" required></div>
    <button class="btn primary block" type="submit" data-i18n="Register|注册">Register</button>
  </form>
  <div class="auth-links"><span><span data-i18n="Already registered?|已经注册？">Already registered?</span> <a href="/account/login" data-i18n="Sign in|登录">Sign in</a></span><a href="/" data-i18n="Guest mode →|访客模式 →">Guest mode →</a><a href="/" data-i18n="Platform home →|平台首页 →">Platform home →</a></div>
</div></div></body></html>"""

PASSWORD_BODY = """
<div class="card card-pad" style="max-width:560px">
  <form method="post" class="form-grid">
    <div class="field"><label for="current" data-i18n="Current password|当前密码">Current password</label><input class="input" id="current" type="password" name="current" maxlength="256" autocomplete="current-password" required></div>
    <div class="field"><label for="new" data-i18n="New password (min {{ min_password }})|新密码（至少 {{ min_password }} 位）">New password (min {{ min_password }})</label><input class="input" id="new" type="password" name="new" autocomplete="new-password" minlength="{{ min_password }}" maxlength="256" required></div>
    <div class="field"><label for="new2" data-i18n="Confirm new password|确认新密码">Confirm new password</label><input class="input" id="new2" type="password" name="new2" autocomplete="new-password" minlength="{{ min_password }}" maxlength="256" required></div>
    <div class="form-actions"><button class="btn primary" type="submit" data-i18n="Update password|更新密码">Update password</button><span class="hint" data-i18n="All devices will need to sign in again.|修改后所有设备需要重新登录。">All devices will need to sign in again.</span></div>
  </form>
</div>"""

JOBS_BODY = """
<div class="stats">
  <div class="stat"><span data-i18n="Total jobs|任务总数">Total jobs</span><b>{{ stats.total }}</b><small data-i18n="all submissions|全部提交">all submissions</small></div>
  <div class="stat"><span data-i18n="Running / queued|运行 / 排队">Running / queued</span><b>{{ stats.by_state.get('running', 0) + stats.by_state.get('queued', 0) }}</b><small data-i18n="in the pipeline|处理中">in the pipeline</small></div>
  <div class="stat"><span data-i18n="Completed|已完成">Completed</span><b>{{ stats.by_state.get('done', 0) }}</b><small data-i18n="ready to open|可打开">ready to open</small></div>
  <div class="stat"><span data-i18n="Failed|失败">Failed</span><b>{{ stats.by_state.get('error', 0) }}</b><small data-i18n="needs attention|需要处理">needs attention</small></div>
</div>
<div class="card table-card">
  <div class="toolbar">
    <input id="jobSearch" class="search" type="search" placeholder="Search job ID or title…" data-i18n-ph="Search job ID or title…|搜索任务 ID 或标题…" autocomplete="off">
    <select id="stateFilter" aria-label="Filter by state" data-i18n-aria="Filter by state|按状态筛选">
      <option value="" data-i18n="All states|全部状态">All states</option>
      <option value="queued" data-i18n="Queued|排队中">Queued</option><option value="running" data-i18n="Running|运行中">Running</option>
      <option value="done" data-i18n="Done|已完成">Done</option><option value="error" data-i18n="Error|失败">Error</option>
      <option value="cancelled" data-i18n="Cancelled|已取消">Cancelled</option>
    </select>
    <span class="toolbar-note" id="jobCount">{{ jobs|length }}</span>
    <a class="btn primary sm" href="/tools/evolution/" style="margin-left:auto" data-i18n="New analysis →|新建分析 →">New analysis →</a>
  </div>
  {% if jobs %}
  <div class="table-wrap">
  <table id="jobTable">
    <thead><tr><th data-i18n="Job|任务">Job</th><th data-i18n="Title|标题">Title</th><th data-i18n="State|状态">State</th><th data-i18n="Created|创建时间">Created</th><th class="right" data-i18n="Actions|操作">Actions</th></tr></thead>
    <tbody>
    {% for j in jobs %}
      <tr data-state="{{ j.state }}" data-text="{{ (j.id ~ ' ' ~ (j.title or ''))|lower }}">
        <td><span class="mono id">{{ j.id }}</span>{% if j.kind %}<span class="job-kind">{{ j.kind }}</span>{% endif %}</td>
        <td class="title-cell" title="{{ j.title or '' }}">{{ j.title or '—' }}</td>
        <td><span class="badge {{ j.state }}" data-i18n="{{ j.state_en }}|{{ j.state_zh }}">{{ j.state_en }}</span>{% if j.message and j.state == 'error' %}<span class="badge error" title="{{ j.message }}">!</span>{% endif %}</td>
        <td class="mono nowrap">{{ j.created_str }}</td>
        <td><div class="actions-cell">
          {% if j.state == 'done' %}<a class="btn ghost sm" href="/tools/evolution/?jobID={{ j.id }}" data-i18n="Open|打开">Open</a>{% endif %}
          <form class="inline" method="post" action="/account/jobs/{{ j.id }}/delete" onsubmit="return confirm(window.PVDB_i18n?PVDB_i18n.t('Delete this job and its files?','删除该任务及其文件？'):'Delete this job and its files?')"><button class="btn danger sm" type="submit" data-i18n="Delete|删除">Delete</button></form>
        </div></td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  </div>
  {% else %}
  <div class="empty" data-i18n-html="No jobs yet. <a href=&quot;/tools/evolution/&quot;>Start an analysis →</a>|还没有任务。<a href=&quot;/tools/evolution/&quot;>开始一次分析 →</a>">No jobs yet. <a href="/tools/evolution/">Start an analysis →</a></div>
  {% endif %}
</div>
<script>
(function () {
  var q = document.getElementById('jobSearch');
  var s = document.getElementById('stateFilter');
  var n = document.getElementById('jobCount');
  var rows = [].slice.call(document.querySelectorAll('#jobTable tbody tr'));
  if (!q || !s) return;
  function apply() {
    var text = (q.value || '').toLowerCase().trim();
    var state = s.value;
    var shown = 0;
    rows.forEach(function (row) {
      var ok = (!state || row.getAttribute('data-state') === state) &&
               (!text || (row.getAttribute('data-text') || '').indexOf(text) >= 0);
      row.style.display = ok ? '' : 'none';
      if (ok) shown += 1;
    });
    if (n) n.textContent = shown + ' / ' + rows.length;
  }
  q.addEventListener('input', apply);
  s.addEventListener('change', apply);
})();
</script>"""


def make_account_blueprint(ctx):
    bp = Blueprint("evo_account", __name__, url_prefix="/account")

    @bp.before_request
    def _same_origin_post():
        """Reject cross-site form POSTs (login CSRF, forced logout, …).

        SameSite=Lax already withholds cookies on cross-site POSTs; this is the
        second layer for endpoints that do not need an existing session
        (login / register).  Requests without an Origin header (older clients,
        curl) are left to the auth logic.
        """
        if request.method != "POST":
            return None
        origin = request.headers.get("Origin") or ""
        if not origin:
            return None
        try:
            origin_host = urllib.parse.urlsplit(origin).hostname or ""
            req_host = urllib.parse.urlsplit("//" + (request.host or "")).hostname or ""
        except ValueError:
            return ("Bad Origin", 400)
        if origin_host and req_host and origin_host != req_host:
            return ("Cross-origin POST blocked", 403)
        return None

    store = ctx["store"]
    guest_owner = ctx["guest_owner"]
    job_dir = ctx["job_dir"]
    out_dir = ctx["out_dir"]
    max_per_user_day = int(ctx.get("max_jobs_per_user_day", 50))
    admin_token = (ctx.get("admin_token") or "").strip()
    admin_password = (ctx.get("admin_password") or "").strip()
    admin_emails = {
        e.strip().lower() for e in (ctx.get("admin_emails") or "").split(",") if e.strip()
    }

    def ensure_admin_account(password: str):
        """Return the **independent** ``admin`` account, creating it once.

        Single-administrator policy: the row is created only when no active
        administrator exists.  If another administrator is already present the
        bootstrap login is refused rather than creating a second admin.  The
        row is a separate identity from the email accounts (including
        1771182368@qq.com): its own user row, its own jobs, its own admin
        console session.  The legacy /admin/login password session is
        unchanged.
        """
        user = store.get_user_by_email("admin")
        if user is None:
            if store.count_admins() >= 1:
                return None  # another administrator already owns the role
            try:
                store.create_user(
                    "u_" + uuid.uuid4().hex, "admin",
                    generate_password_hash(password, method="pbkdf2:sha256"),
                    role="admin")
            except sqlite3.IntegrityError:
                pass  # another worker won the race; reuse its row
            user = store.get_user_by_email("admin")
        elif (user.get("role") or "user") != "admin" and store.count_admins() == 0:
            # Restore the designated admin only when the platform has none.
            store.set_user_role(user["id"], "admin")
            user = store.get_user(user["id"])
        return user

    def is_admin(user) -> bool:
        return bool(user) and (user.get("role") or "user") == "admin"

    def current_user():
        uid = session.get("uid")
        auth_ts = session.get("auth_ts")
        if not uid:
            sso = pvdb_sso.current_user(request)
            if sso:
                uid = sso.get("uid")
                auth_ts = sso.get("iat")
                session["uid"] = uid
                session["auth_ts"] = auth_ts
                session.permanent = False
        if not uid:
            return None
        user = store.get_user(uid)
        if not user or (user.get("status") or "active") != "active":
            session.pop("uid", None)
            return None
        if float(auth_ts or 0) < float(user.get("revoked_before") or 0):
            # Password reset / account disablement revokes both the SSO cookie
            # and the Flask session on every device (plain sign-out is local).
            session.pop("uid", None)
            return None
        if "auth_ts" not in session:
            session["auth_ts"] = time.time()
        # VGV_ADMIN_EMAILS is a bootstrap grant, but only when the platform has
        # no administrator yet (single-administrator policy); never demote.
        if ((user.get("role") or "user") != "admin"
                and user["email"].lower() in admin_emails
                and store.count_admins() == 0):
            store.set_user_role(user["id"], "admin")
            user = store.get_user(user["id"])
        return user

    def signed_in(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                # Keep the query string too, so ?jobID=… / filters survive login.
                target = request.path
                if request.query_string:
                    target += "?" + request.query_string.decode("utf-8", "replace")
                return redirect("/account/login?next=" +
                                urllib.parse.quote(target, safe="/?=&"))
            return fn(user, *args, **kwargs)
        return wrapper

    def safe_next(value: str) -> str:
        """Only allow local absolute paths (no scheme, host, // or /\\)."""
        value = (value or "").strip()
        if not value:
            return "/account/"
        decoded = urllib.parse.unquote(value)
        if (not decoded.startswith("/") or decoded.startswith("//")
                or "\\" in decoded
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded)):
            return "/account/"
        return value

    def html(template: str, **kw):
        return render_template_string(template, **kw)

    def page(user, *, title, active, crumb, heading, subheading, body,
             actions="", error="", message="", title_zh=""):
        stats = store.stats_for_user(user["id"])
        shell = html(SHELL, title=title, title_zh=title_zh or title, css=ui.CSS,
                     email=user["email"],
                     role=user.get("role") or "user", is_admin=is_admin(user),
                     active=active, crumb=crumb, heading=heading,
                     subheading=subheading, body=body, actions=actions,
                     job_count=stats["total"], error=error, message=message,
                     icon=ui.icon, role_label=ui.role_label)
        return shell

    def finish_login(email):
        user = store.get_user_by_email(email)
        if not user:
            return None
        # Rotate the client-side session: drops any stale password-session
        # flag and prevents session fixation via a pre-set cookie.
        session.clear()
        session.permanent = False
        session["uid"] = user["id"]
        session["auth_ts"] = time.time()
        if ((user.get("role") or "user") != "admin"
                and email.lower() in admin_emails
                and store.count_admins() == 0):
            store.set_user_role(user["id"], "admin")
        store.touch_login(user["id"])
        store.claim_guest_jobs(user["id"], guest_owner())
        resp = redirect(safe_next(request.args.get("next") or request.form.get("next") or ""))
        pvdb_sso.set_sso_cookie(resp, user["id"], user["email"])
        return resp

    @bp.route("/login", methods=["GET", "POST"])
    def login():
        user = current_user()
        if user:
            return redirect(safe_next(request.args.get("next") or ""))
        error = ""
        email = ""
        if request.method == "POST":
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            row = None
            password_ok = False
            if len(email) > MAX_EMAIL or len(password) > MAX_PASSWORD:
                row = None  # oversized input: same generic error, no hashing
            elif email == "admin":
                # Operator-facing username login: admin + VGV_ADMIN_PASSWORD.
                # This is an independent administrator account (not an alias of
                # any email account), with its own identity and job history.
                row = store.get_user_by_email("admin")
                if admin_password and hmac.compare_digest(
                        password.encode("utf-8"), admin_password.encode("utf-8")):
                    row = ensure_admin_account(password)
                    password_ok = bool(row)
            else:
                # 邮箱或自定义用户名（如 admin / pvdp）；注册仍要求邮箱格式
                row = store.get_user_by_email(email)
            if not row:
                # Equalise timing with a real (wrong) password check.
                check_password_hash(DUMMY_HASH, password)
            if not row or not (password_ok or check_password_hash(
                    row.get("password_hash") or "", password)):
                error = "Email/username or password is incorrect."
            elif (row.get("status") or "active") != "active":
                error = "This account has been disabled. Please contact the administrator."
            else:
                finished = finish_login(row["email"])
                if finished is not None:
                    return finished
                error = "Account could not be loaded. Please try again."
        return html(LOGIN_HTML, css=ui.CSS, email=email, error=error,
                    message=request.args.get("message", ""))

    @bp.route("/register", methods=["GET", "POST"])
    def register():
        user = current_user()
        if user:
            return redirect("/account/")
        error = ""
        email = ""
        if request.method == "POST":
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            password2 = request.form.get("password2") or ""
            if len(email) > MAX_EMAIL or not EMAIL_RE.match(email):
                error = "Enter a valid email address."
            elif len(password) < MIN_PASSWORD:
                error = "Password must be at least %d characters." % MIN_PASSWORD
            elif len(password) > MAX_PASSWORD:
                error = "Password must be at most %d characters." % MAX_PASSWORD
            elif password != password2:
                error = "The two passwords do not match."
            elif store.get_user_by_email(email):
                error = "This email is already registered."
            else:
                uid = "u_" + uuid.uuid4().hex
                try:
                    store.create_user(uid, email, generate_password_hash(
                        password, method="pbkdf2:sha256"),
                        role=("admin" if (email in admin_emails
                                          and store.count_admins() == 0) else "user"))
                except sqlite3.IntegrityError:
                    error = "This email is already registered."
                else:
                    return finish_login(email)
        return html(REGISTER_HTML, css=ui.CSS, email=email, error=error,
                    min_password=MIN_PASSWORD)

    @bp.route("/logout", methods=["POST"])
    def logout():
        # Single-device sign-out: drop this browser's Flask session + SSO
        # cookie only.  Password changes, account disablement and the admin
        # console still revoke every device via store/pvdb_sso revoke_sessions.
        session.clear()
        resp = redirect("/")
        return pvdb_sso.clear_sso_cookie(resp)

    @bp.after_request
    def refresh_sso_cookie(resp):
        """Keep the platform cookie present for sessions created before SSO."""
        uid = session.get("uid")
        if uid and not request.cookies.get(pvdb_sso.COOKIE_NAME):
            already = any(
                h.startswith(pvdb_sso.COOKIE_NAME + "=")
                for h in resp.headers.getlist("Set-Cookie"))
            if not already:
                user = store.get_user(uid)
                if user and (user.get("status") or "active") == "active":
                    pvdb_sso.set_sso_cookie(resp, user["id"], user["email"])
        return resp

    @bp.route("/password", methods=["GET", "POST"])
    @signed_in
    def password(user):
        error = ""
        if request.method == "POST":
            current = request.form.get("current") or ""
            new = request.form.get("new") or ""
            new2 = request.form.get("new2") or ""
            if len(current) > MAX_PASSWORD or len(new) > MAX_PASSWORD:
                error = "Password must be at most %d characters." % MAX_PASSWORD
            elif not check_password_hash(user.get("password_hash") or "", current):
                error = "Current password is incorrect."
            elif len(new) < MIN_PASSWORD:
                error = "New password must be at least %d characters." % MIN_PASSWORD
            elif new != new2:
                error = "The two new passwords do not match."
            else:
                store.set_password(user["id"], generate_password_hash(
                    new, method="pbkdf2:sha256"))
                store.revoke_sessions(user["id"])
                pvdb_sso.revoke_sessions(user["id"])
                session.clear()
                return redirect("/account/login?message=Password+updated.+Please+sign+in+again.")
        body = html(PASSWORD_BODY, min_password=MIN_PASSWORD)
        email = escape(user["email"])
        return page(user, title="Security", title_zh="账号安全", active="security",
                    crumb="Security｜账号安全",
                    heading="Security｜账号安全",
                    subheading=ui.bi(
                        "Change the password for <b>%s</b>. All devices will need to sign in again." % email,
                        "修改 <b>%s</b> 的密码。修改后所有设备需要重新登录。" % email),
                    body=body, error=error)

    @bp.route("/")
    @signed_in
    def index(user):
        error = request.args.get("error") or ""
        message = "Job deleted." if request.args.get("deleted") else ""
        jobs = store.list_user_jobs(user["id"], limit=200)
        for j in jobs:
            try:
                j["created_str"] = time.strftime(
                    "%Y-%m-%d %H:%M", time.localtime(j.get("created") or 0))
            except Exception:
                j["created_str"] = ""
            j["kind"] = JOB_KINDS.get((j.get("stage") or "").lower(), "")
            j["state_en"], j["state_zh"] = STATE_LABELS.get(
                j.get("state") or "", (j.get("state") or "", j.get("state") or ""))
        stats = store.stats_for_user(user["id"])
        body = html(JOBS_BODY, jobs=jobs, stats=stats)
        email = escape(user["email"])
        return page(
            user, title="My jobs", title_zh="我的任务", active="jobs",
            crumb="My jobs｜我的任务",
            heading="My jobs｜我的任务",
            subheading=ui.bi(
                "Jobs submitted by <b>%s</b>. Jobs from this browser before sign-in were claimed automatically. Anyone with a Job ID or task link can open the result until it expires." % email,
                "账号 <b>%s</b> 提交的任务；本浏览器登录前的任务已自动认领。任何拿到 Job ID 或任务链接的人都能在到期前打开结果。" % email),
            actions='<a class="btn ghost sm" href="/task-center/" data-i18n="All tools · Task Center|全部工具 · 任务中心">All tools · Task Center</a>',
            body=body, error=error, message=message)

    @bp.route("/jobs/<job_id>/delete", methods=["POST"])
    @signed_in
    def delete_job(user, job_id):
        job = store.get_job(job_id)
        if not job or job.get("user_id") != user["id"]:
            return redirect("/account/?error=job+not+found")
        if job.get("state") == "running":
            return redirect("/account/?error=job+is+still+running")
        for pattern in (job_id + "*", "jobID=" + job_id):
            for path in glob.glob(os.path.join(out_dir, pattern)):
                try:
                    if os.path.isdir(path):
                        shutil.rmtree(path, ignore_errors=True)
                    else:
                        os.remove(path)
                except OSError:
                    pass
        shutil.rmtree(job_dir(job_id), ignore_errors=True)
        store.delete_job(job_id)
        return redirect("/account/?deleted=1")

    # Admins share one cross-service API token.  It is handed to admin sessions
    # so the admin view no longer asks for a second password; the token
    # itself never appears in /account/whoami.
    @bp.route("/admin-token")
    @signed_in
    def admin_token_route(user):
        if not is_admin(user):
            return jsonify({"error": "admin account required"}), 403
        if not admin_token:
            return jsonify({
                "error": "PVDB_ADMIN_TOKEN is not configured on this service",
            }), 403
        return jsonify({"token": admin_token})

    # nginx auth_request target for administrator-only proxied tools (Fold Web).
    # 200 = active administrator, 401 = not signed in, 403 = signed in as user.
    @bp.route("/admin-check")
    def admin_check():
        user = current_user()
        if not user:
            return jsonify({"error": "sign in required"}), 401
        if not is_admin(user):
            return jsonify({"error": "administrator required"}), 403
        return jsonify({"ok": True, "email": user["email"]})

    # The evolution header asks this endpoint whether to show Sign in or the
    # account menu, and whether to expose the Admin console.
    @bp.route("/whoami")
    def whoami():
        user = current_user()
        if not user:
            return {"logged_in": False}
        return {"logged_in": True, "email": user["email"],
                "user_id": user["id"],
                "role": user.get("role") or "user",
                "is_admin": is_admin(user),
                "daily_limit": max_per_user_day}

    return bp
