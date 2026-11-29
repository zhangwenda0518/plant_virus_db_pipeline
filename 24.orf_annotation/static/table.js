/* Minimal client-side sortable tables (no dependencies). */
(function () {
  function cellValue(row, idx, numeric) {
    var cell = row.children[idx];
    var raw = cell ? (cell.getAttribute('data-val') || cell.textContent) : '';
    if (numeric) {
      var n = parseFloat(String(raw).replace(/[^0-9.+-]/g, ''));
      return isNaN(n) ? -Infinity : n;
    }
    return String(raw).trim().toLowerCase();
  }
  function initSortableTables(root) {
    (root || document).querySelectorAll('table.data.sortable').forEach(function (table) {
      var headers = table.querySelectorAll('th[data-sort]');
      headers.forEach(function (th) {
        if (th.getAttribute('data-sort-wired') === '1') return;
        th.setAttribute('data-sort-wired', '1');
        var idx = Array.prototype.indexOf.call(th.parentNode.children, th);
        var numeric = th.getAttribute('data-sort') === 'num';
        th.addEventListener('click', function () {
          var tbody = table.querySelector('tbody');
          if (!tbody) return;
          var dir = th.classList.contains('asc') ? -1 : 1;
          headers.forEach(function (h) { h.classList.remove('asc', 'desc'); });
          th.classList.add(dir === 1 ? 'asc' : 'desc');
          var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'));
          rows.sort(function (a, b) {
            var av = cellValue(a, idx, numeric), bv = cellValue(b, idx, numeric);
            if (av < bv) return -1 * dir;
            if (av > bv) return 1 * dir;
            return 0;
          });
          rows.forEach(function (r) { tbody.appendChild(r); });
        });
      });
    });
  }

  /* 同页注入结果后由 index.html 派发 orfann:content 重新接线。 */
  window.orfannSortTables = initSortableTables;

  document.addEventListener('DOMContentLoaded', function () {
    initSortableTables(document);
  });
  document.addEventListener('orfann:content', function () {
    initSortableTables(document);
  });
})();
