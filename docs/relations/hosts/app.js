/* Host master table — docs/data/host_tree.json
 * 参考 /vector/ 主表格式（2026-11-17）：
 *   树结构拍平成一张主表（每行一个寄主），树层级（组 / 作物类别 / 科）
 *   降级为分面筛选；统一检索覆盖寄主名 / 科 / 病毒名；分页 + 按病毒数排序。
 * 深链兼容：?q=（原有）、?group=（原有，取值不变）、新增 ?cat= / ?fam=。 */
(function () {
  'use strict';
  var state = { data: null, rows: [], lita: {}, slugs: {}, q: '', group: '', cat: '', fam: '',
                page: 1, ps: 50, expanded: {}, virusIdx: null, virus: '',
                taxon: null, tree: null, topen: {}, vp: null,
                /* 2026-11-24: 文献证据覆盖层（宿主级，带 DOI），由
                   /data/relation_evidence.json 提供；与 GenBank 宿主层并列展示。 */
                ev: { hosts: {}, viruses: {} } };
  window.__hosts = state;   // 调试探针（只读使用）

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function num(v) { return Number(v || 0).toLocaleString('en-US'); }
  /* i18n 取词：英文在前、中文在后；i18n.js 未加载或读 lang 抛错时回退英文。
     页面语言由 docs/i18n.js 的 PVDB_i18n.lang() 决定（localStorage: pvdb_lang）。 */
  function T(en, zh) {
    try { return (window.PVDB_i18n && PVDB_i18n.lang() === 'zh') ? zh : en; }
    catch (e) { return en; }
  }
  /* Same normalization as scripts/build_litmin_supplement.py */
  function litNorm(s) {
    return String(s == null ? '' : s).toLowerCase()
      .normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-z0-9]+/g, ' ').trim();
  }

  /* ── 树拍平 ──
     Cultivated: group → category → family → hosts
     Wild / Other: group → family → hosts（无类别层，cat 记为 Wild / Other） */
  function flatten() {
    var rows = [];
    (state.data.groups || []).forEach(function (g) {
      (g.children || []).forEach(function (c) {
        var isCat = !!(c.children && c.children.length);
        (isCat ? c.children : [c]).forEach(function (f) {
          (f.hosts || []).forEach(function (h) {
            /* viruses[] is the complete list (2026-11-24 host tree rebuild);
               older snapshots only carry examples[] — fall back so a stale
               cached JSON still renders. */
            var viruses = h.viruses || h.examples || [];
            var row = {
              name: h.name, virus_count: h.virus_count || viruses.length || 0,
              examples: h.examples || viruses.slice(0, 5),
              viruses: viruses,
              order: h.order || 'Unclassified',
              family: h.family || f.name, genus: h.genus || '',
              group: g.name,
              cat: isCat ? c.name : 'Wild / Other'
            };
            /* Lower-cased haystack built once: a full virus list is up to ~485
               names, searching it on every keystroke would stall the page. */
            row._hay = (row.name + ' ' + row.family + ' ' + viruses.join(' ')).toLowerCase();
            rows.push(row);
          });
        });
      });
    });
    /* 默认按病毒数降序 —— 与主表的"权重优先"一致 */
    rows.sort(function (a, b) { return b.virus_count - a.virus_count; });
    state.rows = rows;
  }

  /* ── 左侧寄主分类树：目 → 科 → 属 → 种（NCBI Taxonomy）──
     节点权重 = 该分类单元下各宿主的 virus_count 之和（与表格计数同口径）。 */
  function buildTaxonTree() {
    var root = { name: 'Plantae', rank: -1, w: 0, kids: {} };
    state.rows.forEach(function (r) {
      root.w += r.virus_count;
      var names = [r.order || 'Unclassified', r.family || 'Unclassified',
                   r.genus || 'Unclassified', r.name];
      var n = root;
      for (var i = 0; i < names.length; i++) {
        /* 宿主本身只到属（如 "Solanum"）时，种层与属层同名，不再重复挂一层 */
        if (i === 3 && names[3] === names[2]) break;
        var c = n.kids[names[i]];
        if (!c) { c = { name: names[i], rank: i, w: 0, kids: {} }; n.kids[names[i]] = c; }
        c.w += r.virus_count;
        n = c;
      }
    });
    state.tree = root;
    /* 首次建树自动展开根：否则左栏只有一行 "Plantae"，看起来像没加载出来 */
    if (!state._treeInit) { state.topen['Plantae'] = 1; state._treeInit = 1; }
  }

  function treeFilter(n, q) {
    if (!q) return n;
    var kids = [];
    Object.keys(n.kids).forEach(function (k) {
      var f = treeFilter(n.kids[k], q);
      if (f) kids.push(f);
    });
    if (!kids.length && n.name.toLowerCase().indexOf(q) === -1) return null;
    var copy = { name: n.name, rank: n.rank, w: n.w, kids: {} };
    kids.forEach(function (c) { copy.kids[c.name] = c; });
    return copy;
  }

  function treeHtml(n, path, searching) {
    var kids = Object.keys(n.kids).map(function (k) { return n.kids[k]; })
      .sort(function (a, b) { return b.w - a.w; });
    var p = path ? path + '/' + n.name : n.name;
    var leaf = !kids.length;
    var open = searching || !!state.topen[p];
    var h = '<div class="row r' + n.rank + (leaf ? ' leaf' : '') + (open ? ' open' : '') + '"'
      + ' data-path="' + esc(p) + '" data-rank="' + n.rank + '" data-name="' + esc(n.name) + '"'
      + ' title="' + esc(n.name) + '">'
      + '<span class="tw">' + (leaf ? '' : (open ? '▾' : '▸')) + '</span>'
      + '<span class="nm">' + esc(n.name) + '</span>'
      + '<span class="cd">' + num(n.w) + '</span></div>';
    if (!leaf) {
      h += '<div class="kids' + (open ? ' open' : '') + '">'
        + kids.map(function (c) { return treeHtml(c, p, searching); }).join('') + '</div>';
    }
    return h;
  }

  function renderTree() {
    var box = $('htree');
    if (!box || !state.tree) return;
    var q = ($('tq').value || '').trim().toLowerCase();
    var t = treeFilter(state.tree, q);
    box.innerHTML = t ? treeHtml(t, '', !!q)
      : '<div class="hint" style="padding:6px">'
        + T('No matching taxa', '没有匹配的分类单元') + '</div>';
    applyTreeSel();
  }

  function applyTreeSel() {
    var box = $('htree');
    if (!box) return;
    Array.prototype.forEach.call(box.querySelectorAll('.row'), function (r) {
      r.classList.remove('sel');
    });
    var chip = $('tchip');
    if (!state.taxon) {
      if (chip) { chip.className = 'tchip'; chip.innerHTML = ''; }
      return;
    }
    Array.prototype.forEach.call(box.querySelectorAll('.row'), function (r) {
      if (r.getAttribute('data-rank') === String(state.taxon.rank) &&
          r.getAttribute('data-name') === state.taxon.name) r.classList.add('sel');
    });
    if (chip) {
      var labels = [T('Order', '目'), T('Family', '科'),
                    T('Genus', '属'), T('Species', '种')];
      chip.className = 'tchip on';
      chip.innerHTML = '<b>' + labels[state.taxon.rank] + ':</b> ' + esc(state.taxon.name)
        + '<button type="button" id="tclear">' + T('Clear ×', '清除 ×') + '</button>';
      var btn = $('tclear');
      if (btn) btn.addEventListener('click', function () {
        state.taxon = null; state.page = 1; render();
      });
    }
  }

  /* 反向索引：病毒名 → 该病毒记录到的全部寄主。
     宿主层每行已带完整 viruses[]，直接在本地反转，无需再下载第二份数据。 */
  function buildVirusIndex() {
    var idx = new Map();
    state.rows.forEach(function (r) {
      (r.viruses || []).forEach(function (v) {
        var k = String(v).toLowerCase();
        var e = idx.get(k);
        if (!e) { e = { name: v, hosts: [] }; idx.set(k, e); }
        e.hosts.push(r);
      });
    });
    state.virusIdx = idx;
  }

  /* 俗名/缩写索引：canon 名（小写）→ 该病毒的全部别名。
     docs/data/virus_aliases.json 的 alias 值是 canon 数组的下标（int 或 int[]），
     用来把 TSWV / tomato spotted wilt virus 这类输入接到 ICTV 名上。 */
  function buildAliasIndex(raw) {
    var map = new Map();
    if (!raw || !raw.canon || !raw.alias) return map;
    Object.keys(raw.alias).forEach(function (key) {
      var val = raw.alias[key];
      var list = Array.isArray(val) ? val : [val];
      list.forEach(function (i) {
        var canon = raw.canon[i];
        if (!canon) return;
        var k = String(canon).toLowerCase();
        var arr = map.get(k);
        if (!arr) { arr = []; map.set(k, arr); }
        arr.push(key);
      });
    });
    return map;
  }

  function virusHits(q) {
    if (!state.virusIdx || !q || q.length < 2) return [];
    var ql = q.toLowerCase();
    var out = [];
    state.virusIdx.forEach(function (e) {
      var hit = e.name.toLowerCase().indexOf(ql) !== -1;
      if (!hit && state.aliasByCanon) {
        var aliases = state.aliasByCanon.get(e.name.toLowerCase());
        if (aliases) {
          for (var i = 0; i < aliases.length; i++) {
            if (aliases[i].indexOf(ql) !== -1) { hit = true; break; }
          }
        }
      }
      if (hit) out.push(e);
    });
    out.sort(function (a, b) { return b.hosts.length - a.hosts.length || a.name.localeCompare(b.name); });
    return out;
  }

  /* KPI 卡片：文案走 T()，语言切换时可整块重绘 */
  function renderKPIs() {
    var d = state.data || {};
    var cultivated = (d.groups || []).find(function (g) { return g.name === 'Cultivated'; }) || {};
    $('kpis').innerHTML = [
      [T('Hosts', '寄主'), d.n_hosts],
      [T('Families', '科'), d.n_families],
      [T('Virus links', '病毒关联'), d.n_virus_links],
      [T('Viruses', '病毒'), d.n_viruses || (state.virusIdx ? state.virusIdx.size : 0)],
      [T('Cultivated hosts', '栽培寄主'), cultivated.host_count || 0],
      [T('Crop categories', '作物类别'), (cultivated.children || []).length]
    ].map(function (it) {
      return '<div class="kpi"><b>' + num(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');
  }

  /* 分面下拉：科从数据构建；类别为固定顺序（树里的 Cultivated children + Wild） */
  function renderFacetOpts() {
    var d = state.data || {};
    var cats = [];
    (d.groups || []).forEach(function (g) {
      if (g.name === 'Cultivated') (g.children || []).forEach(function (c) { cats.push(c.name); });
    });
    cats.push('Wild / Other');
    var fams = {};
    state.rows.forEach(function (r) { fams[r.family] = 1; });
    var famList = Object.keys(fams).sort();
    var catOpts = '<option value="">' + esc(T('All categories', '全部类别')) + '</option>' +
      cats.map(function (c) { return '<option value="' + esc(c) + '">' + esc(c) + '</option>'; }).join('');
    var famOpts = '<option value="">' + esc(T('All families', '全部科')) + '</option>' +
      famList.map(function (f) { return '<option value="' + esc(f) + '">' + esc(f) + '</option>'; }).join('');
    $('cat').innerHTML = catOpts;
    $('fam').innerHTML = famOpts;
    /* 重绘后恢复当前筛选，避免语言切换把用户的选择清空 */
    $('cat').value = state.cat;
    $('fam').value = state.fam;
  }

  function init() {
    /* 深链参数（?q/ ?group 原有取值不变；?cat / ?fam 新增） */
    var p = new URLSearchParams(location.search);
    state.q = (p.get('q') || '').trim();
    state.group = p.get('group') || '';
    state.cat = p.get('cat') || '';
    state.fam = p.get('fam') || '';

    renderKPIs();
    renderFacetOpts();

    $('q').value = state.q;
    $('group').value = state.group;

    /* 检索框防抖 + URL 同步（保留 ?q= 可分享语义） */
    var deb = null;
    $('q').addEventListener('input', function (e) {
      state.q = e.target.value.trim();
      clearTimeout(deb);
      deb = setTimeout(function () { syncURL(); state.page = 1; render(); }, 180);
    });
    [['group', 'group'], ['cat', 'cat'], ['fam', 'fam']].forEach(function (pair) {
      $(pair[0]).addEventListener('change', function (e) {
        state[pair[1]] = e.target.value;
        syncURL();
        state.page = 1;
        render();
      });
    });
    $('ps').addEventListener('change', function (e) {
      state.ps = Number(e.target.value) || 50;
      state.page = 1;
      render();
    });

    /* 左侧分类树：点行 = 展开/收起 + 按该阶元筛选右侧表 */
    var tbox = $('htree');
    if (tbox) {
      tbox.addEventListener('click', function (e) {
        var row = e.target.closest ? e.target.closest('.row') : null;
        if (!row) return;
        var path = row.getAttribute('data-path');
        if (state.topen[path]) delete state.topen[path]; else state.topen[path] = 1;
        row.classList.toggle('open');
        var kids = row.nextElementSibling;
        if (kids && kids.classList.contains('kids')) kids.classList.toggle('open');
        var tw = row.querySelector('.tw');
        if (tw && !row.classList.contains('leaf')) {
          tw.textContent = row.classList.contains('open') ? '▾' : '▸';
        }
        var rank = parseInt(row.getAttribute('data-rank'), 10);
        if (rank >= 0) {
          state.taxon = { rank: rank, name: row.getAttribute('data-name') };
          state.page = 1;
          render();
        }
      });
    }
    var tq = $('tq');
    if (tq) {
      var tdeb = null;
      tq.addEventListener('input', function () {
        clearTimeout(tdeb);
        tdeb = setTimeout(renderTree, 160);
      });
    }

    renderTopFamilies();
    renderTree();
    render();
  }

  function syncURL() {
    try {
      var params = new URLSearchParams();
      if (state.q) params.set('q', state.q);
      if (state.group) params.set('group', state.group);
      if (state.cat) params.set('cat', state.cat);
      if (state.fam) params.set('fam', state.fam);
      var qs = params.toString();
      history.replaceState(null, '', qs ? '?' + qs : location.pathname);
    } catch (e) { /* noop */ }
  }

  function matchRow(r, q) {
    if (!q) return true;
    return (r._hay || '').indexOf(q) !== -1;
  }

  function filtered(hits) {
    var q = state.q.toLowerCase();
    /* 病毒名/别名命中时，把该病毒的全部宿主一并带出来：搜 TSWV 也能直接看到寄主表，
       不必先点上面的病毒卡片。 */
    var boost = null;
    if (!state.virus && hits && hits.length) {
      boost = new Set();
      hits.forEach(function (e) { e.hosts.forEach(function (r) { boost.add(r); }); });
    }
    return state.rows.filter(function (r) {
      if (state.virus && (r.viruses || []).indexOf(state.virus) === -1) return false;
      if (state.taxon) {
        var t = state.taxon;
        if (t.rank === 0 && r.order !== t.name) return false;
        if (t.rank === 1 && r.family !== t.name) return false;
        if (t.rank === 2 && r.genus !== t.name) return false;
        if (t.rank === 3 && r.name !== t.name) return false;
      }
      if (state.group && r.group !== state.group) return false;
      if (state.cat && r.cat !== state.cat) return false;
      if (state.fam && r.family !== state.fam) return false;
      return matchRow(r, q) || !!(boost && boost.has(r));
    });
  }

  function renderTopFamilies() {
    var fams = allFamilies().sort(function (a, b) {
      return (b.virus_links || 0) - (a.virus_links || 0);
    }).slice(0, 15);
    $('topfams').innerHTML = fams.map(function (f) {
      return '<a class="fam" href="?fam=' + encodeURIComponent(f.name) + '"><b>' + esc(f.name) + '</b>'
        + '<span>' + num(f.host_count) + T(' hosts · ', ' 个寄主 · ') + num(f.virus_links)
        + T(' links', ' 个关联') + '</span></a>';
    }).join('');
  }

  function allFamilies() {
    var out = [];
    (state.data.groups || []).forEach(function (g) {
      (g.children || []).forEach(function (c) {
        if (c.children && c.children.length) {
          c.children.forEach(function (f) { out.push(f); });
        } else {
          out.push(c);
        }
      });
    });
    return out.filter(function (f) { return f && f.name && f.hosts; });
  }

  /* ── 弹窗（2026-11-24）────────────────────────────────────────────
   * 文献证据 / 病毒清单 / 单个病毒统一用弹窗，不再展开表格行改变布局。
   * 数据：/data/relation_evidence.json（Explorer 审计证据按宿主聚合） */
  var modalEl = null;
  /* 最近一次弹窗的参数：语言切换时按同参数重画（保留滚动位置） */
  var modalState = null;

  function syncModalChrome() {
    if (!modalEl) return;
    var box = modalEl.querySelector('.hmodal-box');
    var x = modalEl.querySelector('.hmodal-x');
    if (box) box.setAttribute('aria-label', T('Details', '详情'));
    if (x) x.setAttribute('aria-label', T('Close', '关闭'));
  }

  function ensureModal() {
    if (modalEl) { syncModalChrome(); return modalEl; }
    modalEl = document.createElement('div');
    modalEl.className = 'hmodal';
    modalEl.hidden = true;
    modalEl.innerHTML = '<div class="hmodal-veil"></div>'
      + '<div class="hmodal-box" role="dialog" aria-modal="true">'
      + '<button type="button" class="hmodal-x">×</button>'
      + '<div class="hmodal-body"></div></div>';
    document.body.appendChild(modalEl);
    modalEl.querySelector('.hmodal-veil').addEventListener('click', closeModal);
    modalEl.querySelector('.hmodal-x').addEventListener('click', closeModal);
    syncModalChrome();
    return modalEl;
  }
  function openModal(html) {
    var m = ensureModal();
    m.querySelector('.hmodal-body').innerHTML = html;
    m.hidden = false;
    document.body.style.overflow = 'hidden';
    bindModalLinks();
  }
  function closeModal() {
    if (!modalEl) return;
    modalEl.hidden = true;
    document.body.style.overflow = '';
    modalState = null;
  }
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') closeModal();
  });

  function doiLink(d) {
    return '<a href="https://doi.org/' + encodeURI(d) + '" target="_blank" rel="noopener">' + esc(d) + '</a>';
  }
  function rowByName(name) {
    for (var i = 0; i < state.rows.length; i++) {
      if (state.rows[i].name === name) return state.rows[i];
    }
    return null;
  }
  function bvLookup(ev, name) {
    if (!ev || !ev.byVirus) return null;
    if (ev.byVirus[name]) return ev.byVirus[name];
    var k = String(name || '').toLowerCase();
    for (var key in ev.byVirus) {
      if (key.toLowerCase() === k) return ev.byVirus[key];
    }
    return null;
  }
  function explorerAll(host) {
    return '/relations/?anchor=host&amp;host=' + encodeURIComponent(host) + '&amp;view=table#explorer';
  }
  function bindModalLinks() {
    if (!modalEl) return;
    Array.prototype.forEach.call(modalEl.querySelectorAll('button.vlink'), function (b) {
      b.addEventListener('click', function () {
        virusModal(b.getAttribute('data-host'), b.getAttribute('data-virus'),
                   b.getAttribute('data-litname') || '');
      });
    });
    Array.prototype.forEach.call(modalEl.querySelectorAll('button.mback'), function (b) {
      b.addEventListener('click', function () { hostVirusListModal(b.getAttribute('data-host')); });
    });
  }

  /* 文献证据弹窗：LIT-AUDIT 句级证据 + 文献 DOI 记录，两类一起看（2026-11-25 合并） */
  function hostEvidenceModal(hostName) {
    var r = rowByName(hostName);
    var ev = r && r.ev;
    var agg = r && r.lita;
    var lit = (state.hl && state.hl[litNorm(hostName)]) || [];
    if (!ev && !lit.length && !agg) return;

    var litHtml = '';
    if (lit.length || agg) {
      /* 汇总句按语序整体取词：中文「汇总：N 条…」，英文「Summary: N …」 */
      var aggLine = agg
        ? T('Summary: ', '汇总：') + '<b>' + num(agg.n_edges) + '</b>'
          + T(' host-association evidence records · ', ' 条宿主关联证据 · ')
          + '<b>' + num(agg.n_pairs) + '</b>' + T(' virus×host pairs', ' 个病毒×宿主对')
          + (agg.novel_pairs
              ? T(' · ', ' · ') + '<b>' + num(agg.novel_pairs) + '</b>' + T(' new pairs', ' 个新对')
              : '')
          + T('. ', '。')
        : '';
      litHtml = '<div class="msec">'
        + T('LIT-AUDIT literature evidence', 'LIT-AUDIT 文献证据') + '</div>'
        + '<div class="msub" style="margin:0 0 6px">'
        + aggLine
        + T('Sentence-level detail: ', '句级明细：本宿主 ') + '<b>' + num(lit.length) + '</b>'
        + T(' sentences for this host (600 evidence-gated sentences in the full database).',
            ' 条（全库 600 条经过证据门控的句子）。') + '</div>';
      if (lit.length) {
        var lrows = lit.slice().sort(function (a, b) {
          return String(a.virus || '').localeCompare(String(b.virus || ''));
        }).map(function (e) {
          var ref = e.doi ? doiLink(e.doi)
            : (e.pmid ? '<a href="https://pubmed.ncbi.nlm.nih.gov/' + encodeURIComponent(e.pmid)
              + '/" target="_blank" rel="noopener">PMID ' + esc(e.pmid) + '</a>' : '<span class="dash">—</span>');
          return '<tr><td><b>' + esc(e.virus || '—') + '</b></td>'
            + '<td class="dim">' + esc(e.host_latin || e.host_common || '—') + '</td>'
            + '<td class="dim">' + esc(e.evidence_class || '') + '</td>'
            + '<td>' + esc(e.sentence || '') + '</td>'
            + '<td>' + ref + '</td></tr>';
        }).join('');
        litHtml += '<div class="mscroll" style="max-height:30vh"><table class="mtab"><thead><tr>'
          + '<th>' + T('Virus', '病毒') + '</th><th>' + T('Host', '寄主') + '</th>'
          + '<th>' + T('Evidence', '证据类型') + '</th><th>' + T('Sentence', '原文句') + '</th>'
          + '<th>DOI</th>'
          + '</tr></thead><tbody>' + lrows + '</tbody></table></div>';
      }
    }

    var evHtml = '';
    if (ev) {
      var items = (ev.items || []).slice().sort(function (a, b) {
        return String(a.vc || a.v || '').localeCompare(String(b.vc || b.v || '')) ||
               String(a.vec || '').localeCompare(String(b.vec || ''));
      });
      var rows = items.map(function (it) {
        var name = it.vc || it.v || '—';
        var dois = it.dois || [];
        var doi = dois.length
          ? doiLink(dois[0]) + (dois.length > 1 ? ' <span class="dim">+' + (dois.length - 1) + '</span>' : '')
          : '<span class="dash">—</span>';
        return '<tr><td><button type="button" class="vlink" data-host="' + esc(hostName)
          + '" data-virus="' + esc(name) + '" data-litname="' + esc(it.v || '') + '">' + esc(name) + '</button>'
          + (it.vc ? '' : ' <span class="src lit">' + T('unmapped', '未归一') + '</span>') + '</td>'
          + '<td class="dim">' + esc(it.vec || '—') + '</td>'
          + '<td>' + doi + '</td><td class="dim">' + esc(it.y || '') + '</td></tr>';
      }).join('');
      evHtml = '<div class="msec">' + T('Literature DOI records', '文献 DOI 记录') + '</div>'
        + '<div class="msub" style="margin:0 0 6px"><b>' + num(ev.n) + '</b>'
        + T(' records · ', ' 条 · ') + '<b>' + num(ev.nv) + '</b>' + T(' viruses · ', ' 病毒 · ')
        + '<b>' + num(ev.nvec) + '</b>'
        + T(' vectors · different definition from the GenBank host layer',
            ' 媒介 · 与 GenBank 宿主层口径不同') + '</div>'
        + '<div class="mscroll"><table class="mtab"><thead><tr><th>' + T('Virus', '病毒') + '</th>'
        + '<th>' + T('Vector', '媒介') + '</th>'
        + '<th>DOI</th><th>' + T('Year', '年份') + '</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
    }

    modalState = { kind: 'evidence', args: [hostName] };
    openModal('<div class="mh">' + T('Literature evidence · ', '文献证据 · ') + esc(hostName) + '</div>'
      + '<div class="msub">' + T('LIT-AUDIT sentences ', 'LIT-AUDIT 句级 ') + '<b>' + num(lit.length) + '</b>'
      + T(' · literature DOI records ', ' 条 · 文献 DOI 记录 ') + '<b>' + num(ev ? ev.n : 0) + '</b>'
      + T('', ' 条') + '</div>'
      + litHtml + evHtml
      + '<div class="macts"><a href="' + explorerAll(hostName) + '" target="_top">'
      + T('Open all in evidence search →', '在证据检索中打开全部 →') + '</a></div>');
  }

  /* 病毒清单弹窗：GenBank 病毒 + 文献补充（GenBank 未收录的） */
  function hostVirusListModal(hostName) {
    var r = rowByName(hostName);
    if (!r) return;
    var ev = r.ev || null;
    var gb = (r.viruses || r.examples || []).slice().sort(function (a, b) { return a.localeCompare(b); });
    var extras = ((ev && ev.extra) || []).slice().sort(function (a, b) { return a.localeCompare(b); });
    function row(v, lit) {
      var b = bvLookup(ev, v);
      return '<tr' + (lit ? ' class="extrarow"' : '') + '><td><button type="button" class="vlink" data-host="'
        + esc(hostName) + '" data-virus="' + esc(v) + '">' + esc(v) + '</button></td>'
        + '<td>' + (lit ? '<span class="src lit">' + T('literature only', '仅文献') + '</span>'
                        : '<span class="src gb">GenBank</span>')
        + (b ? ' <span class="srclit">' + T('literature ', '文献 ') + b.n + '</span>' : '') + '</td></tr>';
    }
    modalState = { kind: 'list', args: [hostName] };
    openModal('<div class="mh">' + T('Virus list · ', '病毒清单 · ') + esc(hostName) + '</div>'
      + '<div class="msub">GenBank <b>' + num(gb.length) + '</b>'
      + T(' · literature supplement ', ' · 文献补充 ') + '<b>' + num(extras.length) + '</b>'
      + T(' · total ', ' · 合计 ') + '<b>' + num(gb.length + extras.length) + '</b></div>'
      + '<div class="mscroll"><table class="mtab"><thead><tr><th>' + T('Virus', '病毒') + '</th>'
      + '<th>' + T('Source / literature record', '来源 / 文献记录') + '</th></tr></thead><tbody>'
      + (extras.length
        ? '<tr class="msec"><td colspan="2">'
          + T('Literature supplement — not in the GenBank host layer (' + num(extras.length) + ')',
              '文献补充 · GenBank 宿主层未收录（' + num(extras.length) + '）') + '</td></tr>'
          + extras.map(function (v) { return row(v, true); }).join('')
        : '')
      + '<tr class="msec"><td colspan="2">'
      + T('GenBank host layer (' + num(gb.length) + ')',
          'GenBank 宿主层（' + num(gb.length) + '）') + '</td></tr>'
      + gb.map(function (v) { return row(v, false); }).join('')
      + '</tbody></table></div>'
      + '<div class="macts"><a href="/relations/?host=' + encodeURIComponent(hostName)
      + '#vector" target="_blank">'
      + T('Look up curated records in the relations table →', '在关系主表查 curated 记录 →') + '</a>'
      + '<a href="' + explorerAll(hostName) + '" target="_top">'
      + T('Open in evidence search →', '在证据检索中打开 →') + '</a></div>');
  }

  /* 单个病毒弹窗：GenBank 有无、科/检疫、该宿主上的文献 DOI */
  function virusModal(hostName, virusName, rawName) {
    var r = rowByName(hostName);
    var ev = r && r.ev;
    var p = state.vp && state.vp.v && state.vp.v[virusName];
    var inGb = !!(r && (r.viruses || []).indexOf(virusName) >= 0);
    var b = bvLookup(ev, virusName) || (rawName ? bvLookup(ev, rawName) : null);
    var rel = ((ev && ev.items) || []).filter(function (it) {
      return (it.vc || it.v) === virusName || (rawName && it.v === rawName);
    });
    var vecs = [];
    rel.forEach(function (it) { if (it.vec && vecs.indexOf(it.vec) < 0) vecs.push(it.vec); });
    var dois = b && b.dois ? b.dois : [];
    if (!dois.length) rel.forEach(function (it) { (it.dois || []).forEach(function (d) { if (dois.indexOf(d) < 0) dois.push(d); }); });
    var fam = p && p.f ? p.f : '—';
    var q = p && p.q
      ? '<span class="qbadge q-' + esc(p.q) + '">' + p.q.toUpperCase() + (p.qj ? ' · ' + p.qj : '') + '</span>'
      : '<span class="dash">—</span>';
    var html = '<button type="button" class="mback" data-host="' + esc(hostName) + '">← '
      + T('Back to ', '返回 ') + esc(hostName) + T(' list', ' 清单') + '</button>'
      + '<div class="mh">' + esc(virusName) + '</div>'
      + '<div class="msub">' + esc(hostName) + ' · '
      + (inGb ? '<span class="src gb">' + T('in GenBank', 'GenBank 已收录') + '</span>'
              : '<span class="src lit">' + T('literature only', '仅文献补充') + '</span>')
      + '</div>'
      + '<div class="mgrid"><div><b>' + T('Family', '科') + '</b>' + esc(fam) + '</div>'
      + '<div><b>' + T('Regulatory', '检疫') + '</b>' + q + '</div>'
      + '<div><b>' + T('Literature', '文献') + '</b>'
      + (dois.length ? num(dois.length) + ' DOI' : '—') + '</div></div>';
    if (vecs.length) html += '<div class="mnote">' + T('Vectors: ', '媒介：')
      + vecs.map(esc).join(' · ') + '</div>';
    html += '<h4>' + T('Literature evidence', '文献证据')
      + (dois.length ? ' · ' + num(dois.length) + ' DOI' : '') + '</h4>'
      + (dois.length
        ? '<div class="mdl">' + dois.map(function (d) { return '<div>· ' + doiLink(d) + '</div>'; }).join('') + '</div>'
        : '<p class="mnote">' + T('No literature record for this virus on this host.',
                                   '没有该病毒在该宿主上的文献记录。') + '</p>')
      + '<div class="macts"><a href="/viruspage/?q=' + encodeURIComponent(virusName) + '" target="_blank" rel="noopener">'
      + T('Open virus page →', '打开病毒页 →') + '</a>'
      + ' <a href="' + explorerAll(hostName) + '" target="_top">'
      + T('View this host in evidence search →', '在证据检索中查看该宿主 →') + '</a></div>';
    modalState = { kind: 'virus', args: [hostName, virusName, rawName] };
    openModal(html);
  }

  function render() {
    applyTreeSel();
    var hits = virusHits(state.q);
    renderVirusHits(hits);
    var list = filtered(hits);
    var pages = Math.max(1, Math.ceil(list.length / state.ps));
    if (state.page > pages) state.page = pages;
    if (state.page < 1) state.page = 1;
    var start = (state.page - 1) * state.ps;
    var slice = list.slice(start, start + state.ps);
    var linkSum = list.reduce(function (s, r) { return s + r.virus_count; }, 0);

    $('cnt').innerHTML = '<b>' + num(list.length) + '</b>' + T(' hosts · ', ' 个寄主 · ')
      + '<b>' + num(linkSum) + '</b>' + T(' virus links', ' 个病毒关联')
      + (state.virus ? ' <span class="vfilter">' + T('Virus = ', '病毒 = ')
          + '<b>' + esc(state.virus) + '</b>'
          + ' <button type="button" id="vclear">' + T('Clear ×', '清除 ×') + '</button></span>' : '')
      + (list.length !== state.rows.length && !state.virus
          ? T(' <span style="color:#8a99a8">(of ' + num(state.rows.length) + ' total)</span>',
              '<span style="color:#8a99a8">（共 ' + num(state.rows.length) + ' 个）</span>') : '');

    var body = slice.map(function (r, i) {
      var ev = r.ev || null;
      var extraN = ev && ev.extra ? ev.extra.length : 0;
      return '<tr>'
        + '<td class="idx">' + (start + i + 1) + '</td>'
        + '<td class="hn"><a href="' + (state.slugs[r.name]
            ? '/relations/host/' + encodeURIComponent(state.slugs[r.name]) + '/'
            : '/photos/?host=' + encodeURIComponent(r.name)) + '">' + esc(r.name) + '</a>'
          + (state.slugs[r.name]
            ? ' <a class="cam" href="/photos/?host=' + encodeURIComponent(r.name) + '" title="'
              + T('Symptom photos', '症状照片') + '">📷</a>'
            : '') + '</td>'
        + '<td>' + esc(r.family) + '</td>'
        + '<td class="grp">' + esc(r.group === 'Cultivated' ? (r.group + ' · ' + r.cat) : r.group) + '</td>'
        + '<td class="vc"><button type="button" class="vcount" data-host="' + esc(r.name)
        + '" title="' + T('GenBank ' + num(r.virus_count)
            + (extraN ? ' + literature ' + num(extraN) : '')
            + ' = ' + num(r.virus_count + extraN) + '; click for the full virus list',
            'GenBank ' + num(r.virus_count)
            + (extraN ? ' + 文献补充 ' + num(extraN) : '')
            + ' = ' + num(r.virus_count + extraN) + '；点击弹窗看全部病毒') + '">'
        + num(r.virus_count + extraN) + '</button>'
        + ((state.vp && state.vp.h && state.vp.h[r.name] && state.vp.h[r.name].nq)
            ? '<span class="qmini" title="' + T('quarantine / regulated viruses',
                                                '其中检疫/管制病毒数') + '">Q'
              + state.vp.h[r.name].nq + '</span>'
            : '')
        + (extraN ? '<span class="vplus" title="' + T('of which ' + num(extraN)
              + ' are literature-only (not in GenBank)', '其中 ' + num(extraN)
              + ' 种来自文献补充（GenBank 未收录）') + '">+' + num(extraN) + '</span>' : '')
        + '</td>'
        + '<td class="evc">' + (function () {
          var lit = (state.hl && state.hl[litNorm(r.name)]) || [];
          var has = ev || lit.length || (r.lita && r.lita.n_edges);
          if (!has) return '<span class="dash">—</span>';
          var tip = T('Literature DOI ' + num(ev ? ev.n : 0)
              + ' · LIT-AUDIT sentence-level evidence ' + num(lit.length)
              + (r.lita ? ' · LIT-AUDIT summary ' + num(r.lita.n_edges) + ' edges / '
                + num(r.lita.n_pairs) + ' pairs' : '')
              + '; click for a modal with both evidence types',
              '文献 DOI ' + num(ev ? ev.n : 0) + ' 条 · LIT-AUDIT 句级证据 '
              + num(lit.length) + ' 条'
              + (r.lita ? ' · LIT-AUDIT 汇总 ' + num(r.lita.n_edges) + ' 条边 / '
                + num(r.lita.n_pairs) + ' 对' : '')
              + '；点击弹窗查看两类证据');
          var badge = lit.length
            ? '<span class="litbadge">LIT ' + num(lit.length) + '</span>'
            : (r.lita && r.lita.n_edges ? '<span class="litbadge">LIT ' + num(r.lita.n_edges) + '</span>' : '');
          return '<button type="button" class="evbtn" data-evhost="' + esc(r.name)
            + '" title="' + tip + '">' + num(ev ? ev.n : 0) + badge + '</button>';
        })() + '</td>'
        + '</tr>';
    }).join('');
    if (!slice.length) {
      body = '<tr><td colspan="7" style="text-align:center;color:#8a99a8;padding:24px">'
        + T('No hosts match this filter.', '没有符合条件的寄主。') + '</td></tr>';
    }
    $('tbody').innerHTML = body;

    /* 2026-11-24: 点击一律弹窗，不再展开表格行 / 改变页面高度。 */
    Array.prototype.forEach.call($('tbody').querySelectorAll('button.vcount'), function (b) {
      b.addEventListener('click', function () { hostVirusListModal(b.getAttribute('data-host')); });
    });
    Array.prototype.forEach.call($('tbody').querySelectorAll('button.evbtn'), function (b) {
      b.addEventListener('click', function () { hostEvidenceModal(b.getAttribute('data-evhost')); });
    });
    var vc = $('vclear');
    if (vc) vc.addEventListener('click', function () { state.virus = ''; state.page = 1; render(); });

    var pager = $('pager');
    if (pages <= 1) { pager.innerHTML = ''; return; }
    pager.innerHTML =
      '<button id="pg-prev"' + (state.page <= 1 ? ' disabled' : '') + '>'
      + T('‹ Prev', '‹ 上一页') + '</button>'
      + '<span>' + T('Page ', '第 ') + state.page + ' / ' + pages
      + T(' · ', ' 页 · ') + num(list.length) + T(' rows', ' 行') + '</span>'
      + '<button id="pg-next"' + (state.page >= pages ? ' disabled' : '') + '>'
      + T('Next ›', '下一页 ›') + '</button>';
    $('pg-prev').addEventListener('click', function () { state.page--; render(); });
    $('pg-next').addEventListener('click', function () { state.page++; render(); });
  }

  /* 反向检索：输入病毒名时列出匹配的病毒（带宿主数），点击即用该病毒筛选下方宿主表。 */
  function renderVirusHits(hits) {
    var box = $('vhits');
    if (!box) return;
    if (!hits.length) { box.hidden = true; box.innerHTML = ''; return; }
    box.hidden = false;
    var shown = hits.slice(0, 20);
    box.innerHTML = '<div class="vh-head">'
      + T('<b>' + num(hits.length) + '</b> virus names match — click to filter hosts',
          '<b>' + num(hits.length) + '</b> 个病毒名匹配 · 点击按病毒筛选宿主表') + '</div>'
      + shown.map(function (e) {
          return '<button type="button" class="vh" data-virus="' + esc(e.name) + '">'
            + esc(e.name) + ' <span>' + num(e.hosts.length) + T(' hosts', ' 个寄主')
            + '</span></button>';
        }).join('')
      + (hits.length > shown.length
          ? '<div class="vh-more">'
            + T('Showing 20 of ' + num(hits.length) + ' — keep typing to narrow down',
                '仅列前 20 个（共 ' + num(hits.length) + '），继续输入可缩小范围')
            + '</div>' : '');
    Array.prototype.forEach.call(box.querySelectorAll('button.vh'), function (b) {
      b.addEventListener('click', function () {
        state.virus = b.getAttribute('data-virus');
        /* 把搜索框里的病毒名收走：筛选已由 state.virus 承担，否则 q 会继续
           按宿主文本过滤，把该病毒的宿主全部滤掉（点击后 0 行的原因）。 */
        state.q = '';
        var qi = $('q');
        if (qi) qi.value = '';
        state.page = 1;
        syncURL();
        render();
      });
    });
  }

  function load() {
    Promise.all([
      fetch('/data/host_tree.json', { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      }),
      fetch('/data/litmin_supplement_host.json', { cache: 'no-cache' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; }),
      /* 实体页 slug 表（build_entity_pages.py 生成）：宿主名 → /relations/host/<slug>/ */
      fetch('/relations/entity_index.json', { cache: 'no-cache' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; }),
      /* 俗名/缩写 → ICTV 名（可选：旧部署没有该文件时搜索退化为纯名称匹配） */
      fetch('/data/virus_aliases.json', { cache: 'no-cache' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; }),
      /* 病毒画像（科属 / 检疫 / 作物宿主），用于展开后的病毒表与「检疫」标记 */
      fetch('/data/virus_profile_compact.json', { cache: 'no-cache' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; }),
      /* 文献证据覆盖层（4,283 条审计记录，按宿主/病毒聚合，带 DOI）。
         可选：旧部署没有该文件时整块静默隐藏。 */
      fetch('/data/relation_evidence.json', { cache: 'no-cache' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; }),
      /* LIT-AUDIT 句级证据（与 /litmin/ 同一份，600 条经过门控的句子） */
      fetch('/data/host_literature.json', { cache: 'no-cache' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; })
    ]).then(function (res) {
      state.data = res[0];
      state.lita = (res[1] && res[1].by_host) || {};
      state.slugs = (res[2] && res[2].host) || {};
      state.ev = res[5] || { hosts: {}, viruses: {} };
      state.hl = {};
      ((res[6] && res[6].edges) || []).forEach(function (e) {
        var k = litNorm(e.host_latin || e.host_common || '');
        if (!k) return;
        (state.hl[k] = state.hl[k] || []).push(e);
      });
      flatten();
      buildVirusIndex();
      buildTaxonTree();
      state.aliasByCanon = buildAliasIndex(res[3]);
      state.vp = res[4] || null;
      state.rows.forEach(function (row) {
        row.lita = state.lita[litNorm(row.name)] || null;
        row.ev = (state.ev.hosts || {})[row.name] || null;
      });
      init();
    }).catch(function (err) {
      state.errMsg = String(err && err.message ? err.message : err);
      $('err').hidden = false;
      $('err').textContent = T('Failed to load host tree: ', '宿主树加载失败：') + state.errMsg;
    });
  }

  /* ── 语言切换 ──────────────────────────────────────────────────────
   * docs/i18n.js 的 setLang() 先 apply() 再调用 window.PVDB_onLangChange(L)。
   * 钩子是单槽：保存已挂的前一个钩子并转发，避免覆盖 site-nav / 其他模块。
   * 重绘只依赖 state（q / group / cat / fam / taxon / virus / page /
   * topen 展开状态），因此幂等且不会重置用户的筛选与树展开。
   * 数据未到时不重绘：此时 DOM 里仍是 index.html 的 data-i18n 占位文案。 */
  function rerenderForLang() {
    if (state.errMsg) {
      $('err').hidden = false;
      $('err').textContent = T('Failed to load host tree: ', '宿主树加载失败：') + state.errMsg;
    }
    if (!state.data) return;
    renderKPIs();
    renderFacetOpts();
    renderTopFamilies();
    renderTree();
    render();
    syncModalChrome();
    rerenderModal();
  }

  /* 弹窗开着时按上次参数重画，保留滚动位置（无法重画时保持原样） */
  function rerenderModal() {
    if (!modalEl || modalEl.hidden || !modalState) return;
    var body = modalEl.querySelector('.hmodal-body');
    var st = body ? body.scrollTop : 0;
    if (modalState.kind === 'evidence') hostEvidenceModal(modalState.args[0]);
    else if (modalState.kind === 'list') hostVirusListModal(modalState.args[0]);
    else if (modalState.kind === 'virus') virusModal(modalState.args[0], modalState.args[1], modalState.args[2]);
    body = modalEl.querySelector('.hmodal-body');
    if (body) body.scrollTop = st;
  }

  (function () {
    var prev = window.PVDB_onLangChange;
    window.PVDB_onLangChange = function (L) {
      if (typeof prev === 'function') { try { prev(L); } catch (e) {} }
      try { rerenderForLang(); } catch (e) {}
    };
  })();

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
