/* SDT browser app: MUSCLE wasm pairwise identities → matrix, clusters, UPGMA tree. */
'use strict';

const $ = (id) => document.getElementById(id);

const state = {
	seqs: [],
	matrix: null,
	order: [],
	clusters: [],
	threshold: 80,
	running: false,
	selected: null,        // [i, j] pinned pair
	selectedCluster: null, // cluster index
	alignmentMode: 'pair',
	msaRecords: null,
	mode: 'sdt',           // 'sdt' | 'codon'
	metric: 'nt',          // active matrix in codon mode: 'nt' | 'aa'
	ntMatrix: null,
	aaMatrix: null,
	codon: null,           // { records, table, condenseGap, maxLength, codonCount, warnings }
};

const DISPLAY_DEFAULTS = {
	scheme: 'plantdb',
	showValues: false,
	showGrid: true,
	lowerTriangle: false,
	fontSize: 11,
	labelLen: 16,
	zoom: 1,
	legendPreset: 'top-right',
	legendX: null,
	legendY: null,
	reverse: false,
	customLow: '#3b4cc0',
	customMid: '#f7f7f7',
	customHigh: '#b40426',
	scaleMode: 'fixed',
	colorMin: 70,
	colorMax: 100,
	legendWidth: 120,
	italicLabels: false,
};

function loadDisplay() {
	try {
		const stored = JSON.parse(localStorage.getItem('sdt-display') || '{}');
		const value = stored && typeof stored === 'object' ? stored : {};
		// One-time migration: the old red/green palette was visually harsh and
		// the legend was showing before any matrix existed.
		if (!localStorage.getItem('sdt-theme-v2')) {
			value.scheme = 'plantdb';
			localStorage.setItem('sdt-display', JSON.stringify(value));
			localStorage.setItem('sdt-theme-v2', '1');
		}
		return Object.assign({}, DISPLAY_DEFAULTS, value);
	} catch (error) {
		return { ...DISPLAY_DEFAULTS };
	}
}

const display = loadDisplay();

// The matrix lives in a padded, scrollable workspace so it can always be
// grabbed and panned — even when it fits at 100%.
let matrixScrollOwner = null;
let centerMatrixOnNextRender = false;
function centerMatrixScroll() {
	const wrap = $('matrixWrap');
	if (!wrap) return;
	wrap.scrollLeft = Math.max(0, Math.round((wrap.scrollWidth - wrap.clientWidth) / 2));
	wrap.scrollTop = Math.max(0, Math.round((wrap.scrollHeight - wrap.clientHeight) / 2));
}

function saveDisplay() {
	try { localStorage.setItem('sdt-display', JSON.stringify(display)); } catch (error) { /* ignore */ }
}

// ---------------- FASTA ----------------
function parseFasta(text, options = {}) {
	const keepGaps = Boolean(options.keepGaps);
	const fullHeader = Boolean(options.fullHeader);
	const records = [];
	let header = null;
	let chunks = [];
	for (const raw of String(text).split(/\r?\n/)) {
		const line = raw.trim();
		if (!line) continue;
		if (line[0] === '>') {
			if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
			const body = line.slice(1).trim();
			if (!body) throw new Error('Empty FASTA header');
			header = fullHeader ? body : body.split(/\s+/)[0];
			chunks = [];
		} else if (header !== null) {
			// Pairwise SDT input is unaligned, so gaps are stripped. Codon input is
			// already aligned and must keep '-' (and '.' used by some aligners).
			chunks.push(line.replace(keepGaps ? /\s/g : /[\s-]/g, ''));
		}
	}
	if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
	return records;
}

// ---------------- worker pool ----------------
function runWithWorkers(seqs, pairs, onProgress) {
	const workerCount = Math.max(1, Math.min(8, navigator.hardwareConcurrency || 2, Math.ceil(pairs.length / 25)));
	const chunks = Array.from({ length: workerCount }, () => []);
	pairs.forEach((pair, index) => chunks[index % workerCount].push(pair));

	return new Promise((resolve, reject) => {
		let ready = 0;
		let finished = 0;
		let donePairs = 0;
		const results = [];
		const workers = [];

		const fail = (error) => {
			for (const worker of workers) worker.terminate();
			reject(error instanceof Error ? error : new Error(String(error)));
		};

		for (let w = 0; w < workerCount; w++) {
			const worker = new Worker('worker.js');
			workers.push(worker);
			const chunk = chunks[w];

			worker.onerror = (event) => fail(event.message || 'Worker error');
			worker.onmessage = (event) => {
				const msg = event.data || {};
				if (msg.type === 'ready') {
					ready += 1;
					worker.postMessage({ type: 'run', pairs: chunk, seqs, jobId: w });
					return;
				}
				if (msg.type === 'progress') {
					donePairs += msg.done;
					onProgress(Math.min(donePairs, pairs.length), pairs.length);
					return;
				}
				if (msg.type === 'done') {
					results.push(...msg.results);
					finished += 1;
					if (finished === workerCount) {
						for (const item of workers) item.terminate();
						resolve(results);
					}
					return;
				}
				if (msg.type === 'error') fail(new Error(msg.message || 'Worker failed'));
			};
			worker.postMessage({ type: 'init' });
		}
	});
}

// ---------------- on-demand pairwise alignment ----------------
const alignState = {
	worker: null,
	readyPromise: null,
	resolveReady: null,
	rejectReady: null,
	requestId: 0,
	pending: new Map(),
	cache: new Map(),
};

function rejectAlignWorker(error) {
	if (alignState.rejectReady) alignState.rejectReady(error);
	for (const [, pending] of alignState.pending) pending.reject(error);
	alignState.pending.clear();
	alignState.worker = null;
	alignState.readyPromise = null;
}

function ensureAlignWorker() {
	if (alignState.worker) return alignState.readyPromise;
	alignState.worker = new Worker('worker.js');
	alignState.readyPromise = new Promise((resolve, reject) => {
		alignState.resolveReady = resolve;
		alignState.rejectReady = reject;
	});
	alignState.worker.onmessage = (event) => {
		const msg = event.data || {};
		if (msg.type === 'ready') {
			alignState.resolveReady();
			alignState.readyPromise = Promise.resolve();
			return;
		}
		if (msg.type === 'aligned' || msg.type === 'alignerror' || msg.type === 'msa' || msg.type === 'msaerror') {
			const pending = alignState.pending.get(msg.requestId);
			if (!pending) return;
			alignState.pending.delete(msg.requestId);
			if (msg.type === 'aligned') pending.resolve({ a: msg.a, b: msg.b });
			else if (msg.type === 'msa') pending.resolve({ records: msg.records });
			else pending.reject(new Error(msg.message || 'Alignment failed'));
			return;
		}
		if (msg.type === 'error') rejectAlignWorker(new Error(msg.message || 'Worker failed'));
	};
	alignState.worker.onerror = (event) => rejectAlignWorker(new Error(event.message || 'Worker error'));
	alignState.worker.postMessage({ type: 'init' });
	return alignState.readyPromise;
}

function requestAlignment(i, j) {
	const key = i < j ? `${i}|${j}` : `${j}|${i}`;
	if (alignState.cache.has(key)) return Promise.resolve(alignState.cache.get(key));
	return ensureAlignWorker().then(() => new Promise((resolve, reject) => {
		const requestId = ++alignState.requestId;
		alignState.pending.set(requestId, {
			resolve: (value) => { alignState.cache.set(key, value); resolve(value); },
			reject,
		});
		alignState.worker.postMessage({ type: 'align', requestId, a: state.seqs[i], b: state.seqs[j] });
	}));
}

function requestMsa(seqs) {
	// Run MSA on a fresh MUSCLE module. Reusing the pairwise worker after a
	// callMain leaves its Emscripten FS in a state where the next MSA exits
	// with "FS error"; a one-shot worker keeps pair and MSA runs independent.
	return new Promise((resolve, reject) => {
		const worker = new Worker('worker.js');
		let settled = false;
		const finish = (fn, value) => {
			if (settled) return;
			settled = true;
			worker.terminate();
			fn(value);
		};
		worker.onerror = (event) => finish(reject, new Error(event.message || 'MSA worker error'));
		worker.onmessage = (event) => {
			const msg = event.data || {};
			if (msg.type === 'ready') {
				worker.postMessage({
					type: 'msa',
					requestId: 1,
					seqs: seqs.map((item) => ({ id: item.id, seq: item.seq })),
				});
				return;
			}
			if (msg.type === 'msa') {
				finish(resolve, { records: msg.records });
				return;
			}
			if (msg.type === 'msaerror' || msg.type === 'error') {
				finish(reject, new Error(msg.message || 'MSA failed'));
			}
		};
		worker.postMessage({ type: 'init' });
	});
}

function escapeHtml(text) {
	return String(text).replace(/[&<>"']/g, (char) => ({
		'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
	}[char]));
}

let alignWrap = true;

let alignedFastaName = 'aligned.fas';
let alignedFastaText = '';

function toFastaText(records, width = 80) {
	const nl = String.fromCharCode(10);
	return records.map((record) => {
		const seq = String(record.seq || '');
		const lines = seq.match(new RegExp(`.{1,${width}}`, 'g')) || [''];
		return `>${record.id}${nl}${lines.join(nl)}`;
	}).join(nl) + nl;
}

function setAlignedFasta(records, label, fileName) {
	const clean = (records || []).filter((record) => record && record.id && record.seq);
	alignedFastaText = clean.length ? toFastaText(clean) : '';
	alignedFastaName = fileName || 'aligned.fas';
	const button = $('downloadAlignedFasta');
	if (button) {
		button.disabled = !alignedFastaText;
		button.title = clean.length
			? `${label || 'alignment'} · ${clean.length} sequence${clean.length === 1 ? '' : 's'} · ${clean[0].seq.length} columns`
			: 'Run SDT to download an alignment';
	}
}

function clearAlignedFasta() {
	alignedFastaText = '';
	const button = $('downloadAlignedFasta');
	if (button) button.disabled = true;
}

function renderAlignmentHtml(aligned, i, j) {
	const container = $('alignmentView');
	const hint = $('alignmentHint');
	const a = aligned.a;
	const b = aligned.b;
	const n = Math.min(a.length, b.length);
	let mismatches = 0;
	let gaps = 0;
	for (let k = 0; k < n; k++) {
		if (a[k] !== '-' && b[k] !== '-') {
			if (a[k] !== b[k]) mismatches += 1;
		} else {
			gaps += 1;
		}
	}
	const idA = state.seqs[i].id;
	const idB = state.seqs[j].id;
	const identity = state.matrix ? state.matrix[i][j] : 0;
	hint.innerHTML = `<b>${escapeHtml(idA)}</b> vs <b>${escapeHtml(idB)}</b> · ${(identity * 100).toFixed(2)}% · ${mismatches} mismatches · ${gaps} gap columns · ${a.length} columns`;

	const mode = $('alignHighlight').value;
	const chunkSize = alignWrap ? 80 : Math.max(1, a.length);
	const blocks = [];
	for (let start = 0; start < a.length; start += chunkSize) {
		const end = Math.min(a.length, start + chunkSize);
		const seqA = [];
		const seqB = [];
		const conserve = [];
		for (let k = start; k < end; k++) {
			const ca = a[k];
			const cb = b[k];
			const isGap = ca === '-' || cb === '-';
			const mismatch = !isGap && ca !== cb;
			let classA = `base-${ca === '-' ? 'gap' : ca}`;
			let classB = `base-${cb === '-' ? 'gap' : cb}`;
			if (mode === 'conservation') {
				if (mismatch) { classA += ' mismatch'; classB += ' mismatch'; }
			} else if (mode === 'mismatch') {
				if (mismatch) { classA += ' mismatch'; classB += ' mismatch'; }
				else { classA += ' dim'; classB += ' dim'; }
			}
			seqA.push(`<span class="${classA}">${escapeHtml(ca)}</span>`);
			seqB.push(`<span class="${classB}">${escapeHtml(cb)}</span>`);
			conserve.push(!isGap && ca === cb ? '*' : ' ');
		}
		blocks.push(
			`<div class="aln-block">` +
			`<div class="aln-row"><span class="aln-name" title="${escapeHtml(idA)}">${escapeHtml(idA)}</span><span class="aln-seq">${seqA.join('')}</span></div>` +
			`<div class="aln-row"><span class="aln-name" title="${escapeHtml(idB)}">${escapeHtml(idB)}</span><span class="aln-seq">${seqB.join('')}</span></div>` +
			`<div class="aln-row"><span class="aln-name">Conserved</span><span class="aln-seq aln-conserve">${conserve.join('')}</span></div>` +
			`</div>`
		);
	}
	container.innerHTML = blocks.join('');
	setAlignedFasta([{ id: idA, seq: a }, { id: idB, seq: b }], 'pairwise', 'pairwise_alignment.fas');
}

function renderMsaHtml(records) {
	const container = $('alignmentView');
	const hint = $('alignmentHint');
	const byId = new Map(records.map((record) => [record.id, record.seq]));
	const ordered = state.seqs.map((seq) => ({ id: seq.id, seq: byId.get(seq.id) })).filter((record) => record.seq);
	const rows = ordered.length ? ordered : records;
	const visible = rows.slice(0, 100);
	const length = visible[0] ? visible[0].seq.length : 0;

	let conservedColumns = 0;
	const conserved = new Array(length).fill(true);
	for (let column = 0; column < length; column++) {
		const first = visible[0].seq[column];
		let ok = first !== '-';
		for (let r = 1; ok && r < visible.length; r++) {
			if (visible[r].seq[column] !== first) ok = false;
		}
		conserved[column] = ok;
		if (ok) conservedColumns += 1;
	}
	hint.innerHTML = `<b>Multiple alignment</b> · ${rows.length} sequences${rows.length > visible.length ? ` (showing ${visible.length})` : ''} · ${length} columns · ${conservedColumns} conserved columns`;

	const mode = $('alignHighlight').value;
	const chunkSize = alignWrap ? 80 : Math.max(1, length);
	const blocks = [];
	for (let start = 0; start < length; start += chunkSize) {
		const end = Math.min(length, start + chunkSize);
		const blockRows = [];
		for (const record of visible) {
			const cells = [];
			for (let column = start; column < end; column++) {
				const char = record.seq[column];
				let className = `base-${char === '-' ? 'gap' : char}`;
				if (mode === 'mismatch') className += conserved[column] ? ' dim' : ' mismatch';
				cells.push(`<span class="${className}">${escapeHtml(char)}</span>`);
			}
			blockRows.push(`<div class="aln-row"><span class="aln-name" title="${escapeHtml(record.id)}">${escapeHtml(record.id)}</span><span class="aln-seq">${cells.join('')}</span></div>`);
		}
		const conserveRow = conserved.slice(start, end).map((value) => (value ? '*' : ' ')).join('');
		blockRows.push(`<div class="aln-row"><span class="aln-name">Conserved</span><span class="aln-seq aln-conserve">${conserveRow}</span></div>`);
		blocks.push(`<div class="aln-block">${blockRows.join('')}</div>`);
	}
	container.innerHTML = blocks.join('');
	setAlignedFasta(rows, 'all sequences', 'all_sequences_alignment.fas');
}

function codonAlignmentHtml(records, i, j) {
	const container = $('alignmentView');
	const hint = $('alignmentHint');
	const left = records[i];
	const right = records[j];
	if (!left || !right) {
		container.innerHTML = '<p class="hint">Select a pair in the matrix.</p>';
		return;
	}
	const ntIdentity = state.ntMatrix ? state.ntMatrix[i][j] : 0;
	const aaIdentity = state.aaMatrix ? state.aaMatrix[i][j] : 0;
	const codonCount = Math.min(left.aa.length, right.aa.length);
	let aaDiff = 0;
	let gapColumns = 0;
	for (let k = 0; k < codonCount; k += 1) {
		const bothGap = left.aa[k] === '-' && right.aa[k] === '-';
		if (left.aa[k] !== right.aa[k] && !bothGap) aaDiff += 1;
		for (let b = 0; b < 3; b += 1) {
			const ca = left.seq[k * 3 + b];
			const cb = right.seq[k * 3 + b];
			if (ca === '-' || cb === '-') gapColumns += 1;
		}
	}
	hint.innerHTML = `<b>${escapeHtml(left.id)}</b> vs <b>${escapeHtml(right.id)}</b> · `
		+ `nt <b>${CodonIdentity.formatPercent(ntIdentity)}%</b> · aa <b>${CodonIdentity.formatPercent(aaIdentity)}%</b>`
		+ ` · ${codonCount} codons · ${aaDiff} aa differences · ${gapColumns} gap columns`;

	const mode = $('alignHighlight').value;
	const chunkNt = alignWrap ? 60 : Math.max(3, left.seq.length);
	const blocks = [];
	for (let start = 0; start < left.seq.length; start += chunkNt) {
		const end = Math.min(left.seq.length, start + chunkNt);
		const startCodon = Math.floor(start / 3);
		const endCodon = Math.ceil(end / 3);
		const ntPartsA = [];
		const ntPartsB = [];
		const aaPartsA = [];
		const aaPartsB = [];
		const conserve = [];
		for (let k = startCodon; k < endCodon; k += 1) {
			const codonA = left.seq.slice(k * 3, k * 3 + 3);
			const codonB = right.seq.slice(k * 3, k * 3 + 3);
			const bothGap = codonA === '---' && codonB === '---';
			const hasGap = codonA.indexOf('-') !== -1 || codonB.indexOf('-') !== -1;
			const codonDiff = codonA !== codonB && !bothGap;
			const codonClass = bothGap ? 'gap-codon' : (codonDiff ? 'mismatch' : '');
			const cellsA = [];
			const cellsB = [];
			for (let b = 0; b < 3; b += 1) {
				const ca = codonA[b] || '-';
				const cb = codonB[b] || '-';
				const baseDiff = ca !== cb && ca !== '-' && cb !== '-';
				let classA = `base-${ca === '-' ? 'gap' : ca}`;
				let classB = `base-${cb === '-' ? 'gap' : cb}`;
				if (mode === 'mismatch' && !baseDiff) { classA += ' dim'; classB += ' dim'; }
				if (baseDiff) { classA += ' mismatch'; classB += ' mismatch'; }
				cellsA.push(`<span class="${classA}">${escapeHtml(ca)}</span>`);
				cellsB.push(`<span class="${classB}">${escapeHtml(cb)}</span>`);
			}
			ntPartsA.push(`<span class="codon-group ${codonClass}">${cellsA.join('')}</span>`);
			ntPartsB.push(`<span class="codon-group ${codonClass}">${cellsB.join('')}</span>`);
			const aaA = left.aa[k] || '-';
			const aaB = right.aa[k] || '-';
			const aaDiffHere = aaA !== aaB;
			const aaClassA = aaDiffHere ? 'mismatch' : (mode === 'mismatch' ? 'dim' : '');
			const aaClassB = aaDiffHere ? 'mismatch' : (mode === 'mismatch' ? 'dim' : '');
			aaPartsA.push(`<span class="${aaClassA}">${escapeHtml(aaA)}</span>`);
			aaPartsB.push(`<span class="${aaClassB}">${escapeHtml(aaB)}</span>`);
			conserve.push(aaA === aaB && aaA !== '-' ? '*' : ' ');
		}
		blocks.push(
			`<div class="aln-block">` +
			`<div class="aln-row"><span class="aln-name" title="${escapeHtml(left.id)}">${escapeHtml(left.id)} · nt</span><span class="aln-seq">${ntPartsA.join(' ')}</span></div>` +
			`<div class="aln-row"><span class="aln-name" title="${escapeHtml(right.id)}">${escapeHtml(right.id)} · nt</span><span class="aln-seq">${ntPartsB.join(' ')}</span></div>` +
			`<div class="aln-row"><span class="aln-name">${escapeHtml(left.id)} · aa</span><span class="aln-seq aa-seq">${aaPartsA.join(' ')}</span></div>` +
			`<div class="aln-row"><span class="aln-name">${escapeHtml(right.id)} · aa</span><span class="aln-seq aa-seq">${aaPartsB.join(' ')}</span></div>` +
			`<div class="aln-row"><span class="aln-name">Conserved aa</span><span class="aln-seq aln-conserve">${conserve.join(' ')}</span></div>` +
			`</div>`
		);
	}
	container.innerHTML = `<div class="codon-summary"><span>Reading frame: codon 1 = column 1</span><span>nt/aa values are pairwise identities</span></div>` + blocks.join('');
	setAlignedFasta([{ id: left.id, seq: left.seq }, { id: right.id, seq: right.seq }], 'codon-aligned pair', 'codon_pair_alignment.fas');
}

function renderCodonAlignment() {
	const container = $('alignmentView');
	const hint = $('alignmentHint');
	if (!state.codon || !state.selected || !state.matrix) {
		container.innerHTML = '<p class="hint">Click a matrix cell to view the codon alignment.</p>';
		hint.textContent = 'Click a cell to inspect nt / aa alignment.';
		return;
	}
	const [i, j] = state.selected;
	codonAlignmentHtml(state.codon.records, i, j);
}

async function renderAlignment() {
	const container = $('alignmentView');
	const hint = $('alignmentHint');
	clearAlignedFasta();
	if (state.mode === 'codon') {
		renderCodonAlignment();
		return;
	}
	if (state.mode === 'prealigned') {
		if (state.selected && state.matrix) {
			const [i, j] = state.selected;
			renderAlignmentHtml({ a: state.seqs[i].seq, b: state.seqs[j].seq }, i, j);
		} else {
			container.innerHTML = '<p class="hint">Click a matrix cell to view the pre-aligned pair.</p>';
			hint.textContent = 'Pre-aligned input · click a cell.';
		}
		return;
	}
	if (state.alignmentMode === 'msa') {
		if (state.msaRecords) {
			renderMsaHtml(state.msaRecords);
		} else {
			container.innerHTML = '<p class="hint">Click “Build all-seq MSA” if you need one alignment containing all sequences.</p>';
			hint.textContent = 'Multiple alignment not built yet.';
		}
		return;
	}
	if (!state.selected || !state.matrix) {
		container.innerHTML = '<p class="hint">The first pair is shown automatically; click another matrix cell to switch pairs.</p>';
		hint.textContent = 'Click a cell for pairwise alignment.';
		return;
	}
	const [i, j] = state.selected;
	hint.textContent = 'Running MUSCLE wasm…';
	container.innerHTML = '<p class="hint">Aligning the selected pair…</p>';
	try {
		const aligned = await requestAlignment(i, j);
		if (!state.selected || state.selected[0] !== i || state.selected[1] !== j || state.alignmentMode !== 'pair') return;
		renderAlignmentHtml(aligned, i, j);
	} catch (error) {
		hint.textContent = 'Alignment failed';
		container.innerHTML = `<p class="hint">${escapeHtml(error.message)}</p>`;
	}
}

// ---------------- matrix / order ----------------
function buildMatrix(n, results) {
	const matrix = Array.from({ length: n }, () => new Array(n).fill(1));
	for (const [i, j, value] of results) {
		matrix[i][j] = value;
		matrix[j][i] = value;
	}
	return matrix;
}

function neighborJoiningOrder(matrix) {
	const n = matrix.length;
	if (n < 4) return Array.from({ length: n }, (_, i) => i);
	let nodes = Array.from({ length: n }, (_, i) => ({ id: i, left: null, right: null }));
	let d = matrix.map((row) => row.map((value) => 1 - value));
	let nextId = n;

	while (nodes.length > 2) {
		const m = nodes.length;
		const r = new Array(m).fill(0);
		for (let i = 0; i < m; i++) for (let j = 0; j < m; j++) if (i !== j) r[i] += d[i][j];
		let best = Infinity;
		let a = 0;
		let b = 1;
		for (let i = 0; i < m; i++) {
			for (let j = i + 1; j < m; j++) {
				const q = (m - 2) * d[i][j] - r[i] - r[j];
				if (q < best - 1e-12) { best = q; a = i; b = j; }
			}
		}
		const dab = d[a][b];
		const newNode = { id: nextId++, left: nodes[a], right: nodes[b] };
		const newRow = [];
		for (let k = 0; k < m; k++) {
			if (k !== a && k !== b) newRow.push(0.5 * (d[a][k] + d[b][k] - dab));
		}
		const keep = [];
		for (let k = 0; k < m; k++) if (k !== a && k !== b) keep.push(k);
		const nextD = keep.map((ki) => keep.map((kj) => d[ki][kj]));
		for (let i = 0; i < newRow.length; i++) nextD[i].push(newRow[i]);
		nextD.push(newRow.concat([0]));
		d = nextD;
		nodes = keep.map((k) => nodes[k]).concat([newNode]);
	}
	const order = [];
	(function walk(node) {
		if (!node) return;
		if (node.left === null && node.right === null) order.push(node.id);
		else { walk(node.left); walk(node.right); }
	})({ left: nodes[0], right: nodes[1] });
	return order;
}

// ---------------- clustering ----------------
function clusterAt(matrix, threshold) {
	const n = matrix.length;
	const parent = Array.from({ length: n }, (_, i) => i);
	const find = (x) => (parent[x] === x ? x : (parent[x] = find(parent[x])));
	for (let i = 0; i < n; i++) {
		for (let j = i + 1; j < n; j++) {
			if (matrix[i][j] * 100 >= threshold) {
				const ri = find(i);
				const rj = find(j);
				if (ri !== rj) parent[rj] = ri;
			}
		}
	}
	const groups = new Map();
	for (let i = 0; i < n; i++) {
		const root = find(i);
		if (!groups.has(root)) groups.set(root, []);
		groups.get(root).push(i);
	}
	return Array.from(groups.values()).map((members, index) => ({ index, members }));
}

function contiguousRuns(positions) {
	const sorted = [...positions].sort((a, b) => a - b);
	if (!sorted.length) return [];
	const runs = [];
	let start = sorted[0];
	let previous = sorted[0];
	for (let i = 1; i < sorted.length; i++) {
		if (sorted[i] === previous + 1) {
			previous = sorted[i];
		} else {
			runs.push([start, previous]);
			start = sorted[i];
			previous = sorted[i];
		}
	}
	runs.push([start, previous]);
	return runs;
}

function clusterColor(index) {
	const palette = ['#bf4a1f', '#2f7d5b', '#7a5cc4', '#c28a1c', '#2d6fa8', '#b03a6a', '#5b8c2a', '#8a5a3c'];
	return palette[index % palette.length];
}

// ---------------- rendering: matrix ----------------
const canvas = $('matrix');
const ctx = canvas.getContext('2d');
const tooltip = $('tooltip');
let matrixLayout = null;

function hexToRgb(hex) {
	const value = hex.replace('#', '');
	return [
		parseInt(value.slice(0, 2), 16),
		parseInt(value.slice(2, 4), 16),
		parseInt(value.slice(4, 6), 16),
	];
}

const COLOR_PALETTES = {
	plantdb: ['#b85c4a', '#dfc27d', '#3f8f6b'].map(hexToRgb),
	viridis: ['#440154', '#482878', '#3e4989', '#31688e', '#26828e', '#1f9e89', '#35b779', '#6ece58', '#b5de2b', '#fde725'].map(hexToRgb),
	plasma: ['#0d0887', '#46039f', '#7201a8', '#9c179e', '#bd3786', '#d8576b', '#ed7953', '#fb9f3a', '#fdca26', '#f0f921'].map(hexToRgb),
	inferno: ['#000004', '#1b0c41', '#4a0c6b', '#781c6d', '#a52c60', '#cf4446', '#ed6925', '#fb9b06', '#f7d13d', '#fcffa4'].map(hexToRgb),
	magma: ['#000004', '#180f3d', '#440f76', '#721f81', '#9e2f7f', '#cd4071', '#f1605d', '#fd9668', '#feca8d', '#fcfdbf'].map(hexToRgb),
	cividis: ['#00224e', '#123570', '#3b496c', '#575d6d', '#707173', '#8a8678', '#a59c74', '#c3b369', '#e1cc55', '#fee838'].map(hexToRgb),
	turbo: ['#30123b', '#4145ab', '#4675ed', '#39a2fc', '#1bcfd4', '#24eca6', '#61fc6c', '#a4fc3b', '#d1e834', '#f3c63a', '#fe9b2d', '#f36315', '#d93806', '#b11901', '#7a0402'].map(hexToRgb),
	blues: ['#f7fbff', '#deebf7', '#c6dbef', '#9ecae1', '#6baed6', '#4292c6', '#2171b5', '#08519c', '#08306b'].map(hexToRgb),
	greens: ['#f7fcf5', '#e5f5e0', '#c7e9c0', '#a1d99b', '#74c476', '#41ab5d', '#238b45', '#006d2c', '#00441b'].map(hexToRgb),
	reds: ['#fff5f0', '#fee0d2', '#fcbba1', '#fc9272', '#fb6a4a', '#ef3b2c', '#cb181d', '#a50f15', '#67000d'].map(hexToRgb),
	purples: ['#fcfbfd', '#efedf5', '#dadaeb', '#bcbddc', '#9e9ac8', '#807dba', '#6a51a3', '#54278f', '#3f007d'].map(hexToRgb),
	oranges: ['#fff5eb', '#fee6ce', '#fdd0a2', '#fdae6b', '#fd8d3c', '#f16913', '#d94801', '#a63603', '#7f2704'].map(hexToRgb),
	greys: ['#ffffff', '#f0f0f0', '#d9d9d9', '#bdbdbd', '#969696', '#737373', '#525252', '#252525', '#000000'].map(hexToRgb),
	ylgnbu: ['#ffffd9', '#edf8b1', '#c7e9b4', '#7fcdbb', '#41b6c4', '#1d91c0', '#225ea8', '#253494', '#081d58'].map(hexToRgb),
	ylorrd: ['#ffffcc', '#ffeda0', '#fed976', '#feb24c', '#fd8d3c', '#fc4e2a', '#e31a1c', '#bd0026', '#800026'].map(hexToRgb),
	gnbu: ['#f7fcf0', '#e0f3db', '#ccebc5', '#a8ddb5', '#7bccc4', '#4eb3d3', '#2b8cbe', '#0868ac', '#084081'].map(hexToRgb),
	bugn: ['#f7fcfd', '#e5f5f9', '#ccece6', '#99d8c9', '#66c2a4', '#41ae76', '#238b45', '#006d2c', '#00441b'].map(hexToRgb),
	pubu: ['#fff7fb', '#ece7f2', '#d0d1e6', '#a6bddb', '#74a9cf', '#3690c0', '#0570b0', '#045a8d', '#023858'].map(hexToRgb),
	orrd: ['#fff7ec', '#fee8c8', '#fdd49e', '#fdbb84', '#fc8d59', '#ef6548', '#d7301f', '#b30000', '#7f0000'].map(hexToRgb),
	spectral: ['#9e0142', '#d53e4f', '#f46d43', '#fdae61', '#fee08b', '#ffffbf', '#e6f598', '#abdda4', '#66c2a5', '#3288bd', '#5e4fa2'].map(hexToRgb),
	rdylgn: ['#a50026', '#d73027', '#f46d43', '#fdae61', '#fee08b', '#ffffbf', '#d9ef8b', '#a6d96a', '#66bd63', '#1a9850', '#006837'].map(hexToRgb),
	rdylbu: ['#a50026', '#d73027', '#f46d43', '#fdae61', '#fee090', '#ffffbf', '#e0f3f8', '#abd9e9', '#74add1', '#4575b4', '#313695'].map(hexToRgb),
	rdbu: ['#67001f', '#b2182b', '#d6604d', '#f4a582', '#fddbc7', '#f7f7f7', '#d1e5f0', '#92c5de', '#4393c3', '#2166ac', '#053061'].map(hexToRgb),
	piyg: ['#8e0152', '#c51b7d', '#de77ae', '#f1b6da', '#fde0ef', '#f7f7f7', '#e6f5d0', '#b8e186', '#7fbc41', '#4d9221', '#276419'].map(hexToRgb),
	prgn: ['#40004b', '#762a83', '#9970ab', '#c2a5cf', '#e7d4e8', '#f7f7f7', '#d9f0d3', '#a6dba0', '#5aae61', '#1b7837', '#00441b'].map(hexToRgb),
	brbg: ['#543005', '#8c510a', '#bf812d', '#dfc27d', '#f6e8c3', '#f5f5f5', '#c7eae5', '#80cdc1', '#35978f', '#01665e', '#003c30'].map(hexToRgb),
	puor: ['#7f3b08', '#b35806', '#e08214', '#fdb863', '#fee0b6', '#f7f7f7', '#d8daeb', '#b2abd2', '#8073ac', '#542788', '#2d004b'].map(hexToRgb),
	coolwarm: ['#3b4cc0', '#6788ee', '#9abbff', '#c9d7f0', '#edd1c2', '#f7a889', '#e26952', '#b40426'].map(hexToRgb),
	seismic: ['#00004c', '#0000ff', '#4040ff', '#8080ff', '#bfbfff', '#ffffff', '#ffbfbf', '#ff8080', '#ff4040', '#ff0000', '#800000'].map(hexToRgb),
	jet: ['#000080', '#0000ff', '#0080ff', '#00ffff', '#80ff80', '#ffff00', '#ff8000', '#ff0000', '#800000'].map(hexToRgb),
	rainbow: ['#6e40aa', '#4c6edb', '#23a9f2', '#2dc7c4', '#7de584', '#d1e266', '#f8c166', '#f28e6b', '#d3436e', '#a02c8f', '#6e40aa'].map(hexToRgb),
};
COLOR_PALETTES.gray = COLOR_PALETTES.greys;
COLOR_PALETTES.bwr = COLOR_PALETTES.rdbu;

function interpolateRgb(stops, t) {
	const clamped = Math.max(0, Math.min(1, t));
	const scaled = clamped * (stops.length - 1);
	const index = Math.min(stops.length - 2, Math.floor(scaled));
	const local = scaled - index;
	const a = stops[index];
	const b = stops[index + 1];
	const channel = (k) => Math.round(a[k] + (b[k] - a[k]) * local);
	return [channel(0), channel(1), channel(2)];
}

function paletteStops(name) {
	if (name === 'custom') {
		return [display.customLow, display.customMid, display.customHigh].map(hexToRgb);
	}
	return COLOR_PALETTES[name] || null;
}

const colorRangeCache = { matrix: null, lo: 0.7, hi: 1 };

function colorRange() {
	if (display.scaleMode === 'data' && state.matrix && state.matrix.length) {
		if (colorRangeCache.matrix !== state.matrix) {
			let lo = Infinity;
			let hi = -Infinity;
			for (let i = 0; i < state.matrix.length; i += 1) {
				for (let j = i + 1; j < state.matrix.length; j += 1) {
					const value = state.matrix[i][j];
					if (Number.isFinite(value)) {
						lo = Math.min(lo, value);
						hi = Math.max(hi, value);
					}
				}
			}
			if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) {
				lo = 0.7;
				hi = 1;
			}
			colorRangeCache.matrix = state.matrix;
			colorRangeCache.lo = lo;
			colorRangeCache.hi = hi;
		}
		return [colorRangeCache.lo, colorRangeCache.hi];
	}
	let lo = Number(display.colorMin);
	let hi = Number(display.colorMax);
	if (!Number.isFinite(lo) || lo < 0) lo = 0;
	if (!Number.isFinite(hi) || hi > 100) hi = 100;
	if (hi <= lo) hi = lo + 1;
	return [lo / 100, hi / 100];
}

function colorFor(value, threshold = state.threshold) {
	const [lo, hi] = colorRange();
	const t = Math.max(0, Math.min(1, (value - lo) / (hi - lo || 1)));
	if (display.scheme === 'threshold') {
		const high = value * 100 >= threshold;
		return display.reverse ? (high ? '#cf8a74' : '#4f9d78') : (high ? '#4f9d78' : '#cf8a74');
	}
	if (display.scheme === 'sdt') {
		const scaled = display.reverse ? 1 - t : t;
		const hue = 8 + scaled * 132;
		const light = 60 - scaled * 14;
		return `hsl(${hue} ${45 + scaled * 15}% ${light}%)`;
	}
	const stops = paletteStops(display.scheme) || COLOR_PALETTES.viridis;
	const scaled = display.reverse ? 1 - t : t;
	const [r, g, b] = interpolateRgb(stops, scaled);
	return `rgb(${r} ${g} ${b})`;
}

const inkCache = new Map();
const inkProbe = document.createElement('canvas').getContext('2d');
function inkFor(color) {
	if (inkCache.has(color)) return inkCache.get(color);
	let dark = true;
	try {
		inkProbe.clearRect(0, 0, 1, 1);
		inkProbe.fillStyle = '#000';
		inkProbe.fillStyle = color;
		inkProbe.fillRect(0, 0, 1, 1);
		const [r, g, b] = inkProbe.getImageData(0, 0, 1, 1).data;
		dark = (0.299 * r + 0.587 * g + 0.114 * b) < 145;
	} catch (error) { /* fall back to white ink */ }
	const value = dark
		? { ink: '#ffffff', halo: 'rgba(0,0,0,0.55)' }
		: { ink: '#1a2e3f', halo: 'rgba(255,255,255,0.65)' };
	inkCache.set(color, value);
	return value;
}

function truncatedId(id) {
	return id.length > display.labelLen ? id.slice(0, Math.max(1, display.labelLen - 1)) + '…' : id;
}

function pairSummary(i, j) {
	if (state.mode === 'codon' && state.ntMatrix && state.aaMatrix && i !== j) {
		return {
			text: `${CodonIdentity.formatPercent(state.ntMatrix[i][j])}% nt · ${CodonIdentity.formatPercent(state.aaMatrix[i][j])}% aa`,
			nt: state.ntMatrix[i][j],
			aa: state.aaMatrix[i][j],
		};
	}
	const value = state.matrix ? state.matrix[i][j] : 0;
	return { text: `${(value * 100).toFixed(2)}% identity`, nt: value, aa: null };
}

function matrixCellLines(i, j, cell, zoom) {
	if (i === j) return ['100'];
	if (state.mode !== 'codon' || !state.ntMatrix || !state.aaMatrix) {
		const value = state.matrix ? state.matrix[i][j] : 0;
		return [(value * 100).toFixed(cell >= 26 && zoom >= 1 ? 1 : 0)];
	}
	const nt = state.ntMatrix[i][j] * 100;
	const aa = state.aaMatrix[i][j] * 100;
	if (cell >= 110) return [`${nt.toFixed(1)}/${aa.toFixed(1)}`];
	if (cell >= 30) {
		const digits = cell >= 50 ? 1 : 0;
		return [nt.toFixed(digits), aa.toFixed(digits)];
	}
	return [];
}

function renderMatrix() {
	const n = state.seqs.length;
	// In the three-column result layout the matrix card is narrower than the
	// 720 px canvas. On a fresh matrix (and untouched 100% zoom), shrink once
	// so all columns/labels are visible; zoom remains user-adjustable.
	if (state.matrix && state.matrix !== matrixScrollOwner && Math.abs((display.zoom || 1) - 1) < 0.001) {
		const stageWidth = $('matrixStage') ? $('matrixStage').clientWidth : 0;
		if (stageWidth > 0) {
			const fitPct = Math.max(60, Math.min(100, Math.round(((stageWidth - 30) / 720) * 20) * 5));
			if (fitPct < 100) {
				display.zoom = fitPct / 100;
				$('zoom').value = String(fitPct);
				$('zoomOut').textContent = `${fitPct}%`;
				saveDisplay();
			}
		}
	}
	const zoom = display.zoom || 1;
	const size = Math.round(720 * zoom);
	const dpr = Math.min(2, window.devicePixelRatio || 1);
	const backing = Math.round(size * dpr);
	if (canvas.width !== backing || canvas.height !== backing) {
		canvas.width = backing;
		canvas.height = backing;
	}
	canvas.style.width = `${size}px`;
	canvas.style.height = `${size}px`;
	ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
	ctx.clearRect(0, 0, size, size);
	if (!n || !state.matrix) {
		matrixLayout = null;
		positionLegend();
		return;
	}
	const order = state.order;
	const showLabels = n <= 60;
	ctx.font = `${display.fontSize * zoom}px Consolas, "Liberation Mono", monospace`;
	// Fixed label gutter: font size and label length change the text only,
	// not the matrix grid geometry.
	const margin = showLabels ? Math.min(size * 0.32, 240 * zoom) : 12;
	const bottom = showLabels ? Math.min(170 * zoom, Math.max(62 * zoom, (display.labelLen + 2) * 6.2 * zoom)) : 10 * zoom;
	const pad = 10 * zoom;
	const cell = Math.min((size - margin - pad) / n, (size - bottom - pad - 10 * zoom) / n);
	const top = Math.max(8 * zoom, (size - n * cell - bottom - pad) / 2);
	matrixLayout = { cell, margin, top, bottom, n, order, size };

	ctx.fillStyle = '#ffffff';
	ctx.fillRect(0, 0, size, size);

	for (let row = 0; row < n; row++) {
		for (let col = 0; col < n; col++) {
			if (display.lowerTriangle && row < col) continue;
			const i = order[row];
			const j = order[col];
			ctx.fillStyle = colorFor(state.matrix[i][j]);
			ctx.fillRect(margin + col * cell, top + row * cell, Math.ceil(cell), Math.ceil(cell));
		}
	}

	if (display.showGrid && !display.lowerTriangle && cell >= 6) {
		ctx.strokeStyle = 'rgba(44, 62, 80, 0.20)';
		ctx.lineWidth = Math.max(0.7, 0.7 * zoom);
		ctx.beginPath();
		for (let k = 0; k <= n; k++) {
			const x = margin + k * cell;
			const y = top + k * cell;
			ctx.moveTo(x, top);
			ctx.lineTo(x, top + n * cell);
			ctx.moveTo(margin, y);
			ctx.lineTo(margin + n * cell, y);
		}
		ctx.stroke();
	}

	if (cell >= 26) {
		ctx.textAlign = 'center';
		ctx.textBaseline = 'middle';
		for (let row = 0; row < n; row++) {
			for (let col = 0; col < n; col++) {
				if (display.lowerTriangle && row < col) continue;
				const diagonal = order[row] === order[col];
				// Cell values (including the diagonal 100) obey the Show values toggle.
				if (!display.showValues) continue;
				const lines = matrixCellLines(order[row], order[col], cell, zoom);
				if (!lines.length) continue;
				const widest = Math.max(...lines.map((line) => line.length));
				const valueFont = Math.max(7 * zoom, Math.min(display.fontSize * zoom, Math.floor(cell * 0.32), Math.floor(cell / (widest * 0.62))));
				ctx.font = `${valueFont}px Consolas, "Liberation Mono", monospace`;
				const lineHeight = valueFont * 1.08;
				const x = margin + col * cell + cell / 2;
				const centerY = top + row * cell + cell / 2;
				const ink = inkFor(colorFor(state.matrix[order[row]][order[col]]));
				for (let k = 0; k < lines.length; k += 1) {
					const y = centerY + (k - (lines.length - 1) / 2) * lineHeight;
					ctx.strokeStyle = ink.halo;
					ctx.lineWidth = 2;
					ctx.strokeText(lines[k], x, y);
					ctx.fillStyle = ink.ink;
					ctx.fillText(lines[k], x, y);
				}
			}
		}
	}

	if (showLabels && cell >= 8) {
		const labelFont = Math.max(8 * zoom, Math.min(display.fontSize * zoom, Math.floor(cell * 0.62)));
		ctx.font = `${display.italicLabels ? 'italic ' : ''}${labelFont}px Consolas, "Liberation Mono", monospace`;
		ctx.fillStyle = '#3d4d5c';
		ctx.textAlign = 'right';
		ctx.textBaseline = 'middle';
		for (let row = 0; row < n; row++) {
			ctx.fillText(truncatedId(state.seqs[order[row]].id), margin - 10, top + row * cell + cell / 2, Math.max(10, margin - 18));
		}
		if (cell >= 8) {
			ctx.save();
			ctx.beginPath();
			ctx.rect(margin, top, n * cell + 2, n * cell + bottom + 2);
			ctx.clip();
			ctx.font = `${display.italicLabels ? 'italic ' : ''}${Math.max(8 * zoom, Math.min(display.fontSize * zoom, cell * 0.78))}px Consolas, monospace`;
			ctx.fillStyle = '#3d4d5c';
			ctx.textAlign = 'right';
			ctx.textBaseline = 'middle';
			for (let col = 0; col < n; col++) {
				const x = margin + col * cell + cell / 2;
				const y = top + n * cell + 8 * zoom;
				ctx.save();
				ctx.translate(x, y);
				ctx.textAlign = 'right';
				ctx.rotate(-Math.PI / 2);
				ctx.fillText(truncatedId(state.seqs[order[col]].id), 0, 0, Math.max(20, bottom - 6 * zoom));
				ctx.restore();
			}
			ctx.restore();
		}
	}
	const wrap = $('matrixWrap');
	if (wrap) {
		wrap.classList.toggle('has-matrix', Boolean(state.matrix));
		wrap.classList.toggle('pannable', wrap.scrollWidth > wrap.clientWidth + 2 || wrap.scrollHeight > wrap.clientHeight + 2);
	}
	positionLegend();
	fitHistogramSize();
	if (state.matrix) {
		if (state.matrix !== matrixScrollOwner || centerMatrixOnNextRender) {
			matrixScrollOwner = state.matrix;
			centerMatrixOnNextRender = false;
			requestAnimationFrame(centerMatrixScroll);
		}
	} else {
		matrixScrollOwner = null;
	}
}

canvas.addEventListener('mousemove', (event) => {
	if (!matrixLayout || !state.matrix || panState) return;
	const rect = canvas.getBoundingClientRect();
	const scale = (matrixLayout.size || canvas.width) / rect.width;
	const x = (event.clientX - rect.left) * scale;
	const y = (event.clientY - rect.top) * scale;
	const { cell, margin, top, n } = matrixLayout;
	const col = Math.floor((x - margin) / cell);
	const row = Math.floor((y - top) / cell);
	if (row < 0 || col < 0 || row >= n || col >= n) {
		tooltip.hidden = true;
		return;
	}
	const i = state.order[row];
	const j = state.order[col];
	const summary = pairSummary(i, j);
	tooltip.innerHTML = `${escapeHtml(state.seqs[i].id)} vs ${escapeHtml(state.seqs[j].id)}<br><b>${escapeHtml(summary.text)}</b>`;
	tooltip.hidden = false;
	const stage = $('matrixStage');
	const stageRect = stage.getBoundingClientRect();
	const rawLeft = rect.left - stageRect.left + (margin + col * cell + cell / 2) / scale;
	const rawTop = rect.top - stageRect.top + (top + row * cell) / scale;
	const half = tooltip.offsetWidth / 2 + 8;
	const stageWidth = stage.clientWidth;
	tooltip.style.left = `${Math.max(half, Math.min(stageWidth - half, rawLeft))}px`;
	tooltip.style.top = `${Math.max(tooltip.offsetHeight * 1.2 + 8, rawTop)}px`;
});

function updateSelectionInfo() {
	const el = $('selection');
	if (!state.selected || !state.matrix) {
		el.innerHTML = 'Hover a cell for identity; click to pin a pair.';
		return;
	}
	const [i, j] = state.selected;
	const summary = pairSummary(i, j);
	const cluster = state.clusters.find((item) => item.members.includes(i) && item.members.includes(j));
	const relation = cluster
		? `same cluster (${state.threshold}%)`
		: `different clusters at ${state.threshold}%`;
	el.innerHTML = `<b>${escapeHtml(state.seqs[i].id)}</b> vs <b>${escapeHtml(state.seqs[j].id)}</b> · <b>${escapeHtml(summary.text)}</b> · ${relation} · click again to unpin`;
}

// After a run, open the first pair automatically so the alignment card is
// populated without an extra matrix click. Other pairs remain one click away.
function selectDefaultPair() {
	if (!state.matrix || !state.order || state.order.length < 2) return;
	state.selected = [state.order[0], state.order[1]];
	state.selectedCluster = null;
	state.alignmentMode = 'pair';
	updateSelectionInfo();
}

let suppressClick = false;
canvas.addEventListener('click', (event) => {
	if (suppressClick) { suppressClick = false; return; }
	if (!matrixLayout || !state.matrix) return;
	const rect = canvas.getBoundingClientRect();
	const scale = (matrixLayout.size || canvas.width) / rect.width;
	const x = (event.clientX - rect.left) * scale;
	const y = (event.clientY - rect.top) * scale;
	const { cell, margin, top, n, order } = matrixLayout;
	const col = Math.floor((x - margin) / cell);
	const row = Math.floor((y - top) / cell);
	if (row < 0 || col < 0 || row >= n || col >= n) {
		state.selected = null;
	} else if (display.lowerTriangle && row < col) {
		state.selected = null; // upper triangle is hidden
	} else {
		const pair = [order[row], order[col]];
		if (pair[0] === pair[1]) {
			state.selected = null; // diagonal is not a pair
		} else {
			state.selected = state.selected && state.selected[0] === pair[0] && state.selected[1] === pair[1] ? null : pair;
		}
	}
	state.alignmentMode = 'pair';
	updateSelectionInfo();
	renderMatrix();
	renderAlignment();
});

canvas.addEventListener('mouseleave', () => { tooltip.hidden = true; });

// Drag-to-pan the matrix workspace. The padded canvas always has a little
// scroll slack, so this works even at 100%.
let panState = null;
canvas.addEventListener('pointerdown', (event) => {
	if (event.button !== 0) return;
	const wrap = $('matrixWrap');
	if (!wrap.classList.contains('pannable')) return;
	panState = { x: event.clientX, y: event.clientY, left: wrap.scrollLeft, top: wrap.scrollTop, moved: false };
	try { canvas.setPointerCapture(event.pointerId); } catch (_) { /* ignore */ }
	tooltip.hidden = true;
	event.preventDefault();
});
function movePan(event) {
	if (!panState) return;
	if ((event.buttons & 1) === 0) { endPan(); return; }
	const dx = event.clientX - panState.x;
	const dy = event.clientY - panState.y;
	if (!panState.moved && Math.hypot(dx, dy) < 4) return;
	panState.moved = true;
	$('matrixWrap').classList.add('panning');
	const wrap = $('matrixWrap');
	wrap.scrollLeft = panState.left - dx;
	wrap.scrollTop = panState.top - dy;
	event.preventDefault();
}
function endPan() {
	if (!panState) return;
	const moved = panState.moved;
	panState = null;
	$('matrixWrap').classList.remove('panning');
	if (moved) {
		suppressClick = true;
		setTimeout(() => { suppressClick = false; }, 0);
	}
}
window.addEventListener('pointermove', movePan, { passive: false });
window.addEventListener('pointerup', endPan);
window.addEventListener('pointercancel', endPan);

// ---------------- rendering: clusters ----------------
function renderClusters() {
	const container = $('clusters');
	const hint = $('clusterHint');
	const clusters = state.clusters;
	if (hint) hint.textContent = clusters.length ? `${clusters.length} clusters at ${state.threshold}%` : '–';
	if (!container) return;
	container.innerHTML = '';

	if (!clusters.length) {
		container.innerHTML = '<p class="hint">Run SDT to see clusters.</p>';
		return;
	}

	const sorted = [...clusters].sort((a, b) => b.members.length - a.members.length);
	for (const cluster of sorted) {
		const card = document.createElement('div');
		card.className = 'cluster';
		const head = document.createElement('div');
		head.className = 'cluster-head';
		const dot = document.createElement('span');
		dot.className = 'dot';
		dot.style.background = clusterColor(cluster.index);
		const title = document.createElement('span');
		title.textContent = `Cluster ${cluster.index + 1} · ${cluster.members.length} seq`;
		head.append(dot, title);
		const members = document.createElement('div');
		members.className = 'cluster-members';
		for (const index of cluster.members) {
			const chip = document.createElement('span');
			chip.className = 'member';
			chip.textContent = state.seqs[index].id;
			members.appendChild(chip);
		}
		card.append(head, members);
		card.dataset.index = String(cluster.index);
		if (state.selectedCluster === cluster.index) {
			card.style.boxShadow = `0 0 0 2px ${clusterColor(cluster.index)} inset`;
		}
		card.addEventListener('click', () => {
			state.selectedCluster = state.selectedCluster === cluster.index ? null : cluster.index;
			renderClusters();
			renderMatrix();
		});
		container.appendChild(card);
	}
}

// ---------------- rendering: UPGMA tree ----------------
function buildUpgma(matrix) {
	const n = matrix.length;
	let clusters = Array.from({ length: n }, (_, i) => ({ members: [i], height: 0, left: null, right: null }));
	const dist = (a, b) => {
		let sum = 0;
		let count = 0;
		for (const i of a.members) {
			for (const j of b.members) {
				sum += 1 - matrix[i][j];
				count += 1;
			}
		}
		return count ? sum / count : 0;
	};
	while (clusters.length > 1) {
		let best = Infinity;
		let a = 0;
		let b = 1;
		for (let i = 0; i < clusters.length; i++) {
			for (let j = i + 1; j < clusters.length; j++) {
				const d = dist(clusters[i], clusters[j]);
				if (d < best - 1e-12) { best = d; a = i; b = j; }
			}
		}
		const merged = {
			members: clusters[a].members.concat(clusters[b].members),
			height: best / 2,
			left: clusters[a],
			right: clusters[b],
		};
		clusters = clusters.filter((_, index) => index !== a && index !== b).concat([merged]);
	}
	return clusters[0];
}

// ---------------- identity distribution ----------------
function computeHistogramData() {
	if (!state.matrix || state.matrix.length < 2) return null;
	const values = [];
	for (let i = 0; i < state.matrix.length; i++) {
		for (let j = i + 1; j < state.matrix.length; j++) values.push(state.matrix[i][j] * 100);
	}
	const minValue = Math.min(...values);
	const maxValue = Math.max(...values);
	let xMin = 40;
	if (minValue < 40) xMin = Math.max(0, Math.floor(minValue / 10) * 10);
	const xMax = 100;
	const binWidth = 0.5;
	const binCount = Math.round((xMax - xMin) / binWidth);
	const counts = new Array(binCount).fill(0);
	for (const value of values) {
		let index = Math.floor((value - xMin) / binWidth);
		index = Math.max(0, Math.min(binCount - 1, index));
		counts[index] += 1;
	}
	const proportions = counts.map((count) => count / values.length);
	const smoothed = smoothSeries(proportions, 1.2);
	const peakIndex = smoothed.indexOf(Math.max(...smoothed));
	const peak = xMin + (peakIndex + 0.5) * binWidth;

	const yMaxRaw = Math.max(...smoothed, 1e-6);
	const candidateSteps = [0.005, 0.01, 0.02, 0.025, 0.05, 0.1];
	let step = candidateSteps[candidateSteps.length - 1];
	for (const candidate of candidateSteps) {
		if (yMaxRaw / candidate <= 6) { step = candidate; break; }
	}
	const yMax = Math.max(step, Math.ceil(yMaxRaw / step) * step);
	return { values, minValue, maxValue, xMin, xMax, binWidth, counts, proportions, smoothed, peak, step, yMax };
}

const HIST_LAYOUT = { left: 66, right: 16, top: 18, bottom: 46 };

function renderHistogram() {
	const canvasEl = $('histogram');
	const c = canvasEl.getContext('2d');
	const hint = $('histHint');
	const dpr = Math.min(2, window.devicePixelRatio || 1);
	const width = canvasEl.width / dpr;
	const height = canvasEl.height / dpr;
	c.setTransform(dpr, 0, 0, dpr, 0, 0);
	c.clearRect(0, 0, width, height);
	c.fillStyle = '#ffffff';
	c.fillRect(0, 0, width, height);

	const data = computeHistogramData();
	if (!data) {
		hint.textContent = '–';
		c.fillStyle = '#8aa0b0';
		c.font = '13px -apple-system, "Segoe UI", "PingFang SC", sans-serif';
		c.textAlign = 'center';
		c.textBaseline = 'middle';
		c.fillText('Run SDT to see the identity distribution.', width / 2, height / 2);
		return;
	}

	const { values, minValue, maxValue, xMin, xMax, binWidth, smoothed, peak, step, yMax } = data;

	const left = HIST_LAYOUT.left;
	const right = 16;
	const top = 18;
	const bottom = 46;
	const plotWidth = width - left - right;
	const plotHeight = height - top - bottom;

	const xFor = (value) => left + ((value - xMin) / (xMax - xMin)) * plotWidth;
	const yFor = (value) => top + plotHeight - (value / yMax) * plotHeight;

	c.strokeStyle = '#d9d2c6';
	c.lineWidth = 1;
	c.setLineDash([4, 3]);
	const yTicks = Math.round(yMax / step);
	for (let k = 0; k <= yTicks; k++) {
		const value = (yMax / yTicks) * k;
		const y = yFor(value);
		c.beginPath();
		c.moveTo(left, y);
		c.lineTo(left + plotWidth, y);
		c.stroke();
	}
	c.setLineDash([]);

	c.strokeStyle = '#2c3e50';
	c.lineWidth = 1;
	c.beginPath();
	c.moveTo(left, top);
	c.lineTo(left, top + plotHeight);
	c.lineTo(left + plotWidth, top + plotHeight);
	c.stroke();

	c.fillStyle = '#5d6b7a';
	c.font = '11px sans-serif';
	c.textAlign = 'right';
	c.textBaseline = 'middle';
	const yDigits = yMax <= 0.3 ? 3 : 2;
	for (let k = 0; k <= yTicks; k++) {
		const value = (yMax / yTicks) * k;
		c.fillText(value.toFixed(yDigits), left - 8, yFor(value));
	}
	c.textAlign = 'center';
	c.textBaseline = 'top';
	for (let tick = xMin; tick <= xMax + 0.001; tick += 10) {
		c.fillText(String(Math.round(tick)), xFor(tick), top + plotHeight + 9);
	}
	c.font = '12px sans-serif';
	c.fillText('Identity (%)', left + plotWidth / 2, top + plotHeight + 28);

	c.save();
	c.translate(18, top + plotHeight / 2);
	c.rotate(-Math.PI / 2);
	c.textAlign = 'center';
	c.textBaseline = 'middle';
	c.fillText('Proportion', 0, 0);
	c.restore();

	c.strokeStyle = '#c00000';
	c.lineWidth = 2.4;
	c.lineJoin = 'round';
	c.lineCap = 'round';
	c.beginPath();
	for (let k = 0; k < smoothed.length; k++) {
		const value = xMin + (k + 0.5) * binWidth;
		const x = xFor(value);
		const y = yFor(smoothed[k]);
		if (k === 0) c.moveTo(x, y);
		else c.lineTo(x, y);
	}
	c.stroke();

	hint.textContent = `${values.length} pairs · peak ${peak.toFixed(1)}% · min ${minValue.toFixed(1)}% / max ${maxValue.toFixed(1)}%`
		+ (state.mode === 'codon' ? ` · ${state.metric} identity` : '');
}

function smoothSeries(values, sigmaBins) {
	const radius = Math.max(1, Math.ceil(sigmaBins * 3));
	const kernel = [];
	let sum = 0;
	for (let d = -radius; d <= radius; d++) {
		const weight = Math.exp(-0.5 * (d / sigmaBins) ** 2);
		kernel.push(weight);
		sum += weight;
	}
	const output = new Array(values.length).fill(0);
	for (let i = 0; i < values.length; i++) {
		let acc = 0;
		for (let d = -radius; d <= radius; d++) {
			const index = i + d;
			if (index >= 0 && index < values.length) acc += values[index] * kernel[d + radius];
		}
		output[i] = acc / sum;
	}
	return output;
}

function fitHistogramSize() {
	const canvasEl = $('histogram');
	const histCard = document.querySelector('.hist-card');
	if (!canvasEl || !histCard) return;
	const width = Math.max(320, Math.floor(histCard.clientWidth - 44));
	const height = Math.max(280, Math.min(560, Math.round(width * 0.42)));
	const dpr = Math.min(2, window.devicePixelRatio || 1);
	const backingW = Math.round(width * dpr);
	const backingH = Math.round(height * dpr);
	if (canvasEl.width === backingW && canvasEl.height === backingH) return;
	canvasEl.width = backingW;
	canvasEl.height = backingH;
	canvasEl.style.width = width + 'px';
	canvasEl.style.height = height + 'px';
	renderHistogram();
}

// ---------------- exports ----------------
function download(name, text, type = 'text/plain') {
	const blob = new Blob([text], { type });
	const url = URL.createObjectURL(blob);
	const link = document.createElement('a');
	link.href = url;
	link.download = name;
	document.body.appendChild(link);
	link.click();
	link.remove();
	setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function baseName() {
	return state.mode === 'codon' ? 'codon' : 'sdt';
}

function csvField(value, separator = ',') {
	let text = String(value == null ? '' : value);
	// Prevent spreadsheet formula injection before quoting.
	if (/^[\s]*[=+\-@]/.test(text)) text = `'${text}`;
	return text.includes('"') || text.includes(separator) || /[\n\r]/.test(text)
		? `"${text.replace(/"/g, '""')}"`
		: text;
}

function exportSdt() {
	const order = state.order;
	const lines = [];
	lines.push(`[[[>${state.seqs[order[0]].id}\r`);
	lines.push(`${state.seqs[order[0]].seq}\r`);
	for (let row = 1; row < order.length; row++) {
		const last = row === order.length - 1;
		lines.push(`>${state.seqs[order[row]].id}\r`);
		lines.push(`${state.seqs[order[row]].seq}${last ? ']]]' : ''}\r`);
	}
	for (let row = 1; row < order.length; row++) {
		for (let col = 0; col < row; col++) lines.push(`${state.matrix[order[row]][order[col]]}\r`);
	}
	download(`${baseName()}.sdt`, lines.join('\n'));
}

function exportMat() {
	const order = state.order;
	const lines = [];
	for (let row = 0; row < order.length; row++) {
		const cells = [csvField(state.seqs[order[row]].id)];
		for (let col = 0; col < order.length; col++) {
			if (row < col) cells.push('NaN');
			else if (row === col) cells.push('1.000');
			else cells.push(csvField(state.matrix[order[row]][order[col]]));
		}
		lines.push(cells.join(','));
	}
	download(`${baseName()}_mat.txt`, lines.join('\n') + '\n');
}

function exportCol() {
	const lines = ['First sequence, Second sequence, Indentity score '];
	for (let i = 0; i < state.seqs.length; i++) {
		for (let j = i + 1; j < state.seqs.length; j++) {
			lines.push([
				csvField(state.seqs[i].id),
				csvField(state.seqs[j].id),
				csvField(state.matrix[i][j]),
			].join(','));
		}
	}
	download(`${baseName()}_col.txt`, lines.join('\n') + '\n');
}

function exportClusters() {
	const lines = ['cluster\tsize\tmembers'];
	const sep = '\t';
	for (const cluster of state.clusters) {
		lines.push([
			csvField(cluster.index + 1, sep),
			csvField(cluster.members.length, sep),
			cluster.members.map((i) => csvField(state.seqs[i].id, sep)).join(';'),
		].join(sep));
	}
	download('clusters.tsv', lines.join('\n') + '\n', 'text/tab-separated-values');
}

function exportRepresentatives() {
	if (!state.clusters.length) return;
	const lines = [];
	for (const cluster of state.clusters) {
		const index = cluster.members[0];
		if (index === undefined || !state.seqs[index]) continue;
		lines.push(`>${state.seqs[index].id}_cluster${cluster.index + 1}`);
		const seq = state.seqs[index].seq || '';
		for (let i = 0; i < seq.length; i += 70) lines.push(seq.slice(i, i + 70));
	}
	download('sdt_representatives.fas', lines.join('\n') + '\n');
}

function exportCodonCsv() {
	if (!state.matrix) return;
	const codon = Boolean(state.codon && state.ntMatrix && state.aaMatrix);
	const records = codon ? state.codon.records : state.seqs;
	const ids = records.map((record) => record.id);
	const lines = [
		codon
			? 'The pairwise identities (nt/aa %) matrix of codon-aligned input'
			: 'The pairwise identities (%) matrix of aligned input',
		'Identity = A/(A+B). A:the counts of same site in alignment locus; B: the counts of different site in alignment locus.',
		'',
		['', ...ids].map(csvField).join(','),
	];
	for (let i = 0; i < records.length; i += 1) {
		const cells = [csvField(ids[i])];
		for (let j = 0; j < records.length; j += 1) {
			if (i === j) {
				cells.push('-');
			} else if (codon) {
				cells.push(CodonIdentity.formatPair(state.ntMatrix[i][j], state.aaMatrix[i][j]));
			} else {
				cells.push(CodonIdentity.formatPercent(state.matrix[i][j]));
			}
		}
		lines.push(cells.join(','));
	}
	download(codon ? 'codon_identity.csv' : 'identity.csv', lines.join(String.fromCharCode(10)) + String.fromCharCode(10), 'text/csv');
}

function exportCodonHeatmapCsv() {
	if (!state.codon || !state.ntMatrix || !state.aaMatrix) return;
	const records = state.codon.records;
	const ids = records.map((record) => record.id);
	const lines = [
		'The pairwise identities (%) matrix of codon-aligned input',
		'Identity = A/(A+B). A:the counts of same site in alignment locus; B: the counts of different site in alignment locus.',
		'Below the diagonal is nucleotide identity and above diagonal is amino acid identity',
		'',
		['', ...ids].map(csvField).join(','),
	];
	for (let i = 0; i < records.length; i += 1) {
		const cells = [csvField(ids[i])];
		for (let j = 0; j < records.length; j += 1) {
			if (i === j) cells.push('-');
			else if (i > j) cells.push(CodonIdentity.formatPercent(state.ntMatrix[i][j]));
			else cells.push(CodonIdentity.formatPercent(state.aaMatrix[i][j]));
		}
		lines.push(cells.join(','));
	}
	download('codon_identity_heatmap.csv', lines.join('\n') + '\n', 'text/csv');
}

function exportPng() {
	canvas.toBlob((blob) => {
		if (!blob) return;
		const url = URL.createObjectURL(blob);
		const link = document.createElement('a');
		link.href = url;
		link.download = state.mode === 'codon' ? 'codon_matrix.png' : 'sdt_matrix.png';
		document.body.appendChild(link);
		link.click();
		link.remove();
		setTimeout(() => URL.revokeObjectURL(url), 2000);
	}, 'image/png');
}

function xmlEscape(text) {
	return String(text).replace(/[&<>"']/g, (char) => ({
		'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;',
	}[char]));
}

function exportSvg() {
	if (!state.matrix || !matrixLayout) return;
	const zoom = display.zoom || 1;
	const { cell, margin, top, bottom = 0, n, order } = matrixLayout;
	const size = matrixLayout.size || canvas.width;
	const parts = [];
	parts.push(`<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">`);
	parts.push(`<rect width="${size}" height="${size}" fill="#ffffff"/>`);

	for (let row = 0; row < n; row++) {
		for (let col = 0; col < n; col++) {
			if (display.lowerTriangle && row < col) continue;
			const i = order[row];
			const j = order[col];
			const fill = colorFor(state.matrix[i][j]);
			parts.push(`<rect x="${(margin + col * cell).toFixed(2)}" y="${(top + row * cell).toFixed(2)}" width="${cell.toFixed(2)}" height="${cell.toFixed(2)}" fill="${fill}"/>`);
		}
	}

	if (display.showGrid && !display.lowerTriangle && cell >= 6) {
		parts.push('<g stroke="rgba(44,62,80,0.20)" stroke-width="0.7">');
		for (let k = 0; k <= n; k++) {
			const xpos = (margin + k * cell).toFixed(2);
			const ypos = (top + k * cell).toFixed(2);
			parts.push(`<line x1="${xpos}" y1="${top}" x2="${xpos}" y2="${(top + n * cell).toFixed(2)}"/>`);
			parts.push(`<line x1="${margin}" y1="${ypos}" x2="${(margin + n * cell).toFixed(2)}" y2="${ypos}"/>`);
		}
		parts.push('</g>');
	}

	if (cell >= 26) {
		parts.push('<g font-family="Consolas, monospace" text-anchor="middle" dominant-baseline="middle">');
		for (let row = 0; row < n; row++) {
			for (let col = 0; col < n; col++) {
				if (display.lowerTriangle && row < col) continue;
				const diagonal = order[row] === order[col];
				if (!display.showValues) continue;
				const lines = matrixCellLines(order[row], order[col], cell, zoom);
				if (!lines.length) continue;
				const widest = Math.max(...lines.map((line) => line.length));
				const valueFont = Math.max(7 * zoom, Math.min(display.fontSize * zoom, Math.floor(cell * 0.32), Math.floor(cell / (widest * 0.62))));
				const lineHeight = valueFont * 1.08;
				const x = margin + col * cell + cell / 2;
				const centerY = top + row * cell + cell / 2;
				const ink = inkFor(colorFor(state.matrix[order[row]][order[col]]));
				for (let k = 0; k < lines.length; k += 1) {
					const y = centerY + (k - (lines.length - 1) / 2) * lineHeight;
					parts.push(`<text x="${x.toFixed(2)}" y="${y.toFixed(2)}" font-size="${valueFont}" fill="${ink.ink}" stroke="${ink.halo}" stroke-width="2" paint-order="stroke">${xmlEscape(lines[k])}</text>`);
				}
			}
		}
		parts.push('</g>');
	}

	if (n <= 60 && cell >= 8) {
		const labelFont = Math.max(8 * zoom, Math.min(display.fontSize * zoom, Math.floor(cell * 0.62)));
		parts.push(`<g font-family="Consolas, monospace" font-size="${labelFont}" font-style="${display.italicLabels ? 'italic' : 'normal'}" fill="#3d4d5c" text-anchor="end" dominant-baseline="middle">`);
		for (let row = 0; row < n; row++) {
			parts.push(`<text x="${(margin - 10 * zoom).toFixed(2)}" y="${(top + row * cell + cell / 2).toFixed(2)}">${xmlEscape(truncatedId(state.seqs[order[row]].id))}</text>`);
		}
		parts.push('</g>');
		if (cell >= 8) {
			const colFont = Math.max(8 * zoom, Math.min(display.fontSize * zoom, cell * 0.78));
			parts.push(`<g font-family="Consolas, monospace" font-size="${colFont}" font-style="${display.italicLabels ? 'italic' : 'normal'}" fill="#3d4d5c" text-anchor="end" dominant-baseline="middle">`);
			for (let col = 0; col < n; col++) {
				const x = margin + col * cell + cell / 2;
				const y = top + n * cell + 8 * zoom;
				parts.push(`<text x="${x.toFixed(2)}" y="${y.toFixed(2)}" transform="rotate(-90 ${x.toFixed(2)} ${y.toFixed(2)})">${xmlEscape(truncatedId(state.seqs[order[col]].id))}</text>`);
			}
			parts.push('</g>');
		}
	}


	parts.push('</svg>');
	download(state.mode === 'codon' ? 'codon_matrix.svg' : 'sdt_matrix.svg', parts.join('\n'), 'image/svg+xml');
}

function exportHistogramPng() {
	if (!computeHistogramData()) return;
	const canvasEl = $('histogram');
	canvasEl.toBlob((blob) => {
		if (!blob) return;
		const url = URL.createObjectURL(blob);
		const link = document.createElement('a');
		link.href = url;
		link.download = `${baseName()}_distribution.png`;
		document.body.appendChild(link);
		link.click();
		link.remove();
		setTimeout(() => URL.revokeObjectURL(url), 2000);
	}, 'image/png');
}

function exportHistogramSvg() {
	const data = computeHistogramData();
	if (!data) return;
	const canvasEl = $('histogram');
	const dpr = Math.min(2, window.devicePixelRatio || 1);
	const width = Math.round(canvasEl.width / dpr) || 640;
	const height = Math.round(canvasEl.height / dpr) || 280;
	const { xMin, xMax, binWidth, smoothed, step, yMax } = data;
	const { left, right, top, bottom } = HIST_LAYOUT;
	const plotWidth = width - left - right;
	const plotHeight = height - top - bottom;
	const xFor = (value) => left + ((value - xMin) / (xMax - xMin)) * plotWidth;
	const yFor = (value) => top + plotHeight - (value / yMax) * plotHeight;
	const yTicks = Math.round(yMax / step);
	const yDigits = yMax <= 0.3 ? 3 : 2;
	const parts = [];
	parts.push(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`);
	parts.push(`<rect width="${width}" height="${height}" fill="#ffffff"/>`);
	parts.push('<g stroke="#d9d2c6" stroke-width="1" stroke-dasharray="4 3">');
	for (let k = 0; k <= yTicks; k++) {
		const y = yFor((yMax / yTicks) * k);
		parts.push(`<line x1="${left}" y1="${y.toFixed(2)}" x2="${(left + plotWidth).toFixed(2)}" y2="${y.toFixed(2)}"/>`);
	}
	parts.push('</g>');
	parts.push(`<path d="M ${left} ${top} L ${left} ${top + plotHeight} L ${left + plotWidth} ${top + plotHeight}" fill="none" stroke="#2c3e50" stroke-width="1"/>`);
	parts.push('<g font-family="-apple-system, Segoe UI, PingFang SC, sans-serif" font-size="11" fill="#5d6b7a">');
	for (let k = 0; k <= yTicks; k++) {
		const value = (yMax / yTicks) * k;
		parts.push(`<text x="${left - 8}" y="${yFor(value).toFixed(2)}" text-anchor="end" dominant-baseline="middle">${value.toFixed(yDigits)}</text>`);
	}
	for (let tick = xMin; tick <= xMax + 0.001; tick += 10) {
		parts.push(`<text x="${xFor(tick).toFixed(2)}" y="${(top + plotHeight + 14).toFixed(2)}" text-anchor="middle">${Math.round(tick)}</text>`);
	}
	parts.push(`<text x="${(left + plotWidth / 2).toFixed(2)}" y="${(top + plotHeight + 34).toFixed(2)}" font-size="12" text-anchor="middle">Identity (%)</text>`);
	parts.push(`<text x="14" y="${(top + plotHeight / 2).toFixed(2)}" font-size="12" text-anchor="middle" transform="rotate(-90 14 ${(top + plotHeight / 2).toFixed(2)})">Proportion</text>`);
	parts.push('</g>');
	const points = [];
	for (let k = 0; k < smoothed.length; k++) {
		const value = xMin + (k + 0.5) * binWidth;
		points.push(`${xFor(value).toFixed(2)},${yFor(smoothed[k]).toFixed(2)}`);
	}
	parts.push(`<polyline fill="none" stroke="#c00000" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" points="${points.join(' ')}"/>`);
	parts.push('</svg>');
	download(`${baseName()}_distribution.svg`, parts.join('\n'), 'image/svg+xml');
}

function exportHistogramCsv() {
	const data = computeHistogramData();
	if (!data) return;
	const lines = ['bin_start_pct,bin_end_pct,count,proportion,smoothed_proportion'];
	for (let k = 0; k < data.smoothed.length; k++) {
		const start = data.xMin + k * data.binWidth;
		const end = start + data.binWidth;
		lines.push([
			start.toFixed(1),
			end.toFixed(1),
			data.counts[k],
			data.proportions[k].toFixed(6),
			data.smoothed[k].toFixed(6),
		].join(','));
	}
	download(`${baseName()}_distribution.csv`, lines.join('\n') + '\n', 'text/csv');
}

// ---------------- run flow ----------------
function setStatus(text, isError = false) {
	const el = $('status');
	el.textContent = text;
	el.classList.toggle('error', isError);
}

function setDownloads(enabled) {
	for (const id of ['dlSdt', 'dlMat', 'dlCol', 'dlTsv', 'dlRepresentatives', 'dlPng', 'dlSvg', 'dlMatrixPngTop', 'dlMatrixSvgTop']) {
		const el = $(id);
		if (el) el.disabled = !enabled;
	}
	for (const id of ['dlHistPng', 'dlHistSvg', 'dlHistCsv']) {
		const el = $(id);
		if (el) el.disabled = !enabled || !state.matrix;
	}
	const codon = state.mode === 'codon';
	const identity = $('dlCodonCsv');
	if (identity) {
		identity.hidden = false;
		identity.disabled = !enabled || !state.matrix;
	}
	const heatmap = $('dlHeatmapCsv');
	if (heatmap) {
		heatmap.hidden = !codon;
		heatmap.disabled = !(enabled && codon && state.ntMatrix && state.aaMatrix);
	}
}

function updateStats() {
	updateLabelPreview();
}

function applyThreshold() {
	if (!state.matrix) return;
	state.threshold = Number($('threshold').value);
	state.clusters = clusterAt(state.matrix, state.threshold);
	renderClusters();
	updateStats();
}

async function runCodon(text) {
	if (state.running) return;
	let seqs;
	try {
		seqs = parseFasta(text, { keepGaps: true, fullHeader: true });
	} catch (error) {
		setStatus(error.message, true);
		return;
	}
	if (seqs.length < 2) { setStatus('Need at least two sequences.', true); return; }
	if (seqs.length > 300) { setStatus('Too many sequences for browser mode (max 300).', true); return; }
	if (seqs.some((record) => record.seq.length === 0)) { setStatus('Empty sequence found.', true); return; }
	const report = CodonIdentity.inspect(seqs);
	if (!report.ok) {
		setStatus(`Codon input: ${report.errors[0]}`, true);
		return;
	}

	const table = $('codonTable').value || CodonIdentity.DEFAULT_TABLE;
	const condenseGap = $('condenseGap').checked;
	const metric = $('metricSelect').value === 'aa' ? 'aa' : 'nt';
	state.mode = 'codon';
	state.metric = metric;
	state.running = true;
	state.seqs = seqs;
	state.matrix = null;
	state.ntMatrix = null;
	state.aaMatrix = null;
	state.codon = null;
	state.clusters = [];
	state.order = [];
	state.selected = null;
	state.selectedCluster = null;
	state.alignmentMode = 'pair';
	state.msaRecords = null;
	alignState.cache.clear();
	alignState.pending.clear();
	$('run').disabled = true;
	setDownloads(false);
	$('progressBar').style.width = '0%';
	$('codonHint').textContent = `Computing ${report.maxLength / 3} codons per sequence…`;
	updateSelectionInfo();
	renderMatrix();
	renderClusters();
	renderHistogram();
	renderAlignment();
	setStatus(`Computing nt+aa identities for ${((seqs.length * (seqs.length - 1)) / 2).toLocaleString()} pairs…`);

	const worker = new Worker('codon.worker.js');
	const started = performance.now();
	try {
		const result = await new Promise((resolve, reject) => {
			worker.onerror = (event) => reject(new Error(event.message || 'Codon worker error'));
			worker.onmessage = (event) => {
				const message = event.data || {};
				if (message.type === 'progress') {
					$('progressBar').style.width = `${(message.done / message.total) * 100}%`;
					setStatus(`Computing ${message.done.toLocaleString()} / ${message.total.toLocaleString()} pairs…`);
					return;
				}
				if (message.type === 'done') { resolve(message.result); return; }
				if (message.type === 'error') {
					const error = new Error(message.message || 'Codon worker failed');
					error.details = message.details;
					reject(error);
				}
			};
			worker.postMessage({
				type: 'run',
				records: seqs,
				options: { table, condenseGap },
			});
		});

		state.codon = {
			records: result.records,
			table,
			condenseGap,
			maxLength: result.maxLength,
			codonCount: result.codonCount,
			warnings: result.warnings || [],
		};
		state.seqs = result.records.map((record) => ({ id: record.id, seq: record.seq }));
		state.ntMatrix = result.ntMatrix;
		state.aaMatrix = result.aaMatrix;
		state.matrix = state.metric === 'aa' ? state.aaMatrix : state.ntMatrix;
		state.order = $('orderMode').value === 'nj'
			? neighborJoiningOrder(state.matrix)
			: state.seqs.map((_, i) => i);
		state.threshold = Number($('threshold').value);
		state.clusters = clusterAt(state.matrix, state.threshold);
		selectDefaultPair();
		$('codonHint').textContent = `${result.codonCount} codons · ${table.replace(/^\d+\./, '')}${condenseGap ? ' · condense gap' : ''}`;
		updateStats();
		renderMatrix();
		renderClusters();
		renderHistogram();
		updateSelectionInfo();
		renderAlignment();
		setDownloads(true);
		$('progressBar').style.width = '100%';
		const seconds = ((performance.now() - started) / 1000).toFixed(1);
		const warning = result.warnings && result.warnings.length ? ` · ${result.warnings.length} warning(s)` : '';
		setStatus(`Done · ${seqs.length} seqs · ${result.codonCount} codons · ${seconds}s${warning}`);
	} catch (error) {
		const details = error && error.details && error.details.length > 1
			? ` (${error.details.length} issues; first: ${error.details[0]})`
			: '';
		setStatus(`Error: ${error.message}${details}`, true);
		$('codonHint').textContent = 'Codon input error.';
	} finally {
		worker.terminate();
		state.running = false;
		$('run').disabled = false;
	}
}

async function runPrealigned(text) {
	if (state.running) return;
	let raw;
	try {
		raw = parseFasta(text, { keepGaps: true });
	} catch (error) {
		setStatus(error.message, true);
		return;
	}
	if (raw.length < 2) { setStatus('Need at least two sequences.', true); return; }
	if (raw.length > 300) { setStatus('Too many sequences for browser mode (max 300).', true); return; }
	const seqs = raw.map((record) => ({
		id: record.id,
		seq: CodonIdentity.normalizeSequence(record.seq),
	}));
	if (seqs.some((record) => !record.seq)) { setStatus('Empty sequence found.', true); return; }
	const maxLength = Math.max(...seqs.map((record) => record.seq.length));
	const warnings = [];
	if (seqs.some((record) => record.seq.length !== maxLength)) {
		warnings.push('Shorter sequences were padded with "-".');
		for (const record of seqs) {
			if (record.seq.length < maxLength) record.seq += '-'.repeat(maxLength - record.seq.length);
		}
	}
	state.running = true;
	state.mode = 'prealigned';
	state.metric = 'nt';
	state.seqs = seqs;
	state.matrix = null;
	state.ntMatrix = null;
	state.aaMatrix = null;
	state.codon = null;
	state.clusters = [];
	state.order = [];
	state.selected = null;
	state.selectedCluster = null;
	state.alignmentMode = 'pair';
	state.msaRecords = null;
	$('run').disabled = true;
	setDownloads(false);
	$('progressBar').style.width = '0%';
	setStatus(`Computing pre-aligned nt identity for ${(seqs.length * (seqs.length - 1)) / 2} pairs…`);
	const started = performance.now();
	try {
		const matrix = Array.from({ length: seqs.length }, () => new Array(seqs.length).fill(1));
		for (let i = 0; i < seqs.length; i += 1) {
			for (let j = i + 1; j < seqs.length; j += 1) {
				const value = CodonIdentity.identityStats(seqs[i].seq, seqs[j].seq, false).identity;
				matrix[i][j] = matrix[j][i] = value;
			}
		}
		state.matrix = matrix;
		state.threshold = Number($('threshold').value);
		state.order = $('orderMode').value === 'nj'
			? neighborJoiningOrder(matrix)
			: seqs.map((_, i) => i);
		state.clusters = clusterAt(matrix, state.threshold);
		selectDefaultPair();
		updateStats();
		renderMatrix();
		renderClusters();
		renderHistogram();
		updateSelectionInfo();
		renderAlignment();
		setDownloads(true);
		$('progressBar').style.width = '100%';
		const seconds = ((performance.now() - started) / 1000).toFixed(1);
		setStatus(`Done · ${seqs.length} seqs · ${maxLength} columns · pre-aligned nt · ${seconds}s`
			+ (warnings.length ? ` · ${warnings.length} warning(s)` : ''));
	} catch (error) {
		setStatus(`Error: ${error.message}`, true);
	} finally {
		state.running = false;
		$('run').disabled = false;
	}
}

async function run() {
	if (state.running) return;
	const text = $('input').value.trim();
	if (!text) { setStatus('Paste FASTA first.', true); return; }
	if ($('modeSelect').value === 'codon') {
		await runCodon(text);
		return;
	}
	if ($('modeSelect').value === 'prealigned') {
		await runPrealigned(text);
		return;
	}
	let seqs;
	try {
		seqs = parseFasta(text);
	} catch (error) {
		setStatus(error.message, true);
		return;
	}
	if (seqs.length < 2) { setStatus('Need at least two sequences.', true); return; }
	if (seqs.length > 300) { setStatus('Too many sequences for browser mode (max 300).', true); return; }
	if (seqs.some((record) => record.seq.length === 0)) { setStatus('Empty sequence found.', true); return; }

	state.running = true;
	state.mode = 'sdt';
	state.metric = 'nt';
	state.ntMatrix = null;
	state.aaMatrix = null;
	state.codon = null;
	state.seqs = seqs;
	state.matrix = null;
	state.clusters = [];
	state.order = [];
	state.selected = null;
	state.selectedCluster = null;
	state.alignmentMode = 'pair';
	state.msaRecords = null;
	updateSelectionInfo();
	renderAlignment();
	alignState.cache.clear();
	alignState.pending.clear();
	$('run').disabled = true;
	setDownloads(false);
	$('progressBar').style.width = '0%';
	updateStats();
	renderMatrix();
	renderClusters();
	renderHistogram();

	const pairs = [];
	for (let i = 0; i < seqs.length; i++) for (let j = i + 1; j < seqs.length; j++) pairs.push([i, j]);
	setStatus(`Aligning ${pairs.length} pairs with MUSCLE wasm…`);

	const started = performance.now();
	try {
		const results = await runWithWorkers(seqs, pairs, (done, total) => {
			$('progressBar').style.width = `${(done / total) * 100}%`;
			setStatus(`Aligning ${done.toLocaleString()} / ${total.toLocaleString()} pairs…`);
		});
		const matrix = buildMatrix(seqs.length, results);
		state.matrix = matrix;
		state.order = $('orderMode').value === 'nj' ? neighborJoiningOrder(matrix) : seqs.map((_, i) => i);
		state.threshold = Number($('threshold').value);
		state.clusters = clusterAt(matrix, state.threshold);
		selectDefaultPair();
		renderMatrix();
		renderClusters();
		renderHistogram();
		renderAlignment();
		setDownloads(true);
		$('progressBar').style.width = '100%';
		const seconds = ((performance.now() - started) / 1000).toFixed(1);
		setStatus(`Done · ${seqs.length} seqs · ${pairs.length} pairs · ${seconds}s`);
	} catch (error) {
		setStatus(`Error: ${error.message}`, true);
	} finally {
		state.running = false;
		$('run').disabled = false;
	}
}

// ---------------- display options ----------------
function updateLegend() {
	const gradient = $('legendGradient');
	const name = $('legendName');
	const [rangeLo, rangeHi] = colorRange();
	const legendMin = $('legendMin');
	const legendMax = $('legendMax');
	if (legendMin) legendMin.textContent = `${(rangeLo * 100).toFixed(1).replace(/\.0$/, '')}%`;
	if (legendMax) legendMax.textContent = `${(rangeHi * 100).toFixed(1).replace(/\.0$/, '')}%`;
	gradient.style.width = `${display.legendWidth || 120}px`;
	if (name) {
		name.textContent = state.mode === 'codon'
			? (state.metric === 'aa' ? 'aa identity' : 'nt identity')
			: 'identity';
	}
	const thresholdPos = Math.max(0, Math.min(100, ((state.threshold / 100 - rangeLo) / (rangeHi - rangeLo || 1)) * 100));
	if (display.scheme === 'threshold') {
		const low = display.reverse ? '#4f9d78' : '#cf8a74';
		const high = display.reverse ? '#cf8a74' : '#4f9d78';
		gradient.style.background = `linear-gradient(90deg, ${low} 0%, ${low} ${thresholdPos}%, ${high} ${thresholdPos}%, ${high} 100%)`;
	} else if (display.scheme === 'sdt') {
		const stops = ['hsl(8 70% 62%)', 'hsl(42 82% 60%)', 'hsl(140 45% 46%)'];
		gradient.style.background = `linear-gradient(90deg, ${(display.reverse ? [...stops].reverse() : stops).join(', ')})`;
	} else {
		const stops = paletteStops(display.scheme) || COLOR_PALETTES.viridis;
		const ordered = display.reverse ? [...stops].reverse() : stops;
		gradient.style.background = `linear-gradient(90deg, ${ordered.map(([r, g, b]) => `rgb(${r} ${g} ${b})`).join(', ')})`;
	}
	positionLegend();
}

function positionLegend() {
	const box = $('legendBox');
	const stage = $('matrixStage');
	if (!box || !stage) return;
	if (!state.matrix || !state.seqs.length) {
		box.hidden = true;
		return;
	}
	if (display.legendPreset === 'hidden') {
		box.hidden = true;
		return;
	}
	box.hidden = false;
	const legendWidth = box.offsetWidth || 160;
	const legendHeight = box.offsetHeight || 30;
	const stageWidth = stage.clientWidth || 0;
	const stageHeight = stage.clientHeight || 0;
	const pad = 10;
	let x;
	let y;
	if (display.legendPreset === 'custom' && display.legendX !== null && display.legendY !== null) {
		x = display.legendX;
		y = display.legendY;
	} else {
		switch (display.legendPreset) {
			case 'top-left': x = pad; y = pad; break;
			case 'bottom-left': x = pad; y = stageHeight - legendHeight - pad; break;
			case 'bottom-right': x = stageWidth - legendWidth - pad; y = stageHeight - legendHeight - pad; break;
			default: x = stageWidth - legendWidth - pad; y = pad;
		}
	}
	x = Math.max(2, Math.min(stageWidth - legendWidth - 2, x));
	y = Math.max(2, Math.min(stageHeight - legendHeight - 2, y));
	box.style.left = `${x}px`;
	box.style.top = `${y}px`;
	if (display.legendPreset !== 'custom') {
		display.legendX = x;
		display.legendY = y;
	}
}

let legendDrag = null;
function moveLegend(event) {
	if (!legendDrag) return;
	const box = $('legendBox');
	const stage = $('matrixStage');
	const stageRect = stage.getBoundingClientRect();
	const legendWidth = box.offsetWidth || 160;
	const legendHeight = box.offsetHeight || 30;
	let x = event.clientX - stageRect.left - legendDrag.dx;
	let y = event.clientY - stageRect.top - legendDrag.dy;
	const maxX = Math.max(2, stage.clientWidth - legendWidth - 2);
	const maxY = Math.max(2, stage.clientHeight - legendHeight - 2);
	x = Math.max(2, Math.min(maxX, x));
	y = Math.max(2, Math.min(maxY, y));
	box.style.left = `${x}px`;
	box.style.top = `${y}px`;
	display.legendPreset = 'custom';
	display.legendX = x;
	display.legendY = y;
	$('legendPos').value = 'custom';
	saveDisplay();
	event.preventDefault();
}
$('legendBox').addEventListener('pointerdown', (event) => {
	if (event.button !== 0) return;
	const box = $('legendBox');
	const rect = box.getBoundingClientRect();
	legendDrag = { dx: event.clientX - rect.left, dy: event.clientY - rect.top };
	try { box.setPointerCapture(event.pointerId); } catch (_) {}
	event.preventDefault();
});
window.addEventListener('pointermove', moveLegend);
window.addEventListener('pointerup', () => { legendDrag = null; });
window.addEventListener('pointercancel', () => { legendDrag = null; });

function updateLabelPreview() {
	const el = $('labelPreview');
	if (!el) return;
	let sample = 'a_AB014346';
	if (state.seqs && state.seqs.length) {
		sample = state.seqs.reduce((longest, seq) => (seq.id.length > longest.length ? seq.id : longest), state.seqs[0].id);
	}
	el.textContent = truncatedId(sample);
	el.title = sample;
}

function syncControlsFromDisplay() {
	$('colorScheme').value = display.scheme;
	$('reverseColors').checked = display.reverse;
	$('customLow').value = display.customLow;
	$('customMid').value = display.customMid;
	$('customHigh').value = display.customHigh;
	$('showValues').checked = display.showValues;
	$('showGrid').checked = display.showGrid;
	$('lowerTriangle').checked = display.lowerTriangle;
	$('fontSize').value = String(display.fontSize);
	$('italicLabels').checked = Boolean(display.italicLabels);
	$('fontSizeOut').textContent = `${display.fontSize} px`;
	$('labelLen').value = String(display.labelLen);
	$('labelLenOut').textContent = `${display.labelLen} ch`;
	$('zoom').value = String(Math.round((display.zoom || 1) * 100));
	$('zoomOut').textContent = `${Math.round((display.zoom || 1) * 100)}%`;
	$('legendPos').value = display.legendPreset;
	$('scaleMode').value = display.scaleMode;
	$('colorMin').value = String(display.colorMin);
	$('colorMax').value = String(display.colorMax);
	$('legendWidth').value = String(display.legendWidth || 120);
	$('legendWidthOut').textContent = `${display.legendWidth || 120} px`;
	const dataScale = display.scaleMode === 'data';
	$('colorMin').disabled = dataScale;
	$('colorMax').disabled = dataScale;
	updateLabelPreview();
}

function applyDisplayFromControls(scope = 'all') {
	display.scheme = $('colorScheme').value;
	display.reverse = $('reverseColors').checked;
	display.customLow = $('customLow').value;
	display.customMid = $('customMid').value;
	display.customHigh = $('customHigh').value;
	display.showValues = $('showValues').checked;
	display.showGrid = $('showGrid').checked;
	display.lowerTriangle = $('lowerTriangle').checked;
	display.fontSize = Number($('fontSize').value);
	display.italicLabels = $('italicLabels').checked;
	display.labelLen = Number($('labelLen').value);
	display.zoom = Number($('zoom').value) / 100;
	display.legendPreset = $('legendPos').value;
	display.scaleMode = $('scaleMode').value;
	display.colorMin = Number($('colorMin').value);
	display.colorMax = Number($('colorMax').value);
	display.legendWidth = Number($('legendWidth').value);
	if (display.legendPreset !== 'custom') {
		display.legendX = null;
		display.legendY = null;
	}
	$('fontSizeOut').textContent = `${display.fontSize} px`;
	$('labelLenOut').textContent = `${display.labelLen} ch`;
	$('zoomOut').textContent = `${Math.round(display.zoom * 100)}%`;
	$('legendWidthOut').textContent = `${display.legendWidth || 120} px`;
	const dataScale = display.scaleMode === 'data';
	$('colorMin').disabled = dataScale;
	$('colorMax').disabled = dataScale;
	saveDisplay();
	updateLabelPreview();
	if (scope === 'legend') {
		updateLegend();
		return;
	}
	if (scope === 'tree') {
		return;
	}
	updateLegend();
	renderMatrix();
}

const PRESETS = {
	default: { scheme: 'plantdb', showValues: false, showGrid: true, lowerTriangle: false, fontSize: 11, labelLen: 16 },
	publication: { scheme: 'viridis', showValues: false, showGrid: false, lowerTriangle: true, fontSize: 12, labelLen: 24 },
	minimal: { scheme: 'gray', showValues: false, showGrid: false, lowerTriangle: true, fontSize: 10, labelLen: 12 },
};

// ---------------- mode / metric wiring ----------------
function populateCodonTables() {
	const select = $('codonTable');
	if (!select || !CodonIdentity) return;
	for (const label of CodonIdentity.TABLE_LABELS) {
		const option = document.createElement('option');
		option.value = label;
		option.textContent = label;
		select.appendChild(option);
	}
	select.value = CodonIdentity.DEFAULT_TABLE;
}

function applyModeUi(mode) {
	const codon = mode === 'codon';
	const prealigned = mode === 'prealigned';
	$('codonOptions').hidden = !codon;
	$('buildMsa').hidden = mode !== 'sdt';
	$('run').textContent = codon ? 'Run nt+aa' : (prealigned ? 'Run identity' : 'Run SDT');
	$('metricSelect').disabled = !codon;
	$('codonTable').disabled = !codon;
	$('condenseGap').disabled = !codon;
	$('input').placeholder = codon
		? '>seq1 ATG AAA --- CCC GGG TTT (codon-aligned; gaps allowed) >seq2 ATG AAG --- CCC GGT TTT'
		: (prealigned
			? '>seq1 ATGAAAACCCCCGGGTTTAAA >seq2 ATGAAGACCCCCGGTTTTAAA (equal-length aligned FASTA)'
			: '>seq1 ACGT... >seq2 ACGT...');
	if (!codon) {
		$('codonHint').textContent = prealigned
			? 'Pre-aligned nt identity: equal-length FASTA, gaps allowed, no MUSCLE/MAFFT.'
			: 'Switch to Codon mode for pre-aligned nt+aa identity.';
	} else if (!state.codon) {
		$('codonHint').textContent = 'Input must be codon-aligned; length % 3 == 0.';
	}
	$('legendName').textContent = codon ? (state.metric === 'aa' ? 'aa identity' : 'nt identity') : 'identity';
}

function resetResults() {
	state.seqs = [];
	state.matrix = null;
	state.ntMatrix = null;
	state.aaMatrix = null;
	state.codon = null;
	state.clusters = [];
	state.order = [];
	state.selected = null;
	state.selectedCluster = null;
	state.alignmentMode = 'pair';
	state.msaRecords = null;
	alignState.cache.clear();
	alignState.pending.clear();
	renderMatrix();
	renderClusters();
	renderHistogram();
	updateStats();
	updateSelectionInfo();
	renderAlignment();
	setDownloads(false);
}

function setMetric(metric) {
	const next = metric === 'aa' ? 'aa' : 'nt';
	state.metric = next;
	if (!state.ntMatrix || !state.aaMatrix) {
		updateLegend();
		return;
	}
	state.matrix = next === 'aa' ? state.aaMatrix : state.ntMatrix;
	state.order = $('orderMode').value === 'nj'
		? neighborJoiningOrder(state.matrix)
		: state.seqs.map((_, i) => i);
	state.threshold = Number($('threshold').value);
	state.clusters = clusterAt(state.matrix, state.threshold);
	$('legendName').textContent = next === 'aa' ? 'aa identity' : 'nt identity';
	renderMatrix();
	renderClusters();
	renderHistogram();
	updateSelectionInfo();
	renderAlignment();
	updateLegend();
}

$('modeSelect').addEventListener('change', () => {
	if (state.running) {
		$('modeSelect').value = state.mode;
		return;
	}
	state.mode = $('modeSelect').value === 'codon'
		? 'codon'
		: ($('modeSelect').value === 'prealigned' ? 'prealigned' : 'sdt');
	state.metric = 'nt';
	$('metricSelect').value = 'nt';
	resetResults();
	applyModeUi(state.mode);
	setStatus(state.mode === 'codon'
		? 'Codon mode: paste codon-aligned coding sequences, then Run.'
		: (state.mode === 'prealigned'
			? 'Pre-aligned mode: paste equal-length aligned FASTA, then Run.'
			: 'SDT mode: paste unaligned sequences, then Run.'));
});
$('metricSelect').addEventListener('change', () => setMetric($('metricSelect').value));
$('condenseGap').addEventListener('change', () => {
	if (state.mode === 'codon' && state.ntMatrix && !state.running) run();
});
$('codonTable').addEventListener('change', () => {
	if (state.mode === 'codon' && state.ntMatrix && !state.running) run();
});

$('run').addEventListener('click', run);
$('threshold').addEventListener('input', () => {
	$('thresholdOut').textContent = `${$('threshold').value}%`;
	state.selectedCluster = null;
	applyThreshold();
	renderMatrix();
	renderHistogram();
	updateLegend();
	updateSelectionInfo();
});
$('orderMode').addEventListener('change', () => {
	if (state.matrix) {
		state.order = $('orderMode').value === 'nj'
			? neighborJoiningOrder(state.matrix)
			: state.seqs.map((_, i) => i);
		renderMatrix();
	}
});
$('uploadFasta').addEventListener('click', () => $('fastaFile').click());
$('fastaFile').addEventListener('change', async (event) => {
	const file = event.target.files && event.target.files[0];
	if (!file) return;
	try {
		if (file.size > 20 * 1024 * 1024) throw new Error('File is larger than 20 MB.');
		$('input').value = await file.text();
		setStatus(`Loaded ${file.name} · ${file.size.toLocaleString()} bytes.`);
	} catch (error) {
		setStatus(`Could not load file: ${error.message}`, true);
	}
	event.target.value = '';
});
$('loadExample').addEventListener('click', async () => {
	try {
		const codon = state.mode === 'codon';
		const response = await fetch(codon ? 'example_codon.fas' : 'example.fas');
		$('input').value = await response.text();
		setStatus(codon
			? 'Codon example loaded: 6 codon-aligned sequences (with one 3-nt deletion).'
			: 'Example loaded (10 begomovirus sequences).');
	} catch (error) {
		setStatus(`Could not load example: ${error.message}`, true);
	}
});
$('clearInput').addEventListener('click', () => {
	$('input').value = '';
	resetResults();
	setStatus('Cleared.');
});

$('dlSdt').addEventListener('click', exportSdt);

$('downloadAlignedFasta').addEventListener('click', () => {
	if (alignedFastaText) download(alignedFastaName, alignedFastaText, 'text/plain');
});
$('dlMat').addEventListener('click', exportMat);
$('dlCol').addEventListener('click', exportCol);
$('dlTsv').addEventListener('click', exportClusters);
$('dlRepresentatives').addEventListener('click', exportRepresentatives);
$('dlPng').addEventListener('click', exportPng);
$('dlSvg').addEventListener('click', exportSvg);
$('dlMatrixPngTop').addEventListener('click', exportPng);
$('dlMatrixSvgTop').addEventListener('click', exportSvg);
$('dlHistPng').addEventListener('click', exportHistogramPng);
$('dlHistSvg').addEventListener('click', exportHistogramSvg);
$('dlHistCsv').addEventListener('click', exportHistogramCsv);
$('dlCodonCsv').addEventListener('click', exportCodonCsv);
$('dlHeatmapCsv').addEventListener('click', exportCodonHeatmapCsv);

$('colorScheme').addEventListener('change', () => applyDisplayFromControls('matrix'));
$('reverseColors').addEventListener('change', () => applyDisplayFromControls('matrix'));
$('customLow').addEventListener('input', () => applyDisplayFromControls('matrix'));
$('customMid').addEventListener('input', () => applyDisplayFromControls('matrix'));
$('customHigh').addEventListener('input', () => applyDisplayFromControls('matrix'));
$('showValues').addEventListener('change', () => applyDisplayFromControls('matrix'));
$('showGrid').addEventListener('change', () => applyDisplayFromControls('matrix'));
$('lowerTriangle').addEventListener('change', () => applyDisplayFromControls('matrix'));
$('fontSize').addEventListener('input', () => applyDisplayFromControls('matrix'));
$('italicLabels').addEventListener('change', () => applyDisplayFromControls('all'));
$('labelLen').addEventListener('input', () => applyDisplayFromControls('matrix'));
$('alignHighlight').addEventListener('change', () => renderAlignment());
$('buildMsa').addEventListener('click', async () => {
	if (state.mode !== 'sdt') { setStatus('Input is already aligned; MSA is not needed.', true); return; }
	if (!state.seqs.length || !state.matrix) { setStatus('Run SDT first.', true); return; }
	if (state.seqs.length > 150) { setStatus('MSA view supports at most 150 sequences.', true); return; }
	if (state.msaRecords) { state.alignmentMode = 'msa'; renderAlignment(); return; }
	state.alignmentMode = 'msa';
	state.msaRecords = null;
	$('buildMsa').disabled = true;
	$('alignmentHint').textContent = 'Building multiple alignment…';
	$('alignmentView').innerHTML = '<p class="hint">Running MUSCLE MSA…</p>';
	try {
		const { records } = await requestMsa(state.seqs);
		state.msaRecords = records;
		renderMsaHtml(records);
	} catch (error) {
		$('alignmentHint').textContent = 'MSA failed';
		$('alignmentView').innerHTML = `<p class="hint">${escapeHtml(error.message)}</p>`;
	} finally {
		$('buildMsa').disabled = false;
	}
});
$('alignWrap').addEventListener('click', () => { alignWrap = !alignWrap; renderAlignment(); });
$('zoom').addEventListener('input', () => { centerMatrixOnNextRender = true; applyDisplayFromControls('matrix'); });
$('legendPos').addEventListener('change', () => applyDisplayFromControls('legend'));
$('scaleMode').addEventListener('change', () => applyDisplayFromControls('matrix'));
$('colorMin').addEventListener('input', () => applyDisplayFromControls('matrix'));
$('colorMax').addEventListener('input', () => applyDisplayFromControls('matrix'));
$('legendWidth').addEventListener('input', () => applyDisplayFromControls('legend'));
$('fitMatrix').addEventListener('click', () => {
	const wrap = $('matrixWrap');
	const available = Math.max(360, wrap.clientWidth - 30);
	const zoom = Math.max(0.6, Math.min(2, available / 720));
	$('zoom').value = String(Math.round(zoom * 100));
	centerMatrixOnNextRender = true;
	applyDisplayFromControls();
});
function setZoom(nextPct, anchor = null) {
	const current = Number($('zoom').value);
	const clamped = Math.max(60, Math.min(200, nextPct));
	if (clamped === current) return;
	$('zoom').value = String(clamped);
	display.zoom = clamped / 100;
	$('zoomOut').textContent = `${clamped}%`;
	saveDisplay();
	updateLegend();
	if (!anchor) centerMatrixOnNextRender = true;
	renderMatrix();
	if (anchor) {
		const wrap = $('matrixWrap');
		const rect = canvas.getBoundingClientRect();
		wrap.scrollLeft += (rect.left + anchor.nx * rect.width) - anchor.clientX;
		wrap.scrollTop += (rect.top + anchor.ny * rect.height) - anchor.clientY;
	}
}

let wheelFrame = null;
let wheelPending = null;
$('matrixWrap').addEventListener('wheel', (event) => {
	if (!state.matrix) return;
	event.preventDefault();
	const current = Number($('zoom').value);
	const next = Math.max(60, Math.min(200, current + (event.deltaY < 0 ? 5 : -5)));
	if (next === current) return;
	const rect = canvas.getBoundingClientRect();
	wheelPending = {
		next,
		nx: (event.clientX - rect.left) / rect.width,
		ny: (event.clientY - rect.top) / rect.height,
		clientX: event.clientX,
		clientY: event.clientY,
	};
	if (wheelFrame) return;
	wheelFrame = requestAnimationFrame(() => {
		wheelFrame = null;
		const pending = wheelPending;
		wheelPending = null;
		if (pending) setZoom(pending.next, pending);
	});
}, { passive: false });
canvas.addEventListener('dblclick', () => {
	setZoom(100);
	centerMatrixScroll();
});
window.addEventListener('resize', () => { positionLegend(); fitHistogramSize(); });
$('preset').addEventListener('change', () => {
	const preset = PRESETS[$('preset').value];
	if (!preset) return;
	Object.assign(display, preset);
	syncControlsFromDisplay();
	applyDisplayFromControls();
});

document.addEventListener('keydown', (event) => {
	const target = event.target;
	const tag = (target && target.tagName || '').toLowerCase();
	if (['input', 'textarea', 'select'].includes(tag) || (target && target.isContentEditable)) return;
	if (!state.matrix) return;
	if (event.key === '+' || event.key === '=') {
		event.preventDefault();
		setZoom(Number($('zoom').value) + 5);
	} else if (event.key === '-') {
		event.preventDefault();
		setZoom(Number($('zoom').value) - 5);
	} else if (event.key === '0') {
		event.preventDefault();
		setZoom(100);
		centerMatrixScroll();
	} else if (event.key.toLowerCase() === 'f') {
		event.preventDefault();
		$('fitMatrix').click();
	} else if (event.key === 'Escape') {
		state.selected = null;
		state.selectedCluster = null;
		updateSelectionInfo();
		renderMatrix();
		renderAlignment();
	}
});

$('resetDisplay').addEventListener('click', () => {
	Object.assign(display, DISPLAY_DEFAULTS);
	saveDisplay();
	syncControlsFromDisplay();
	applyDisplayFromControls();
	setStatus('Display reset to PlantVirusDB defaults.');
});

$('exportConfig').addEventListener('click', () => {
	download('sdt-display.json', JSON.stringify(display, null, 2), 'application/json');
});
$('importConfig').addEventListener('click', () => $('configFile').click());
$('configFile').addEventListener('change', async (event) => {
	const file = event.target.files[0];
	if (!file) return;
	try {
		const data = JSON.parse(await file.text());
		Object.assign(display, DISPLAY_DEFAULTS, data);
		syncControlsFromDisplay();
		applyDisplayFromControls();
		setStatus('Display config imported.');
	} catch (error) {
		setStatus(`Invalid config: ${error.message}`, true);
	}
	event.target.value = '';
});

syncControlsFromDisplay();
populateCodonTables();
applyModeUi($('modeSelect').value);
updateLegend();
renderClusters();
renderHistogram();
renderAlignment();

// Allow the Evolution result page to hand over its alignment:
//   /tools/sdt/?job=vgv_...            -> pre-aligned nt mode
//   /tools/sdt/?job=vgv_...&mode=codon -> codon mode (CDS slices)
(async function importEvolutionJob() {
	const job = new URLSearchParams(location.search).get('job');
	if (!job) return;
	const mode = new URLSearchParams(location.search).get('mode') === 'codon' ? 'codon' : 'prealigned';
	state.mode = mode;
	$('modeSelect').value = mode;
	$('metricSelect').value = 'nt';
	resetResults();
	applyModeUi(mode);
	setStatus(`Loading Evolution job ${job}…`);
	try {
		const response = await fetch(`/tools/evolution/api/jobs/${encodeURIComponent(job)}/alignment`, { cache: 'no-store' });
		if (!response.ok) throw new Error(`HTTP ${response.status}`);
		$('input').value = await response.text();
		setStatus(`Loaded Evolution job ${job} · ${mode === 'codon' ? 'codon' : 'pre-aligned nt'} · click Run.`);
	} catch (error) {
		setStatus(`Could not load Evolution alignment: ${error.message}`, true);
	}
})();
