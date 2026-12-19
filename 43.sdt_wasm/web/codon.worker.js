/* Codon nt+aa identity worker: pre-aligned FASTA → nt and aa matrices. */
'use strict';

importScripts('codon.js');

self.onmessage = (event) => {
	const message = event.data || {};
	if (message.type !== 'run') return;
	try {
		const result = self.CodonIdentity.computeMatrices(
			message.records,
			message.options,
			(done, total) => self.postMessage({ type: 'progress', done, total }),
		);
		self.postMessage({ type: 'done', result });
	} catch (error) {
		self.postMessage({
			type: 'error',
			message: String(error && error.message || error),
			details: error && error.details ? error.details : null,
		});
	}
};
