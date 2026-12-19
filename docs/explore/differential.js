(function () {
  'use strict';
  function T(en, zh) {
    try { if (window.PVDB_i18n && typeof PVDB_i18n.t === 'function') return PVDB_i18n.t(en, zh); } catch (e) {}
    try { return (localStorage.getItem('pvdb_lang') || 'en') === 'zh' ? zh : en; } catch (e) { return en; }
  }

  /* Integrated into /explore/symptoms/ — the standalone /differential/ page
     redirects here. This block mounts the original query + result UI inside
     the symptoms dimension page. */
  var MOUNT_HTML = [
    '<section class="panel query-panel" id="differential" aria-label="Differential query">',
    '  <div class="symptoms-head" style="margin-bottom:2px"><span>Host + symptoms → candidate plant viruses · 症状鉴别</span></div>',
    '  <p class="muted small" style="margin:0 0 4px">Enter a host Latin name, English common name or Chinese name, then tick the symptoms observed in the field. Results are ranked by host match, symptom match and evidence level, keeping the original excerpts and sources. Records pending review are excluded by default.</p>',
    '  <div class="stats" id="stats" aria-live="polite" style="margin:0 0 4px"><span class="stat">Loading differential index…</span></div>',
    '  <div class="field">',
    '    <label for="host-input">Host (Latin name / common name / Chinese name)</label>',
    '    <input id="host-input" type="text" list="host-list" autocomplete="off" spellcheck="false" placeholder="例如 Solanum lycopersicum、tomato、番茄" data-i18n-ph="e.g. Solanum lycopersicum, tomato, or a Chinese name|例如 Solanum lycopersicum、tomato、番茄">',
    '    <datalist id="host-list"></datalist>',
    '    <p class="hint" id="host-hint">Supports genus names (e.g. Capsicum), common names (e.g. tomato) and Chinese names.</p>',
    '  </div>',
    '  <div>',
    '    <div class="symptoms-head"><span>Symptoms (multi-select; more matches rank higher)</span>',
    '      <button type="button" class="link-btn" id="clear-symptoms">Clear selected symptoms</button></div>',
    '    <div id="symptom-groups"></div>',
    '  </div>',
    '  <div class="actions">',
    '    <label class="check"><input type="checkbox" id="include-review"> <span>Include records pending review</span></label>',
    '    <button type="button" class="primary" id="search-btn">Find candidate viruses</button>',
    '  </div>',
    '</section>',
    '<section class="panel" id="result-section" hidden aria-label="Candidate viruses">',
    '  <div class="result-head"><h2>Candidate viruses</h2><div class="result-meta" id="result-meta"></div></div>',
    '  <div id="message" class="message" hidden></div>',
    '  <div class="table-wrap" id="table-wrap" hidden>',
    '    <table id="result-table"><caption id="table-caption"></caption>',
    '      <thead><tr>',
    '        <th scope="col">Rank</th><th scope="col">Viruses</th><th scope="col">Family / genus</th>',
    '        <th scope="col" id="col-hosts">Hosts</th><th scope="col">Matched symptoms</th>',
    '        <th scope="col">Confidence</th><th scope="col">Evidence excerpt</th><th scope="col">Links</th>',
    '      </tr></thead>',
    '      <tbody id="result-body"></tbody>',
    '    </table>',
    '  </div>',
    '</section>'
  ].join('');

  function _mountDifferential() {
    if (!/^\/explore\/symptoms\/?(index\.html)?$/.test(location.pathname)) return false;
    var mount = document.getElementById('differentialMount');
    if (!mount) return false;
    if (!mount.getAttribute('data-mounted')) {
      mount.innerHTML = MOUNT_HTML;
      mount.setAttribute('data-mounted', '1');
    }
    return true;
  }

  var DATA_URL = '/data/symptom_differential.json';
  var CAT_LABEL = {
    leaf: '叶部',
    stem: '茎 / 枝条',
    fruit: '果实 / 种子',
    whole_plant: '整株',
    latent: '潜伏 / 无症状'
  };
  var CAT_ORDER = ['leaf', 'stem', 'fruit', 'whole_plant', 'latent'];
  var CONF_LABEL = { established: '确证', probable: '可能', contested: '存疑' };
  var CONF_RANK = { established: 2, probable: 1, contested: 0 };
  var CONF_BONUS = { established: 1, probable: 0.5, contested: 0 };
  var RESULT_LIMIT = 50;

  var state = {
    payload: null,
    recById: Object.create(null),
    hostNameByKey: Object.create(null),
    lexByKey: Object.create(null),
    lexOrder: Object.create(null),
    selected: Object.create(null)
  };

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function norm(text) {
    return String(text == null ? '' : text).normalize('NFKC').replace(/\s+/g, ' ').trim();
  }

  function lower(text) { return norm(text).toLowerCase(); }

  function fmt(n) { return (n || 0).toLocaleString('zh-CN'); }

  function uniq(list) {
    var seen = Object.create(null), out = [];
    list.forEach(function (x) {
      var k = lower(x);
      if (k && !seen[k]) { seen[k] = 1; out.push(x); }
    });
    return out;
  }

  function cleanHostLatin(name) {
    var s = norm(name);
    if (!s) return '';
    s = s.replace(/\([^)]*\)/g, ' ').replace(/'[^']*'/g, ' ').replace(/"[^"]*"/g, ' ');
    s = s.replace(/\s+/g, ' ').trim();
    var toks = s.split(' ');
    if (!toks.length) return '';
    var out = [], i = 0;
    if (toks[0] && toks[0].toLowerCase() === 'x') { out.push('x'); i = 1; }
    if (i >= toks.length) return '';
    if (!/^[A-Z][a-z\-]{2,}$/.test(toks[i])) return '';
    var genus = toks[i].toLowerCase();
    if (/(aceae|idae|ineae|ales)$/.test(genus)) return '';
    if (genus === 'homo' || genus === 'mus' || genus === 'rattus') return '';
    out.push(toks[i]);
    i += 1;
    if (i < toks.length && /^[a-z][a-z\-]{2,}$/.test(toks[i])) {
      out.push(toks[i]);
      i += 1;
    }
    return out.join(' ');
  }

  function resolveHost(input) {
    var raw = norm(input);
    if (!raw) return { type: 'none', keys: [], cleaned: '' };
    var cleaned = cleanHostLatin(raw);
    var cands = [raw];
    if (cleaned && lower(cleaned) !== lower(raw)) cands.push(cleaned);
    var simple = (cleaned || raw).split(' ');
    if (simple.length === 1) {
      var genus = lower(simple[0]);
      var keys = [];
      Object.keys(state.payload.host_index).forEach(function (k) {
        if (k === genus || k.indexOf(genus + ' ') === 0) keys.push(k);
      });
      if (keys.length) return { type: 'genus', keys: keys, cleaned: simple[0] };
    }
    var alias = state.payload.host_aliases || {};
    for (var i = 0; i < cands.length; i += 1) {
      var key = lower(cands[i]);
      if (state.payload.host_index[key]) return { type: 'exact', keys: [key], cleaned: cands[i] };
      if (alias[key] && state.payload.host_index[alias[key]]) {
        return { type: 'alias', keys: [alias[key]], cleaned: alias[key] };
      }
    }
    return { type: 'none', keys: [], cleaned: cleaned || raw };
  }

  function selectedSymptoms() {
    return Object.keys(state.selected).filter(function (k) { return state.selected[k]; });
  }

  function sortTags(tags) {
    return uniq(tags).sort(function (a, b) {
      return (state.lexOrder[a] == null ? 9999 : state.lexOrder[a]) -
             (state.lexOrder[b] == null ? 9999 : state.lexOrder[b]);
    });
  }

  function symptomLabel(tag) {
    var item = state.lexByKey[tag];
    return item ? item.zh + '(' + tag + ')' : tag;
  }

  function setMessage(kind, html) {
    var el = $('message');
    el.className = 'message ' + kind;
    el.innerHTML = html;
    el.hidden = false;
  }

  function clearMessage() {
    var el = $('message');
    el.hidden = true;
    el.innerHTML = '';
  }

  function renderStats(meta) {
    var parts = [
      ['记录', meta.records],
      ['病毒种', meta.species_with_record],
      ['宿主', meta.hosts],
      ['症状标签', meta.symptoms]
    ];
    $('stats').innerHTML = parts.map(function (p) {
      return '<span class="stat">' + esc(p[0]) + ' <b>' + fmt(p[1]) + '</b></span>';
    }).join('') + '<span class="stat">数据更新 <b>' + esc((meta.generated_at || '').slice(0, 10)) + '</b></span>';
  }

  function renderHostList(hosts) {
    var html = hosts.slice(0, 500).map(function (h) {
      var label = fmt(h.count) + ' 条记录';
      if (h.cn && h.cn.length) label += ' · ' + h.cn.slice(0, 2).join(' / ');
      return '<option value="' + esc(h.name) + '" label="' + esc(label) + '"></option>';
    }).join('');
    $('host-list').innerHTML = html;
  }

  function renderLexicon(payload) {
    var groups = Object.create(null);
    payload.lexicon.forEach(function (item) {
      var cat = item.category || 'leaf';
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(item);
    });
    var html = '';
    CAT_ORDER.forEach(function (cat) {
      var items = groups[cat] || [];
      if (!items.length) return;
      html += '<section class="symptom-group"><h3>' + esc(CAT_LABEL[cat] || cat) +
              ' <span class="small">' + items.length + ' 项</span></h3><div class="chips">';
      items.forEach(function (item) {
        var count = (payload.symptom_index[item.key] || []).length;
        var title = item.zh ? item.zh + ' · ' + item.en : item.en;
        /* The lexicon carries the Chinese name; render it directly so the chip
           no longer depends on the 500 KB photo vocabulary for translation. */
        html += '<button type="button" class="chip" data-key="' + esc(item.key) +
                '" aria-pressed="false" title="' + esc(title) + '">' +
                (item.zh ? '<span class="zh" data-i18n-skip>' + esc(item.zh) + '</span>' : '') +
                '<span class="en" data-i18n-skip>' + esc(item.en) + '</span>' +
                '<span class="n">' + fmt(count) + '</span></button>';
      });
      html += '</div></section>';
    });
    $('symptom-groups').innerHTML = html;
  }

  function syncChips() {
    var chips = $('symptom-groups').querySelectorAll('.chip');
    for (var i = 0; i < chips.length; i += 1) {
      var key = chips[i].getAttribute('data-key');
      chips[i].setAttribute('aria-pressed', state.selected[key] ? 'true' : 'false');
    }
  }

  function updateHostHint() {
    var input = $('host-input');
    var hint = $('host-hint');
    var v = norm(input.value);
    if (!v) {
      hint.textContent = T('Supports genus names (e.g. Capsicum), common names (e.g. tomato), and Chinese names.', '支持属名（如 Capsicum）、常见名（tomato）和中文名（番茄）。');
      hint.className = 'hint';
      return;
    }
    var r = resolveHost(v);
    if (r.type === 'none') {
      hint.textContent = T('Host not recognized; check the spelling or use a Latin name.', '未识别该宿主，请检查拼写或改用拉丁名。');
      hint.className = 'hint bad';
      return;
    }
    if (r.type === 'genus') {
      hint.textContent = T('Matched ', '按属名匹配到 ') + r.keys.length + T(' hosts by genus.', ' 个宿主。');
      hint.className = 'hint ok';
      return;
    }
    var key = r.keys[0];
    var name = state.hostNameByKey[key] || key;
    hint.textContent = T('Recognized as: ', '识别为：') + name + (r.type === 'alias' ? T(' (alias match)', '（别名匹配）') : '');
    hint.className = 'hint ok';
  }

  function updateUrl() {
    var params = new URLSearchParams();
    var host = norm($('host-input').value);
    var symptoms = selectedSymptoms();
    if (host) params.set('host', host);
    if (symptoms.length) params.set('symptoms', symptoms.join(','));
    if ($('include-review').checked) params.set('review', '1');
    var qs = params.toString();
    try {
      var hash = location.pathname.indexOf('/explore/symptoms') === 0 ? '#differential' : '';
      history.replaceState(null, '', location.pathname + (qs ? '?' + qs : '') + hash);
    } catch (e) { /* file:// 或旧浏览器忽略 */ }
  }

  function displayKey(display, virus) {
    var d = display || virus || '';
    var canon = lower(virus || '');
    var rank;
    if (lower(d) === canon) rank = 2;
    else if (!/[A-Za-z]/.test(d)) rank = 0;
    else if (!/[a-z]/.test(d)) rank = 2;
    else if (/[\(\[]|strain|isolate/i.test(d)) rank = 1;
    else rank = 0;
    return [rank, d.length, lower(d)];
  }

  function betterDisplay(a, b, virus) {
    var ka = displayKey(a, virus), kb = displayKey(b, virus);
    for (var i = 0; i < ka.length; i += 1) {
      if (ka[i] !== kb[i]) return ka[i] < kb[i];
    }
    return false;
  }

  function diversityOrder(items, limit) {
    var ordered = items.slice().sort(function (a, b) {
      if (b.score !== a.score) return b.score - a.score;
      if ((CONF_RANK[b.confidence] || 0) !== (CONF_RANK[a.confidence] || 0)) {
        return (CONF_RANK[b.confidence] || 0) - (CONF_RANK[a.confidence] || 0);
      }
      if (b.records !== a.records) return b.records - a.records;
      return a.display.localeCompare(b.display, 'zh-CN');
    });
    var out = [], famSeen = Object.create(null), genSeen = Object.create(null);
    var pool = ordered.slice();
    while (pool.length && out.length < limit) {
      var top = pool[0].score;
      var band = pool.filter(function (c) { return c.score === top; });
      band.sort(function (a, b) {
        if (b.records !== a.records) return b.records - a.records;
        var af = famSeen[a.family] ? 1 : 0, bf = famSeen[b.family] ? 1 : 0;
        if (af !== bf) return af - bf;
        var ag = genSeen[a.genus] ? 1 : 0, bg = genSeen[b.genus] ? 1 : 0;
        if (ag !== bg) return ag - bg;
        return a.display.localeCompare(b.display, 'zh-CN');
      });
      var pick = band[0];
      out.push(pick);
      famSeen[pick.family] = 1;
      genSeen[pick.genus] = 1;
      pool.splice(pool.indexOf(pick), 1);
    }
    return out;
  }

  function aggregate(hostRes, symptoms, includeReview) {
    var payload = state.payload;
    var hostKeySet = null;
    if (hostRes && hostRes.type !== 'none') {
      hostKeySet = Object.create(null);
      hostRes.keys.forEach(function (k) { hostKeySet[k] = 1; });
    }
    var tagSet = Object.create(null);
    symptoms.forEach(function (t) { tagSet[t] = 1; });

    var pool = Object.create(null);
    if (hostKeySet) {
      hostRes.keys.forEach(function (key) {
        (payload.host_index[key] || []).forEach(function (id) { pool[id] = 1; });
      });
      if (symptoms.length) {
        var allowed = Object.create(null);
        symptoms.forEach(function (tag) {
          (payload.symptom_index[tag] || []).forEach(function (id) { allowed[id] = 1; });
        });
        Object.keys(pool).forEach(function (id) {
          if (!allowed[id]) delete pool[id];
        });
      }
    } else {
      symptoms.forEach(function (tag) {
        (payload.symptom_index[tag] || []).forEach(function (id) { pool[id] = 1; });
      });
    }

    var ids = Object.keys(pool);
    var skippedReview = 0;
    var aggs = Object.create(null);
    ids.forEach(function (id) {
      var rec = state.recById[id];
      if (!rec) return;
      if (rec.needs_review && !includeReview) { skippedReview += 1; return; }
      var matchedHosts = [];
      if (hostKeySet) {
        rec.hosts.forEach(function (h) {
          if (hostKeySet[lower(h)]) matchedHosts.push(h);
        });
      }
      var matchedSymptoms = rec.symptoms.filter(function (t) { return tagSet[t]; });
      var entry = aggs[rec.virus];
      if (!entry) {
        entry = {
          virus: rec.virus,
          display: rec.display,
          family: rec.family,
          genus: rec.genus,
          matched_hosts: [],
          hosts: [],
          matched_symptoms: [],
          confidence: rec.confidence,
          records: 0,
          evidence: rec.evidence,
          source: rec.source,
          source_url: rec.source_url,
          needs_review: rec.needs_review,
          host_source: rec.host_source,
          taxonomy_missing: rec.taxonomy_missing,
          _ev: -1
        };
        aggs[rec.virus] = entry;
      }
      entry.records += 1;
      if (betterDisplay(rec.display, entry.display, rec.virus)) entry.display = rec.display;
      matchedHosts.forEach(function (h) {
        if (entry.matched_hosts.indexOf(h) < 0) entry.matched_hosts.push(h);
      });
      (rec.hosts || []).forEach(function (h) {
        if (entry.hosts.indexOf(h) < 0) entry.hosts.push(h);
      });
      matchedSymptoms.forEach(function (t) {
        if (entry.matched_symptoms.indexOf(t) < 0) entry.matched_symptoms.push(t);
      });
      if ((CONF_RANK[rec.confidence] || 0) > (CONF_RANK[entry.confidence] || 0)) {
        entry.confidence = rec.confidence;
      }
      entry.needs_review = entry.needs_review || rec.needs_review;
      var evRank = (rec.host_source === 'record' ? 2 : (rec.host_source === 'record+range' ? 1 : 0)) * 10 +
                   (CONF_RANK[rec.confidence] || 0);
      if (evRank > entry._ev) {
        entry._ev = evRank;
        entry.evidence = rec.evidence;
        entry.source = rec.source;
        entry.source_url = rec.source_url;
        entry.host_source = rec.host_source;
      }
    });

    var results = Object.keys(aggs).map(function (virus) {
      var a = aggs[virus];
      a.matched_symptoms = sortTags(a.matched_symptoms);
      a.matched_hosts = uniq(a.matched_hosts).sort();
      a.hosts = uniq(a.hosts).sort();
      a.matched_host = a.matched_hosts.length ? a.matched_hosts[0] : '';
      a.score = (a.matched_hosts.length ? 3 : 0) + 2 * a.matched_symptoms.length +
                (CONF_BONUS[a.confidence] || 0);
      a.score = Math.round(a.score * 100) / 100;
      var why = [];
      if (a.matched_hosts.length) why.push('宿主命中 ' + a.matched_hosts.slice(0, 3).join('、'));
      if (a.matched_symptoms.length) {
        why.push('症状命中 ' + a.matched_symptoms.length + ' 项：' +
                 a.matched_symptoms.map(symptomLabel).join('、'));
      }
      why.push('证据' + (CONF_LABEL[a.confidence] || a.confidence));
      why.push(a.records + ' 条记录');
      if (a.host_source === 'range') why.push('宿主来自宿主范围');
      a.why = why.join('；');
      return a;
    });

    return {
      results: diversityOrder(results, RESULT_LIMIT),
      total: results.length,
      poolIds: ids.length - skippedReview,
      skippedReview: skippedReview
    };
  }

  function renderTable(data, hostRes, symptoms) {
    var showHosts = !!(hostRes && hostRes.type !== 'none');
    var hostHead = $('col-hosts');
    if (hostHead) hostHead.hidden = !showHosts;
    var html = data.results.map(function (r, idx) {
      /* 2026-11-25: 没输入宿主时也要显示宿主，不能留空。命中宿主优先，
         否则显示该病毒的宿主范围前 4 个，并标注来源。 */
      var shownHosts = r.matched_hosts.length ? r.matched_hosts : (r.hosts || []).slice(0, 4);
      var hostTags = shownHosts.map(function (h) {
        return '<span class="tag">' + esc(h) + '</span>';
      }).join('');
      if (!r.matched_hosts.length && (r.hosts || []).length) {
        hostTags += '<span class="tag range">宿主范围</span>';
        if (r.hosts.length > 4) hostTags += '<span class="tag range">+' + (r.hosts.length - 4) + '</span>';
      } else if (r.host_source === 'range' || r.host_source === 'record+range') {
        hostTags += '<span class="tag range">宿主含宿主范围</span>';
      }
      var symTags = r.matched_symptoms.map(function (t) {
        return '<span class="tag sym">' + esc(symptomLabel(t)) + '</span>';
      }).join('');
      var badges = '';
      if (r.needs_review) badges += ' <span class="tag range">待复核</span>';
      if (r.taxonomy_missing) badges += ' <span class="tag range">分类未定</span>';
      var family = r.family ? esc(r.family) : '分类未定';
      var genus = r.genus ? esc(r.genus) : '—';
      var refUrl = '/reference_index.html?q=' + encodeURIComponent(r.display || r.virus);
      var sourceLink = r.source_url
        ? '<a href="' + esc(r.source_url) + '" target="_blank" rel="noopener">原文</a><br>'
        : '';
      return '<tr>' +
        '<td class="rank" data-label="排名">' + (idx + 1) + '</td>' +
        '<td data-label="病毒"><div class="virus-name"><a href="' + refUrl +
          '" target="_blank" rel="noopener">' + esc(r.display) + '</a></div>' +
          '<span class="virus-canon">' + esc(r.virus) + badges + '</span></td>' +
        '<td class="tax" data-label="科 / 属"><span class="fam">' + family + '</span>' +
          '<br><span class="gen">' + genus + '</span></td>' +
        '<td class="host-cell" data-label="宿主"' + (showHosts ? '' : ' hidden') + '><div class="tags">' + (hostTags || '<span class="muted">—</span>') + '</div></td>' +
        '<td data-label="命中症状"><div class="tags">' + (symTags || '<span class="muted">—</span>') + '</div></td>' +
        '<td data-label="置信度"><span class="conf ' + esc(r.confidence) + '">' +
          esc(CONF_LABEL[r.confidence] || r.confidence) + '</span></td>' +
        '<td class="evidence" data-label="证据摘录"><div class="evidence">' +
          '<div class="snippet" title="' + esc(r.evidence) + '">' + esc(r.evidence) + '</div>' +
          '<div class="small muted">' + esc(r.why) + '</div></div></td>' +
        '<td class="links" data-label="链接">' + sourceLink +
          '<a href="' + refUrl + '" target="_blank" rel="noopener">参考库</a></td>' +
      '</tr>';
    }).join('');
    $('result-body').innerHTML = html;

    var metaText = '候选 ' + fmt(data.total) + ' 个 · 显示前 ' + data.results.length +
                   ' 个 · 池内记录 ' + fmt(data.poolIds) + ' 条';
    if (hostRes && hostRes.type !== 'none') {
      var names = hostRes.keys.map(function (k) { return state.hostNameByKey[k] || k; });
      metaText += ' · 宿主：' + names.slice(0, 3).join('、') + (names.length > 3 ? ' 等' : '');
    }
    if (symptoms.length) metaText += ' · 症状：' + symptoms.length + ' 项';
    if (data.skippedReview) metaText += ' · 已排除待复核 ' + fmt(data.skippedReview) + ' 条';
    $('result-meta').textContent = metaText;
    $('table-caption').textContent = showHosts
      ? '按得分、置信度、独立记录数与科/属多样性排序；点击病毒名进入参考库检索。'
      : '未输入宿主：仅按症状排序，宿主列已隐藏；输入宿主后可查看匹配宿主。';
    $('table-wrap').hidden = false;
  }

  function showEmpty(hostRes, host, symptoms, data) {
    $('result-meta').textContent = '';
    $('table-wrap').hidden = true;
    $('result-section').hidden = false;
    if (host && hostRes.type === 'none') {
      setMessage('warn', '宿主“' + esc(host) + '”未识别。请使用拉丁名（例如 Solanum lycopersicum）、常见名（tomato）或中文名（番茄）；也可以只选症状先查。');
      return;
    }
    if (data && data.skippedReview > 0 && data.poolIds > 0 && data.results.length === 0) {
      setMessage('warn', '当前条件只命中待复核记录。请勾选“包含待复核记录”，或减少症状后重试。');
      return;
    }
    var hint = '未命中，请减少症状或检查宿主拉丁名。';
    if (!host && symptoms.length) {
      hint = '所选症状没有命中任何记录，请换用更常见的症状标签。';
    } else if (host && !symptoms.length) {
      hint = '该宿主暂无可用记录，请检查宿主拼写或改用属名。';
    }
    setMessage('warn', hint);
  }

  function doSearch() {
    if (!state.payload) return;
    var host = norm($('host-input').value);
    var symptoms = selectedSymptoms();
    var includeReview = $('include-review').checked;
    updateUrl();
    if (!host && !symptoms.length) {
      $('result-section').hidden = false;
      $('result-meta').textContent = '';
      $('table-wrap').hidden = true;
      setMessage('info', '请输入宿主，或至少选择一个症状。输入宿主后，结果只保留能侵染该宿主、且至少命中一个所选症状的记录；命中症状越多排名越高。');
      return;
    }
    var hostRes = host ? resolveHost(host) : { type: 'none', keys: [] };
    if (host && hostRes.type === 'none') {
      showEmpty(hostRes, host, symptoms, null);
      return;
    }
    var data = aggregate(hostRes, symptoms, includeReview);
    if (!data.results.length) {
      showEmpty(hostRes, host, symptoms, data);
      return;
    }
    $('result-section').hidden = false;
    clearMessage();
    renderTable(data, hostRes, symptoms);
    if (!host) {
      setMessage('info', '未输入宿主：当前仅按症状排序。建议补充宿主拉丁名以缩小候选范围。');
    } else if (!symptoms.length) {
      setMessage('info', '仅按宿主检索：结果包含能侵染该宿主的病毒，未使用症状加分。建议至少选择 1 个症状。');
    }
  }

  function bindEvents() {
    $('host-input').addEventListener('input', updateHostHint);
    $('host-input').addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); doSearch(); }
    });
    $('symptom-groups').addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('.chip') : null;
      if (!btn) return;
      var key = btn.getAttribute('data-key');
      if (!key) return;
      if (state.selected[key]) delete state.selected[key];
      else state.selected[key] = 1;
      syncChips();
    });
    $('clear-symptoms').addEventListener('click', function () {
      state.selected = Object.create(null);
      syncChips();
      updateUrl();
    });
    $('search-btn').addEventListener('click', doSearch);
    $('include-review').addEventListener('change', function () {
      updateUrl();
      if (!$('result-section').hidden) doSearch();
    });
  }

  function initFromUrl() {
    var params = new URLSearchParams(location.search);
    var host = params.get('host') || '';
    if (host) $('host-input').value = host;
    var symptoms = (params.get('symptoms') || '').split(',');
    symptoms.forEach(function (tag) {
      tag = tag.trim();
      if (tag && state.lexByKey[tag]) state.selected[tag] = 1;
    });
    $('include-review').checked = params.get('review') === '1';
    syncChips();
    updateHostHint();
    if (host || selectedSymptoms().length) doSearch();
  }

  function init(payload) {
    state.payload = payload;
    payload.records.forEach(function (rec) { state.recById[rec.id] = rec; });
    payload.hosts.forEach(function (h) { state.hostNameByKey[h.key] = h.name; });
    payload.lexicon.forEach(function (item, idx) {
      state.lexByKey[item.key] = item;
      state.lexOrder[item.key] = idx;
    });
    renderStats(payload.meta || {});
    renderHostList(payload.hosts || []);
    renderLexicon(payload);
    bindEvents();
    $('search-btn').disabled = false;
    initFromUrl();
  }

  function boot() {
    $('search-btn').disabled = true;
    $('stats').innerHTML = '<span class="stat loading"><span class="spinner"></span> 正在加载鉴别索引…</span>';
    /* The index is ~2 MB. Start it once the browser is idle so it does not
       compete with the page's own index and Plotly on first load. */
    var idle = window.requestIdleCallback || function (fn) { setTimeout(fn, 1200); };
    idle(function () {
      fetch(DATA_URL, { cache: 'no-cache' })
        .then(function (resp) {
          if (!resp.ok) throw new Error('HTTP ' + resp.status);
          return resp.json();
        })
        .then(init)
        .catch(function (err) {
          $('stats').innerHTML = '<span class="stat">数据未加载</span>';
          $('result-section').hidden = false;
          $('table-wrap').hidden = true;
          setMessage('bad', '数据加载失败：' + esc(err.message) +
            '。请确认 <code>docs/data/symptom_differential.json</code> 已构建，并通过 HTTP 访问本页（直接双击 file:// 会被浏览器拦截 fetch）。');
        });
    }, { timeout: 2500 });
  }

  if (!_mountDifferential()) return;
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
