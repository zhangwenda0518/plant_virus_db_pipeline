/* Shared controls for the Explorer. Only aggregate fields from the same snapshot
 * are used in the report; a newer hub must never be joined to an older table. */
(function () {
  'use strict';

  const paths = {
    calendar: 'M4 5h16v15H4z M8 3v4m8-4v4M4 10h16',
    info: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.3',
    share: 'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
    cite: 'M4 13h6V6H4v7c0 3-1 4-2 5M15 13h6V6h-6v7c0 3-1 4-2 5',
    download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    copy: 'M9 9h12v12H9z M5 15H3V3h12v2',
    star: 'm12 2 3 6.4 7 .9-5.1 5 1.3 7-6.2-3.4-6.2 3.4 1.3-7L2 9.3l7-.9z',
    recent: 'M3 10a9 9 0 1 1 2 8M3 4v6h6m3-3v6l4 2',
    grid: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
    list: 'M4 5h1m3 0h12M4 12h1m3 0h12M4 19h1m3 0h12',
    table: 'M3 4h18v16H3zM3 9h18M3 14h18M10 9v11',
    expand: 'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6',
    shrink: 'M9 3v6H3m12-6v6h6M3 15h6v6m6 0v-6h6',
    close: 'M5 5l14 14M19 5 5 19', search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
    arrow: 'M4 12h16m-6-6 6 6-6 6',
    profile: 'M6 3h9l4 4v14H6z M14 3v5h5M9 12h7m-7 4h6'
  };
  function icon(name) {
    return '<svg class="ex-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' + paths[name] + '"/></svg>';
  }

  function save(filename, data, type) {
    const url = URL.createObjectURL(data instanceof Blob ? data : new Blob([data], { type }));
    const a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  // Quote spreadsheet formula-like labels as text; leave real numeric columns numeric.
  function delimited(rows, sep = ',') {
    return '\ufeff' + rows.map(row => row.map(item => {
      let s = String(item == null ? '' : item);
      if (typeof item === 'string' && /^\s*[=+@-]/.test(s)) s = "'" + s;
      return /[",\t\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }).join(sep)).join('\r\n');
  }

  /* Small, offline ZIP (stored UTF-8 text files, no compression or network dependency).
   * The maximum dataset here is the currently displayed dimension slice. */
  function bundle(files) {
    const enc = new TextEncoder(), parts = [], directory = [];
    let offset = 0, size = 0;
    const crc = Array.from({ length: 256 }, (_, n) => {
      for (let k = 0; k < 8; k++) n = (n >>> 1) ^ ((n & 1) ? 0xedb88320 : 0);
      return n;
    });
    for (const [name, text] of Object.entries(files)) {
      const key = enc.encode(name), bytes = enc.encode(text);
      let check = -1;
      for (const b of bytes) check = (check >>> 8) ^ crc[(check ^ b) & 255];
      const local = new DataView(new ArrayBuffer(30));
      local.setUint32(0, 0x04034b50, true);
      local.setUint16(4, 20, true); local.setUint16(6, 0x800, true);
      local.setUint16(12, 33, true); // DOS file date 1980-01-01; timestamps live in metadata.
      local.setUint32(14, ~check, true);
      local.setUint32(18, bytes.length, true); local.setUint32(22, bytes.length, true);
      local.setUint16(26, key.length, true);
      const entry = new DataView(new ArrayBuffer(46));
      entry.setUint32(0, 0x02014b50, true); entry.setUint16(4, 20, true);
      new Uint8Array(entry.buffer, 6, 26).set(new Uint8Array(local.buffer, 4));
      entry.setUint32(42, offset, true);
      parts.push(local, key, bytes); directory.push(entry, key);
      size += 46 + key.length; offset += 30 + key.length + bytes.length;
    }
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true);
    end.setUint16(8, directory.length / 2, true); end.setUint16(10, directory.length / 2, true);
    end.setUint32(12, size, true); end.setUint32(16, offset, true);
    return new Blob([...parts, ...directory, end], { type: 'application/zip' });
  }

  function summarize(data) {
    const d = data.dimensions;
    const annual = d.time.rows.map(r => [r.sort_key, r.value]).sort((a, b) => a[0] - b[0]);
    const sum = (arr, key) => arr.reduce((n, r) => n + Number(r[key]), 0);
    return {
      annual,
      covered: { year: sum(d.time.rows, 'value'), molecule: sum(d.genome.rows, 'value2'),
        location: sum(d.country.rows, 'value2'), iso3: sum(d.country.rows.filter(r => r.iso3), 'value2') },
      first_records: sum(d.time.rows, 'value2')
    };
  }

  async function loadHub(data) {
    async function sameSnapshot(name) {
      const r = await fetch('/data/explore/explore_' + name + '.json', { cache: 'no-cache' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const result = await r.json();
      if (!data.generated_at || result.generated_at !== data.generated_at ||
          result.totals?.records !== data.totals.records || result.totals?.species !== data.totals.species) {
        throw new Error('Different snapshot');
      }
      return result;
    }
    if (data.overview) return data;
    if (data.dimensions.time && data.dimensions.time.rows && data.dimensions.genome && data.dimensions.country) {
      return { ...data, overview: summarize(data) };
    }
    const hub = data.nav ? await sameSnapshot('hub') : data;
    if (hub.overview) return hub;
    // Older published hubs have counts only. Never load the full index to make a chart.
    const slices = await Promise.all(['time', 'country', 'genome'].map(k => sameSnapshot('dim_' + k)));
    return { ...hub, overview: summarize({ dimensions: Object.assign({}, ...slices.map(s => s.dimensions)) }) };
  }

  function create(ctx) {
    const { T, esc, fmt, payload, state, META, ORDER, isZh, $id } = ctx;
    const dim = state.dim, t = payload.totals, stamp = payload.generated_at || '';
    const date = stamp.slice(0, 10), title = $id('title').textContent;
    const prefix = 'pvdp-' + (dim || 'explore') + '-' + date;
    const fmtStamp = stamp.replace('T', ' ').replace('Z', ' UTC');
    const entities = key => {
      const d = payload.dimensions[key];
      return d ? (d.count ?? d.rows.length) : payload.nav[key].n;
    };
    const dataset = (localized = false) => ctx.getTable(localized);
    let summaryPromise;
    function summary() {
      if (!summaryPromise) summaryPromise = loadHub(payload).catch(e => { summaryPromise = null; throw e; });
      return summaryPromise;
    }

    function button(label, glyph, handler, compact = false) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = compact ? 'ex-btn ex-compact' : 'ex-btn';
      b.setAttribute('data-i18n-skip', '');
      if (glyph) b.innerHTML = icon(glyph);
      if (compact) { b.title = label; b.setAttribute('aria-label', label); }
      else b.append(document.createTextNode(label));
      b.addEventListener('click', handler);
      return b;
    }
    const toast = document.createElement('div');
    toast.className = 'ex-toast'; toast.setAttribute('role', 'status'); document.body.append(toast);
    let toastTimer;
    function notice(text) {
      const place = document.querySelector('dialog.ex-dialog[open]') || document.body;
      place.append(toast); toast.textContent = text;
      clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.textContent = ''; }, 3400);
    }
    function dialog(label, wide = false) {
      const box = document.createElement('dialog');
      box.setAttribute('data-i18n-skip', '');
      box.className = 'ex-dialog' + (wide ? ' ex-wide' : ''); box.setAttribute('aria-label', label);
      box.innerHTML = '<div class="ex-dialog-head"><h2>' + esc(label) + '</h2></div><div class="ex-content"></div>';
      const close = button(T('Close', '关闭'), 'close', () => box.close(), true);
      box.firstChild.append(close);
      box.addEventListener('close', () => { if (box.contains(toast)) document.body.append(toast); box.remove(); }, { once: true });
      box.addEventListener('click', e => {
        if (e.target !== box) return;
        const r = box.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) box.close();
      });
      document.body.append(box); box.showModal();
      return { box, body: box.querySelector('.ex-content') };
    }
    function paragraph(parent, str) {
      const p = document.createElement('p'); p.textContent = str; parent.append(p); return p;
    }
    async function copy(text, message) {
      try {
        await navigator.clipboard.writeText(text); notice(message || T('Copied to clipboard', '已复制到剪贴板'));
      } catch (_) {
        const { body } = dialog(T('Copy text', '复制内容'));
        paragraph(body, T('Select and copy the text below.', '请选中并复制以下内容。'));
        if (message) paragraph(body, personalNote);
        const area = document.createElement('textarea'); area.readOnly = true; area.value = text;
        area.setAttribute('aria-label', T('Text to copy', '待复制内容')); body.append(area); area.select();
      }
    }

    const memory = new Map();
    function read(key) {
      try { return localStorage.getItem('pvdp.explore.' + key); } catch (_) { return memory.get(key); }
    }
    function store(key, value) {
      memory.set(key, value);
      try { localStorage.setItem('pvdp.explore.' + key, value); }
      catch (_) { notice(T('Browser storage unavailable. Saved for this page only.', '浏览器存储不可用，设置仅在本页生效。')); }
    }
    function collection(key) {
      let list;
      try { list = JSON.parse(read(key)); } catch (_) { list = []; }
      return Array.isArray(list) ? [...new Set(list.filter(k => ORDER.includes(k) || k === 'profile'))] : [];
    }
    function remember(k) {
      store('recent', JSON.stringify([k, ...collection('recent').filter(x => x !== k)].slice(0, 8)));
    }
    function star(k, label, onChange) {
      const b = button('', 'star', () => {
        const saved = new Set(collection('saved'));
        if (saved.has(k)) saved.delete(k); else saved.add(k);
        store('saved', JSON.stringify([...saved])); refresh();
        notice(saved.has(k) ? T('Saved in this browser', '已在此浏览器收藏') : T('Removed from saved topics', '已取消收藏'));
        if (onChange) onChange();
      }, true);
      function refresh() {
        const active = collection('saved').includes(k);
        b.title = (active ? T('Unsave ', '取消收藏：') : T('Save ', '收藏：')) + label;
        b.setAttribute('aria-label', b.title); b.setAttribute('aria-pressed', String(active));
      }
      b.classList.add('ex-star'); b.dataset.save = k; refresh(); return b;
    }

    const sourceNotes = {
      time: T('GenBank · Collection year, or public release year if missing. A first record is the earliest dated record in this snapshot, not a discovery date.', 'GenBank · 采用采集年份，缺失时用公开发布年份。首次记录指本快照中最早的有效记录，不代表发现时间。'),
      country: T('GenBank · Location labels are counted separately. Only labels with an ISO-3 mapping count toward the coded total. Record counts do not measure prevalence.', 'GenBank · 地理标签分别计数，编码数仅统计可映射到 ISO-3 的标签。记录量不代表流行程度。'),
      taxonomy: T('Directory labels include unclassified entries. They are distinct from strict ICTV counts; family and genus totals must not be added together.', '目录标签包含未分类条目，与 ICTV 严格口径不同。科和属两个层级的数量不能相加。'),
      host: T('Curated host directory · Each rank is sorted by associated species count before the display limit is applied. Search and export cover the displayed subset only.', '宿主目录 · 每个层级按关联物种数排序后截取。搜索和导出仅覆盖该层级的展示子集。'),
      genome: T('GenBank molecule annotations · A species can appear under multiple labels. Directory fallback does not add annotated records.', 'GenBank 分子类型注释 · 物种可对应多个标签。目录回填不增加已注释记录数。'),
      structure: T('GenBank segment annotations · Entries without a segment label count as non-segmented in this index, not as experimentally verified classifications.', 'GenBank 节段注释 · 本索引将未标注的记录归入非节段，不代表已经实验验证。'),
      symptom: T('DPV, EPPO and literature · Evidence links are not unique publications or diagnoses.', 'DPV、EPPO 与文献 · 证据关联数并非去重文献数，也不是诊断结论。'),
      vector: T('Curated vector records · Counts are distinct within a label, not across labels.', '整理后的媒介记录 · 在单个标签内去重，不跨标签去重。'),
      transmission: T('Curated transmission records · Categories can overlap. Counts describe the index only.', '整理后的传播记录 · 类别可重叠，计数仅描述当前索引。'),
      control: T('Curated control records · Strategy categories can overlap. Link totals are not unique species.', '整理后的防控记录 · 策略类别可重叠，关联总数并非去重物种数。'),
      quarantine: T('Curated regulatory records · Includes quarantine and other regulatory statuses. Counts are not legal determinations.', '整理后的监管记录 · 含检疫及其他官方管控状态。统计不代表法律判定。')
    };
    const citationScope = T('Plant-virus directory, not the full portal reference set. Counts can overlap across topics.', '本页采用植物病毒目录口径，并非门户全部参考集。不同主题可重复计数。');
    const scope = sourceNotes[dim] || citationScope;
    // /1 snapshots predate the optional taxonomy_release field. Use a named
    // baseline only for builds with a recorded version, never infer it from a count.
    const taxonomy = t.taxonomy_release ? 'ICTV ' + t.taxonomy_release :
      (t.families != null ? 'ICTV' : T('ICTV baseline unavailable', 'ICTV 基线不可用'));
    function hostScope() {
      const n = entities('host');
      return n < t.hosts ? T('Top ' + fmt(n) + ' of ' + fmt(t.hosts) + ' host species', '宿主物种展示前 ' + fmt(n) + ' / 共 ' + fmt(t.hosts) + ' 种') : T(fmt(n) + ' host species', fmt(n) + ' 种宿主');
    }
    function coverageRows(hub) {
      const c = hub.overview.covered, total = t.records;
      if (c.iso3 > c.location || !Number.isSafeInteger(total) || total < 0) throw new Error('Invalid record population');
      return [
        ['year', T('Usable year', '有效年份')], ['molecule', T('Molecule type', '分子类型')],
        ['location', T('Location label', '地理标签')], ['iso3', T('ISO-3 location', 'ISO-3 地理编码')]
      ].map(([key, label]) => {
        const n = c[key];
        if (!Number.isSafeInteger(n) || n < 0 || n > total) throw new Error('Invalid record coverage');
        return { key, label, n, gap: total - n, total, percent: total ? (100 * n / total).toFixed(2) + '%' : '—' };
      });
    }
    function dataTable(parent, rows, caption) {
      const wrap = document.createElement('div'); wrap.className = 'ex-data-table';
      wrap.tabIndex = 0; wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', caption);
      wrap.innerHTML = '<table><caption class="ex-sr">' + esc(caption) + '</caption><thead><tr>' +
        rows[0].map(head => '<th scope="col">' + esc(head) + '</th>').join('') + '</tr></thead><tbody>' +
        rows.slice(1).map(row => '<tr>' + row.map((v, i) => i ? '<td>' + esc(v) + '</td>' : '<th scope="row">' + esc(v) + '</th>').join('') + '</tr>').join('') + '</tbody></table>';
      parent.append(wrap);
    }
    function report() {
      const { body } = dialog(T('Data coverage & quality', '数据覆盖度与质量'), true);
      const release = paragraph(body, fmtStamp + '  ·  ' + taxonomy);
      release.className = 'ex-eyebrow';
      paragraph(body, citationScope);
      const portal = document.createElement('p'); portal.hidden = true; body.append(portal);
      fetch('/data/site_stats.json', { cache: 'no-cache' }).then(r => r.ok ? r.json() : null).then(s => {
        if (!s || !s.species || s.species === t.species) return;
        portal.hidden = false; portal.textContent = T('Explore: ' + fmt(t.species) + ' species. Portal reference set: ' + fmt(s.species) + ' (separate scope).', 'Explore 目录：' + fmt(t.species) + ' 个物种。门户参考集：' + fmt(s.species) + ' 个物种（独立口径）。');
      }).catch(() => {});
      const coverage = document.createElement('section'); body.append(coverage);
      coverage.className = 'ex-coverage-table';
      paragraph(coverage, T('Loading coverage…', '正在加载覆盖统计…'));
      function heading(container, text) {
        const h = document.createElement('h3'); h.textContent = text; container.append(h);
      }
      heading(body, T('Counting rules', '统计口径'));
      const location = entities('country');
      const facts = [
        [T('Taxonomy', '分类'), taxonomy + T(' · ' + fmt(t.families) + ' families and ' + fmt(t.genera) + ' genera. The directory has ' + fmt(t.family_labels) + ' family and ' + fmt(t.genus_labels) + ' genus labels, including unclassified names.', ' · ' + fmt(t.families) + ' 科、' + fmt(t.genera) + ' 属。目录含 ' + fmt(t.family_labels) + ' 个科标签、' + fmt(t.genus_labels) + ' 个属标签，包括未分类名称。')],
        [T('Locations', '地理'), T(fmt(t.countries) + ' of ' + fmt(location) + ' location labels have ISO-3 codes. The rest are retained in the table.', '共 ' + fmt(location) + ' 个地理标签，其中 ' + fmt(t.countries) + ' 个已映射 ISO-3 编码，其余仍在表中。')],
        [T('Host directory', '宿主目录'), hostScope() + '. ' + sourceNotes.host],
        [T('Dates', '日期'), sourceNotes.time + T(' Observed years: ' + t.year_min + '–' + t.year_max + '; accepted date window: 1900–' + stamp.slice(0, 4) + '. Years refer to collection date, or public release date when missing. The final year may be incomplete.', ' 实际年份：' + t.year_min + '–' + t.year_max + '；允许范围：1900–' + stamp.slice(0, 4) + '。年份取采集年，缺失时取公开发布年。末年可能不完整。')]
      ];
      const dl = document.createElement('dl'); dl.className = 'ex-defs';
      dl.innerHTML = facts.map(([k, v]) => '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>').join(''); body.append(dl);
      const sources = document.createElement('details');
      sources.innerHTML = '<summary>' + T('Sources by topic', '各主题数据来源') + '</summary>';
      const notes = document.createElement('dl'); notes.className = 'ex-defs';
      notes.innerHTML = ORDER.map(k => {
        const d = payload.dimensions[k] || payload.nav[k];
        const name = isZh() ? (d.title_zh || d.zh) : (d.title_en || d.en);
        return '<dt><a href="/explore/' + META[k].path + '">' + esc(name) + '</a></dt><dd>' + esc(sourceNotes[k]) + '</dd>';
      }).join('');
      sources.append(notes); body.append(sources);
      heading(body, T('Version history & changes', '版本历史与更新日志'));
      const history = document.createElement('div'); body.append(history);
      function timeline(hub) {
        const entries = hub?.history?.length ? hub.history : [{ generated_at: stamp, records: t.records, species: t.species }];
        const delta = (now, prev) => prev == null ? '' : ' (' + (now > prev ? '+' : '') + fmt(now - prev) + ')';
        dataTable(history, [[T('Snapshot (UTC)', '快照（UTC）'), T('Source', '来源'), T('Species', '物种'), T('Records', '记录')],
          ...entries.map((item, i) => {
            const prev = entries[i + 1];
            const source = item.source ? T('Published overview', '已发布总览') : T('Index build', '索引构建');
            return [item.generated_at.replace('T', ' ').replace('Z', ''), source, fmt(item.species) + delta(item.species, prev?.species), fmt(item.records) + delta(item.records, prev?.records)];
          })], T('Snapshot log', '快照记录'));
        paragraph(history, T('Changes in parentheses compare directory totals, not biological trends. Links open current data. This log does not archive older tables.', '括号内为相邻版本的目录总数差值，不代表生物学趋势。链接打开当前数据，日志不存储历史明细表。'));
        for (const item of entries.filter(e => e.source && e.observed_on)) {
          paragraph(history, T('Published totals observed on ', '已发布总数核对日期：') + item.observed_on + ' · ' + item.source);
        }
        paragraph(history, T('Explorer 2.0 · Added coverage reporting, bilingual topic search and citable exports. First records are now distinguished from discoveries.', '浏览器 2.0 · 新增覆盖度报告、双语主题搜索和可引用导出；区分库内首次记录与发现时间。'));
      }
      summary().then(hub => {
        const metrics = coverageRows(hub);
        coverage.replaceChildren();
        heading(coverage, T('Coverage of ' + fmt(t.records) + ' GenBank records', '记录覆盖率 · ' + fmt(t.records) + ' 条 GenBank 记录'));
        const rows = [[T('Field', '字段'), T('Included', '已计入'), T('Not counted', '未计入'), T('Coverage', '覆盖率')], ...metrics.map(m => [m.label, fmt(m.n), fmt(m.gap), m.percent])];
        dataTable(coverage, rows, T('Record coverage', '记录覆盖率'));
        paragraph(coverage, T('Each percentage uses all indexed GenBank records. Excluded records can be missing, invalid or unmapped. ISO-3 is a subset of locations. Rows must not be summed.', '各项均以全部 GenBank 记录为分母。未计入包括缺失、无效或未映射等情况；ISO-3 为地理标签子集，各行不可相加。'));
        if (hub.overview.first_records != null) paragraph(coverage, T(fmt(hub.overview.first_records) + ' species have a first dated record. This is a species count, not a record count.', '有 ' + fmt(hub.overview.first_records) + ' 个物种具备最早有效年份记录，单位为物种，不是记录条数。'));
        coverage.append(button(T('Download report', '下载报告'), 'download', () => save(prefix + '-coverage.json', JSON.stringify({
          generated_at: stamp, totals: t, record_coverage: metrics, species_with_dated_records: hub.overview.first_records,
          denominator: 'All indexed GenBank records. Fields overlap; ISO-3 is a subset of location labels.',
          sources: sourceNotes, history: hub.history || []
        }, null, 2), 'application/json')));
        timeline(hub);
      }).catch(() => {
        coverage.textContent = T('No matching coverage report for this snapshot. Reload to retry.', '未取得同版本覆盖报告，请刷新后重试。'); timeline(null);
      });
    }

    const personalNote = T('Saved and recent topics stay in this browser. Links omit that selection.', '收藏和最近浏览仅保存在本浏览器，分享链接不包含这两种分组。');
    const personal = () => !dim && ['saved', 'recent'].includes(ctx.viewState?.().group);
    function viewLink() {
      if (ctx.flush) ctx.flush();
      const url = new URL(location.href);
      url.searchParams.delete('embed');
      if (stamp) url.searchParams.set('snapshot', stamp);
      if (!dim) {
        url.searchParams.set('view', $id('cards').dataset.layout || 'grid');
        if (['saved', 'recent'].includes(url.searchParams.get('group'))) url.searchParams.delete('group');
      }
      return url.href;
    }
    function citations(link) {
      const today = new Date().toISOString().slice(0, 10);
      const name = 'PVDP Virus Explorer' + (dim ? ': ' + (payload.dimensions[dim].title_en || title) : '');
      const bibName = name.replace(/[&%$#_{}]/g, c => '\\' + c);
      const note = 'Data snapshot ' + fmtStamp + '; accessed ' + today;
      const bib = '@misc{pvdp_' + (dim || 'explore') + '_' + date.replace(/-/g, '') + ',\n' +
        '  author = {{Plant Virus Database Platform}},\n  title = {{' + bibName + '}},\n' +
        '  year = {' + date.slice(0, 4) + '},\n  url = {' + link + '},\n  note = {' + note + '}\n}';
      const ris = ['TY  - DATA', 'TI  - ' + name, 'AU  - Plant Virus Database Platform', 'PY  - ' + date.slice(0, 4), 'UR  - ' + link, 'N1  - ' + note, 'ER  - '].join('\r\n');
      return { text: T('Plant Virus Database Platform. ' + name + '. ' + note + '. ' + link,
        '植物病毒数据库平台（PVDP）. ' + (dim ? '病毒浏览器：' : '') + title + '。数据快照：' + fmtStamp + '；访问日期：' + today + '。' + link), bib, ris };
    }
    function cite() {
      const c = citations(viewLink());
      const { body } = dialog(T('Cite this view', '引用当前视图'));
      const text = paragraph(body, c.text); text.className = 'ex-citation';
      const choices = document.createElement('div'); choices.className = 'ex-actions';
      choices.append(button(T('Copy citation', '复制引用'), 'copy', () => copy(c.text)),
        button('BibTeX', 'download', () => save(prefix + '.bib', c.bib, 'application/x-bibtex')),
        button('RIS', 'download', () => save(prefix + '.ris', c.ris, 'application/x-research-info-systems')));
      body.append(choices);
      if (personal()) paragraph(body, personalNote);
      paragraph(body, T('Links reopen the filters on the current data. Keep the data package to preserve these exact counts.', '链接在最新数据上恢复筛选条件。要保留本次准确计数，请一并保存数据包。'));
    }
    function exportTable(format, table = dataset(), name = prefix) {
      const [columns, ...rows] = table;
      if (format === 'csv' || format === 'tsv') {
        save(name + '.' + format, delimited(table, format === 'tsv' ? '\t' : ','), format === 'tsv' ? 'text/tab-separated-values;charset=utf-8' : 'text/csv;charset=utf-8'); return;
      }
      const link = viewLink(), citation = citations(link);
      const meta = {
        schema: 'pvdp-explore-export/1', view: dim || 'overview', title, snapshot: stamp, taxonomy,
        exported_at: new Date().toISOString(), language: isZh() ? 'zh' : 'en', url: link,
        filters: Object.fromEntries(new URL(link).searchParams), row_count: rows.length, columns,
        scope: dim ? $id('scopeNote').textContent : scope, snapshot_totals: t, citation: citation.text,
        view_state: dim ? {
          query: state.q, sort: state.sort, page: state.page, page_size: state.pageSize,
          granularity: dim === 'time' ? state.granularity : undefined,
          level: dim === 'host' ? state.hostLevel : undefined,
          rank: dim === 'taxonomy' ? state.rank : undefined,
          family: dim === 'taxonomy' ? state.family : undefined,
          status: dim === 'quarantine' ? state.status : undefined
        } : ctx.viewState(),
        selection: dim ? 'All filtered table rows, not just the visible page. Separate charts and tools are not table filters.' : 'Visible directory topics. Counts have topic-specific units. Coverage and annual totals use the full snapshot.',
        sources: dim ? { [dim]: sourceNotes[dim] } : sourceNotes
      };
      if (personal()) meta.selection += ' ' + personalNote;
      if (!dim && payload.overview) meta.annual_scope = 'Only years with indexed records are listed; the chart fills gaps with zero.';
      if (dim === 'host') { meta.display_limit_per_rank = t.host_limit || 500; meta.host_species_in_directory = t.hosts; }
      const files = {
        'data.csv': delimited(table), 'metadata.json': JSON.stringify(meta, null, 2),
        'citation.bib': citation.bib, 'citation.ris': citation.ris,
        'README.txt': [title, citation.text, meta.scope, meta.selection, T('UTF-8 CSV. See metadata.json for the snapshot, source and filters.', 'CSV 使用 UTF-8 编码。快照、来源和筛选条件见 metadata.json。')].join('\n\n')
      };
      if (!dim && payload.overview) {
        files['annual.csv'] = delimited([['year', 'records'], ...payload.overview.annual]);
        files['coverage.csv'] = delimited([['field', 'included', 'not_counted', 'total'], ...coverageRows(payload).map(m => [m.key, m.n, m.gap, m.total])]);
      }
      save(name + '.zip', bundle(files));
    }
    function exportOptions() {
      if (ctx.flush) ctx.flush();
      const table = dataset(), count = table.length - 1;
      const { body } = dialog(T('Export this view', '导出当前视图'));
      paragraph(body, dim ? T(fmt(count) + ' filtered rows across all pages.', '导出全部分页中匹配的 ' + fmt(count) + ' 行。') : T(fmt(count) + ' visible topics.', '当前可见 ' + fmt(count) + ' 个主题。'));
      if (!dim && payload.overview) paragraph(body, T('The package also includes the full annual and coverage summaries.', '数据包另含未筛选的年度记录和覆盖度汇总。'));
      if (personal()) paragraph(body, personalNote);
      paragraph(body, dim ? $id('scopeNote').textContent : scope);
      const actions = document.createElement('div'); actions.className = 'ex-actions';
      for (const type of ['csv', 'tsv', 'zip']) {
        const name = type === 'zip' ? T('Data + metadata (.zip)', '数据与元数据 (.zip)') : type.toUpperCase();
        const b = button(name, 'download', () => exportTable(type));
        b.disabled = !count; actions.append(b);
      }
      body.append(actions);
      paragraph(body, T('ZIP includes CSV, metadata, citation files and a README.', 'ZIP 内含 CSV、元数据、引用文件及说明文档。'));
      paragraph(body, fmtStamp).className = 'ex-eyebrow';
    }
    const actions = $id('viewActions');
    // Dock the portal launcher next to page tools until the user drags it.
    // Leaving it floating by default obscures the last KPI or star on phones.
    const launcher = $id('pvai-btn');
    if (launcher && !launcher.style.left) actions.append(launcher);
    const badge = button(T('Snapshot ', '快照 ') + date, 'calendar', report);
    badge.title = T('Version history', '版本历史') + ' · ' + fmtStamp;
    badge.classList.add('ex-date'); actions.append(badge);
    if (dim) { remember(dim); actions.append(star(dim, title)); }
    const share = button(T('Share', '分享'), 'share', () => copy(viewLink(), personal() ? T('Link copied. ', '链接已复制。') + personalNote : ''));
    share.title = T('Copy a link to this view', '复制当前视图链接');
    actions.append(button(T('Data & methods', '数据与方法'), 'info', report), share,
      button(T('Cite', '引用'), 'cite', cite), button(T('Export', '导出'), 'download', exportOptions));
    const version = new URLSearchParams(location.search).get('snapshot');
    if (version && version !== stamp) {
      const warning = document.createElement('p'); warning.className = 'notice'; warning.setAttribute('role', 'status');
      warning.textContent = T('This link refers to another snapshot. The current data are from ', '此链接引用了其他快照，当前显示数据版本为 ') + fmtStamp;
      actions.parentElement.after(warning);
    }
    $id('generated').textContent = fmtStamp || '—';
    $id('generated').dateTime = stamp;
    if (dim) {
      const target = $id('scopeNote');
      function updateScope() {
        let text = scope;
        if (dim === 'host') text = (state.hostLevel === 'species' ? hostScope() : T('Up to ' + fmt(t.host_limit || 500) + ' entries per rank', '每级最多展示 ' + fmt(t.host_limit || 500) + ' 个条目')) + ' · ' + scope;
        if (dim === 'country') text = T(fmt(t.countries) + ' ISO-3 mappings / ' + fmt(entities('country')) + ' labels. ', fmt(entities('country')) + ' 个标签中 ' + fmt(t.countries) + ' 个有 ISO-3 编码。') + scope;
        if (dim === 'taxonomy') text = taxonomy + ' · ' + T(fmt(t.families) + ' families, ' + fmt(t.genera) + ' genera. ', fmt(t.families) + ' 科、' + fmt(t.genera) + ' 属。') + scope;
        target.textContent = text;
      }
      updateScope(); ctx.updateScope = updateScope;
    }
    return { button, icon, save, copy, notice, report, dialog, paragraph, dataTable, exportTable,
      read, store, collection, remember, star, summary, coverageRows, hostScope, entities,
      sourceNotes, taxonomy, scope, prefix, date, stamp, fmtStamp, viewLink, dataset };
  }
  window.PVExploreResearch = create;
})();
