/* Agent search panel — in-place deep answer for the hub global search.
 * Talks to /knowledge/query/stream (SSE) and renders trace, answer, tool cards,
 * literature cards and references. Exposed as window.PVDB_AGENT.ask(query, el, opts).
 */
(function () {
  'use strict';
  var CURRENT = null;
  var ACTIVE = null;

  function esc(t) {
    return String(t == null ? '' : t).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function isZh(q) { return /[\u4e00-\u9fff]/.test(String(q || '')); }
  function T(zh, en, cn) { return zh ? cn : en; }
  function fmtMs(ms) {
    if (ms == null) return '';
    if (ms < 1000) return Math.round(ms) + ' ms';
    return (ms / 1000).toFixed(ms < 10000 ? 1 : 0) + ' s';
  }
  function fmtNum(v) {
    if (v == null || v === '') return '';
    if (isNaN(v)) return String(v);
    return Number(v).toLocaleString();
  }

  /* ---------- markdown ---------- */
  function inlineMd(s) {
    s = esc(s);
    s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
    s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener">$1</a>');
    s = s.replace(/\[(\d+)\]/g, '<span class="ags-cit" data-ref="$1">[$1]</span>');
    return s;
  }
  function splitRow(line) {
    return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|')
      .map(function (x) { return x.trim(); });
  }
  function isBlockStart(line) {
    return /^\s*$/.test(line) || /^#{1,6}\s+/.test(line) || /^\s*[-*]\s+/.test(line) ||
      /^\s*\d+\.\s+/.test(line) || /^>\s?/.test(line) || /^```/.test(line) ||
      /^---+$/.test(line.trim()) || /^\s*\|.*\|\s*$/.test(line);
  }
  function mdRender(text) {
    var lines = String(text || '').replace(/\r\n/g, '\n').split('\n'), out = [], i = 0;
    while (i < lines.length) {
      var line = lines[i];
      if (/^\s*$/.test(line)) { i++; continue; }
      var m;
      if ((m = line.match(/^(#{1,6})\s+(.*)$/))) {
        var lv = Math.min(4, m[1].length);
        out.push('<h' + lv + '>' + inlineMd(m[2]) + '</h' + lv + '>');
        i++; continue;
      }
      if (/^```/.test(line)) {
        var mf = line.match(/^```(\w*)/);
        var clang = (mf ? mf[1] : '').toLowerCase();
        var code = []; i++;
        while (i < lines.length && !/^```/.test(lines[i])) { code.push(lines[i]); i++; }
        i++;
        if (clang === 'mermaid') {
          var mj = esc(code.join('\n'));
          out.push('<div class="ags-mermaid" data-raw="' + mj + '">' + mj + '</div>');
        } else {
          out.push('<pre><code>' + esc(code.join('\n')) + '</code></pre>');
        }
        continue;
      }
      if (/^---+$/.test(line.trim())) { out.push('<hr>'); i++; continue; }
      if (/^>\s?/.test(line)) {
        var q = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) {
          q.push(lines[i].replace(/^>\s?/, '')); i++;
        }
        out.push('<blockquote>' + inlineMd(q.join(' ')) + '</blockquote>'); continue;
      }
      if (/^\s*[-*]\s+/.test(line)) {
        out.push('<ul>');
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
          out.push('<li>' + inlineMd(lines[i].replace(/^\s*[-*]\s+/, '')) + '</li>'); i++;
        }
        out.push('</ul>'); continue;
      }
      if (/^\s*\d+\.\s+/.test(line)) {
        out.push('<ol>');
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          out.push('<li>' + inlineMd(lines[i].replace(/^\s*\d+\.\s+/, '')) + '</li>'); i++;
        }
        out.push('</ol>'); continue;
      }
      if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length &&
          /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
        var head = splitRow(line); i += 2;
        out.push('<table><thead><tr>' + head.map(function (c) {
          return '<th>' + inlineMd(c) + '</th>';
        }).join('') + '</tr></thead><tbody>');
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
          var cells = splitRow(lines[i]);
          out.push('<tr>' + cells.map(function (c) {
            return '<td>' + inlineMd(c) + '</td>';
          }).join('') + '</tr>');
          i++;
        }
        out.push('</tbody></table>'); continue;
      }
      var para = [line]; i++;
      while (i < lines.length && !isBlockStart(lines[i])) { para.push(lines[i]); i++; }
      out.push('<p>' + para.map(inlineMd).join('<br>') + '</p>');
    }
    return out.join('');
  }

  /* ---------- source labels ---------- */
  function srcClass(s) {
    if (s === 'ICTV') return 'ags-src-ictv';
    if (s === 'DPV') return 'ags-src-dpv';
    if (s === 'Papers' || s === 'Literature') return s === 'Papers' ? 'ags-src-papers' : 'ags-src-lit';
    if (s === 'Virus Profile') return 'ags-src-virus';
    if (s === 'Primers') return 'ags-src-primer';
    if (s === 'Structure') return 'ags-src-struct';
    return 'ags-src-vdb';
  }
  function paperFoot(p) {
    var h = '';
    if (p.year) h += '<span class="ags-tag">' + esc(p.year) + '</span>';
    if (p.journal) h += '<span>' + esc(p.journal) + '</span>';
    if (p.virus) h += '<span class="ags-tag">' + esc(p.virus) + '</span>';
    if (p.host) h += '<span class="ags-tag">' + esc(p.host) + '</span>';
    if (p.doi) h += '<a href="https://doi.org/' + esc(p.doi) +
      '" target="_blank" rel="noopener">DOI ' + esc(p.doi) + '</a>';
    if (p.pmid) h += '<a href="https://pubmed.ncbi.nlm.nih.gov/' + esc(p.pmid) +
      '/" target="_blank" rel="noopener">PubMed</a>';
    if (p.title) h += '<a class="ags-s2" href="https://www.semanticscholar.org/search?q=' +
      encodeURIComponent(p.title) + '" target="_blank" rel="noopener" title="Semantic Scholar">S2</a>';
    return h;
  }

  /* ---------- trace ---------- */
  function stepIcon(s) {
    if (s.status === 'running') return '<span class="ags-ic run"><span class="ags-sp"></span></span>';
    if (s.status === 'warn') return '<span class="ags-ic warn">!</span>';
    if (s.step && s.step.indexOf('tool_') === 0) return '<span class="ags-ic tool">&#9881;</span>';
    return '<span class="ags-ic done">&#10003;</span>';
  }
  function renderTrace(state) {
    var zh = state.zh, steps = state.trace || [], running = !!state.streaming;
    var closed = state.traceOpen === false;
    var tools = steps.filter(function (s) {
      return s.step && s.step.indexOf('tool_') === 0 && s.step !== 'tool_plan';
    }).length;
    var h = '<div class="ags-trace' + (closed ? ' ags-closed' : '') + '">';
    h += '<div class="ags-trace-head" data-ags-trace="1"><span class="ags-chev">&#9660;</span><span>' +
      (running ? T(zh, 'Thinking', '思考中') : T(zh, 'Thinking complete', '思考完成')) +
      '</span><span class="ags-state">' +
      (running ? T(zh, 'live pipeline', '实时链路')
        : (steps.length + ' ' + T(zh, 'steps', '步') + ' &middot; ' + fmtMs(state.elapsed) +
           (tools ? ' &middot; ' + tools + ' ' + T(zh, 'tools', '个工具') : ''))) +
      '</span></div>';
    h += '<div class="ags-trace-body">';
    if (running && !state.content) {
      h += '<div class="ags-thinking"><span class="ags-dots"><i></i><i></i><i></i></span>' +
        T(zh, 'Retrieving and checking evidence...', '正在检索并核对证据...') + '</div>';
    }
    steps.forEach(function (s) {
      h += '<div class="ags-step">' + stepIcon(s) + '<div><div class="ags-lbl">' +
        esc(s.label || '') + '</div>' + (s.detail ? '<div class="ags-det">' +
        esc(s.detail) + '</div>' : '') + (s.code ? ' <code>' + esc(s.code) + '</code>' : '') +
        '</div><div class="ags-ms">' + (s.ms != null ? fmtMs(s.ms) : '') + '</div></div>';
    });
    if (state.reasoning) {
      h += '<details class="ags-reasoning" open><summary>' +
        T(zh, 'Model reasoning', '模型推理') + '</summary><pre>' +
        esc(state.reasoning) + '</pre></details>';
    }
    return h + '</div></div>';
  }

  /* ---------- meta / tools / literature ---------- */
  function renderMeta(state) {
    var ev = state.evidence || {}, cov = ev.coverage, zh = state.zh;
    var label = ev.weak ? T(zh, 'weak', '弱')
      : (ev.boosted_by_tools ? T(zh, 'strong · tools', '强 · 工具补强') : T(zh, 'strong', '强'));
    var h = '<div class="ags-meta">';
    if (cov != null) h += '<span class="ags-badge ' + (ev.weak ? 'warn' : 'good') + '">' +
      T(zh, 'Evidence', '证据') + ': ' + label + ' (' + Number(cov).toFixed(2) + ')</span>';
    if (ev.tool_fragments) h += '<span class="ags-badge neutral">' + ev.tool_fragments + ' ' +
      T(zh, 'tool fragments', '工具片段') + '</span>';
    if (state.citationValid != null) h += '<span class="ags-badge ' +
      (state.citationValid ? 'good' : 'warn') + '">' + T(zh, 'Citations', '引用') + ': ' +
      (state.citationValid ? T(zh, 'valid', '有效') : T(zh, 'check', '需复核')) + '</span>';
    if (state.sources && state.sources.length) h += '<span class="ags-badge neutral">' +
      state.sources.length + ' ' + T(zh, 'sources', '个来源') + '</span>';
    h += '<button data-ags-copy="1">' + T(zh, 'Copy', '复制') + '</button>';
    return h + '</div>';
  }
  function srcRef(state, src) {
    var s = (state.sources || []).filter(function (x) { return x.source === src; })[0];
    return s ? s.ref : '';
  }
  function profileCard(d, zh, ref) {
    var c = d.counts || {}, chips = [];
    [['primers', 'primers', '引物'], ['structures', 'structures', '结构'],
     ['papers', 'papers', '文献'], ['photos', 'photos', '照片']].forEach(function (x) {
      if (c[x[0]]) chips.push('<span>' + fmtNum(c[x[0]]) + ' ' + T(zh, x[1], x[2]) + '</span>');
    });
    var links = d.links || {}, lh = '';
    if (d.url) lh += '<a href="' + esc(d.url) + '">Explorer</a>';
    if (links.primers) lh += '<a href="' + esc(links.primers) + '">' + T(zh, 'Primers', '引物') + '</a>';
    if (links.phylo) lh += '<a href="' + esc(links.phylo) + '">' + T(zh, 'Phylogeny', '进化') + '</a>';
    return '<div class="ags-tool-card profile" data-ref="' + esc(ref || '') +
      '"><div class="ags-tc-head"><span class="ags-tc-badge">VIRUS PROFILE</span><span class="ags-tc-title">' +
      esc(d.name || '') + '</span></div><div class="ags-tc-sub">' + esc(d.summary || '') + '</div>' +
      (chips.length ? '<div class="ags-tc-chips">' + chips.join('') + '</div>' : '') +
      (lh ? '<div class="ags-tc-links">' + lh + '</div>' : '') + '</div>';
  }
  function primerCard(d, zh, ref) {
    var items = (d.items || []).slice(0, 4);
    var h = '<div class="ags-tool-card primers" data-ref="' + esc(ref || '') +
      '"><div class="ags-tc-head"><span class="ags-tc-badge">PRIMERS</span><span class="ags-tc-title">' +
      items.length + ' / ' + fmtNum(d.total) + ' ' + T(zh, 'pairs', '对') + '</span></div>';
    items.forEach(function (p) {
      h += '<div class="ags-pr-item"><div class="ags-pr-top"><b>' + esc(p.Pair_ID || '') +
        '</b><span class="ags-tag">' + esc(p.Type || '') + '</span><span>' +
        fmtNum(p.Product) + ' bp</span></div><div class="ags-seq">F ' + esc(p.Fwd_Seq || '') +
        '</div><div class="ags-seq">R ' + esc(p.Rev_Seq || '') + '</div><div class="ags-pr-meta">Tm ' +
        esc(p.Fwd_Tm) + ' / ' + esc(p.Rev_Tm) + ' &middot; GC ' + esc(p.GC_Fwd) + ' / ' +
        esc(p.GC_Rev) + (p.Species ? ' &middot; ' + esc(p.Species) : '') + '</div></div>';
    });
    h += '<a class="ags-more" href="' + esc(d.url || '/primers/') +
      '" target="_blank" rel="noopener">' + T(zh, 'Open primer database', '打开引物库') +
      ' &rarr;</a></div>';
    return h;
  }
  function structureCard(d, zh, ref) {
    var items = (d.items || []).slice(0, 4);
    var h = '<div class="ags-tool-card structures" data-ref="' + esc(ref || '') +
      '"><div class="ags-tc-head"><span class="ags-tc-badge">STRUCTURES</span><span class="ags-tc-title">' +
      fmtNum(d.total) + ' ' + T(zh, 'RVPSD models', 'RVPSD 模型') + '</span></div>';
    items.forEach(function (p) {
      h += '<div class="ags-tc-row"><b>' + esc(p.product || 'protein') + '</b><span>' +
        esc(p.acc || '') + '</span><span class="ags-plddt">pLDDT ' + esc(p.plddt) + '</span>' +
        (p.host ? '<span class="ags-host">' + esc(p.host) + '</span>' : '') + '</div>';
    });
    if (d.uniprot_total) h += '<div class="ags-tc-note">+ ' + fmtNum(d.uniprot_total) +
      ' UniProt ' + T(zh, 'proteins', '蛋白') + '</div>';
    h += '<a class="ags-more" href="' + esc(d.url || '/structures3d/') +
      '" target="_blank" rel="noopener">' + T(zh, 'Open 3D atlas', '打开 3D 结构库') +
      ' &rarr;</a></div>';
    return h;
  }
  function renderToolCards(state) {
    var cards = state.toolCards || [], h = '';
    cards.forEach(function (c) {
      if (c.kind === 'profile') h += profileCard(c.data || {}, state.zh, srcRef(state, 'Virus Profile'));
      else if (c.kind === 'primers') h += primerCard(c.data || {}, state.zh, srcRef(state, 'Primers'));
      else if (c.kind === 'structures') h += structureCard(c.data || {}, state.zh, srcRef(state, 'Structure'));
    });
    return h;
  }
  function renderLit(state) {
    var lit = state.literature || [], zh = state.zh;
    if (!lit.length) return '';
    var h = '<div class="ags-lit-sec"><div class="ags-lit-head"><span>&#128218;</span><span>' +
      T(zh, 'Literature', '文献') + '</span><span class="ags-q">&middot; ' + esc(state.query || '') +
      '</span><span class="ags-lit-count">' + lit.length + ' ' + T(zh, 'papers', '篇') + '</span></div>';
    lit.forEach(function (p, k) {
      var abs = p.abstract || '', cut = abs.length > 320;
      var shortText = cut ? abs.slice(0, 320) + '…' : abs;
      var id = 'agsLit' + k;
      h += '<article class="ags-lit-card" data-ref="' + esc(p.ref) + '">' +
        '<div class="ags-lit-top"><span class="ags-lit-ref">[' + esc(p.ref) + ']</span><h4 class="ags-lit-title">' +
        esc(p.title) + '</h4></div><p class="ags-lit-abs" id="' + id + '"><span class="ags-short">' +
        esc(shortText) + '</span><span class="ags-full">' + esc(abs) + '</span></p>';
      if (cut) h += '<span class="ags-more" data-ags-toggle="' + id + '">' +
        T(zh, 'Show abstract', '展开摘要') + '</span>';
      h += '<div class="ags-lit-meta">' + paperFoot(p) + '</div></article>';
    });
    h += '<a class="ags-lit-all" href="/literature/?search=' + encodeURIComponent(state.query || '') +
      '" target="_blank">' + T(zh, 'Browse literature', '浏览文献') + ' &rarr;</a></div>';
    return h;
  }
  function renderRefs(state) {
    var s = state.sources || [];
    if (!s.length) return '';
    var h = '<details class="ags-refs"><summary>' + T(state.zh, 'References', '参考来源') +
      ' &middot; ' + s.length + '</summary>';
    s.forEach(function (x) {
      h += '<div class="ags-ref-row" data-ref="' + esc(x.ref) + '"><span class="ags-n">[' +
        esc(x.ref) + ']</span><span class="ags-src ' + srcClass(x.source) + '">' +
        esc(x.source) + '</span><span class="ags-t">' + esc(x.title) +
        (x.section ? ' <span class="ags-sec">&middot; ' + esc(x.section) + '</span>' : '') +
        (x.url ? ' <a href="' + esc(x.url) + '" target="_blank" rel="noopener">link</a>' : '') +
        '</span></div>';
    });
    return h + '</details>';
  }

  /* ---------- katex/mermaid panel enhancers (lazy load) ---------- */
  function loadScriptOnce(src, key) {
    if (window[key]) return Promise.resolve();
    return new Promise(function (res, rej) {
      var sc = document.createElement('script');
      sc.src = src;
      sc.onload = function () { res(); };
      sc.onerror = function () { rej(); };
      document.head.appendChild(sc);
    });
  }
  var _katexCss = false;
  function loadKatex() {
    if (_katexCss) return loadScriptOnce('/lib/katex/contrib/auto-render.min.js', 'renderMathInElement');
    _katexCss = true;
    var l = document.createElement('link');
    l.rel = 'stylesheet'; l.href = '/lib/katex/katex.min.css';
    document.head.appendChild(l);
    return loadScriptOnce('/lib/katex/katex.min.js', 'katex').then(function () {
      return loadScriptOnce('/lib/katex/contrib/auto-render.min.js', 'renderMathInElement');
    });
  }
  function loadMermaid() {
    return loadScriptOnce('/lib/mermaid/mermaid.min.js', 'mermaid').then(function () {
      if (window.mermaid && !window._agsMermaidInit) {
        try { mermaid.initialize({ startOnLoad: false, theme: 'neutral', securityLevel: 'strict' }); window._agsMermaidInit = true; } catch (e) { }
      }
    });
  }
  function enhMermaidPanel(root) {
    var nodes = root.querySelectorAll('.ags-mermaid:not([data-done])');
    if (!nodes.length) return;
    loadMermaid().then(function () {
      nodes.forEach(function (n, ix) {
        n.setAttribute('data-done', '1');
        var txt = n.getAttribute('data-raw') || n.textContent;
        try {
          mermaid.render('agsm' + Date.now() + '-' + ix, txt, function (svg) { n.innerHTML = svg; },
            function () { n.classList.add('mermaid-err'); n.textContent = txt; });
        } catch (e) { n.classList.add('mermaid-err'); n.textContent = txt; }
      });
    }).catch(function () { });
  }
  function enhKatexPanel(root) {
    loadKatex().then(function () {
      if (window.renderMathInElement) {
        try {
          renderMathInElement(root, { delimiters: [
            { left: '$$', right: '$$', display: true },
            { left: '$', right: '$', display: false }],
            ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'],
            ignoredClasses: ['cit', 'ags-ref'] });
        } catch (e) { }
      }
    }).catch(function () { });
  }

  /* ---------- panel ---------- */
  function renderAll(container, els, state, autoTop) {
    els.trace.innerHTML = renderTrace(state);
    els.answer.innerHTML = state.content ? mdRender(state.content)
      : (state.error ? '<div class="ags-err">' + esc(state.error) + '</div>' : '');
    els.meta.innerHTML = state.done ? renderMeta(state) : '';
    els.tools.innerHTML = state.done ? renderToolCards(state) : '';
    els.lit.innerHTML = state.done ? renderLit(state) : '';
    els.refs.innerHTML = state.done ? renderRefs(state) : '';
    if (!state.streaming && window.renderMathInElement) {
      try {
        renderMathInElement(els.answer, {delimiters: [
          {left: '$$', right: '$$', display: true},
          {left: '$', right: '$', display: false},
          {left: '\\(', right: '\\)', display: false}],
          ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'],
          ignoredClasses: ['cit', 'ags-ref']});
      } catch (e) {}
    }
    if (!state.streaming) { enhMermaidPanel(els.answer); enhKatexPanel(els.answer); }
    if (autoTop) {
      container.scrollTop = 0;
    } else if (state.streaming && state.stick) {
      container.scrollTop = container.scrollHeight;
    }
  }
  function applyDone(container, els, state, d) {
    state.content = d.answer || state.content;
    state.trace = (d.trace && d.trace.length) ? d.trace : state.trace;
    state.sources = d.sources || [];
    state.literature = d.literature || [];
    state.toolCards = d.tool_cards || [];
    state.evidence = d.evidence || null;
    state.citationValid = d.citation_valid;
    state.invalidCitations = d.invalid_citations || [];
    if (d.reasoning) state.reasoning = d.reasoning;
    state.elapsed = d.elapsed_ms || (Date.now() - state.started);
    state.streaming = false;
    state.done = true;
    renderAll(container, els, state, true);
  }
  function handleSSE(block, container, els, state) {
    var ev = 'message', data = '';
    block.split(/\r?\n/).forEach(function (line) {
      if (line.indexOf('event:') === 0) ev = line.slice(6).trim();
      else if (line.indexOf('data:') === 0) data += line.slice(5).trim();
    });
    if (!data) return;
    var d;
    try { d = JSON.parse(data); } catch (e) { return; }
    if (ev === 'step') {
      var idx = (state.trace || []).findIndex(function (s) { return s.step === d.step; });
      if (idx >= 0) state.trace[idx] = d; else (state.trace = state.trace || []).push(d);
      els.trace.innerHTML = renderTrace(state);
      if (state.streaming && state.stick) container.scrollTop = container.scrollHeight;
    } else if (ev === 'delta') {
      state.content += (d.text || '');
      state.streaming = true;
      schedule(container, els, state);
    } else if (ev === 'reasoning') {
      state.reasoning = (state.reasoning || '') + (d.text || '');
      schedule(container, els, state);
    } else if (ev === 'done') {
      applyDone(container, els, state, d);
    } else if (ev === 'error') {
      state.error = 'AI service error: ' + (d.error || 'unknown');
      state.streaming = false;
      state.done = true;
      renderAll(container, els, state, true);
    }
  }
  var raf = null;
  function schedule(container, els, state) {
    if (raf) return;
    raf = requestAnimationFrame(function () {
      raf = null;
      renderAll(container, els, state, false);
    });
  }
  async function fallback(container, els, state, originalError) {
    try {
      var r = await fetch('/knowledge/query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: state.query })
      });
      var d = await r.json();
      if (d.error) throw new Error(d.error);
      applyDone(container, els, state, d);
    } catch (e) {
      state.error = 'AI service unavailable: ' + e.message;
      state.streaming = false;
      state.done = true;
      renderAll(container, els, state, true);
    }
  }
  async function stream(container, els, state, ctrl) {
    var resp;
    try {
      resp = await fetch('/knowledge/query/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: state.query }),
        signal: ctrl.signal
      });
      if (!resp.ok || !resp.body) throw new Error('HTTP ' + resp.status);
    } catch (e) {
      if (e.name === 'AbortError') return;
      return fallback(container, els, state, e);
    }
    var reader = resp.body.getReader(), dec = new TextDecoder(), buf = '';
    try {
      while (true) {
        var _a = await reader.read(), done = _a.done, value = _a.value;
        if (done) break;
        buf += dec.decode(value, { stream: true });
        var idx;
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          handleSSE(buf.slice(0, idx), container, els, state);
          buf = buf.slice(idx + 2);
        }
      }
      if (buf.trim()) handleSSE(buf, container, els, state);
    } catch (e) {
      if (e.name === 'AbortError') return;
      state.error = 'Stream interrupted: ' + e.message;
      state.streaming = false;
      state.done = true;
      renderAll(container, els, state, true);
      return;
    }
    if (!state.done) {
      state.streaming = false;
      state.done = true;
      state.elapsed = Date.now() - state.started;
      renderAll(container, els, state, true);
    }
  }
  function ask(query, container, opts) {
    query = String(query || '').trim();
    if (!query || !container) return;
    opts = opts || {};
    if (CURRENT && CURRENT.abort) CURRENT.abort();
    var ctrl = new AbortController();
    CURRENT = ctrl;
    var zh = isZh(query);
    var state = {
      query: query, zh: zh, trace: [], content: '', reasoning: '', sources: [],
      literature: [], toolCards: [], evidence: null, citationValid: null,
      invalidCitations: [], elapsed: 0, streaming: true, done: false,
      traceOpen: true, stick: true, error: '', started: Date.now()
    };
    ACTIVE = state;
    container.__agsState = state;
    container.innerHTML = '<div class="ags"><div class="ags-head">' +
      '<span class="ags-title">' + T(zh, 'AI deep answer', 'AI 深度回答') + '</span>' +
      '<span class="ags-q">' + esc(query) + '</span><span class="ags-spacer"></span>' +
      '<a href="/knowledge/?aq=' + encodeURIComponent(query) + '" target="_blank" rel="noopener">' +
      T(zh, 'Open in Knowledge', '在知识库打开') + '</a>' +
      '<button data-ags-back="1">' + T(zh, 'Back to results', '返回结果') + '</button>' +
      '</div><div class="ags-body"><div class="ags-trace-wrap"></div>' +
      '<div class="ags-answer"></div><div class="ags-meta"></div>' +
      '<div class="ags-tools"></div><div class="ags-lit"></div>' +
      '<div class="ags-refs"></div></div></div>';
    var panel = container.firstElementChild;
    var els = {
      trace: panel.querySelector('.ags-trace-wrap'),
      answer: panel.querySelector('.ags-answer'),
      meta: panel.querySelector('.ags-meta'),
      tools: panel.querySelector('.ags-tools'),
      lit: panel.querySelector('.ags-lit'),
      refs: panel.querySelector('.ags-refs')
    };
    panel.addEventListener('click', function (e) {
      var t = e.target;
      if (t.closest('[data-ags-back]')) {
        e.preventDefault();
        e.stopPropagation();
        if (opts.onBack) opts.onBack(); else container.innerHTML = '';
        return;
      }
      if (t.closest('[data-ags-trace]')) {
        state.traceOpen = state.traceOpen === false;
        els.trace.innerHTML = renderTrace(state);
        return;
      }
      if (t.closest('[data-ags-copy]')) {
        // 2026-11-29: clipboard API 仅安全上下文可用 —— HTTP 部署下用 execCommand 兜底
        var _agsCopyFallback = function (txt) {
          var ta = document.createElement('textarea');
          ta.value = txt;
          ta.style.position = 'fixed'; ta.style.opacity = '0';
          document.body.appendChild(ta); ta.select();
          try { document.execCommand('copy'); } catch (e) {}
          document.body.removeChild(ta);
        };
        var _txt = state.content || '';
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(_txt).then(function () {}, function () { _agsCopyFallback(_txt); });
        } else {
          _agsCopyFallback(_txt);
        }
        var b = t.closest('[data-ags-copy]');
        var old = b.textContent;
        b.textContent = T(state.zh, 'Copied', '已复制');
        setTimeout(function () { b.textContent = old; }, 1200);
        return;
      }
      var tog = t.closest('[data-ags-toggle]');
      if (tog) {
        var target = document.getElementById(tog.getAttribute('data-ags-toggle'));
        if (target) {
          var open = target.classList.toggle('ags-open');
          tog.textContent = open ? T(state.zh, 'Show less', '收起')
            : T(state.zh, 'Show abstract', '展开摘要');
        }
        return;
      }
      var c = t.closest('.ags-cit');
      if (c) {
        var ref = c.getAttribute('data-ref');
        var det = panel.querySelector('.ags-refs details');
        if (det) det.open = true;
        var el = panel.querySelector('.ags-tool-card[data-ref="' + ref + '"]') ||
          panel.querySelector('.ags-lit-card[data-ref="' + ref + '"]') ||
          panel.querySelector('.ags-ref-row[data-ref="' + ref + '"]');
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          el.classList.add('ags-flash');
          setTimeout(function () { el.classList.remove('ags-flash'); }, 1600);
        }
      }
    });
    if (!container.__agsBound) {
      container.__agsBound = true;
      container.addEventListener('scroll', function () {
        var s = container.__agsState;
        if (s) s.stick = (container.scrollHeight - container.scrollTop - container.clientHeight) < 80;
      });
    }
    renderAll(container, els, state, true);
    stream(container, els, state, ctrl);
  }

  function cancel() {
    if (CURRENT && CURRENT.abort) CURRENT.abort();
    CURRENT = null;
    ACTIVE = null;
  }

  window.PVDB_AGENT = { ask: ask, cancel: cancel };
})();
