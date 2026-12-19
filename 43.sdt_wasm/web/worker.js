/* MUSCLE wasm worker: aligns one pair at a time and returns SDT identities. */
'use strict';

let muscle = null;

function parseFasta(text) {
	const records = [];
	let header = null;
	let chunks = [];
	for (const raw of String(text).split(/\r?\n/)) {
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

function sdtIdentity(a, b) {
	let diff = 0;
	let gaps = 0;
	const n = Math.min(a.length, b.length);
	for (let i = 0; i < n; i++) {
		if (a[i] !== '-' && b[i] !== '-') {
			if (a[i] !== b[i]) diff += 1;
		} else {
			gaps += 1;
		}
	}
	const denom = n - gaps;
	return denom > 0 ? 1 - diff / denom : 0;
}

async function init() {
	// Local preview keeps the page in web/ (muscle lives at ../tools/muscle/);
	// the production deployment serves the page at /tools/sdt/ with the wasm
	// next to it (tools/muscle/). Try the layout-appropriate path first.
	const bases = /\/web\/worker\.js$/.test(self.location.pathname)
		? ['../tools/muscle/', 'tools/muscle/']
		: ['tools/muscle/', '../tools/muscle/'];
	let muscleBase = null;
	for (const base of bases) {
		try {
			importScripts(`${base}muscle.js`);
			muscleBase = base;
			break;
		} catch (error) {
			// Try the other deployment layout.
		}
	}
	if (!muscleBase) throw new Error('MUSCLE wasm not found (tools/muscle/).');
	const response = await fetch(`${muscleBase}muscle.wasm`);
	const wasmBinary = await response.arrayBuffer();
	muscle = await self.Module({
		wasmBinary,
		noInitialRun: true,
		print: () => {},
		printErr: () => {},
	});
}

function alignSequences(a, b) {
	muscle.FS.writeFile('/sdt_in.fa', `>${a.id}\n${a.seq}\n>${b.id}\n${b.seq}\n`);
	try {
		muscle.callMain(['-quiet', '-in', '/sdt_in.fa', '-out', '/sdt_out.aln']);
	} catch (error) {
		if (!error || (error.name !== 'ExitStatus' && !('status' in error))) throw error;
	}
	const records = parseFasta(muscle.FS.readFile('/sdt_out.aln', { encoding: 'utf8' }));
	if (records.length < 2) throw new Error('MUSCLE produced no alignment');
	return [records[0].seq, records[1].seq];
}

function alignPair(a, b) {
	const [left, right] = alignSequences(a, b);
	return sdtIdentity(left, right);
}

self.onmessage = async (event) => {
	const message = event.data || {};
	if (message.type === 'init') {
		try {
			if (!muscle) await init();
			self.postMessage({ type: 'ready' });
		} catch (error) {
			self.postMessage({ type: 'error', message: String(error && error.message || error) });
		}
		return;
	}
	if (message.type === 'align') {
		try {
			if (!muscle) await init();
			const [left, right] = alignSequences(message.a, message.b);
			self.postMessage({ type: 'aligned', requestId: message.requestId, a: left, b: right });
		} catch (error) {
			self.postMessage({ type: 'alignerror', requestId: message.requestId, message: String(error && error.message || error) });
		}
		return;
	}
	if (message.type === 'msa') {
		try {
			if (!muscle) await init();
			const fasta = message.seqs.map((item) => `>${item.id}\n${item.seq}`).join('\n') + '\n';
			muscle.FS.writeFile('/sdt_msa.fa', fasta);
			try {
				muscle.callMain(['-quiet', '-in', '/sdt_msa.fa', '-out', '/sdt_msa.aln']);
			} catch (error) {
				if (!error || (error.name !== 'ExitStatus' && !('status' in error))) throw error;
			}
			const records = parseFasta(muscle.FS.readFile('/sdt_msa.aln', { encoding: 'utf8' }));
			if (records.length < 2) throw new Error('MUSCLE produced no MSA');
			self.postMessage({ type: 'msa', requestId: message.requestId, records });
		} catch (error) {
			self.postMessage({ type: 'msaerror', requestId: message.requestId, message: String(error && error.message || error) });
		}
		return;
	}
	if (message.type !== 'run') return;

	const { pairs, seqs, jobId } = message;
	const results = [];
	try {
		for (let k = 0; k < pairs.length; k++) {
			const [i, j] = pairs[k];
			const value = alignPair(seqs[i], seqs[j]);
			results.push([i, j, value]);
			if (results.length % 10 === 0) {
				self.postMessage({ type: 'progress', jobId, done: results.length, total: pairs.length });
			}
		}
		self.postMessage({ type: 'done', jobId, results });
	} catch (error) {
		self.postMessage({ type: 'error', jobId, message: String(error && error.message || error) });
	}
};
