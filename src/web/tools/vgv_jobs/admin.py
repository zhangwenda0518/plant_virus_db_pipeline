"""Admin blueprint for the evolution job service.

Two ways in, one identity model:

* an account signed in through /account/login whose ``users.role`` is
  ``admin`` (the normal path; the account menu links here), or
* the legacy shared password ``VGV_ADMIN_PASSWORD`` kept as a bootstrap /
  emergency fallback.

Everything below the login is ordinary account administration: jobs, users,
roles, passwords, enable/disable.
"""
from __future__ import annotations

import glob
import hmac
import json
import os
import shutil
import time
import urllib.parse
import uuid
from functools import wraps

from flask import (Blueprint, abort, g, redirect, render_template_string,
                   request, send_file, session)
from werkzeug.security import generate_password_hash

if __package__:
    from . import job_privacy
else:
    import job_privacy

import pvdb_sso
import ui

STATES = ["queued", "running", "done", "error", "cancelled"]
STATE_TEXT = {
    "queued": ("Queued", "排队中"), "running": ("Running", "运行中"),
    "done": ("Done", "已完成"), "error": ("Error", "失败"),
    "cancelled": ("Cancelled", "已取消"),
}

LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Admin login · PVDP</title><style>{{ css|safe }}</style></head>
<body class="pvdb-auth" data-i18n-doc="Admin login · PVDP|管理后台登录 · PVDP"><script src="/lib/site-nav.js?v=14" data-footer="off"></script>
<div class="auth-page"><div class="auth-card">
  <div class="auth-brand"><span class="brand-mark">PV</span><span><b>PVDP</b><small data-i18n="Platform administration|平台管理">Platform administration</small></span></div>
  <h1 data-i18n="Admin console|管理后台">Admin console</h1>
  <p class="auth-sub" data-i18n-html="Recommended: sign in with the administrator account (<a href=&quot;/account/login?next=/admin/&quot;>account/login</a>, username <b>admin</b> or the administrator email + password). After signing in, Admin console appears in the account menu. The shared password below is an emergency fallback only.|推荐使用管理员账号登录（<a href=&quot;/account/login?next=/admin/&quot;>account/login</a>，用户名 <b>admin</b> / 或管理员邮箱 + 密码），登录后账号菜单会直接出现 Admin console。下面的共享密码仅作应急入口。">Recommended: sign in with the administrator account (<a href="/account/login?next=/admin/">account/login</a>, username <b>admin</b> or the administrator email + password). After signing in, Admin console appears in the account menu. The shared password below is an emergency fallback only.</p>
  {% if error %}<div class="notice err">{{ error }}</div>{% endif %}
  {% if not configured %}<div class="notice info" data-i18n="Shared password not configured (VGV_ADMIN_PASSWORD); use an administrator account instead.|共享密码未配置（VGV_ADMIN_PASSWORD）；请使用管理员账号登录。">Shared password not configured (VGV_ADMIN_PASSWORD); use an administrator account instead.</div>{% endif %}
  <form method="post" class="auth-form">
    <div><label for="password" data-i18n="Admin password|管理员密码">Admin password</label><input id="password" type="password" name="password" maxlength="256" autocomplete="current-password" autofocus></div>
    <button class="btn primary block" type="submit" data-i18n="Sign in|登录">Sign in</button>
  </form>
  <div class="auth-links"><a href="/account/login?next=/admin/" data-i18n="Use an admin account →|使用管理员账号 →">Use an admin account →</a><a href="/" data-i18n="Back to site|返回站点">Back to site</a></div>
</div></div></body></html>"""

SHELL = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ title }} · Admin · PVDP</title>
<style>{{ css|safe }}</style>
</head>
<body class="pvdb-console" data-i18n-doc="{{ title }} · Admin · PVDP|{{ title_zh }} · 管理后台 · 植物病毒数据库">
<script src="/lib/site-nav.js?v=14" data-footer="off"></script>
<div class="app">
  <header class="topnav">
    <a class="top-brand" href="/" title="Platform home｜平台首页">
      <span class="brand-mark">PV</span>
      <span><b>PVDP</b><small data-i18n="Platform administration · platform home ↗|平台管理 · 平台首页 ↗">Platform administration · platform home ↗</small></span>
    </a>
    <div class="crumb"><a href="/admin/" data-i18n="Admin|管理">Admin</a><span class="sep">/</span><b>{{ crumb }}</b></div>
    <div class="topbar-right">
      <span class="badge admin" data-i18n="Administrator|管理员">Administrator</span>
      <details class="user-menu">
        <summary aria-label="Session menu" data-i18n-aria="Session menu|会话菜单"><span class="avatar">{{ identity_initial }}</span><span class="um-mail">{{ identity_label }}</span><span class="caret">▼</span></summary>
        <div class="menu-pop">
          <div class="menu-who"><b>{{ identity_label }}</b><span>{{ identity_kind }}</span></div>
          {% if account %}<a href="/account/" data-i18n="My account|我的账号">My account</a>{% endif %}
          <a href="/admin/users" data-i18n="Manage users|用户管理">Manage users</a>
          <a href="/tools/evolution/" data-i18n="Back to site|返回站点">Back to site</a>
          <form method="post" action="/admin/logout"><button class="danger" type="submit" data-i18n="Exit admin|退出管理">Exit admin</button></form>
        </div>
      </details>
    </div>
  </header>
  <aside class="sidebar">
    <nav class="side-nav">
      <div class="side-group">
        <div class="side-label" data-i18n="Administration|管理">Administration</div>
        <a class="side-link {{ 'active' if active == 'jobs' else '' }}" href="/admin/">{{ icon('grid')|safe }}<span data-i18n="Jobs|任务">Jobs</span></a>
        <a class="side-link {{ 'active' if active == 'submissions' else '' }}" href="/admin/submissions">{{ icon('inbox')|safe }}<span data-i18n="Submissions|提交审核">Submissions</span></a>
        <a class="side-link {{ 'active' if active == 'users' else '' }}" href="/admin/users">{{ icon('users')|safe }}<span data-i18n="Users|用户">Users</span></a>
      </div>
      <div class="side-group">
        <div class="side-label" data-i18n="Platform|平台">Platform</div>
        <a class="side-link" href="/">{{ icon('home')|safe }}<span data-i18n="Platform home|平台首页">Platform home</span></a>
        <a class="side-link" href="/tools/evolution/">{{ icon('grid')|safe }}<span data-i18n="Virus-Evolution|Virus-Evolution">Virus-Evolution</span></a>
        <a class="side-link" href="/dev/">{{ icon('terminal')|safe }}<span data-i18n="Admin console|管理控制台">Admin console</span></a>
      </div>
    </nav>
    <div class="side-footer">
      {% if account %}
      <a class="side-link" href="/account/">{{ icon('shield')|safe }}<span data-i18n="My account|我的账号">My account</span></a>
      {% endif %}
      <form method="post" action="/admin/logout"><button class="side-link as-btn" type="submit">{{ icon('logout')|safe }}<span data-i18n="Exit admin|退出管理">Exit admin</span></button></form>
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
  document.querySelectorAll('details.user-menu[open], details.rowmenu[open]').forEach(function (d) {
    if (!d.contains(e.target)) d.removeAttribute('open');
  });
});
</script>
</body>
</html>"""

JOBS_BODY = """
<div class="stats">
  <div class="stat"><span data-i18n="Jobs in DB|库内任务">Jobs in DB</span><b>{{ stats.total }}</b><small data-i18n="all owners|全部所有者">all owners</small></div>
  <div class="stat"><span data-i18n="Registered users|注册用户">Registered users</span><b>{{ stats.users }}</b><small>{{ admin_count }} <span data-i18n="admin(s)|名管理员">admin(s)</span></small></div>
  <div class="stat"><span data-i18n="Queued|排队中">Queued</span><b>{{ stats.by_state.get('queued', 0) }}</b><small data-i18n="waiting|等待中">waiting</small></div>
  <div class="stat"><span data-i18n="Running|运行中">Running</span><b>{{ stats.by_state.get('running', 0) }}</b><small data-i18n="in pipeline|处理中">in pipeline</small></div>
  <div class="stat"><span data-i18n="Done|已完成">Done</span><b>{{ stats.by_state.get('done', 0) }}</b><small data-i18n="completed|已结束">completed</small></div>
  <div class="stat"><span data-i18n="Error|失败">Error</span><b>{{ stats.by_state.get('error', 0) }}</b><small data-i18n="failed|出错">failed</small></div>
  <div class="stat"><span data-i18n="Evolution disk|进化数据磁盘">Evolution disk</span><b>{{ '%.2f'|format(disk_bytes/1073741824) }} GB</b><small title="{{ evo_root }}">{{ evo_root }}</small></div>
</div>
<div class="card table-card">
  <form class="toolbar" method="get" action="/admin/">
    <select name="state" aria-label="State filter" data-i18n-aria="State filter|状态筛选">
      <option value="" data-i18n="All states|全部状态">All states</option>
      {% for s in states %}<option value="{{ s }}" data-i18n="{{ state_text[s][0] }}|{{ state_text[s][1] }}" {% if state == s %}selected{% endif %}>{{ s }}</option>{% endfor %}
    </select>
    <input class="search" type="text" name="owner" value="{{ owner }}" placeholder="Owner (g_… / u_…)" data-i18n-ph="Owner (g_… / u_…)|所有者（g_… / u_…）" autocomplete="off">
    <button class="btn sm" type="submit" data-i18n="Filter|筛选">Filter</button>
    {% if state or owner %}<a class="btn ghost sm" href="/admin/" data-i18n="Reset|重置">Reset</a>{% endif %}
    <button class="btn danger sm" type="submit" formaction="/admin/cleanup" formmethod="post" style="margin-left:auto" onclick="return confirm(window.PVDB_i18n?PVDB_i18n.t('Clean up TTL-expired jobs and files?','清理过期任务和文件？'):'Clean up TTL-expired jobs and files?')" data-i18n="Cleanup TTL|清理过期">Cleanup TTL</button>
  </form>
  <div class="table-wrap">
  <table>
    <thead><tr><th data-i18n="Job|任务">Job</th><th data-i18n="Owner / IP|所有者 / IP">Owner / IP</th><th data-i18n="Title|标题">Title</th><th data-i18n="State|状态">State</th><th data-i18n="Created|创建时间">Created</th><th data-i18n="Size|大小">Size</th><th class="right" data-i18n="Actions|操作">Actions</th></tr></thead>
    <tbody>
    {% for j in jobs %}
      <tr>
        <td><span class="mono id">{{ j.id }}</span>{% if j.stage and j.stage != j.state %}<span class="job-kind">{{ j.stage }}</span>{% endif %}</td>
        <td><span class="mono">{{ j.owner }}</span><br><span class="muted mono">{{ j.ip or '' }}</span></td>
        <td class="title-cell" title="{{ j.title or '' }}">{{ j.title or '—' }}</td>
        <td><span class="badge {{ j.state }}" data-i18n="{{ state_text.get(j.state, (j.state, j.state))[0] }}|{{ state_text.get(j.state, (j.state, j.state))[1] }}">{{ j.state }}</span>{% if not j.published %} <span class="badge error" data-i18n="unpublished|未发布">unpublished</span>{% endif %}</td>
        <td class="mono nowrap">{{ j.created_str }}</td>
        <td class="mono nowrap">{{ '%.1f'|format((j.size or 0)/1048576) }} MB</td>
        <td><div class="actions-cell">
          {% if j.state in ('queued', 'running') %}<form class="inline" method="post" action="/admin/jobs/{{ j.id }}/cancel"><button class="btn ghost sm" type="submit" data-i18n="Cancel|取消">Cancel</button></form>{% endif %}
          {% if j.published %}
          <form class="inline" method="post" action="/admin/jobs/{{ j.id }}/unpublish"><button class="btn ghost sm" type="submit" data-i18n="Unpublish|取消公开">Unpublish</button></form>
          {% elif j.state == 'done' %}
          <form class="inline" method="post" action="/admin/jobs/{{ j.id }}/publish">
            <label><input type="checkbox" name="permission_confirmed" value="yes" required>
              <span data-i18n="I verified permission from the submitter|我已核实提交者的公开授权">I verified permission from the submitter</span></label>
            <button class="btn ghost sm" type="submit" data-i18n="Publish result|公开结果">Publish result</button>
          </form>
          {% endif %}
          <a class="btn ghost sm" href="/admin/jobs/{{ j.id }}/log" data-i18n="Log|日志">Log</a>
          <form class="inline" method="post" action="/admin/jobs/{{ j.id }}/delete" onsubmit="return confirm(window.PVDB_i18n?PVDB_i18n.t('Delete job and files?','删除任务和文件？'):'Delete job and files?')"><button class="btn danger sm" type="submit" data-i18n="Delete|删除">Delete</button></form>
        </div></td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  {% if not jobs %}<div class="empty" data-i18n="No jobs match this filter.|没有符合筛选条件的任务。">No jobs match this filter.</div>{% endif %}
  </div>
</div>
<p class="hint" style="margin-top:12px" data-i18n="New guest and account tasks are unlisted and excluded from individual public queue entries. Only publish a reviewed result with documented permission from the submitter. A previous guest flag is not permission.|访客和账号的新任务默认不公开列出，也不作为单条记录进入公共队列。只有在结果已审核并有提交者书面授权时才可公开。旧的访客标记不代表授权。">New guest and account tasks are unlisted and excluded from individual public queue entries. Only publish a reviewed result with documented permission from the submitter. A previous guest flag is not permission.</p>
"""

USERS_BODY = """
<div class="stats">
  <div class="stat"><span data-i18n="Total users|用户总数">Total users</span><b>{{ users|length }}</b><small data-i18n="registered accounts|注册账号">registered accounts</small></div>
  <div class="stat"><span data-i18n="Administrators|管理员">Administrators</span><b>{{ admin_count }}</b><small data-i18n="role = admin|角色 = admin">role = admin</small></div>
  <div class="stat"><span data-i18n="Active|启用">Active</span><b>{{ active_count }}</b><small data-i18n="can sign in|可登录">can sign in</small></div>
  <div class="stat"><span data-i18n="Disabled|禁用">Disabled</span><b>{{ disabled_count }}</b><small data-i18n="blocked|已阻止">blocked</small></div>
</div>
<div class="card table-card">
  <div class="toolbar">
    <input id="userSearch" class="search" type="search" placeholder="Search email or user ID…" data-i18n-ph="Search email or user ID…|搜索邮箱或用户 ID…" autocomplete="off">
    <span class="toolbar-note" id="userCount">{{ users|length }}</span>
    <a class="btn ghost sm" href="/account/register" target="_blank" rel="noopener" style="margin-left:auto" data-i18n="Register page ↗|注册页 ↗">Register page ↗</a>
  </div>
  <div class="table-wrap">
  <table id="userTable">
    <thead><tr><th data-i18n="Email|邮箱">Email</th><th data-i18n="Role|角色">Role</th><th data-i18n="Status|状态">Status</th><th data-i18n="Created|创建时间">Created</th><th data-i18n="Last login|最近登录">Last login</th><th data-i18n="Jobs|任务">Jobs</th><th class="right" data-i18n="Actions|操作">Actions</th></tr></thead>
    <tbody>
    {% for u in users %}
      <tr data-text="{{ (u.email ~ ' ' ~ u.id)|lower }}">
        <td><b>{{ u.email }}</b><br><span class="mono muted">{{ u.id }}</span></td>
        <td><span class="badge {{ u.role or 'user' }}" data-i18n="{{ 'Administrator|管理员' if (u.role or 'user') == 'admin' else 'User|用户' }}">{{ u.role or 'user' }}</span></td>
        <td><span class="badge {{ u.status or 'active' }}" data-i18n="{{ 'Disabled|禁用' if (u.status or 'active') == 'disabled' else 'Active|启用' }}">{{ u.status or 'active' }}</span></td>
        <td class="mono nowrap">{{ u.created_str }}</td>
        <td class="mono nowrap">{{ u.last_login_str }}</td>
        <td class="mono">{{ u.n_jobs }}</td>
        <td><div class="actions-cell">
          <details class="rowmenu"><summary class="btn ghost sm" data-i18n="Reset|重置密码">Reset</summary>
            <div class="rowmenu-pop">
              <form method="post" action="/admin/users/{{ u.id }}/reset">
                <input type="password" name="password" minlength="8" placeholder="New password (8+)" data-i18n-ph="New password (8+)|新密码（至少 8 位）" autocomplete="new-password" required>
                <button class="btn primary sm" type="submit" data-i18n="Update password|更新密码">Update password</button>
              </form>
            </div>
          </details>
          {% if u.id == me_id %}
          <span class="badge user" title="Signed-in account" data-i18n="you|当前账号">you</span>
          {% else %}
          <form class="inline" method="post" action="/admin/users/{{ u.id }}/status">
            <input type="hidden" name="action" value="{{ 'enable' if (u.status or 'active') == 'disabled' else 'disable' }}">
            <button class="btn ghost sm" type="submit" data-i18n="{{ 'Enable|启用' if (u.status or 'active') == 'disabled' else 'Disable|禁用' }}">{{ 'Enable' if (u.status or 'active') == 'disabled' else 'Disable' }}</button>
          </form>
          {% if (u.role or 'user') == 'admin' %}
            {% if admin_count > 1 %}
          <form class="inline" method="post" action="/admin/users/{{ u.id }}/role">
            <input type="hidden" name="role" value="user">
            <button class="btn ghost sm" type="submit" onclick="return confirm(window.PVDB_i18n?PVDB_i18n.t('Demote this extra administrator? Only one administrator is allowed.','将该额外管理员降为普通用户？系统只允许一个管理员。'):'Demote this extra administrator? Only one administrator is allowed.')" data-i18n="Make user|设为用户">Make user</button>
          </form>
            {% endif %}
          {% elif admin_count == 0 %}
          <form class="inline" method="post" action="/admin/users/{{ u.id }}/role">
            <input type="hidden" name="role" value="admin">
            <button class="btn ghost sm" type="submit" onclick="return confirm(window.PVDB_i18n?PVDB_i18n.t('Make this account the administrator? Only one administrator is allowed.','将该账号设为管理员？系统只允许一个管理员。'):'Make this account the administrator? Only one administrator is allowed.')" data-i18n="Make admin|设为管理员">Make admin</button>
          </form>
          {% endif %}
          {% if u.n_jobs == 0 %}
          <form class="inline" method="post" action="/admin/users/{{ u.id }}/delete" onsubmit="return confirm(window.PVDB_i18n?PVDB_i18n.t('Delete this user?','删除该用户？'):'Delete this user?')"><button class="btn danger sm" type="submit" data-i18n="Delete|删除">Delete</button></form>
          {% endif %}
          {% endif %}
        </div></td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  {% if not users %}<div class="empty" data-i18n="No registered accounts yet.|还没有注册账号。">No registered accounts yet.</div>{% endif %}
  </div>
</div>
<script>
(function () {
  var q = document.getElementById('userSearch');
  var n = document.getElementById('userCount');
  var rows = [].slice.call(document.querySelectorAll('#userTable tbody tr'));
  if (!q) return;
  q.addEventListener('input', function () {
    var text = (q.value || '').toLowerCase().trim();
    var shown = 0;
    rows.forEach(function (row) {
      var ok = !text || (row.getAttribute('data-text') || '').indexOf(text) >= 0;
      row.style.display = ok ? '' : 'none';
      if (ok) shown += 1;
    });
    if (n) n.textContent = shown + ' / ' + rows.length;
  });
})();
</script>
"""


SUBMISSION_STATES = ("pending", "approved", "rejected")
SUBMISSION_STATE_TEXT = {
    "pending": ("Pending review", "待审核"),
    "approved": ("Approved", "已通过"),
    "rejected": ("Rejected", "已拒绝"),
}
SUBMISSION_TYPE_TEXT = {
    "sequence": ("Sequence", "序列"),
    "photo": ("Photo", "照片"),
    "structure": ("Structure", "结构"),
    "primer": ("Primer", "引物"),
}

SUBMISSIONS_BODY = """
<div class="stats">
  <div class="stat"><span data-i18n="Pending review|待审核">Pending review</span><b>{{ stats.by_state.get('pending', 0) }}</b><small data-i18n="awaiting an administrator|等待管理员处理">awaiting an administrator</small></div>
  <div class="stat"><span data-i18n="Approved|已通过">Approved</span><b>{{ stats.by_state.get('approved', 0) }}</b><small data-i18n="exported for ingestion|已导出待入库">exported for ingestion</small></div>
  <div class="stat"><span data-i18n="Rejected|已拒绝">Rejected</span><b>{{ stats.by_state.get('rejected', 0) }}</b><small data-i18n="kept out of the DB|未进入数据库">kept out of the DB</small></div>
  <div class="stat"><span data-i18n="Total|总数">Total</span><b>{{ stats.total }}</b><small>{{ stats.today }} <span data-i18n="in the last 24 h|最近 24 小时">in the last 24 h</span></small></div>
</div>
<div class="card table-card">
  <form class="toolbar" method="get" action="/admin/submissions">
    <select name="status" aria-label="Status filter" data-i18n-aria="Status filter|状态筛选">
      <option value="" data-i18n="All statuses|全部状态">All statuses</option>
      {% for s in states %}<option value="{{ s }}" data-i18n="{{ state_text[s][0] }}|{{ state_text[s][1] }}" {% if status == s %}selected{% endif %}>{{ s }}</option>{% endfor %}
    </select>
    <select name="type" aria-label="Type filter" data-i18n-aria="Type filter|类型筛选">
      <option value="" data-i18n="All types|全部类型">All types</option>
      {% for t, label in type_text.items() %}<option value="{{ t }}" data-i18n="{{ label[0] }}|{{ label[1] }}" {% if stype == t %}selected{% endif %}>{{ t }}</option>{% endfor %}
    </select>
    <input class="search" type="text" name="q" value="{{ q }}" placeholder="Search ID, title, contributor, email…" data-i18n-ph="Search ID, title, contributor, email…|搜索 ID、标题、提交人、邮箱…" autocomplete="off">
    <button class="btn sm" type="submit" data-i18n="Filter|筛选">Filter</button>
    {% if status or stype or q %}<a class="btn ghost sm" href="/admin/submissions" data-i18n="Reset|重置">Reset</a>{% endif %}
    <a class="btn ghost sm" href="/submit.html" target="_blank" rel="noopener" style="margin-left:auto" data-i18n="Submit page ↗|提交页 ↗">Submit page ↗</a>
  </form>
  <div class="table-wrap">
  <table>
    <thead><tr>
      <th data-i18n="Submission|提交">Submission</th>
      <th data-i18n="Type|类型">Type</th>
      <th data-i18n="Contributor|提交人">Contributor</th>
      <th data-i18n="Submitted|提交时间">Submitted</th>
      <th data-i18n="Status|状态">Status</th>
      <th class="right" data-i18n="Actions|操作">Actions</th>
    </tr></thead>
    <tbody>
    {% for s in subs %}
      <tr>
        <td><span class="mono id">{{ s.id }}</span><span class="job-kind">{{ s.title or '—' }}</span></td>
        <td><span class="badge user" data-i18n="{{ type_text.get(s.type, (s.type, s.type))[0] }}|{{ type_text.get(s.type, (s.type, s.type))[1] }}">{{ s.type }}</span></td>
        <td>{{ s.contributor or '—' }}<br><span class="mono muted">{{ s.email or '' }}</span></td>
        <td class="mono nowrap">{{ s.created_str }}</td>
        <td><span class="badge {{ 'queued' if s.status == 'pending' else ('done' if s.status == 'approved' else 'error') }}" data-i18n="{{ state_text.get(s.status, (s.status, s.status))[0] }}|{{ state_text.get(s.status, (s.status, s.status))[1] }}">{{ s.status }}</span></td>
        <td><div class="actions-cell"><a class="btn ghost sm" href="/admin/submissions/{{ s.id }}" data-i18n="Review|审核">Review</a></div></td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  {% if not subs %}<div class="empty" data-i18n="No submissions match this filter.|没有符合筛选条件的提交。">No submissions match this filter.</div>{% endif %}
  </div>
</div>
<p class="hint" style="margin-top:12px" data-i18n="Approving writes a JSON copy to evolution/submissions/approved/ for the ingestion pipeline; rejecting writes to rejected/ and keeps the record out of the database. Nothing is merged automatically.|通过审核会把 JSON 副本写入 evolution/submissions/approved/ 供入库流程读取；拒绝则写入 rejected/，不会进入数据库。系统不会自动合并。">Approving writes a JSON copy to evolution/submissions/approved/ for the ingestion pipeline; rejecting writes to rejected/ and keeps the record out of the database. Nothing is merged automatically.</p>
"""

SUBMISSION_DETAIL_BODY = """
<p style="margin:0 0 12px"><a class="btn ghost sm" href="/admin/submissions" data-i18n="← Back to submissions|← 返回提交审核">← Back to submissions</a></p>
<div class="stats">
  <div class="stat"><span data-i18n="Status|状态">Status</span><b style="font-size:16px"><span class="badge {{ 'queued' if sub.status == 'pending' else ('done' if sub.status == 'approved' else 'error') }}" data-i18n="{{ state_text.get(sub.status, (sub.status, sub.status))[0] }}|{{ state_text.get(sub.status, (sub.status, sub.status))[1] }}">{{ sub.status }}</span></b><small>{{ sub.reviewed_str or '—' }}</small></div>
  <div class="stat"><span data-i18n="Type|类型">Type</span><b style="font-size:16px">{{ type_text.get(sub.type, (sub.type, sub.type))[0] }}</b><small>{{ sub.type }}</small></div>
  <div class="stat"><span data-i18n="Submitted|提交时间">Submitted</span><b style="font-size:14px" class="mono">{{ sub.created_str }}</b><small class="mono">{{ sub.id }}</small></div>
</div>

<div class="card card-pad" style="margin-top:14px">
  <h2 style="margin:0 0 10px;font-size:15px" data-i18n="Submitted fields|提交字段">Submitted fields</h2>
  <div class="table-wrap">
  <table>
    <tbody>
    {% for k, v in sub.fields.items() %}
      <tr><th style="width:220px;background:#f7fafc;color:#51606f;white-space:nowrap">{{ k }}</th><td style="white-space:pre-wrap">{{ v }}</td></tr>
    {% endfor %}
    </tbody>
  </table>
  {% if not sub.fields %}<div class="empty" data-i18n="No fields were stored.|没有存储任何字段。">No fields were stored.</div>{% endif %}
  </div>
</div>

<div class="card card-pad" style="margin-top:14px">
  <h2 style="margin:0 0 10px;font-size:15px" data-i18n="Submitter|提交人">Submitter</h2>
  <table>
    <tbody>
      <tr><th style="width:220px;background:#f7fafc;color:#51606f" data-i18n="Contributor|提交人">Contributor</th><td>{{ sub.contributor or '—' }}</td></tr>
      <tr><th style="width:220px;background:#f7fafc;color:#51606f" data-i18n="Email|邮箱">Email</th><td>{{ sub.email or '—' }}</td></tr>
      <tr><th style="width:220px;background:#f7fafc;color:#51606f" data-i18n="Account / guest|账号 / 访客">Account / guest</th><td class="mono">{{ sub.user_id or sub.guest or '—' }}</td></tr>
      <tr><th style="width:220px;background:#f7fafc;color:#51606f" data-i18n="IP|IP">IP</th><td class="mono">{{ sub.ip or '—' }}</td></tr>
      <tr><th style="width:220px;background:#f7fafc;color:#51606f" data-i18n="Reviewed by|审核人">Reviewed by</th><td>{{ sub.reviewer or '—' }} <span class="mono muted">{{ sub.reviewed_str or '' }}</span></td></tr>
    </tbody>
  </table>
</div>

<div class="card card-pad" style="margin-top:14px">
  <h2 style="margin:0 0 10px;font-size:15px" data-i18n="Review|审核">Review</h2>
  <form method="post">
    <div class="field">
      <label for="note" data-i18n="Review note (optional)|审核备注（可选）">Review note (optional)</label>
      <textarea id="note" name="note" class="input" rows="4" maxlength="2000" placeholder="Reason, follow-up or ingestion notes…" data-i18n-ph="Reason, follow-up or ingestion notes…|原因、跟进事项或入库备注…">{{ sub.review_note or '' }}</textarea>
    </div>
    <div class="form-actions" style="flex-wrap:wrap">
      <button class="btn primary" type="submit" formaction="/admin/submissions/{{ sub.id }}/approve" data-i18n="Approve|通过审核">Approve</button>
      <button class="btn danger" type="submit" formaction="/admin/submissions/{{ sub.id }}/reject" data-i18n="Reject|拒绝">Reject</button>
      {% if sub.status != 'pending' %}<button class="btn ghost" type="submit" formaction="/admin/submissions/{{ sub.id }}/reopen" data-i18n="Reopen|重新打开">Reopen</button>{% endif %}
      {% if sub.export_path %}<a class="btn ghost" href="/admin/submissions/{{ sub.id }}/export" data-i18n="Download JSON|下载 JSON">Download JSON</a>{% endif %}
    </div>
  </form>
  {% if sub.export_path %}<p class="hint" style="margin-top:10px" data-i18n="Export file|导出文件">Export file</p><p class="mono" style="margin:2px 0 0;font-size:11px;color:#64748b">{{ sub.export_path }}</p>{% endif %}
</div>
"""


def _fmt(ts):
    try:
        ts = float(ts or 0)
        if ts <= 0:
            return ""
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    except Exception:
        return ""


def make_admin_blueprint(ctx):
    bp = Blueprint("evo_admin", __name__, url_prefix="/admin")

    @bp.before_request
    def _same_origin_post():
        """Second CSRF layer for the admin console (SameSite=Lax is the first)."""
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

    job_dir = ctx["job_dir"]
    dir_bytes = ctx["dir_bytes"]
    cleanup = ctx["cleanup"]
    store = ctx["store"]
    out_dir = ctx["out_dir"]
    evo_root = ctx["evo_root"]
    admin_password = ctx["admin_password"]
    admin_emails = {
        e.strip().lower() for e in (ctx.get("admin_emails") or "").split(",") if e.strip()
    }

    def account_admin():
        """Return the signed-in account admin (dict) or None."""
        sso = pvdb_sso.current_user(request)
        uid = (sso or {}).get("uid") or session.get("uid")
        if not uid:
            return None
        user = store.get_user(uid)
        if not user or (user.get("status") or "active") != "active":
            return None
        if not sso and float(session.get("auth_ts") or 0) < float(user.get("revoked_before") or 0):
            return None
        if ((user.get("role") or "user") != "admin"
                and user["email"].lower() in admin_emails
                and store.count_admins() == 0):
            store.set_user_role(user["id"], "admin")
            user = store.get_user(user["id"])
        if (user.get("role") or "user") != "admin":
            return None
        return user

    def current_admin():
        if session.get("admin"):
            return {"kind": "password", "email": "", "user": None}
        user = account_admin()
        if user:
            return {"kind": "account", "email": user["email"], "user": user}
        return None

    def admin_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            ident = current_admin()
            if not ident:
                return redirect("/admin/login")
            g.admin_ident = ident
            return fn(*args, **kwargs)
        return wrapper

    def public_files(job_id):
        return sorted(set(glob.glob(os.path.join(out_dir, job_id + "*")) +
                          glob.glob(os.path.join(out_dir, "jobID=" + job_id))))

    def move_public(job_id, publish):
        d = job_dir(job_id)
        stash = os.path.join(d, "unpublished")
        if publish:
            if not os.path.isdir(stash):
                return 0
            os.makedirs(out_dir, exist_ok=True)
            n = 0
            for name in os.listdir(stash):
                shutil.move(os.path.join(stash, name), os.path.join(out_dir, name))
                n += 1
            return n
        files = public_files(job_id)
        if not files:
            return 0
        os.makedirs(stash, exist_ok=True)
        for path in files:
            shutil.move(path, os.path.join(stash, os.path.basename(path)))
        return len(files)

    def page(*, title, active, crumb, heading, subheading, body, actions="",
             error="", message="", title_zh=""):
        ident = getattr(g, "admin_ident", None) or current_admin() or {}
        user = ident.get("user")
        account = ident.get("kind") == "account"
        if account:
            label = user["email"]
            initial = "A"  # administrator avatar (never a digit from the email)
            kind = "Account administrator｜账号管理员"
        else:
            label = "Password session｜密码会话"
            initial = "A"
            kind = "Bootstrap password｜应急密码"
        return render_template_string(
            SHELL, title=title, title_zh=title_zh or title, css=ui.CSS,
            active=active, crumb=crumb,
            heading=heading, subheading=subheading, body=body, actions=actions,
            error=error, message=message, account=account,
            identity_label=label, identity_initial=initial, identity_kind=kind,
            icon=ui.icon)

    @bp.route("/login", methods=["GET", "POST"])
    def login():
        if current_admin():
            return redirect("/admin/")
        error = ""
        if request.method == "POST":
            password = request.form.get("password") or ""
            if not admin_password:
                return render_template_string(
                    LOGIN_HTML, css=ui.CSS, configured=False,
                    error="Admin password is not configured (VGV_ADMIN_PASSWORD missing).")
            if len(password) > 256:
                error = "Wrong password."
            elif hmac.compare_digest(
                    password.encode("utf-8"), admin_password.encode("utf-8")):
                session.clear()
                session["admin"] = True
                session.permanent = False
                return redirect("/admin/")
            else:
                error = "Wrong password."
        return render_template_string(LOGIN_HTML, css=ui.CSS, configured=bool(admin_password),
                                      error=error)

    @bp.route("/logout", methods=["POST"])
    def logout():
        ident = current_admin()
        session.pop("admin", None)
        if ident and ident.get("kind") == "account":
            return redirect("/account/")
        return redirect("/admin/login")

    @bp.route("/")
    @admin_required
    def index():
        state = request.args.get("state", "")
        owner = request.args.get("owner", "").strip()
        jobs = store.list_jobs(limit=300, state=state, owner=owner)
        for j in jobs:
            try:
                j["size"] = dir_bytes(job_dir(j["id"]))
            except Exception:
                j["size"] = 0
            j["created_str"] = _fmt(j.get("created"))
            j["published"] = job_privacy.approved(j)
        body = render_template_string(
            JOBS_BODY, jobs=jobs, stats=store.stats(), states=STATES,
            state_text=STATE_TEXT,
            disk_bytes=dir_bytes(evo_root), state=state, owner=owner,
            evo_root=evo_root, admin_count=store.count_admins())
        return page(title="Jobs", title_zh="任务", active="jobs", crumb="Jobs｜任务",
                    heading="Jobs｜任务",
                    subheading=ui.bi(
                        "All pipeline submissions, newest first. Cancel, publish, inspect logs and clean up here.",
                        "全部流水线提交，最新在前。取消、发布、查看日志与清理都在这里。"),
                    body=body)

    @bp.route("/jobs/<job_id>/cancel", methods=["POST"])
    @admin_required
    def cancel(job_id):
        store.request_cancel(job_id)
        return redirect("/admin/")

    @bp.route("/jobs/<job_id>/publish", methods=["POST"])
    @admin_required
    def publish(job_id):
        if request.form.get("permission_confirmed") != "yes":
            abort(400)
        if not store.set_publication(job_id, True, confirmed=True):
            abort(409)
        try:
            move_public(job_id, True)
        except Exception:
            store.set_publication(job_id, False)
            raise
        return redirect("/admin/")

    @bp.route("/jobs/<job_id>/unpublish", methods=["POST"])
    @admin_required
    def unpublish(job_id):
        if not store.set_publication(job_id, False):
            abort(404)
        move_public(job_id, False)
        return redirect("/admin/")

    @bp.route("/jobs/<job_id>/delete", methods=["POST"])
    @admin_required
    def delete(job_id):
        for path in public_files(job_id):
            try:
                os.remove(path)
            except OSError:
                pass
        shutil.rmtree(job_dir(job_id), ignore_errors=True)
        store.delete_job(job_id)
        return redirect("/admin/")

    @bp.route("/jobs/<job_id>/log")
    @admin_required
    def log(job_id):
        d = job_dir(job_id)
        parts = []
        for name in ("per_virus.log", "pipeline.log", "run.log", "status.json",
                     "treetime_manual.log"):
            p = os.path.join(d, name)
            if os.path.exists(p):
                try:
                    lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
                    parts.append("===== %s =====\n%s" % (name, "\n".join(lines[-200:])))
                except Exception as exc:
                    parts.append("===== %s =====\n(error: %s)" % (name, exc))
        text = "\n\n".join(parts) or "no logs"
        return "<pre style='white-space:pre-wrap;font-size:12px'>%s</pre>" % (
            text.replace("&", "&amp;").replace("<", "&lt;"))

    @bp.route("/users")
    @admin_required
    def users():
        users = store.list_users()
        for u in users:
            u["created_str"] = _fmt(u.get("created"))
            u["last_login_str"] = _fmt(u.get("last_login")) or "—"
        admin_count = sum(1 for u in users if (u.get("role") or "user") == "admin")
        active_count = sum(1 for u in users if (u.get("status") or "active") == "active")
        ok = request.args.get("ok", "")
        message = {
            "role": "Role updated.",
            "password": "Password updated.",
            "status": "Account status updated.",
            "delete": "Account deleted.",
        }.get(ok, "Changes saved." if ok else "")
        error = request.args.get("error", "")
        body = render_template_string(
            USERS_BODY, users=users, admin_count=admin_count,
            active_count=active_count, disabled_count=len(users) - active_count,
            me_id=((getattr(g, "admin_ident", {}) or {}).get("user") or {}).get("id", ""))
        return page(title="Users", title_zh="用户管理", active="users",
                    crumb="Users｜用户管理",
                    heading="Users｜用户管理",
                    subheading=ui.bi(
                        "Registration is optional. There is no mail service; an administrator resets forgotten passwords here. The role controls access to the admin console and administrative tools.",
                        "注册是可选的；没有邮件服务，忘记密码由管理员在此重置。角色决定能否进入管理后台与管理工具。"),
                    body=body, error=error, message=message)

    @bp.route("/users/<user_id>/reset", methods=["POST"])
    @admin_required
    def reset_user_password(user_id):
        if not store.get_user(user_id):
            return redirect("/admin/users?error=unknown+user")
        password = request.form.get("password") or ""
        if len(password) < 8:
            return redirect("/admin/users?error=Password+must+be+at+least+8+characters")
        store.set_password(user_id, generate_password_hash(
            password, method="pbkdf2:sha256"))
        store.revoke_sessions(user_id)
        pvdb_sso.revoke_sessions(user_id)
        return redirect("/admin/users?ok=password")

    @bp.route("/users/<user_id>/status", methods=["POST"])
    @admin_required
    def set_user_status(user_id):
        user = store.get_user(user_id)
        if not user:
            return redirect("/admin/users?error=unknown+user")
        action = (request.form.get("action") or "").strip().lower()
        status = "active" if action == "enable" else "disabled"
        me = (getattr(g, "admin_ident", {}) or {}).get("user") or {}
        if status == "disabled" and me.get("id") == user_id:
            return redirect("/admin/users?error=you+cannot+disable+your+own+account")
        if status == "disabled" and (user.get("role") or "user") == "admin" and store.count_admins() <= 1:
            return redirect("/admin/users?error=at+least+one+active+admin+is+required")
        store.set_user_status(user_id, status)
        if status == "disabled":
            store.revoke_sessions(user_id)
            pvdb_sso.revoke_sessions(user_id)
        return redirect("/admin/users?ok=status")

    @bp.route("/users/<user_id>/role", methods=["POST"])
    @admin_required
    def set_user_role(user_id):
        user = store.get_user(user_id)
        if not user:
            return redirect("/admin/users?error=unknown+user")
        role = (request.form.get("role") or "").strip().lower()
        if role not in ("user", "admin"):
            return redirect("/admin/users?error=invalid+role")
        me = (getattr(g, "admin_ident", {}) or {}).get("user") or {}
        if role == "user" and me.get("id") == user_id:
            return redirect("/admin/users?error=you+cannot+demote+your+own+account")
        was_admin = (user.get("role") or "user") == "admin"
        if role == "admin" and not was_admin and store.count_admins() >= 1:
            # Single-administrator policy: never create a second admin.
            return redirect("/admin/users?error=only+one+administrator+is+allowed")
        if was_admin and role == "user" and store.count_admins() <= 1:
            return redirect("/admin/users?error=at+least+one+admin+is+required")
        store.set_user_role(user_id, role)
        return redirect("/admin/users?ok=role")

    @bp.route("/users/<user_id>/delete", methods=["POST"])
    @admin_required
    def delete_user(user_id):
        user = store.get_user(user_id)
        if not user:
            return redirect("/admin/users?error=unknown+user")
        if store.list_user_jobs(user_id, limit=1):
            return redirect("/admin/users?error=delete+jobs+first")
        if (user.get("role") or "user") == "admin" and store.count_admins() <= 1:
            return redirect("/admin/users?error=at+least+one+admin+is+required")
        store.delete_user(user_id)
        pvdb_sso.revoke_sessions(user_id)
        return redirect("/admin/users?ok=delete")

    # ------------------------------------------------------------------ #
    # Submit Data review queue
    # ------------------------------------------------------------------ #
    def _submission_root():
        return os.path.abspath(os.path.join(evo_root, "submissions"))

    def _reviewer_label():
        ident = getattr(g, "admin_ident", None) or {}
        return (ident.get("email") or "").strip() or (
            "password-session" if ident.get("kind") == "password" else "admin")

    def _write_submission_export(sub, status, reviewer, note):
        folder = "approved" if status == "approved" else "rejected"
        target = os.path.join(_submission_root(), folder)
        os.makedirs(target, exist_ok=True)
        path = os.path.join(target, sub["id"] + ".json")
        payload = {
            "submission_id": sub["id"],
            "type": sub["type"],
            "status": status,
            "title": sub.get("title") or "",
            "fields": sub.get("fields") or {},
            "contributor": sub.get("contributor") or "",
            "email": sub.get("email") or "",
            "submitted_at": sub.get("created"),
            "reviewed_at": time.time(),
            "reviewer": reviewer,
            "review_note": note,
        }
        tmp = path + ".tmp." + uuid.uuid4().hex[:8]
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        # A re-review may flip the status; drop the copy in the other folder.
        old = (sub.get("export_path") or "").strip()
        if old and os.path.abspath(old) != os.path.abspath(path):
            root = _submission_root()
            old_abs = os.path.abspath(old)
            if old_abs.startswith(root + os.sep):
                try:
                    os.remove(old_abs)
                except OSError:
                    pass
        return path

    def _review_submission(sid, status):
        sub = store.get_submission(sid)
        if not sub:
            abort(404)
        note = (request.form.get("note") or "").strip()[:2000]
        reviewer = _reviewer_label()
        try:
            path = _write_submission_export(sub, status, reviewer, note)
        except OSError:
            return redirect("/admin/submissions/%s?error=export" % sid)
        store.review_submission(sid, status, reviewer, note, path)
        return redirect("/admin/submissions/%s?ok=1" % sid)

    @bp.route("/submissions")
    @admin_required
    def submissions_list():
        status = (request.args.get("status") or "").strip()
        stype = (request.args.get("type") or "").strip()
        q = (request.args.get("q") or "").strip()[:120]
        if status not in SUBMISSION_STATES:
            status = ""
        if stype not in SUBMISSION_TYPE_TEXT:
            stype = ""
        subs = store.list_submissions(limit=300, status=status, stype=stype, q=q)
        for s in subs:
            s["created_str"] = _fmt(s.get("created"))
            s["reviewed_str"] = _fmt(s.get("reviewed_at"))
        body = render_template_string(
            SUBMISSIONS_BODY, subs=subs, stats=store.stats_submissions(),
            status=status, stype=stype, q=q, states=SUBMISSION_STATES,
            state_text=SUBMISSION_STATE_TEXT, type_text=SUBMISSION_TYPE_TEXT)
        return page(title="Submissions", title_zh="提交审核", active="submissions",
                    crumb="Submissions｜提交审核",
                    heading="Submissions｜提交审核",
                    subheading=ui.bi(
                        "Data submitted through /submit.html. Nothing reaches the reference database until an administrator approves it; approved records are exported as JSON for the ingestion pipeline.",
                        "通过 /submit.html 提交的数据。管理员通过审核前不会进入参考数据库；通过后会导出 JSON 供入库流程读取。"),
                    body=body)

    @bp.route("/submissions/<sid>")
    @admin_required
    def submission_detail(sid):
        sub = store.get_submission(sid)
        if not sub:
            abort(404)
        sub["created_str"] = _fmt(sub.get("created"))
        sub["reviewed_str"] = _fmt(sub.get("reviewed_at"))
        error = "Export file could not be written; the status was not changed." \
            if request.args.get("error") == "export" else ""
        message = "Review saved." if request.args.get("ok") else ""
        body = render_template_string(
            SUBMISSION_DETAIL_BODY, sub=sub,
            state_text=SUBMISSION_STATE_TEXT, type_text=SUBMISSION_TYPE_TEXT)
        return page(title="Submission", title_zh="提交审核", active="submissions",
                    crumb="Submissions｜提交审核", heading=sub["id"],
                    subheading=ui.bi("Review one submission before it can enter the database.",
                                     "审核单条提交；通过后才可入库。"),
                    body=body, error=error, message=message)

    @bp.route("/submissions/<sid>/approve", methods=["POST"])
    @admin_required
    def approve_submission(sid):
        return _review_submission(sid, "approved")

    @bp.route("/submissions/<sid>/reject", methods=["POST"])
    @admin_required
    def reject_submission(sid):
        return _review_submission(sid, "rejected")

    @bp.route("/submissions/<sid>/reopen", methods=["POST"])
    @admin_required
    def reopen_submission(sid):
        sub = store.get_submission(sid)
        if not sub:
            abort(404)
        old = (sub.get("export_path") or "").strip()
        root = _submission_root()
        if old and os.path.abspath(old).startswith(root + os.sep):
            try:
                os.remove(old)
            except OSError:
                pass
        store.reopen_submission(sid)
        return redirect("/admin/submissions/%s?ok=1" % sid)

    @bp.route("/submissions/<sid>/export")
    @admin_required
    def download_submission_export(sid):
        sub = store.get_submission(sid)
        if not sub:
            abort(404)
        path = (sub.get("export_path") or "").strip()
        root = _submission_root()
        if (not path or not os.path.abspath(path).startswith(root + os.sep)
                or not os.path.isfile(path)):
            abort(404)
        return send_file(path, as_attachment=True,
                         download_name=sub["id"] + ".json",
                         mimetype="application/json")

    @bp.route("/cleanup", methods=["POST"])
    @admin_required
    def cleanup_now():
        cleanup()
        return redirect("/admin/")

    return bp
