/* One-shot trimAl 1.5.1 wasm worker. */
'use strict';

let trimal = null;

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

self.onmessage = async (event) => {
	const message = event.data || {};
	if (message.type === 'init') {
		try {
			importScripts('vendor/trimal/trimal.js');
			const wasmBinary = await (await fetch('vendor/trimal/trimal.wasm')).arrayBuffer();
			trimal = await self.Module({
				wasmBinary,
				noInitialRun: true,
				print: () => {},
				printErr: () => {},
			});
			self.postMessage({ type: 'ready' });
		} catch (error) {
			self.postMessage({ type: 'error', message: String(error && error.message || error) });
		}
		return;
	}
	if (message.type !== 'trim') return;
	try {
		if (!trimal) throw new Error('trimAl not initialized');
		const fasta = message.records.map((record) => `>${record.id}\n${record.seq}`).join('\n') + '\n';
		trimal.FS.writeFile('/in.fa', fasta);
		const args = ['-in', '/in.fa', '-out', '/out.fa', '-gt', String(message.gapThreshold), '-st', String(message.simThreshold)];
		try {
			trimal.callMain(args);
		} catch (error) {
			if (!error || (error.name !== 'ExitStatus' && !('status' in error))) throw error;
		}
		const out = trimal.FS.readFile('/out.fa', { encoding: 'utf8' });
		const records = parseFasta(out);
		if (records.length < 2) throw new Error('trimAl produced no alignment');
		self.postMessage({ type: 'trimmed', records });
	} catch (error) {
		self.postMessage({ type: 'trimerror', message: String(error && error.message || error) });
	}
};
