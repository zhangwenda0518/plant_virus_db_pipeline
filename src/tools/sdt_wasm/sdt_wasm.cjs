#!/usr/bin/env node
/**
 * SDT (Sequence Demarcation Tool) prototype using MUSCLE 3.8.1551 compiled to
 * WebAssembly (biowasm build). This is the Node reference implementation for the
 * browser version: it mirrors SDTMPI_Linux64.py's pairwise-identity workflow.
 *
 *   node sdt_wasm.cjs -i test.fas -o out --threshold 80 --order nj
 *   node sdt_wasm.cjs -i test.fas -o out --compare output/test.fas_col.txt
 */
'use strict';

const fs = require('fs');
const path = require('path');
const Module = require('module');
const { spawnSync } = require('child_process');

const HERE = __dirname;

// ---------------- FASTA ----------------
function parseFasta(text) {
	const records = [];
	let header = null;
	let chunks = [];
	for (const raw of String(text).split(/\r?\n/)) {
		const line = raw.trim();
		if (!line) continue;
		if (line[0] === '>') {
			if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
			const body = line.slice(1).trim();
			header = body.split(/\s+/)[0];
			chunks = [];
		} else if (header !== null) {
			chunks.push(line.replace(/\s+/g, ''));
		}
	}
	if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
	return records;
}

// ---------------- MUSCLE wasm ----------------
function loadMuscleFactory() {
	const jsPath = path.join(HERE, 'tools', 'muscle', 'muscle.js');
	const src = fs.readFileSync(jsPath, 'utf8');
	const wrapper = new Module(jsPath, module);
	wrapper.filename = jsPath;
	wrapper.paths = Module._nodeModulePaths(path.dirname(jsPath));
	wrapper._compile(src, jsPath);
	return wrapper.exports;
}

async function createMuscle() {
	const dir = path.join(HERE, 'tools', 'muscle');
	const buf = fs.readFileSync(path.join(dir, 'muscle.wasm'));
	const wasmBinary = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
	const factory = loadMuscleFactory();
	return factory({
		wasmBinary,
		locateFile: (file) => path.join(dir, file),
		noInitialRun: true,
		print: () => {},
		printErr: () => {},
	});
}

function alignPair(muscle, a, b) {
	muscle.FS.writeFile('/sdt_pair.fa', `>${a.id}\n${a.seq}\n>${b.id}\n${b.seq}\n`);
	try {
		muscle.callMain(['-quiet', '-in', '/sdt_pair.fa', '-out', '/sdt_pair.aln']);
	} catch (error) {
		if (!error || error.name !== 'ExitStatus') throw error;
	}
	const text = muscle.FS.readFile('/sdt_pair.aln', { encoding: 'utf8' });
	return parseFasta(text).map((record) => record.seq);
}

// Exact backend: MAFFT --localpair (the aligner used by the stored SDTMPI outputs).
function alignPairWithMafft(mafftPath, a, b) {
	const os = require('os');
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sdt-mafft-'));
	const inputPath = path.join(dir, 'pair.fa');
	fs.writeFileSync(inputPath, `>${a.id}\n${a.seq}\n>${b.id}\n${b.seq}\n`);
	try {
		const isBat = /\.bat$/i.test(mafftPath);
		const result = spawnSync(mafftPath, ['--quiet', '--localpair', inputPath], {
			encoding: 'utf8',
			shell: isBat,
		});
		if (result.error) throw result.error;
		if (result.status !== 0) throw new Error((result.stderr || '').slice(-300) || `mafft exit ${result.status}`);
		const records = parseFasta(result.stdout);
		if (records.length !== 2) throw new Error('mafft produced no alignment');
		return records.map((record) => record.seq);
	} finally {
		fs.rmSync(dir, { recursive: true, force: true });
	}
}

// SDTMPI_Linux64.py: similarity = 1 - differences / (aligned_length - gap_columns)
function identity(alnA, alnB) {
	let diff = 0;
	let gaps = 0;
	for (let i = 0; i < alnA.length; i++) {
		if (alnA[i] !== '-' && alnB[i] !== '-') {
			if (alnA[i] !== alnB[i]) diff += 1;
		} else {
			gaps += 1;
		}
	}
	const denom = alnA.length - gaps;
	return denom > 0 ? 1 - diff / denom : 0;
}

// ---------------- Neighbor Joining (for display order) ----------------
function neighborJoiningOrder(identityMatrix) {
	const n = identityMatrix.length;
	if (n < 4) return Array.from({ length: n }, (_, i) => i);

	// distance matrix (1 - identity)
	let nodes = Array.from({ length: n }, (_, i) => ({ id: i, left: null, right: null }));
	let d = identityMatrix.map((row) => row.map((v) => 1 - v));

	while (nodes.length > 2) {
		const m = nodes.length;
		const r = new Array(m).fill(0);
		for (let i = 0; i < m; i++) {
			for (let j = 0; j < m; j++) if (i !== j) r[i] += d[i][j];
		}
		let best = Infinity;
		let a = 0;
		let b = 1;
		for (let i = 0; i < m; i++) {
			for (let j = i + 1; j < m; j++) {
				const q = (m - 2) * d[i][j] - r[i] - r[j];
				if (q < best - 1e-12) {
					best = q;
					a = i;
					b = j;
				}
			}
		}
		const dab = d[a][b];
		const da = 0.5 * dab + (r[a] - r[b]) / (2 * (m - 2));
		const db = dab - da;

		const newNode = { id: n + nodes.length, left: nodes[a], right: nodes[b], da, db };
		const newRow = [];
		for (let k = 0; k < m; k++) {
			if (k === a || k === b) continue;
			newRow.push(0.5 * (d[a][k] + d[b][k] - dab));
		}
		const keep = [];
		for (let k = 0; k < m; k++) if (k !== a && k !== b) keep.push(k);
		const nextD = keep.map((ki) => keep.map((kj) => d[ki][kj]));
		for (let i = 0; i < newRow.length; i++) nextD[i].push(newRow[i]);
		const last = newRow.concat([0]);
		nextD.push(last);
		d = nextD;
		nodes = keep.map((k) => nodes[k]).concat([newNode]);
	}

	const root = { left: nodes[0], right: nodes[1] };
	const order = [];
	(function walk(node) {
		if (!node) return;
		if (node.left === null && node.right === null) {
			order.push(node.id);
			return;
		}
		walk(node.left);
		walk(node.right);
	})(root);
	return order;
}

// ---------------- clustering at demarcation threshold ----------------
function clusterAtThreshold(records, matrix, threshold) {
	const n = records.length;
	const parent = Array.from({ length: n }, (_, i) => i);
	const find = (x) => (parent[x] === x ? x : (parent[x] = find(parent[x])));
	const union = (a, b) => {
		const ra = find(a);
		const rb = find(b);
		if (ra !== rb) parent[rb] = ra;
	};
	for (let i = 0; i < n; i++) {
		for (let j = i + 1; j < n; j++) {
			if (matrix[i][j] * 100 >= threshold) union(i, j);
		}
	}
	const groups = new Map();
	for (let i = 0; i < n; i++) {
		const key = find(i);
		if (!groups.has(key)) groups.set(key, []);
		groups.get(key).push(i);
	}
	return Array.from(groups.values()).map((memberIdx, idx) => ({
		cluster: idx + 1,
		size: memberIdx.length,
		members: memberIdx.map((i) => records[i].id),
	}));
}

// ---------------- output writers (SDTMPI-compatible) ----------------
function writeOutputs(records, matrix, order, outDir, threshold) {
	fs.mkdirSync(outDir, { recursive: true });
	const base = records.baseName;
	const ordered = order.map((i) => records[i]);

	// .sdt: sequences then lower-triangle identities, SDT ordering
	const sdt = [];
	sdt.push(`[[[>${ordered[0].id}\r`);
	sdt.push(`${ordered[0].seq}\r`);
	for (let i = 1; i < ordered.length; i++) {
		const last = i === ordered.length - 1;
		sdt.push(`>${ordered[i].id}\r`);
		sdt.push(`${ordered[i].seq}${last ? ']]]' : ''}\r`);
	}
	for (let i = 1; i < ordered.length; i++) {
		for (let j = 0; j < i; j++) sdt.push(`${matrix[order[i]][order[j]]}\r`);
	}
	fs.writeFileSync(path.join(outDir, `${base}.sdt`), sdt.join('\n'));

	// _mat.txt: id,1.000,NaN... then lower values
	const matLines = [];
	for (let i = 0; i < ordered.length; i++) {
		const cells = [ordered[i].id];
		for (let j = 0; j < ordered.length; j++) {
			if (i < j) cells.push('NaN');
			else if (i === j) cells.push('1.000');
			else cells.push(String(matrix[order[i]][order[j]]));
		}
		matLines.push(cells.join(','));
	}
	fs.writeFileSync(path.join(outDir, `${base}_mat.txt`), matLines.join('\n') + '\n');

	// _col.txt: pairs in input order
	const colLines = ['First sequence, Second sequence, Indentity score '];
	for (let i = 0; i < records.length; i++) {
		for (let j = i + 1; j < records.length; j++) {
			colLines.push(`${records[i].id},${records[j].id},${matrix[i][j]}`);
		}
	}
	fs.writeFileSync(path.join(outDir, `${base}_col.txt`), colLines.join('\n') + '\n');

	// summary with clusters
	const clusters = clusterAtThreshold(records, matrix, threshold);
	fs.writeFileSync(path.join(outDir, 'summary.json'), JSON.stringify({
		input: base,
		sequences: records.length,
		pairs: (records.length * (records.length - 1)) / 2,
		threshold_pct: threshold,
		clusters,
	}, null, 2));
	return clusters;
}

// ---------------- comparison against SDTMPI output ----------------
function compareWithCol(colPath, records, matrix) {
	const ref = new Map();
	const lines = fs.readFileSync(colPath, 'utf8').split(/\r?\n/);
	for (const line of lines.slice(1)) {
		if (!line.trim()) continue;
		const [a, b, v] = line.split(',');
		ref.set(`${a}|${b}`, Number(v));
	}
	const index = new Map(records.map((r, i) => [r.id, i]));
	let n = 0;
	let sum = 0;
	let max = 0;
	let flips = 0;
	for (let i = 0; i < records.length; i++) {
		for (let j = i + 1; j < records.length; j++) {
			const key = `${records[i].id}|${records[j].id}`;
			const expected = ref.get(key) ?? ref.get(`${records[j].id}|${records[i].id}`);
			if (expected === undefined) continue;
			const actual = matrix[i][j];
			sum += Math.abs(actual - expected);
			max = Math.max(max, Math.abs(actual - expected));
			if ((actual >= 0.8) !== (expected >= 0.8)) flips += 1;
			n += 1;
		}
	}
	return { compared: n, mae: sum / n, max, threshold80_flips: flips };
}

// ---------------- CLI ----------------
function parseArgs(argv) {
	const args = { threshold: 80, order: 'nj', input: null, out: null, compare: null, aligner: 'muscle', mafft: 'mafft' };
	for (let i = 2; i < argv.length; i++) {
		const key = argv[i];
		if (key === '-i' || key === '--input') args.input = argv[++i];
		else if (key === '-o' || key === '--out') args.out = argv[++i];
		else if (key === '--threshold') args.threshold = Number(argv[++i]);
		else if (key === '--order') args.order = argv[++i];
		else if (key === '--compare') args.compare = argv[++i];
		else if (key === '--aligner') args.aligner = argv[++i];
		else if (key === '--mafft') args.mafft = argv[++i];
		else if (key === '-h' || key === '--help') {
			console.log('usage: node sdt_wasm.cjs -i input.fas -o outdir [--threshold 80] [--order nj|input] [--compare ref_col.txt]');
			process.exit(0);
		} else {
			console.error(`unknown argument: ${key}`);
			process.exit(2);
		}
	}
	if (!args.input || !args.out) {
		console.error('missing -i or -o (use -h for help)');
		process.exit(2);
	}
	return args;
}

async function main() {
	const args = parseArgs(process.argv);
	const text = fs.readFileSync(args.input, 'utf8');
	const records = parseFasta(text);
	records.baseName = path.basename(args.input).replace(/\.[^.]+$/, '');
	if (records.length < 2) throw new Error('need at least 2 sequences');

	const useMafft = args.aligner === 'mafft';
	const muscle = useMafft ? null : await createMuscle();
	const n = records.length;
	const matrix = Array.from({ length: n }, () => new Array(n).fill(1));
	const start = Date.now();
	let done = 0;

	for (let i = 0; i < n; i++) {
		for (let j = i + 1; j < n; j++) {
			const [a, b] = useMafft
				? alignPairWithMafft(args.mafft, records[i], records[j])
				: alignPair(muscle, records[i], records[j]);
			matrix[i][j] = identity(a, b);
			matrix[j][i] = matrix[i][j];
			done += 1;
			if (done % 100 === 0) {
				process.stderr.write(`  ${done}/${(n * (n - 1)) / 2} pairs\n`);
			}
		}
	}
	const elapsed = (Date.now() - start) / 1000;

	const order = args.order === 'nj' ? neighborJoiningOrder(matrix) : Array.from({ length: n }, (_, i) => i);
	const clusters = writeOutputs(records, matrix, order, args.out, args.threshold);

	console.log(`sequences: ${n}`);
	console.log(`pairs:     ${done}`);
	console.log(`elapsed:   ${elapsed.toFixed(2)} s`);
	console.log(`clusters:  ${clusters.length} (threshold ${args.threshold}%)`);
	console.log(`outputs:   ${path.resolve(args.out)}`);

	if (args.compare) {
		const stats = compareWithCol(args.compare, records, matrix);
		console.log(`compare:   ${stats.compared} pairs, MAE=${stats.mae.toFixed(5)}, max=${stats.max.toFixed(4)}, 80%-flips=${stats.threshold80_flips}`);
	}
}

main().catch((error) => {
	console.error(error);
	process.exitCode = 1;
});
