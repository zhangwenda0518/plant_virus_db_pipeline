import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { fileURLToPath } from 'node:url';

import { parseFasta, reverseComplement } from '../src/plantPanel.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const publicDir = path.join(here, '..', 'public');
const exampleDir = path.join(publicDir, 'example');
const meta = JSON.parse(fs.readFileSync(path.join(exampleDir, 'index.json'), 'utf8'));
const shardPath = path.join(publicDir, 'refpanel', 's', `${meta.species_id}.json`);
const hasShard = fs.existsSync(shardPath);
const refs = hasShard
	? Object.fromEntries(JSON.parse(fs.readFileSync(shardPath, 'utf8')).refs.map((ref) => [ref.acc, ref]))
	: {};

const applyVariants = (seq, variants) => {
	const chars = seq.split('');
	for (const variant of variants) chars[variant.pos - 1] = variant.alt;
	return chars.join('');
};

test('example metadata describes both reads and contigs demos', () => {
	assert.equal(meta.schema, 'pvdb-wasm-consensus-example-v1');
	assert.equal(meta.species_name, 'Tomato mosaic leaf curl virus');
	assert.equal(meta.references.length, 2);
	assert.deepEqual(meta.references.map((ref) => ref.seg).sort(), ['DNA-A', 'DNA-B']);
	assert.equal(meta.variants.length, 4);
	for (const variant of meta.variants) {
		assert.notEqual(variant.ref, variant.alt);
		assert.ok(variant.pos > 1);
	}
	assert.equal(meta.examples.reads.input_mode, 'reads');
	assert.equal(meta.examples.reads.files[0].path, 'example/reads.fastq.gz');
	assert.equal(meta.examples.contigs.input_mode, 'contigs');
	assert.equal(meta.examples.contigs.files[0].path, 'example/contigs.fasta');
	assert.equal(meta.examples.contigs.params.alignPreset, 'asm5');
	for (const spec of [meta.examples.reads, meta.examples.contigs]) {
		for (const file of spec.files) {
			const full = path.join(publicDir, file.path.split('/').join(path.sep));
			assert.ok(fs.existsSync(full), `missing ${file.path}`);
			assert.ok(fs.statSync(full).size > 0);
		}
	}
});

test('example contigs carry the recorded sample variants', { skip: !hasShard }, () => {
	const records = parseFasta(fs.readFileSync(path.join(exampleDir, 'contigs.fasta'), 'utf8'));
	assert.equal(records.length, 4);
	const samples = new Map();
	for (const ref of Object.values(refs)) {
		samples.set(ref.acc, applyVariants(ref.seq.toUpperCase(), meta.variants.filter((v) => v.acc === ref.acc)));
	}
	for (const record of records) {
		const seg = record.description.match(/segment=(\S+)/)[1];
		const ref = Object.values(refs).find((item) => (item.seg || 'NA') === seg);
		const sample = samples.get(ref.acc);
		assert.match(record.seq, /^[ACGT]+$/);
		assert.ok(sample.includes(record.seq), `contig ${record.id} not found in sample sequence`);
	}
});

test('example reads decode as 150 bp single-end FASTQ from the variant sample', { skip: !hasShard }, () => {
	const raw = zlib.gunzipSync(fs.readFileSync(path.join(exampleDir, 'reads.fastq.gz'))).toString('ascii');
	const lines = raw.trimEnd().split('\n');
	assert.equal(lines.length % 4, 0);
	const nReads = lines.length / 4;
	assert.equal(nReads, meta.examples.reads.stats.reads);
	assert.equal(meta.examples.reads.stats.read_length, 150);

	const samples = new Map();
	const segByRef = new Map();
	for (const ref of Object.values(refs)) {
		samples.set(ref.acc, applyVariants(ref.seq.toUpperCase(), meta.variants.filter((v) => v.acc === ref.acc)));
		segByRef.set(ref.seg || 'NA', ref.acc);
	}

	for (let i = 0; i < nReads; i++) {
		const header = lines[i * 4];
		const seq = lines[i * 4 + 1];
		const plus = lines[i * 4 + 2];
		const qual = lines[i * 4 + 3];
		assert.ok(header.startsWith('@ex_'));
		assert.equal(plus, '+');
		assert.equal(seq.length, 150);
		assert.equal(qual.length, 150);
		assert.match(seq, /^[ACGT]+$/);
		if (i < 20 || i === nReads - 1) {
			const [seg, start, strand] = header.split(' ')[1].split(':');
			const sample = samples.get(segByRef.get(seg));
			let expected = sample.slice(Number(start) - 1, Number(start) - 1 + 150);
			if (strand === '-') expected = reverseComplement(expected);
			let mismatches = 0;
			for (let k = 0; k < 150; k++) {
				if (seq[k] !== expected[k]) mismatches += 1;
			}
			assert.ok(mismatches <= 6, `read ${i} differs from sample at ${mismatches} bases`);
		}
	}
});
