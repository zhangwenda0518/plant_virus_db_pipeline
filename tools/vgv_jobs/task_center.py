"""Unified platform Task Center.

Every service writes a metadata row to ``pvdb_jobs`` when it creates/updates a
job; this page lists the current browser's (or account's) jobs across all of
them, with a deep link back into the tool.  It is intentionally public: guests
get a ``pvdb_guest`` cookie, accounts get cross-device history via ``user_uid``.

Job ID lookup is also served on this page (GET ``/task-center/?jobID=<id>``)
and exposed as JSON at ``/task-center/api/lookup`` and
``/task-center/api/queue``; there is no separate result page.
"""
from __future__ import annotations

import time
from urllib.parse import quote

from flask import Blueprint, jsonify, make_response, render_template_string, request

import pvdb_jobs
import pvdb_sso
import ui

SERVICE_META = {
    "taxablast": ("TaxaBLAST", "TaxaBLAST", "&#129514;", "/taxablast/"),
    "evolution": ("Virus-Evolution", "Virus-Evolution", "&#127793;", "/tools/evolution/"),
    "identify": ("Virus-Identify", "病毒鉴定", "&#128300;", "/identify/"),
    # legacy rows written before the Identify rename
    "metabuli": ("Virus-Identify", "病毒鉴定", "&#128300;", "/identify/"),
    "primer": ("Primer Design", "引物设计", "&#129514;", "/primers/design"),
    "fold": ("Protein Folding", "蛋白折叠", "&#129482;", "/foldweb/"),
    "docking": ("Molecular Docking", "分子对接", "&#9883;", "/docking/"),
    "structure": ("Virus Structure", "病毒结构预测", "&#129482;", "/virus-structure/#protein"),
    "orf": ("ORF Annotation", "ORF 注释", "&#129707;", "/orfann/"),
    "ncbi": ("NCBI Submission", "NCBI 提交", "&#128230;", "/ncbisub/"),
    "analyze": ("PVDB Analyze", "PVDB 分析工作台", "&#129514;", "/analyze/"),
}

# (English, 中文) — rendered through the site-wide data-i18n switch.
STATUS_LABEL = {
    "queued": ("Queued", "排队中"),
    "running": ("Running", "运行中"),
    "complete": ("Completed", "已完成"),
    "done": ("Completed", "已完成"),
    "error": ("Failed", "失败"),
    "failed": ("Failed", "失败"),
    "cancelled": ("Cancelled", "已取消"),
    "no_result": ("No result", "无结果"),
}


def _safe_url(value):
    """Allow only same-site absolute paths or http(s) URLs (no javascript:/data:)."""
    url = str(value or "").strip()
    if not url:
        return ""
    low = url.lower()
    if low.startswith("http://") or low.startswith("https://"):
        return url
    if (url.startswith("/") and not url.startswith("//")
            and "\\" not in url and not any(ord(c) < 32 for c in url)):
        return url
    return ""


def _norm_status(value):
    """Normalize legacy status aliases via pvdb_jobs (single source of truth)."""
    try:
        return pvdb_jobs._norm_status(value)
    except Exception:
        return (str(value or "queued").strip().lower() or "queued")


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Task Center · PVDP</title>
<style>{{ css|safe }}
body.tc-page{background:var(--bg)}
.tc-wrap{max-width:1180px;margin:0 auto;padding:24px 20px 64px}
.tc-hero{background:var(--brand);color:#fff;border-radius:16px;padding:22px 24px;
  box-shadow:0 8px 24px rgba(15,60,80,.18)}
.tc-hero h1{margin:0 0 6px;font-size:24px;letter-spacing:-.01em}
.tc-hero p{margin:0;color:rgba(255,255,255,.82);font-size:13px;line-height:1.7}
.tc-hero a{color:#fff;text-decoration:underline}
.tc-lookup{display:flex;gap:8px;flex-wrap:wrap;align-items:center;background:#fff;
  border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin:14px 0 0}
.tc-lookup label{font-size:12px;font-weight:700;color:var(--deep);white-space:nowrap}
.tc-lookup input{font:inherit;font-size:13px;padding:8px 10px;border:1px solid #cfd8dc;
  border-radius:8px;background:#fff;color:var(--ink);min-width:240px;flex:1}
.tc-lookup .tc-hint{font-size:12px;color:var(--muted)}
.tc-jobview{margin:14px 0 0;padding:14px 16px}
.tc-jobview-head{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px}
.tc-jobview-clear{margin-left:auto;font-size:12px;color:#1f6fa9;text-decoration:none}
.tc-jobview-clear:hover{text-decoration:underline}
.tc-jobview-title{margin:0 0 6px;font-size:18px;line-height:1.35;color:#1f3442;
  overflow-wrap:anywhere}
.tc-jobview-id-label{font-size:10.5px;letter-spacing:.05em;text-transform:uppercase;
  color:var(--muted);font-weight:700}
.tc-jobview-id{font-family:var(--mono);font-size:12px;color:#48606f;
  word-break:break-all;user-select:all}
.tc-jobview-message{margin:8px 0;font-size:12.5px;color:#425a6b;background:#f7fafc;
  border:1px solid var(--line-soft);border-radius:8px;padding:7px 10px;
  white-space:pre-wrap;word-break:break-word}
.tc-jobview-meta{margin:8px 0;font-size:12px;color:var(--muted);line-height:1.7}
.tc-jobview-meta .sep{opacity:.6}
.tc-jobview-live{color:#1c5d99;font-weight:600}
.tc-jobview-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px}
.tc-jobview-actions .btn,.tc-jobview-actions .tc-copy{font:inherit;font-size:12px;
  font-weight:600;padding:6px 12px;border-radius:8px;border:1px solid #cfd8dc;
  background:#fff;color:#2c6e49;text-decoration:none;cursor:pointer;white-space:nowrap}
.tc-jobview-actions .btn.primary{background:#2c6e49;border-color:#245a3c;color:#fff}
.tc-jobview-actions .btn:hover,.tc-jobview-actions .tc-copy:hover{
  background:#eef7f1;border-color:#9fc8b0}
.tc-jobview-actions .btn.primary:hover{background:#23603e}
.tc-jobview-miss{font-size:13px;color:#5f7080;line-height:1.7}
.tc-jobview-miss b{display:block;color:#1f3442;font-size:14px;margin-bottom:2px}
.tc-queue-head{display:flex;gap:10px;flex-wrap:wrap;align-items:center;
  padding:12px 14px;border-bottom:1px solid var(--line);background:#fbfdfc}
.tc-queue-head h2{margin:0;font-size:15px;color:var(--deep)}
.tc-queue-head .tc-qcounts{font-size:12px;color:var(--muted)}
.tc-queue-head .tc-queue-link{margin-left:auto;font-size:12px;color:#2c6e49;
  text-decoration:none;border:1px solid #cfd8dc;border-radius:8px;padding:5px 10px;background:#fff}
.tc-queue-head .tc-queue-link:hover{background:#eef7f1;border-color:#9fc8b0}
.tc-queue-card{margin:0 0 14px}
.tc-masked{font-family:var(--mono);font-size:12px;color:#48606f;user-select:all;white-space:nowrap}
.tc-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
  gap:12px;margin:16px 0 14px}
.tc-stat{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.tc-stat span{display:block;font-size:11px;color:var(--muted);text-transform:uppercase;
  letter-spacing:.06em;font-weight:700}
.tc-stat b{display:block;font-size:24px;color:var(--deep);line-height:1.2;margin-top:2px}
.tc-card{background:#fff;border:1px solid var(--line);border-radius:14px;overflow:hidden}
.tc-toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:12px 14px;
  border-bottom:1px solid var(--line);background:#fbfdfc}
.tc-toolbar select,.tc-toolbar input{font:inherit;font-size:13px;padding:7px 10px;
  border:1px solid #cfd8dc;border-radius:8px;background:#fff;color:var(--ink)}
.tc-toolbar input[type=search]{min-width:220px;flex:1}
.tc-table{width:100%;border-collapse:collapse;font-size:13px}
.tc-table th{text-align:left;padding:10px 14px;background:#f3f7f5;color:#48606f;
  font-size:11px;text-transform:uppercase;letter-spacing:.05em;white-space:nowrap}
.tc-table td{padding:11px 14px;border-top:1px solid var(--line-soft);vertical-align:top}
.tc-table tr:hover td{background:#fafcfb}
.tc-svc{display:flex;align-items:center;gap:8px;white-space:nowrap;font-weight:600;color:#2c3e50}
.tc-svc .ic{font-size:15px}
.tc-title{font-weight:600;color:#1f3442;max-width:340px;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.tc-title-link{color:inherit;text-decoration:none}
.tc-title-link:hover{color:#1f6fa9;text-decoration:underline}
.tc-id{font-family:var(--mono);font-size:11px;color:var(--muted);margin-top:2px;
  word-break:break-all;user-select:all}
.tc-idrow{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.tc-copyid{font:inherit;font-size:10.5px;padding:2px 7px;border-radius:6px;
  border:1px solid #cfd8dc;background:#fff;color:#2c6e49;cursor:pointer;white-space:nowrap}
.tc-copyid:hover{background:#eef7f1;border-color:#9fc8b0}
.tc-row-msg{color:#b3261e;max-width:320px;white-space:normal}
.tc-badge{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;
  border-radius:999px;white-space:nowrap}
.tc-badge.queued{background:#eef1f0;color:#5d6f69}
.tc-badge.running{background:#e6f0fb;color:#1c5d99}
.tc-badge.done,.tc-badge.complete{background:#e7f4ec;color:#256b47}
.tc-badge.error,.tc-badge.failed{background:#fdecea;color:#b3261e}
.tc-badge.cancelled{background:#f1f5f9;color:#64748b}
.tc-badge.no_result{background:#fff7e8;color:#9a6700}
.tc-actions{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.tc-actions a,.tc-actions button{font:inherit;font-size:12px;padding:5px 10px;
  border-radius:8px;border:1px solid #cfd8dc;background:#fff;color:#2c6e49;
  text-decoration:none;cursor:pointer;white-space:nowrap}
.tc-actions a:hover,.tc-actions button:hover{background:#eef7f1;border-color:#9fc8b0}
.tc-empty{padding:34px 20px;text-align:center;color:var(--muted);font-size:13px}
.tc-note{margin:14px 2px 0;color:var(--muted);font-size:12px;line-height:1.75}
.tc-note code{font-family:var(--mono);background:#eef4f1;padding:1px 5px;border-radius:5px}
.tc-share{color:#1f6fa9!important}
@media(max-width:760px){
  .tc-wrap{padding:14px 12px 48px}
  /* 表格在手机上转成卡片：否则「操作」列被挤出屏幕，唯一的 Open 按钮点不到 */
  .tc-table thead{display:none}
  .tc-table,.tc-table tbody,.tc-table tr,.tc-table td{display:block;width:100%}
  .tc-table tr{border-top:1px solid var(--line);padding:10px 12px}
  .tc-table tr:first-child{border-top:0}
  .tc-table td{padding:3px 0;border:0}
  .tc-table td:nth-child(4){display:none}
  .tc-table.tc-queue-table td:nth-child(4){display:block}
  .tc-table td:nth-child(5){margin-top:6px}
  .tc-actions{justify-content:flex-start}
  .tc-title{max-width:none;white-space:normal}
}
/* 1381–1599 px 是全站导航的单行紧凑区间；登录后管理员多出 Admin 组，
   账号胶囊会换行到第二行。任务中心隐藏邮箱文本（头像/菜单仍可识别）保住单行。 */
@media(min-width:1381px) and (max-width:1799px){
  body.tc-page #pvdb-nav .pvdb-acct .acct-mail{display:none}
  body.tc-page #pvdb-nav .pvdb-acct>summary{padding-right:8px}
  body.tc-page #pvdb-nav .spacer{display:none}
}
@media(min-width:1600px) and (max-width:1799px){
  body.tc-page #pvdb-nav .grp-btn{padding:6px 12px;font-size:12.5px}
  body.tc-page #pvdb-nav .brand{font-size:14px;margin-right:6px}
}
</style>
</head>
<body class="tc-page" data-i18n-doc="Task Center · PVDP|任务中心 · 植物病毒数据库">
<script src="/lib/site-nav.js?v=14" data-footer="off"></script>
<div class="tc-wrap">
  <section class="tc-hero">
    <h1 data-i18n="Task Center|任务中心">Task Center</h1>
    <p data-i18n="No sign-in is needed to see tasks from this browser session. Sign in to manage tasks across devices. Anyone with a Job ID or task link can open that task; links expire with the tool's retention period.|当前浏览器会话可直接查看任务。登录后可跨设备管理。任何拿到 Job ID 或任务链接的人都能打开该任务；链接随各工具的保留期到期。">No sign-in is needed to see tasks from this browser session. Sign in to manage tasks across devices. Anyone with a Job ID or task link can open that task; links expire with the tool's retention period.</p>
  </section>

  <form class="tc-lookup" id="tc-job-lookup" method="get" action="/task-center/">
    <label for="tc-job-id" data-i18n="Look up any Job ID|按 Job ID 查询">Look up any Job ID</label>
    <input id="tc-job-id" name="jobID" type="text" value="{{ jobid_q }}"
           placeholder="Paste a Job ID…"
           data-i18n-ph="Paste a Job ID…|粘贴任意 Job ID…"
           autocomplete="off" spellcheck="false" required>
    <button class="btn primary sm" type="submit" data-i18n="Open result|打开结果">Open result</button>
    <span class="tc-hint" data-i18n="The job status and result link appear on this page.|任务状态与结果链接会直接显示在本页。">The job status and result link appear on this page.</span>
  </form>

  {% if lookup_code == 'not_found' %}
  <section class="tc-card tc-jobview tc-jobview-miss" id="tc-jobview" role="alert">
    <b data-i18n="Job not found|未找到任务">Job not found</b>
    <span data-i18n="This job is unavailable. It may have expired or the Job ID is incorrect.|此任务暂不可用。它可能已过期，或 Job ID 不正确。">This job is unavailable. It may have expired or the Job ID is incorrect.</span>
  </section>
  {% elif lookup_job %}
  <section class="tc-card tc-jobview" id="tc-jobview" data-job-id="{{ lookup_job.job_id }}" data-status="{{ lookup_job.status }}">
    <div class="tc-jobview-head">
      <span class="tc-svc"><span class="ic">{{ lookup_job.icon|safe }}</span><span data-i18n="{{ lookup_job.label }}|{{ lookup_job.label_zh }}">{{ lookup_job.label }}</span></span>
      <span class="tc-badge {{ lookup_job.status }}" data-i18n="{{ lookup_job.status_en }}|{{ lookup_job.status_zh }}">{{ lookup_job.status_en }}</span>
      {% if lookup_job.public %}<span class="tc-badge done" data-i18n="Public|公开">Public</span>{% endif %}
      <a class="tc-jobview-clear" href="/task-center/" data-i18n="Close|关闭">Close</a>
    </div>
    <h2 class="tc-jobview-title">{{ lookup_job.title or lookup_job.job_id }}</h2>
    <div class="tc-jobview-id-label" data-i18n="Job ID|任务 ID">Job ID</div>
    <div class="tc-jobview-id">{{ lookup_job.job_id }}</div>
    {% if lookup_job.message %}<div class="tc-jobview-message">{{ lookup_job.message }}</div>{% endif %}
    <div class="tc-jobview-meta">
      <span data-i18n="Created|创建时间">Created</span>: <span class="mono">{{ lookup_job.created_str }}</span>
      {% if lookup_job.updated_str %}<span class="sep"> · </span><span data-i18n="Updated|更新时间">Updated</span>: <span class="mono">{{ lookup_job.updated_str }}</span>{% endif %}
      {% if lookup_job.status in ('queued', 'running') %}<span class="sep"> · </span><span class="tc-jobview-live" data-i18n="Live — refreshing…|进行中 — 自动刷新…">Live — refreshing…</span>{% endif %}
    </div>
    <div class="tc-jobview-actions">
      {% if lookup_job.url %}<a class="btn primary" href="{{ lookup_job.url }}" data-i18n="Open result|打开结果">Open result</a>{% endif %}
      <button type="button" class="tc-copy" data-copy="{{ lookup_job.job_id }}" data-i18n="Copy Job ID|复制任务 ID">Copy Job ID</button>
      <button type="button" class="tc-copy" data-copy="{{ lookup_permalink }}" data-i18n="Copy link|复制链接">Copy link</button>
    </div>
  </section>
  {% endif %}

  <div class="tc-stats"{% if not (service or status or q) %} id="tc-stats-live"{% endif %}>
    <div class="tc-stat"><span data-i18n="Total|总计">Total</span><b data-stat="total">{{ stats.total }}</b></div>
    <div class="tc-stat"><span data-i18n="Queued / running|排队 / 运行中">Queued / running</span><b data-stat="active">{{ stats.active }}</b></div>
    <div class="tc-stat"><span data-i18n="Completed|已完成">Completed</span><b data-stat="done">{{ stats.done }}</b></div>
    <div class="tc-stat"><span data-i18n="Failed|失败">Failed</span><b data-stat="error">{{ stats.error }}</b></div>
  </div>

  <section class="tc-card tc-queue-card" id="public-queue">
    <div class="tc-queue-head">
      <h2 data-i18n="Public queue (anonymous)|公共队列（匿名）">Public queue (anonymous)</h2>
      <span class="tc-qcounts"><b>{{ qcounts.queued }}</b> <span data-i18n="queued|排队中">queued</span> · <b>{{ qcounts.running }}</b> <span data-i18n="running|运行中">running</span></span>
      <a class="tc-queue-link" href="#tc-job-lookup" data-i18n="Look up by Job ID|按 Job ID 查询">Look up by Job ID</a>
    </div>
    {% if queue %}
    <div class="table-wrap">
    <table class="tc-table tc-queue-table">
      <thead><tr><th data-i18n="Service|服务">Service</th><th data-i18n="Job ID (masked)|Job ID（脱敏）">Job ID (masked)</th><th data-i18n="Status|状态">Status</th><th data-i18n="Waiting / running|等待 / 运行">Waiting / running</th></tr></thead>
      <tbody>
      {% for q in queue %}
        <tr>
          <td><span class="tc-svc"><span class="ic">{{ q.icon|safe }}</span><span data-i18n="{{ q.label }}|{{ q.label_zh }}">{{ q.label }}</span></span></td>
          <td><span class="tc-masked">{{ q.job_id_masked }}</span></td>
          <td><span class="tc-badge {{ q.status }}" data-i18n="{{ q.status_en }}|{{ q.status_zh }}">{{ q.status_en }}</span></td>
          <td class="mono nowrap">{% if q.status == 'queued' %}{{ q.wait_seconds }}s{% else %}{{ q.running_seconds }}s{% endif %}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
    </div>
    {% else %}
    <div class="tc-empty" data-i18n="Queue is idle.|队列空闲中。">Queue is idle.</div>
    {% endif %}
  </section>

  <section class="tc-card">
    <form class="tc-toolbar" method="get" action="/task-center/">
      <select name="service" aria-label="Service" data-i18n-aria="Service|服务">
        <option value="" data-i18n="All services|全部服务">All services</option>
        {% for key, label, label_zh in services %}
        <option value="{{ key }}" data-i18n="{{ label }}|{{ label_zh }}"{% if key == service %} selected{% endif %}>{{ label }}</option>
        {% endfor %}
      </select>
      <select name="status" aria-label="Status" data-i18n-aria="Status|状态">
        <option value="" data-i18n="All states|全部状态">All states</option>
        {% for key, label, label_zh in statuses %}
        <option value="{{ key }}" data-i18n="{{ label }}|{{ label_zh }}"{% if key == status %} selected{% endif %}>{{ label }}</option>
        {% endfor %}
      </select>
      <input type="search" name="q" value="{{ q }}" placeholder="Search title or job ID…"
             data-i18n-ph="Search title or job ID…|搜索任务标题或 ID…"
             autocomplete="off" spellcheck="false">
      <button class="btn primary sm" type="submit" data-i18n="Filter|筛选">Filter</button>
      {% if service or status or q %}<a class="btn ghost sm" href="/task-center/" data-i18n="Reset|重置">Reset</a>{% endif %}
    </form>

    {% if jobs %}
    <div class="table-wrap">
    <table class="tc-table">
      <thead><tr><th data-i18n="Service|服务">Service</th><th data-i18n="Task|任务">Task</th><th data-i18n="Status|状态">Status</th><th data-i18n="Created|创建时间">Created</th><th class="right" data-i18n="Actions|操作">Actions</th></tr></thead>
      <tbody>
      {% for j in jobs %}
        <tr class="tc-row" data-job-id="{{ j.job_id }}" data-status="{{ j.status }}">
          <td><span class="tc-svc"><span class="ic">{{ j.icon|safe }}</span><span data-i18n="{{ j.label }}|{{ j.label_zh }}">{{ j.label }}</span></span></td>
          <td>
            <div class="tc-title" title="{{ j.title }}">{% if j.url %}<a class="tc-title-link" href="{{ j.url }}" target="_blank" rel="noopener">{{ j.title or '—' }}</a>{% else %}{{ j.title or '—' }}{% endif %}</div>
            <div class="tc-idrow"><span class="tc-id">{{ j.job_id }}</span><button type="button" class="tc-copyid" data-copy="{{ j.job_id }}" data-i18n="Copy ID|复制 ID">Copy ID</button></div>
          </td>
          <td>
            <span class="tc-badge {{ j.status }}" data-i18n="{{ j.status_en }}|{{ j.status_zh }}">{{ j.status_en }}</span>
            {% if j.public %}<span class="tc-badge done" title="Anyone with the link can open this job" data-i18n="Shareable|可分享">Shareable</span>{% endif %}
            <div class="tc-id tc-row-msg" {% if not (j.message and j.status in ('error','failed')) %}hidden{% endif %} title="{{ j.message }}">{{ j.message[:120] if j.message else '' }}</div>
          </td>
          <td class="mono nowrap">{{ j.created_str }}</td>
          <td>
            <div class="tc-actions">
              {% if j.url %}<a href="{{ j.url }}" target="_blank" rel="noopener" data-i18n="Open|打开">Open</a>{% endif %}
              {% if j.public and j.url %}
              <button type="button" class="tc-share" data-copy="{{ j.share_url }}" data-i18n="Copy link|复制链接">Copy link</button>
              {% endif %}
            </div>
          </td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
    </div>
    {% else %}
    <div class="tc-empty" data-i18n="No jobs yet. Open any tool and submit an analysis; the job will appear here — no sign-in required.|还没有任务。打开任意工具提交一次分析后，任务会出现在这里；未登录也可以。">No jobs yet. Open any tool and submit an analysis; the job will appear here — no sign-in required.</div>
    {% endif %}
  </section>

  <p class="tc-note" data-i18n="This list contains task metadata. Save your results before the time shown by each tool. A Job ID or task link is a shareable capability link: anyone who has it can open the result until it expires.|此处列出任务摘要。请在相应工具标注的到期时间前保存结果。Job ID 或任务链接是可分享的能力链接：任何拿到它的人都能在到期前打开结果。">This list contains task metadata. Save your results before the time shown by each tool. A Job ID or task link is a shareable capability link: anyone who has it can open the result until it expires.</p>
</div>
<script>
(function(){
  function copyText(t){
    if(navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(t);
    var ta=document.createElement('textarea'); ta.value=t; document.body.appendChild(ta);
    ta.select(); try{document.execCommand('copy');}catch(e){} ta.remove();
    return Promise.resolve();
  }
  var lookupForm=document.getElementById('tc-job-lookup');
  if(lookupForm){
    lookupForm.addEventListener('submit', function(e){
      e.preventDefault();
      var input=lookupForm.querySelector('input[name="jobID"]');
      var value=input ? (input.value||'').trim() : '';
      if(!value){ if(input) input.focus(); return; }
      location.href='/task-center/?jobID='+encodeURIComponent(value);
    });
  }
  /* Active lookup view: poll the shared lookup API and reload in place when
     the job state changes (completed/failed/cancelled). */
  var jobView=document.getElementById('tc-jobview');
  if(jobView){
    var jid=jobView.getAttribute('data-job-id');
    var jstatus=jobView.getAttribute('data-status');
    if(jid && (jstatus==='queued' || jstatus==='running')){
      var pollTimer=setInterval(function(){
        fetch('/task-center/api/lookup?jobID='+encodeURIComponent(jid), {cache:'no-store'})
          .then(function(r){ return r.ok ? r.json() : Promise.reject(r); })
          .then(function(d){
            if(d && d.ok && d.job && d.job.status!==jstatus){
              clearInterval(pollTimer);
              location.replace('/task-center/?jobID='+encodeURIComponent(jid));
            }
          }).catch(function(){});
      }, 3000);
    }
  }
  document.addEventListener('click', function(e){
    var b=e.target.closest && e.target.closest('[data-copy]');
    if(!b) return;
    copyText(b.getAttribute('data-copy'));
    var old=b.textContent;
    var done=(window.PVDB_i18n && PVDB_i18n.t) ? PVDB_i18n.t('Copied','已复制') : 'Copied';
    b.textContent=done;
    setTimeout(function(){ b.textContent=old; },1500);
  });
  /* Live task status updates from the site-wide tracker (PVDB_tasks): update
     row badges/messages and the summary counters in place, no reload needed. */
  function tcStats(){
    var host=document.getElementById('tc-stats-live');
    if(!host) return;
    var stats={total:0,active:0,done:0,error:0};
    document.querySelectorAll('.tc-row').forEach(function(tr){
      var s=tr.getAttribute('data-status')||'';
      stats.total+=1;
      if(s==='queued'||s==='running'||s==='loading') stats.active+=1;
      else if(s==='complete'||s==='done') stats.done+=1;
      else if(s==='error'||s==='failed') stats.error+=1;
    });
    Object.keys(stats).forEach(function(k){
      var node=host.querySelector('b[data-stat="'+k+'"]');
      if(node) node.textContent=String(stats[k]);
    });
  }
  window.addEventListener('pvdb:tasks-updated', function(ev){
    var detail=(ev && ev.detail) || {};
    var changes=detail.changes || [];
    if(!changes.length) return;
    var changed=null;
    changes.forEach(function(c){
      if(!c || !c.job_id) return;
      var rows=document.querySelectorAll('.tc-row');
      for(var i=0;i<rows.length;i++){
        var tr=rows[i];
        if(tr.getAttribute('data-job-id')!==c.job_id) continue;
        var prev=tr.getAttribute('data-status')||'';
        if(prev===c.status) continue;
        tr.setAttribute('data-status', c.status);
        var badge=tr.querySelector('.tc-badge');
        if(badge){
          badge.className='tc-badge '+c.status;
          if(c.task && c.task.status_text) badge.textContent=c.task.status_text;
        }
        var msg=tr.querySelector('.tc-row-msg');
        if(msg){
          if(c.task && c.task.message && (c.status==='error'||c.status==='failed')){
            msg.hidden=false; msg.textContent=String(c.task.message).slice(0,120); msg.title=c.task.message;
          } else if(c.status!=='error' && c.status!=='failed'){
            msg.hidden=true;
          }
        }
        changed={job_id:c.job_id,status:c.status};
      }
    });
    tcStats();
    var jv=document.getElementById('tc-jobview');
    if(jv && changed && jv.getAttribute('data-job-id')===changed.job_id && jv.getAttribute('data-status')!==changed.status){
      location.replace('/task-center/?jobID='+encodeURIComponent(changed.job_id));
    }
  });
})();
</script>
</body>
</html>"""


def _fmt(ts):
    try:
        ts = float(ts or 0)
        if ts <= 0:
            return ""
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    except Exception:
        return ""


def _viewer_context(req):
    """Return (owners, user_uid, new_guest_cookie) for ownership checks.

    Mirrors the Task Center index: the SSO uid plus the browser's
    ``pvdb_guest`` cookie both act as owner ids, and a logged-in account also
    matches rows claimed via ``user_uid``.
    """
    owner, user, new_guest = pvdb_sso.owner_and_user(req)
    owners = [owner] if owner else []
    guest = (req.cookies.get(pvdb_sso.GUEST_COOKIE) or "").strip()
    guest_re = getattr(pvdb_sso, "GUEST_RE", None)
    if guest and guest_re is not None and not guest_re.match(guest):
        guest = ""
    if guest and guest not in owners:
        owners.append(guest)
    uid = (user or {}).get("uid") or ""
    return owners, uid, new_guest


def _shareable(row):
    # Global capability-link policy: every registered task can be shared by ID.
    return bool(row)


def _can_view_job(row, owners, user_uid):
    """Global job lookup: any existing registered Job ID can be opened.

    The Task Center *list* remains scoped to the current browser/account; only
    direct Job ID lookup is open to everyone.
    """
    return bool(row)


def _meta_progress(row):
    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
    value = meta.get("progress")
    if value is None or value == "":
        return None
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return None


def _meta_stage(row):
    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
    return str(meta.get("stage") or "")


def _job_payload(row):
    """Public JSON shape for one job row (never includes owner/user_uid)."""
    key = row.get("service") or ""
    label, label_zh, icon, _href = SERVICE_META.get(key, (key, key, "&#8226;", ""))
    status = _norm_status(row.get("status") or "queued")
    status_en, status_zh = STATUS_LABEL.get(status, (status, status))
    return {
        "service": key,
        "label": label,
        "label_en": label,
        "label_zh": label_zh,
        "icon": icon,
        "job_id": row.get("job_id") or "",
        "title": row.get("title") or "",
        "status": status,
        "status_en": status_en,
        "status_zh": status_zh,
        "message": row.get("message") or "",
        "progress": _meta_progress(row),
        "stage": _meta_stage(row),
        "url": _safe_url(row.get("url")),
        "public": _shareable(row),
        "created": row.get("created"),
        "updated": row.get("updated"),
        "created_str": _fmt(row.get("created")),
        "updated_str": _fmt(row.get("updated")),
        "meta": row.get("meta") if isinstance(row.get("meta"), dict) else {},
    }


def _json_no_store(payload, status=200):
    resp = make_response(jsonify(payload), status)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _with_guest_cookie(resp, new_guest):
    if new_guest:
        try:
            pvdb_sso.set_guest_cookie(resp, new_guest)
        except Exception:
            pass
    return resp


def make_task_center_blueprint(ctx):
    bp = Blueprint("pvdb_task_center", __name__, url_prefix="/task-center")
    cleanup_days = int(ctx.get("cleanup_days", 3))

    @bp.after_request
    def _private_history(resp):
        resp.headers["Cache-Control"] = "private, no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.vary.add("Cookie")
        return resp

    @bp.route("/")
    def index():
        service = (request.args.get("service") or "").strip()
        status = (request.args.get("status") or "").strip()
        q = (request.args.get("q") or "").strip()
        owners, uid, new_guest = _viewer_context(request)

        all_rows = pvdb_jobs.list_jobs(owners=owners, user_uid=uid, limit=300)
        rows = pvdb_jobs.list_jobs(
            owners=owners, user_uid=uid, service=service, status=status, q=q, limit=300)

        stats = {"total": len(all_rows), "active": 0, "done": 0, "error": 0}
        for row in all_rows:
            st = _norm_status(row.get("status") or "")
            if st in ("queued", "running"):
                stats["active"] += 1
            elif st in ("complete", "done"):
                stats["done"] += 1
            elif st in ("error", "failed"):
                stats["error"] += 1

        present = {r.get("service") for r in all_rows}
        services = []
        for key, (label, label_zh, _icon, _href) in SERVICE_META.items():
            if key in present:
                services.append((key, label, label_zh))
        for key in sorted(present - set(SERVICE_META)):
            services.append((key, key, key))
        statuses = [(key, en, zh) for key, (en, zh) in STATUS_LABEL.items()
                    if key not in ("done", "failed")]

        view = []
        for row in rows:
            key = row.get("service") or ""
            label, label_zh, icon, _href = SERVICE_META.get(
                key, (key, key, "&#8226;", ""))
            row_status = _norm_status(row.get("status") or "queued")
            status_en, status_zh = STATUS_LABEL.get(row_status, (row_status, row_status))
            url = _safe_url(row.get("url"))
            share = ""
            if _shareable(row) and url:
                share = url if url.startswith("http") else request.host_url.rstrip("/") + url
            view.append({
                "service": key,
                "label": label,
                "label_zh": label_zh,
                "icon": icon,
                "title": row.get("title") or "",
                "job_id": row.get("job_id") or "",
                "status": row_status,
                "status_en": status_en,
                "status_zh": status_zh,
                "message": row.get("message") or "",
                "url": url,
                "public": _shareable(row),
                "share_url": share,
                "created_str": _fmt(row.get("created")),
            })

        qcounts = pvdb_jobs.queue_counts()
        qview = []
        for item in pvdb_jobs.queue_snapshot(limit=20):
            key = item.get("service") or ""
            label, label_zh, icon, _href = SERVICE_META.get(
                key, (key, key, "&#8226;", ""))
            qstatus = _norm_status(item.get("status") or "queued")
            q_en, q_zh = STATUS_LABEL.get(qstatus, (qstatus, qstatus))
            qview.append({
                "service": key,
                "label": label,
                "label_zh": label_zh,
                "icon": icon,
                "job_id_masked": item.get("job_id_masked") or "",
                "status": qstatus,
                "status_en": q_en,
                "status_zh": q_zh,
                "wait_seconds": item.get("wait_seconds") or 0,
                "running_seconds": item.get("running_seconds") or 0,
            })

        # Unified Job ID lookup lives directly on this page (was /result/).
        jobid_q = (request.args.get("jobID") or request.args.get("job_id")
                   or request.args.get("jobId") or "").strip()
        lookup_job, lookup_code, lookup_permalink = None, "", ""
        if jobid_q:
            lrow = pvdb_jobs.lookup_job(jobid_q)
            if lrow and _can_view_job(lrow, owners, uid):
                lookup_job = _job_payload(lrow)
                lookup_permalink = (request.host_url.rstrip("/")
                                    + "/task-center/?jobID=" + quote(jobid_q, safe=""))
            else:
                lookup_code = "not_found"

        html = render_template_string(
            PAGE, css=ui.CSS, jobs=view, stats=stats, services=services,
            statuses=statuses, service=service, status=status, q=q,
            queue=qview, qcounts=qcounts, jobid_q=jobid_q,
            lookup_job=lookup_job, lookup_code=lookup_code,
            lookup_permalink=lookup_permalink)
        resp = make_response(html)
        resp.headers["Cache-Control"] = "no-store"
        if new_guest:
            pvdb_sso.set_guest_cookie(resp, new_guest)
        try:
            pvdb_jobs.cleanup(cleanup_days)
        except Exception:
            pass
        return resp

    @bp.route("/api/lookup")
    def api_lookup():
        raw = (request.args.get("jobID")
               or request.args.get("job_id")
               or request.args.get("jobId")
               or "").strip()
        if not raw:
            return _json_no_store({"ok": False, "error": "missing_job_id"}, 400)
        row = pvdb_jobs.lookup_job(raw)
        owners, uid, new_guest = _viewer_context(request)
        if not row or not _can_view_job(row, owners, uid):
            return _with_guest_cookie(
                _json_no_store({"ok": False, "error": "not_found"}, 404), new_guest)
        return _with_guest_cookie(
            _json_no_store({"ok": True, "job": _job_payload(row)}), new_guest)

    @bp.route("/api/jobs")
    def api_jobs():
        """Own jobs for the current browser/account (for the global task dock)."""
        try:
            limit = int(request.args.get("limit") or 100)
        except (TypeError, ValueError):
            limit = 100
        limit = max(1, min(300, limit))
        owners, uid, new_guest = _viewer_context(request)
        rows = pvdb_jobs.list_jobs(owners=owners, user_uid=uid, limit=limit)
        jobs = [_job_payload(row) for row in rows]
        resp = _json_no_store({
            "ok": True,
            "generated_at": time.time(),
            "count": len(jobs),
            "jobs": jobs,
        })
        return _with_guest_cookie(resp, new_guest)

    @bp.route("/api/queue")
    def api_queue():
        now = time.time()
        try:
            limit = int(request.args.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        limit = max(1, min(100, limit))
        _owners, _uid, new_guest = _viewer_context(request)
        items = pvdb_jobs.queue_snapshot(limit=limit, now=now)
        resp = _json_no_store({
            "ok": True,
            "generated_at": now,
            "totals": pvdb_jobs.queue_counts(),
            "queue": items,
        })
        return _with_guest_cookie(resp, new_guest)

    return bp
