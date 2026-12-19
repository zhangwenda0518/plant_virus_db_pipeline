"""Shared server-rendered UI kit for the account and admin consoles.

The pages are deliberately framework-free (Flask ``render_template_string``).
Layout follows the shadcn-admin information architecture (grouped sidebar,
slim header with a user menu, stat cards, compact data tables), while the
visual language is the portal's own: the deep-blue → teal gradient header,
light panels, green primary actions and the same muted palette as the
Virus-Evolution pages.
"""
from __future__ import annotations

import html as _html

# --------------------------------------------------------------------------- #
# Icons (16px, stroke = currentColor; lucide-style)
# --------------------------------------------------------------------------- #
_ICO = {
    "jobs": '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M3 12h18"/>',
    "shield": '<path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6l-7-3Z"/><path d="m9 12 2 2 4-4"/>',
    "users": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "terminal": '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
    "home": '<path d="m3 11 9-8 9 8"/><path d="M5 10v10h14V10"/>',
    "logout": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    "external": '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    "inbox": '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11Z"/>',
}


def icon(name: str, size: int = 16) -> str:
    path = _ICO.get(name, "")
    return (
        '<svg class="ico" width="%d" height="%d" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true">%s</svg>' % (size, size, path)
    )


def initials(email: str) -> str:
    email = (email or "?").strip()
    return (email[0] if email else "?").upper()


def role_label(role: str) -> str:
    return "Administrator｜管理员" if (role or "").lower() == "admin" else "User｜用户"


def bi(en_html: str, zh_html: str) -> str:
    """Bilingual HTML block driven by the site-wide ``data-i18n-html`` switch.

    The English side is rendered first (the portal's default language); the
    attribute carries both sides for ``/i18n.js`` to select on load/toggle.
    """
    return ('<span data-i18n-html="%s|%s">%s</span>'
            % (_html.escape(en_html, quote=True),
               _html.escape(zh_html, quote=True), en_html))


# --------------------------------------------------------------------------- #
# Design system — portal palette (deep blue / teal gradient + green accent)
# --------------------------------------------------------------------------- #
CSS = """
:root{
  --bg:#f4f6f8;--panel:#fff;--ink:#2c3e50;--text:#3d4f5e;--muted:#6b7a88;
  --line:#e3e8ee;--line-soft:#f0f3f5;--accent:#2c6e49;--accent-2:#35845a;
  --accent-soft:#eef7f1;--deep:#134e6f;--deep-2:#1a5276;--teal:#0f766e;
  --danger:#c62828;--danger-soft:#fdecea;--warn:#b45309;--radius:12px;
  --brand:linear-gradient(135deg,#134e6f,#1a5276 55%,#0f766e);
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;
  font-size:14px;line-height:1.55;-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.ico{flex:none;vertical-align:-2px}
.mono{font-family:var(--mono);font-size:11.5px}
.nowrap{white-space:nowrap}
.right{text-align:right}
.muted{color:var(--muted)}
.inline{display:inline;margin:0}

/* ---------- app shell ---------- */
.app{display:grid;grid-template-columns:246px minmax(0,1fr);
  grid-template-rows:56px minmax(0,1fr);grid-template-areas:"top top" "side main";
  min-height:100vh}
.topnav{grid-area:top;background:var(--brand);color:#fff;display:flex;align-items:center;
  gap:16px;padding:0 18px;position:sticky;top:0;z-index:40;
  box-shadow:0 2px 12px rgba(15,60,80,.16)}
.top-brand{display:flex;align-items:center;gap:10px;color:#fff;text-decoration:none;flex:none}
.top-brand:hover{text-decoration:none;color:#fff}
.brand-mark{width:30px;height:30px;border-radius:8px;background:rgba(255,255,255,.16);
  border:1px solid rgba(255,255,255,.34);display:grid;place-items:center;
  font-size:11px;font-weight:800;letter-spacing:.3px;color:#fff;flex:none}
.top-brand b{display:block;font-size:13.5px;line-height:1.15;white-space:nowrap;letter-spacing:.1px}
.top-brand small{display:block;font-size:10px;color:rgba(255,255,255,.72);margin-top:1px}
.crumb{font-size:12.5px;color:rgba(255,255,255,.78);display:flex;align-items:center;gap:7px;
  min-width:0;padding-left:14px;border-left:1px solid rgba(255,255,255,.22)}
.crumb a{color:rgba(255,255,255,.86);text-decoration:none}
.crumb a:hover{color:#fff;text-decoration:underline}
.crumb b{color:#fff;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.crumb .sep{color:rgba(255,255,255,.46)}
.topbar-right{margin-left:auto;display:flex;align-items:center;gap:10px}
.topnav .badge.admin{background:rgba(255,255,255,.16);color:#fff;border:1px solid rgba(255,255,255,.3)}
.sidebar{grid-area:side;background:#fff;border-right:1px solid var(--line);
  display:flex;flex-direction:column;position:sticky;top:56px;
  height:calc(100vh - 56px);z-index:30}
.side-nav{flex:1;overflow:auto;padding:12px 10px 16px}
.side-group{margin-top:12px}
.side-label{padding:0 10px 6px;font-size:10px;font-weight:700;letter-spacing:.09em;
  text-transform:uppercase;color:#93a1ad}
.side-link{display:flex;align-items:center;gap:9px;padding:8px 10px;border-radius:8px;
  color:#425466;font-size:13px;text-decoration:none;line-height:1.3;border:0;background:none;
  width:100%;font-family:inherit;cursor:pointer;text-align:left}
.side-link:hover{background:#f0f7f3;color:var(--accent);text-decoration:none}
.side-link.active{background:var(--accent-soft);color:#1e5b39;font-weight:600;
  box-shadow:inset 3px 0 0 var(--accent)}
.side-link .ico{opacity:.75}
.side-link .side-count{margin-left:auto;font-size:10.5px;background:#eef2f6;
  border-radius:999px;padding:0 7px;line-height:1.7;color:#64748b}
.as-btn{appearance:none}
.side-footer{border-top:1px solid var(--line);padding:10px}
.side-footer .side-link{color:#6b7a88}

/* ---------- top bar account menu ---------- */
.user-menu{position:relative}
.user-menu>summary{list-style:none;display:flex;align-items:center;gap:8px;cursor:pointer;
  padding:4px 9px 4px 4px;border:1px solid transparent;border-radius:999px;color:#fff}
.user-menu>summary::-webkit-details-marker{display:none}
.user-menu>summary:hover{background:rgba(255,255,255,.14);border-color:rgba(255,255,255,.28)}
.avatar{width:28px;height:28px;border-radius:50%;background:rgba(255,255,255,.2);
  border:1px solid rgba(255,255,255,.34);color:#fff;display:grid;place-items:center;
  font-size:12px;font-weight:800;flex:none}
.um-mail{font-size:12.5px;color:#fff;max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.caret{color:rgba(255,255,255,.75);font-size:10px}
.menu-pop{position:absolute;right:0;top:calc(100% + 8px);min-width:224px;background:#fff;
  border:1px solid var(--line);border-radius:10px;box-shadow:0 14px 36px rgba(16,40,60,.2);
  padding:6px;z-index:60;color:var(--text)}
.menu-who{padding:8px 10px 9px;border-bottom:1px solid var(--line-soft);margin-bottom:5px}
.menu-who b{display:block;color:var(--ink);font-size:12.5px;word-break:break-all}
.menu-who span{display:block;color:var(--muted);font-size:11px;margin-top:1px}
.menu-pop a,.menu-pop button{display:flex;width:100%;align-items:center;gap:8px;padding:7px 10px;
  border:0;border-radius:7px;background:none;color:var(--text);font:inherit;font-size:12.5px;
  text-align:left;cursor:pointer;text-decoration:none}
.menu-pop a:hover,.menu-pop button:hover{background:#f0f7f3;color:var(--accent);text-decoration:none}
.menu-pop .danger{color:var(--danger)}

/* ---------- content ---------- */
.main{grid-area:main;min-width:0;display:flex;flex-direction:column}
.content{width:100%;max-width:1240px;margin:0 auto;padding:24px 26px 64px;flex:1}
.page-head{display:flex;align-items:flex-end;justify-content:space-between;gap:14px;
  flex-wrap:wrap;margin:0 0 18px}
.page-title{font-size:22px;line-height:1.25;letter-spacing:-.015em;color:var(--deep);margin:0}
.sub{color:var(--muted);font-size:12.8px;margin:4px 0 0;max-width:76ch}
.page-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));gap:12px;margin:0 0 16px}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);
  padding:13px 15px;display:flex;flex-direction:column;gap:1px;min-width:0;
  box-shadow:0 1px 3px rgba(16,40,60,.04)}
.stat span{font-size:11.5px;color:var(--muted);font-weight:600;letter-spacing:.01em}
.stat b{font-size:23px;line-height:1.25;color:var(--deep);font-weight:700}
.stat small{font-size:10.5px;color:#94a3b8;display:block;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.card{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);
  box-shadow:0 1px 3px rgba(16,40,60,.04)}
.card-pad{padding:16px 18px}
.table-card{overflow:hidden}
.toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:12px 14px;
  border-bottom:1px solid var(--line);background:#fff}
.toolbar-note{font-size:11.5px;color:var(--muted);margin-left:2px}
.search{width:250px;max-width:52vw;padding:7px 10px;border:1px solid #cfd8dc;border-radius:8px;
  font:inherit;font-size:12.5px;background:#fff;color:var(--ink)}
.search:focus,select:focus,input:focus{outline:2px solid #9fc1da;outline-offset:1px;border-color:#76a7c9}
select{padding:7px 9px;border:1px solid #cfd8dc;border-radius:8px;font:inherit;
  font-size:12.5px;background:#fff;color:var(--ink)}
.table-wrap{overflow:auto}
table{width:100%;border-collapse:collapse;font-size:12px;background:#fff}
th{background:#eef5f1;color:var(--accent);text-align:left;font-weight:600;padding:8px 10px;
  border-bottom:1px solid var(--line);white-space:nowrap;font-size:11px;letter-spacing:.02em}
td{padding:9px 10px;border-bottom:1px solid var(--line-soft);vertical-align:middle}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover td{background:#fbfdfc}
.title-cell{max-width:420px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.id{display:block;white-space:nowrap;color:#334155}
.job-kind{display:inline-block;margin-top:2px;font-size:10px;color:#5f7f70;background:#eef7f1;
  border-radius:999px;padding:0 7px;line-height:1.7}
.actions-cell{display:flex;gap:4px;justify-content:flex-end;align-items:center;flex-wrap:nowrap}
.table-card td:last-child,.table-card th:last-child{white-space:nowrap}
.actions-cell .btn.sm{padding:4px 7px;font-size:11.5px}
.empty{padding:40px 20px;text-align:center;color:#94a3b8;font-size:13px}
.empty a{font-weight:600}

/* ---------- buttons / badges ---------- */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:1px solid #cfd8dc;
  background:#fff;color:var(--ink);border-radius:8px;padding:7px 12px;font:inherit;font-size:12.5px;
  font-weight:600;line-height:1.35;cursor:pointer;text-decoration:none;
  transition:background .12s,border-color .12s,color .12s}
.btn:hover{background:#f2f6fa;border-color:#9fc1da;text-decoration:none}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.btn.primary:hover{background:var(--accent-2);border-color:var(--accent-2)}
.btn.ghost{background:#fff;color:var(--ink)}
.btn.danger{color:var(--danger);border-color:#efc9c9;background:#fff}
.btn.danger:hover{background:var(--danger-soft)}
.btn.sm{padding:5px 10px;font-size:12px;border-radius:7px}
.btn.block{width:100%}
.btn:disabled{opacity:.5;cursor:not-allowed}
.badge{display:inline-flex;align-items:center;gap:4px;border-radius:999px;padding:1.5px 8px;
  font-size:10.5px;font-weight:700;letter-spacing:.02em;line-height:1.7;white-space:nowrap;
  background:#eef2f6;color:#51606f}
.badge.done,.badge.active,.badge.ok{background:var(--accent-soft);color:var(--accent)}
.badge.running{background:#fff4e5;color:var(--warn)}
.badge.queued{background:#e8f4f8;color:#1a5276}
.badge.error,.badge.disabled{background:var(--danger-soft);color:var(--danger)}
.badge.cancelled{background:#f1f5f9;color:#64748b}
.badge.admin{background:#ecfdf5;color:#047857;border:1px solid #a7f3d0}
.badge.user{background:#eef2f6;color:#475569}
.notice{display:flex;align-items:flex-start;gap:8px;border-radius:9px;padding:9px 12px;
  margin:0 0 14px;font-size:12.5px;line-height:1.5}
.notice.err{background:#fdecea;color:#a61b1b;border:1px solid #f5c6c3}
.notice.ok{background:var(--accent-soft);color:#1e5b39;border:1px solid #cfe6d8}
.notice.info{background:#eff6ff;color:#1d4ed8;border:1px solid #dbeafe}

/* ---------- forms ---------- */
.form-grid{display:grid;gap:12px;max-width:460px}
.field label{display:block;font-size:12px;font-weight:600;color:#475569;margin:0 0 5px}
.input{width:100%;padding:8px 10px;border:1px solid #cfd8dc;border-radius:8px;
  font:inherit;font-size:13px;color:var(--ink);background:#fff}
.form-actions{display:flex;gap:8px;align-items:center;margin-top:4px}
.hint{font-size:11.5px;color:var(--muted);margin:0}

/* ---------- auth pages ---------- */
.auth-page{min-height:100vh;display:grid;place-items:center;padding:28px 16px;
  background:radial-gradient(1100px 460px at 50% -10%,#e7f0ea 0%,rgba(231,240,234,0) 70%),var(--bg)}
.auth-card{width:min(430px,100%);background:#fff;border:1px solid var(--line);border-radius:16px;
  padding:28px 28px 24px;box-shadow:0 18px 50px rgba(16,40,60,.1)}
.auth-brand{display:flex;align-items:center;gap:10px;margin-bottom:20px}
.auth-brand .brand-mark{background:linear-gradient(135deg,#134e6f,#0f766e);
  border-color:rgba(19,78,111,.2)}
.auth-brand b{display:block;font-size:13.5px;color:var(--deep);line-height:1.2}
.auth-brand small{display:block;font-size:10.5px;color:var(--muted);margin-top:2px}
.auth-card h1{font-size:20px;letter-spacing:-.01em;color:var(--deep);margin:0 0 6px}
.auth-sub{color:var(--muted);font-size:12.5px;line-height:1.6;margin:0 0 16px}
.auth-form{display:grid;gap:11px;margin-top:4px}
.auth-form label{display:block;font-size:12px;font-weight:600;color:#475569;margin-bottom:5px}
.auth-form input{width:100%;padding:9px 11px;border:1px solid #cfd8dc;border-radius:8px;
  font:inherit;font-size:13.5px;background:#fff;color:var(--ink)}
.auth-links{margin:16px 0 0;font-size:12.5px;color:var(--muted);display:flex;gap:8px;
  justify-content:space-between;flex-wrap:wrap;align-items:center}
.auth-divider{height:1px;background:var(--line);margin:18px 0 14px}
.auth-foot{font-size:11.5px;color:#94a3b8;text-align:center;margin:18px 0 0;line-height:1.6}

/* ---------- row action menus ---------- */
.rowmenu{position:relative;display:inline-block}
.rowmenu>summary{list-style:none;cursor:pointer}
.rowmenu>summary::-webkit-details-marker{display:none}
.rowmenu-pop{position:absolute;right:0;top:calc(100% + 6px);z-index:40;background:#fff;
  border:1px solid var(--line);border-radius:9px;box-shadow:0 10px 28px rgba(16,40,60,.18);
  padding:8px;min-width:210px}
.rowmenu-pop input{width:100%;margin-bottom:6px;padding:6px 8px;border:1px solid #cfd8dc;
  border-radius:6px;font:inherit;font-size:12px}
.rowmenu-pop .btn{width:100%}

/* ---------- responsive ---------- */
@media (max-width:900px){
  .app{grid-template-columns:minmax(0,1fr);grid-template-rows:auto auto minmax(0,1fr);
    grid-template-areas:"top" "side" "main";min-width:0}
  .topnav,.sidebar,.main{min-width:0}
  .topnav{padding:0 12px;gap:10px}
  .top-brand small{display:none}
  .crumb{display:none}
  .sidebar{position:static;height:auto;border-right:0;border-bottom:1px solid var(--line)}
  .side-nav{display:flex;flex-wrap:wrap;gap:6px;padding:8px 10px;overflow:visible;min-width:0;width:100%}
  .side-group{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin:0}
  .side-nav .side-link,.side-footer .side-link{width:auto}
  .side-label{display:none}
  .side-footer{display:flex;flex-wrap:wrap;gap:4px;padding:6px 10px;border-top:0;min-width:0;overflow:visible}
  .side-link{white-space:nowrap}
  .content{padding:18px 14px 48px}
  .title-cell{max-width:230px}
  .um-mail{max-width:120px}
  .actions-cell{flex-wrap:wrap}
}
@media (max-width:520px){
  .topnav .badge.admin{display:none}
  .top-brand b{font-size:12.5px}
  .stats{grid-template-columns:repeat(auto-fit,minmax(132px,1fr))}
  /* Account job table: stack each row so Open/Delete stay reachable. */
  #jobTable thead{display:none}
  #jobTable,#jobTable tbody,#jobTable tr,#jobTable td{display:block;width:100%}
  #jobTable tr{border-top:1px solid var(--line);padding:10px 12px}
  #jobTable tr:first-child{border-top:0}
  #jobTable td{border:0;padding:3px 0}
  #jobTable .title-cell{max-width:none;white-space:normal}
  #jobTable .actions-cell{justify-content:flex-start;margin-top:6px}
}
/* ---------- site-wide nav on console / auth pages ----------
   The portal nav is injected above the console shell.  Keep it in normal
   flow so the console's own sticky header/sidebar geometry is unchanged,
   and hide its account pill (the console header already has one). */
body.pvdb-console #pvdb-nav,body.pvdb-auth #pvdb-nav{
  position:relative!important;top:auto!important;z-index:60}
body.pvdb-console #pvdb-nav .pvdb-account-slot{display:none!important}
body.pvdb-auth .auth-page{min-height:calc(100vh - 50px)}
"""
