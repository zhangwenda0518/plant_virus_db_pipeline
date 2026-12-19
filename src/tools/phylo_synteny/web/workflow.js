/* Sequence input -> reference panel -> MUSCLE wasm -> gap trim -> NJ tree. */
'use strict';

const { launch, state } = window.phyloApp;

const $ = (id) => document.getElementById(id);
let refCatalog = null;
let selectedRefs = [];
let lastAlignment = '';

function parseFastaText(text) {
	const records = [];
	let header = null;
	let chunks = [];
	for (const raw of String(text || '').split(/\r?\n/)) {
		const line = raw.trim();
		if (!line) continue;
		if (line[0] === '>') {
			if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
			header = line.slice(1).trim().split(/\s+/)[0];
			chunks = [];
		} else if (header !== null) {
			chunks.push(line.replace(/\s+/g, ''));
		}
	}
	if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
	return records;
}

function uniqueRecords(records) {
	const seen = new Map();
	return records.map((record) => {
		const count = (seen.get(record.id) || 0) + 1;
		seen.set(record.id, count);
		return { id: count === 1 ? record.id : `${record.id}_${count}`, seq: record.seq };
	});
}

function wrapFasta(records, width = 80) {
	const nl = String.fromCharCode(10);
	return records.map((record) => {
		const lines = String(record.seq).match(new RegExp(`.{1,${width}}`, 'g')) || [''];
		return `>${record.id}${nl}${lines.join(nl)}`;
	}).join(nl) + nl;
}

function updateSeqCount() {
	const records = parseFastaText($('seqInput').value);
	$('seqCount').textContent = `${records.length} sequence${records.length === 1 ? '' : 's'}`;
}

function fillGenusSelect() {
	const family = $('refFamily').value;
	const select = $('refGenus');
	select.innerHTML = '';
	if (!family || !refCatalog || !refCatalog[family]) {
		select.innerHTML = '<option value="">Choose a family first</option>';
		return;
	}
	const genera = Object.keys(refCatalog[family].genera || {}).sort((a, b) => a.localeCompare(b));
	for (const genus of genera) {
		const info = refCatalog[family].genera[genus];
		const option = document.createElement('option');
		option.value = genus;
		option.textContent = `${genus} (${info.count} refs)`;
		select.appendChild(option);
	}
	const byCount = genera.slice().sort((a, b) => (refCatalog[family].genera[b].count || 0) - (refCatalog[family].genera[a].count || 0));
	select.value = genera.includes('Potyvirus') ? 'Potyvirus' : (byCount[0] || '');
}

async function loadRefCatalog() {
	try {
		refCatalog = await (await fetch('refs/catalog.json')).json();
		const family = $('refFamily');
		family.innerHTML = '';
		for (const name of Object.keys(refCatalog).sort((a, b) => a.localeCompare(b))) {
			const option = document.createElement('option');
			option.value = name;
			option.textContent = `${name} (${Object.keys(refCatalog[name].genera || {}).length} genera)`;
			family.appendChild(option);
			if (name === 'Potyviridae') family.value = name;
		}
		fillGenusSelect();
		$('refStatus').textContent = 'Reference catalog ready. Pick a family and genus, then sample.';
	} catch (error) {
		$('refStatus').textContent = `Reference catalog failed: ${error.message}`;
	}
}

function sample(array, count) {
	const copy = array.slice();
	for (let i = copy.length - 1; i > 0; i -= 1) {
		const j = Math.floor(Math.random() * (i + 1));
		[copy[i], copy[j]] = [copy[j], copy[i]];
	}
	return copy.slice(0, count);
}

async function sampleReferences() {
	if (!refCatalog) { $('refStatus').textContent = 'Reference catalog is still loading.'; return; }
	const family = $('refFamily').value;
	const genus = $('refGenus').value;
	const n = Math.max(1, Math.min(40, Number($('refN').value) || 10));
	if (!family || !genus) { $('refStatus').textContent = 'Choose a family and genus first.'; return; }
	const info = refCatalog[family] && refCatalog[family].genera && refCatalog[family].genera[genus];
	if (!info) { $('refStatus').textContent = 'Genus not found in catalog.'; return; }
	$('refStatus').textContent = `Loading ${info.file}…`;
	try {
		const fasta = await (await fetch(`refs/${info.file}`)).text();
		const records = parseFastaText(fasta);
		selectedRefs = sample(records, Math.min(n, records.length));
		const list = $('refList');
		list.innerHTML = '';
		for (const record of selectedRefs) {
			const chip = document.createElement('span');
			chip.className = 'chip';
			chip.textContent = record.id;
			list.appendChild(chip);
		}
		$('refStatus').textContent = `${selectedRefs.length} random reference${selectedRefs.length === 1 ? '' : 's'} from ${genus} (${records.length} available).`;
	} catch (error) {
		$('refStatus').textContent = `Reference file failed: ${error.message}`;
	}
}

function trimAlignment(records, minNonGap = 0.8) {
	const length = Math.min(...records.map((record) => record.seq.length));
	const keep = [];
	for (let column = 0; column < length; column += 1) {
		let nonGap = 0;
		for (const record of records) if (record.seq[column] !== '-') nonGap += 1;
		if (nonGap / records.length >= minNonGap) keep.push(column);
	}
	if (keep.length < 10) throw new Error('Too few columns after gap trimming; use more related sequences.');
	return {
		records: records.map((record) => ({ id: record.id, seq: keep.map((column) => record.seq[column]).join('') })),
		before: length,
		after: keep.length,
	};
}

function runTrimal(records, gapThreshold = 0.8, simThreshold = 0.005) {
	return new Promise((resolve, reject) => {
		const worker = new Worker('trimal-worker.js');
		let settled = false;
		const finish = (fn, value) => {
			if (settled) return;
			settled = true;
			worker.terminate();
			fn(value);
		};
		worker.onerror = (event) => finish(reject, new Error(event.message || 'trimAl worker error'));
		worker.onmessage = (event) => {
			const msg = event.data || {};
			if (msg.type === 'ready') {
				worker.postMessage({ type: 'trim', records, gapThreshold, simThreshold });
			} else if (msg.type === 'trimmed') {
				finish(resolve, msg.records);
			} else if (msg.type === 'trimerror' || msg.type === 'error') {
				finish(reject, new Error(msg.message || 'trimAl failed'));
			}
		};
		worker.postMessage({ type: 'init' });
	});
}

function runMsa(records) {
	return new Promise((resolve, reject) => {
		const worker = new Worker('msa-worker.js');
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
				worker.postMessage({ type: 'msa', records });
			} else if (msg.type === 'msa') {
				finish(resolve, msg.records);
			} else if (msg.type === 'msaerror' || msg.type === 'error') {
				finish(reject, new Error(msg.message || 'MSA failed'));
			}
		};
		worker.postMessage({ type: 'init' });
	});
}

function sanitizeLabel(label) {
	let value = String(label || 'seq').replace(/[^A-Za-z0-9_.|-]+/g, '_').replace(/^_+|_+$/g, '');
	if (!value) value = 'seq';
	return value;
}

function njTree(records) {
	const n = records.length;
	if (n < 2) throw new Error('Need at least two sequences for a tree');
	const usedLabels = new Set();
	const labels = records.map((record, index) => {
		const base = sanitizeLabel(record.id) || `seq_${index + 1}`;
		let label = base;
		let suffix = 2;
		while (usedLabels.has(label)) { label = `${base}_${suffix}`; suffix += 1; }
		usedLabels.add(label);
		return label;
	});
	const seqs = records.map((record) => record.seq);
	const length = Math.min(...seqs.map((seq) => seq.length));
	const dist = Array.from({ length: 2 * n }, () => new Array(2 * n).fill(0));
	for (let i = 0; i < n; i += 1) {
		for (let j = i + 1; j < n; j += 1) {
			let compared = 0;
			let same = 0;
			for (let k = 0; k < length; k += 1) {
				const a = seqs[i][k];
				const b = seqs[j][k];
				if (a === '-' || b === '-') continue;
				compared += 1;
				if (a === b) same += 1;
			}
			const p = compared >= 10 ? 1 - same / compared : 1;
			dist[i][j] = dist[j][i] = Math.max(0, Math.min(1, p));
		}
	}

	const nodes = labels.map((label, index) => ({ label, left: null, right: null, length: 0, index }));
	let active = nodes.map((node) => node.index);
	while (active.length > 2) {
		const m = active.length;
		const sums = new Map();
		for (const i of active) {
			let sum = 0;
			for (const j of active) if (i !== j) sum += dist[i][j];
			sums.set(i, sum);
		}
		let best = null;
		for (let a = 0; a < m; a += 1) {
			for (let b = a + 1; b < m; b += 1) {
				const i = active[a];
				const j = active[b];
				const q = (m - 2) * dist[i][j] - sums.get(i) - sums.get(j);
				if (best === null || q < best.q) best = { i, j, q };
			}
		}
		const { i, j } = best;
		const dij = Math.max(1e-9, dist[i][j]);
		const li = Math.max(0, 0.5 * dij + (sums.get(i) - sums.get(j)) / (2 * (m - 2)));
		const lj = Math.max(0, dij - li);
		const parent = { label: '', left: nodes[i], right: nodes[j], length: 0, index: nodes.length };
		nodes[i].length = li;
		nodes[j].length = lj;
		nodes.push(parent);
		for (const k of active) {
			if (k === i || k === j) continue;
			const value = (dist[i][k] + dist[j][k] - dij) / 2;
			dist[parent.index][k] = dist[k][parent.index] = Math.max(0, value);
		}
		active = active.filter((k) => k !== i && k !== j);
		active.push(parent.index);
	}
	const root = { label: '', left: nodes[active[0]], right: nodes[active[1]], length: 0, index: nodes.length };
	nodes[active[0]].length = Math.max(0, dist[active[0]][active[1]] / 2);
	nodes[active[1]].length = Math.max(0, dist[active[0]][active[1]] / 2);

	function newick(node, isRoot = false) {
		const rawLength = Number.isFinite(node.length) ? node.length : 0;
		const length = Math.max(0.000001, rawLength).toFixed(6);
		if (!node.left) return `${node.label}:${length}`;
		return `(${newick(node.left)},${newick(node.right)})${isRoot ? '' : ':' + length}`;
	}
	return newick(root, true) + ';';
}

let fasttreeModule = null;

async function loadFastTree() {
	if (!fasttreeModule) {
		fasttreeModule = import('./vendor/fasttree/phylo_fasttree_wasm.js').then(async (mod) => {
			const wasm = await mod.default();
			return { mod, wasm };
		});
	}
	return fasttreeModule;
}

async function fasttreeNewick(records) {
	const { mod, wasm } = await loadFastTree();
	const fasta = wrapFasta(records);
	const stack = wasm && typeof wasm.__wbindgen_add_to_stack_pointer === 'function'
		? wasm.__wbindgen_add_to_stack_pointer(0)
		: null;
	try {
		return mod.buildTree(fasta, ['-nt', '-gtr', '-gamma', '-quiet']);
	} catch (error) {
		if (stack !== null) {
			try { wasm.__wbindgen_add_to_stack_pointer(stack - wasm.__wbindgen_add_to_stack_pointer(0)); }
			catch (ignored) { /* best effort */ }
		}
		throw error;
	}
}

async function buildTree() {
	if (!refCatalog) return;
	const button = $('buildTree');
	const status = $('buildStatus');
	const inputRecords = parseFastaText($('seqInput').value);
	if (!inputRecords.length) {
		status.textContent = 'Paste at least one input sequence in FASTA format.';
		status.classList.add('error');
		return;
	}
	if (inputRecords.length + selectedRefs.length > 60) {
		status.textContent = 'Too many sequences: input + references must be ≤ 60.';
		status.classList.add('error');
		return;
	}
	const records = uniqueRecords(inputRecords.concat(selectedRefs));
	const totalBases = records.reduce((sum, record) => sum + record.seq.length, 0);
	if (totalBases > 250000) {
		status.textContent = 'Sequences are too long in total (> 250 kb).';
		status.classList.add('error');
		return;
	}
	button.disabled = true;
	status.classList.remove('error');
	status.textContent = `MUSCLE wasm aligning ${records.length} sequences…`;
	try {
		const aligned = uniqueRecords(await runMsa(records));
		const trimMethod = $('trimMethod').value === 'gap' ? 'gap' : 'trimal';
		let trimmed;
		if (trimMethod === 'trimal') {
			status.textContent = `Running trimAl wasm (-gt 0.8 -st 0.005) on ${aligned[0].seq.length} columns…`;
			const before = aligned[0].seq.length;
			const recordsTrimmed = await runTrimal(aligned, 0.8, 0.005);
			trimmed = { records: recordsTrimmed, before, after: recordsTrimmed[0].seq.length };
		} else {
			status.textContent = `Gap trimming ${aligned[0].seq.length} columns…`;
			trimmed = trimAlignment(aligned, 0.8);
		}
		lastAlignment = wrapFasta(trimmed.records);
		$('downloadAlignment').disabled = false;
		const method = $('treeMethod').value === 'nj' ? 'nj' : 'fasttree';
		status.textContent = method === 'nj'
			? `Building NJ tree from ${trimmed.after}/${trimmed.before} columns…`
			: `Running FastTree (GTR+Gamma, wasm) on ${trimmed.after}/${trimmed.before} columns…`;
		const newick = method === 'nj' ? njTree(trimmed.records) : await fasttreeNewick(trimmed.records);
		window.phyloApp.lastNewick = newick;
		window.phyloApp.lastTrimmed = trimmed.records;
		state.treeText = newick;
		state.treeName = 'built_tree.nwk';
		state.overlay = null;
		launch();
		status.textContent = `Done · ${records.length} sequences · ${trimmed.after}/${trimmed.before} columns · ${trimMethod === 'trimal' ? 'trimAl' : 'gap trim'} · ${method === 'nj' ? 'NJ quick tree' : 'FastTree GTR+Gamma'}`;
		status.classList.remove('error');
	} catch (error) {
		status.textContent = `Build failed: ${error && error.message ? error.message : error}`;
		status.classList.add('error');
	} finally {
		button.disabled = false;
	}
}

function resetRefSelection(message) {
	selectedRefs = [];
	$('refList').innerHTML = '';
	$('refStatus').textContent = message || 'Reference selection cleared.';
}

$('seqInput').addEventListener('input', updateSeqCount);
$('refFamily').addEventListener('change', () => {
	fillGenusSelect();
	resetRefSelection('Family changed; sample references again.');
});
$('refGenus').addEventListener('change', () => {
	resetRefSelection('Genus changed; sample references again.');
});
$('sampleRefs').addEventListener('click', sampleReferences);
$('buildTree').addEventListener('click', buildTree);
$('downloadAlignment').addEventListener('click', () => {
	if (!lastAlignment) return;
	const blob = new Blob([lastAlignment], { type: 'text/plain' });
	const url = URL.createObjectURL(blob);
	const link = document.createElement('a');
	link.href = url;
	link.download = 'alignment.trimmed.fa';
	document.body.appendChild(link);
	link.click();
	link.remove();
	setTimeout(() => URL.revokeObjectURL(url), 10000);
});

updateSeqCount();
loadRefCatalog();
window.phyloApp.getAlignment = () => lastAlignment;
