/* TreeTime result visualizations shared by VGV mul and Evolution result views.
 * Requires d3 v6, topojson-client, and the DOM ids used by mul/evolution pages.
 */
(function () {
    // A molecular-clock axis can span centuries or only a few days.  Keep
    // tick labels distinguishable instead of printing "2025" repeatedly.
    function axisYearFormat(scale) {
      const d = scale.domain ? scale.domain() : [0, 1];
      const span = Math.abs(Number(d[1]) - Number(d[0]));
      return d3.format(span < 1 ? '.2f' : span < 5 ? '.1f' : '.0f');
    }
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
        .call(d3.axisBottom(x).ticks(6).tickFormat(axisYearFormat(x)));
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
        .call(d3.axisBottom(x).ticks(5).tickFormat(axisYearFormat(x)));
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
        .call(d3.axisBottom(x).ticks(5).tickFormat(axisYearFormat(x)));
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
      const m = {l: 18, r: 190, t: 22, b: 44};
      const xs = nodes.map(n => n.x).filter(v => v != null);
      if (!xs.length) {
        box.innerHTML = '<div class="note">No node dates.</div>';
        return;
      }
      let x0 = d3.min(xs), x1 = d3.max(xs);
      // Pad proportionally, not by a fixed half-year: a 3-day sampling window
      // must not be stretched into a 1-year axis.
      const span = x1 - x0;
      const pad = Math.max(0.002, span * 0.08);
      x0 -= pad; x1 += pad;
      const xBase = d3.scaleLinear().domain([x0, x1]).range([m.l, W - m.r]);
      let x = xBase.copy();
      const yBase = d3.scaleLinear().domain([0, Math.max(1, tips.length - 1)])
        .range([m.t, H - m.b - 16]);
      let y = yBase.copy();
      const palette = (d3.schemeTableau10 || []).concat(d3.schemeSet3 || []);
      const color = d3.scaleOrdinal(palette).domain(Object.values(tipStates || {}));
      const svg = d3.select(box).html('').append('svg')
        .attr('viewBox', '0 0 ' + W + ' ' + H).attr('height', H);
      svg.append('defs').append('clipPath').attr('id', 'itreePlotClip')
        .append('rect').attr('x', 0).attr('y', 0).attr('width', W)
        .attr('height', H - m.b);
      const bg = svg.append('rect').attr('x', 0).attr('y', 0).attr('width', W)
        .attr('height', H).attr('fill', '#fff');
      const gEdges = svg.append('g').attr('clip-path', 'url(#itreePlotClip)');
      const gTips = svg.append('g').attr('clip-path', 'url(#itreePlotClip)');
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
          .call(d3.axisBottom(x).ticks(6).tickFormat(axisYearFormat(x)));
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
          '<br><span style="opacity:.75">click background to clear · Ctrl/⌘ + wheel or drag to zoom</span>';
        ttip.style.display = 'block';
        ttip.style.left = '24px';
        ttip.style.top = '24px';
        draw();
      }

      const zoom = d3.zoom().scaleExtent([0.4, 40])
        // Plain wheel must scroll the page; Ctrl/⌘ + wheel (and trackpad
        // pinch, which arrives as wheel + ctrlKey) zooms the tree instead.
        .filter((event) => {
          if (event.type === 'wheel') return event.ctrlKey || event.metaKey;
          return !event.ctrlKey && !event.button;
        })
        // d3 applies a 10x boost to every ctrl+wheel event (meant for
        // trackpad pinch); keep pinch responsive but make one mouse-wheel
        // notch a gentle zoom instead of a ~5x jump.
        .wheelDelta((event) => {
          const unit = event.deltaMode === 1 ? 0.05 : event.deltaMode ? 1 : 0.002;
          const pinch = event.ctrlKey && Math.abs(event.deltaY) < 40;
          return -event.deltaY * unit * (pinch ? 10 : 1.5);
        })
        .on('zoom', (event) => {
          x = event.transform.rescaleX(xBase);
          y = event.transform.rescaleY(yBase);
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
      const events = (pg.events || []).filter(e => e.year != null)
        .slice().sort((a, b) => a.year - b.year);
      const ALIAS = {
        'Vietnam': 'Viet Nam', 'United States': 'USA', 'United States of America': 'USA',
        'Korea': 'South Korea', 'Republic of Korea': 'South Korea'
      };
      let coords = null, topo = null;
      try {
        [coords, topo] = await Promise.all([
          fetch((window.TTV_GEO_BASE || '/tools/vgv/geo') + '/region_coords.json?v=20261215', { cache: 'force-cache' }).then(r => r.json()),
          fetch((window.TTV_GEO_BASE || '/tools/vgv/geo') + '/countries-110m.json', { cache: 'force-cache' }).then(r => r.json())
        ]);
      } catch (e) {
        card.style.display = 'block';
        box.innerHTML = '<div class="note">Map assets unavailable: ' + String(e.message || e) + '</div>';
        return;
      }
      if (!events.length) {
        card.style.display = 'block';
        box.innerHTML = '<div class="note">No datable migration events to animate.</div>';
        return;
      }
      card.style.display = 'block';
      const W = 1000, H = 500;
      const geo = topojson.feature(topo, topo.objects.countries);
      const featureByName = new Map();
      const normName = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
      geo.features.forEach(f => {
        const nm = f.properties && f.properties.name;
        if (!nm) return;
        featureByName.set(nm, f);
        featureByName.set(normName(nm), f);
      });
      // Prefer the curated region table, then fall back to the country centroid
      // in countries-110m so regions missing from the table still get placed.
      const coordOf = (name) => {
        if (coords[name]) return coords[name];
        const al = ALIAS[name];
        if (al && coords[al]) return coords[al];
        const f = featureByName.get(name) || featureByName.get(normName(name));
        if (f) {
          const c = d3.geoCentroid(f);
          if (c && isFinite(c[0]) && isFinite(c[1])) { coords[name] = c; return c; }
        }
        return null;
      };
      const proj = (d3.geoNaturalEarth1 || d3.geoMercator)().fitSize([W, H], geo);
      const path = d3.geoPath().projection(proj);
      const svg = d3.select(box).html('').append('svg')
        .attr('viewBox', '0 0 ' + W + ' ' + H).attr('height', H);
      const defs = svg.append('defs');
      const markerByColor = new Map();
      let markerSeq = 0;
      function markerFor(col) {
        let id = markerByColor.get(col);
        if (!id) {
          id = 'mapArrow_' + (markerSeq++);
          markerByColor.set(col, id);
          defs.append('marker').attr('id', id)
            .attr('viewBox', '0 0 10 10').attr('refX', 9).attr('refY', 5)
            .attr('markerWidth', 6).attr('markerHeight', 6).attr('orient', 'auto')
            .append('path').attr('d', 'M 0 0 L 10 5 L 0 10 z').attr('fill', col);
        }
        return id;
      }
      const gMap = svg.append('g').attr('class', 'map-viewport');
      gMap.append('path').datum({type: 'Sphere'}).attr('d', path).attr('fill', '#ffffff');
      gMap.append('path').datum(d3.geoGraticule10()).attr('d', path).attr('class', 'map-graticule')
        .attr('vector-effect', 'non-scaling-stroke');
      gMap.append('g').selectAll('path').data(geo.features).enter().append('path')
        .attr('d', path).attr('class', 'map-country')
        .attr('vector-effect', 'non-scaling-stroke');
      const palette = (d3.schemeTableau10 || []).concat(d3.schemeSet3 || []);
      const color = d3.scaleOrdinal(palette).domain(pg.states || []);
      const counts = {};
      Object.values(pg.tip_states || {}).forEach(s => { counts[s] = (counts[s] || 0) + 1; });
      const known = (pg.states || []).filter(s => coordOf(s));
      const gArcs = gMap.append('g').attr('class', 'map-arcs');
      const gPoints = gMap.append('g').attr('class', 'map-points');
      const gLabels = gMap.append('g').attr('class', 'map-labels');
      // Number repeated corridors so parallel events get distinct curves
      // instead of painting exactly on top of each other.
      const pairTotal = new Map(), pairSeq = new Map();
      events.forEach(e => {
        const key = e.from + '\u2192' + e.to;
        pairTotal.set(key, (pairTotal.get(key) || 0) + 1);
        e._pairI = pairSeq.get(key) || 0;
        pairSeq.set(key, e._pairI + 1);
      });
      known.forEach(s => {
        const p = proj(coordOf(s));
        const r = 4 + Math.sqrt(counts[s] || 1) * 1.4;
        gPoints.append('circle').datum({ p, r }).attr('cx', p[0]).attr('cy', p[1])
          .attr('r', r).attr('fill', color(s)).attr('class', 'map-point')
          .append('title').text(s + ' · ' + (counts[s] || 0) + ' sequence(s)');
        gLabels.append('text').datum({ p }).attr('x', p[0] + 6).attr('y', p[1] + 3)
          .attr('class', 'map-label').style('font-size', '10px').text(s);
      });

      // Zoom / pan: marker radii, label offsets and arc widths are divided by
      // k so they keep the same on-screen size while the geography scales.
      let curK = 1;
      const zoomPct = document.getElementById('mapZoomPct');
      function styleForZoom(k) {
        curK = k;
        gPoints.selectAll('circle').attr('r', d => d.r / k);
        gLabels.selectAll('text')
          .attr('x', d => d.p[0] + 6 / k)
          .attr('y', d => d.p[1] + 3 / k)
          .style('font-size', (10 / k) + 'px');
        gArcs.selectAll('path').attr('stroke-width', d => ((d && d.w) || 1.4) / k);
        if (zoomPct) zoomPct.textContent = Math.round(k * 100) + '%';
      }
      const zoomBeh = d3.zoom().scaleExtent([1, 16])
        .translateExtent([[0, 0], [W, H]])
        // Keep plain wheel for page scrolling; Ctrl/⌘ + wheel zooms the map.
        .filter((event) => {
          if (event.type === 'wheel') return event.ctrlKey || event.metaKey;
          return !event.ctrlKey && !event.button;
        })
        .wheelDelta((event) => {
          const unit = event.deltaMode === 1 ? 0.05 : event.deltaMode ? 1 : 0.002;
          const pinch = event.ctrlKey && Math.abs(event.deltaY) < 40;
          return -event.deltaY * unit * (pinch ? 10 : 1.5);
        })
        .on('zoom', (ev) => {
          gMap.attr('transform', ev.transform);
          styleForZoom(ev.transform.k);
        });
      svg.call(zoomBeh).on('dblclick.zoom', null);
      svg.on('dblclick', () => svg.transition().duration(200).call(zoomBeh.transform, d3.zoomIdentity));
      const zin = document.getElementById('mapZoomIn');
      const zout = document.getElementById('mapZoomOut');
      const zfit = document.getElementById('mapZoomFit');
      if (zin) zin.onclick = () => svg.transition().duration(180).call(zoomBeh.scaleBy, 1.5);
      if (zout) zout.onclick = () => svg.transition().duration(180).call(zoomBeh.scaleBy, 1 / 1.5);
      if (zfit) zfit.onclick = () => svg.transition().duration(220).call(zoomBeh.transform, d3.zoomIdentity);

      // If the sample regions occupy only a small part of the world (for
      // example all of them in Europe), start zoomed in on that cluster.
      const knownPts = known.map(s => proj(coordOf(s)));
      let initialTransform = null;
      if (knownPts.length >= 2) {
        const px = knownPts.map(p => p[0]), py = knownPts.map(p => p[1]);
        const x0 = d3.min(px), x1 = d3.max(px), y0 = d3.min(py), y1 = d3.max(py);
        const pad = 70;
        const k0 = Math.min(8, W / (x1 - x0 + pad * 2), H / (y1 - y0 + pad * 2));
        if (k0 > 1.6) {
          const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
          let tx = W / 2 - cx * k0, ty = H / 2 - cy * k0;
          tx = Math.min(0, Math.max(W - W * k0, tx));
          ty = Math.min(0, Math.max(H - H * k0, ty));
          initialTransform = d3.zoomIdentity.translate(tx, ty).scale(k0);
        }
      }

      const slider = document.getElementById('mapYear');
      const label = document.getElementById('mapYearLabel');
      const countLabel = document.getElementById('mapEventCount');
      const play = document.getElementById('mapPlay');
      const ys = events.map(e => e.year);
      const dataMin = Math.min(...ys), dataMax = Math.max(...ys);
      const arcInterp = d3.interpolateRgb('#f2a58f', '#7f1a10');
      const arcColor = d3.scaleSequential(arcInterp)
        .domain(dataMax > dataMin ? [dataMin, dataMax] : [dataMin - 0.5, dataMin + 0.5]);
      let minY = Math.floor(dataMin), maxY = Math.ceil(dataMax);
      if (maxY <= minY) maxY = minY + 1;
      const span = maxY - minY;
      const step = span <= 1 ? 0.01 : span <= 5 ? 0.05 : span <= 20 ? 0.1 : 0.5;
      const playStep = step * Math.max(1, Math.ceil(Math.round(span / step) / 160));
      slider.min = minY; slider.max = maxY; slider.step = step; slider.value = maxY;
      let timer = null;

      function fmtYear(y) {
        const r = Math.round(y);
        if (Math.abs(y - r) < 1e-6) return String(r);
        return y.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
      }
      function stopPlay() {
        if (timer) { clearInterval(timer); timer = null; }
        if (play) play.textContent = '▶ Play';
      }

      function draw(year) {
        gArcs.selectAll('*').remove();
        let n = 0;
        events.forEach(e => {
          if (e.year > year + 1e-9) return;
          const a = coordOf(e.from), b = coordOf(e.to);
          if (!a || !b) return;
          n += 1;
          const p1 = proj(a), p2 = proj(b);
          const dx = p2[0] - p1[0], dy = p2[1] - p1[1];
          const len = Math.hypot(dx, dy) || 1;
          const nx = -dy / len, ny = dx / len;
          const key = e.from + '\u2192' + e.to;
          const nPair = pairTotal.get(key) || 1;
          const spread = Math.max(10, Math.min(26, len * 0.6));
          const k = Math.max(-120, Math.min(160,
            Math.min(90, len * 0.28) + ((e._pairI || 0) - (nPair - 1) / 2) * spread));
          const cx = (p1[0] + p2[0]) / 2 + nx * k;
          const cy = (p1[1] + p2[1]) / 2 + ny * k;
          const recent = (year - e.year) <= 1;
          const w = recent ? 2.4 : 1.4;
          const col = arcColor(e.year);
          gArcs.append('path')
            .datum({ w })
            .attr('d', 'M' + p1[0] + ',' + p1[1] + ' Q' + cx + ',' + cy + ' ' + p2[0] + ',' + p2[1])
            .attr('class', 'map-arc' + (recent ? ' map-arc-recent' : ''))
            .attr('stroke-width', w / curK)
            .style('stroke', col)
            .style('stroke-opacity', recent ? 0.95 : 0.78)
            .attr('marker-end', 'url(#' + markerFor(col) + ')')
            .append('title').text(e.from + ' → ' + e.to + ' · ' + fmtYear(e.year));
        });
        if (label) label.textContent = 'Year ' + fmtYear(year);
        if (countLabel) countLabel.textContent = n + ' / ' + events.length + ' events shown';
      }
      slider.oninput = () => { stopPlay(); draw(+slider.value); };
      if (play) play.onclick = () => {
        if (timer) { stopPlay(); return; }
        if (+slider.value >= maxY - 1e-9) slider.value = minY;
        play.textContent = '⏸ Pause';
        timer = setInterval(() => {
          let v = +slider.value + playStep;
          if (v >= maxY - 1e-9) {
            v = maxY;
            slider.value = v; draw(v); stopPlay(); return;
          }
          slider.value = v; draw(v);
        }, 60);
      };
      draw(maxY);
      if (initialTransform) svg.call(zoomBeh.transform, initialTransform);
      const missing = (pg.states || []).filter(s => !coordOf(s));
      document.getElementById('mapLegend').innerHTML =
        known.map(s => '<span><i style="background:' + color(s) + '"></i>' + s + '</span>').join('') +
        (missing.length ? '<span>未定位：' + missing.join(', ') + '</span>' : '');
      let timeLegend = document.getElementById('mapTimeLegend');
      if (!timeLegend) {
        timeLegend = document.createElement('div');
        timeLegend.id = 'mapTimeLegend';
        timeLegend.className = 'map-time-legend';
        const ml = document.getElementById('mapLegend');
        if (ml) ml.insertAdjacentElement('afterend', timeLegend);
      }
      if (timeLegend) {
        const stops = [0, 0.25, 0.5, 0.75, 1].map(t => arcInterp(t)).join(',');
        const midY = (dataMin + dataMax) / 2;
        timeLegend.innerHTML =
          '<span class="map-time-title">事件年份 Event year</span>' +
          '<span class="map-time-scale">' +
            '<span class="map-time-bar" style="background:linear-gradient(90deg,' + stops + ')"></span>' +
            '<span class="map-time-ticks"><span>' + fmtYear(dataMin) + '</span><span>' +
              fmtYear(midY) + '</span><span>' + fmtYear(dataMax) + '</span></span>' +
          '</span>' +
          '<span class="map-time-note">浅色 = 较早 · 深色 = 较近 · 粗线 = 近 1 年事件</span>';
      }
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
