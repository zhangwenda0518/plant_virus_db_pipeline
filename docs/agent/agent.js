/* ============================================================
 * Plant Virus DB — standalone Agent Workspace (/agent/)
 * ============================================================
 * Projects + conversations + server-side per-owner history for the PVDB
 * Agent (/api/agent/chat/stream).  Reuses the same 37-tool registry, MCP
 * skills, confirmation gate and browser-local WASM directives as the
 * site-wide AI Assistant.
 * ============================================================ */
(function () {
  'use strict';

  var state = {
    meta: null,
    projects: [],
    conversations: [],
    projectId: null,
    conversationId: null,
    conversation: null,
    skills: [],
    selectedSkills: [],
    busy: false,
    abort: null,
    lastQuestion: '',
    streamBubble: null,
    streamText: '',
    streamDone: false,
    recipes: [],
    toolNames: [],
    workflows: [],
    currentWorkflow: null,
    workflowRunId: null,
    search: '',
    liveTools: [],
    theme: null,
    inspectorTab: null,
    models: [],
    defaultModel: '',
    model: '',
    providers: [],
    serverProviders: [],
    providerSelection: { provider: 'server', model: '' },
    freeExpanded: false,
    modelTesting: false,
    modelTestResult: null,
    uploadLimits: null,
    attachments: [],
    attachmentSeq: 0,
    lastSent: null
  };

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = String(text);
    return node;
  }
  // Only mark interface copy. Never use a label pair for user-provided text.
  function uiText(en, zh) {
    return window.PVDB_i18n ? window.PVDB_i18n.t(en, zh) : en;
  }
  function uiLabel(tag, cls, en, zh) {
    var node = el(tag, cls, uiText(en, zh));
    node.setAttribute('data-i18n', en + '|' + zh);
    return node;
  }
  function uiAction(icon, en, zh) {
    var node = el('button', 'ag-icon-btn', icon);
    node.type = 'button';
    node.title = uiText(en, zh);
    node.setAttribute('aria-label', node.title);
    node.setAttribute('data-i18n-title', en + '|' + zh);
    node.setAttribute('data-i18n-aria', en + '|' + zh);
    return node;
  }
  function clear(node) { while (node && node.firstChild) node.removeChild(node.firstChild); }
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function safeHref(url) {
    if (typeof url !== 'string' || !url || /[\\\x00-\x1f]/.test(url)) return '';
    if (url.charAt(0) === '/' && url.charAt(1) !== '/') return url;
    if (/^https?:\/\//i.test(url)) return url;
    return '';
  }
  function toast(message, isError) {
    var box = $('toast');
    if (!box) return;
    box.textContent = String(message || '');
    box.className = 'ag-toast' + (isError ? ' err' : '');
    box.hidden = false;
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { box.hidden = true; }, 4200);
  }
  function fmtTime(ts) {
    if (!ts) return '';
    try {
      var d = new Date(Number(ts) * 1000);
      return d.toLocaleString();
    } catch (e) { return ''; }
  }
  function shortTime(ts) {
    if (!ts) return '';
    try { return new Date(Number(ts) * 1000).toLocaleDateString(); } catch (e) { return ''; }
  }
  function formatBytes(n) {
    n = Number(n || 0);
    if (!n) return '0 B';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(n < 10240 ? 1 : 0) + ' KB';
    return (n / (1024 * 1024)).toFixed(1) + ' MB';
  }

  async function api(path, opts) {
    opts = opts || {};
    var headers = Object.assign({ 'Accept': 'application/json' }, opts.headers || {});
    var init = { method: opts.method || 'GET', headers: headers, credentials: 'same-origin' };
    if (opts.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    var res = await fetch(path, init);
    var data = null;
    try { data = await res.json(); } catch (e) {}
    if (!res.ok || !data || data.ok === false) {
      var err = new Error((data && data.error) || ('HTTP ' + res.status));
      err.status = res.status; err.code = data && data.code;
      throw err;
    }
    return data;
  }

  // ---------------------------------------------------------------- markdown
  // One renderer for streaming, completed and restored answers. Never load remote images.
  var markdown;
  function makeMarkdown() {
    var md = window.markdownit({html:false, breaks:true, linkify:true, maxNesting:32});
    md.disable('image');
    var allowed = md.validateLink;
    md.validateLink = function (url) { return !!safeHref(url) && allowed(url); };
    md.renderer.rules.link_open = function (tokens,i,options,env,renderer) {
      tokens[i].attrSet('rel','noopener noreferrer');
      tokens[i].attrSet('target','_blank');
      return renderer.renderToken(tokens,i,options);
    };
    md.renderer.rules.table_open = function () { return '<div class="ag-scroll" tabindex="0"><table>'; };
    md.renderer.rules.table_close = function () { return '</table></div>'; };
    // Parse math before Markdown consumes TeX escapes. Code spans and fences stay literal.
    md.inline.ruler.before('escape','pv_math',function (s,silent) {
      var begin=s.pos, a=s.src.slice(begin,begin+2), open=a==='$$'||a==='\\('||a==='\\[' ? a : a[0]==='$'?'$':'';
      if (!open || !window.katex || (open==='$' && /\s/.test(a[1]))) return false;
      var close=open==='\\('?'\\)':open==='\\['?'\\]':open;
      var start=begin+open.length, end=s.src.indexOf(close,start);
      while(end!==-1 && end<s.posMax && s.src[end-1]==='\\') end=s.src.indexOf(close,end+1);
      if (end<=start || end+close.length>s.posMax || end-start>2500) return false;
      var body=s.src.slice(start,end);
      if (open==='$' && (/\n|\s$/.test(body)||/\d/.test(s.src[end+1]))) return false;
      if (!silent) {
        var token=s.push('pv_math','',0);
        token.content=body; token.markup=open; token.meta={raw:s.src.slice(begin,end+close.length)};
      }
      s.pos=end+close.length;
      return true;
    });
    md.renderer.rules.pv_math=function(tokens,i,options,env) {
      var t=tokens[i], display=t.markup==='$$'||t.markup==='\\[';
      if (++env.mathCount>64) return esc(t.meta.raw);
      try {
        return window.katex.renderToString(t.content,{displayMode:display,trust:false,throwOnError:true,
          strict:'error',maxSize:10,maxExpand:300});
      } catch (_) { return esc(t.meta.raw); }
    };
    return md;
  }
  function renderMarkdown(text) {
    var raw=String(text || '');
    if (raw.length<=150000 && window.markdownit) {
      try {
        if (!markdown) markdown=makeMarkdown();
        return markdown.render(raw,{mathCount:0});
      } catch (_) { /* keep the source readable if a dependency fails */ }
    }
    return esc(raw).replace(/\n/g,'<br>');
  }
  function paintAnswer(node,text,streaming) {
    node.setAttribute('translate','no');
    node.innerHTML=renderMarkdown(text);
    if (streaming) return;
    node.querySelectorAll('pre > code').forEach(function(code) {
      var copy=uiLabel('button','ag-code-copy','Copy code','复制代码');
      copy.type='button';
      copy.onclick=async function () {
        try { await navigator.clipboard.writeText(code.textContent); toast(uiText('Copied','已复制')); }
        catch (_) { toast(uiText('Select and copy the code manually.','请选中代码后手动复制。'),true); }
      };
      code.parentNode.before(copy);
    });
  }
  function showEvidence(box,items) {
    if (!Array.isArray(items)) return;
    var list=el('ol','ag-sources');
    items.slice(0,20).forEach(function(item) {
      if (!item || typeof item!=='object') return;
      var doi=String(item.doi||'').replace(/^https?:\/\/doi\.org\//i,'');
      var href=safeHref(item.url||item.href) || (/^10\.\d{4,9}\/\S+$/i.test(doi)?'https://doi.org/'+doi:
        /^\d{1,9}$/.test(item.pmid)?'https://pubmed.ncbi.nlm.nih.gov/'+item.pmid+'/':'');
      var title=item.title||item.source||item.tool||href;
      if (!title) return;
      var li=el('li'), entry=el(href?'a':'span','',title);
      if (href) {entry.href=href;entry.rel='noopener noreferrer';entry.target='_blank';}
      li.appendChild(entry);
      var extra=[item.title && item.source,item.snapshot,item.year].filter(Boolean);
      if (extra.length) li.appendChild(el('small','',' · '+extra.join(' · ')));
      if (item.truncated) li.appendChild(uiLabel('small','',' · Partial results',' · 部分结果'));
      if (item.payload_valid===false) li.appendChild(uiLabel('small','',' · Invalid result',' · 结果无效'));
      list.appendChild(li);
    });
    if (!list.childElementCount) return;
    var details=el('details','ag-evidence');
    details.appendChild(uiLabel('summary','','Sources and tool records','来源与工具记录'));
    details.appendChild(list);box.appendChild(details);
  }

  // ------------------------------------------------------------- presentation
  function ensureLocalWorkbench() {
    if (window.PVDBLocalWorkbench) return Promise.resolve(window.PVDBLocalWorkbench);
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = '/lib/local-workbench.js?v=20261218f';
      s.onload = function () {
        if (window.PVDBLocalWorkbench) resolve(window.PVDBLocalWorkbench);
        else reject(new Error('local workbench failed to load'));
      };
      s.onerror = function () { reject(new Error('local workbench failed to load')); };
      document.head.appendChild(s);
    });
  }
  function queueLocalTool(it, btn) {
    if (!it || !it.tool) return;
    if (btn) { btn.disabled = true; btn.textContent = 'Queueing…'; }
    ensureLocalWorkbench().then(function (wb) {
      return wb.init().then(function () {
        var job = wb.queueLocalJob(it.tool, {
          title: it.title || it.tool_name || it.tool,
          inputs: it.inputs || [],
          params: it.params || {}
        });
        return wb.jobUrl(job.id);
      });
    }).then(function (url) {
      var link = document.createElement('a');
      link.className = 'ag-btn ag-btn-primary';
      link.href = url; link.target = '_blank'; link.rel = 'noopener';
      link.textContent = 'Open browser workspace';
      if (btn && btn.parentNode) btn.parentNode.appendChild(link);
      if (btn) { btn.disabled = false; btn.textContent = 'Queued'; }
      try {
        var w = window.open(url, '_blank');
        if (w) { try { w.opener = null; } catch (e) {} }
      } catch (e) {}
    }).catch(function (err) {
      if (btn) { btn.disabled = false; btn.textContent = 'Run in browser workbench'; }
      toast(uiText('Local tool queue failed: ', '本地工具队列出错：') + (err && err.message ? err.message : err), true);
    });
  }
  function safeLink(href, text) {
    var safe = safeHref(href);
    if (!safe) return null;
    var a = el('a', '', text || href);
    a.href = safe; a.target = '_blank'; a.rel = 'noopener';
    return a;
  }
  function smallTable(columns, rows) {
    var tbl = document.createElement('table');
    var head = document.createElement('tr');
    (columns || []).forEach(function (c) { head.appendChild(el('th', '', c)); });
    tbl.appendChild(head);
    (rows || []).forEach(function (r) {
      var tr = document.createElement('tr');
      (columns || []).forEach(function (c) {
        var v = r && Object.prototype.hasOwnProperty.call(r, c) ? r[c] : '';
        tr.appendChild(el('td', '', typeof v === 'object' ? JSON.stringify(v) : v));
      });
      tbl.appendChild(tr);
    });
    return tbl;
  }
  function renderPresentation(box, items) {
    if (!Array.isArray(items) || !items.length) return;
    var wrap = el('div', 'ag-cards');
    items.forEach(function (it) {
      if (!it || typeof it !== 'object') return;
      var card = el('div', 'ag-card');
      var type = String(it.type || 'raw');
      var snap = it.snapshot ? (' · snapshot ' + it.snapshot) : '';
      if (type === 'table') {
        card.appendChild(el('div', 'ag-card-head', 'Table · ' + String(it.dataset || it.tool || '') +
          (it.total != null ? ' · total ' + it.total : '') + snap));
        var cols = Array.isArray(it.columns) ? it.columns : [];
        var rows = Array.isArray(it.rows) ? it.rows : [];
        if (cols.length && rows.length) card.appendChild(smallTable(cols, rows));
        else card.appendChild(el('div', 'ag-card-meta', 'No preview rows returned.'));
        if (Array.isArray(it.notes) && it.notes.length) card.appendChild(el('div', 'ag-card-note', it.notes.join(' · ')));
      } else if (type === 'profile') {
        card.appendChild(el('div', 'ag-card-head', 'Virus profile · ' + String(it.name || '') + snap));
        var sec = it.sections && typeof it.sections === 'object' ? it.sections : {};
        card.appendChild(el('div', 'ag-card-meta', Object.keys(sec).map(function (k) { return k + ': ' + sec[k]; }).join(' · ') || 'No section counts.'));
      } else if (type === 'task') {
        card.appendChild(el('div', 'ag-card-head', 'Task · ' + String(it.status || '') + snap));
        var tm = [];
        if (it.task_id) tm.push('task ' + it.task_id);
        if (it.job_id) tm.push('job ' + it.job_id);
        if (it.progress != null) tm.push(it.progress + '%');
        if (it.message) tm.push(String(it.message));
        card.appendChild(el('div', 'ag-card-meta', tm.join(' · ')));
        ['result_url', 'download_url', 'result_page'].forEach(function (k) {
          var a = safeLink(it[k], k.replace('_url', '').replace('_page', ' page'));
          if (a) { a.className = 'ag-btn'; card.appendChild(a); card.appendChild(document.createTextNode(' ')); }
        });
      } else if (type === 'similarity') {
        card.appendChild(el('div', 'ag-card-head', 'Similarity search · ' + String(it.status || '') + '/' + String(it.outcome || '') +
          (it.count != null ? ' · hits ' + it.count : '') + snap));
        if (it.search_id) card.appendChild(el('div', 'ag-card-meta', 'search ' + it.search_id));
        var hits = Array.isArray(it.hits) ? it.hits : [];
        if (hits.length) card.appendChild(smallTable(['query', 'subject', 'pident', 'evalue', 'lineage'], hits));
      } else if (type === 'local_tool') {
        card.appendChild(el('div', 'ag-card-head', 'Browser-local WASM tool · ' + String(it.tool_name || it.tool || '')));
        var localMeta = [];
        if (it.title) localMeta.push(String(it.title));
        var inputs = Array.isArray(it.inputs) ? it.inputs : [];
        if (inputs.length) localMeta.push('inputs: ' + inputs.map(function (x) { return x && x.name ? x.name : '?'; }).join(', '));
        if (it.params && typeof it.params === 'object' && Object.keys(it.params).length) {
          localMeta.push('params: ' + Object.keys(it.params).join(', '));
        }
        card.appendChild(el('div', 'ag-card-meta', localMeta.join(' · ')));
        card.appendChild(el('div', 'ag-card-note', 'Nothing runs on the server. Queue this job in the browser workspace and run the WASM tool locally; outputs stay in this browser.'));
        var acts = el('div', 'ag-card-actions');
        var runBtn = el('button', 'ag-btn ag-btn-primary', 'Run in browser workbench');
        runBtn.type = 'button';
        runBtn.onclick = function () { queueLocalTool(it, runBtn); };
        acts.appendChild(runBtn);
        var wbLink = safeLink('/local-workbench.html', 'Local workspace');
        if (wbLink) { wbLink.className = 'ag-btn'; acts.appendChild(wbLink); }
        card.appendChild(acts);
      } else if (type === 'error') {
        card.appendChild(el('div', 'ag-card-head', 'Tool error · ' + String(it.code || '')));
        card.appendChild(el('div', 'ag-card-note', String(it.message || '')));
      } else {
        card.appendChild(el('div', 'ag-card-head', String(it.tool || 'Result')));
        var pv = it.preview != null ? String(it.preview) : '';
        if (pv) card.appendChild(el('div', 'ag-card-note', pv.slice(0, 300)));
      }
      wrap.appendChild(card);
    });
    if (wrap.childElementCount) box.appendChild(wrap);
  }
  function renderSteps(box, steps) {
    if (!Array.isArray(steps) || !steps.length) return;
    var det = document.createElement('details');
    det.className = 'ag-steps';
    var sum = document.createElement('summary');
    sum.textContent = 'Tool steps (' + steps.length + ')';
    det.appendChild(sum);
    var ul = document.createElement('ul');
    steps.forEach(function (s, i) {
      var li = el('li', s && s.is_error ? 'err' : '', (s && s.step ? s.step : (i + 1)) + '. ' +
        (s && s.tool ? s.tool : '?') + ' · ' + (s && s.is_error ? 'error' : 'ok') +
        ' · ' + String((s && s.result_preview) || '').slice(0, 140));
      ul.appendChild(li);
    });
    det.appendChild(ul);
    box.appendChild(det);
  }
  function renderLiveTools(box, tools) {
    if (!Array.isArray(tools) || !tools.length) return;
    var wrap = el('div', 'ag-live-tools');
    tools.forEach(function (t) {
      var status = String(t.status || 'running');
      var card = el('div', 'ag-tool-card ' + status);
      var head = el('div', 'head');
      head.appendChild(el('span', '', (t.step ? t.step + '. ' : '') + String(t.tool || '?')));
      head.appendChild(statusLabel(status));
      card.appendChild(head);
      card.appendChild(el('div', 'body', String(t.body || '')));
      wrap.appendChild(card);
    });
    box.appendChild(wrap);
  }
  function renderAssistantBody(box, content, meta) {
    meta = meta || {};
    var md = el('div', 'ag-md');
    paintAnswer(md,content,false);
    box.appendChild(md);
    if (Array.isArray(meta.skills_used) && meta.skills_used.length) {
      var skills = el('div','ag-card-meta ag-skills-used'); skills.append(uiLabel('span','','Skills:','技能：'),' '+meta.skills_used.join(', ')); box.appendChild(skills);
    }
    if (meta.model) {
      var modelPid = (meta.provider_id && meta.provider_id !== 'server' && meta.provider_id !== 'custom')
        ? meta.provider_id : null;
      var used = (meta.model_label || modelLabel(meta.model, modelPid));
      if (meta.provider_name) used += ' · ' + meta.provider_name;
      else if (modelPid) {
        var mp = providerById(modelPid);
        if (mp) used += ' · ' + mp.name;
      }
      var model = el('div','ag-card-meta ag-model-used'); model.append(uiLabel('span','','Model:','模型：'),' '+used); box.appendChild(model);
    }
    showEvidence(box,meta.evidence);
    renderPresentation(box, meta.presentation || []);
    renderLiveTools(box, meta.live_tools || []);
    renderSteps(box, meta.steps || []);
  }
  function ensureLiveContainer() {
    var bubble = ensureStreamBubble();
    var box = bubble.querySelector('.ag-live-tools');
    if (!box) {
      box = el('div', 'ag-live-tools');
      bubble.appendChild(box);
    }
    return box;
  }
  function statusLabel(value) {
    var labels = {running:['Running','运行中'],ok:['Completed','已完成'],pending:['Awaiting confirmation','等待确认'],err:['Failed','失败']};
    var pair=Object.prototype.hasOwnProperty.call(labels,value) && labels[value];
    return pair ? uiLabel('span','',pair[0],pair[1]) : el('span','',value);
  }
  function onToolStart(data) {
    var item = {
      step: data.step, tool: data.tool || '?', status: 'running',
      body: '…', args: Array.isArray(data.args_keys) ? data.args_keys : []
    };
    state.liveTools.push(item);
    var card = el('div', 'ag-tool-card running');
    var head = el('div', 'head');
    head.appendChild(el('span', '', (item.step ? item.step + '. ' : '') + item.tool));
    head.appendChild(statusLabel('running'));
    card.appendChild(head);
    card.appendChild(el('div', 'body', item.body));
    item._card = card;
    ensureLiveContainer().appendChild(card);
    $('messages').scrollTop = $('messages').scrollHeight;
  }
  function onToolEnd(data) {
    var item = null;
    for (var i = state.liveTools.length - 1; i >= 0; i--) {
      var candidate = state.liveTools[i];
      if (candidate.status === 'running' && String(candidate.tool) === String(data.tool || '')) {
        item = candidate;
        break;
      }
    }
    if (!item) return;
    item.status = data.pending_confirmation ? 'pending' : (data.is_error ? 'err' : 'ok');
    var bits = [];
    if (data.elapsed_ms != null) bits.push(String(data.elapsed_ms) + ' ms');
    if (data.error_code) bits.push(String(data.error_code));
    if (data.result_preview) bits.push(String(data.result_preview).slice(0, 180));
    item.body = bits.join(' · ') || statusLabel(item.status).textContent;
    if (item._card) {
      item._card.className = 'ag-tool-card ' + item.status;
      var head = item._card.querySelector('.head');
      if (head && head.children[1]) head.children[1].replaceWith(statusLabel(item.status));
      var body = item._card.querySelector('.body');
      if (body) body.textContent = item.body;
    }
  }
  function updateSkillsNote() {
    var note = $('skills-note');
    if (!note) return;
    var builtin = state.skills.filter(function (s) { return s.source !== 'custom'; }).length;
    var custom = state.skills.length - builtin;
    if (state.selectedSkills.length) {
      note.textContent = uiText('Skills · ', '技能 · ') + state.selectedSkills.join(', ');
    } else {
      note.textContent = uiText('Skills · auto (' + builtin + ' built-in' + (custom ? ' + ' + custom + ' custom' : '') + ')',
        '技能 · 自动（内置 ' + builtin + (custom ? ' + 自定义 ' + custom : '') + '）');
    }
    updateComposerChips();
  }

  // ---------------------------------------------------------------- sidebar
  function renderAccount() {
    var meta = state.meta || {};
    var box = $('account-box');
    if (!box) return;
    if (meta.authenticated) {
      box.className = 'ag-account';
      $('account-label').textContent = meta.email || uiText('Account', '账号');
      $('account-link').textContent = uiText('Account', '账号');
      $('account-link').href = meta.account_url || '/account/';
    } else {
      box.className = 'ag-account is-guest';
      $('account-label').textContent = uiText('Guest mode', '游客模式');
      $('account-link').textContent = uiText('Sign in', '登录');
      $('account-link').href = meta.login_url || '/account/login?next=/agent/';
    }
    var note = $('retention-note');
    if (note) {
      var days = meta.history_retention_days || 30;
      note.textContent = (meta.authenticated ? uiText('Synced to your account', '已同步到你的账号') : uiText('Guest history in this browser', '游客历史记录保存在当前浏览器')) +
        uiText(' · auto-cleaned after ' + days + ' days', ' · ' + days + ' 天后自动清理');
    }
  }

  function renderProjects() {
    var box = $('project-list');
    clear(box);
    if (!state.projects.length) {
      box.appendChild(uiLabel('div', 'ag-empty', 'No projects yet.', '暂无项目。'));
      return;
    }
    var query = String(state.search || '').toLowerCase();
    state.projects.filter(function (p) {
      return !query || String(p.title || '').toLowerCase().indexOf(query) >= 0 ||
        String(p.recipe_key || '').toLowerCase().indexOf(query) >= 0;
    }).forEach(function (p) {
      var item = el('div', 'ag-item' + (p.id === state.projectId ? ' active' : ''));
      item.dataset.projectId = p.id;
      item.setAttribute('role', 'button');
      item.tabIndex = 0;
      var main = el('div', 'ag-item-main');
      main.appendChild(p.title ? el('div', 'ag-item-title', p.title) : uiLabel('div', 'ag-item-title', 'Untitled project', '未命名项目'));
      var sub = el('div', 'ag-item-sub');
      var count = p.conversation_count || 0;
      sub.appendChild(p.recipe_key && p.recipe_key !== 'general'
        ? el('span', '', p.recipe_key) : uiLabel('span', '', 'General', '通用'));
      sub.appendChild(uiLabel('span', '', ' · ' + count + (count === 1 ? ' chat' : ' chats'), ' · ' + count + ' 个对话'));
      if (p.updated_at) sub.appendChild(document.createTextNode(' · ' + shortTime(p.updated_at)));
      main.appendChild(sub);
      item.appendChild(main);
      var acts = el('div', 'ag-item-acts');
      var ren = uiAction('✎', 'Rename project', '重命名项目');
      ren.onclick = function (ev) { ev.stopPropagation(); renameProject(p); };
      var del = uiAction('✕', 'Delete project', '删除项目');
      del.onclick = function (ev) { ev.stopPropagation(); deleteProject(p); };
      acts.appendChild(ren); acts.appendChild(del);
      item.appendChild(acts);
      item.onclick = function () { selectProject(p.id); };
      item.onkeydown = function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); selectProject(p.id); } };
      box.appendChild(item);
    });
  }

  function renderConversations() {
    var box = $('conv-list');
    clear(box);
    if (!state.conversations.length) {
      box.appendChild(uiLabel('div', 'ag-empty', 'No conversations in this project. Click "+ New chat".', '此项目暂无对话。点击“＋ 新建对话”开始。'));
      return;
    }
    var query = String(state.search || '').toLowerCase();
    state.conversations.filter(function (c) {
      return !query || String(c.title || '').toLowerCase().indexOf(query) >= 0 ||
        String(c.last_message || '').toLowerCase().indexOf(query) >= 0;
    }).forEach(function (c) {
      var item = el('div', 'ag-item' + (c.id === state.conversationId ? ' active' : ''));
      item.dataset.conversationId = c.id;
      item.setAttribute('role', 'button');
      item.tabIndex = 0;
      var main = el('div', 'ag-item-main');
      main.appendChild(c.title ? el('div', 'ag-item-title', c.title) : uiLabel('div', 'ag-item-title', 'New conversation', '新对话'));
      var sub = el('div', 'ag-item-sub');
      var count = c.message_count || 0;
      sub.appendChild(uiLabel('span', '', count + (count === 1 ? ' message' : ' messages'), count + ' 条消息'));
      if (c.updated_at) sub.appendChild(document.createTextNode(' · ' + shortTime(c.updated_at)));
      if (c.last_message) sub.appendChild(document.createTextNode(' · ' + String(c.last_message).slice(0, 36)));
      main.appendChild(sub);
      item.appendChild(main);
      var acts = el('div', 'ag-item-acts');
      var ren = uiAction('✎', 'Rename conversation', '重命名对话');
      ren.onclick = function (ev) { ev.stopPropagation(); renameConversation(c); };
      var del = uiAction('✕', 'Delete conversation', '删除对话');
      del.onclick = function (ev) { ev.stopPropagation(); deleteConversation(c); };
      acts.appendChild(ren); acts.appendChild(del);
      item.appendChild(acts);
      item.onclick = function () { selectConversation(c.id); };
      item.onkeydown = function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); selectConversation(c.id); } };
      box.appendChild(item);
    });
  }

  function updateHeaderText() {
    var conv = state.conversation;
    var title = (conv && conv.title) || uiText('New conversation', '新对话');
    var meta = [];
    if (conv) {
      meta.push(conv.project_title || (state.projects.filter(function (p) { return p.id === conv.project_id; })[0] || {}).title || '');
      meta.push(conv.messages ? conv.messages.length + uiText(' message(s)', ' 条消息') : '');
    } else {
      meta.push(uiText('Select or create a project conversation', '选择或新建一个项目对话'));
    }
    $('conv-title').textContent = title;
    $('conv-meta').textContent = meta.filter(Boolean).join(' · ');
    $('conv-meta').classList.toggle('is-prompt', !conv);
  }

  function updateHeader() {
    var conv = state.conversation;
    updateHeaderText();
    $('btn-rename-conv').disabled = !conv;
    $('btn-delete-conv').disabled = !conv;
    updateComposerChips();
  }

  function welcomeIcon(kind) {
    var icons = {
      search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>',
      tool: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 7h14M5 12h14M5 17h9"/><circle cx="8" cy="7" r="1.6" fill="currentColor"/><circle cx="15" cy="12" r="1.6" fill="currentColor"/><circle cx="11" cy="17" r="1.6" fill="currentColor"/></svg>',
      flow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="6" height="5" rx="1.5"/><rect x="15" y="15" width="6" height="5" rx="1.5"/><path d="M9 6.5h4a2 2 0 0 1 2 2v6.5M6 9v5a2 2 0 0 0 2 2h4"/></svg>',
      wasm: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4M7.5 9.5l2 2-2 2M12.5 13.5h4"/></svg>'
    };
    return icons[kind] || '';
  }

  function showWelcome() {
    clear($('messages'));
    var project = state.projects.filter(function (p) { return p.id === state.projectId; })[0];
    var examples = project && Array.isArray(project.example_questions) ? project.example_questions : [];
    var box = el('div', 'ag-welcome');
    box.id = 'welcome-card';
    box.appendChild(uiLabel('div', 'ag-welcome-kicker', 'PVDP Agent workspace', 'PVDP 智能体工作区'));
    box.appendChild(uiLabel('h2', '', 'Start a research conversation', '开始研究对话'));
    box.appendChild(uiLabel('p', 'ag-welcome-lead',
      'Ask in natural language. The Agent can resolve viruses, query PVDP data, call platform tools and run workflows.',
      '用自然语言提问。智能体可以识别病毒名称、查询 PVDP 数据并调用平台工具和工作流。'));
    var grid = el('div', 'ag-cap-grid');
    [
      ['search', 'Explore PVDP', 'Resolve virus names, taxonomy, hosts, sequences and module profiles.',
        '浏览 PVDP', '查看病毒名称、分类、宿主、序列和各模块的档案。'],
      ['tool', 'Analysis & tools', 'Design primers, classify contigs, launch jobs and inspect results.',
        '分析工具', '引物设计、序列片段分类、任务提交与结果查看。'],
      ['flow', 'Guided workflows', 'Deterministic tool steps with Agent-written interpretation.',
        '引导式工作流', '按固定步骤运行工具，由智能体解读结果。'],
      ['wasm', 'Browser-local WASM', 'SDT, Phylo, Consensus, WALRUS and Docking without uploading sequences.',
        '浏览器本地工具', 'SDT、Phylo、Consensus、WALRUS 与 Docking 可在浏览器内运行，无需上传序列。']
    ].forEach(function (item) {
      var card = el('div', 'ag-cap');
      var ico = el('span', 'ag-cap-ico');
      ico.innerHTML = welcomeIcon(item[0]);
      var txt = el('div', 'ag-cap-txt');
      txt.appendChild(uiLabel('b', '', item[1], item[3]));
      txt.appendChild(uiLabel('small', '', item[2], item[4]));
      card.appendChild(ico);
      card.appendChild(txt);
      grid.appendChild(card);
    });
    box.appendChild(grid);
    var ctx = el('div', 'ag-welcome-context');
    ctx.appendChild(uiLabel('span', 'ag-k', 'Current project', '当前项目'));
    ctx.appendChild(project && project.title ? el('b', '', project.title) : (project ? uiLabel('b', '', 'Untitled project', '未命名项目') : uiLabel('b', '', 'No project selected', '尚未选择项目')));
    if (project) ctx.appendChild(project.recipe_key && project.recipe_key !== 'general'
      ? el('span', 'ag-tag', project.recipe_key) : uiLabel('span', 'ag-tag', 'General', '通用'));
    if (examples.length) ctx.appendChild(uiLabel('span', 'ag-k ag-k-right', examples.length + ' suggested prompts', examples.length + ' 个建议问题'));
    box.appendChild(ctx);
    if (examples.length) {
      box.appendChild(uiLabel('p', 'ag-welcome-label', 'Try a prompt', '试试这些问题'));
      var ex = el('div', 'ag-examples');
      examples.forEach(function (q) {
        var b = el('button', 'ag-example', q);
        b.type = 'button';
        b.onclick = function () { $('composer').value = q; $('composer').focus(); };
        ex.appendChild(b);
      });
      box.appendChild(ex);
    }
    box.appendChild(uiLabel('p', 'ag-welcome-foot',
      'Write operations always require your confirmation. Projects and conversations are private to your account and cleaned up automatically.',
      '写入操作都需要你确认。项目与对话仅对你的账号可见，并会自动清理。'));
    $('messages').appendChild(box);
  }

  function appendMessage(role, content, meta) {
    var welcome = document.getElementById('welcome-card');
    if (welcome && welcome.parentNode) welcome.parentNode.removeChild(welcome);
    if (role === 'user') {
      meta = meta || {};
      var u = el('div', 'ag-msg ag-msg-user');
      u.appendChild(el('div', 'ag-msg-text', content));
      var atts = Array.isArray(meta.attachments) ? meta.attachments : [];
      if (atts.length) {
        var arow = el('div', 'ag-msg-attachments');
        atts.forEach(function (a) {
          if (!a) return;
          var chip = el('span', 'ag-msg-att');
          chip.appendChild(el('span', 'ag-msg-att-name', '📎 ' + String(a.filename || 'file')));
          if (a.size) chip.appendChild(el('span', 'ag-msg-att-size', formatBytes(a.size)));
          if (a.truncated) chip.title = 'Content was truncated for the model context';
          arow.appendChild(chip);
        });
        u.appendChild(arow);
      }
      $('messages').appendChild(u);
      $('messages').scrollTop = $('messages').scrollHeight;
      return u;
    }
    if (role === 'system') {
      var s = el('div', 'ag-msg ag-msg-system', content);
      $('messages').appendChild(s);
      $('messages').scrollTop = $('messages').scrollHeight;
      return s;
    }
    var a = el('div', 'ag-msg ag-msg-assistant');
    renderAssistantBody(a, content, meta);
    $('messages').appendChild(a);
    $('messages').scrollTop = $('messages').scrollHeight;
    return a;
  }

  // ------------------------------------------------------------------ load
  async function loadMeta() {
    state.meta = await api('/api/agent/workspace/meta');
    state.recipes = state.meta.recipes || [];
    state.toolNames = state.meta.tool_names || [];
    state.models = Array.isArray(state.meta.models) ? state.meta.models.slice() : [];
    state.defaultModel = state.meta.default_model ||
      (state.models[0] && state.models[0].id) || 'deepseek-flash';
    state.uploadLimits = state.meta.upload || { max_files: 5, max_bytes: 5 * 1024 * 1024 };
    if (!state.models.length) {
      state.models = [{ id: state.defaultModel, label: state.defaultModel, description: '', default: true }];
    }
    if (Array.isArray(state.meta.server_providers) && state.meta.server_providers.length) {
      state.serverProviders = state.meta.server_providers;
    } else {
      state.serverProviders = [{
        id: 'server', name: 'PVDB Server', description: 'Server-managed API',
        custom: false, models: state.models
      }];
    }
    state.providers = loadProviders();
    var savedSelection = null;
    try {
      var rawSel = localStorage.getItem(PROVIDERS_SELECTION_KEY) || '';
      if (rawSel) savedSelection = JSON.parse(rawSel);
    } catch (e) {}
    if (!savedSelection || typeof savedSelection !== 'object') {
      var legacyModel = '';
      try { legacyModel = localStorage.getItem('pvdb_agent_model') || ''; } catch (e) {}
      var freeDefault = defaultFreeSelection();
      savedSelection = freeDefault || { provider: 'server', model: legacyModel || state.defaultModel };
    }
    state.providerSelection = {
      provider: String(savedSelection.provider || 'server'),
      model: String(savedSelection.model || state.defaultModel)
    };
    resolveProviderSelection();
    renderModelPicker();
    renderAccount();
  }

  var PROVIDERS_KEY = 'pvdb_agent_providers_v1';
  var PROVIDERS_SELECTION_KEY = 'pvdb_agent_model_selection_v1';
  var MAX_PROVIDERS = 8;

  function loadProviders() {
    try {
      var raw = localStorage.getItem(PROVIDERS_KEY) || '[]';
      var list = JSON.parse(raw);
      if (!Array.isArray(list)) return [];
      return list.filter(function (p) {
        return p && typeof p === 'object' && p.id && p.name && p.base_url && Array.isArray(p.models) && p.models.length;
      }).slice(0, MAX_PROVIDERS).map(function (p) {
        return {
          id: String(p.id), name: String(p.name).slice(0, 60),
          base_url: String(p.base_url).slice(0, 450),
          api_key: String(p.api_key || '').slice(0, 500),
          models: p.models.map(function (m) { return String(m || '').trim(); }).filter(Boolean).slice(0, 60)
        };
      });
    } catch (e) { return []; }
  }
  function saveProviders() {
    try { localStorage.setItem(PROVIDERS_KEY, JSON.stringify(state.providers)); } catch (e) {}
  }
  function builtinProviders() {
    var list = (Array.isArray(state.serverProviders) && state.serverProviders.length)
      ? state.serverProviders
      : [{ id: 'server', name: 'PVDB Server', description: 'Server-managed API', custom: false, models: state.models }];
    return list.map(function (p) {
      var pid = String(p.id || 'server');
      return {
        id: pid,
        name: String(p.name || (pid === 'ofm-free' ? 'OFM Free' : 'PVDB Server')),
        description: String(p.description || ''),
        custom: false,
        free: !!(p.free || pid === 'ofm-free'),
        base_url: '',
        models: (Array.isArray(p.models) ? p.models : []).map(function (m) {
          if (typeof m === 'string') return { id: m, label: m, description: '' };
          return { id: String(m.id), label: String(m.label || m.id), description: String(m.description || '') };
        })
      };
    });
  }
  function serverProvider() {
    var list = builtinProviders();
    var hit = list.filter(function (p) { return p.id === 'server'; })[0];
    return hit || list[0] || {
      id: 'server', name: 'PVDB Server', custom: false, free: false, base_url: '',
      models: state.models.map(function (m) { return { id: m.id, label: m.label || m.id, description: m.description || '' }; })
    };
  }
  function providerById(id) {
    if (!id) id = 'server';
    var builtins = builtinProviders();
    for (var i = 0; i < builtins.length; i++) {
      if (builtins[i].id === id) return builtins[i];
    }
    var p = state.providers.filter(function (x) { return x.id === id; })[0];
    if (!p) return null;
    return {
      id: p.id, name: p.name, custom: true, free: false,
      description: '', base_url: p.base_url, api_key: p.api_key,
      models: p.models.map(function (m) { return { id: m, label: m, description: '' }; })
    };
  }
  function allProviders() {
    return builtinProviders().concat(state.providers.map(function (p) {
      return {
        id: p.id, name: p.name, custom: true, free: false,
        description: '', base_url: p.base_url, api_key: p.api_key,
        models: p.models.map(function (m) { return { id: m, label: m, description: '' }; })
      };
    }));
  }
  function currentProvider() {
    return providerById(state.providerSelection && state.providerSelection.provider) || serverProvider();
  }
  function defaultFreeSelection() {
    var free = providerById('ofm-free');
    if (free && free.models.some(function (m) { return m.id === 'auto'; })) {
      return { provider: 'ofm-free', model: 'auto' };
    }
    return null;
  }
  function resolveProviderSelection() {
    var prov = providerById(state.providerSelection && state.providerSelection.provider);
    var mid = state.providerSelection && state.providerSelection.model;
    if (!prov) {
      var freeDefault = defaultFreeSelection();
      if (freeDefault) {
        state.providerSelection = freeDefault;
        state.model = freeDefault.model;
        return;
      }
      prov = serverProvider();
    }
    if (!prov.models.some(function (m) { return m.id === mid; })) {
      if (prov.id === 'server') {
        var freeDefault2 = defaultFreeSelection();
        if (freeDefault2) {
          state.providerSelection = freeDefault2;
          state.model = freeDefault2.model;
          return;
        }
        mid = state.defaultModel;
      } else {
        mid = prov.custom ? (prov.models[0] && prov.models[0].id) : (prov.models[0] && prov.models[0].id);
      }
    }
    if (!mid) mid = state.defaultModel || (state.models[0] && state.models[0].id) || 'deepseek-flash';
    state.providerSelection = { provider: prov.id, model: mid };
    state.model = mid;
  }
  function modelLabel(id, providerId) {
    var prov = providerId ? providerById(providerId) : null;
    if (prov) {
      var hit = prov.models.filter(function (m) { return m.id === id; })[0];
      if (hit) return hit.label || hit.id;
    }
    var builtins = builtinProviders();
    for (var i = 0; i < builtins.length; i++) {
      var bhit = builtins[i].models.filter(function (m) { return m.id === id; })[0];
      if (bhit) return bhit.label || bhit.id;
    }
    for (var j = 0; j < state.providers.length; j++) {
      if (state.providers[j].models.indexOf(id) >= 0) return id;
    }
    return String(id || '');
  }
  function selectionStatusText() {
    var prov = currentProvider();
    return prov.name + ' · ' + modelLabel(state.providerSelection.model, prov.id);
  }
  function renderModelPicker() {
    resolveProviderSelection();
    var prov = currentProvider();
    var current = $('model-picker-current');
    var btn = $('model-picker-btn');
    if (current) current.textContent = modelLabel(state.providerSelection.model, prov.id);
    if (btn) {
      btn.title = prov.name + ' · ' + modelLabel(state.providerSelection.model, prov.id) +
        (prov.description ? ' — ' + prov.description : ' — choose model or configure API');
    }
    renderModelMenu();
  }
  function closeModelMenu() {
    var menu = $('model-menu');
    var btn = $('model-picker-btn');
    if (menu) menu.hidden = true;
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }
  function toggleModelMenu() {
    var menu = $('model-menu');
    var btn = $('model-picker-btn');
    if (!menu) return;
    var open = menu.hidden;
    if (open) renderModelMenu();
    menu.hidden = !open;
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) closeMoreMenu();
  }
  function renderModelMenu() {
    var menu = $('model-menu');
    if (!menu) return;
    clear(menu);
    function addOption(prov, m, sub) {
      var active = state.providerSelection.provider === prov.id && state.providerSelection.model === m.id;
      var opt = el('button', 'ag-model-option' + (active ? ' active' : '') + (sub ? ' sub' : ''));
      opt.type = 'button';
      opt.setAttribute('role', 'option');
      opt.setAttribute('aria-selected', active ? 'true' : 'false');
      var main = el('span', 'ag-model-opt-main');
      main.appendChild(el('b', '', m.label || m.id));
      if (m.description) main.appendChild(el('small', '', m.description));
      opt.appendChild(main);
      if (active) opt.appendChild(el('span', 'ag-model-check', '✓'));
      opt.onclick = function () { selectModel(prov.id, m.id); };
      menu.appendChild(opt);
    }
    allProviders().forEach(function (prov) {
      var head = el('div', 'ag-model-group-label');
      var gname = prov.custom ? prov.name : (prov.free ? prov.name + ' · FREE' : prov.name + ' (managed API)');
      head.appendChild(el('span', '', gname));
      if (prov.custom && prov.base_url) {
        head.appendChild(el('small', '', prov.base_url.replace(/^https:\/\//i, '')));
      } else if (prov.free) {
        head.appendChild(el('small', '', 'free upstream lanes'));
      }
      menu.appendChild(head);
      var expandable = prov.free && prov.models.length > 1 && prov.models[0].id === 'auto';
      if (expandable) {
        addOption(prov, prov.models[0], false);
        var rest = prov.models.slice(1);
        var toggle = el('button', 'ag-model-expand',
          (state.freeExpanded ? '▾ Hide free models (' + rest.length + ')' : '▸ Show all free models (' + rest.length + ')'));
        toggle.type = 'button';
        toggle.setAttribute('aria-expanded', state.freeExpanded ? 'true' : 'false');
        toggle.onclick = function (ev) {
          if (ev) ev.stopPropagation();
          state.freeExpanded = !state.freeExpanded;
          renderModelMenu();
        };
        menu.appendChild(toggle);
        if (state.freeExpanded) {
          rest.forEach(function (m) { addOption(prov, m, true); });
        }
      } else {
        prov.models.forEach(function (m) { addOption(prov, m, false); });
      }
    });
    if (!state.providers.length) {
      menu.appendChild(el('div', 'ag-model-empty', 'Add your own OpenAI-compatible API and models in settings below.'));
    }
    menu.appendChild(el('div', 'ag-model-sep'));
    var footer = el('div', 'ag-model-footer');
    var testBtn = el('button', 'ag-model-test-btn', state.modelTesting ? 'Testing…' : 'Test connection');
    testBtn.type = 'button';
    testBtn.disabled = !!state.modelTesting;
    testBtn.title = 'Send a tiny probe request using the selected model';
    testBtn.onclick = function (ev) {
      if (ev) ev.stopPropagation();
      testCurrentModel();
    };
    footer.appendChild(testBtn);
    var settings = el('button', 'ag-model-settings-btn', '＋ API & model settings');
    settings.type = 'button';
    settings.onclick = function () { closeModelMenu(); openApiModal(); };
    footer.appendChild(settings);
    menu.appendChild(footer);
    if (state.modelTestResult) {
      var cls = state.modelTestResult.ok === true ? ' ok' : (state.modelTestResult.ok === false ? ' err' : '');
      menu.appendChild(el('div', 'ag-model-test-result' + cls, state.modelTestResult.text));
    }
  }
  async function testCurrentModel() {
    if (state.modelTesting) return;
    var prov = currentProvider();
    var model = state.providerSelection && state.providerSelection.model;
    var label = modelLabel(model, prov.id);
    state.modelTesting = true;
    state.modelTestResult = { ok: null, text: 'Testing ' + prov.name + ' · ' + label + '…' };
    renderModelMenu();
    try {
      var body = { provider_id: prov.id, model: model };
      if (prov.custom) { body.api_base = prov.base_url; body.api_key = prov.api_key; }
      var res = await fetch('/api/agent/models/test', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
      });
      var data = null;
      try { data = await res.json(); } catch (e) {}
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && data.error) || ('HTTP ' + res.status));
      }
      var usedLabel = data.label || label;
      var bits = ['✓ ' + usedLabel + ' · ' + Math.round(data.latency_ms || 0) + ' ms'];
      if (data.attempts && data.attempts.length > 1) bits.push('switched ' + data.attempts.length + ' attempts');
      if (data.reply) bits.push(String(data.reply).slice(0, 80));
      state.modelTestResult = { ok: true, text: bits.join(' · ') };
      setStatus(uiText('Model OK: ', '模型可用：') + usedLabel + ' (' + Math.round(data.latency_ms || 0) + ' ms)');
    } catch (err) {
      state.modelTestResult = { ok: false, text: '✗ ' + (err && err.message ? err.message : 'connection failed') };
      setStatus('');
      toast(uiText('Connection test failed: ', '连接测试失败：') + (err && err.message ? err.message : err), true);
    } finally {
      state.modelTesting = false;
      if ($('model-menu') && !$('model-menu').hidden) {
        renderModelMenu();
        var resBox = document.querySelector('#model-menu .ag-model-test-result');
        if (resBox && resBox.scrollIntoView) {
          try { resBox.scrollIntoView({ block: 'nearest' }); } catch (e) {}
        }
      }
    }
  }
  function selectModel(providerId, modelId) {
    var prov = providerById(providerId);
    if (!prov || !prov.models.some(function (m) { return m.id === modelId; })) return;
    state.providerSelection = { provider: prov.id, model: modelId };
    state.model = modelId;
    try {
      localStorage.setItem(PROVIDERS_SELECTION_KEY, JSON.stringify(state.providerSelection));
      localStorage.setItem('pvdb_agent_model', modelId);
    } catch (e) {}
    renderModelPicker();
    closeModelMenu();
    setStatus(uiText('Model: ','模型：') + selectionStatusText());
    clearTimeout(selectModel._t);
    selectModel._t = setTimeout(function () {
      if ($('agent-status').textContent === uiText('Model: ','模型：') + selectionStatusText()) setStatus('');
    }, 1800);
  }

  // --------------------------------------------------------- API settings
  function openApiModal() {
    clearProviderForm();
    renderProviderList();
    $('api-modal').hidden = false;
    setTimeout(function () { try { $('api-provider-name').focus(); } catch (e) {} }, 30);
  }
  function closeApiModal() { $('api-modal').hidden = true; }
  function clearProviderForm() {
    if (!$('api-provider-form')) return;
    $('api-provider-id').value = '';
    $('api-provider-name').value = '';
    $('api-provider-base').value = '';
    $('api-provider-key').value = '';
    $('api-provider-models').value = '';
    $('api-form-status').textContent = '';
    $('api-provider-save').textContent = 'Save provider';
  }
  function renderProviderList() {
    var box = $('api-provider-list');
    if (!box) return;
    clear(box);
    builtinProviders().forEach(function (bp) {
      var card = el('div', 'ag-api-item');
      var main = el('div', 'ag-api-item-main');
      main.appendChild(el('b', '', bp.name + (bp.free ? ' · FREE' : '')));
      var note = bp.description || (bp.id === 'server' ? 'Built-in · server-managed API' : 'Built-in');
      var names = bp.models.slice(0, 5).map(function (m) { return m.label || m.id; }).join(', ');
      main.appendChild(el('small', '', note + ' · ' + bp.models.length + ' model(s)' + (names ? ': ' + names + (bp.models.length > 5 ? '…' : '') : '')));
      card.appendChild(main);
      box.appendChild(card);
    });
    if (!state.providers.length) {
      box.appendChild(el('div', 'ag-empty', 'No custom API providers yet. Add one below.'));
      return;
    }
    state.providers.forEach(function (p) {
      var card = el('div', 'ag-api-item');
      var main = el('div', 'ag-api-item-main');
      main.appendChild(el('b', '', p.name));
      main.appendChild(el('small', '', p.base_url + ' · ' + p.models.length + ' model(s): ' + p.models.slice(0, 4).join(', ') +
        (p.models.length > 4 ? '…' : '')));
      card.appendChild(main);
      var acts = el('div', 'ag-api-item-acts');
      var use = el('button', 'ag-btn', 'Use');
      use.type = 'button';
      use.onclick = function () {
        if (p.models.length) { selectModel(p.id, p.models[0]); closeApiModal(); }
      };
      var edit = el('button', 'ag-btn', 'Edit');
      edit.type = 'button';
      edit.onclick = function () {
        $('api-provider-id').value = p.id;
        $('api-provider-name').value = p.name;
        $('api-provider-base').value = p.base_url;
        $('api-provider-key').value = p.api_key;
        $('api-provider-models').value = p.models.join('\n');
        $('api-provider-save').textContent = 'Update provider';
        $('api-form-status').textContent = 'Editing ' + p.name;
        $('api-provider-name').focus();
      };
      var del = el('button', 'ag-btn ag-btn-danger', 'Delete');
      del.type = 'button';
      del.onclick = function () {
        if (!window.confirm('Delete API provider "' + p.name + '"?')) return;
        state.providers = state.providers.filter(function (x) { return x.id !== p.id; });
        saveProviders();
        if (state.providerSelection.provider === p.id) {
          state.providerSelection = { provider: 'server', model: state.defaultModel };
        }
        resolveProviderSelection();
        renderProviderList();
        renderModelPicker();
        $('api-form-status').textContent = uiText('Deleted provider ', '已删除服务商：') + p.name;
      };
      acts.appendChild(use); acts.appendChild(edit); acts.appendChild(del);
      card.appendChild(acts);
      box.appendChild(card);
    });
  }
  function saveProviderForm(ev) {
    ev.preventDefault();
    var status = $('api-form-status');
    var id = $('api-provider-id').value.trim();
    var name = $('api-provider-name').value.trim();
    var base = $('api-provider-base').value.trim();
    var key = $('api-provider-key').value.trim();
    var models = $('api-provider-models').value.split(/[\n,]+/).map(function (x) { return x.trim(); })
      .filter(function (x, i, arr) { return x && arr.indexOf(x) === i; });
    if (!name) { status.textContent = uiText('Provider name is required.', '请输入服务商名称。'); return; }
    if (!/^https:\/\//i.test(base)) { status.textContent = uiText('Base URL must start with https://', '服务地址必须以 https:// 开头。'); return; }
    if (/\b(localhost|127\.0\.0\.1|0\.0\.0\.0)\b/i.test(base)) {
      status.textContent = uiText('Localhost/private endpoints are not reachable from the server; use a public HTTPS endpoint.', '服务器无法访问本机或内网地址，请使用公开的 HTTPS 地址。'); return;
    }
    if (base.length > 450) { status.textContent = uiText('Base URL is too long.', '服务地址过长。'); return; }
    if (!key) { status.textContent = uiText('API key is required for a custom provider.', '自定义服务商需要 API 密钥。'); return; }
    if (!models.length) { status.textContent = uiText('Add at least one model id.', '请至少添加一个模型标识符。'); return; }
    if (models.some(function (m) { return !/^[A-Za-z0-9~][A-Za-z0-9._:/~-]{0,127}$/.test(m); })) {
      status.textContent = uiText('Model ids may only contain letters, numbers, . _ : / -', '模型标识符仅可使用字母、数字和 . _ : / -'); return;
    }
    if (id && !state.providers.some(function (p) { return p.id === id; })) id = '';
    if (!id && state.providers.length >= MAX_PROVIDERS) {
      status.textContent = uiText('At most ' + MAX_PROVIDERS + ' custom providers are supported.', '最多可添加 ' + MAX_PROVIDERS + ' 个自定义服务商。'); return;
    }
    var prov = {
      id: id || ('prov_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7)),
      name: name.slice(0, 60), base_url: base, api_key: key, models: models.slice(0, 60)
    };
    var isNew = !id;
    if (id) {
      state.providers = state.providers.map(function (p) { return p.id === id ? prov : p; });
    } else {
      state.providers.push(prov);
      state.providerSelection = { provider: prov.id, model: prov.models[0] };
      state.model = prov.models[0];
      try {
        localStorage.setItem(PROVIDERS_SELECTION_KEY, JSON.stringify(state.providerSelection));
        localStorage.setItem('pvdb_agent_model', state.model);
      } catch (e) {}
    }
    saveProviders();
    resolveProviderSelection();
    renderProviderList();
    renderModelPicker();
    $('api-provider-id').value = prov.id;
    $('api-provider-save').textContent = 'Update provider';
    status.textContent = 'Saved provider "' + prov.name + '".' +
      (isNew ? ' Selected ' + prov.models[0] + '.' : ' Pick its model from the Model menu.');
    if (state.providerSelection.provider === prov.id) {
      resolveProviderSelection();
      renderModelPicker();
    }
  }

  function recipeByKey(key) {
    return state.recipes.filter(function (r) { return r.key === key; })[0] || null;
  }
  function fillRecipeSelect(select, selected) {
    if (!select) return;
    clear(select);
    state.recipes.forEach(function (r) {
      var option = document.createElement('option');
      option.value = r.key;
      option.textContent = (r.title || r.key) + (r.title_zh ? ' · ' + r.title_zh : '');
      select.appendChild(option);
    });
    if (selected) select.value = selected;
  }
  function applyProjectDefaults(project) {
    if (!project) return;
    state.selectedSkills = Array.isArray(project.default_skills) ? project.default_skills.slice() : [];
    updateSkillsNote();
  }

  async function loadSkills() {
    var data = await api('/api/agent/skills');
    state.skills = (data.builtin || []).concat(data.custom || []);
    updateSkillsNote();
    var box = $('skill-list');
    clear(box);
    state.skills.forEach(function (s) {
      var label = document.createElement('label');
      var cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = s.name;
      cb.checked = state.selectedSkills.indexOf(s.name) >= 0;
      cb.onchange = function () {
        var idx = state.selectedSkills.indexOf(s.name);
        if (cb.checked && idx < 0) state.selectedSkills.push(s.name);
        if (!cb.checked && idx >= 0) state.selectedSkills.splice(idx, 1);
        updateSkillsNote();
      };
      label.appendChild(cb);
      label.appendChild(document.createTextNode(' ' + s.name + (s.source === 'custom' ? ' (custom)' : '')));
      var exp = el('button', 'ag-icon-btn', '⇩'); exp.type = 'button'; exp.title = 'Export skill .md';
      exp.onclick = function (ev) { ev.preventDefault(); ev.stopPropagation(); exportSkill(s.name); };
      label.appendChild(exp);
      if (s.source === 'custom') {
        var del = el('button', 'ag-icon-btn', '✕'); del.type = 'button'; del.title = 'Delete custom skill';
        del.onclick = async function (ev) {
          ev.preventDefault();
          if (!window.confirm('Delete custom skill "' + s.name + '"?')) return;
          try {
            await api('/api/agent/skills/' + encodeURIComponent(s.name), { method: 'DELETE' });
            state.selectedSkills = state.selectedSkills.filter(function (n) { return n !== s.name; });
            await loadSkills();
            $('skill-status').textContent = 'Deleted ' + s.name;
          } catch (err) { $('skill-status').textContent = uiText('Delete failed: ', '删除失败：') + err.message; }
        };
        label.appendChild(del);
      }
      box.appendChild(label);
    });
  }

  async function loadProjects(preferredId) {
    var data = await api('/api/agent/projects');
    state.projects = data.projects || [];
    if (!state.projects.length) {
      var created = await api('/api/agent/projects', { method: 'POST', body: { title: 'Default Project', description: '', recipe: 'general' } });
      state.projects = [created.project];
    }
    var ids = state.projects.map(function (p) { return p.id; });
    if (preferredId && ids.indexOf(preferredId) >= 0) state.projectId = preferredId;
    else if (!state.projectId || ids.indexOf(state.projectId) < 0) state.projectId = state.projects[0].id;
    var selectedProject = state.projects.filter(function (p) { return p.id === state.projectId; })[0];
    applyProjectDefaults(selectedProject);
    renderProjects();
    await loadConversations();
  }

  async function loadConversations(keepSelection) {
    if (!state.projectId) { state.conversations = []; renderConversations(); return; }
    var data = await api('/api/agent/conversations?project_id=' + encodeURIComponent(state.projectId));
    state.conversations = data.conversations || [];
    renderConversations();
    if (!keepSelection || !state.conversationId ||
        !state.conversations.some(function (c) { return c.id === state.conversationId; })) {
      if (state.conversations.length) {
        await selectConversation(state.conversations[0].id);
        return;
      }
      state.conversationId = null;
      state.conversation = null;
      updateHeader();
      showWelcome();
    } else {
      var current = state.conversations.filter(function (c) { return c.id === state.conversationId; })[0];
      if (current && state.conversation) {
        state.conversation.title = current.title;
        state.conversation.updated_at = current.updated_at;
        updateHeader();
      }
    }
  }

  async function selectProject(id) {
    if (state.busy) { toast(uiText('Please wait for the current response to finish.', '请等待当前回答完成。'), true); return; }
    if (id === state.projectId) return;
    state.projectId = id;
    state.conversationId = null;
    state.conversation = null;
    applyProjectDefaults(state.projects.filter(function (p) { return p.id === id; })[0]);
    renderProjects();
    closeMobileSidebar();
    await loadConversations();
  }

  async function createConversation() {
    var data = await api('/api/agent/conversations', { method: 'POST', body: { project_id: state.projectId } });
    return data.conversation;
  }

  async function selectConversation(id) {
    if (state.busy) { toast(uiText('Please wait for the current response to finish.', '请等待当前回答完成。'), true); return; }
    var data = await api('/api/agent/conversations/' + encodeURIComponent(id));
    state.conversation = data.conversation;
    state.conversationId = id;
    closeMobileSidebar();
    renderProjects();
    renderConversations();
    updateHeader();
    clear($('messages'));
    var msgs = state.conversation.messages || [];
    if (!msgs.length) {
      showWelcome();
    } else {
      msgs.forEach(function (m) {
        if (m.role === 'user') appendMessage('user', m.content || '', m.meta || {});
        else if (m.role === 'assistant') {
          var wrap = el('div', 'ag-msg ag-msg-assistant');
          renderAssistantBody(wrap, m.content || '', m.meta || {});
          $('messages').appendChild(wrap);
        } else {
          appendMessage('system', m.content || '');
        }
      });
      $('messages').scrollTop = $('messages').scrollHeight;
    }
  }

  async function renameProject(project) {
    var title = window.prompt('Project name:', project.title || '');
    if (title == null) return;
    title = title.trim();
    if (!title) return;
    try {
      await api('/api/agent/projects/' + encodeURIComponent(project.id), { method: 'PATCH', body: { title: title } });
      await loadProjects(project.id);
    } catch (err) { toast(err.message, true); }
  }
  async function deleteProject(project) {
    if (!window.confirm('Delete project "' + (project.title || '') + '" and all its conversations?')) return;
    try {
      await api('/api/agent/projects/' + encodeURIComponent(project.id), { method: 'DELETE' });
      if (state.projectId === project.id) { state.projectId = null; state.conversationId = null; state.conversation = null; }
      await loadProjects();
    } catch (err) { toast(err.message, true); }
  }
  async function renameConversation(conv) {
    var title = window.prompt('Conversation title:', conv.title || '');
    if (title == null) return;
    title = title.trim();
    if (!title) return;
    try {
      await api('/api/agent/conversations/' + encodeURIComponent(conv.id), { method: 'PATCH', body: { title: title } });
      await loadConversations(true);
      if (state.conversationId === conv.id) await selectConversation(conv.id);
    } catch (err) { toast(err.message, true); }
  }
  async function deleteConversation(conv) {
    if (!window.confirm('Delete conversation "' + (conv.title || '') + '"?')) return;
    try {
      await api('/api/agent/conversations/' + encodeURIComponent(conv.id), { method: 'DELETE' });
      if (state.conversationId === conv.id) { state.conversationId = null; state.conversation = null; }
      await loadProjects(state.projectId);
      if (!state.conversationId) { showWelcome(); updateHeader(); }
    } catch (err) { toast(err.message, true); }
  }

  // --------------------------------------------------------------- layout
  function updateComposerChips() {
    var project = state.projects.filter(function (p) { return p.id === state.projectId; })[0];
    var pchip = $('composer-project-chip');
    var rchip = $('composer-recipe-chip');
    var schip = $('composer-skills-chip');
    var pText = project ? (project.title || uiText('Untitled project', '未命名项目')) : uiText('No project', '未选项目');
    var rText = (project && project.recipe_key) || 'general';
    if (rText === 'general') rText = uiText('general', '通用');
    var sText = state.selectedSkills.length
      ? state.selectedSkills.join(', ')
      : uiText('Auto · ', '自动 · ') + state.skills.filter(function (x) { return x.source !== 'custom'; }).length + uiText(' built-in', ' 个内置技能');
    if (pchip) {
      pchip.textContent = uiText('Project · ', '项目 · ') + pText;
      pchip.title = uiText('Project: ', '项目：') + pText + uiText(' — open project policy', ' — 打开项目设置');
    }
    if (rchip) {
      rchip.textContent = uiText('Recipe · ', '模板 · ') + rText;
      rchip.title = uiText('Recipe: ', '模板：') + rText + uiText(' — open project policy', ' — 打开项目设置');
    }
    if (schip) {
      schip.textContent = uiText('Skills · ', '技能 · ') + sText;
      schip.title = uiText('Skills: ', '技能：') + sText + uiText(' — open skills', ' — 打开技能');
    }
  }
  function closeMoreMenu() {
    var menu = $('more-menu');
    var btn = $('btn-more');
    if (menu) menu.hidden = true;
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }
  function toggleMoreMenu() {
    var menu = $('more-menu');
    var btn = $('btn-more');
    if (!menu) return;
    var open = menu.hidden;
    menu.hidden = !open;
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  function refreshContext() {
    var panel=$('context-panel');
    if (!panel || panel.hidden) return;
    var project=state.projects.find(function(p){return p.id===state.projectId;});
    panel.replaceChildren(uiLabel('h3','','Current project','当前项目'),el('p','',project?project.title:'—'),
      uiLabel('h3','','Conversation','当前对话'),el('p','',$('conv-title').textContent),
      uiLabel('h3','','Draft attachments','草稿附件'));
    if (!state.attachments.length) panel.appendChild(uiLabel('p','ag-muted','No files attached','尚未添加附件'));
    state.attachments.forEach(function(a){panel.appendChild(el('p','',a.filename));});
    panel.appendChild(uiLabel('h3','','Sources in this conversation','本次对话的来源'));
    var list=el('ol','ag-sources'),seen=new Set();
    $('messages').querySelectorAll('.ag-sources li,.ag-md a[href]').forEach(function(n){
      var link=n.matches('a')?n:n.querySelector('a'),key=link?link.href:n.textContent;
      if(!key||seen.has(key))return;
      seen.add(key);
      if(link===n){var li=el('li');li.appendChild(n.cloneNode(true));list.appendChild(li);}
      else list.appendChild(n.cloneNode(true));
    });
    if(list.childElementCount) panel.appendChild(list);
    else panel.appendChild(uiLabel('p','ag-muted','Links and source records will appear here.','回答中的链接和来源记录会显示在这里。'));
  }
  function initContext() {
    $('btn-context').onclick=function(){openInspector('context',true);};
    var timer;
    var observer=new MutationObserver(function(){
      if($('context-panel').hidden || timer)return;
      timer=setTimeout(function(){timer=null;refreshContext();},220);
    });
    ['messages','conv-title','project-list','attachment-queue'].forEach(function(id){
      if($(id)) observer.observe($(id),{childList:true,subtree:true});
    });
    document.querySelectorAll('.ag-fold').forEach(function(btn){
      btn.onclick=function(){var target=$(btn.getAttribute('aria-controls'));target.hidden=!target.hidden;btn.setAttribute('aria-expanded',String(!target.hidden));};
    });
    $('search').addEventListener('input',function(){if(this.value)document.querySelectorAll('.ag-fold[aria-expanded=false]').forEach(function(btn){btn.click();});});
    if(location.hash!=='#draft')return;
    history.replaceState(null,'',location.pathname+location.search);
    try {
      var raw=sessionStorage.getItem('pvdp.handoff');sessionStorage.removeItem('pvdp.handoff');
      var data=JSON.parse(raw);
      if(data && typeof data.text==='string' && Date.now()-data.at<120000 && !$('composer').value){
        $('composer').value=data.text;
        $('composer').dispatchEvent(new Event('input',{bubbles:true}));
        $('composer').focus();
      }
    } catch (_) {toast(uiText('Could not restore your draft.','草稿恢复失败。'),true);}
  }
  function syncTopbarActive() {
    var inspector = $('inspector');
    var open = inspector && !inspector.hidden;
    var map = { context:'btn-context', workflows: 'btn-workflows', project: 'btn-project-settings', skills: 'btn-skills' };
    Object.keys(map).forEach(function (key) {
      var btn = $(map[key]);
      if (!btn) return;
      var active = open && state.inspectorTab === key;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }
  function updateNavHeight() {
    var nav = document.getElementById('pvdb-nav');
    var h = nav ? Math.round(nav.getBoundingClientRect().height) : 0;
    document.documentElement.style.setProperty('--ag-nav-h', h + 'px');
  }

  function syncThemeButton() {
    var btn = $('theme-toggle');
    if (!btn) return;
    var dark = document.documentElement.getAttribute('data-theme') === 'dark';
    var tint = document.querySelector('meta[name="theme-color"]');
    if (tint) tint.content = dark ? '#101b24' : '#ffffff';
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light';
    var label = dark ? uiText('Switch to light theme', '切换到浅色主题') : uiText('Switch to dark theme', '切换到深色主题');
    btn.title = label;
    btn.setAttribute('aria-label', label);
  }

  function updateScrim() {
    var scrim = $('ag-scrim');
    if (!scrim) return;
    var inspector = $('inspector');
    var side = $('sidebar');
    var needInspector = inspector && !inspector.hidden && window.innerWidth <= 1100;
    var needSidebar = side && side.classList.contains('open') && window.innerWidth <= 900;
    scrim.hidden = !(needInspector || needSidebar);
    if (side) side.setAttribute('aria-hidden', window.innerWidth <= 900 && !side.classList.contains('open') ? 'true' : 'false');
  }
  function closeMobileSidebar() {
    var side = $('sidebar');
    if (side) side.classList.remove('open');
    if ($('btn-sidebar')) $('btn-sidebar').setAttribute('aria-expanded', 'false');
    updateScrim();
  }
  function openInspector(tab, toggle) {
    var inspector = $('inspector');
    var shell = document.querySelector('.ag-app-shell');
    if (!inspector) return;
    if (toggle && state.inspectorTab === tab && !inspector.hidden) {
      closeInspector();
      return;
    }
    state.inspectorTab = tab;
    inspector.hidden = false;
    if (shell) shell.classList.add('inspector-open');
    ['context','workflows', 'project', 'skills'].forEach(function (key) {
      var panel = $(key === 'context' ? 'context-panel' : key === 'project' ? 'project-panel' : (key === 'skills' ? 'skill-panel' : 'workflow-panel'));
      if (panel) panel.hidden = key !== tab;
      var tabBtn = $('tab-' + key);
      if (tabBtn) tabBtn.setAttribute('aria-selected', key === tab ? 'true' : 'false');
    });
    if(tab==='context') refreshContext();
    var titleMap = { context:['Sources and context','来源与上下文'], workflows: ['Workflows', '工作流'], project: ['Project policy', '项目设置'], skills: ['Skills', '技能'] };
    var title = $('inspector-title');
    if (title) {
      var pair = titleMap[tab] || ['Inspector', '工作区面板'];
      title.replaceChildren(uiLabel('span', '', pair[0], pair[1]));
    }
    syncTopbarActive();
    updateScrim();
    closeMoreMenu();
    if (tab === 'workflows') {
      loadWorkflows().catch(function (err) { toast(err.message, true); });
    } else if (tab === 'project') {
      renderProjectSettings();
    } else if (tab === 'skills') {
      loadSkills().catch(function (err) { toast(err.message, true); });
    }
  }
  function closeInspector() {
    var inspector = $('inspector');
    var shell = document.querySelector('.ag-app-shell');
    if (inspector) inspector.hidden = true;
    if (shell) shell.classList.remove('inspector-open');
    ['context-panel','workflow-panel', 'project-panel', 'skill-panel'].forEach(function (id) {
      var panel = $(id);
      if (panel) panel.hidden = true;
    });
    state.inspectorTab = null;
    syncTopbarActive();
    updateScrim();
  }
  function initSidebarResize() {
    var handle = $('sidebar-resize');
    if (!handle || !window.localStorage) return;
    var saved = 0;
    try { saved = parseInt(localStorage.getItem('pvdb_agent_sidebar_width') || '0', 10); } catch (e) {}
    function apply(width) {
      width = Math.max(220, Math.min(430, Math.round(width)));
      document.documentElement.style.setProperty('--ag-side-width', width + 'px');
      return width;
    }
    if (saved >= 220 && saved <= 430) apply(saved);
    var dragging = false;
    var startX = 0;
    var startWidth = 292;
    handle.addEventListener('pointerdown', function (ev) {
      ev.preventDefault();
      dragging = true;
      startX = ev.clientX;
      startWidth = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--ag-side-width'), 10) || 292;
      handle.classList.add('dragging');
      try { handle.setPointerCapture(ev.pointerId); } catch (e) {}
    });
    handle.addEventListener('pointermove', function (ev) {
      if (!dragging) return;
      apply(startWidth + (ev.clientX - startX));
    });
    function stop() {
      if (!dragging) return;
      dragging = false;
      handle.classList.remove('dragging');
      var width = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--ag-side-width'), 10) || 292;
      try { localStorage.setItem('pvdb_agent_sidebar_width', String(width)); } catch (e) {}
    }
    handle.addEventListener('pointerup', stop);
    handle.addEventListener('pointercancel', stop);
    handle.addEventListener('keydown', function (ev) {
      if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
      ev.preventDefault();
      var current = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--ag-side-width'), 10) || 292;
      var width = apply(current + (ev.key === 'ArrowRight' ? 12 : -12));
      try { localStorage.setItem('pvdb_agent_sidebar_width', String(width)); } catch (e) {}
    });
  }

  // ------------------------------------------------- attachments & model
  function readyAttachments() {
    return state.attachments.filter(function (a) { return a && a.status === 'ready' && a.id; });
  }
  function publicAttachment(a) {
    return {
      id: a.id, filename: a.filename || 'file', size: a.size || 0,
      kind: a.kind || 'text', text_chars: a.text_chars || 0, truncated: !!a.truncated
    };
  }
  function updateSendButton() {
    var btn = $('btn-send');
    if (!btn) return;
    var uploading = state.attachments.some(function (a) { return a && a.status === 'uploading'; });
    btn.disabled = !!state.busy || uploading;
  }
  function renderAttachmentQueue() {
    var q = $('attachment-queue');
    if (!q) return;
    clear(q);
    if (!state.attachments.length) {
      q.hidden = true;
      updateSendButton();
      return;
    }
    q.hidden = false;
    state.attachments.forEach(function (att, idx) {
      var chip = el('div', 'ag-attach-chip ' + String(att.status || 'ready'));
      chip.appendChild(el('span', 'ag-attach-file', String(att.filename || 'file')));
      var metaText = att.status === 'uploading' ? 'uploading…' :
        (att.status === 'error' ? (att.error || 'failed') :
          (formatBytes(att.size) + (att.kind ? ' · ' + att.kind : '') + (att.truncated ? ' · truncated' : '')));
      chip.appendChild(el('span', 'ag-attach-meta', metaText));
      var rm = el('button', 'ag-attach-rm', '✕');
      rm.type = 'button';
      rm.title = 'Remove file';
      rm.setAttribute('aria-label', 'Remove ' + (att.filename || 'file'));
      rm.onclick = function () {
        var removed = state.attachments.splice(idx, 1)[0];
        if (removed && removed.id) {
          fetch('/api/agent/files/' + encodeURIComponent(removed.id), {
            method: 'DELETE', credentials: 'same-origin'
          }).catch(function () {});
        }
        renderAttachmentQueue();
      };
      chip.appendChild(rm);
      q.appendChild(chip);
    });
    updateSendButton();
  }
  async function uploadAgentFiles(fileList) {
    var files = Array.prototype.slice.call(fileList || []);
    if (!files.length) return;
    var maxFiles = Number((state.uploadLimits && state.uploadLimits.max_files) || 5);
    var maxBytes = Number((state.uploadLimits && state.uploadLimits.max_bytes) || 5 * 1024 * 1024);
    var room = Math.max(0, maxFiles - state.attachments.filter(function (a) { return a.status !== 'error'; }).length);
    if (files.length > room) {
      toast(uiText('At most ' + maxFiles + ' files can be attached per message.', '每条消息最多可附加 ' + maxFiles + ' 个文件。'), true);
      files = files.slice(0, room);
    }
    for (var i = 0; i < files.length; i++) {
      var file = files[i];
      var item = {
        _key: 'tmp_' + (++state.attachmentSeq),
        filename: file.name || 'file',
        size: file.size || 0,
        kind: 'uploading',
        status: 'uploading'
      };
      state.attachments.push(item);
      renderAttachmentQueue();
      if (file.size > maxBytes) {
        item.status = 'error';
        item.error = 'too large (max ' + formatBytes(maxBytes) + ')';
        toast((file.name || 'File') + ': ' + item.error, true);
        renderAttachmentQueue();
        continue;
      }
      try {
        var fd = new FormData();
        fd.append('file', file);
        var res = await fetch('/api/agent/files', {
          method: 'POST', credentials: 'same-origin', body: fd
        });
        var data = null;
        try { data = await res.json(); } catch (e) {}
        if (!res.ok || !data || data.ok === false) {
          throw new Error((data && data.error) || ('HTTP ' + res.status));
        }
        var meta = (data.files && data.files[0]) || {};
        item.id = meta.id;
        item.filename = meta.filename || item.filename;
        item.size = meta.size || item.size;
        item.kind = meta.kind || 'text';
        item.text_chars = meta.text_chars || 0;
        item.truncated = !!meta.truncated;
        item.status = 'ready';
      } catch (err) {
        item.status = 'error';
        item.error = (err && err.message) ? err.message : 'upload failed';
        toast((file.name || 'File') + ': ' + item.error, true);
      }
      renderAttachmentQueue();
    }
  }

  // ------------------------------------------------------------ project UI
  function openProjectModal() {
    fillRecipeSelect($('project-recipe'), 'general');
    $('project-name').value = '';
    $('project-desc').value = '';
    $('project-recipe-info').textContent = recipeByKey('general') ? recipeByKey('general').description : '';
    $('project-modal').hidden = false;
    $('project-name').focus();
  }
  function closeProjectModal() { $('project-modal').hidden = true; }
  function renderProjectSettings() {
    var project = state.projects.filter(function (p) { return p.id === state.projectId; })[0];
    if (!project) return;
    fillRecipeSelect($('project-settings-recipe'), project.recipe_key || 'general');
    $('project-settings-prompt').value = project.system_prompt || '';
    $('project-settings-examples').value = (project.example_questions || []).join('\n');
    var all = $('project-tools-all');
    all.checked = project.allowed_tools === null;
    var tools = state.toolNames.slice();
    (project.allowed_tools || []).forEach(function (n) { if (tools.indexOf(n) < 0) tools.push(n); });
    var toolBox = $('project-settings-tools');
    clear(toolBox);
    tools.forEach(function (name) {
      var label = document.createElement('label');
      label.className = 'ag-check';
      var cb = document.createElement('input');
      cb.type = 'checkbox'; cb.value = name;
      cb.checked = project.allowed_tools === null || (project.allowed_tools || []).indexOf(name) >= 0;
      cb.disabled = project.allowed_tools === null;
      label.appendChild(cb); label.appendChild(document.createTextNode(name));
      toolBox.appendChild(label);
    });
    var skillBox = $('project-settings-skills');
    clear(skillBox);
    state.skills.forEach(function (skill) {
      var label = document.createElement('label');
      label.className = 'ag-check';
      var cb = document.createElement('input');
      cb.type = 'checkbox'; cb.value = skill.name;
      cb.checked = (project.default_skills || []).indexOf(skill.name) >= 0;
      label.appendChild(cb); label.appendChild(document.createTextNode(skill.name));
      skillBox.appendChild(label);
    });
    $('project-settings-status').textContent = '';
  }
  function applyRecipeToSettings(key) {
    var recipe = recipeByKey(key);
    if (!recipe) return;
    $('project-settings-prompt').value = recipe.system_prompt || '';
    $('project-settings-examples').value = (recipe.example_questions || []).join('\n');
    var tools = state.toolNames.slice();
    (recipe.allowed_tools || []).forEach(function (n) { if (tools.indexOf(n) < 0) tools.push(n); });
    var box = $('project-settings-tools');
    clear(box);
    tools.forEach(function (name) {
      var label = document.createElement('label'); label.className = 'ag-check';
      var cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = name;
      cb.checked = recipe.allowed_tools === null || (recipe.allowed_tools || []).indexOf(name) >= 0;
      cb.disabled = recipe.allowed_tools === null;
      label.appendChild(cb); label.appendChild(document.createTextNode(name));
      box.appendChild(label);
    });
    $('project-tools-all').checked = recipe.allowed_tools === null;
    var skillBox = $('project-settings-skills');
    clear(skillBox);
    state.skills.forEach(function (skill) {
      var label = document.createElement('label'); label.className = 'ag-check';
      var cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = skill.name;
      cb.checked = (recipe.default_skills || []).indexOf(skill.name) >= 0;
      label.appendChild(cb); label.appendChild(document.createTextNode(skill.name));
      skillBox.appendChild(label);
    });
  }
  async function saveProjectSettings(ev) {
    ev.preventDefault();
    var project = state.projects.filter(function (p) { return p.id === state.projectId; })[0];
    if (!project) return;
    var all = $('project-tools-all').checked;
    var tools = [];
    Array.prototype.slice.call($('project-settings-tools').querySelectorAll('input')).forEach(function (cb) {
      if (cb.checked) tools.push(cb.value);
    });
    var skills = [];
    Array.prototype.slice.call($('project-settings-skills').querySelectorAll('input')).forEach(function (cb) {
      if (cb.checked) skills.push(cb.value);
    });
    var examples = $('project-settings-examples').value.split(/\r?\n/).map(function (x) { return x.trim(); }).filter(Boolean);
    try {
      await api('/api/agent/projects/' + encodeURIComponent(project.id), {
        method: 'PATCH',
        body: { recipe_key: $('project-settings-recipe').value, system_prompt: $('project-settings-prompt').value,
                allowed_tools: all ? null : tools, default_skills: skills, example_questions: examples }
      });
      await loadProjects(project.id);
      renderProjectSettings();
      $('project-settings-status').textContent = uiText('Project policy saved.', '已保存项目设置。');
    } catch (err) { $('project-settings-status').textContent = uiText('Save failed: ', '保存失败：') + err.message; }
  }

  // ------------------------------------------------------------- workflows
  async function loadWorkflows() {
    var data = await api('/api/agent/workflows');
    state.workflows = data.workflows || [];
    loadWorkflowRuns().catch(function () {});
    var select = $('workflow-select');
    clear(select);
    state.workflows.forEach(function (w) {
      var option = document.createElement('option');
      option.value = w.key; option.textContent = (w.title || w.key) + (w.title_zh ? ' · ' + w.title_zh : '');
      select.appendChild(option);
    });
    state.currentWorkflow = state.workflows[0] || null;
    if (state.currentWorkflow) select.value = state.currentWorkflow.key;
    renderWorkflowInputs();
  }
  function renderWorkflowInputs() {
    var workflow = state.currentWorkflow;
    var box = $('workflow-inputs');
    clear(box);
    $('workflow-status').textContent = '';
    $('workflow-steps').innerHTML = '';
    if (!workflow) return;
    $('workflow-desc').textContent = workflow.description || '';
    (workflow.inputs || []).forEach(function (spec) {
      var label = document.createElement('label');
      label.appendChild(document.createTextNode((spec.label || spec.key) + (spec.required ? ' *' : '')));
      var input = document.createElement(spec.type === 'textarea' ? 'textarea' : 'input');
      input.id = 'workflow-input-' + spec.key;
      input.dataset.key = spec.key;
      input.maxLength = spec.max_chars || 400000;
      input.placeholder = spec.type === 'textarea' ? 'Paste FASTA or text…' : '';
      label.appendChild(input);
      box.appendChild(label);
    });
  }
  function workflowInputs() {
    var out = {};
    Array.prototype.slice.call($('workflow-inputs').querySelectorAll('[data-key]')).forEach(function (node) {
      out[node.dataset.key] = node.value || '';
    });
    return out;
  }
  function renderWorkflowRun(run) {
    $('workflow-status').textContent = 'Run ' + (run.run_id || '') + ' · ' + (run.status || '') +
      (run.error ? ' · ' + run.error : '') +
      (run.saved_to_conversation ? ' · saved to conversation' : '');
    var box = $('workflow-steps');
    clear(box);
    (run.steps || []).forEach(function (step) {
      var card = el('div', 'ag-workflow-step ' + String(step.status || ''));
      card.appendChild(el('b', '', (step.index != null ? (step.index + 1) + '. ' : '') + (step.tool || step.type || step.id || 'step')));
      card.appendChild(el('div', 'ag-card-meta', step.status || ''));
      if (step.result_preview) card.appendChild(el('div', 'ag-card-note', String(step.result_preview).slice(0, 400)));
      if (step.answer) card.appendChild(el('div', 'ag-card-note', String(step.answer).slice(0, 800)));
      box.appendChild(card);
    });
    if (run.status === 'confirmation_required' && run.run_id) {
      var btn = el('button', 'ag-btn ag-btn-primary', 'Confirm mutating workflow step');
      btn.type = 'button';
      btn.onclick = function () { confirmWorkflowRun(run.run_id); };
      box.appendChild(btn);
    }
  }
  async function loadWorkflowRuns() {
    var projectId = state.projectId;
    if (!projectId) return;
    var data = await api('/api/agent/workflows/runs?project_id=' + encodeURIComponent(projectId) + '&limit=10');
    var box = $('workflow-runs');
    if (!box) return;
    clear(box);
    var runs = data.runs || [];
    if (!runs.length) {
      box.appendChild(el('div', 'ag-empty', 'No workflow runs in this project yet.'));
      return;
    }
    runs.forEach(function (run) {
      var row = el('div', 'ag-workflow-run');
      row.dataset.runId = run.run_id;
      var wf = state.workflows.filter(function (w) { return w.key === run.workflow_key; })[0];
      row.appendChild(el('span', 'grow', (wf ? wf.title : run.workflow_key) + ' · ' + run.run_id.slice(0, 12) + '…'));
      row.appendChild(el('span', 'status ' + String(run.status || ''), run.status || ''));
      row.appendChild(el('span', 'ag-muted', shortTime(run.updated_at)));
      row.onclick = async function () {
        try {
          var full = await api('/api/agent/workflows/runs/' + encodeURIComponent(run.run_id));
          state.workflowRunId = full.run_id;
          renderWorkflowRun(full);
        } catch (err) { toast(err.message, true); }
      };
      box.appendChild(row);
    });
  }
  async function runWorkflow() {
    if (!state.currentWorkflow) return;
    try {
      if (!state.projectId) await loadProjects();
      if (!state.conversationId) {
        var conv = await createConversation();
        await loadConversations();
        await selectConversation(conv.id);
      }
      $('workflow-status').textContent = uiText('Running…', '正在运行…');
      var run = await api('/api/agent/workflows/run', {
        method: 'POST',
        body: {
          workflow_key: state.currentWorkflow.key, project_id: state.projectId,
          conversation_id: state.conversationId, inputs: workflowInputs()
        }
      });
      state.workflowRunId = run.run_id;
      renderWorkflowRun(run);
      loadWorkflowRuns().catch(function () {});
      if (run.status === 'completed' && state.conversationId) {
        await selectConversation(state.conversationId);
      }
    } catch (err) { $('workflow-status').textContent = uiText('Workflow failed: ', '工作流执行失败：') + err.message; }
  }
  async function confirmWorkflowRun(runId) {
    try {
      $('workflow-status').textContent = uiText('Confirming…', '正在确认…');
      var run = await api('/api/agent/workflows/runs/' + encodeURIComponent(runId) + '/confirm', {
        method: 'POST', body: { confirm_mutating: true }
      });
      renderWorkflowRun(run);
      loadWorkflowRuns().catch(function () {});
      if (run.status === 'completed' && run.conversation_id) {
        await selectConversation(run.conversation_id);
      }
    } catch (err) { $('workflow-status').textContent = uiText('Confirmation failed: ', '确认失败：') + err.message; }
  }

  // -------------------------------------------------- import / export / OPFS
  function downloadBlob(blob, filename) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
  }
  async function exportConversation(format) {
    if (!state.conversationId) { toast(uiText('Select a conversation first.', '请先选择对话。'), true); return; }
    var res = await fetch('/api/agent/conversations/' + encodeURIComponent(state.conversationId) + '/export?format=' + encodeURIComponent(format), { credentials: 'same-origin' });
    if (!res.ok) { toast(uiText('Export failed (HTTP ', '导出失败 (HTTP ') + res.status + ')', true); return; }
    var blob = await res.blob();
    downloadBlob(blob, 'pvdb-agent-' + state.conversationId + (format === 'json' ? '.json' : '.md'));
  }
  async function importConversationData(data) {
    var imported = await api('/api/agent/conversations/import', {
      method: 'POST', body: { project_id: state.projectId, data: data }
    });
    await loadProjects(state.projectId);
    await selectConversation(imported.conversation.id);
    toast(uiText('Conversation imported.', '已导入对话。'));
  }
  async function importConversationFile(file) {
    try {
      var text = await file.text();
      await importConversationData(JSON.parse(text));
    } catch (err) { toast(uiText('Import failed: ', '导入失败：') + (err && err.message ? err.message : err), true); }
  }
  async function backupConversationToWorkspace() {
    if (!state.conversationId) { toast(uiText('Select a conversation first.', '请先选择对话。'), true); return; }
    try {
      var res = await fetch('/api/agent/conversations/' + encodeURIComponent(state.conversationId) + '/export?format=json', { credentials: 'same-origin' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      var text = await res.text();
      var wb = await ensureLocalWorkbench();
      await wb.init();
      await wb.writeFile('exports', 'agent-' + state.conversationId + '.json', text, 'application/json');
      toast(uiText('Backed up to browser workspace exports/.', '已备份至浏览器工作区的 exports/ 目录。'));
    } catch (err) { toast(uiText('Backup failed: ', '备份失败：') + (err && err.message ? err.message : err), true); }
  }
  async function restoreLatestWorkspaceBackup() {
    try {
      var wb = await ensureLocalWorkbench();
      await wb.init();
      var files = (await wb.listFiles('exports')).filter(function (f) { return /\.json$/i.test(f.name); });
      files.sort(function (a, b) { return String(b.updated || '').localeCompare(String(a.updated || '')); });
      if (!files.length) { toast(uiText('No browser workspace backup found.', '未找到浏览器工作区备份。'), true); return; }
      var text = await wb.readText('exports', files[0].name);
      await importConversationData(JSON.parse(text));
    } catch (err) { toast(uiText('Restore failed: ', '恢复失败：') + (err && err.message ? err.message : err), true); }
  }
  async function exportSkill(name) {
    if (!name) { toast(uiText('Select a skill first.', '请先选择技能。'), true); return; }
    var res = await fetch('/api/agent/skills/' + encodeURIComponent(name) + '/export', { credentials: 'same-origin' });
    if (!res.ok) { toast(uiText('Skill export failed (HTTP ', '技能导出失败 (HTTP ') + res.status + ')', true); return; }
    downloadBlob(await res.blob(), name + '.md');
  }
  async function importSkillFile(file) {
    try {
      var content = await file.text();
      var saved = await api('/api/agent/skills/import', { method: 'POST', body: { content: content } });
      await loadSkills();
      $('skill-status').textContent = uiText('Imported skill: ', '已导入技能：') + saved.skill.name;
    } catch (err) { $('skill-status').textContent = uiText('Import failed: ', '导入失败：') + err.message; }
  }

  // ---------------------------------------------------------------- chatting
  function setBusy(on) {
    state.busy = !!on;
    updateSendButton();
    $('btn-stop').hidden = !on;
    $('composer').disabled = false;
  }
  function setStatus(text) { $('agent-status').textContent = text || ''; }

  function ensureStreamBubble() {
    if (!state.streamBubble || !state.streamBubble.parentNode) {
      var welcome = document.getElementById('welcome-card');
      if (welcome && welcome.parentNode) welcome.parentNode.removeChild(welcome);
      state.streamBubble = el('div', 'ag-msg ag-msg-assistant');
      var md = el('div', 'ag-md');
      md.textContent = '';
      state.streamBubble.appendChild(md);
      $('messages').appendChild(state.streamBubble);
    }
    return state.streamBubble;
  }
  function appendDelta(delta) {
    if (!delta) return;
    state.streamText += delta;
    var bubble = ensureStreamBubble();
    var md = bubble.querySelector('.ag-md');
    if (!md || bubble._paint) return;
    bubble._paint = setTimeout(function () {
      bubble._paint = null;
      if (bubble !== state.streamBubble || !bubble.isConnected) return;
      var pane = $('messages');
      var follow = pane.scrollHeight-pane.scrollTop-pane.clientHeight < 80;
      var offsets = Array.from(md.querySelectorAll('pre,.ag-scroll'), function(n){return n.scrollLeft;});
      paintAnswer(md,state.streamText,true);
      md.querySelectorAll('pre,.ag-scroll').forEach(function(n,i){if (offsets[i]) n.scrollLeft=offsets[i];});
      if (follow) pane.scrollTop = pane.scrollHeight;
    },state.streamText.length > 16000 ? 180 : 50);
  }
  function removeEmptyStreamBubble() {
    if (state.streamBubble && state.streamText) paintAnswer(state.streamBubble.querySelector('.ag-md'),state.streamText,false);
    if (state.streamBubble && !state.streamText && state.streamBubble.parentNode) {
      state.streamBubble.parentNode.removeChild(state.streamBubble);
    }
    state.streamBubble = null;
    state.streamText = '';
  }
  function removeStreamBubble() {
    if (state.streamBubble && state.streamBubble.parentNode) {
      state.streamBubble.parentNode.removeChild(state.streamBubble);
    }
    state.streamBubble = null;
    state.streamText = '';
  }
  function renderPendingCalls(container, pendingCalls, text, sent) {
    var box = el('div', 'ag-pending');
    var names = pendingCalls.map(function (c) { return c && c.tool ? c.tool : '?'; }).join(', ');
    box.appendChild(el('div', '', uiText('Confirmation required before running: ', '运行前需要确认：') + names));
    var btn = el('button', 'ag-btn ag-btn-primary', uiText('Confirm & run', '确认并运行'));
    btn.type = 'button';
    btn.onclick = function () {
      btn.disabled = true;
      sent = sent || {};
      sendMessage(text, {
        confirmed: true, skipUser: true,
        attachments: sent.attachments || [], model: sent.model || state.model,
        provider_id: sent.provider_id || 'server'
      });
    };
    box.appendChild(btn);
    container.appendChild(box);
  }
  function finalizeDone(data, text, sent) {
    var pane=$('messages'), follow=pane.scrollHeight-pane.scrollTop-pane.clientHeight<80, top=pane.scrollTop;
    removeStreamBubble();
    sent = sent || {};
    if (data.stopped === 'confirmation_required' && Array.isArray(data.pending_calls) && data.pending_calls.length) {
      var wrap = el('div', 'ag-msg ag-msg-syscard');
      renderPendingCalls(wrap, data.pending_calls, text, sent);
      $('messages').appendChild(wrap);
      $('messages').scrollTop = $('messages').scrollHeight;
      return;
    }
    var content = data.answer || data.message || '';
    var meta = {
      steps: data.steps || [], evidence: data.evidence || [], presentation: data.presentation || [],
      stopped: data.stopped, context: data.context, skills_used: data.skills_used,
      model: data.model || sent.model || state.model,
      model_label: data.model_label || '',
      requested_model: data.requested_model || '',
      provider_kind: data.provider_kind || (sent.provider_id && sent.provider_id !== 'server' ? 'custom' : 'server'),
      provider_id: data.provider_id || sent.provider_id || 'server',
      provider_name: sent.provider_name || '',
      live_tools: state.liveTools.map(function (t) {
        return { step: t.step, tool: t.tool, status: t.status, body: t.body };
      })
    };
    var box = el('div', 'ag-msg ag-msg-assistant');
    renderAssistantBody(box, content, meta);
    $('messages').appendChild(box);
    state.liveTools = [];
    pane.scrollTop=follow?pane.scrollHeight:top;
    if (state.conversation && content) {
      state.conversation.messages = state.conversation.messages || [];
      var wasEmpty = state.conversation.messages.length === 0;
      state.conversation.messages.push({ role: 'user', content: text,
        meta: { attachments: sent.attachments || [] } });
      state.conversation.messages.push({ role: 'assistant', content: content, meta: meta });
      if (wasEmpty && (!state.conversation.title || state.conversation.title === 'New conversation')) {
        var clean = text.replace(/\s+/g, ' ').trim();
        state.conversation.title = clean.slice(0, 60) + (clean.length > 60 ? '…' : '');
      }
      updateHeader();
    }
    loadConversations(true).catch(function () {});
  }
  async function readNdjsonStream(res, onEvent) {
    if (!res.body || typeof res.body.getReader !== 'function') {
      var txt = await res.text();
      txt.split('\n').forEach(function (line) { if (line.trim()) { try { onEvent(JSON.parse(line)); } catch (e) {} } });
      return;
    }
    var reader = res.body.getReader();
    var dec = new TextDecoder();
    var buf = '';
    function pump() {
      return reader.read().then(function (r) {
        if (r.done) {
          try { buf += dec.decode(); } catch (e) {}
          if (buf.trim()) buf.split('\n').forEach(function (line) { if (line.trim()) { try { onEvent(JSON.parse(line)); } catch (e) {} } });
          return;
        }
        buf += dec.decode(r.value, { stream: true });
        var lines = buf.split('\n');
        buf = lines.pop();
        lines.forEach(function (line) { if (line.trim()) { try { onEvent(JSON.parse(line)); } catch (e) {} } });
        return pump();
      });
    }
    return pump();
  }
  async function sendMessage(text, opts) {
    opts = opts || {};
    text = String(text == null ? '' : text).trim();
    if (state.busy) return;
    var snapshotQueue = state.attachments.slice();
    var chosen;
    if (opts.attachments != null) {
      chosen = opts.attachments.map(function (a) { return typeof a === 'string' ? { id: a, filename: 'file' } : publicAttachment(a); });
    } else {
      if (state.attachments.some(function (a) { return a && a.status === 'uploading'; })) {
        toast(uiText('Wait for uploads to finish before sending.', '文件上传完成后即可发送。'), true);
        return;
      }
      chosen = readyAttachments().map(publicAttachment);
    }
    if (!text) {
      if (!chosen.length) return;
      text = 'Please analyze the attached file(s).';
    }
    var selProvider = opts.provider_id ? providerById(opts.provider_id) : currentProvider();
    if (!selProvider) selProvider = serverProvider();
    var model = opts.model || (state.providerSelection && state.providerSelection.model) || state.model || state.defaultModel;
    try {
      if (!state.projectId) await loadProjects();
      if (!state.conversationId) {
        var conv = await createConversation();
        await loadConversations();
        await selectConversation(conv.id);
      }
    } catch (err) { toast(err.message, true); return; }
    if (!opts.skipUser) {
      appendMessage('user', text, { attachments: chosen });
      state.lastQuestion = text;
      state.attachments = [];
      renderAttachmentQueue();
    }
    state.lastSent = {
      text: text, attachments: chosen, model: model,
      provider_id: selProvider.id, provider_name: selProvider.name
    };
    var attachmentIds = chosen.map(function (a) { return a.id; }).filter(Boolean);
    setBusy(true);
    setStatus(opts.confirmed ? uiText('Confirming and running tools…', '正在确认并运行工具…') : uiText('Thinking…', '正在思考…'));
    state.streamBubble = null;
    state.streamText = '';
    state.streamDone = false;
    state.liveTools = [];
    var abort = new AbortController();
    state.abort = abort;
    var doneData = null;
    try {
      var res = await fetch('/api/agent/chat/stream', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/x-ndjson' },
        signal: abort.signal,
        body: JSON.stringify(Object.assign({
          message: text,
          conversation_id: state.conversationId,
          context: 'agent-workspace',
          provider_id: selProvider.id,
          model: model,
          attachments: attachmentIds.length ? attachmentIds : undefined,
          skills: state.selectedSkills.length ? state.selectedSkills : undefined,
          confirm_mutating: !!opts.confirmed
        }, selProvider.custom ? { api_base: selProvider.base_url, api_key: selProvider.api_key } : {}))
      });
      if (!res.ok) {
        var d = null;
        try { d = await res.json(); } catch (e) {}
        throw new Error((d && d.error) || ('HTTP ' + res.status));
      }
      await readNdjsonStream(res, function (evt) {
        if (!evt || !evt.event) return;
        var data = evt.data || {};
        if (evt.event === 'text-delta') {
          appendDelta(data.delta || '');
          setStatus(uiText('Writing answer…', '正在生成回答…'));
        } else if (evt.event === 'compress-start') {
          setStatus(uiText('Compressing earlier context…', '正在压缩历史上下文…'));
        } else if (evt.event === 'compress-end') {
          setStatus(uiText('Context compressed', '已压缩上下文'));
        } else if (evt.event === 'tool-start') {
          setStatus(uiText('Running tool: ', '正在运行工具：') + (data.tool || '?'));
          onToolStart(data);
        } else if (evt.event === 'tool-end') {
          setStatus(uiText('Tool finished: ', '工具已完成：') + (data.tool || '?') + (data.is_error ? uiText(' (error)', '（出错）') : ''));
          onToolEnd(data);
        } else if (evt.event === 'done') {
          state.streamDone = true;
          doneData = data;
        } else if (evt.event === 'error') {
          throw new Error(data.error || 'agent error');
        }
      });
      if (!state.streamDone || !doneData) throw new Error('Stream ended before completion.');
      setStatus('');
      finalizeDone(doneData, text, {
        attachments: chosen, model: model,
        provider_id: selProvider.id, provider_name: selProvider.name
      });
    } catch (err) {
      if (!opts.skipUser && snapshotQueue.length) {
        state.attachments = snapshotQueue;
        renderAttachmentQueue();
      }
      if (err && err.name === 'AbortError') {
        setStatus(uiText('Stopped.', '已停止。'));
        removeEmptyStreamBubble();
        appendMessage('system', 'Stopped by user.');
      } else {
        setStatus('');
        removeEmptyStreamBubble();
        appendMessage('system', 'Error: ' + (err && err.message ? err.message : err));
        toast(err && err.message ? err.message : String(err), true);
      }
    } finally {
      state.abort = null;
      setBusy(false);
    }
  }

  // ---------------------------------------------------------------- events
  function bind() {
    $('btn-new-project').onclick = openProjectModal;
    $('project-modal-close').onclick = closeProjectModal;
    $('project-modal-cancel').onclick = closeProjectModal;
    $('project-recipe').onchange = function () {
      var recipe = recipeByKey(this.value);
      $('project-recipe-info').textContent = recipe ? (recipe.description || '') : '';
    };
    $('project-form').onsubmit = async function (ev) {
      ev.preventDefault();
      try {
        var data = await api('/api/agent/projects', { method: 'POST', body: {
          title: $('project-name').value.trim(), recipe: $('project-recipe').value,
          description: $('project-desc').value.trim() } });
        closeProjectModal();
        await loadProjects(data.project.id);
      } catch (err) { toast(err.message, true); }
    };
    $('btn-new-conv').onclick = async function () {
      try {
        if (!state.projectId) await loadProjects();
        var conv = await createConversation();
        await loadConversations();
        await selectConversation(conv.id);
        $('composer').focus();
      } catch (err) { toast(err.message, true); }
    };
    $('btn-rename-conv').onclick = function () {
      closeMoreMenu();
      if (state.conversation) renameConversation(state.conversation);
    };
    $('btn-delete-conv').onclick = function () {
      closeMoreMenu();
      if (state.conversation) deleteConversation(state.conversation);
    };
    $('btn-skills').onclick = function () { openInspector('skills', true); };
    $('btn-project-settings').onclick = function () { openInspector('project', true); };
    $('composer-project-chip').onclick = function () { openInspector('project', false); };
    $('composer-recipe-chip').onclick = function () { openInspector('project', false); };
    $('composer-skills-chip').onclick = function () { openInspector('skills', false); };
    $('ag-scrim').onclick = function () {
      closeMobileSidebar();
      if ($('inspector') && !$('inspector').hidden) closeInspector();
    };
    window.addEventListener('resize', function () { updateNavHeight(); updateScrim(); });
    if (window.ResizeObserver) {
      var nav = document.getElementById('pvdb-nav');
      if (nav) {
        try { new ResizeObserver(updateNavHeight).observe(nav); } catch (e) {}
      }
    }
    $('inspector-close').onclick = closeInspector;
    Array.prototype.slice.call(document.querySelectorAll('[data-inspector-tab]')).forEach(function (btn) {
      btn.onclick = function () { openInspector(btn.getAttribute('data-inspector-tab'), false); };
    });
    $('btn-more').onclick = function (ev) {
      if (ev) ev.stopPropagation();
      toggleMoreMenu();
    };
    document.addEventListener('click', function (ev) {
      var wrap = document.querySelector('.ag-more-wrap');
      var menu = $('more-menu');
      if (menu && !menu.hidden && wrap && !wrap.contains(ev.target)) closeMoreMenu();
      var mwrap = document.querySelector('.ag-model-wrap');
      var mmenu = $('model-menu');
      if (mmenu && !mmenu.hidden && mwrap && !mwrap.contains(ev.target)) closeModelMenu();
      var side = $('sidebar');
      var resize = $('sidebar-resize');
      if (window.innerWidth <= 900 && side && side.classList.contains('open') &&
          !side.contains(ev.target) && !(resize && resize.contains(ev.target)) &&
          !(ev.target && ev.target.closest && ev.target.closest('#btn-sidebar'))) {
        closeMobileSidebar();
      }
    });
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') {
        closeMoreMenu();
        closeModelMenu();
        closeApiModal();
        closeProjectModal();
        if ($('inspector') && !$('inspector').hidden) closeInspector();
        closeMobileSidebar();
      }
    });
    $('project-settings-recipe').onchange = function () { applyRecipeToSettings(this.value); };
    $('project-tools-all').onchange = function () {
      Array.prototype.slice.call($('project-settings-tools').querySelectorAll('input')).forEach(function (cb) {
        cb.disabled = $('project-tools-all').checked;
      });
    };
    $('project-settings-form').onsubmit = saveProjectSettings;
    $('btn-workflows').onclick = function () { openInspector('workflows', true); };
    $('workflow-select').onchange = function () {
      state.currentWorkflow = state.workflows.filter(function (w) { return w.key === this.value; }, this)[0] || null;
      renderWorkflowInputs();
    };
    $('workflow-run').onclick = runWorkflow;
    $('btn-export-json').onclick = function () { closeMoreMenu(); exportConversation('json'); };
    $('btn-import-json').onclick = function () { closeMoreMenu(); $('import-file').click(); };
    $('import-file').onchange = function () {
      if (this.files && this.files[0]) importConversationFile(this.files[0]);
      this.value = '';
    };
    $('btn-backup-opfs').onclick = function () { closeMoreMenu(); backupConversationToWorkspace(); };
    $('btn-restore-opfs').onclick = function () { closeMoreMenu(); restoreLatestWorkspaceBackup(); };
    $('skill-import').onclick = function () { $('skill-file').click(); };
    $('skill-file').onchange = function () {
      if (this.files && this.files[0]) importSkillFile(this.files[0]);
      this.value = '';
    };
    $('skill-export').onclick = function () {
      var selected = state.selectedSkills[0] || (state.skills[0] && state.skills[0].name);
      exportSkill(selected);
    };
    $('search').oninput = function () { state.search = this.value || ''; renderProjects(); renderConversations(); };
    $('theme-toggle').onclick = function () {
      var current = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', current);
      try { localStorage.setItem('pvdb_agent_theme', current); } catch (e) {}
      syncThemeButton();
    };
    $('btn-sidebar').onclick = function () {
      var open = $('sidebar').classList.toggle('open');
      $('btn-sidebar').setAttribute('aria-expanded', open ? 'true' : 'false');
      updateScrim();
    };
    $('skill-form').onsubmit = async function (ev) {
      ev.preventDefault();
      var name = $('skill-name').value.trim().toLowerCase();
      var content = $('skill-content').value.trim();
      if (!name || !content) { $('skill-status').textContent = uiText('Name and content are required.', '请填写名称和内容。'); return; }
      try {
        await api('/api/agent/skills', {
          method: 'POST',
          body: { name: name, description: $('skill-desc').value.trim(),
                  keywords: $('skill-keywords').value.trim(), content: content }
        });
        $('skill-name').value = ''; $('skill-desc').value = ''; $('skill-keywords').value = ''; $('skill-content').value = '';
        await loadSkills();
        $('skill-status').textContent = uiText('Saved custom skill: ', '已保存自定义技能：') + name;
      } catch (err) {
        $('skill-status').textContent = uiText('Save failed: ', '保存失败：') + err.message;
      }
    };
    $('model-picker-btn').onclick = function (ev) {
      if (ev) ev.stopPropagation();
      toggleModelMenu();
    };
    $('api-modal-close').onclick = closeApiModal;
    $('api-provider-clear').onclick = clearProviderForm;
    $('api-provider-form').onsubmit = saveProviderForm;
    $('api-modal').addEventListener('click', function (ev) {
      if (ev.target === $('api-modal')) closeApiModal();
    });
    $('btn-attach').onclick = function () { $('file-input').click(); };
    $('file-input').onchange = function () {
      if (this.files && this.files.length) uploadAgentFiles(this.files);
      this.value = '';
    };
    var composerBox = $('composer-box');
    if (composerBox) {
      ['dragenter', 'dragover'].forEach(function (name) {
        composerBox.addEventListener(name, function (ev) {
          ev.preventDefault();
          if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy';
          composerBox.classList.add('dragging');
        });
      });
      composerBox.addEventListener('dragleave', function (ev) {
        if (!composerBox.contains(ev.relatedTarget)) composerBox.classList.remove('dragging');
      });
      composerBox.addEventListener('drop', function (ev) {
        ev.preventDefault();
        composerBox.classList.remove('dragging');
        if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files.length) {
          uploadAgentFiles(ev.dataTransfer.files);
        }
      });
    }
    $('btn-send').onclick = function () {
      var text = $('composer').value.trim();
      if (state.busy) return;
      if (!text && state.attachments.some(function (a) { return a && a.status === 'uploading'; })) {
        toast(uiText('Wait for uploads to finish before sending.', '文件上传完成后即可发送。'), true);
        return;
      }
      if (!text && !readyAttachments().length) {
        if (!state.attachments.length) return;
        toast(uiText('Enter a message or attach a valid file.', '请输入消息或添加有效附件。'), true);
        return;
      }
      $('composer').value = '';
      sendMessage(text, {});
    };
    $('btn-stop').onclick = function () {
      if (state.abort) { try { state.abort.abort(); } catch (e) {} }
    };
    $('composer').addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
        ev.preventDefault();
        $('btn-send').click();
      }
    });
  }

  async function boot() {
    bind();
    initSidebarResize();
    initContext();
    document.addEventListener('pvdb:langchange', function () {
      syncThemeButton();
      document.querySelectorAll('.ag-code-copy').forEach(function(b){b.textContent=uiText('Copy code','复制代码');});
      updateNavHeight();
      updateHeaderText();
      if (state.meta) { renderAccount(); updateSkillsNote(); }
    });
    updateNavHeight();
    updateScrim();
    syncThemeButton();
    setTimeout(updateNavHeight, 300);
    try {
      await loadMeta();
      renderAttachmentQueue();
      await loadSkills();
      await loadProjects();
    } catch (err) {
      appendMessage('system', 'Workspace failed to load: ' + (err && err.message ? err.message : err));
      $('account-label').replaceChildren(uiLabel('span', '', 'Workspace unavailable', '工作区暂不可用'));
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
