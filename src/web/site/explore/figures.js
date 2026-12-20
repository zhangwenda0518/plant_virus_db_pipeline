/* The same controls work for the lightweight overview SVGs, Plotly and the
 * existing canvas geography panel. Each export names its own data scope. */
window.PVExploreFigures = function (ctx, ui) {
  'use strict';
  const { T, $id, state, payload } = ctx;
  const { button, dialog, dataTable, paragraph, notice, save } = ui;
  const unavailable = T('Figure not ready. Please try again after it loads.', '图形尚未加载完成，请稍后重试。');

  function previewTable(name, data, caption, filename) {
    const { body } = dialog(name, true);
    paragraph(body, caption);
    body.append(button(T('Download CSV', '下载 CSV'), 'download', () => ui.exportTable('csv', data, filename)));
    dataTable(body, data, name);
  }
  function expand(panel, b, label) {
    if (panel.parentNode.classList.contains('ex-expanded')) { panel.parentNode.close(); return; }
    // A native modal keeps focus, Escape and screen-reader navigation in the
    // enlarged chart, even in embedded browsers without the Fullscreen API.
    const box = document.createElement('dialog');
    box.className = 'ex-expanded'; box.setAttribute('aria-label', label);
    const marker = document.createComment('figure'); panel.before(marker);
    const resize = () => requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
    const change = active => {
      b.innerHTML = ui.icon(active ? 'shrink' : 'expand');
      b.title = active ? T('Exit full screen', '退出全屏') : T('Full screen', '全屏查看');
      b.setAttribute('aria-label', b.title); b.setAttribute('aria-expanded', String(active));
      const plot = panel.querySelector('.js-plotly-plot');
      if (plot && window.Plotly) {
        if (active) plot.dataset.originalHeight = String(plot.layout.height || plot.clientHeight);
        window.Plotly.relayout(plot, { height: active ? Math.max(340, innerHeight - 205) : +plot.dataset.originalHeight, autosize: true });
      }
      resize();
    };
    box.addEventListener('close', () => {
      marker.replaceWith(panel); box.remove(); change(false); b.focus({ preventScroll: true });
    }, { once: true });
    document.body.append(box); box.append(panel); box.showModal(); change(true); b.focus();
  }

  async function imageFor(el, format) {
    if (el.id === 'geoPanel') {
      const canvas = Array.from(el.querySelectorAll('canvas')).find(c => c.clientWidth > 0 && c.width > 0);
      if (!canvas) throw new Error(unavailable);
      const copy = document.createElement('canvas'); copy.width = canvas.width; copy.height = canvas.height;
      const paint = copy.getContext('2d'); paint.fillStyle = '#fff'; paint.fillRect(0, 0, copy.width, copy.height);
      paint.drawImage(canvas, 0, 0); return copy.toDataURL('image/png');
    }
    if (el.classList.contains('js-plotly-plot') && el.data && el.data.length) {
      return window.Plotly.toImage(el, { format, width: Math.round(el.clientWidth), height: Math.round(el.clientHeight), scale: format === 'png' ? 2 : 1 });
    }
    const svg = el.querySelector('svg.ex-chart');
    if (!svg) throw new Error(unavailable);
    const clone = svg.cloneNode(true);
    clone.removeAttribute('tabindex');
    clone.querySelectorAll('[data-interactive]').forEach(n => n.remove());
    const src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(clone));
    if (format === 'svg') return src;
    const img = new Image(); img.src = src; await img.decode();
    const canvas = document.createElement('canvas'); canvas.width = img.width * 3; canvas.height = img.height * 3;
    const paint = canvas.getContext('2d'); paint.fillStyle = '#fff'; paint.fillRect(0, 0, canvas.width, canvas.height);
    paint.drawImage(img, 0, 0, canvas.width, canvas.height); return canvas.toDataURL('image/png');
  }

  let pdfPromise;
  async function pdfFile(source, name, caption, stamp) {
    if (!pdfPromise) pdfPromise = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = '/explore/vendor/jspdf.umd.min.js?v=4.2.1';
      s.onload = () => resolve(window.jspdf.jsPDF);
      s.onerror = () => { pdfPromise = null; reject(new Error('PDF library unavailable')); };
      document.head.append(s);
    });
    const PDF = await pdfPromise;
    const image = new Image(); image.src = source; await image.decode();
    const landscape = image.width / image.height > 1.32;
    const pdf = new PDF({ orientation: landscape ? 'landscape' : 'portrait', format: 'a4', unit: 'pt', compress: true });
    const page = pdf.internal.pageSize, w = page.getWidth() - 68, h = page.getHeight();
    pdf.setProperties({ title: name, author: 'PVDP', subject: caption });
    // Render the caption with browser fonts to preserve Chinese glyphs. Keep
    // metadata and the footer searchable, and link back to this view.
    const label = (str, px, weight, ink) => {
      const c = document.createElement('canvas'); c.width = Math.floor(w * 3);
      const g = c.getContext('2d'), font = weight + ' ' + px * 3 + 'px "Segoe UI", "Microsoft YaHei", sans-serif';
      g.font = font;
      const lines = [];
      let line = '';
      for (const word of str.match(/[a-zA-Z0-9.,_%-]+|./gu) || []) {
        if (line && g.measureText(line + word).width > c.width - 2) { lines.push(line.trim()); line = ''; }
        line += word;
      }
      lines.push(line.trim());
      const lh = Math.ceil(px * 4.6); c.height = lines.length * lh;
      g.font = font; g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.fillStyle = ink;
      lines.forEach((v, i) => g.fillText(v, 0, i * lh + px * 3.45, c.width));
      return c;
    };
    const heading = label(name, 17, 650, '#11374a');
    const notes = label(caption, 10.5, 400, '#344e60');
    pdf.addImage(heading, 'PNG', 34, 28, w, heading.height / 3);
    const top = 51 + heading.height / 3;
    const factor = Math.min(w / image.width, (h - top - notes.height / 3 - 76) / image.height);
    const scaledH = factor * image.height, scaledW = factor * image.width;
    pdf.addImage(source, 'PNG', 34 + (w - scaledW) / 2, top, scaledW, scaledH);
    pdf.addImage(notes, 'PNG', 34, top + scaledH + 15, w, notes.height / 3);
    pdf.setTextColor('#166563'); pdf.setFontSize(10);
    pdf.textWithLink('PVDP   /   Virus Explorer     ' + stamp + '     |     Open view', 34, h - 28, { url: ui.viewLink() });
    return pdf.output('blob');
  }

  async function exportGraphic(el, format, filename, name, caption, stamp) {
    const url = await imageFor(el, format === 'pdf' ? 'png' : format);
    if (format === 'pdf') {
      save(filename + '.pdf', await pdfFile(url, name, caption, stamp)); return;
    }
    // Embedded browsers can ignore downloads from a data: link. Use the same
    // blob-backed path as table export without sending bytes to a server.
    const split = url.indexOf(',');
    const uri = url.slice(split + 1);
    const data = url.slice(0, split).includes(';base64') ?
      Uint8Array.from(atob(uri), ch => ch.charCodeAt(0)) : decodeURIComponent(uri);
    save(filename + '.' + format, data, format === 'png' ? 'image/png' : 'image/svg+xml');
  }

  function attach({ panel, el, data, description, head, id }) {
    const parent = head || panel.querySelector('.ex-figure-head, .gv-head-row');
    const heading = panel.querySelector('h2');
    const label = () => heading.textContent;
    const name = () => (state.dim ? $id('title').textContent + ' · ' : '') + label();
    const file = ui.prefix + '-' + (id || el.id);
    const stamp = () => el.id === 'geoPanel' ? (el.dataset.generated || '—').replace('T', ' ').replace('Z', ' UTC') : ui.fmtStamp;
    const caption = () => name() + T('. ', '。') + description() + ' · PVDP · ' + stamp();
    const tools = document.createElement('div'); tools.className = 'ex-figure-tools';
    tools.setAttribute('role', 'group'); tools.setAttribute('aria-label', T('Chart tools', '图表工具'));
    const full = button(T('Full screen', '全屏查看'), 'expand', () => expand(panel, full, name()), true);
    full.setAttribute('aria-expanded', 'false');
    const show = button(T('View data table', '查看数据表'), 'table', () => previewTable(name(), data(), caption(), file), true);
    const download = button(T('Export figure', '导出图表'), 'download', () => {
      const { body } = dialog(T('Export figure', '导出图表'));
      const text = caption(); paragraph(body, text).className = 'ex-citation';
      const options = document.createElement('div'); options.className = 'ex-actions';
      const formats = el.id === 'geoPanel' ? ['png', 'pdf'] : ['png', 'svg', 'pdf'];
      for (const f of formats) {
        const b = button(f.toUpperCase(), 'download', async () => {
          b.disabled = true;
          try {
            await exportGraphic(el, f, file.replace(ui.date, stamp().slice(0, 10)), name(), text, stamp());
          } catch (err) { console.error('Figure export:', err); notice(unavailable); }
          finally { b.disabled = false; }
        });
        options.append(b);
      }
      options.append(button(el.id === 'geoPanel' ? T('Country table CSV', '国家表 CSV') : T('Data CSV', '数据 CSV'), 'table', () => ui.exportTable('csv', data(), file)),
        button(T('Copy caption', '复制图注'), 'copy', () => ui.copy(text)));
      body.append(options);
    }, true);
    tools.append(show, full, download); parent.append(tools);
  }
  function installDimensions() {
    const d = payload.dimensions[state.dim];
    const ids = window.PVDB_GEO_PANEL ? ['geoPanel'] : ['chart'];
    if (d.heatmap) ids.push('familyHeatmap');
    if (d.matrix) ids.push('matrix');
    ids.forEach(id => {
      const el = $id(id); if (!el) return;
      const geo = id === 'geoPanel', panel = el.closest('section');
      const grid = id === 'matrix' ? d.matrix : id === 'familyHeatmap' ? d.heatmap : null;
      if (!geo) {
        const heading = panel.querySelector('h2'), head = document.createElement('div');
        head.className = 'ex-figure-head'; heading.before(head); head.append(heading);
        el.setAttribute('role', 'group'); el.setAttribute('aria-labelledby', heading.id || (heading.id = id + 'Title'));
        el.setAttribute('aria-describedby', id + 'Note');
      }
      const detail = () => {
        if (geo) return T('Map and table use separate snapshots. CSV and shared filters refer to the country table, not the map selection.', '地图和表格来自独立快照。CSV 和分享链接中的筛选条件对应国家表，而非地图选择。');
        if (grid) return T('Snapshot totals; table filters do not apply.', '全快照统计，不受表格筛选影响。');
        return T('Underlying table: ', '对应表格：') + state.filtered.length + T(' matching rows. ', ' 行。') + ui.scope;
      };
      const data = () => grid ? [[panel.querySelector('h2').textContent, ...grid.x], ...grid.z.map((row, i) => [grid.y[i], ...row])] : ui.dataset(true);
      const footer = document.createElement('div'); footer.className = 'ex-source';
      panel.append(footer);
      function refresh() {
        const text = id === 'chart' ? T('Filtered table', '当前筛选表格') + ' · ' + state.filtered.length + T(' rows', ' 行') : detail();
        const date = geo ? T('Map ', '地图 ') + (el.dataset.generated || '—').slice(0, 10) + T(' / Table ', ' / 表格 ') + ui.date : ui.date;
        footer.textContent = 'PVDP · ' + date + ' · ' + text;
      }
      refresh(); if (id === 'chart') ctx.refreshChartSource = refresh;
      if (geo) el.addEventListener('pvdp:geo-ready', refresh, { once: true });
      attach({ panel, el, data, description: () => (geo ? ($id('gvHead')?.textContent || '') : $id(id + 'Note').textContent) + ' ' + detail() });
    });
  }
  return { attach, installDimensions };
};
