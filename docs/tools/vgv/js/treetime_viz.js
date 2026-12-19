/* TreeTime result visualizations shared by VGV mul and Evolution result views.
 * Requires d3 v6, topojson-client, and the DOM ids used by mul/evolution pages.
 */
(function () {
    function plotSvg(id, W, H) {
      const el = document.getElementById(id);
      el.innerHTML = '';
      return d3.select(el).append('svg')
        .attr('viewBox', '0 0 ' + W + ' ' + H)
        .attr('height', H);
    }

    function renderTimeTreePlot(id, pd, tipStates) {
      const tips = (pd.tree && pd.tree.tips) || [];
      const segs = (pd.tree && pd.tree.segments) || [];
      if (!tips.length || !segs.length) {
        document.getElementById(id).innerHTML = '<div class="note">No dated tree coordinates.</div>';
        return;
      }
      const W = 680, H = Math.max(320, tips.length * 18 + 64);
      const m = {l: 10, r: 150, t: 16, b: 36};
      const xv = segs.flatMap(s => [s[0], s[2]]).concat(tips.map(t => t.x)).filter(v => v != null);
      let x0 = d3.min(xv), x1 = d3.max(xv);
      if (x1 - x0 < 1) { x0 -= 0.5; x1 += 0.5; }
      const x = d3.scaleLinear().domain([x0, x1]).range([m.l, W - m.r]);
      const y = d3.scaleLinear().domain([0, Math.max(1, tips.length - 1)]).range([m.t, H - m.b]);
      const svg = plotSvg(id, W, H);
      const g = svg.append('g');
      segs.forEach(s => {
        g.append('line').attr('x1', x(s[0])).attr('y1', y(s[1]))
          .attr('x2', x(s[2])).attr('y2', y(s[3]))
          .attr('stroke', '#2c3e50').attr('stroke-width', 1);
      });
      const regs = Array.from(new Set(tips.map(t => tipStates[t.name] || 'Unknown')));
      const palette = (d3.schemeTableau10 || []).concat(d3.schemeSet3 || ['#2c6e49', '#c0504d', '#4f81bd']);
      const color = d3.scaleOrdinal(palette).domain(regs);
      tips.forEach(t => {
        g.append('circle').attr('cx', x(t.x)).attr('cy', y(t.y)).attr('r', 3.2)
          .attr('fill', color(tipStates[t.name] || 'Unknown'));
        const nm = String(t.name || '');
        g.append('text').attr('x', x(t.x) + 5).attr('y', y(t.y) + 3)
          .attr('font-size', 10).attr('fill', '#3d4d5c')
          .text(nm.length > 22 ? nm.slice(0, 20) + '…' : nm);
      });
      g.append('g').attr('class', 'tt-axis')
        .attr('transform', 'translate(0,' + (H - m.b) + ')')
        .call(d3.axisBottom(x).ticks(6).tickFormat(d3.format('.0f')));
      g.append('text').attr('x', m.l).attr('y', H - 4)
        .attr('font-size', 10).attr('fill', '#7b8794').text(pd.axis_label || ((pd.tree && pd.tree.root_date != null) ? 'sampling year' : 'branch length'));
      g.append('text').attr('x', m.l).attr('y', 11)
        .attr('font-size', 10).attr('fill', '#7b8794')
        .text('root ' + (pd.tree.root_date != null ? Number(pd.tree.root_date).toFixed(1) : '—') +
          ' · tips ' + pd.tree.n_tips + (regs.length > 1 ? ' · tips coloured by trait' : ''));
    }

    function renderRttPlot(id, pd) {
      const pts = (pd.rtt && pd.rtt.points) || [];
      if (pts.length < 2) {
        document.getElementById(id).innerHTML = '<div class="note">No root-to-tip points.</div>';
        return;
      }
      const W = 500, H = 220, m = {l: 52, r: 14, t: 14, b: 38};
      const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
      let x0 = d3.min(xs), x1 = d3.max(xs), y0 = 0, y1 = d3.max(ys);
      if (x1 - x0 < 1e-9) { x0 -= 0.5; x1 += 0.5; }
      if (y1 <= 0) y1 = 1e-6;
      const x = d3.scaleLinear().domain([x0, x1]).range([m.l, W - m.r]);
      const y = d3.scaleLinear().domain([0, y1 * 1.08]).range([H - m.b, m.t]);
      const svg = plotSvg(id, W, H);
      const g = svg.append('g');
      g.selectAll('circle').data(pts).enter().append('circle')
        .attr('cx', d => x(d[0])).attr('cy', d => y(d[1])).attr('r', 4)
        .attr('fill', '#2e86c1').attr('opacity', 0.78);
      const fit = pd.rtt || {};
      if (fit.slope != null) {
        g.append('line').attr('x1', x(x0)).attr('y1', y(fit.intercept + fit.slope * x0))
          .attr('x2', x(x1)).attr('y2', y(fit.intercept + fit.slope * x1))
          .attr('stroke', '#c0392b').attr('stroke-width', 1.6).attr('stroke-dasharray', '5,4');
      }
      g.append('g').attr('class', 'tt-axis').attr('transform', 'translate(0,' + (H - m.b) + ')')
        .call(d3.axisBottom(x).ticks(5).tickFormat(d3.format('.1f')));
      g.append('g').attr('class', 'tt-axis').attr('transform', 'translate(' + m.l + ',0)')
        .call(d3.axisLeft(y).ticks(4).tickFormat(d3.format('.4f')));
      g.append('text').attr('x', m.l).attr('y', 11).attr('font-size', 10).attr('fill', '#7b8794')
        .text('RTT (fixed root) · R²=' + (fit.r2 != null ? Number(fit.r2).toFixed(3) : '—') +
          ' · slope=' + (fit.slope != null ? Number(fit.slope).toExponential(2) : '—'));
    }

    function renderLttPlot(id, pd) {
      const curve = (pd.ltt && pd.ltt.curve) || [];
      if (curve.length < 2) {
        document.getElementById(id).innerHTML = '<div class="note">No LTT curve.</div>';
        return;
      }
      const W = 500, H = 220, m = {l: 52, r: 14, t: 14, b: 38};
      const xs = curve.map(p => p.x), ns = curve.map(p => p.n);
      let x0 = d3.min(xs), x1 = d3.max(xs);
      if (x1 - x0 < 1e-9) { x0 -= 0.5; x1 += 0.5; }
      const x = d3.scaleLinear().domain([x0, x1]).range([m.l, W - m.r]);
      const y = d3.scaleLog().domain([1, Math.max(2, d3.max(ns))]).range([H - m.b, m.t]);
      const svg = plotSvg(id, W, H);
      const g = svg.append('g');
      const line = d3.line().x(d => x(d.x)).y(d => y(Math.max(1, d.n)));
      g.append('path').datum(curve).attr('d', line).attr('fill', 'none')
        .attr('stroke', '#6c3483').attr('stroke-width', 2);
      g.append('g').attr('class', 'tt-axis').attr('transform', 'translate(0,' + (H - m.b) + ')')
        .call(d3.axisBottom(x).ticks(5).tickFormat(d3.format('.0f')));
      g.append('g').attr('class', 'tt-axis').attr('transform', 'translate(' + m.l + ',0)')
        .call(d3.axisLeft(y).ticks(4).tickFormat(d3.format(',d')));
      g.append('text').attr('x', m.l).attr('y', 11).attr('font-size', 10).attr('fill', '#7b8794')
        .text('LTT · log N~t slope=' + (pd.ltt.log_linear_slope != null
          ? Number(pd.ltt.log_linear_slope).toExponential(2) : '—'));
    }

    function renderInteractiveTree(pd, tipStates) {
      const box = document.getElementById('interactiveTree');
      const nodes = (pd.tree && pd.tree.nodes) || [];
      const edges = (pd.tree && pd.tree.edges) || [];
      const tips = nodes.filter(n => n.is_tip);
      if (!nodes.length || !tips.length) {
        box.innerHTML = '<div class="note">No tree nodes.</div>';
        return;
      }
      const W = Math.max(900, box.clientWidth || 1000);
      const H = Math.max(380, tips.length * 22 + 80);
      const m = {l: 18, r: 190, t: 18, b: 42};
      const xs = nodes.map(n => n.x).filter(v => v != null);
      if (!xs.length) {
        box.innerHTML = '<div class="note">No node dates.</div>';
        return;
      }
      let x0 = d3.min(xs), x1 = d3.max(xs);
      if (x1 - x0 < 1) { x0 -= 0.5; x1 += 0.5; }
      const xBase = d3.scaleLinear().domain([x0, x1]).range([m.l, W - m.r]);
      let x = xBase.copy();
      const y = d3.scaleLinear().domain([0, Math.max(1, tips.length - 1)]).range([m.t, H - m.b]);
      const palette = (d3.schemeTableau10 || []).concat(d3.schemeSet3 || []);
      const color = d3.scaleOrdinal(palette).domain(Object.values(tipStates || {}));
      const svg = d3.select(box).html('').append('svg')
        .attr('viewBox', '0 0 ' + W + ' ' + H).attr('height', H);
      const bg = svg.append('rect').attr('x', 0).attr('y', 0).attr('width', W)
        .attr('height', H).attr('fill', '#fff');
      const gEdges = svg.append('g');
      const gTips = svg.append('g');
      const gAxis = svg.append('g');
      const ttip = document.getElementById('treeTip');
      let labelsOn = true;
      let searchTerm = '';
      let selectedPath = null;

      function showTip(html, ev) {
        ttip.innerHTML = html;
        ttip.style.display = 'block';
        ttip.style.left = Math.min(window.innerWidth - 340, ev.clientX + 14) + 'px';
        ttip.style.top = Math.min(window.innerHeight - 120, ev.clientY + 14) + 'px';
      }
      function hideTip() { if (!selectedPath) ttip.style.display = 'none'; }

      function draw() {
        gEdges.selectAll('*').remove();
        gTips.selectAll('*').remove();
        gAxis.selectAll('*').remove();
        const edgeEls = {};
        edges.forEach(([p, c]) => {
          const pn = nodes[p], cn = nodes[c];
          if (!pn || !cn || pn.x == null || cn.x == null) return;
          const d = 'M' + x(pn.x) + ',' + y(pn.y) + 'V' + y(cn.y) + 'H' + x(cn.x);
          const el = gEdges.append('path').attr('d', d).attr('class', 'itree-branch');
          if (selectedPath) {
            if (selectedPath.has(c)) el.classed('hl', true);
            else el.classed('dim', true);
          }
          edgeEls[c] = el;
        });
        tips.forEach(n => {
          const nm = String(n.name || '');
          const match = !searchTerm || nm.toLowerCase().indexOf(searchTerm.toLowerCase()) >= 0;
          const cx = x(n.x), cy = y(n.y);
          const circ = gTips.append('circle').attr('cx', cx).attr('cy', cy).attr('r', 3.8)
            .attr('class', 'itree-tip')
            .attr('fill', color((tipStates || {})[nm] || 'Unknown'))
            .attr('stroke', '#fff').attr('stroke-width', 1.2)
            .style('opacity', match ? 1 : 0.2);
          circ.on('mouseenter', (ev) => {
            const parent = n.parent != null ? nodes[n.parent] : null;
            const region = (tipStates || {})[nm] || '—';
            const years = parent && parent.x != null ? (n.x - parent.x).toFixed(2) + ' yr' : '—';
            showTip('<b>' + nm + '</b><br>region: ' + region +
              '<br>' + (pd.axis_label || 'value') + ': ' + (n.x != null ? Number(n.x).toFixed(2) : '—') +
              '<br>branch: ' + years, ev);
          })
            .on('mousemove', (ev) => {
              const parent = n.parent != null ? nodes[n.parent] : null;
              const region = (tipStates || {})[nm] || '—';
              const years = parent && parent.x != null ? (n.x - parent.x).toFixed(2) + ' yr' : '—';
              showTip('<b>' + nm + '</b><br>region: ' + region +
                '<br>' + (pd.axis_label || 'value') + ': ' + (n.x != null ? Number(n.x).toFixed(2) : '—') +
                '<br>branch: ' + years, ev);
            })
            .on('mouseleave', hideTip)
            .on('click', () => selectTip(n));
          if (labelsOn) {
            const label = gTips.append('text').attr('x', Math.min(cx + 6, W - m.r + 4))
              .attr('y', cy + 3).attr('class', 'itree-label')
              .attr('font-size', 10).attr('fill', '#3d4d5c')
              .style('opacity', match ? 1 : 0.2)
              .text(nm.length > 24 ? nm.slice(0, 22) + '…' : nm);
            label.on('click', () => selectTip(n));
          }
        });
        gAxis.attr('transform', 'translate(0,' + (H - m.b) + ')')
          .call(d3.axisBottom(x).ticks(6).tickFormat(d3.format('.0f')));
        gAxis.append('text').attr('x', m.l).attr('y', H - 4)
          .attr('font-size', 10).attr('fill', '#7b8794').text(pd.axis_label || ((pd.tree && pd.tree.root_date != null) ? 'sampling year' : 'branch length'));
      }

      function selectTip(n) {
        selectedPath = new Set();
        let cur = n;
        while (cur && cur.parent != null) {
          selectedPath.add(cur.id);
          cur = nodes[cur.parent];
        }
        const parent = n.parent != null ? nodes[n.parent] : null;
        const region = (tipStates || {})[n.name] || '—';
        ttip.innerHTML = '<b>' + n.name + '</b><br>region: ' + region +
          '<br>' + (pd.axis_label || 'value') + ': ' + (n.x != null ? Number(n.x).toFixed(2) : '—') +
          (parent && parent.x != null ? '<br>branch: ' + (n.x - parent.x).toFixed(2) + ' yr' : '') +
          '<br><span style="opacity:.75">click background to clear · wheel/drag to zoom</span>';
        ttip.style.display = 'block';
        ttip.style.left = '24px';
        ttip.style.top = '24px';
        draw();
      }

      const zoom = d3.zoom().scaleExtent([0.4, 40]).on('zoom', (event) => {
        x = event.transform.rescaleX(xBase);
        draw();
      });
      svg.call(zoom);
      bg.on('click', () => { selectedPath = null; ttip.style.display = 'none'; draw(); });
      document.getElementById('treeZoomIn').onclick = () => svg.transition().duration(200).call(zoom.scaleBy, 1.5);
      document.getElementById('treeZoomOut').onclick = () => svg.transition().duration(200).call(zoom.scaleBy, 1 / 1.5);
      document.getElementById('treeReset').onclick = () => {
        selectedPath = null; searchTerm = ''; document.getElementById('treeSearch').value = '';
        ttip.style.display = 'none';
        svg.transition().duration(250).call(zoom.transform, d3.zoomIdentity);
      };
      document.getElementById('treeLabels').onchange = (e) => { labelsOn = e.target.checked; draw(); };
      document.getElementById('treeSearch').oninput = (e) => { searchTerm = e.target.value.trim(); draw(); };
      draw();
    }

    async function initMigrationMap(pg) {
      const card = document.getElementById('mapCard');
      const box = document.getElementById('migrationMap');
      const events = (pg.events || []).filter(e => e.year != null);
      const ALIAS = {
        'Vietnam': 'Viet Nam', 'United States': 'USA', 'United States of America': 'USA',
        'Korea': 'South Korea', 'Republic of Korea': 'South Korea'
      };
      let coords = null, topo = null;
      try {
        [coords, topo] = await Promise.all([
          fetch((window.TTV_GEO_BASE || '/tools/vgv/geo') + '/region_coords.json', { cache: 'force-cache' }).then(r => r.json()),
          fetch((window.TTV_GEO_BASE || '/tools/vgv/geo') + '/countries-110m.json', { cache: 'force-cache' }).then(r => r.json())
        ]);
      } catch (e) {
        card.style.display = 'block';
        box.innerHTML = '<div class="note">Map assets unavailable: ' + String(e.message || e) + '</div>';
        return;
      }
      const coordOf = (name) => coords[name] || coords[ALIAS[name]] || null;
      if (!events.length) {
        card.style.display = 'block';
        box.innerHTML = '<div class="note">No datable migration events to animate.</div>';
        return;
      }
      card.style.display = 'block';
      const W = 1000, H = 500;
      const geo = topojson.feature(topo, topo.objects.countries);
      const proj = (d3.geoNaturalEarth1 || d3.geoMercator)().fitSize([W, H], geo);
      const path = d3.geoPath().projection(proj);
      const svg = d3.select(box).html('').append('svg')
        .attr('viewBox', '0 0 ' + W + ' ' + H).attr('height', H);
      svg.append('path').datum({type: 'Sphere'}).attr('d', path).attr('fill', '#ffffff');
      svg.append('path').datum(d3.geoGraticule10()).attr('d', path).attr('class', 'map-graticule');
      svg.append('g').selectAll('path').data(geo.features).enter().append('path')
        .attr('d', path).attr('class', 'map-country');
      svg.append('defs').html('<marker id="mapArrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#c0392b"/></marker>');
      const palette = (d3.schemeTableau10 || []).concat(d3.schemeSet3 || []);
      const color = d3.scaleOrdinal(palette).domain(pg.states || []);
      const counts = {};
      Object.values(pg.tip_states || {}).forEach(s => { counts[s] = (counts[s] || 0) + 1; });
      const known = (pg.states || []).filter(s => coordOf(s));
      const gPoints = svg.append('g');
      known.forEach(s => {
        const p = proj(coordOf(s));
        gPoints.append('circle').attr('cx', p[0]).attr('cy', p[1])
          .attr('r', 4 + Math.sqrt(counts[s] || 1) * 1.4)
          .attr('fill', color(s)).attr('class', 'map-point')
          .append('title').text(s + ' · ' + (counts[s] || 0) + ' sequence(s)');
        gPoints.append('text').attr('x', p[0] + 6).attr('y', p[1] + 3)
          .attr('class', 'map-label').text(s);
      });
      const gArcs = svg.append('g');
      const slider = document.getElementById('mapYear');
      const label = document.getElementById('mapYearLabel');
      const countLabel = document.getElementById('mapEventCount');
      const play = document.getElementById('mapPlay');
      const ys = events.map(e => e.year);
      let minY = Math.floor(Math.min(...ys)), maxY = Math.ceil(Math.max(...ys));
      if (maxY <= minY) maxY = minY + 1;
      slider.min = minY; slider.max = maxY; slider.value = maxY;
      let timer = null;

      function draw(year) {
        gArcs.selectAll('*').remove();
        let n = 0;
        events.forEach(e => {
          if (e.year == null || e.year > year) return;
          n += 1;
          const a = coordOf(e.from), b = coordOf(e.to);
          if (!a || !b) return;
          const p1 = proj(a), p2 = proj(b);
          const dx = p2[0] - p1[0], dy = p2[1] - p1[1];
          const len = Math.hypot(dx, dy) || 1;
          const nx = -dy / len, ny = dx / len;
          const k = Math.min(90, len * 0.28);
          const cx = (p1[0] + p2[0]) / 2 + nx * k;
          const cy = (p1[1] + p2[1]) / 2 + ny * k;
          const recent = (year - e.year) <= 1;
          gArcs.append('path')
            .attr('d', 'M' + p1[0] + ',' + p1[1] + ' Q' + cx + ',' + cy + ' ' + p2[0] + ',' + p2[1])
            .attr('class', 'map-arc')
            .attr('stroke-width', recent ? 2.6 : 1.1)
            .attr('stroke-opacity', recent ? 0.95 : 0.24)
            .attr('marker-end', 'url(#mapArrow)')
            .append('title').text(e.from + ' → ' + e.to + ' · ' + Number(e.year).toFixed(1));
        });
        label.textContent = 'Year ' + year;
        countLabel.textContent = n + ' / ' + events.length + ' events shown';
      }
      slider.oninput = () => { draw(+slider.value); };
      play.onclick = () => {
        if (timer) { clearInterval(timer); timer = null; play.textContent = '▶ Play'; return; }
        if (+slider.value >= maxY) slider.value = minY;
        play.textContent = '⏸ Pause';
        timer = setInterval(() => {
          let v = +slider.value + 1;
          if (v > maxY) { clearInterval(timer); timer = null; play.textContent = '▶ Play'; return; }
          slider.value = v; draw(v);
        }, 800);
      };
      draw(maxY);
      const missing = (pg.states || []).filter(s => !coordOf(s));
      document.getElementById('mapLegend').innerHTML =
        known.map(s => '<span><i style="background:' + color(s) + '"></i>' + s + '</span>').join('') +
        (missing.length ? '<span>未定位：' + missing.join(', ') + '</span>' : '');
    }

  function renderTreeTimeBanner(tt, elId) {
    elId = elId || 'ttNotice';
    const el = document.getElementById(elId);
    if (!el) return;
    const few = (tt.n_dated != null && tt.n_dated < 5);
    const weak = few || (tt.dating_reliable === false) || (tt.r2 != null && tt.r2 < 0.2) || (tt.clock_sane === false);
    el.className = 'alert ' + (weak ? 'alert-warning' : 'alert-info');
    el.style.display = 'block';
    el.innerHTML = '<b>TreeTime molecular clock</b> · rate ' +
      (tt.clock_rate != null ? Number(tt.clock_rate).toExponential(3) : '—') +
      ' subs/site/year · R² ' + (tt.r2 != null ? Number(tt.r2).toFixed(3) : '—') +
      ' · root ' + (tt.root_date != null ? Number(tt.root_date).toFixed(1) : '—') +
      ' · dated tips ' + (tt.n_dated != null ? tt.n_dated : '—') +
      '/' + (tt.n_tips != null ? tt.n_tips : '—') +
      ' · input tree <b>' + (tt.tree_builder || '—') + '</b>' +
      ' · <b>tree branch lengths are in years</b>' +
      (weak ? '<br><b>⚠ ' + (few ? 'dated tips &lt; 5（定年不稳定）；' : '') +
        '时间信号弱或根年代异常：clock rate 与年代树不应作为定年结论。</b>' : '');
  }

  function renderPhylogeoCard(pg) {
    const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
    document.getElementById('pgCard').style.display = 'block';
    const states = pg.states || [];
    document.getElementById('pgSummary').innerHTML =
      '<b>' + esc(pg.trait) + '</b> · ' + states.length + ' states · ' +
      (pg.n_events || 0) + ' migration events (' + (pg.n_events_in_range || 0) + ' within sample range)' +
      (pg.sample_year_min != null ? ' · samples ' + Number(pg.sample_year_min).toFixed(1) + '–' + Number(pg.sample_year_max).toFixed(1) : '');
    const clock = pg.clock || {};
    if (clock.dating_reliable === false || clock.clock_sane === false) {
      const w = document.getElementById('pgWarn');
      w.style.display = 'block';
      w.innerHTML = '<b>⚠ Dating is not reliable:</b> root date ' +
        (clock.root_date != null ? Number(clock.root_date).toFixed(1) : '—') +
        ', R² ' + (clock.r2 != null ? Number(clock.r2).toFixed(3) : '—') +
        '. Treat migration-event years as exploratory, not a dating conclusion.';
    }
    const bins = (pg.events_per_bin || []).filter(b => b.count > 0);
    const max = Math.max(1, ...bins.map(b => b.count));
    document.getElementById('pgBars').innerHTML = bins.length ? bins.map(b =>
      '<div style="display:flex;align-items:center;gap:8px;margin:3px 0;">' +
      '<span style="width:92px;font-size:11px;color:#7b8794;">' + b.start + '–' + b.end + '</span>' +
      '<div style="flex:1;background:#eef2f5;height:11px;border-radius:6px;overflow:hidden;">' +
      '<div style="width:' + Math.round(100 * b.count / max) + '%;background:#2c6e49;height:11px;"></div></div>' +
      '<span style="width:22px;text-align:right;font-size:11px;">' + b.count + '</span></div>').join('')
      : '<span class="note">No migration events inside the sampling window.</span>';
    const cor = (pg.corridors || []).slice(0, 10);
    document.getElementById('pgCorridors').innerHTML = cor.length
      ? '<thead><tr><th>From</th><th>To</th><th>Count</th></tr></thead><tbody>' +
        cor.map(c => '<tr><td>' + esc(c.from) + '</td><td>' + esc(c.to) + '</td><td>' + c.count + '</td></tr>').join('') + '</tbody>'
      : '<tbody><tr><td class="note">No corridors inferred.</td></tr></tbody>';
    if (typeof initMigrationMap === 'function') initMigrationMap(pg);
  }

  window.TTV = { plotSvg: plotSvg, renderTimeTreePlot: renderTimeTreePlot,
    renderRttPlot: renderRttPlot, renderLttPlot: renderLttPlot,
    renderInteractiveTree: renderInteractiveTree, initMigrationMap: initMigrationMap,
    renderTreeTimeBanner: renderTreeTimeBanner, renderPhylogeoCard: renderPhylogeoCard };
})();
