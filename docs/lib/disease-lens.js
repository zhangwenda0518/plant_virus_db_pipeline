/* disease-lens.js — shared "same entity, different views" bar
 *
 * Mount with:  <div data-disease-lens></div>
 * Include with: <script src="/lib/disease-lens.js?v=1" defer></script>
 *
 * URL contract (all four pages understand it):
 *   ?disease=PVDB-D00006   disease entity
 *   ?virus=<name>          virus name (common or ICTV)
 *   ?symptom=symptom_*     PVDCDB symptom key
 *
 * Public API (window.DiseaseLens):
 *   ctx                     {disease, virus, symptom}
 *   hasContext()            true when any context param is present
 *   page()                  'diseases' | 'photos' | 'alerts' | 'control'
 *   url(page, extra)        build a deep link that carries the context
 *   loadIndex()             Promise<disease_layers_index.json>
 *   ready()                 loadIndex() only when context exists, else null
 *   canon(name)             canonical key (after ready(); falls back to norm)
 *   contextInfo()           {keys:Set, tokens:[], diseaseName, virusName, symptomLabel}
 *   matchNames(names)       true when a record's names hit the context keys
 *   symptomTokens()         photo symptom tokens for ?symptom=
 *   render(el) / mountAll()
 */
(function () {
  'use strict';

  function t(en, zh) {
    try {
      return (window.PVDB_i18n && window.PVDB_i18n.t) ? PVDB_i18n.t(en, zh) : en;
    } catch (e) { return en; }
  }

  var INDEX_URL = '/data/disease_layers_index.json';
  var QUEUE = ['disease', 'virus', 'symptom'];
  var PATHS = {
    diseases: '/diseases/',
    dossier: '/diseases/dossier.html',
    photos: '/photos/',
    alerts: '/alerts/',
    control: '/control/'
  };
  var TABS = [
    { key: 'diseases', en: 'Diseases', zh: '病害' },
    { key: 'photos', en: 'Symptom photos', zh: '症状图片' },
    { key: 'alerts', en: 'Quarantine & outbreak', zh: '检疫与疫情' },
    { key: 'control', en: 'Control & detection', zh: '防控与检测' }
  ];
  var SYMPTOM_TOKENS = {
    symptom_mosaic: ['mosaic'],
    symptom_chlorosis: ['chlorosis'],
    symptom_necrosis: ['necrosis', 'necrotic'],
    symptom_mottle: ['mottle'],
    symptom_yellowing: ['yellowing'],
    symptom_leaf_curl: ['leaf curl', 'curl'],
    symptom_ringspot: ['ringspot', 'ring spot'],
    symptom_dwarf_stunting: ['dwarfing', 'stunting', 'dwarf'],
    symptom_leaf_deformation: ['distortion', 'deformation', 'deformed', 'malformation'],
    symptom_spot_blotch: ['spotting', 'blotch', 'lesion', 'spot'],
    symptom_streak_stripe: ['stripe', 'streak'],
    symptom_bunchy_top: ['bunchy'],
    symptom_unspecified: []
  };

  var params = new URLSearchParams(location.search);
  var ctx = {
    disease: (params.get('disease') || '').trim(),
    virus: (params.get('virus') || '').trim(),
    symptom: (params.get('symptom') || '').trim()
  };

  var indexPromise = null;
  var indexData = null;

  function norm(value) {
    return String(value == null ? '' : value).toLowerCase().replace(/[^a-z0-9]/g, '');
  }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function hasContext() {
    return !!(ctx.disease || ctx.virus || ctx.symptom);
  }

  function page() {
    var p = location.pathname;
    if (p.indexOf('/diseases') === 0) return 'diseases';
    if (p.indexOf('/photos') === 0) return 'photos';
    if (p.indexOf('/alerts') === 0) return 'alerts';
    if (p.indexOf('/control') === 0) return 'control';
    return '';
  }

  function url(target, extra) {
    var out = new URLSearchParams();
    QUEUE.forEach(function (k) {
      if (ctx[k]) out.set(k, ctx[k]);
    });
    if (extra) {
      Object.keys(extra).forEach(function (k) {
        var v = extra[k];
        if (v == null || v === '') out.delete(k);
        else out.set(k, v);
      });
    }
    var base = PATHS[target] || target;
    var qs = out.toString();
    return qs ? base + (base.indexOf('?') >= 0 ? '&' : '?') + qs : base;
  }

  function loadIndex() {
    if (!indexPromise) {
      indexPromise = fetch(INDEX_URL, { cache: 'no-cache' })
        .then(function (r) {
          if (!r.ok) throw new Error('index HTTP ' + r.status);
          return r.json();
        })
        .then(function (data) {
          indexData = data;
          return data;
        })
        .catch(function (err) {
          indexPromise = null;
          throw err;
        });
    }
    return indexPromise;
  }

  function ready() {
    return hasContext() ? loadIndex() : Promise.resolve(null);
  }

  function canon(name) {
    var key = norm(name);
    if (!key) return '';
    var map = indexData && indexData.name_map;
    return (map && map[key]) || key;
  }

  function contextInfo() {
    var info = {
      disease: ctx.disease,
      virus: ctx.virus,
      symptom: ctx.symptom,
      diseaseName: '',
      virusName: ctx.virus,
      symptomLabel: '',
      keys: new Set(),
      tokens: symptomTokens()
    };
    if (ctx.virus) {
      var vkey = canon(ctx.virus);
      if (vkey) info.keys.add(vkey);
      var vnode = indexData && indexData.virus_index && indexData.virus_index[vkey];
      if (vnode) {
        if (vnode.ictv) info.keys.add(canon(vnode.ictv));
        if (vnode.name) info.keys.add(canon(vnode.name));
      }
    }
    if (indexData && ctx.disease) {
      var d = indexData.diseases && indexData.diseases[ctx.disease];
      if (d) {
        info.diseaseName = d.name || '';
        (d.viruses || []).forEach(function (v) {
          (v.keys || []).forEach(function (k) { info.keys.add(k); });
          if (v.ictv) info.keys.add(canon(v.ictv));
          if (v.name) info.keys.add(canon(v.name));
        });
      }
    }
    if (ctx.symptom && indexData && indexData.symptom_labels) {
      var lab = indexData.symptom_labels[ctx.symptom];
      if (lab) info.symptomLabel = (lab.en || '') + (lab.zh ? ' / ' + lab.zh : '');
    }
    info.keys.delete('');
    return info;
  }

  function matchNames(names) {
    var info = contextInfo();
    if (!info.keys.size) return true;
    for (var i = 0; i < names.length; i++) {
      if (!names[i]) continue;
      if (info.keys.has(canon(names[i]))) return true;
    }
    return false;
  }

  function symptomTokens() {
    return (ctx.symptom && SYMPTOM_TOKENS[ctx.symptom]) || [];
  }

  function contextChipHtml() {
    var parts = [];
    if (ctx.disease) {
      var name = indexData && indexData.diseases && indexData.diseases[ctx.disease];
      parts.push('<span class="dl-chip">' + t('Disease', '病害') + ' <b>' + esc((name && name.name) || ctx.disease) + '</b></span>');
    }
    if (ctx.virus) parts.push('<span class="dl-chip">' + t('Virus', '病毒') + ' <b>' + esc(ctx.virus) + '</b></span>');
    if (ctx.symptom) {
      var lab = indexData && indexData.symptom_labels && indexData.symptom_labels[ctx.symptom];
      var text = lab ? ((lab.en || '') + (lab.zh ? ' / ' + lab.zh : '')) : ctx.symptom;
      parts.push('<span class="dl-chip">' + t('Symptom', '症状') + ' <b>' + esc(text) + '</b></span>');
    }
    if (!parts.length) return '';
    var clearHref = url(page() || location.pathname, { disease: '', virus: '', symptom: '' });
    return parts.join('') +
      '<a class="dl-clear" href="' + esc(clearHref) + '" title="清除上下文 / clear context">×</a>' +
      (ctx.disease ? '<a class="dl-dossier" href="' + esc(url('dossier')) + '">完整档案 Dossier →</a>' : '');
  }

  function injectStyle() {
    if (document.getElementById('dl-style')) return;
    var style = document.createElement('style');
    style.id = 'dl-style';
    style.textContent = [
      '.dl-lens{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px 10px;',
      'background:#f2f7fb;border:1px solid #dbe6ef;border-radius:10px;margin:0 0 14px;',
      'font-size:12.5px;line-height:1.4;color:#34495e}',
      '.dl-lens .dl-title{font-weight:700;color:#1a5276;margin-right:2px;white-space:nowrap}',
      '.dl-lens .dl-title small{font-weight:500;color:#7a8a99}',
      '.dl-tab{display:inline-flex;align-items:baseline;gap:4px;padding:5px 10px;border-radius:999px;',
      'color:#31576f;text-decoration:none;border:1px solid transparent;white-space:nowrap}',
      '.dl-tab:hover{background:#e3eef7}',
      '.dl-tab.on{background:#1a5276;color:#fff}',
      '.dl-tab small{font-size:11px;opacity:.8}',
      '.dl-ctx{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;margin-left:auto}',
      '.dl-chip{background:#fff;border:1px solid #d6e3ee;border-radius:999px;padding:3px 9px;color:#5d6b7a}',
      '.dl-chip b{color:#173e5c}',
      '.dl-clear{color:#9a4a4a;text-decoration:none;font-weight:700;padding:0 3px}',
      '.dl-dossier{color:#1a5276;font-weight:600;text-decoration:none;white-space:nowrap}',
      '.dl-dossier:hover{text-decoration:underline}'
    ].join('');
    document.head.appendChild(style);
  }

  function render(el) {
    if (!el) return;
    injectStyle();
    var current = page();
    var html = '<nav class="dl-lens" aria-label="Same entity views / 同一实体视图">' +
      '<span class="dl-title">视图 <small>Views</small></span>';
    TABS.forEach(function (t) {
      html += '<a class="dl-tab' + (t.key === current ? ' on' : '') + '" href="' + esc(url(t.key)) + '"' +
        (t.key === current ? ' aria-current="page"' : '') + '>' + t.en + ' <small>' + t.zh + '</small></a>';
    });
    html += '<span class="dl-ctx" data-dl-ctx></span></nav>';
    el.innerHTML = html;
    hydrate(el);
  }

  function hydrate(el) {
    var slot = el.querySelector('[data-dl-ctx]');
    if (!slot) return;
    slot.innerHTML = contextChipHtml();
    if (hasContext() && !indexData) {
      loadIndex().then(function () {
        slot.innerHTML = contextChipHtml();
      }).catch(function () { /* keep ids as labels */ });
    }
  }

  function mountAll() {
    var nodes = document.querySelectorAll('[data-disease-lens]');
    for (var i = 0; i < nodes.length; i++) render(nodes[i]);
  }

  window.DiseaseLens = {
    ctx: ctx,
    hasContext: hasContext,
    page: page,
    url: url,
    norm: norm,
    loadIndex: loadIndex,
    ready: ready,
    canon: canon,
    contextInfo: contextInfo,
    matchNames: matchNames,
    symptomTokens: symptomTokens,
    symptomTokensFor: function (key) { return SYMPTOM_TOKENS[key] || []; },
    render: render,
    mountAll: mountAll
  };

  // Language-switch re-render hook (chain-style PVDB_onLangChange)
  (function () {
    var prev = window.PVDB_onLangChange;
    window.PVDB_onLangChange = function (L) {
      if (typeof prev === 'function') { try { prev(L); } catch (e) {} }
      try { mountAll(); } catch (e) {}
    };
  })();

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mountAll);
  } else {
    mountAll();
  }
})();
