/* Reference taxonomy sidebar for /reference/segmented.html and
 * /reference/nonsegmented.html.
 *
 * Default view mirrors the ZOVER-style "realm -> family" compact tree; the
 * Full lineage toggle exposes kingdom/phylum/class/order. From a family the
 * tree drills down to its genera and from a genus to its species, so the
 * sidebar reads family -> genus -> species on both pages. Species rows are
 * rendered lazily (only when their parent is expanded) because the JSON holds
 * ~5,100 species and eagerly building every row would stall the sidebar.
 * Clicking a node filters the existing DataTable through
 * window.setRefTaxonFilter().
 *
 * Page scoping (2026-11-24): the JSON stores plant-scope counts for the whole
 * database (5,095 species). The segmented page only carries ~1.5k of them and
 * the non-segmented page ~3.9k, but the sidebar used to show the global tree
 * on both pages, so the two pages looked identical. table.js now calls
 * PVDBTaxonomy.setScope() with the species present in the page's table and
 * every node count is recomputed from that set; nodes with no in-page species
 * are pruned. Species in the table but absent from ICTV MSL41 are collected
 * under a synthetic "Not in taxonomy tree" root so the numbers reconcile.
 *
 * This is ICTV MSL41 taxonomy, not a phylogeny. The footer says so on purpose.
 */
(function () {
  'use strict';

  var DATA_URL = '/data/reference_taxonomy.json';
  var RANK_LABEL = {
    realm: 'realm', kingdom: 'kingdom', phylum: 'phylum', class: 'class',
    order: 'order', family: 'family', genus: 'genus', species: 'species',
    unassigned: 'unassigned', unplaced: 'unplaced'
  };

  var state = {
    data: null,
    mode: 'compact',
    activeKey: '',
    query: '',
    open: {},
    /* {species: Set of normalised names, display: Map norm -> display name} */
    scope: null,
    unmatchedNode: null
  };

  function T(en, zh) {
    try { return (window.PVDB_i18n && window.PVDB_i18n.lang() === 'zh') ? zh : en; }
    catch (e) { return en; }
  }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function norm(value) {
    return String(value == null ? '' : value).toLowerCase()
      .normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-z0-9]+/g, ' ').trim();
  }

  function displayName(node) {
    if (!node.label_en) return node.name;
    return T(node.label_en, node.label_zh || node.label_en);
  }

  function keyFor(node, parentKey) {
    return (parentKey ? parentKey + '/' : '') + node.rank + ':' + node.name;
  }

  function prepare(nodes, parentKey, path) {
    (nodes || []).forEach(function (node) {
      node._key = keyFor(node, parentKey);
      node._path = (path || []).concat([node]);
      node._species = null;
      prepare(node.children, node._key, node._path);
    });
  }

  function collect(node) {
    if (node._scopeSpecies) return node._scopeSpecies;
    if (node._species) return node._species;
    var out = (node.species || []).slice();
    (node.children || []).forEach(function (child) {
      out = out.concat(collect(child));
    });
    node._species = out;
    return out;
  }

  function nodeCount(node) {
    if (state.scope) return node._scopeCount || 0;
    return node.count || 0;
  }

  function scopedFamilies(node, out) {
    (node.children || []).forEach(function (child) {
      if (child.rank === 'family') {
        if (!state.scope || nodeCount(child) > 0) out.push(child);
      } else {
        scopedFamilies(child, out);
      }
    });
    return out;
  }

  function compactFamilies(root) {
    return scopedFamilies(root, []);
  }

  function visibleChildren(node) {
    var kids;
    if (node.rank === 'unplaced') return [];
    if (state.mode === 'full') {
      kids = node.children || [];
    } else if (node.rank === 'realm' || node.rank === 'unassigned') {
      var families = compactFamilies(node);
      kids = families.length ? families : (node.children || []);
    } else if (node.rank === 'family') {
      /* Compact mode skips kingdom/phylum/class/order but a family still
       * drills down to its genera (and a genus to its species). */
      kids = node.children || [];
    } else {
      kids = [];
    }
    if (state.scope) {
      kids = kids.filter(function (child) { return nodeCount(child) > 0; });
    }
    return kids;
  }

  /* Species that belong to this node itself, not to its subtree. Genus nodes
   * carry a `species` array; the synthetic "Not in taxonomy tree" node (rank
   * unplaced) keeps its names in _scopeSpecies because it is built at render
   * time. Other nodes' _scopeSpecies is the subtree aggregate and must not be
   * mistaken for direct children. */
  function ownSpecies(node) {
    if (node.rank === 'unplaced' && node._scopeSpecies && !(node.species && node.species.length)) {
      return node._scopeSpecies;
    }
    var list = node.species || [];
    if (!state.scope) return list;
    var set = state.scope.species;
    return list.filter(function (name) { return set.has(norm(name)); });
  }

  function speciesEntry(parent, name) {
    return {
      rank: 'species',
      name: name,
      count: 1,
      _scopeCount: 1,
      _key: parent._key + '/species:' + name,
      _species: [name]
    };
  }

  /* Taxonomy children plus the leaf species array rendered as child rows. */
  function childEntries(node) {
    var entries = visibleChildren(node).slice();
    ownSpecies(node).forEach(function (name) {
      entries.push(speciesEntry(node, name));
    });
    return entries;
  }

  function nameMatches(node, query) {
    if (!query) return false;
    return norm(node.name + ' ' + (node.label_en || '') + ' ' + (node.label_zh || ''))
      .indexOf(query) !== -1;
  }

  function nodeMatches(node, query) {
    if (state.scope && nodeCount(node) === 0) return false;
    if (!query) return true;
    if (nameMatches(node, query)) return true;
    if (ownSpecies(node).some(function (name) {
      return norm(name).indexOf(query) !== -1;
    })) return true;
    return (node.children || []).some(function (child) {
      return nodeMatches(child, query);
    });
  }

  /* Fill a node's .rt-children box on demand. Eagerly walking the whole tree
   * would build ~5,100 species rows plus their highlights during first paint,
   * so children are only created when a node is expanded or a search needs to
   * reveal a matching descendant. */
  function fillChildren(node, box, depth) {
    var query = norm(state.query);
    var showAll = nameMatches(node, query);
    childEntries(node).forEach(function (entry) {
      if (query && !showAll && !nodeMatches(entry, query)) return;
      box.appendChild(renderNode(entry, depth + 1));
    });
  }

  function renderNode(node, depth) {
    var isLeaf = !childEntries(node).length;
    var div = document.createElement('div');
    div.className = 'rt-node' + (isLeaf ? ' leaf' : '') +
      (state.open[node._key] ? ' open' : '');
    div.dataset.key = node._key;
    div.dataset.rank = node.rank;

    var count = nodeCount(node);
    var isSpecies = node.rank === 'species';
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'rt-row' + (state.activeKey === node._key ? ' active' : '');
    button.title = isSpecies
      ? T('Filter table to this species', '筛选到该物种')
      : (node.note ? node.note + ' · ' : '') +
        count.toLocaleString() + T(' species', ' 个物种');
    button.innerHTML =
      '<span class="rt-chev">&#9656;</span>' +
      '<span class="rt-rank">' + esc(RANK_LABEL[node.rank] || node.rank) + '</span>' +
      '<span class="rt-name">' + esc(displayName(node)) + '</span>' +
      (isSpecies ? '' : '<span class="rt-count">' + count.toLocaleString() + '</span>');

    if (node.rank === 'family' || node.rank === 'genus') {
      var taxa = document.createElement('span');
      taxa.className = 'rt-taxa';
      taxa.textContent = '↗';
      taxa.title = T('Open family/genus knowledge page', '打开科/属知识页');
      taxa.setAttribute('role', 'link');
      taxa.setAttribute('tabindex', '0');
      var openTaxa = function (ev) {
        ev.stopPropagation();
        var slug = norm(node.name).replace(/\s+/g, '-');
        window.open('/taxa/#' + node.rank + '/' + slug, '_blank');
      };
      taxa.addEventListener('click', openTaxa);
      taxa.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') openTaxa(ev);
      });
      var countEl = button.querySelector('.rt-count');
      button.insertBefore(taxa, countEl || null);
    }

    var box = null;
    var ensureChildren = function () {
      if (!box || box.childElementCount) return;
      fillChildren(node, box, depth);
    };

    button.addEventListener('click', function (event) {
      if (event.target && event.target.classList &&
          event.target.classList.contains('rt-chev')) {
        if (!isLeaf) {
          var open = !div.classList.contains('open');
          div.classList.toggle('open', open);
          state.open[node._key] = open;
          if (open) ensureChildren();
        }
        return;
      }
      selectNode(node);
      if (!isLeaf) {
        state.open[node._key] = true;
        div.classList.add('open');
        ensureChildren();
      }
    });
    div.appendChild(button);

    if (!isLeaf) {
      box = document.createElement('div');
      box.className = 'rt-children';
      div.appendChild(box);
      /* A search opens the path down to every match so hits are visible. */
      if (!div.classList.contains('open') && state.query && nodeMatches(node, norm(state.query))) {
        div.classList.add('open');
      }
      if (div.classList.contains('open')) ensureChildren();
    }
    return div;
  }

  function selectNode(node) {
    state.activeKey = node._key;
    if (typeof window.setRefTaxonFilter === 'function') {
      window.setRefTaxonFilter(collect(node), node.name);
    }
    document.querySelectorAll('#refTaxTree .rt-row.active').forEach(function (el) {
      el.classList.remove('active');
    });
    var row = document.querySelector(
      '#refTaxTree .rt-node[data-key="' + String(node._key).replace(/"/g, '\\"') + '"] > .rt-row');
    if (row) row.classList.add('active');
    closeMobile();
  }

  function clearActive() {
    state.activeKey = '';
    document.querySelectorAll('#refTaxTree .rt-row.active').forEach(function (el) {
      el.classList.remove('active');
    });
  }

  function reset() {
    clearActive();
    if (typeof window.setRefTaxonFilter === 'function') window.setRefTaxonFilter(null, '');
  }

  /* ── page scoping ─────────────────────────────────────────────────── */

  function scopeSpecies(node, set, seen) {
    var own = (node.species || []).filter(function (name) {
      var k = norm(name);
      if (!set.has(k)) return false;
      seen.add(k);
      return true;
    });
    var out = own;
    (node.children || []).forEach(function (child) {
      out = out.concat(scopeSpecies(child, set, seen));
    });
    node._scopeSpecies = out;
    node._scopeCount = out.length;
    return out;
  }

  function applyScope() {
    if (!state.data) return;
    state.unmatchedNode = null;
    if (!state.scope) {
      renderMeta();
      render();
      return;
    }

    var set = state.scope.species;
    var seen = new Set();
    (state.data.roots || []).forEach(function (root) {
      scopeSpecies(root, set, seen);
    });

    var missing = [];
    set.forEach(function (k) {
      if (seen.has(k)) return;
      missing.push((state.scope.display && state.scope.display.get(k)) || k);
    });
    missing.sort(function (a, b) { return a.localeCompare(b); });

    if (missing.length) {
      var node = {
        rank: 'unplaced',
        name: 'Not in taxonomy tree',
        label_en: 'Not in taxonomy tree',
        label_zh: '未收录分类树',
        note: T(
          'Species with sequences in this page but no ICTV MSL41 placement in the local crosswalk.',
          '本页有序列，但本地物种对照表里没有 ICTV MSL41 分类位置的物种。'),
        count: missing.length,
        _scopeCount: missing.length,
        _scopeSpecies: missing,
        _key: 'unplaced:not-in-tree'
      };
      state.unmatchedNode = node;
    }

    renderMeta();
    render();
  }

  function setScope(scope) {
    state.scope = (scope && scope.species && scope.species.size) ? scope : null;
    applyScope();
  }

  function renderMeta() {
    var modeButton = document.getElementById('refTaxMode');
    if (modeButton) {
      modeButton.textContent = state.mode === 'compact'
        ? T('Full lineage', '完整层级')
        : T('Compact', '简洁');
    }
    var sub = document.getElementById('refTaxSub');
    if (sub) {
      var total = state.scope
        ? state.scope.species.size
        : (state.data && state.data.counts ? state.data.counts.species : 0);
      sub.textContent = total.toLocaleString() +
        T(' species · this page · ICTV MSL41', ' 种 · 本页 · ICTV MSL41');
    }
    var foot = document.getElementById('refTaxFoot');
    if (foot && state.data) {
      var html = '<b>' +
        esc(T('ICTV taxonomy, not a phylogeny.', 'ICTV 分类，不是系统发育树。')) +
        '</b> ' + esc(T('Counts are species with records on this page.',
                       '计数为本页表格中出现的物种数。'));
      if (state.unmatchedNode) {
        html += ' ' + esc(T(
          state.unmatchedNode.count.toLocaleString() +
            ' species are not in the ICTV tree and sit under "Not in taxonomy tree".',
          state.unmatchedNode.count.toLocaleString() +
            ' 个物种未收录于分类树，归在「未收录分类树」下。'));
      }
      if (state.data.counts && state.data.counts.non_plant_excluded) {
        html += ' ' + esc(T('Non-plant entries excluded: ', '已排除非植物条目：')) +
          state.data.counts.non_plant_excluded;
      }
      foot.innerHTML = html;
    }
  }

  function render() {
    var host = document.getElementById('refTaxTree');
    if (!host) return;
    host.innerHTML = '';
    if (!state.data) {
      host.innerHTML = '<div class="ref-tree-loading">' +
        esc(T('Loading taxonomy…', '正在加载分类树…')) + '</div>';
      return;
    }

    var query = norm(state.query);
    var roots = (state.data.roots || []).filter(function (root) {
      return nodeMatches(root, query);
    });

    var total = state.scope
      ? state.scope.species.size
      : (state.data.counts.species || 0);

    var all = document.createElement('button');
    all.type = 'button';
    all.className = 'rt-all';
    all.innerHTML = '<span>' + esc(T('All plant viruses', '全部植物病毒')) + '</span>' +
      '<span class="rt-count">' + total.toLocaleString() + '</span>';
    all.addEventListener('click', reset);
    host.appendChild(all);

    if (!roots.length && !state.unmatchedNode) {
      var empty = document.createElement('div');
      empty.className = 'ref-tree-loading';
      empty.textContent = T('No matching taxon.', '没有匹配的分类。');
      host.appendChild(empty);
      return;
    }

    roots.forEach(function (root) {
      host.appendChild(renderNode(root, 0));
    });

    if (state.unmatchedNode) {
      if (!query || nodeMatches(state.unmatchedNode, query)) {
        host.appendChild(renderNode(state.unmatchedNode, 0));
      }
    }
  }

  function setMode(mode) {
    state.mode = mode;
    var button = document.getElementById('refTaxMode');
    if (button) {
      button.textContent = mode === 'compact'
        ? T('Full lineage', '完整层级')
        : T('Compact', '简洁');
    }
    render();
  }

  function openMobile() {
    var sidebar = document.getElementById('refTaxonomy');
    if (sidebar) sidebar.classList.add('open');
  }

  function closeMobile() {
    var sidebar = document.getElementById('refTaxonomy');
    if (sidebar) sidebar.classList.remove('open');
  }

  function init() {
    var tree = document.getElementById('refTaxTree');
    if (!tree) return;

    if (!document.getElementById('rt-taxa-style')) {
      var style = document.createElement('style');
      style.id = 'rt-taxa-style';
      style.textContent = '.rt-taxa{flex:0 0 auto;margin-left:2px;color:#2b5d86;font-size:10px;' +
        'line-height:1.4;cursor:pointer;border:1px solid #cfe0ee;border-radius:4px;padding:0 3px}' +
        '.rt-taxa:hover{background:#e8f2f9}.rt-taxa:focus{outline:2px solid #cfe0ee}';
      document.head.appendChild(style);
    }

    var search = document.getElementById('refTaxSearch');
    var modeButton = document.getElementById('refTaxMode');
    var closeButton = document.getElementById('refTaxClose');
    var toggle = document.getElementById('refTaxToggle');

    if (search) {
      // User-typed marker shared with /lib/autofill-guard.js: a bare email
      // without it is Chrome credential autofill, not a taxon query.
      ['keydown', 'paste', 'beforeinput'].forEach(function (ev) {
        search.addEventListener(ev, function () { search.dataset.pvdbTyped = '1'; }, { passive: true });
      });
      search.addEventListener('input', function () {
        var value = search.value.trim();
        if (/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value) && search.dataset.pvdbTyped !== '1') {
          search.value = '';
          state.query = '';
          render();
          return;
        }
        state.query = value;
        render();
      });
    }
    if (modeButton) {
      modeButton.addEventListener('click', function () {
        setMode(state.mode === 'compact' ? 'full' : 'compact');
      });
    }
    if (closeButton) closeButton.addEventListener('click', function () {
      if (window.matchMedia('(max-width: 900px)').matches) {
        closeMobile();
      } else {
        var shell = document.querySelector('.ref-shell');
        if (shell) shell.classList.add('ref-side-collapsed');
      }
    });
    if (toggle) toggle.addEventListener('click', function () {
      if (window.matchMedia('(max-width: 900px)').matches) {
        openMobile();
      } else {
        var shell = document.querySelector('.ref-shell');
        if (shell) shell.classList.remove('ref-side-collapsed');
      }
    });

    fetch(DATA_URL, { cache: 'no-cache' })
      .then(function (response) {
        if (!response.ok) throw new Error('HTTP ' + response.status);
        return response.json();
      })
      .then(function (data) {
        state.data = data;
        prepare(data.roots, '', []);
        (data.roots || []).forEach(function (root) {
          /* Open taxon roots so families are visible at a glance, but keep
           * species-list roots (e.g. "No family", hundreds of names) closed
           * so the first paint stays short. Use the structural children here,
           * not visibleChildren(): table.js may call setScope() before this
           * fetch resolves, and scope counts are still 0 at that point. */
          if ((root.children || []).length) state.open[root._key] = true;
        });
        applyScope();
      })
      .catch(function (error) {
        tree.innerHTML = '<div class="ref-tree-error">' +
          esc(T('Taxonomy tree unavailable: ', '分类树不可用：')) +
          esc(error.message) + '</div>';
      });
  }

  window.PVDBTaxonomy = {
    clearActive: clearActive,
    reset: reset,
    setScope: setScope,
    refresh: function () { applyScope(); }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
