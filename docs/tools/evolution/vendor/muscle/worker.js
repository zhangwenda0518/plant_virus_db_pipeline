/* MUSCLE 3.8 wasm worker for Virus-Evolution browser-local alignment. */
'use strict';

let muscle = null;

function parseFasta(text) {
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

async function init() {
	importScripts('./pkg/muscle.js');
	const response = await fetch('./pkg/muscle.wasm');
	const wasmBinary = await response.arrayBuffer();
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
			self.postMessage({ type: 'error', message: String((error && error.message) || error) });
		}
		return;
	}
	if (message.type === 'msa') {
		try {
			if (!muscle) await init();
			const seqs = Array.isArray(message.seqs) ? message.seqs : [];
			const fasta = seqs.map((item) => `>${item.id}\n${item.seq}`).join('\n') + '\n';
			muscle.FS.writeFile('/evo_msa.fa', fasta);
			try {
				muscle.callMain(['-quiet', '-in', '/evo_msa.fa', '-out', '/evo_msa.aln']);
			} catch (error) {
				if (!error || (error.name !== 'ExitStatus' && !('status' in error))) throw error;
			}
			const records = parseFasta(muscle.FS.readFile('/evo_msa.aln', { encoding: 'utf8' }));
			if (records.length < 2) throw new Error('MUSCLE produced no MSA');
			self.postMessage({ type: 'msa', requestId: message.requestId, records });
		} catch (error) {
			self.postMessage({ type: 'msaerror', requestId: message.requestId, message: String((error && error.message) || error) });
		}
		return;
	}
};
