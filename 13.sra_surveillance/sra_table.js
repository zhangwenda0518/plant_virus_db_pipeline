/* 详情页通用表格组件：全量数据下发 + 浏览器端筛选/排序/分页
 * 用法：
 *   PVDB_table.mount({
 *     el: '#tbl', data: DATA, columns: [...], pageSize: 50,
 *     filters: [{id:'side', field:'side', label:'样本类型', options:[...]}]
 *   })
 * 列定义：{key, label, type:'num'|'text'|'year'|'tag', sortable:true, render:fn}
 */
(function () {
  'use strict';

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function fmtNum(n) {
    if (n == null || n === '') return '';
    var v = Number(n);
    if (!isFinite(v)) return esc(n);
    return v.toLocaleString('en-US');
  }

  function cmp(a, b, type) {
    if (a == null && b == null) return 0;
    if (a == null) return 1;
    if (b == null) return -1;
    if (type === 'num' || type === 'year') {
      return Number(a) - Number(b);
    }
    return String(a).localeCompare(String(b), 'zh-CN');
  }

  function mount(cfg) {
    var el = typeof cfg.el === 'string'
      ? document.querySelector(cfg.el) : cfg.el;
    if (!el) return;

    var data = cfg.data || [];
    var cols = cfg.columns || [];
    var pageSize = cfg.pageSize || 50;
    var filters = cfg.filters || [];
    var state = { q: '', sortKey: null, sortDir: -1, page: 0, f: {} };

    // 筛选项选项值（若未显式给出则从数据推导）
    filters.forEach(function (f) {
      if (!f.options) {
        var seen = {}, out = [];
        data.forEach(function (r) {
          var v = r[f.field];
          if (v != null && v !== '' && !seen[v]) { seen[v] = 1; out.push(v); }
        });
        out.sort();
        f.options = out.slice(0, 300);
      }
      state.f[f.id] = '';
    });

    var wrap = document.createElement('div');
    wrap.innerHTML =
      '<div class="dt-bar">' +
        '<input type="search" class="dt-q" placeholder="' +
          esc(cfg.searchPlaceholder || '搜索…') + '">' +
        filters.map(function (f) {
          return '<select class="dt-f" data-id="' + esc(f.id) + '">' +
            '<option value="">' + esc(f.label) + '：全部</option>' +
            f.options.map(function (o) {
              var val = (o && o.value !== undefined) ? o.value : o;
              var lab = (o && o.label !== undefined) ? o.label : o;
              return '<option value="' + esc(val) + '">' + esc(lab) + '</option>';
            }).join('') + '</select>';
        }).join('') +
        '<button type="button" class="gh dt-reset">重置</button>' +
        '<span class="dt-count"></span>' +
      '</div>' +
      '<div class="scroll"><table class="dt"><thead></thead><tbody></tbody></table></div>' +
      '<div class="dt-pg"></div>';
    el.appendChild(wrap);

    var qEl = wrap.querySelector('.dt-q');
    var countEl = wrap.querySelector('.dt-count');
    var thead = wrap.querySelector('thead');
    var tbody = wrap.querySelector('tbody');
    var pgEl = wrap.querySelector('.dt-pg');

    // 表头
    thead.innerHTML = '<tr>' + cols.map(function (c) {
      var cls = (c.type === 'num' || c.type === 'year') ? ' class="num"' : '';
      if (c.sortable === false) return '<th' + cls + '>' + esc(c.label) + '</th>';
      return '<th' + cls + ' data-key="' + esc(c.key) + '" class="dt-sort">' +
        esc(c.label) + '<span class="dt-arrow"></span></th>';
    }).join('') + '</tr>';

    thead.addEventListener('click', function (e) {
      var th = e.target.closest('th[data-key]');
      if (!th) return;
      var k = th.getAttribute('data-key');
      if (state.sortKey === k) {
        state.sortDir = -state.sortDir;
      } else {
        state.sortKey = k;
        // 数值/年份默认降序，文本默认升序
        var col = cols.filter(function (c) { return c.key === k; })[0];
        state.sortDir = (col && (col.type === 'num' || col.type === 'year')) ? -1 : 1;
      }
      state.page = 0;
      draw();
    });

    qEl.addEventListener('input', function () {
      state.q = this.value.trim().toLowerCase();
      state.page = 0;
      draw();
    });

    wrap.querySelectorAll('.dt-f').forEach(function (sel) {
      sel.addEventListener('change', function () {
        state.f[this.getAttribute('data-id')] = this.value;
        state.page = 0;
        draw();
      });
    });

    wrap.querySelector('.dt-reset').addEventListener('click', function () {
      state.q = ''; state.sortKey = null; state.sortDir = -1; state.page = 0;
      qEl.value = '';
      wrap.querySelectorAll('.dt-f').forEach(function (s) { s.value = ''; });
      filters.forEach(function (f) { state.f[f.id] = ''; });
      draw();
    });

    function filtered() {
      var q = state.q;
      return data.filter(function (r) {
        for (var i = 0; i < filters.length; i++) {
          var f = filters[i];
          var want = state.f[f.id];
          if (want && String(r[f.field] == null ? '' : r[f.field]) !== want) return false;
        }
        if (!q) return true;
        // 全文搜索：命中该行的任一字段（含未在表格中显示的字段，如宿主科）
        for (var k in r) {
          if (!Object.prototype.hasOwnProperty.call(r, k)) continue;
          var v = r[k];
          if (v != null && String(v).toLowerCase().indexOf(q) >= 0) return true;
        }
        return false;
      });
    }

    function draw() {
      var rows = filtered();

      if (state.sortKey) {
        var col = cols.filter(function (c) { return c.key === state.sortKey; })[0];
        var type = col ? col.type : 'text';
        rows = rows.slice().sort(function (a, b) {
          return cmp(a[state.sortKey], b[state.sortKey], type) * state.sortDir;
        });
      }

      var total = rows.length;
      var maxPage = Math.max(0, Math.ceil(total / pageSize) - 1);
      if (state.page > maxPage) state.page = maxPage;
      var start = state.page * pageSize;
      var slice = rows.slice(start, start + pageSize);

      tbody.innerHTML = slice.length ? slice.map(function (r) {
        return '<tr>' + cols.map(function (c) {
          var cls = (c.type === 'num' || c.type === 'year') ? ' class="num"' : '';
          var v = c.render ? c.render(r) : esc(r[c.key]);
          return '<td' + cls + '>' + v + '</td>';
        }).join('') + '</tr>';
      }).join('') :
        '<tr><td colspan="' + cols.length +
        '" style="text-align:center;color:#8a97a4;padding:26px">无匹配记录</td></tr>';

      var all = cfg.totalAll || data.length;
      var truncated = all > data.length;
      if (truncated) {
        // 服务端只下发了前 N 行：明确标出真实总量，避免被误读成"总共只有这么多"
        countEl.textContent = total === data.length
          ? '已载入 ' + fmtNum(data.length) + ' / 全量 ' + fmtNum(all) + ' 行（截断）'
          : '筛出 ' + fmtNum(total) + ' / 已载入 ' + fmtNum(data.length) +
            ' · 全量 ' + fmtNum(all) + ' 行（截断）';
      } else {
        countEl.textContent = total === data.length
          ? '共 ' + fmtNum(total) + ' 行'
          : '筛出 ' + fmtNum(total) + ' / ' + fmtNum(data.length) + ' 行';
      }

      // 排序箭头
      thead.querySelectorAll('th[data-key]').forEach(function (th) {
        var a = th.querySelector('.dt-arrow');
        if (th.getAttribute('data-key') === state.sortKey) {
          a.textContent = state.sortDir === 1 ? ' ▲' : ' ▼';
        } else {
          a.textContent = '';
        }
      });

      // 分页
      if (total <= pageSize) {
        pgEl.innerHTML = '';
      } else {
        pgEl.innerHTML =
          '<span>第 ' + fmtNum(start + 1) + '–' + fmtNum(Math.min(start + pageSize, total)) +
          ' 条 / 共 ' + fmtNum(total) + ' 条</span>' +
          (state.page > 0 ? '<button type="button" class="gh" data-p="prev">上一页</button>' : '') +
          (start + pageSize < total ? '<button type="button" class="gh" data-p="next">下一页</button>' : '');
        pgEl.querySelectorAll('button').forEach(function (b) {
          b.addEventListener('click', function () {
            state.page += this.getAttribute('data-p') === 'next' ? 1 : -1;
            draw();
            wrap.querySelector('.scroll').scrollTop = 0;
          });
        });
      }
    }

    draw();
  }

  window.PVDB_table = { mount: mount, esc: esc, fmtNum: fmtNum };
})();
