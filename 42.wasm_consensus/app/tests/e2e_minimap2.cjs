// End-to-end check: real minimap2 2.22 (biowasm build) under Node + plantPanel.js.
//
//   node tests/e2e_minimap2.cjs
//
// Generates two synthetic references, cuts contigs out of them (with SNPs and a
// 1 bp deletion), aligns with the same minimap2 build the browser uses, then
// runs the panel split/pileup/consensus code on the resulting SAM.
const fs = require('fs');
const path = require('path');
const Module = require('module');
const assert = require('node:assert/strict');

const toolDir = path.join(__dirname, '..', 'public', 'tools', 'minimap2');

// The biowasm data package loader only speaks XHR; shim it with fs.
global.XMLHttpRequest = class {
	open(method, url) { this.url = url; }
	set responseType(_value) { /* arraybuffer only */ }
	get response() { return this._buffer; }
	send() {
		try {
			const data = fs.readFileSync(this.url);
			this._buffer = data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength);
			this.status = 200;
			if (this.onprogress) this.onprogress({ loaded: this._buffer.byteLength, total: this._buffer.byteLength });
			if (this.onload) this.onload({ target: this });
		} catch (error) {
			if (this.onerror) this.onerror(error); else throw error;
		}
	}
};

function requireCjs(file) {
	const source = fs.readFileSync(file, 'utf8');
	const wrapper = new Module(file, module);
	wrapper.filename = file;
	wrapper.paths = Module._nodeModulePaths(path.dirname(file));
	wrapper._compile(source, file);
	return wrapper.exports;
}

function randomSeq(length, seed = 1) {
	let state = seed >>> 0;
	const bases = 'ACGT';
	let out = '';
	for (let i = 0; i < length; i++) {
		state = (state * 1664525 + 1013904223) >>> 0;
		out += bases[state >>> 30];
	}
	return out;
}

function mutate(seq, positions, base = 'A') {
	const arr = seq.split('');
	for (const pos of positions) arr[pos] = arr[pos] === base ? 'C' : base;
	return arr.join('');
}

async function main() {
	const panel = await import('../src/plantPanel.js');

	const refA = randomSeq(3000, 101);
	const refB = randomSeq(1500, 202);
	const mutPositions = [1700, 1800, 1900];
	const contigA1 = refA.slice(0, 1500);
	const contigA2 = mutate(refA.slice(1400, 3000), mutPositions.map((p) => p - 1400));
	const contigB1 = refB.slice(0, 400) + refB.slice(401, 801);

	const panelFasta = `>refA DNA-A\n${refA}\n>refB genome\n${refB}\n`;
	const contigFasta = `>cA1\n${contigA1}\n>cA2\n${contigA2}\n>cB1\n${contigB1}\n`;

	const wasmBuf = fs.readFileSync(path.join(toolDir, 'minimap2.wasm'));
	const wasmBinary = wasmBuf.buffer.slice(wasmBuf.byteOffset, wasmBuf.byteOffset + wasmBuf.byteLength);
	const factory = requireCjs(path.join(toolDir, 'minimap2.js'));

	const mm = await factory({
		wasmBinary,
		locateFile: (file) => path.join(toolDir, file),
		noInitialRun: true,
		print: () => {},
		printErr: () => {},
	});
	mm.FS.writeFile('/panel.fa', panelFasta);
	mm.FS.writeFile('/contigs.fa', contigFasta);
	try {
		mm.callMain(['-t', '1', '-a', '-x', 'sr', '-o', '/panel.sam', '/panel.fa', '/contigs.fa']);
	} catch (error) {
		if (!error || error.name !== 'ExitStatus') throw error;
	}
	const sam = mm.FS.readFile('/panel.sam', { encoding: 'utf8' });

	// --- panel pipeline (same calls as App.runContigConsensus) ---
	const entries = [
		{ id: 'refA', seg: 'DNA-A', seq: refA },
		{ id: 'refB', seg: 'genome', seq: refB },
	];
	const { header, records } = panel.splitSamByRef(sam, entries.map((e) => e.id));
	const rows = [];
	for (const entry of entries) {
		const refSam = panel.buildRefSam(header, entry.id, entry.seq.length, records.get(entry.id) || []);
		const pileup = panel.scanSam(refSam, entry.seq, { collectBases: true, includeSupplementary: true });
		const consensus = panel.callConsensus(entry.seq, pileup, { minSupport: 1, minFreq: 0.5 });
		rows.push({
			...panel.summarizeReference({ refId: entry.id, segment: entry.seg, refSeq: entry.seq, pileup, consensus }),
			consensus,
		});
	}

	const [rowA, rowB] = rows;
	console.log(panel.formatSummaryTsv(rows.map((row, i) => ({ ...row, status: 'ok', best_for_segment: i === 0 ? 'yes' : '' }))));

	assert.equal(rowA.breadth_pct, 100, 'refA should be fully covered');
	assert.equal(rowA.consensus_n_pct, 0, 'refA consensus should have no N');
	assert.equal(rowA.consensus.sequence, mutate(refA, mutPositions), 'refA consensus should equal the mutated reference');
	assert.ok(rowA.identity_pct > 99, `refA identity too low: ${rowA.identity_pct}`);

	assert.equal(rowB.breadth_pct, Number(((801 / 1500) * 100).toFixed(2)), 'refB breadth');
	assert.equal(rowB.consensus.sequence.slice(0, 800), refB.slice(0, 400) + refB.slice(401, 801), 'refB consensus prefix');
	assert.equal(rowB.consensus.sequence.slice(800), 'N'.repeat(699), 'refB uncovered tail');
	assert.ok(rowB.identity_pct > 99, `refB identity too low: ${rowB.identity_pct}`);

	console.log('E2E OK: minimap2 2.22 (wasm) -> SAM split -> pileup -> consensus');
}

main().catch((error) => {
	console.error('E2E FAILED:', error);
	process.exitCode = 1;
});
