/* One-shot MUSCLE 3.8 MSA worker for /tools/phylo/. */
'use strict';

let muscle = null;

function parseFasta(text) {
	const records = [];
	let header = null;
	const chunks = [];
	for (const raw of String(text).split(/\r?\n/)) {
		const line = raw.trim();
		if (!line) continue;
		if (line[0] === '>') {
			if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
			header = line.slice(1).trim().split(/\s+/)[0];
			chunks.length = 0;
		} else if (header !== null) {
			chunks.push(line.replace(/\s+/g, ''));
		}
	}
	if (header !== null) records.push({ id: header, seq: chunks.join('').toUpperCase() });
	return records;
}

async function init() {
	importScripts('vendor/muscle/muscle.js');
	const wasmBinary = await (await fetch('vendor/muscle/muscle.wasm')).arrayBuffer();
	muscle = await self.Module({
		wasmBinary,
		noInitialRun: true,
		print: () => {},
		printErr: () => {},
	});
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
	if (message.type !== 'msa') return;
	try {
		if (!muscle) await init();
		const fasta = message.records.map((item) => `>${item.id}\n${item.seq}`).join('\n') + '\n';
		muscle.FS.writeFile('/phylo_msa.fa', fasta);
		try {
			muscle.callMain(['-quiet', '-in', '/phylo_msa.fa', '-out', '/phylo_msa.aln']);
		} catch (error) {
			if (!error || (error.name !== 'ExitStatus' && !('status' in error))) throw error;
		}
		const records = parseFasta(muscle.FS.readFile('/phylo_msa.aln', { encoding: 'utf8' }));
		if (records.length < 2) throw new Error('MUSCLE produced no alignment');
		self.postMessage({ type: 'msa', records });
	} catch (error) {
		self.postMessage({ type: 'msaerror', message: String(error && error.message || error) });
	}
};
