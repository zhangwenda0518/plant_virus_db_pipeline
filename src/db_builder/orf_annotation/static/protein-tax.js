/* 参考蛋白页左侧分类树（科 -> 属 -> 种）。
 *
 * 页面是服务端分页/筛选，所以点击节点不改 DataTable，而是带
 * ?family= / ?genus= / ?species= 重新请求当前页；其他筛选（q / cls /
 * tier …）保留。树数据由 /api/taxonomy 提供（计数=蛋白条数），
 * 5,851 个种按展开的节点懒渲染，避免首屏塞进几百 KB DOM。 */
(function () {
  'use strict';

  var host = document.getElementById('protTaxTree');
  if (!host) return;

  var RANK_LABEL = { family: '科', genus: '属', species: '种' };

  var state = {
    data: null,
    query: '',
    open: {},
    activeFamily: host.getAttribute('data-active-family') || '',
    activeGenus: host.getAttribute('data-active-genus') || '',
    activeSpecies: host.getAttribute('data-active-species') || '',
    activeKey: ''
  };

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

  function fmt(n) {
    return Number(n || 0).toLocaleString();
  }

  function childNodes(node) {
    return node._children || [];
  }

  function prepare(data) {
    (data.families || []).forEach(function (fam) {
      fam.rank = 'family';
      fam.name = fam.n;
      fam._key = 'family:' + fam.n;
      (fam.g || []).forEach(function (gen) {
        gen.rank = 'genus';
        gen.name = gen.n;
        gen._key = fam._key + '/genus:' + gen.n;
        gen._family = fam;
        gen._children = (gen.sp || []).map(function (pair) {
          return {
            rank: 'species',
            name: pair[0],
            p: pair[1],
            s: 1,
            _key: gen._key + '/species:' + pair[0],
            _family: fam,
            _genus: gen
          };
        });
      });
      fam._children = fam.g || [];
    });
  }

  function findNode(list, name) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].name === name) return list[i];
    }
    return null;
  }

  /* 当前 URL 里的 family/genus/species 决定高亮节点和默认展开路径。
   * 只给 species（外部链接/收藏）时反向找到它所属的科和属。 */
  function resolveActive() {
    state.activeKey = '';
    if (!state.data) return;
    var fam = state.activeFamily
      ? findNode(state.data.families || [], state.activeFamily) : null;
    var gen = null;
    if (!fam && (state.activeGenus || state.activeSpecies)) {
      (state.data.families || []).some(function (candidate) {
        var found = state.activeGenus
          ? findNode(candidate._children, state.activeGenus) : null;
        if (!found && state.activeSpecies) {
          found = candidate._children.find(function (g) {
            return g._children.some(function (s) {
              return s.name === state.activeSpecies;
            });
          });
        }
        if (!found) return false;
        fam = candidate;
        gen = found;
        return true;
      });
    }
    if (!fam) return;
    state.open[fam._key] = true;
    state.activeKey = fam._key;
    if (state.activeGenus || state.activeSpecies) {
      gen = gen || (state.activeGenus
        ? findNode(fam._children, state.activeGenus) : null);
      if (!gen && state.activeSpecies) {
        gen = fam._children.find(function (g) {
          return g._children.some(function (s) {
            return s.name === state.activeSpecies;
          });
        });
      }
    }
    if (!gen) return;
    state.activeKey = gen._key;
    /* 只选了属时不要把该属几百个种全部铺开；只有选了种才展开到命中行。 */
    if (!state.activeSpecies) return;
    state.open[gen._key] = true;
    state.activeKey = gen._key + '/species:' + state.activeSpecies;
  }

  function nameMatches(node, query) {
    if (!query) return false;
    return norm(node.name).indexOf(query) !== -1;
  }

  function nodeMatches(node, query) {
    if (!query) return true;
    if (nameMatches(node, query)) return true;
    return childNodes(node).some(function (child) {
      return nodeMatches(child, query);
    });
  }

  function fillChildren(node, box, depth) {
    var query = norm(state.query);
    var showAll = nameMatches(node, query);
    childNodes(node).forEach(function (child) {
      if (query && !showAll && !nodeMatches(child, query)) return;
      box.appendChild(renderNode(child, depth + 1));
    });
  }

  function renderNode(node, depth) {
    var isLeaf = !childNodes(node).length;
    var div = document.createElement('div');
    div.className = 'rt-node' + (isLeaf ? ' leaf' : '') +
      (state.open[node._key] ? ' open' : '');
    div.dataset.key = node._key;
    div.dataset.rank = node.rank;

    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'rt-row' + (state.activeKey === node._key ? ' active' : '');
    button.title = fmt(node.p) + ' 条蛋白 · ' + fmt(node.s) + ' 个种';
    button.innerHTML =
      '<span class="rt-chev">&#9656;</span>' +
      '<span class="rt-rank">' + esc(RANK_LABEL[node.rank] || node.rank) + '</span>' +
      '<span class="rt-name">' + esc(node.name) + '</span>' +
      '<span class="rt-count">' + fmt(node.p) + '</span>';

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
      navigateFor(node);
    });
    div.appendChild(button);

    if (!isLeaf) {
      box = document.createElement('div');
      box.className = 'rt-children';
      div.appendChild(box);
      if (!div.classList.contains('open') && state.query &&
          nodeMatches(node, norm(state.query))) {
        div.classList.add('open');
      }
      if (div.classList.contains('open')) ensureChildren();
    }
    return div;
  }

  function navigateFor(node) {
    var params = {};
    if (node.rank === 'family') {
      params.family = node.name;
    } else if (node.rank === 'genus') {
      params.family = node._family.name;
      params.genus = node.name;
    } else {
      params.family = node._family.name;
      params.genus = node._genus.name;
      params.species = node.name;
    }
    apply(params);
  }

  function apply(params) {
    var url = new URL(window.location.href);
    ['family', 'genus', 'species', 'page'].forEach(function (key) {
      url.searchParams.delete(key);
    });
    /* 表单提交常留下 cls= / tier= 这类空参数，顺手清掉。 */
    Array.from(url.searchParams.keys()).forEach(function (key) {
      if (!url.searchParams.get(key)) url.searchParams.delete(key);
    });
    Object.keys(params).forEach(function (key) {
      if (params[key]) url.searchParams.set(key, params[key]);
      else url.searchParams.delete(key);
    });
    var qs = url.searchParams.toString();
    var hash = url.hash || (document.getElementById('proteins') ? '#proteins' : '');
    window.location.href = url.pathname + (qs ? '?' + qs : '') + hash;
  }

  function render() {
    host.innerHTML = '';

    var all = document.createElement('button');
    all.type = 'button';
    all.className = 'rt-all';
    all.innerHTML = '<span>全部参考蛋白</span>' +
      '<span class="rt-count">' + fmt(state.data ? state.data.total : 0) + '</span>';
    all.addEventListener('click', function () { apply({}); });
    host.appendChild(all);

    var query = norm(state.query);
    var families = (state.data.families || []).filter(function (fam) {
      return nodeMatches(fam, query);
    });
    if (!families.length) {
      var empty = document.createElement('div');
      empty.className = 'ref-tree-loading';
      empty.textContent = '没有匹配的分类。';
      host.appendChild(empty);
      return;
    }
    families.forEach(function (fam) {
      host.appendChild(renderNode(fam, 0));
    });
  }

  function init() {
    var search = document.getElementById('protTaxSearch');
    if (search) {
      search.addEventListener('input', function () {
        state.query = search.value.trim();
        if (state.data) render();
      });
    }

    fetch(host.getAttribute('data-url') || 'api/taxonomy', { cache: 'no-cache' })
      .then(function (response) {
        if (!response.ok) throw new Error('HTTP ' + response.status);
        return response.json();
      })
      .then(function (data) {
        state.data = data;
        prepare(data);
        resolveActive();
        render();
        var active = host.querySelector('.rt-row.active');
        if (active) active.scrollIntoView({ block: 'nearest' });
      })
      .catch(function (error) {
        host.innerHTML = '<div class="ref-tree-error">分类树不可用：' +
          esc(error.message) + '</div>';
      });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
