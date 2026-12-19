'use strict';

const API = '/tools/phylo-marker/api';
const $ = (id) => document.getElementById(id);

function lang() {
	try {
		if (window.PVDB_i18n && typeof PVDB_i18n.lang === 'function') return PVDB_i18n.lang();
		return localStorage.getItem('pvdb_lang') || 'en';
	} catch (_err) { return 'en'; }
}
function t(en, zh) { return lang() === 'zh' ? zh : en; }

let catalog = null;
let currentJobId = null;
let pollTimer = null;
let treeHandle = null;
let currentOverlay = null;
let currentResult = null;
let activeTreeMode = null;

function esc(value) {
	return String(value === undefined || value === null ? '' : value)
		.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
		.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function parseFasta(text) {
	const records = [];
	let header = null;
	const chunks = [];
	for (const raw of String(text || '').split(/\r?\n/)) {
		const line = raw.trim();
		if (!line) continue;
		if (line.startsWith('>')) {
			if (header !== null) records.push({ id: header, seq: chunks.join('') });
			header = line.slice(1).trim().split(/\s+/)[0] || `seq${records.length + 1}`;
			chunks.length = 0;
		} else if (header !== null) {
			chunks.push(line.replace(/\s+/g, ''));
		}
	}
	if (header !== null) records.push({ id: header, seq: chunks.join('') });
	return records;
}

function updateSeqCount() {
	const records = parseFasta(textOrEmpty($('seqInput').value));
	$('seqCount').textContent = t(`${records.length} sequence${records.length === 1 ? '' : 's'}`, `${records.length} 条序列`);
}

function textOrEmpty(v) { return v || ''; }

function status(text, isError = false) {
	const el = $('jobStatus');
	el.textContent = text || '';
	el.classList.toggle('error', Boolean(isError));
}

function setProgress(value) {
	const wrap = $('progressWrap');
	const bar = $('progressBar');
	if (value === null || value === undefined) {
		wrap.classList.add('hidden');
		return;
	}
	wrap.classList.remove('hidden');
	bar.style.width = `${Math.max(0, Math.min(100, Number(value) || 0))}%`;
}

function apiError(data, fallback) {
	if (data && data.error && typeof data.error === 'object') return data.error.message || data.error.code || fallback;
	return fallback;
}

// ---------------------------------------------------------------------------
// catalog & form wiring
// ---------------------------------------------------------------------------
async function loadCatalog() {
	try {
		const res = await fetch('catalog.json', { cache: 'no-cache' });
		if (!res.ok) throw new Error(`catalog.json ${res.status}`);
		catalog = await res.json();
	} catch (err) {
		$('familyInfo').textContent = t(`Core-gene catalog failed to load: ${err.message}`, `核心基因目录加载失败：${err.message}`);
		return;
	}
	const select = $('familySelect');
	select.innerHTML = '';
	const autoOpt = document.createElement('option');
	autoOpt.value = 'auto';
	autoOpt.textContent = t('Auto-detect from marker hits', '按 marker 命中自动识别');
	select.appendChild(autoOpt);
	const names = Object.keys(catalog.families || {}).sort((a, b) => a.localeCompare(b));
	for (const name of names) {
		const fam = catalog.families[name];
		const n = (fam.markers || []).length;
		const option = document.createElement('option');
		option.value = name;
		option.textContent = fam.status === 'ready'
			? t(`${name} · ${n} marker${n === 1 ? '' : 's'}`, `${name} · ${n} 个 marker`)
			: t(`${name} · no protein markers`, `${name} · 无蛋白 marker`);
		select.appendChild(option);
	}
	const ref = catalog.reference || {};
	$('resultMeta').textContent = t(`${ref.n_families_ready || 0}/${ref.n_families || 0} families ready`, `${ref.n_families_ready || 0}/${ref.n_families || 0} 科可用`);
	applyFamily();
	checkHealth();
}

async function checkHealth() {
	try {
		const res = await fetch(`${API}/health`, { cache: 'no-store' });
		if (!res.ok) return;
		const data = await res.json();
		const sel = $('treeMethod');
		const iqOpt = sel.querySelector('option[value="iqtree"]');
		if (iqOpt && (!data.tools || !data.tools.iqtree)) {
			iqOpt.disabled = true;
			iqOpt.textContent = t('IQ-TREE (not installed on server)', 'IQ-TREE（服务器未安装）');
		}
	} catch (_err) { /* offline local preview: API unavailable */ }
}

function fillGenus(fam) {
	const sel = $('genusSelect');
	sel.innerHTML = `<option value="">${esc(t('All genera (family-level)', '全部属（科级）'))}</option>`;
	if (!fam || fam === 'auto' || !catalog || !catalog.families[fam]) {
		sel.disabled = true;
		return;
	}
	sel.disabled = false;
	const genera = (catalog.families[fam].genera || []).slice().sort((a, b) => String(a.genus).localeCompare(String(b.genus)));
	for (const g of genera) {
		const opt = document.createElement('option');
		opt.value = g.genus;
		opt.textContent = g.genus;
		sel.appendChild(opt);
	}
}

function renderFamilyInfo(famName) {
	const box = $('familyInfo');
	if (!catalog) { box.textContent = t('Core-gene catalog is still loading.', '核心基因目录尚未加载。'); return; }
	if (famName === 'auto') {
		box.innerHTML = lang() === 'zh'
			? '<b>自动识别：</b>提交后按 DIAMOND marker 命中在全部 62 科中投票，选出最匹配的科，再使用该科默认 marker。也可在下方手动指定科与 marker。'
			: '<b>Auto-detect:</b> DIAMOND marker hits vote across all 62 families to pick the best-matching family, then its default markers are used. You can also pick a family and markers manually below.';
		return;
	}
	const fam = catalog.families[famName];
	if (!fam) { box.textContent = t('Family not found.', '未找到该科。'); return; }
	const bits = [];
	const L = (en, zh) => `<label>${esc(t(en, zh))}：</label>`;
	if (lang() === 'zh' && fam.phylogeny_molecule) bits.push(`<span class="kv">${L('Recommended phylogeny molecule', '推荐系统发育分子')}${esc(fam.phylogeny_molecule)}</span>`);
	else if (lang() === 'en') {
		const dm = (fam.default_markers || []).join(', ');
		if (dm) bits.push(`<span class="kv">${L('Default markers', '默认 marker')}${esc(dm)}</span>`);
	}
	if (fam.core_replication_genes) bits.push(`<span class="kv">${L('Core replication/transcription genes', '核心复制/转录基因')}${esc(fam.core_replication_genes)}</span>`);
	if (fam.core_structure_movement_genes) bits.push(`<span class="kv">${L('Core structure/movement genes', '核心结构/移动基因')}${esc(fam.core_structure_movement_genes)}</span>`);
	if (lang() === 'zh' && fam.book_tree_markers) bits.push(`<span class="kv">${L('ICTV book tree markers', 'ICTV 书内树标记')}${esc(fam.book_tree_markers)}</span>`);
	if (fam.status !== 'ready') bits.push(`<span class="kv"><label>${esc(t('Note', '注意'))}：</label>${lang() === 'zh' ? '该科在本地参考蛋白库中没有可分类的 marker 蛋白（无编码基因的类病毒/卫星，或参考基因组缺少蛋白注释）；请使用全基因组系统发育工具。' : 'No classified marker proteins in the local reference (non-coding viroids/satellites or missing protein annotations); use the whole-genome phylogeny tool.'}</span>`);
	else if (fam.note && lang() === 'zh') bits.push(`<span class="kv"><label>注意：</label>${esc(fam.note)}</span>`);
	const nMarkers = (fam.markers || []).length;
	box.innerHTML = `<b>${esc(famName)}</b> · ${(fam.genera || []).length} ${t('genera', '属')} · ${nMarkers} ${t(nMarkers === 1 ? 'marker' : 'markers', '个 marker')}` + bits.join('');
}

function renderMarkers(famName) {
	const box = $('markerList');
	const hint = $('markerHint');
	box.innerHTML = '';
	if (!catalog) return;
	if (famName === 'auto') {
		hint.textContent = t('Default markers of the detected family are used', '自动识别科后使用该科默认 marker');
		return;
	}
	const fam = catalog.families[famName];
	const markers = (fam && fam.markers) || [];
	if (!markers.length) {
		hint.textContent = t('No protein marker references available for this family (non-coding or missing protein annotations)', '该科没有可用的蛋白 marker 参考（无编码基因或参考蛋白缺失）');
		return;
	}
	const defaults = new Set(fam.default_markers || []);
	hint.textContent = t(`Default checked: ${(fam.default_markers || []).join(', ') || 'none'}; multi-select allowed`,
		`默认勾选：${(fam.default_markers || []).join(', ') || '无'}；可多选`);
	for (const m of markers) {
		const label = document.createElement('label');
		label.className = 'marker-chip';
		const cb = document.createElement('input');
		cb.type = 'checkbox';
		cb.value = m.id;
		cb.checked = defaults.has(m.id);
		const text = document.createElement('span');
		text.innerHTML = `<b>${esc(m.label || m.id)}</b> <span class="cnt">${m.n_species} ${t('sp', '种')} · ${m.n_genera} ${t('gen', '属')}</span>`;
		label.appendChild(cb);
		label.appendChild(text);
		label.title = `${m.id}: ${m.n_proteins} ref proteins, ${m.n_genomes} genomes, median ${m.median_aa_len} aa`;
		box.appendChild(label);
	}
}

function applyFamily() {
	const famName = $('familySelect').value;
	fillGenus(famName);
	renderFamilyInfo(famName);
	renderMarkers(famName);
}

// ---------------------------------------------------------------------------
// input helpers
// ---------------------------------------------------------------------------
async function loadExample(name, family) {
	try {
		const res = await fetch(`examples/${name}.fa`);
		if (!res.ok) throw new Error(`HTTP ${res.status}`);
		$('seqInput').value = (await res.text()).trim() + '\n';
		updateSeqCount();
		if (family && catalog && catalog.families[family]) {
			$('familySelect').value = family;
			applyFamily();
		}
		status(t(`Loaded example ${name}.`, `已载入示例 ${name}。`) + (family ? t(` Default markers for ${family} selected.`, ` 已选择 ${family} 的默认 marker。`) : ''));
	} catch (err) {
		status(t(`Example load failed: ${err.message}`, `示例加载失败：${err.message}`), true);
	}
}

// ---------------------------------------------------------------------------
// job submission & polling
// ---------------------------------------------------------------------------
function collectPayload() {
	const family = $('familySelect').value;
	const markers = Array.from(document.querySelectorAll('#markerList input[type="checkbox"]:checked')).map((el) => el.value);
	return {
		fasta: $('seqInput').value,
		family,
		genus: family === 'auto' ? '' : $('genusSelect').value,
		markers,
		input_type: $('inputType').value,
		concat_mode: $('concatMode').value,
		trim: $('trimMode').value,
		tree_method: $('treeMethod').value,
		lang: lang(),
		min_len: Number($('minLen').value || 500),
		min_orf_aa: Number($('minOrf').value || 60),
		mcov: Number($('mcov').value || 50),
		mpident: Number($('mpident').value || 25),
		max_refs: Number($('maxRefs').value || 60),
	};
}

async function submitJob() {
	const payload = collectPayload();
	const records = parseFasta(payload.fasta);
	if (!records.length) { status(t('Paste or upload at least one FASTA sequence.', '请粘贴或上传至少一条 FASTA 序列。'), true); return; }
	if (payload.fasta.length > 2_000_000) { status(t('FASTA exceeds the 2 MB limit.', 'FASTA 超过 2 MB 上限。'), true); return; }
	$('submitBtn').disabled = true;
	status(t('Submitting job…', '提交任务…'));
	setProgress(2);
	try {
		const res = await fetch(`${API}/jobs`, {
			method: 'POST', headers: { 'Content-Type': 'application/json', 'X-PVDB-Lang': lang() },
			body: JSON.stringify(payload),
		});
		const data = await res.json().catch(() => ({}));
		if (!res.ok) throw new Error(apiError(data, `HTTP ${res.status}`));
		currentJobId = data.job_id;
		history.replaceState(null, '', `?jobID=${encodeURIComponent(currentJobId)}`);
		$('jobMeta').textContent = `Job ${currentJobId}`;
		startPolling(currentJobId);
	} catch (err) {
		$('submitBtn').disabled = false;
		setProgress(null);
		status(t(`Submit failed: ${err.message}`, `提交失败：${err.message}`), true);
	}
}

function startPolling(jobId) {
	stopPolling();
	const tick = async () => {
		try {
			const res = await fetch(`${API}/jobs/${jobId}`, { cache: 'no-store' });
			const data = await res.json().catch(() => ({}));
			if (!res.ok) throw new Error(apiError(data, `HTTP ${res.status}`));
			const pct = Number(data.progress || 0);
			setProgress(pct);
			$('jobMeta').textContent = `Job ${jobId} · ${data.title || ''} · ${data.status}`;
			if (data.status === 'complete') {
				stopPolling();
				$('submitBtn').disabled = false;
				status(t(`Complete: ${data.message || 'done'} · ${data.elapsed_seconds || 0}s`, `完成：${data.message || 'done'} · ${data.elapsed_seconds || 0}s`));
				await loadResult(jobId);
				return;
			}
			if (data.status === 'error') {
				stopPolling();
				$('submitBtn').disabled = false;
				status(t(`Job failed: ${data.message || data.error || 'unknown error'}`, `任务失败：${data.message || data.error || '未知错误'}`), true);
				return;
			}
			status(`${data.stage || data.status} · ${data.message || ''} (${pct}%)`);
			pollTimer = setTimeout(tick, 1200);
		} catch (err) {
			stopPolling();
			$('submitBtn').disabled = false;
			status(t(`Polling failed: ${err.message}`, `轮询失败：${err.message}`), true);
		}
	};
	tick();
}

function stopPolling() {
	if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
}

async function loadResult(jobId) {
	try {
		const res = await fetch(`${API}/jobs/${jobId}/result`, { cache: 'no-store' });
		const data = await res.json().catch(() => ({}));
		if (!res.ok) throw new Error(apiError(data, `HTTP ${res.status}`));
		renderResult(data);
	} catch (err) {
		status(t(`Failed to load result: ${err.message}`, `加载结果失败：${err.message}`), true);
	}
}

async function loadExampleResult() {
	stopPolling();
	try {
		const res = await fetch('example/result.json', { cache: 'no-cache' });
		if (!res.ok) throw new Error(`example/result.json ${res.status}`);
		const data = await res.json();
		data.example = true;
		renderResult(data);
	} catch (err) {
		console.warn('example result unavailable:', err);
	}
}

// ---------------------------------------------------------------------------
// result rendering
// ---------------------------------------------------------------------------
function fileUrl(jobId, name) {
	return `${API}/jobs/${jobId}/files/${encodeURIComponent(name)}?download=1`;
}

function exampleFileUrl(name) {
	return `example/${encodeURIComponent(name)}`;
}

function renderSummary(res) {
	const concat = res.concat || {};
	const primaryMode = (res.trees && res.trees.and) ? 'and' : ((res.trees && res.trees.or) ? 'or' : '');
	const prim = primaryMode ? concat[primaryMode] : null;
	const cards = [
		[t('Queries with marker hit', '有 marker 命中的查询'), `${res.n_queries_with_any_hit}/${res.n_kept}`, t('passed length filter', '通过长度过滤')],
		[t('Markers used', '使用 marker 数'), (res.markers || []).length, (res.markers || []).join(', ')],
		[t('Predicted ORFs', '预测 ORF 数'), res.n_orfs || 0, `${t('min ORF', '最小 ORF')} ${res.params ? res.params.min_orf_aa : ''} aa`],
		[t('Tree sequences', '树序列数'), prim ? prim.n_sequences : '—', prim ? t(`${prim.n_queries} query + ${prim.n_refs} ref`, `${prim.n_queries} 查询 + ${prim.n_refs} 参考`) : t('no tree', '无树')],
		[t('Alignment columns', '比对列数'), prim ? prim.alignment_length : '—', prim ? t(`${primaryMode.toUpperCase()} mode`, `${primaryMode.toUpperCase()} 模式`) : ''],
	];
	$('summaryBox').innerHTML = cards.map(([label, value, sub]) =>
		`<div class="stat-card"><b>${esc(value)}</b><span>${esc(label)}<br>${esc(sub)}</span></div>`).join('');
	const famInfo = res.family_info || {};
	const famBits = [];
	const sep = t(' · ', ' · ');
	const lb = (en, zh) => `<b>${esc(t(en, zh))}：</b>`;
	if (res.family) famBits.push(`${lb('Family', '科')}${esc(res.family)}${res.family_auto ? t(' (auto-detected)', '（自动识别）') : ''}`);
	if (res.genus) famBits.push(`${lb('Genus filter', '属筛选')}${esc(res.genus)}`);
	if (lang() === 'zh' && famInfo.phylogeny_molecule) famBits.push(`${lb('Recommended molecule', '推荐分子')}${esc(famInfo.phylogeny_molecule)}`);
	else if (lang() === 'en') {
		const fam = catalog && catalog.families && catalog.families[res.family];
		const dm = fam && (fam.default_markers || []).join(', ');
		if (dm) famBits.push(`${lb('Default markers', '默认 marker')}${esc(dm)}`);
	}
	const params = res.params || {};
	famBits.push(`${lb('Parameters', '参数')}mcov ${esc(params.mcov)}% · mpident ${esc(params.mpident)}% · trim ${esc(params.trim)} · ${esc(params.tree_method)} · max_refs ${esc(params.max_refs)}`);
	let text = famBits.join(' · ');
	if (res.example) {
		const note = lang() === 'zh' ? (res.example_note || '内置演示结果') : (res.example_note_en || res.example_note || 'Built-in demo result');
		text = `<b>${esc(t('Example result', '示例结果'))}${lang() === 'zh' ? '：' : ': '}</b>${esc(note)} · ` + text;
	}
	if (prim) {
		text += `<br><b>${esc(primaryMode.toUpperCase())} ${esc(t('concatenation', '拼接'))}${lang() === 'zh' ? '：' : ': '}</b>${prim.alignment_length} ${esc(t('columns', '列'))}, gap ${(prim.gap_fraction * 100).toFixed(1)}% (${prim.n_queries} ${esc(t('query', '查询'))} + ${prim.n_refs} ${esc(t('ref', '参考'))}).`;
	}
	$('summaryBox').insertAdjacentHTML('afterend', `<div id="summaryText" class="summary-text">${text}</div>`);
	const old = document.getElementById('summaryText');
	if (old && old.previousElementSibling !== $('summaryBox')) old.remove();
}

function renderWarnings(res) {
	const box = $('warningsBox');
	box.innerHTML = '';
	for (const w of res.warnings || []) {
		const d = document.createElement('div');
		d.className = 'warn-item';
		d.textContent = `⚠ ${w}`;
		box.appendChild(d);
	}
}

function renderCoverage(res) {
	const cov = res.coverage || {};
	const markers = cov.markers || [];
	const queries = cov.queries || [];
	let html = '<table><thead><tr><th>Query</th>';
	for (const m of markers) html += `<th>${esc(m)}<br><small>pident / qcov · scov</small></th>`;
	html += '</tr></thead><tbody>';
	for (const q of queries) {
		const row = (cov.matrix || {})[q] || {};
		html += `<tr><td>${esc(q)}</td>`;
		for (const m of markers) {
			const cell = row[m];
			if (!cell) {
				html += '<td class="miss">–</td>';
			} else {
				const title = `${cell.ref_accession} ${cell.ref_species || ''} · ${cell.product || ''}`;
				html += `<td class="hit num" title="${esc(title)}">${esc(cell.pident)}%<br><small>${esc(cell.qcov)} · ${esc(cell.scov)}</small></td>`;
			}
		}
		html += '</tr>';
	}
	html += '</tbody></table>';
	$('coverageTable').innerHTML = html;
}

function renderHits(res) {
	const hits = res.hits || [];
	if (!hits.length) { $('hitsTable').innerHTML = `<div class="hint">${esc(t('No marker hits passed the thresholds.', '没有通过阈值的 marker 命中。'))}</div>`; return; }
	const cols = ['query_id', 'marker', 'ref_accession', 'ref_genus', 'ref_species', 'pident', 'qcov', 'scov', 'evalue', 'ref_product'];
	let html = '<table><thead><tr>' + cols.map((c) => `<th>${esc(c)}</th>`).join('') + '<th>ORF region</th></tr></thead><tbody>';
	for (const h of hits) {
		html += '<tr>' + cols.map((c) => {
			const val = h[c];
			return `<td class="${c === 'pident' || c === 'qcov' || c === 'scov' ? 'num' : ''}">${esc(c === 'evalue' ? Number(val).toExponential(1) : val)}</td>`;
		}).join('') + `<td>${esc(h.gene_start)}-${esc(h.gene_end)} (${esc(h.orf_strand)})${h.embedded_polyprotein ? ' · embedded' : ''}</td></tr>`;
	}
	html += '</tbody></table>';
	$('hitsTable').innerHTML = html;
}

function renderStats(res) {
	const rows = res.marker_stats || [];
	const cols = ['marker', 'label', 'n_ref_species', 'n_ref_genera', 'n_ref_panel', 'median_ref_aa_len', 'n_query_genomes_hit', 'in_combined', 'alignment_length', 'panel_genera'];
	let html = '<table><thead><tr>' + cols.map((c) => `<th>${esc(c)}</th>`).join('') + '</tr></thead><tbody>';
	for (const r of rows) {
		html += '<tr>' + cols.map((c) => `<td>${esc(r[c])}</td>`).join('') + '</tr>';
	}
	html += '</tbody></table>';
	$('statsTable').innerHTML = html;
}

function renderDownloads(res) {
	const jobId = res.job_id;
	const files = res.files || {};
	const isExample = Boolean(res.example);
	const linkFor = (name) => isExample ? exampleFileUrl(name) : fileUrl(jobId, name);
	const links = [];
	links.push([isExample ? exampleFileUrl('example_bundle.zip') : `${API}/jobs/${jobId}/download.zip`,
		isExample ? t('Download example ZIP', '下载示例 ZIP') : t('Download job ZIP', '下载任务 ZIP'), true, true]);
	if (files.tree_and) links.push([linkFor(files.tree_and), 'Newick (AND)', false, true]);
	if (files.tree_or) links.push([linkFor(files.tree_or), 'Newick (OR)', false, true]);
	if (files.combined_and) links.push([linkFor(files.combined_and), t('Combined MSA (AND)', '拼接比对（AND）'), false, true]);
	if (files.combined_or) links.push([linkFor(files.combined_or), t('Combined MSA (OR)', '拼接比对（OR）'), false, true]);
	for (const [key, label] of [['marker_hits', 'marker_hits.tsv'], ['marker_stats', 'marker_stats.tsv'], ['coverage', 'marker_coverage.tsv'], ['orfs', 'queries.orf.faa'], ['overlay', 'overlay.json'], ['manifest', 'manifest.json']]) {
		if (files[key]) links.push([linkFor(files[key]), label, false, true]);
	}
	links.push(['/phylo/', t('Cross-check: ICTV taxonomy tree', '对照：ICTV 分类树'), false, false]);
	links.push(['/phylo/molecular/', t('Cross-check: ICTV molecular trees', '对照：ICTV 分子树'), false, false]);
	$('downloadRow').innerHTML = links.map(([href, label, primary, download]) =>
		`<a href="${esc(href)}"${primary ? ' style="background:var(--green);color:#fff"' : ''}${download && isExample ? ' download' : ''}>${esc(label)}</a>`).join('');
}

function destroyTree() {
	if (treeHandle && typeof treeHandle.destroy === 'function') {
		try { treeHandle.destroy(); } catch (_err) { /* detached */ }
	}
	treeHandle = null;
	const box = $('treeBox');
	if (box) box.innerHTML = '';
	const ctrl = $('viewerControls');
	if (ctrl) ctrl.innerHTML = `<div class="hint">${esc(t('Archaeopteryx controls appear after a tree is loaded.', '树加载后显示 Archaeopteryx 控制面板。'))}</div>`;
}

function launchTree(mode) {
	if (!currentResult || !currentResult.trees) return;
	const newick = currentResult.trees[mode];
	const box = $('treeBox');
	if (!newick) {
		box.innerHTML = `<div class="empty-result">${esc(t('No tree is available for this mode (too few sequences or empty concatenation).', '该模式没有可用的树（序列不足或拼接为空）。'))}</div>`;
		return;
	}
	if (!window.archaeopteryx || typeof window.archaeopteryx.launchArchaeopteryx !== 'function') {
		box.innerHTML = `<div class="empty-result">${esc(t('The Archaeopteryx viewer script is not loaded.', 'Archaeopteryx viewer 脚本未加载。'))}</div>`;
		return;
	}
	destroyTree();
	box.innerHTML = '';
	try {
		treeHandle = window.archaeopteryx.launchArchaeopteryx(
			box,
			`marker_tree_${mode}.nwk`,
			newick,
			{
				layout: 'rectangular',
				nhConfidenceValuesInBrackets: false,
				nhConfidenceValuesAsInternalNames: true,
				enableAccessToDatabases: false,
				enableDownloads: true,
				pngExportScale: 2,
				collapseControlPanel: false,
				genomeOverlay: currentOverlay || null,
			},
		);
	} catch (err) {
		box.innerHTML = `<div class="empty-result">${esc(t('Tree rendering failed: could not parse Newick or overlay.', '树渲染失败：Newick 或 overlay 无法解析。'))}</div>`;
		$('treeMeta').textContent = t('render failed', '渲染失败');
		return;
	}
	const panel = box.querySelector('.aptx-panel');
	const ctrl = $('viewerControls');
	if (panel && ctrl) {
		ctrl.innerHTML = '';
		ctrl.appendChild(panel);
	}
	const concat = (currentResult.concat || {})[mode] || {};
	$('treeMeta').textContent = t(
		`${concat.n_sequences || '—'} tips · ${concat.alignment_length || '—'} cols · gap ${((concat.gap_fraction || 0) * 100).toFixed(1)}% · ${mode.toUpperCase()}`,
		`${concat.n_sequences || '—'} 个叶 · ${concat.alignment_length || '—'} 列 · gap ${((concat.gap_fraction || 0) * 100).toFixed(1)}% · ${mode.toUpperCase()}`);
	activeTreeMode = mode;
	for (const btn of document.querySelectorAll('#treeTabs button')) {
		btn.classList.toggle('active', btn.dataset.mode === mode);
	}
}

async function renderTreeTabs(res) {
	const trees = res.trees || {};
	const box = $('treeTabs');
	box.innerHTML = '';
	const modes = ['and', 'or'].filter((m) => trees[m]);
	if (!modes.length) {
		$('treeBox').innerHTML = `<div class="empty-result">${esc(t('No tree was generated for this job (see the warnings above).', '本次任务没有成功生成树（请查看上方警告）。'))}</div>`;
		$('treeMeta').textContent = 'no tree';
		return;
	}
	for (const mode of modes) {
		const btn = document.createElement('button');
		btn.type = 'button';
		btn.dataset.mode = mode;
		btn.textContent = `${mode.toUpperCase()} ${t('tree', '树')}`;
		btn.addEventListener('click', () => launchTree(mode));
		box.appendChild(btn);
	}
	const preferred = modes.includes('and') ? 'and' : modes[0];
	try {
		if (res.files && res.files.overlay) {
			const overlayUrl = res.example
				? exampleFileUrl(res.files.overlay)
				: `${API}/jobs/${res.job_id}/files/${encodeURIComponent(res.files.overlay)}`;
			const r = await fetch(overlayUrl, { cache: 'no-store' });
			if (r.ok) currentOverlay = await r.json();
		}
	} catch (_err) { currentOverlay = null; }
	launchTree(preferred);
}

function renderResult(res) {
	currentResult = res;
	$('emptyResult').classList.add('hidden');
	$('resultBody').classList.remove('hidden');
	const oldSummary = document.getElementById('summaryText');
	if (oldSummary) oldSummary.remove();
	$('resultMeta').textContent = res.example
		? `${t('Example result', '示例结果')} · ${res.family || ''} · ${(res.markers || []).join(' + ')}`
		: `${res.family || ''} · ${(res.markers || []).join(' + ')} · ${res.job_id}`;
	// Replace the summary cards and add the text summary right after them.
	$('summaryBox').innerHTML = '';
	renderSummary(res);
	renderWarnings(res);
	renderCoverage(res);
	renderHits(res);
	renderStats(res);
	renderDownloads(res);
	destroyTree();
	renderTreeTabs(res);
}

// ---------------------------------------------------------------------------
// resume from ?jobID=
// ---------------------------------------------------------------------------
async function resumeFromUrl() {
	const params = new URLSearchParams(window.location.search);
	const jobId = params.get('jobID') || params.get('jobid');
	if (!jobId) return false;
	currentJobId = jobId;
	$('jobMeta').textContent = `Job ${jobId}`;
	try {
		const res = await fetch(`${API}/jobs/${jobId}`, { cache: 'no-store' });
		const data = await res.json().catch(() => ({}));
		if (!res.ok) throw new Error(apiError(data, `HTTP ${res.status}`));
		if (data.status === 'complete') {
			setProgress(100);
			status(t(`Complete: ${data.message || 'done'}`, `完成：${data.message || 'done'}`));
			await loadResult(jobId);
		} else if (data.status === 'error') {
			status(t(`Job failed: ${data.message || 'unknown error'}`, `任务失败：${data.message || '未知错误'}`), true);
		} else {
			startPolling(jobId);
		}
		return true;
	} catch (err) {
		status(t(`Cannot open job ${jobId}: ${err.message}`, `无法打开任务 ${jobId}：${err.message}`), true);
		return false;
	}
}

// ---------------------------------------------------------------------------
// boot
// ---------------------------------------------------------------------------
$('seqInput').addEventListener('input', updateSeqCount);
$('familySelect').addEventListener('change', () => { applyFamily(); });
$('fileInput').addEventListener('change', async (event) => {
	const file = event.target.files && event.target.files[0];
	if (!file) return;
	try {
		$('seqInput').value = await file.text();
		updateSeqCount();
		status(t(`Loaded file ${file.name}`, `已载入文件 ${file.name}`));
	} catch (err) {
		status(t(`File read failed: ${err.message}`, `文件读取失败：${err.message}`), true);
	}
	event.target.value = '';
});
$('loadTmv').addEventListener('click', () => loadExample('tmv', 'Virgaviridae'));
$('loadCsmv').addEventListener('click', () => loadExample('csmv', 'Geminiviridae'));
$('loadTbsv').addEventListener('click', () => loadExample('tbsv', 'Tombusviridae'));
$('clearInput').addEventListener('click', () => { $('seqInput').value = ''; updateSeqCount(); });
$('submitBtn').addEventListener('click', submitJob);
$('loadExampleResult').addEventListener('click', () => {
	history.replaceState(null, '', window.location.pathname);
	status(t('Loaded built-in example result.', '已载入内置示例结果。'));
	loadExampleResult();
});

document.addEventListener('pvdb:langchange', () => {
	updateSeqCount();
	if (catalog) {
		const fam = $('familySelect').value;
		renderFamilyInfo(fam);
		renderMarkers(fam);
	}
	if (currentResult) renderResult(currentResult);
});

updateSeqCount();
loadCatalog().then(async () => {
	const opened = await resumeFromUrl();
	if (!opened) await loadExampleResult();
});
