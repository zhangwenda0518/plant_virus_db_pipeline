/* src/db_builder/orf_annotation — map set switching, ORF row filtering, ORF click-through.
   No dependencies; everything degrades gracefully without JS (the server already
   rendered the gene-call map and the full table). */
(function () {
  'use strict';

  function apiUrl(path) {
    // the page may be mounted under a prefix; derive it from the stylesheet link
    var link = document.querySelector('link[rel="stylesheet"]');
    var prefix = '';
    if (link) {
      var href = link.getAttribute('href') || '';
      var idx = href.indexOf('/static/');
      if (idx > 0) prefix = href.slice(0, idx);
    }
    return prefix + path;
  }

  /* ---------- map set chips ---------- */
  function wireMapChips() {
    document.querySelectorAll('[data-role="map-chips"]').forEach(function (group) {
      if (group.getAttribute('data-wired') === '1') return;
      group.setAttribute('data-wired', '1');
      var key = group.getAttribute('data-key');
      var genome = group.getAttribute('data-genome');
      var wrap = group.closest('.genome-block').querySelector('[data-role="map"]');
      var onlyCalls = document.querySelector(
        '[data-role="calls-only"][data-genome="' + genome + '"]');
      function apply(set) {
        group.querySelectorAll('.chip').forEach(function (c) {
          c.classList.toggle('on', c.getAttribute('data-set') === set);
        });
        if (!wrap) return;
        wrap.setAttribute('data-loading', '1');
        var url = apiUrl('/api/map/' + encodeURIComponent(key) + '?set=' + encodeURIComponent(set));
        fetch(url, { headers: { 'Accept': 'application/json' } })
          .then(function (r) { return r.json(); })
          .then(function (payload) {
            var maps = payload.maps || {};
            var entry = maps[genome] || maps[Object.keys(maps)[0]];
            if (entry && entry.svg) {
              wrap.innerHTML = entry.svg;
              wireOrfClicks(wrap);
            }
            wrap.removeAttribute('data-loading');
            if (onlyCalls) onlyCalls.checked = (set === 'calls');
            filterRows(genome);
          })
          .catch(function () {
            wrap.removeAttribute('data-loading');
          });
      }
      group.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          if (chip.disabled) return;
          apply(chip.getAttribute('data-set'));
        });
      });
    });
  }

  /* ---------- ORF row filtering ---------- */
  function filterRows(genome) {
    var table = document.querySelector('table.orf-table[data-genome="' + genome + '"]');
    if (!table) return;
    var input = document.querySelector('[data-role="row-filter"][data-genome="' + genome + '"]');
    var callsOnly = document.querySelector(
      '[data-role="calls-only"][data-genome="' + genome + '"]');
    var q = (input && input.value || '').trim().toLowerCase();
    var onlyCalls = !!(callsOnly && callsOnly.checked);
    var shown = 0, total = 0;
    table.querySelectorAll('tbody tr').forEach(function (tr) {
      total += 1;
      var isCall = tr.getAttribute('data-call') === '1';
      var text = tr.textContent.toLowerCase();
      var ok = (!onlyCalls || isCall) && (!q || text.indexOf(q) >= 0);
      tr.style.display = ok ? '' : 'none';
      if (ok) shown += 1;
    });
    var summary = document.querySelector('[data-role="rows-summary"][data-genome="' + genome + '"]');
    if (summary) {
      var note = summary.getAttribute('data-base');
      if (note === null) {
        note = summary.innerHTML;
        summary.setAttribute('data-base', note);
      }
      summary.innerHTML = note + ' · showing <b>' + shown + '</b> of ' + total +
        (onlyCalls ? ' (gene calls only)' : '') +
        (q ? ' · filter “' + q.replace(/</g, '&lt;') + '”' : '');
    }
  }

  function wireRowFilters() {
    document.querySelectorAll('[data-role="row-filter"]').forEach(function (input) {
      if (input.getAttribute('data-wired') === '1') return;
      input.setAttribute('data-wired', '1');
      input.addEventListener('input', function () {
        filterRows(input.getAttribute('data-genome'));
      });
    });
    document.querySelectorAll('[data-role="calls-only"]').forEach(function (box) {
      if (box.getAttribute('data-wired') === '1') return;
      box.setAttribute('data-wired', '1');
      box.addEventListener('change', function () {
        var genome = box.getAttribute('data-genome');
        filterRows(genome);
        var chips = document.querySelector('[data-role="map-chips"][data-genome="' + genome + '"]');
        if (!chips) return;
        var target = box.checked ? 'calls' : 'all';
        var chip = chips.querySelector('.chip[data-set="' + target + '"]');
        if (chip && !chip.disabled && !chip.classList.contains('on')) chip.click();
      });
    });
  }

  /* ---------- ORF click-through on the SVG ---------- */
  function wireOrfClicks(root) {
    (root || document).querySelectorAll('svg .orf').forEach(function (node) {
      if (node.getAttribute('data-wired') === '1') return;
      node.setAttribute('data-wired', '1');
      node.addEventListener('click', function () {
        var id = node.getAttribute('data-orf');
        if (id) window.location.href = apiUrl('/orf/' + id);
      });
    });
  }

  function wireAll(root) {
    wireMapChips();
    wireRowFilters();
    wireOrfClicks(root || document);
  }

  /* 同页注入结果后由 index.html 派发 orfann:content 重新接线。 */
  window.orfannWire = wireAll;

  document.addEventListener('DOMContentLoaded', function () {
    wireAll(document);
  });
  document.addEventListener('orfann:content', function () {
    wireAll(document);
  });
})();
