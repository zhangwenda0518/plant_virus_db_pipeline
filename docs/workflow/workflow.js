/* ============================================================
 * MMPV Analysis Workflow — page logic
 * All requests are same-origin relative paths:
 *   /metabuli/classify, /metabuli/status/<id>, /metabuli/report/<id>,
 *   /metabuli/virus_contigs/<id>, /metabuli/krona/<id>, /metabuli/download/...
 *   /api/design/upload, /api/design/status/<id>, /api/design/results/<id>
 * No external dependencies, no absolute URLs.
 * ============================================================ */
(function () {
  'use strict';

  var LANG_KEY = 'pvdb_lang';

  function lang() {
    try { return localStorage.getItem(LANG_KEY) === 'zh' ? 'zh' : 'en'; }
    catch (e) { return 'en'; }
  }

  var MSG = {
    en: {
      submitting: 'Submitting…',
      submit_mb: 'Classify contigs',
      submit_pr: 'Design primers',
      st_submitting: 'Submitting to the server…',
      st_queued: 'Queued',
      st_queue_pos: 'Queued — position %s',
      st_running: 'Running on the server…',
      st_done: 'Complete',
      st_failed: 'Failed',
      st_timeout: 'Timed out',
      st_no_result: 'No result',
      job: 'Job',
      choose_fasta: 'Choose a FASTA file first.',
      bad_ext: 'File must end with .fasta, .fa, .fna or .faa.',
      paste_first: 'Paste a FASTA sequence first.',
      bad_range: 'Max product size must be larger than min product size.',
      network_error: 'Network error:',
      http_error: 'Server error:',
      bad_response: 'Unexpected response from the server.',
      non_json_error: 'The server returned an HTML error page instead of JSON — this service may not be deployed on this host.',
      design_unavailable: 'Primer design is not available on this deployment. Search /primers/ or run the design service locally.',
      no_job_id: 'The server did not return a job ID.',
      job_expired: 'Job not found — it may have expired (results are kept for about 2 hours).',
      poll_timeout: 'Stopped polling after 10 minutes. Check /metabuli/ for the job list.',
      total_contigs: 'Total contigs',
      virus_contigs: 'Virus contigs',
      no_summary: 'No taxonomic summary was returned for this input.',
      top_taxa: 'Top taxa',
      col_rank: 'Rank',
      col_taxon: 'Taxon',
      col_reads: 'Reads',
      col_percent: '%',
      col_contig: 'Contig',
      col_length: 'Length',
      col_species: 'Species',
      col_genus: 'Genus',
      col_score: 'Score',
      link_report: 'Full report (JSON)',
      link_contigs: 'Virus contigs (JSON)',
      link_krona: 'Krona view',
      link_module: 'Open /metabuli/',
      dl_fasta: 'Virus sequences (FASTA)',
      dl_vtsv: 'Virus classification (TSV)',
      dl_class: 'Classifications (TSV)',
      dl_report: 'Report (TSV)',
      showing_top: 'Showing the first %s of %s rows.',
      primer_results: 'Primer pairs',
      no_primers: 'No primer pairs were returned. Try another mode or a wider product-size range.',
      col_forward: 'Forward (5\u2032\u21923\u2032)',
      col_reverse: 'Reverse (5\u2032\u21923\u2032)',
      col_product: 'Product',
      col_tm: 'Tm F/R (\u00b0C)',
      col_gc: 'GC% F/R',
      col_method: 'Method',
      col_penalty: 'Penalty',
      col_probe: 'Probe',
      fmt_json: 'JSON',
      fmt_fasta: 'FASTA',
      fmt_tsv: 'TSV',
      fmt_html: 'HTML view',
      copy: 'Copy',
      copied: 'Copied',
      copy_failed: 'Copy failed — select the text manually.',
      primer_first: 'Results are shown for the first 20 pairs'
    },
    zh: {
      submitting: '提交中…',
      submit_mb: '分类 contigs',
      submit_pr: '设计引物',
      st_submitting: '正在提交到服务器…',
      st_queued: '排队中',
      st_queue_pos: '排队中 — 第 %s 位',
      st_running: '服务器运行中…',
      st_done: '完成',
      st_failed: '失败',
      st_timeout: '超时',
      st_no_result: '无结果',
      job: '任务',
      choose_fasta: '请先选择 FASTA 文件。',
      bad_ext: '文件扩展名须为 .fasta、.fa、.fna 或 .faa。',
      paste_first: '请先粘贴 FASTA 序列。',
      bad_range: '最大产物长度必须大于最小产物长度。',
      network_error: '网络错误：',
      http_error: '服务器错误：',
      bad_response: '服务器返回了无法解析的响应。',
      non_json_error: '服务器返回了 HTML 错误页而非 JSON——该服务可能未在此主机部署。',
      design_unavailable: '当前部署未提供引物设计服务。请检索 /primers/，或在本地运行设计服务。',
      no_job_id: '服务器未返回任务 ID。',
      job_expired: '未找到任务——可能已过期（结果保留约 2 小时）。',
      poll_timeout: '轮询已停止（10 分钟）。可在 /metabuli/ 查看任务列表。',
      total_contigs: 'contig 总数',
      virus_contigs: '病毒 contigs',
      no_summary: '该输入未返回分类汇总。',
      top_taxa: '主要分类单元',
      col_rank: '层级',
      col_taxon: '分类单元',
      col_reads: 'Reads',
      col_percent: '%',
      col_contig: 'Contig',
      col_length: '长度',
      col_species: '种',
      col_genus: '属',
      col_score: '得分',
      link_report: '完整报告（JSON）',
      link_contigs: '病毒 contigs（JSON）',
      link_krona: 'Krona 视图',
      link_module: '打开 /metabuli/',
      dl_fasta: '病毒序列（FASTA）',
      dl_vtsv: '病毒分类（TSV）',
      dl_class: '分类明细（TSV）',
      dl_report: '报告（TSV）',
      showing_top: '显示前 %s 行，共 %s 行。',
      primer_results: '引物对',
      no_primers: '未返回引物对。请尝试其他模式或更宽的产物长度范围。',
      col_forward: '正向（5\u2032\u21923\u2032）',
      col_reverse: '反向（5\u2032\u21923\u2032）',
      col_product: '产物',
      col_tm: 'Tm 正/反（\u00b0C）',
      col_gc: 'GC% 正/反',
      col_method: '方法',
      col_penalty: '评分',
      col_probe: '探针',
      fmt_json: 'JSON',
      fmt_fasta: 'FASTA',
      fmt_tsv: 'TSV',
      fmt_html: 'HTML 视图',
      copy: '复制',
      copied: '已复制',
      copy_failed: '复制失败——请手动选择文本。',
      primer_first: '结果仅显示前 20 对引物'
    }
  };

  function T(key) {
    var table = MSG[lang()] || MSG.en;
    if (Object.prototype.hasOwnProperty.call(table, key)) return table[key];
    return Object.prototype.hasOwnProperty.call(MSG.en, key) ? MSG.en[key] : key;
  }

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function num(value) {
    var n = Number(value);
    if (!isFinite(n)) return value == null ? '' : String(value);
    return String(Math.round(n * 10) / 10);
  }

  async function readJson(resp) {
    var ct = (resp.headers.get('content-type') || '').toLowerCase();
    var text = '';
    try { text = await resp.text(); }
    catch (e) { return { error: T('bad_response') }; }
    if (ct.indexOf('text/html') !== -1) {
      return { error: T('non_json_error'), nonJson: true };
    }
    if (!text) return {};
    try { return JSON.parse(text); }
    catch (e) { return { error: T('bad_response') + ' ' + text.slice(0, 160) }; }
  }

  function markDesignUnavailable() {
    var note = $('pr-unavailable');
    if (note) note.hidden = false;
  }

  // Probe whether /api/design/* exists on this deployment. A missing route
  // returns an HTML 404 from Flask; a working route answers JSON.
  async function probeDesignService() {
    try {
      var resp = await fetch('/api/design/status/__workflow_probe__', {
        headers: { 'Accept': 'application/json' }
      });
      var ct = (resp.headers.get('content-type') || '').toLowerCase();
      if (ct.indexOf('application/json') === -1 || resp.status === 503) {
        markDesignUnavailable();
      }
    } catch (e) {
      /* network error: leave the notice hidden */
    }
  }

  // ---------- tabs ----------
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"]'));
  var panels = tabs.map(function (tab) {
    return document.getElementById(tab.getAttribute('aria-controls'));
  });

  function selectTab(index, focus) {
    tabs.forEach(function (tab, i) {
      var on = i === index;
      tab.setAttribute('aria-selected', on ? 'true' : 'false');
      tab.tabIndex = on ? 0 : -1;
      if (panels[i]) panels[i].hidden = !on;
    });
    if (focus && tabs[index]) tabs[index].focus();
  }

  tabs.forEach(function (tab, i) {
    tab.addEventListener('click', function () { selectTab(i); });
    tab.addEventListener('keydown', function (ev) {
      var next = null;
      if (ev.key === 'ArrowRight') next = (i + 1) % tabs.length;
      else if (ev.key === 'ArrowLeft') next = (i - 1 + tabs.length) % tabs.length;
      else if (ev.key === 'Home') next = 0;
      else if (ev.key === 'End') next = tabs.length - 1;
      if (next !== null) {
        ev.preventDefault();
        selectTab(next, true);
      }
    });
  });

  // ---------- input mode switches ----------
  function bindMode(name, fileBox, pasteBox) {
    var radios = document.querySelectorAll('input[name="' + name + '"]');
    function sync() {
      var value = 'file';
      Array.prototype.forEach.call(radios, function (radio) {
        if (radio.checked) value = radio.value;
      });
      if (fileBox) fileBox.hidden = value !== 'file';
      if (pasteBox) pasteBox.hidden = value !== 'paste';
    }
    Array.prototype.forEach.call(radios, function (radio) {
      radio.addEventListener('change', sync);
    });
    sync();
  }

  bindMode('mb-mode', $('mb-file-box'), $('mb-paste-box'));
  bindMode('pr-mode', $('pr-file-box'), $('pr-paste-box'));

  function normalizeFasta(text, header) {
    var t = String(text || '').replace(/\r\n?/g, '\n').trim();
    if (!t) return '';
    if (t.charAt(0) !== '>') t = '>' + header + '\n' + t;
    return t + '\n';
  }

  function checkedValue(name) {
    var el = document.querySelector('input[name="' + name + '"]:checked');
    return el ? el.value : 'file';
  }

  // ---------- status rendering ----------
  var last = { mb: null, pr: null };

  function statusKey(status) {
    switch (status) {
      case 'queued':
      case 'submitted': return 'st_queued';
      case 'running':
      case 'pending': return 'st_running';
      case 'done':
      case 'completed': return 'st_done';
      case 'failed': return 'st_failed';
      case 'timeout': return 'st_timeout';
      case 'no_result': return 'st_no_result';
      default: return 'st_running';
    }
  }

  function showProgress(kind, pct, key, arg, jobId, indet, note) {
    last[kind] = {
      type: 'progress', pct: pct, key: key, arg: arg,
      job: jobId, indet: !!indet, note: note || ''
    };
    var host = $(kind + '-status');
    if (!host) return;
    var msg = T(key);
    if (arg != null) msg = msg.replace('%s', arg);
    var width = Math.max(3, Math.min(100, Number(pct) || 0));
    host.innerHTML = '<div class="job">'
      + '<div class="bar"><div class="bar-fill' + (indet ? ' indet' : '')
      + '" style="width:' + width + '%"></div></div>'
      + '<div class="job-line"><span>' + esc(msg) + '</span>'
      + (jobId ? '<code>' + esc(jobId) + '</code>' : '')
      + (note ? '<span class="mono">' + esc(note) + '</span>' : '')
      + '</div></div>';
  }

  function showEnd(kind, status, message, jobId) {
    last[kind] = { type: 'end', status: status, message: message || '', job: jobId || '' };
    var host = $(kind + '-status');
    if (!host) return;
    var cls = (status === 'done' || status === 'completed') ? 'ok'
      : (status === 'no_result' ? 'warn' : 'err');
    host.innerHTML = '<div class="job"><div class="job-line">'
      + '<span class="pill ' + cls + '">' + esc(T(statusKey(status))) + '</span>'
      + (jobId ? '<span>' + esc(T('job')) + ' <code>' + esc(jobId) + '</code></span>' : '')
      + (message ? '<span>' + esc(message) + '</span>' : '')
      + '</div></div>';
  }

  function restoreStatus(kind) {
    var s = last[kind];
    if (!s) return;
    if (s.type === 'progress') {
      showProgress(kind, s.pct, s.key, s.arg, s.job, s.indet, s.note);
    } else {
      showEnd(kind, s.status, s.message, s.job);
    }
  }

  function setBusy(btnId, labelId, busy, busyKey, idleKey) {
    var btn = $(btnId);
    var label = $(labelId);
    if (btn) btn.disabled = !!busy;
    if (label) label.textContent = busy ? T(busyKey) : T(idleKey);
  }

  // ---------- Metabuli: known-virus contig classification ----------
  var mbState = { seq: 0, job: null, data: null };

  async function submitMetabuli() {
    var mode = checkedValue('mb-mode');
    var token = ++mbState.seq;
    mbState.data = null;
    $('mb-results').innerHTML = '';

    var options;
    if (mode === 'file') {
      var file = $('mb-file').files[0];
      if (!file) { showEnd('mb', 'failed', T('choose_fasta')); return; }
      if (!/\.(fasta|fa|fna|faa)$/i.test(file.name)) {
        showEnd('mb', 'failed', T('bad_ext'));
        return;
      }
      var fd = new FormData();
      fd.append('file', file);
      options = { method: 'POST', body: fd };
    } else {
      var raw = $('mb-paste').value.trim();
      if (!raw) { showEnd('mb', 'failed', T('paste_first')); return; }
      options = {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sequence: normalizeFasta(raw, 'query_1') })
      };
    }

    setBusy('mb-submit', 'mb-submit-label', true, 'submitting', 'submit_mb');
    showProgress('mb', 6, 'st_submitting', null, null, true);

    try {
      var resp = await fetch('/metabuli/classify', options);
      var data = await readJson(resp);
      if (token !== mbState.seq) return;
      if (!resp.ok || data.error) {
        showEnd('mb', 'failed', data.error || (T('http_error') + ' ' + resp.status));
        return;
      }
      if (!data.job_id) { showEnd('mb', 'failed', T('no_job_id')); return; }
      mbState.job = data.job_id;
      showProgress('mb', 8, 'st_queued', null, data.job_id, true);
      pollMetabuli(data.job_id, token);
    } catch (e) {
      if (token === mbState.seq) {
        showEnd('mb', 'failed', T('network_error') + ' ' + (e && e.message ? e.message : e));
      }
    } finally {
      if (token === mbState.seq) {
        setBusy('mb-submit', 'mb-submit-label', false, 'submitting', 'submit_mb');
      }
    }
  }

  async function pollMetabuli(jobId, token) {
    for (var i = 0; i < 200; i++) {
      if (token !== mbState.seq) return;
      var data;
      try {
        var resp = await fetch('/metabuli/status/' + encodeURIComponent(jobId));
        data = await readJson(resp);
        if (resp.status === 404) {
          showEnd('mb', 'failed', T('job_expired'), jobId);
          return;
        }
      } catch (e) {
        if (token !== mbState.seq) return;
        await sleep(4000);
        continue;
      }
      if (token !== mbState.seq) return;

      if (data.status === 'done') {
        mbState.data = data;
        showEnd('mb', 'done', null, jobId);
        renderMetabuli(data, jobId);
        return;
      }
      if (data.status === 'failed' || data.status === 'timeout' || data.status === 'no_result') {
        showEnd('mb', data.status, data.error || null, jobId);
        return;
      }
      if (data.status === 'queued' && data.queue_pos) {
        showProgress('mb', 8, 'st_queue_pos', data.queue_pos, jobId, true);
      } else if (data.status === 'running') {
        showProgress('mb', 45, 'st_running', null, jobId, true);
      } else {
        showProgress('mb', 8, 'st_queued', null, jobId, true);
      }
      await sleep(3000);
    }
    showEnd('mb', 'timeout', T('poll_timeout'), jobId);
  }

  function renderMetabuli(data, jobId) {
    var id = data.id || jobId || '';
    var html = '';

    var vs = data.virus_summary;
    if (vs && typeof vs.virus_contigs === 'number') {
      html += '<div class="links" style="margin-top:0">'
        + '<span class="pill info">' + esc(T('total_contigs')) + ': ' + esc(vs.total_contigs) + '</span>'
        + '<span class="pill ok">' + esc(T('virus_contigs')) + ': ' + esc(vs.virus_contigs) + '</span>'
        + '</div>';
    }

    var rows = Array.isArray(data.summary) ? data.summary : [];
    if (rows.length) {
      html += '<h4>' + esc(T('top_taxa')) + '</h4>'
        + '<div class="tblwrap"><table class="mini"><thead><tr>'
        + '<th>' + esc(T('col_rank')) + '</th>'
        + '<th>' + esc(T('col_taxon')) + '</th>'
        + '<th>' + esc(T('col_reads')) + '</th>'
        + '<th>' + esc(T('col_percent')) + '</th>'
        + '</tr></thead><tbody>';
      rows.forEach(function (r) {
        var name = String(r.name || '').replace(/^\s+/, '');
        html += '<tr>'
          + '<td class="mono">' + esc(r.rank) + '</td>'
          + '<td>' + esc(name) + '</td>'
          + '<td>' + esc(r.count) + '</td>'
          + '<td>' + esc(r.proportion) + '</td>'
          + '</tr>';
      });
      html += '</tbody></table></div>';
    } else {
      html += '<div class="statline">' + esc(T('no_summary')) + '</div>';
    }

    var contigs = Array.isArray(data.virus_contigs) ? data.virus_contigs : [];
    if (contigs.length) {
      html += '<h4>' + esc(T('virus_contigs')) + '</h4>'
        + '<div class="tblwrap"><table class="mini"><thead><tr>'
        + '<th>' + esc(T('col_contig')) + '</th>'
        + '<th>' + esc(T('col_length')) + '</th>'
        + '<th>' + esc(T('col_species')) + '</th>'
        + '<th>' + esc(T('col_genus')) + '</th>'
        + '<th>' + esc(T('col_score')) + '</th>'
        + '</tr></thead><tbody>';
      contigs.slice(0, 10).forEach(function (r) {
        var name = String(r.contig || '');
        var short = name.length > 30 ? name.slice(0, 27) + '\u2026' : name;
        html += '<tr>'
          + '<td class="mono" title="' + esc(name) + '">' + esc(short) + '</td>'
          + '<td>' + esc(r.length) + '</td>'
          + '<td><i>' + esc(r.species) + '</i></td>'
          + '<td>' + esc(r.genus) + '</td>'
          + '<td>' + esc(r.score) + '</td>'
          + '</tr>';
      });
      html += '</tbody></table></div>';
      if (contigs.length > 10) {
        html += '<div class="hint">'
          + esc(T('showing_top').replace('%s', 10).replace('%s', contigs.length))
          + '</div>';
      }
    }

    var links = [
      ['/metabuli/report/' + encodeURIComponent(id), T('link_report'), false],
      ['/metabuli/virus_contigs/' + encodeURIComponent(id), T('link_contigs'), false],
      ['/metabuli/krona/' + encodeURIComponent(id), T('link_krona'), false],
      ['/metabuli/', T('link_module'), false]
    ];
    var files = data.files || {};
    if (files.virus_fasta) links.push(['/metabuli/download/' + encodeURIComponent(id) + '/virus_fasta', T('dl_fasta'), true]);
    if (files.virus_tsv) links.push(['/metabuli/download/' + encodeURIComponent(id) + '/virus_tsv', T('dl_vtsv'), true]);
    if (files.classifications) links.push(['/metabuli/download/' + encodeURIComponent(id) + '/classifications', T('dl_class'), true]);
    if (files.report) links.push(['/metabuli/download/' + encodeURIComponent(id) + '/report', T('dl_report'), true]);

    html += '<div class="links">' + links.map(function (item) {
      return '<a class="chip-link' + (item[2] ? ' dl' : '') + '" href="' + item[0] + '">'
        + esc(item[1]) + '</a>';
    }).join('') + '</div>';

    $('mb-results').innerHTML = html;
  }

  // ---------- Primer design ----------
  var prState = { seq: 0, job: null, data: null };

  async function submitPrimer() {
    var mode = checkedValue('pr-mode');
    var token = ++prState.seq;
    prState.data = null;
    $('pr-results').innerHTML = '';

    var min = parseInt($('pr-min').value, 10);
    var max = parseInt($('pr-max').value, 10);
    if (isFinite(min) && isFinite(max) && max <= min) {
      showEnd('pr', 'failed', T('bad_range'));
      return;
    }

    var fd = new FormData();
    if (mode === 'file') {
      var file = $('pr-file').files[0];
      if (!file) { showEnd('pr', 'failed', T('choose_fasta')); return; }
      fd.append('fasta', file, file.name);
    } else {
      var raw = $('pr-paste').value.trim();
      if (!raw) { showEnd('pr', 'failed', T('paste_first')); return; }
      fd.append('fasta', new Blob([normalizeFasta(raw, 'seq1')], { type: 'text/plain' }), 'pasted.fasta');
    }
    fd.append('species_name', $('pr-species').value.trim());
    fd.append('mode', $('pr-mode').value);
    fd.append('num_pairs', String(Math.min(50, Math.max(1, parseInt($('pr-pairs').value, 10) || 5))));
    fd.append('prod_min', String(Math.max(50, parseInt($('pr-min').value, 10) || 250)));
    fd.append('prod_max', String(Math.max(60, parseInt($('pr-max').value, 10) || 1000)));

    setBusy('pr-submit', 'pr-submit-label', true, 'submitting', 'submit_pr');
    showProgress('pr', 6, 'st_submitting', null, null, true);

    try {
      var resp = await fetch('/api/design/upload', { method: 'POST', body: fd });
      var data = await readJson(resp);
      if (token !== prState.seq) return;
      if (!resp.ok || data.error) {
        if (data.nonJson || resp.status === 404) {
          markDesignUnavailable();
          showEnd('pr', 'failed', T('design_unavailable'));
        } else {
          showEnd('pr', 'failed', data.error || (T('http_error') + ' ' + resp.status));
        }
        return;
      }
      if (!data.job_id) { showEnd('pr', 'failed', T('no_job_id')); return; }
      prState.job = data.job_id;
      showProgress('pr', 10, 'st_queued', null, data.job_id, true);
      pollPrimer(data.job_id, token);
    } catch (e) {
      if (token === prState.seq) {
        showEnd('pr', 'failed', T('network_error') + ' ' + (e && e.message ? e.message : e));
      }
    } finally {
      if (token === prState.seq) {
        setBusy('pr-submit', 'pr-submit-label', false, 'submitting', 'submit_pr');
      }
    }
  }

  async function pollPrimer(jobId, token) {
    for (var i = 0; i < 200; i++) {
      if (token !== prState.seq) return;
      var data;
      try {
        var resp = await fetch('/api/design/status/' + encodeURIComponent(jobId));
        data = await readJson(resp);
        if (resp.status === 404) {
          if (data.nonJson) {
            markDesignUnavailable();
            showEnd('pr', 'failed', T('design_unavailable'));
          } else {
            showEnd('pr', 'failed', T('job_expired'), jobId);
          }
          return;
        }
      } catch (e) {
        if (token !== prState.seq) return;
        await sleep(4000);
        continue;
      }
      if (token !== prState.seq) return;

      if (data.status === 'completed') {
        var results;
        try {
          var rr = await fetch('/api/design/results/' + encodeURIComponent(jobId) + '?format=json');
          results = await readJson(rr);
          if (!rr.ok || results.error) {
            showEnd('pr', 'failed', results.error || (T('http_error') + ' ' + rr.status), jobId);
            return;
          }
        } catch (e) {
          showEnd('pr', 'failed', T('network_error') + ' ' + (e && e.message ? e.message : e), jobId);
          return;
        }
        if (token !== prState.seq) return;
        prState.data = Array.isArray(results) ? results : [];
        showEnd('pr', 'completed', null, jobId);
        renderPrimer(prState.data, jobId);
        return;
      }
      if (data.status === 'failed') {
        showEnd('pr', 'failed', data.error || data.progress_msg || null, jobId);
        return;
      }
      var pct = Number(data.progress_pct);
      if (!isFinite(pct) || pct < 5) pct = 8;
      showProgress('pr', pct, 'st_running', null, jobId, pct < 95, data.progress_msg || '');
      await sleep(3000);
    }
    showEnd('pr', 'timeout', T('poll_timeout'), jobId);
  }

  function renderPrimer(results, jobId) {
    if (!Array.isArray(results) || !results.length) {
      $('pr-results').innerHTML = '<div class="statline">' + esc(T('no_primers')) + '</div>';
      return;
    }
    var html = '<h4>' + esc(T('primer_results')) + ' \u2014 ' + results.length + '</h4>'
      + '<div class="tblwrap"><table class="mini"><thead><tr>'
      + '<th>#</th>'
      + '<th>' + esc(T('col_forward')) + '</th>'
      + '<th>' + esc(T('col_reverse')) + '</th>'
      + '<th>' + esc(T('col_product')) + '</th>'
      + '<th>' + esc(T('col_tm')) + '</th>'
      + '<th>' + esc(T('col_gc')) + '</th>'
      + '<th>' + esc(T('col_method')) + '</th>'
      + '<th>' + esc(T('col_penalty')) + '</th>'
      + '</tr></thead><tbody>';

    results.slice(0, 20).forEach(function (r, i) {
      html += '<tr>'
        + '<td>' + (i + 1) + '</td>'
        + '<td class="mono">' + esc(r.Fwd_Seq) + '</td>'
        + '<td class="mono">' + esc(r.Rev_Seq) + '</td>'
        + '<td>' + esc(r.Product) + ' bp</td>'
        + '<td>' + esc(num(r.Fwd_Tm)) + ' / ' + esc(num(r.Rev_Tm)) + '</td>'
        + '<td>' + esc(num(r.GC_Fwd)) + ' / ' + esc(num(r.GC_Rev)) + '</td>'
        + '<td class="mono">' + esc(r.Method) + '</td>'
        + '<td>' + esc(num(r.Penalty)) + '</td>'
        + '</tr>';
      if (r.Probe_Seq) {
        html += '<tr><td></td><td colspan="7"><b>' + esc(T('col_probe')) + ':</b> '
          + '<span class="mono">' + esc(r.Probe_Seq) + '</span></td></tr>';
      }
    });
    html += '</tbody></table></div>';
    if (results.length > 20) {
      html += '<div class="hint">' + esc(T('primer_first')) + ' (' + results.length + ')</div>';
    }

    var base = '/api/design/results/' + encodeURIComponent(jobId);
    html += '<div class="links">'
      + '<a class="chip-link" href="' + base + '?format=json">' + esc(T('fmt_json')) + '</a>'
      + '<a class="chip-link" href="' + base + '?format=fasta">' + esc(T('fmt_fasta')) + '</a>'
      + '<a class="chip-link" href="' + base + '?format=tsv">' + esc(T('fmt_tsv')) + '</a>'
      + '<a class="chip-link" href="/primers/design?job_id=' + encodeURIComponent(jobId) + '">'
      + esc(T('fmt_html')) + '</a>'
      + '</div>';

    $('pr-results').innerHTML = html;
  }

  // ---------- copy command template ----------
  function initCopy() {
    var btn = $('cmd-copy');
    if (!btn) return;
    btn.addEventListener('click', function () {
      var pre = $('cmd-template');
      var text = pre ? (pre.innerText || pre.textContent || '') : '';
      function done(ok) {
        btn.textContent = ok ? T('copied') : T('copy_failed');
        setTimeout(function () { btn.textContent = T('copy'); }, 1800);
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () { done(true); }, function () { fallback(); });
      } else {
        fallback();
      }
      function fallback() {
        try {
          var ta = document.createElement('textarea');
          ta.value = text;
          ta.style.position = 'fixed';
          ta.style.opacity = '0';
          document.body.appendChild(ta);
          ta.select();
          var ok = document.execCommand('copy');
          document.body.removeChild(ta);
          done(!!ok);
        } catch (e) {
          done(false);
        }
      }
    });
  }

  // ---------- language re-render ----------
  window.PVDB_onLangChange = function () {
    restoreStatus('mb');
    restoreStatus('pr');
    if (mbState.data) renderMetabuli(mbState.data, mbState.job);
    if (prState.data) renderPrimer(prState.data, prState.job);
  };

  // ---------- wire up ----------
  var mbBtn = $('mb-submit');
  if (mbBtn) mbBtn.addEventListener('click', submitMetabuli);
  var prBtn = $('pr-submit');
  if (prBtn) prBtn.addEventListener('click', submitPrimer);

  initCopy();
  probeDesignService();
})();
