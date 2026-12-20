/* Explore landing page. The snapshot includes just year totals and coverage,
 * so the hub does not need Plotly or a download of every dimension. */
window.PVExploreHub = function (ctx, ui, figures) {
  'use strict';
  const { T, fmt, esc, $id, payload, ORDER, META, isZh, countLine } = ctx;
  const { button, icon, read, store, collection, entities } = ui;
  const totals = payload.totals;
  const params = new URLSearchParams(location.search);
  const groups = {
    all: T('All', '全部'), classification: T('Classification & genome', '分类与基因组'),
    records: T('Time & geography', '时间与地理'), biology: T('Biological knowledge', '生物学知识'),
    regulation: T('Control & regulation', '管控与监管'), saved: T('Saved', '收藏'), recent: T('Recent', '最近浏览')
  };
  // Bilingual aliases stay independent of the current UI language. The footer
  // is deliberately specific to the unit, not a sample of unrelated row tags.
  const topics = {
    taxonomy: ['classification', 'Species and record counts by directory label.', '按目录中的科属标签查看物种数与记录数。', 'classification taxonomy ICTV 分类 系统分类 病毒科 病毒属'],
    structure: ['classification', 'Genome classes from segment annotations.', '按节段注释查看基因组结构类别。', 'segmentation genome segments 基因组结构 节段'],
    genome: ['classification', 'GenBank annotations grouped by molecule type.', '按分子类型汇总 GenBank 注释。', 'molecule genome 基因组 分子类别 RNA DNA'],
    time: ['records', 'Records and first dated records by year, five years or decade.', '按年、五年或十年查看记录数和库内首次记录物种数。', 'date timeline temporal years 年份 年代 日期 时间 趋势'],
    country: ['records', 'Location labels and their ISO-3 mappings.', '查看地理标签及其 ISO-3 编码。', 'countries regions geography map 地图 地理 区域 国家 地区'],
    host: ['biology', 'Browse the directory by species, genus, family or order.', '按种、属、科、目切换宿主目录层级。', 'host hosts 寄主 宿主 植物'],
    symptom: ['biology', 'Terms and evidence from annotated references.', '汇总文献及图注中的症状术语与证据。', 'symptoms signs 症状 病症'],
    vector: ['biology', 'Recorded vector taxa by taxonomic group.', '按分类群查看收录的媒介条目。', 'vectors 媒介 介体'],
    transmission: ['biology', 'Literature labels grouped by transmission category.', '查看文献整理的传播类别及统计。', 'transmission routes 传播 传染'],
    control: ['regulation', 'Curated management and regulatory categories.', '查看整理后的防控与监管类别。', 'management strategies control 防控 管理 管控'],
    quarantine: ['regulation', 'Official status labels and jurisdiction counts.', '按官方管控状态查看辖区统计。', 'quarantine regulated RNQP 检疫 管制 监管'],
    profile: ['classification', 'Open the directory of individual virus dossiers.', '前往单个病毒的档案目录。', 'profiles dossiers species directory 档案 单病毒 物种目录']
  };
  const cards = $id('cards'), search = $id('dimension-search'), clear = $id('dimension-clear');
  let group = Object.hasOwn(groups, params.get('group')) ? params.get('group') : 'all';
  let mode = (params.get('view') || read('layout')) === 'list' ? 'list' : 'grid';
  let span = params.get('range') === 'all' ? 'all' : '30';
  let visible = [];
  const normalize = s => s.normalize('NFKC').toLowerCase().replace(/[\s/&_-]+/g, ' ').trim();
  function writeURL() {
    const p = new URLSearchParams();
    if (search.value.trim()) p.set('q', search.value.trim());
    if (group !== 'all') p.set('group', group);
    if (mode === 'list' || params.has('view')) p.set('view', mode);
    if (span === 'all') p.set('range', 'all');
    for (const k of ['snapshot', 'embed']) if (params.has(k)) p.set(k, params.get(k));
    const url = location.pathname + (p.size ? '?' + p : '') + location.hash;
    history.replaceState(null, '', url);
  }
  function stat(n, name, href) {
    return '<a class="stat" href="' + href + '"><b>' + fmt(n) + '</b><span>' + esc(name) + '</span></a>';
  }
  $id('stats').innerHTML = stat(totals.species, T('Plant virus species', '植物病毒物种'), '/viruspage/') +
    stat(totals.records, T('GenBank records', 'GenBank 记录'), '/explore/time/') +
    stat(totals.families, T('Families', '病毒科') + ' · ' + ui.taxonomy, '/explore/taxonomy/') +
    stat(totals.years, T('Years with records', '有记录的年份') + ' · ' + (totals.year_min ?? '—') + '–' + (totals.year_max ?? '—'), '/explore/time/');
  $id('stats').setAttribute('aria-busy', 'false');
  $id('qualityOpen').addEventListener('click', ui.report);
  $id('dimension-filter').hidden = false;
  $id('dimension-filter').insertAdjacentHTML('afterbegin', icon('search'));
  search.value = params.get('q') || '';
  const groupsEl = $id('topicGroups');
  Object.entries(groups).forEach(([key, label]) => {
    const b = button(label, key === 'saved' ? 'star' : key === 'recent' ? 'recent' : '', () => {
      group = key; filter();
    });
    b.dataset.group = key; b.setAttribute('aria-controls', 'cards'); groupsEl.append(b);
  });
  for (const opt of ['grid', 'list']) {
    const label = opt === 'grid' ? T('Grid view', '网格视图') : T('List view', '列表视图');
    const b = button(label, opt, () => {
      mode = opt; store('layout', opt); filter();
    }, true);
    b.dataset.mode = opt; b.setAttribute('aria-controls', 'cards'); $id('viewMode').append(b);
  }
  const records = [...ORDER, 'profile'].map(k => {
    const [section, en, zh, aliases] = topics[k];
    const d = payload.dimensions[k] || { title_en: 'Virus profiles', title_zh: '病毒档案' };
    const title = isZh() ? (d.title_zh || d.title_en) : d.title_en;
    const url = k === 'profile' ? '/viruspage/' : '/explore/' + META[k].path;
    const item = document.createElement('article'); item.className = 'ex-topic'; item.dataset.topic = k;
    const link = document.createElement('a');
    link.className = 'card card-link' + (k === 'profile' ? ' card-profile' : '');
    link.href = url; link.setAttribute('aria-label', title); link.setAttribute('aria-describedby', 'count-' + k);
    const count = k === 'profile' ? '<b>' + fmt(totals.species) + '</b> ' + T('profiles', '份档案') : countLine(k, d, totals);
    link.innerHTML = '<span class="ic" aria-hidden="true">' + (META[k]?.icon || '🗂') + '</span><h3>' + esc(title) + '</h3>' +
      '<p class="desc">' + esc(T(en, zh)) + '</p><span id="count-' + k + '" class="count">' + count + '</span><span class="ex-arrow">' + icon('arrow') + '</span>';
    if (k === 'profile') link.addEventListener('click', () => ui.remember(k));
    item.append(link, ui.star(k, title, () => {
      const before = visible.indexOf(k); filter();
      if (item.hidden) (cards.querySelectorAll('article:not([hidden]) .ex-star')[Math.min(before, visible.length - 1)] || groupsEl.querySelector('[aria-pressed=true]')).focus();
    }));
    cards.append(item);
    const words = normalize([d.title_en, d.title_zh, d.desc_en, d.desc_zh, aliases, en, zh].join(' '));
    return { k, title, item, section, words, url, count: link.querySelector('.count').textContent };
  });
  function reset() { group = 'all'; search.value = ''; filter(); search.focus(); }
  function filter() {
    const tokens = normalize(search.value).split(' ').filter(Boolean), personal = group === 'recent' || group === 'saved';
    const selected = personal ? collection(group) : [];
    visible = [];
    for (const b of groupsEl.children) b.setAttribute('aria-pressed', String(b.dataset.group === group));
    for (const b of $id('viewMode').children) b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
    cards.dataset.layout = mode;
    const ordered = group === 'recent' ? [...records].sort((a, b) => selected.indexOf(a.k) - selected.indexOf(b.k)) : records;
    ordered.forEach(({ k, section, words, item }, index) => {
      const match = (group === 'all' || (personal ? selected.includes(k) : section === group)) && tokens.every(q => words.includes(q));
      item.hidden = !match;
      if (cards.children[index] !== item) cards.insertBefore(item, cards.children[index]);
      if (match) visible.push(k);
    });
    const n = visible.length;
    clear.hidden = !search.value;
    $id('topic-count').textContent = T(n + (n === 1 ? ' topic' : ' topics'), n + ' 个主题');
    const empty = $id('topic-empty'); empty.hidden = !!n;
    if (!n) {
      empty.textContent = personal && !selected.length ? (group === 'saved' ? T('Save topics with the star on a card.', '点击主题上的星标即可收藏。') : T('Open a topic to see it here.', '浏览过的主题会显示在这里。')) : T('No matching topics. Try a shorter term or clear the filters.', '未找到匹配主题，试试更短的关键词或重置筛选。');
      empty.append(button(T('Show all topics', '查看全部主题'), '', reset));
    }
    const privacy = $id('topicPrivacy'); privacy.hidden = !personal;
    if (personal) {
      privacy.textContent = T('Saved and recent topics stay in this browser. Shared links omit these personal groups.', '收藏及最近浏览仅保存在当前浏览器。分享链接不包含个人分组。');
      if (group === 'recent' && selected.length) privacy.append(button(T('Clear recent', '清空最近浏览'), '', () => {
        store('recent', '[]'); filter(); groupsEl.querySelector('[aria-pressed=true]').focus();
      }));
    }
    writeURL();
  }
  ctx.getTable = () => [['topic', 'title', 'scope', 'path'], ...visible.map(k => {
    const r = records.find(x => x.k === k); return [k, r.title, r.count, r.url];
  })];
  ctx.viewState = () => ({ group, query: search.value.trim(), layout: mode, annual_range: span, topics: visible.slice() });
  clear.addEventListener('click', () => { search.value = ''; filter(); search.focus(); });
  search.addEventListener('input', filter);
  search.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if (e.key === 'Escape') { e.preventDefault(); clear.click(); }
    if (e.key === 'Enter') { e.preventDefault(); cards.querySelector('article:not([hidden]) a')?.focus(); }
  });
  filter();
  // Preserve keyboard focus across bfcache restoration and other open tabs.
  function refreshLocal() {
    const saved = collection('saved');
    records.forEach(({ item, k, title }) => {
      const b = item.querySelector('.ex-star');
      if ((b.getAttribute('aria-pressed') === 'true') !== saved.includes(k)) b.replaceWith(ui.star(k, title, filter));
    });
    if (['saved', 'recent'].includes(group)) filter();
  }
  window.addEventListener('pageshow', e => { if (e.persisted) refreshLocal(); });
  window.addEventListener('storage', e => { if (e.key?.startsWith('pvdp.explore.')) refreshLocal(); });

  const trend = $id('trendChart'), quality = $id('qualityChart');
  const range = $id('yearRange');
  const periodNote = T('Collection year, otherwise public release year. Zero means no indexed records, not absence. The latest year may be incomplete.', '优先使用采集年份，缺失时用公开发布年份。零表示未收录记录，不代表不存在。末年可能不完整。');
  const qualityNote = T('Percent of all indexed GenBank records. Fields overlap; ISO-3 is a subset of location labels.', '各项均以全部 GenBank 记录为分母。字段可重叠，ISO-3 是地理标签的子集。');
  const svg = (w, h, name, body, tab = false) =>
    '<svg xmlns="http://www.w3.org/2000/svg" class="ex-chart" width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="' + esc(name) + '"' + (tab ? ' tabindex="0"' : '') + ' font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="12" fill="#3f596c"><title>' + esc(name) + '</title>' + body + '</svg>';
  const text = (x, y, str, anchor = 'start', more = '') => '<text x="' + x + '" y="' + y + '" text-anchor="' + anchor + '" ' + more + '>' + esc(str) + '</text>';
  function initGraphs(hub) {
    payload.overview = hub.overview;
    const metrics = ui.coverageRows(hub);
    const annual = hub.overview.annual;
    if (!annual.length) throw new Error('No time series');
    const latest = annual.at(-1)[0], first = annual[0][0];
    const byYear = new Map(annual);
    let annualRows = [];
    function drawTrend() {
      const minYear = span === 'all' ? first : Math.max(first, latest - 29);
      const amount = latest - minYear + 1;
      annualRows = Array.from({ length: amount }, (_, i) => [minYear + i, byYear.get(minYear + i) || 0]);
      const max = Math.max(1, ...annualRows.map(r => r[1]));
      const mag = 10 ** Math.floor(Math.log10(max / 3));
      const step = Math.max(1, Math.ceil(max / 3 / mag) * mag);
      const w = Math.max(220, trend.clientWidth), h = trend.clientHeight || 176;
      const margin = w < 365 ? 35 : 47, base = h - 26, plotH = base - 13;
      const slot = (w - margin - 12) / amount, bw = Math.max(1, slot * 0.68);
      let shapes = '';
      for (let i = 0; i <= 3; i++) {
        const y = base - plotH * i / 3, v = step * i;
        const label = v && v % 1000 === 0 ? (v / 1000) + 'k' : fmt(v);
        shapes += '<path d="M' + margin + ' ' + y + 'H' + (w - 9) + '" stroke="' + (i ? '#dce6ec' : '#b8ccd7') + '" stroke-dasharray="' + (i ? '3 3' : 'none') + '"/>' + text(margin - 8, y + 4, label, 'end');
      }
      const tickStep = Math.max(1, Math.ceil(amount / Math.floor((w - margin) / 54)));
      annualRows.forEach(([year, n], i) => {
        const x = margin + (i + 0.5) * slot, height = n ? Math.max(1, n * plotH / (step * 3)) : 0;
        shapes += '<rect x="' + (x - bw / 2) + '" y="' + (base - height) + '" width="' + bw + '" height="' + height + '" rx="' + Math.min(2.5, bw / 3) + '" fill="#087f78"/>';
        if ((i % tickStep === 0 && amount - i > tickStep * 0.75) || i === amount - 1) {
          shapes += text(i === amount - 1 ? w - 7 : x, h - 5, year, i === amount - 1 ? 'end' : 'middle');
        }
      });
      const summary = T('GenBank records by year. Use arrow keys to read counts.', 'GenBank 年度记录数。用左右方向键读取计数。');
      trend.innerHTML = svg(w, h, summary, shapes + '<rect data-interactive width="' + slot + '" height="' + plotH + '" y="13" fill="#154d72" opacity="0"/>', true) + '<output hidden class="ex-tooltip"></output>';
      const graph = trend.firstElementChild, cursor = graph.lastElementChild, tip = trend.lastElementChild;
      let selected = amount - 1;
      function point(i) {
        selected = Math.max(0, Math.min(amount - 1, i));
        const [year, n] = annualRows[selected];
        const x = margin + selected * slot;
        cursor.setAttribute('x', x); cursor.setAttribute('opacity', '.14');
        tip.hidden = false; tip.textContent = year + ' · ' + fmt(n) + T(' records', ' 条记录');
        tip.style.left = Math.max(0, Math.min(w - tip.offsetWidth, x + slot / 2 - tip.offsetWidth / 2)) + 'px';
      }
      function hide() { tip.hidden = true; cursor.setAttribute('opacity', '0'); }
      graph.addEventListener('pointermove', e => point(Math.floor((e.clientX - graph.getBoundingClientRect().left - margin) / slot)));
      graph.addEventListener('pointerleave', hide); graph.addEventListener('blur', hide);
      graph.addEventListener('focus', () => point(selected));
      graph.addEventListener('keydown', e => {
        if (e.key === 'Escape') hide();
        const targets = { ArrowLeft: selected - 1, ArrowRight: selected + 1, Home: 0, End: amount - 1 };
        if (Object.hasOwn(targets, e.key)) { e.preventDefault(); point(targets[e.key]); }
      });
      $id('trendNote').textContent = minYear + '–' + latest + T(' · Last year may be incomplete', ' · 末年可能不完整');
      for (const b of range.children) b.setAttribute('aria-pressed', String(b.dataset.span === span));
    }
    function drawQuality() {
      const w = Math.max(220, quality.clientWidth), h = quality.clientHeight || 176;
      let shapes = '';
      metrics.forEach(({ label, percent, n, total }, i) => {
        const y = i * (h / 4) + 14;
        const count = w >= 310 ? text(w - 73, y, fmt(n), 'end', 'fill="#47657a"') : '';
        shapes += text(0, y, label, 'start', 'font-size="13" font-weight="500" fill="#203f54"') + count +
          text(w - 1, y, percent, 'end', 'font-size="13" font-weight="650" fill="#173e58"') +
          '<rect x="0" y="' + (y + 8) + '" width="' + w + '" height="7" rx="3.5" fill="#e6edf2"/>' +
          '<rect x="0" y="' + (y + 8) + '" width="' + (total ? n / total * w : 0) + '" height="7" rx="3.5" fill="#2575a7"/>';
      });
      quality.innerHTML = svg(w, h, metrics.map(m => m.label + ' ' + m.percent).join('; '), shapes);
      $id('qualityNote').textContent = T('Of ', '共 ') + fmt(totals.records) + T(' records', ' 条记录');
    }
    if (latest - first >= 30) for (const period of ['30', 'all']) {
      const b = button(period === 'all' ? T('All years', '全部') : T('30 years', '近 30 年'), '', () => {
        span = period; writeURL(); drawTrend();
      });
      b.dataset.span = period; range.append(b);
    }
    figures.attach({ panel: $id('trendFigure'), el: trend, data: () => [[T('Year', '年份'), T('GenBank records', 'GenBank 记录')], ...annualRows],
      description: () => annualRows[0][0] + '–' + latest + ' · ' + periodNote });
    figures.attach({ panel: $id('qualityFigure'), el: quality, data: () => [[T('Field', '字段'), T('Included', '计入'), T('Not counted', '未计入'), T('Records', '记录数'), T('Coverage', '覆盖率')], ...metrics.map(m => [m.label, m.n, m.gap, m.total, m.percent])],
      description: () => fmt(totals.records) + ' GenBank · ' + qualityNote });
    drawTrend(); drawQuality();
    const observer = new ResizeObserver(entries => {
      for (const e of entries) if (e.contentRect.width) (e.target === trend ? drawTrend : drawQuality)();
    });
    observer.observe(trend); observer.observe(quality);
  }
  ui.summary().then(initGraphs).catch(() => {
    for (const el of [trend, quality]) el.textContent = T('No overview is available for this snapshot. The topics below remain accessible.', '当前快照暂无概览，仍可浏览下方主题。');
  }).finally(() => $id('overview').setAttribute('aria-busy', 'false'));
};
