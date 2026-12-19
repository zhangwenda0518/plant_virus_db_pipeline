/* Plant Virus DB — shared entity card drawer
 *
 * 用法：
 *   PVDBEntityCard.open('Tomato spotted wilt virus')
 *
 * 数据：/data/virus_entity_lookup.json（由 scripts/build_virus_directory.py 生成）
 * 首次打开时才拉取，之后缓存在内存；reference 的 segmented/nonsegmented 共用。
 */
(function () {
  'use strict';

  var LOOKUP_URL = '/data/virus_entity_lookup.json';
  var LITMIN_URL = '/data/litmin_entity_index.json';
  var VIRALZONE_URL = '/data/viralzone/name_index.json';
  var lookupPromise = null;
  var litPromise = null;
  var vzPromise = null;
  var index = null;
  var litIndex = null;
  var vzIndex = null;
  var drawer = null;
  var backdrop = null;
  var lastFocus = null;
  var current = null;
  var currentOpts = null;      // { accessions: [...] } from the calling table
  var proteinCache = {};       // accession -> Promise<genome|null>

  function T(en, zh) {
    try {
      return (window.PVDB_i18n && window.PVDB_i18n.lang() === 'zh') ? zh : en;
    } catch (e) { return en; }
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function num(v) {
    if (v === null || v === undefined || v === '') return '–';
    var n = Number(v);
    return isFinite(n) ? n.toLocaleString('en-US') : esc(v);
  }

  function claims(n) { return Number(n) === 1 ? 'claim' : 'claims'; }

  function hostSourceLabel(v) {
    v = String(v || '').toLowerCase();
    if (v === 'ictv') return T('ICTV VMR Host source', 'ICTV VMR Host source');
    if (v === 'ncbi') return T('NCBI / GenBank metadata (not yet in ICTV VMR)', 'NCBI 最新更新（ICTV 尚未同步）/ GenBank 记录元数据');
    if (v === 'other') return T('curated / literature / unknown', '人工整理 / 文献 / 未定');
    return v || '—';
  }

  function norm(s) {
    return String(s == null ? '' : s).toLowerCase()
      .normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-z0-9]+/g, ' ').trim();
  }

  function slug(s) {
    return norm(s).replace(/\s+/g, '-');
  }

  function ensureIndex() {
    if (!lookupPromise) {
      lookupPromise = fetch(LOOKUP_URL, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(LOOKUP_URL + ' → HTTP ' + r.status);
        return r.json();
      }).then(function (data) {
        index = {
          entities: data.entities || {},
          alias: data.alias || {},
          exact: data.exact || {}
        };
        return index;
      }).catch(function (err) {
        lookupPromise = null;
        throw err;
      });
    }
    return lookupPromise;
  }

  // Sentence-level literature counts (docs/data/litmin_entity_index.json, built by
  // scripts/build_litmin_index.py). Optional: a failure never blocks the card.
  function ensureLitIndex() {
    if (!litPromise) {
      litPromise = fetch(LITMIN_URL, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(LITMIN_URL + ' → HTTP ' + r.status);
        return r.json();
      }).then(function (data) {
        litIndex = data.entities || {};
        return litIndex;
      }).catch(function () {
        litIndex = {};
        return litIndex;
      });
    }
    return litPromise;
  }

  // ViralZone factsheet index (docs/data/viralzone/name_index.json, built by
  // scripts/fetch_viralzone.py). Optional: only used to add a family-level link.
  function ensureVzIndex() {
    if (!vzPromise) {
      vzPromise = fetch(VIRALZONE_URL, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(VIRALZONE_URL + ' → HTTP ' + r.status);
        return r.json();
      }).then(function (data) {
        vzIndex = data || {};
        return vzIndex;
      }).catch(function () {
        vzIndex = {};
        return vzIndex;
      });
    }
    return vzPromise;
  }

  function litFor(e, requestedName) {
    if (!litIndex) return null;
    var keys = [];
    if (e && e.n) keys.push(e.n);
    if (requestedName) keys.push(requestedName);
    if (e && e.a && e.a.length) keys = keys.concat(e.a);
    for (var i = 0; i < keys.length; i++) {
      var k = norm(keys[i]);
      if (k && litIndex[k]) return { row: litIndex[k], name: keys[i] };
    }
    return null;
  }

  function resolve(name) {
    if (!index) return null;
    var raw = String(name == null ? '' : name).trim().toLowerCase();
    if (!raw) return null;
    var exactKey = index.exact[raw];
    if (exactKey && index.entities[exactKey]) return index.entities[exactKey];
    var key = norm(name);
    if (!key) return null;
    var ent = index.entities[key];
    if (ent) return ent;
    var alias = index.alias[key];
    if (alias && index.entities[alias]) return index.entities[alias];
    // 去掉括号里的株系/分离物后再试一次
    var stripped = norm(String(name).replace(/\([^)]*\)/g, ''));
    if (stripped && stripped !== key) {
      ent = index.entities[stripped];
      if (ent) return ent;
      alias = index.alias[stripped];
      if (alias && index.entities[alias]) return index.entities[alias];
    }
    return null;
  }

  /* ── reference proteins (/reference/protein/) ────────────────────────
   * The protein module is a Flask app proxied at /reference/protein/. It
   * exposes /api/genome/<accession> with every annotated protein of that
   * genome. Counts and rows are fetched lazily, once per accession. */
  var PROTEIN_API = '/reference/protein/api/genome/';
  var PROTEIN_PAGE = '/reference/protein/';

  function proteinGenome(acc) {
    acc = String(acc || '').trim();
    if (!acc) return Promise.resolve(null);
    if (!proteinCache[acc]) {
      proteinCache[acc] = fetch(PROTEIN_API + encodeURIComponent(acc) + '?set=all',
                                { cache: 'no-cache' })
        .then(function (r) {
          if (!r.ok) throw new Error('HTTP ' + r.status);
          return r.json();
        })
        .then(function (data) {
          return (data && data.genomes && data.genomes[0]) || null;
        })
        .catch(function () {
          delete proteinCache[acc];
          return null;
        });
    }
    return proteinCache[acc];
  }

  function proteinSearchUrl(name) {
    return PROTEIN_PAGE + '?q=' + encodeURIComponent(String(name || ''));
  }

  function hasProteinTargets() {
    if (!currentOpts) return false;
    return ((currentOpts.genomes || []).length + (currentOpts.accessions || []).length) > 0;
  }

  function proteinCoord(r) {
    var c = (r.start == null ? '?' : r.start) + '–' + (r.end == null ? '?' : r.end) +
      ' (' + (r.strand || '+') + ')';
    if (r.corrected_start || r.corrected_end) {
      c += ' → ' + (r.corrected_start || '?') + '–' + (r.corrected_end || '?');
    }
    return c;
  }

  /* Inline detail block: everything the protein page shows for one CDS,
   * so the user does not have to leave the modal to read it. */
  function proteinDetailHtml(r) {
    var rows = [];
    function add(label, value) {
      if (value == null || String(value).trim() === '') return;
      rows.push('<div><dt>' + esc(label) + '</dt><dd>' + value + '</dd></div>');
    }
    add(T('Coordinates', '坐标'), esc(proteinCoord(r)));
    add(T('Length', '长度'), esc([
      r.aa_len ? r.aa_len + ' aa' : '',
      (r.nt_len || r.length) ? (r.nt_len || r.length) + ' nt' : ''
    ].filter(Boolean).join(' / ')));
    add(T('Function', '功能'), esc([
      r.canonical_function || r.verbatim || '',
      r.function_class ? r.function_class : '',
      r.function_confidence ? r.function_confidence : '',
      r.function_source ? '(' + r.function_source + ')' : '',
      r.tier ? r.tier : ''
    ].filter(Boolean).join(' · ')));
    var domains = String(r.domains || '').split(';').map(function (d) {
      return d.trim();
    }).filter(Boolean);
    if (domains.length) {
      var chips = domains.slice(0, 12).map(function (d) {
        return '<span class="pvdb-ec-prot-dom">' + esc(d) + '</span>';
      });
      if (domains.length > 12) {
        chips.push('<span class="pvdb-ec-prot-dom">+' + (domains.length - 12) + '</span>');
      }
      add(T('Domains', '结构域'), chips.join(''));
    }
    var hit = [
      r.diamond_desc,
      r.diamond_pid ? r.diamond_pid + '%' : '',
      r.diamond_eval ? 'E ' + r.diamond_eval : ''
    ].filter(Boolean).join(' · ');
    add(T('Best hit', '最佳命中'), esc(hit));
    add('Protein ID', esc(r.protein_id || ''));
    add('ORF ID', esc(r.orf_id || ''));
    add(T('Naming ref', '命名参考'), esc(r.naming_ref || ''));
    add(T('Segments', '成分段'), esc(r.segments || ''));
    var links = [];
    var pid = String(r.protein_id || '').trim();
    if (pid) {
      links.push('<a href="https://www.ncbi.nlm.nih.gov/protein/' +
        encodeURIComponent(pid) + '" target="_blank" rel="noopener">' +
        esc(T('NCBI protein ↗', 'NCBI 蛋白 ↗')) + '</a>');
    }
    var acc = String(r.genome || '').trim();
    if (acc) {
      links.push('<a href="https://www.ncbi.nlm.nih.gov/nuccore/' +
        encodeURIComponent(acc) + '" target="_blank" rel="noopener">' +
        esc(T('GenBank nucleotide ↗', 'GenBank 核酸序列 ↗')) + '</a>');
    }
    if (r.orf_id) {
      links.push('<a href="' +
        esc(PROTEIN_PAGE + 'reference/orf/' + encodeURIComponent(r.orf_id)) +
        '" target="_blank" rel="noopener">' +
        esc(T('Protein page ↗', '蛋白页 ↗')) + '</a>');
    }
    var linkHtml = links.length
      ? '<div class="pvdb-ec-prot-links">' + links.join('') + '</div>'
      : '';
    return '<div class="pvdb-ec-prot-detail" hidden><dl>' + rows.join('') + '</dl>' + linkHtml + '</div>';
  }

  function proteinSectionHtml(items, name) {
    var groups = [], total = 0, segs = [];
    items.forEach(function (it) {
      var rows = (it.g && it.g.rows) || [];
      if (!rows.length) return;
      total += rows.length;
      var seg = String(it.seg || '').trim();
      if (seg && segs.indexOf(seg) === -1) segs.push(seg);
      groups.push({
        acc: it.acc,
        seg: seg,
        rows: rows.slice().sort(function (a, b) {
          return (Number(a.start) || 0) - (Number(b.start) || 0);
        })
      });
    });
    groups.sort(function (a, b) {
      return String(a.seg).localeCompare(String(b.seg), undefined,
        { numeric: true, sensitivity: 'base' });
    });
    var segmented = segs.length > 0;
    if (!total) {
      return '<div class="pvdb-ec-prot">' +
        '<div class="pvdb-ec-prot-head"><b>' + esc(T('Reference proteins', '参考蛋白')) + '</b></div>' +
        '<div class="pvdb-ec-muted">' +
        esc(T('No curated protein records for these accessions yet.',
              '这些登录号暂无参考蛋白记录。')) + '</div></div>';
    }
    var sub = '';
    if (segmented) sub = groups.length + esc(T(' segments', ' 个节段'));
    var html = '<details class="pvdb-ec-prot" open><summary><b>' +
      esc(T('Reference proteins', '参考蛋白')) + '</b>' +
      '<span class="pvdb-ec-prot-n">' + total + '</span>' +
      (sub ? '<span class="pvdb-ec-prot-sub">' + sub + '</span>' : '') +
      '<a class="pvdb-ec-prot-all" href="' + esc(proteinSearchUrl(name)) +
      '" target="_blank" rel="noopener">' +
      esc(T('Protein page ↗', '蛋白页 ↗')) + '</a>' +
      '</summary><div class="pvdb-ec-prot-body">';
    groups.forEach(function (grp) {
      html += '<div class="pvdb-ec-prot-group">' +
        '<div class="pvdb-ec-prot-gh">' +
        (grp.seg ? '<span class="pvdb-ec-prot-seg">' + esc(grp.seg) + '</span>' : '') +
        '<a href="' + esc(PROTEIN_PAGE + 'reference/genome/' +
          encodeURIComponent(grp.acc)) + '" target="_blank" rel="noopener">' +
        esc(grp.acc) + '</a>' +
        '<a class="pvdb-ec-prot-gb" href="https://www.ncbi.nlm.nih.gov/nuccore/' +
        encodeURIComponent(grp.acc) + '" target="_blank" rel="noopener" title="' +
        esc(T('Open this genome in NCBI GenBank', '在 NCBI GenBank 打开该基因组')) +
        '">GenBank ↗</a>' +
        '<span class="pvdb-ec-prot-gn">' + grp.rows.length +
        esc(T(' proteins', ' 个蛋白')) + '</span></div>' +
        '<ul class="pvdb-ec-prot-list">';
      grp.rows.forEach(function (r) {
        var label = r.canonical_function || r.verbatim || r.protein_id || r.orf_id || '';
        var pos = (r.start == null ? '?' : r.start) + '–' + (r.end == null ? '?' : r.end) +
          ' (' + (r.strand || '+') + ')';
        html += '<li class="pvdb-ec-prot-item">' +
          '<div class="pvdb-ec-prot-line">' +
          '<button type="button" class="pvdb-ec-prot-name">' + esc(label) + '</button>' +
          '<span class="pvdb-ec-prot-pos">' + esc(pos) + '</span>' +
          '<span class="pvdb-ec-prot-aa">' + (r.aa_len ? num(r.aa_len) + ' aa' : '') + '</span>' +
          (r.function_class ? '<span class="pvdb-ec-prot-cls">' + esc(r.function_class) + '</span>' : '') +
          '</div>' + proteinDetailHtml(r) + '</li>';
      });
      html += '</ul></div>';
    });
    return html + '</div></details>';
  }

  function hydrateProteins(name) {
    var slot = document.getElementById('pvdb-ec-prot');
    if (!slot) return;
    var genomes = (currentOpts && currentOpts.genomes) || [];
    if (!genomes.length) {
      genomes = ((currentOpts && currentOpts.accessions) || []).map(function (acc) {
        return { acc: acc, seg: '' };
      });
    }
    var seen = Object.create(null);
    genomes = genomes.filter(function (g) {
      var acc = String((g && g.acc) || '').trim();
      if (!acc || seen[acc]) return false;
      seen[acc] = 1;
      return true;
    });
    if (!genomes.length) return;
    slot.innerHTML = '<div class="pvdb-ec-loading">' +
      esc(T('Loading reference proteins…', '正在加载参考蛋白…')) + '</div>';
    Promise.all(genomes.map(function (item) {
      return proteinGenome(item.acc).then(function (g) {
        return { acc: item.acc, seg: item.seg || '', g: g };
      });
    })).then(function (items) {
      if (current !== name) return;
      var total = 0;
      items.forEach(function (it) {
        total += ((it.g && it.g.rows) || []).length;
      });
      var stat = document.getElementById('pvdb-ec-stat-prot');
      if (stat) stat.querySelector('b').textContent = num(total);
      slot.innerHTML = proteinSectionHtml(items, name);
    });
  }

  function chip(label, cls) {
    return '<span class="pvdb-ec-chip ' + (cls || '') + '">' + esc(label) + '</span>';
  }

  function assetChips(e, lit) {
    var out = [];
    if (e.nc > 0) out.push(chip(T('Complete genome', '完整基因组'), 'on'));
    if (e.np > 0) out.push(chip(T(e.np + ' primers', e.np + ' 组引物'), 'on'));
    if (e.ns > 0) out.push(chip(T(e.ns + ' 3D models', e.ns + ' 个 3D 模型'), 'on'));
    if (e.nph > 0) out.push(chip(T(e.nph + ' photos', e.nph + ' 张照片'), 'on'));
    if (e.dpv) out.push(chip('DPV', 'on'));
    if (e.sy) out.push(chip(T('Symptoms', '症状'), 'on'));
    if (e.nv > 0) out.push(chip(T(e.nv + ' vector links', e.nv + ' 条介体关联'), 'on'));
    if (e.no > 0) out.push(chip(T(e.no + ' outbreak reports', e.no + ' 条疫情'), 'on'));
    if (e.npa > 0) out.push(chip(T(e.npa + ' papers', e.npa + ' 篇文献'), 'off'));
    if (lit && lit.n > 0) out.push(chip(T(lit.n + ' literature ' + claims(lit.n), lit.n + ' 条文献证据'), 'off'));
    return out.length ? out.join('') : '<span class="pvdb-ec-muted">' + esc(T('No curated assets in this snapshot', '当前快照无已整理资产')) + '</span>';
  }

  function action(href, label, primary) {
    return '<a class="pvdb-ec-action' + (primary ? ' primary' : '') + '" href="' + esc(href) + '">' + esc(label) + '</a>';
  }

  function render(e, requestedName) {
    var title = e ? e.n : requestedName;
    var alias = e && e.a && e.a.length
      ? '<div class="pvdb-ec-alias">' + esc(e.a.slice(0, 4).join(' · ')) + '</div>' : '';
    var tax = e ? [e.f, e.g, e.o].filter(Boolean).join(' · ') : '';
    var genome = e ? [e.gm, e.tp, e.l ? 'max ' + num(e.l) + ' bp' : ''].filter(Boolean).join(' · ') : '';

    var litHit = litFor(e, requestedName);
    var lit = litHit && litHit.row;
    var litName = litHit && litHit.name;
    var body;
    if (!e) {
      body =
        '<div class="pvdb-ec-note">' + esc(T(
          'No entity record in the local snapshot for this name. You can still open its Explorer profile.',
          '本快照没有这个名称的实体记录；仍可打开 Explorer 实体页。')) + '</div>';
    } else {
      var countries = (e.ct || []).slice(0, 6).join(' · ');
      body =
        '<div class="pvdb-ec-tax">' + esc(tax || '—') + '</div>' +
        '<div class="pvdb-ec-grid">' +
          '<div><b>' + num(e.nf) + '</b><span>' + esc(T('Records', '序列记录')) + '</span></div>' +
          '<div><b>' + num(e.nc) + '</b><span>' + esc(T('Complete', '完整基因组')) + '</span></div>' +
          '<div><b>' + num(e.hc) + '</b><span>' + esc(T('Hosts', '宿主')) + '</span></div>' +
          '<div><b>' + num(e.nco) + '</b><span>' + esc(T('Countries', '国家/地区')) + '</span></div>' +
          (hasProteinTargets()
            ? '<div id="pvdb-ec-stat-prot"><b>—</b><span>' + esc(T('Proteins', '参考蛋白')) + '</span></div>'
            : '') +
        '</div>' +
        (genome ? '<div class="pvdb-ec-line"><span>' + esc(T('Genome', '基因组')) + '</span>' + esc(genome) + '</div>' : '') +
        (countries ? '<div class="pvdb-ec-line"><span>' + esc(T('Top countries', '主要国家')) + '</span>' + esc(countries) + '</div>' : '') +
        (e.hx && e.hx.length ? '<div class="pvdb-ec-line"><span>' + esc(T('Example hosts', '示例宿主')) + '</span>' + esc(e.hx.join('; ')) + '</div>' : '') +
        (e.hs ? '<div class="pvdb-ec-line"><span>' + esc(T('Host source', '宿主来源')) + '</span>' + esc(hostSourceLabel(e.hs)) + '</div>' : '') +
        '<div class="pvdb-ec-assets">' + assetChips(e, lit) + '</div>' +
        (e.rg > 0
          ? '<div class="pvdb-ec-line"><span>' + esc(T('Regulation', '法规')) + '</span>' + num(e.rg) + ' ' +
            esc(T('entries', '条')) + ((e.rj || []).length ? ' · ' + esc(e.rj.slice(0, 4).join(', ')) : '') + '</div>'
          : '') +
        (e.no > 0 ? '<div class="pvdb-ec-line"><span>' + esc(T('Outbreak', '疫情')) + '</span>' + num(e.no) + ' ' + esc(T('reports', '条报告')) + '</div>' : '') +
        (lit ? '<div class="pvdb-ec-line"><span>' + esc(T('Literature', '文献证据')) + '</span>' +
          (lit.n > 0
            ? esc(T(num(lit.n) + ' ' + claims(lit.n) + ' · ' + num(lit.s) + ' supported',
                     num(lit.n) + ' 条证据 · ' + num(lit.s) + ' 条支持'))
            : esc(T('none in the current mining pass', '当前挖掘批次无记录'))) + '</div>' : '');
    }

    var name = (e && e.n) || requestedName || '';
    var q = encodeURIComponent(name);
    var actions = [
      action('/viruspage/?q=' + q, T('Open virus profile →', '打开病毒全档 →'), true),
      action('/statistics/coverage/?q=' + q, T('Coverage', '覆盖矩阵')),
    ];
    if (e && e.ev > 0) actions.push(action('/evidence/?virus=' + q, T('Evidence', '证据')));
    if (lit && lit.n > 0) actions.push(action('/litmin/?virus=' + encodeURIComponent(litName || name), T('Literature (' + num(lit.n) + ')', '文献证据 (' + num(lit.n) + ')')));
    actions.push(action('/relations/?q=' + q + '#hosts', T('Hosts', '宿主')));
    if (e && e.rg > 0) actions.push(action('/regulatory/?q=' + q, T('Regulation', '法规')));
    if (e && e.f) actions.push(action('/taxa/#family/' + slug(e.f), T('Family page', '科知识页')));
    if (e && e.g) actions.push(action('/taxa/#genus/' + slug(e.g), T('Genus page', '属知识页')));
    // Family-level ViralZone factsheet (CC BY 4.0), when the family has one.
    if (e && e.f && vzIndex) {
      var vzId = vzIndex[norm(e.f)];
      if (vzId) actions.push(action('/viralzone/#' + vzId, T('ViralZone (' + e.f + ')', 'ViralZone（' + e.f + '）')));
    }

    drawer.innerHTML =
      '<header class="pvdb-ec-head">' +
        '<div><h2 id="pvdb-ec-title">' + esc(title) + '</h2>' + alias + '</div>' +
        '<button type="button" class="pvdb-ec-close" aria-label="Close">×</button>' +
      '</header>' +
      '<div class="pvdb-ec-body">' + body + '<div id="pvdb-ec-prot"></div></div>' +
      '<footer class="pvdb-ec-actions">' + actions.join('') + '</footer>';
    drawer.querySelector('.pvdb-ec-close').addEventListener('click', close);
    hydrateProteins(name);
  }

  function build() {
    if (drawer) return;
    backdrop = document.createElement('div');
    backdrop.className = 'pvdb-ec-backdrop';
    backdrop.addEventListener('click', close);
    drawer = document.createElement('aside');
    drawer.className = 'pvdb-ec-drawer';
    drawer.setAttribute('role', 'dialog');
    drawer.setAttribute('aria-modal', 'true');
    drawer.setAttribute('aria-labelledby', 'pvdb-ec-title');
    document.body.appendChild(backdrop);
    document.body.appendChild(drawer);
    drawer.addEventListener('click', function (e) {
      var btn = e.target.closest('.pvdb-ec-prot-name');
      if (!btn) return;
      var item = btn.closest('.pvdb-ec-prot-item');
      var detail = item && item.querySelector('.pvdb-ec-prot-detail');
      if (!detail) return;
      detail.hidden = !detail.hidden;
      item.classList.toggle('open', !detail.hidden);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && drawer.classList.contains('open')) close();
    });
  }

  function open(name, opts) {
    build();
    lastFocus = document.activeElement;
    current = name;
    currentOpts = opts || null;
    document.body.classList.add('pvdb-ec-lock');
    drawer.innerHTML =
      '<header class="pvdb-ec-head"><div><h2 id="pvdb-ec-title">' + esc(name) + '</h2></div>' +
      '<button type="button" class="pvdb-ec-close" aria-label="Close">×</button></header>' +
      '<div class="pvdb-ec-body"><div class="pvdb-ec-loading">' + esc(T('Loading entity card…', '正在加载实体卡片…')) + '</div></div>';
    drawer.querySelector('.pvdb-ec-close').addEventListener('click', close);
    requestAnimationFrame(function () {
      backdrop.classList.add('open');
      drawer.classList.add('open');
      drawer.querySelector('.pvdb-ec-close').focus();
    });
    Promise.all([ensureIndex(), ensureLitIndex(), ensureVzIndex()]).then(function () {
      if (current !== name) return;
      render(resolve(name), name);
    }).catch(function (err) {
      if (current !== name) return;
      drawer.querySelector('.pvdb-ec-body').innerHTML =
        '<div class="pvdb-ec-note">' + esc(T('Failed to load entity data: ', '实体数据加载失败：') + err.message) + '</div>';
    });
  }

  function close() {
    if (!drawer) return;
    current = null;
    currentOpts = null;
    backdrop.classList.remove('open');
    drawer.classList.remove('open');
    document.body.classList.remove('pvdb-ec-lock');
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  // 预取：浏览器空闲时拉一次，点击时通常已就绪；失败静默，点击再重试。
  function prefetch() {
    var run = function () {
      ensureIndex().catch(function () { /* noop */ });
      ensureLitIndex();
      ensureVzIndex();
    };
    if (window.requestIdleCallback) window.requestIdleCallback(run, { timeout: 4000 });
    else setTimeout(run, 2500);
  }

  document.addEventListener('DOMContentLoaded', prefetch);

  // Language-switch re-render hook (chain-style PVDB_onLangChange)
  (function () {
    var prev = window.PVDB_onLangChange;
    window.PVDB_onLangChange = function (L) {
      if (typeof prev === 'function') { try { prev(L); } catch (e) {} }
      try {
        if (current && drawer) {
          ensureIndex().then(function () {
            if (!current) return;
            render(resolve(current), current);
          }).catch(function () {});
        }
      } catch (e) {}
    };
  })();

  window.PVDBEntityCard = {
    open: open,
    close: close,
    resolve: resolve,
    ready: ensureIndex,
    norm: norm,
    proteinGenome: proteinGenome,
    proteinSearchUrl: proteinSearchUrl
  };
})();
