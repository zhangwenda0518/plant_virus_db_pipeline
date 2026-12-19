import test from 'node:test';
import assert from 'node:assert/strict';

import {
	parseFasta,
	buildPanelFasta,
	splitSamByRef,
	buildRefSam,
	scanSam,
	callConsensus,
	summarizeReference,
	pickBestPerSegment,
} from '../src/plantPanel.js';

// Deterministic pseudo-random sequence generator.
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
	for (const pos of positions) {
		// Guarantee an actual substitution.
		arr[pos] = arr[pos] === base ? (base === 'A' ? 'C' : 'A') : base;
	}
	return arr.join('');
}

const samLine = ({ qname, rname, pos, cigar, seq }) =>
	[qname, 0, rname, pos, 60, cigar, '*', 0, 0, seq, '*'].join('\t');

test('contig pipeline reconstructs consensus per segment from one SAM', () => {
	const refA = randomSeq(3000, 11);
	const refB = randomSeq(1500, 22);
	const entries = [
		{ id: 'refA', seg: 'DNA-A', seq: refA },
		{ id: 'refB', seg: 'DNA-B', seq: refB },
	];

	// Two overlapping contigs for refA; mutations only in the non-overlapping part.
	const mutPositions = [1700, 1800, 1900];
	const contigA1 = refA.slice(0, 1500);
	const contigA2 = mutate(refA.slice(1400, 3000), mutPositions.map((p) => p - 1400));

	// One contig for refB with a 1 bp deletion at reference position 401.
	const contigB1 = refB.slice(0, 400) + refB.slice(401, 801);
	const expectedB = refB.slice(0, 400) + refB.slice(401, 801);

	const sam = [
		'@HD\tVN:1.6\tSO:unsorted',
		'@SQ\tSN:refA\tLN:3000',
		'@SQ\tSN:refB\tLN:1500',
		'@PG\tID:minimap2\tPN:minimap2',
		samLine({ qname: 'cA1', rname: 'refA', pos: 1, cigar: '1500M', seq: contigA1 }),
		samLine({ qname: 'cA2', rname: 'refA', pos: 1401, cigar: '1600M', seq: contigA2 }),
		samLine({ qname: 'cB1', rname: 'refB', pos: 1, cigar: '400M1D400M', seq: contigB1 }),
	].join('\n');

	const split = splitSamByRef(sam, entries.map((e) => e.id));
	assert.equal(split.records.get('refA').length, 2);
	assert.equal(split.records.get('refB').length, 1);

	const rows = [];
	for (const entry of entries) {
		const refSam = buildRefSam(split.header, entry.id, entry.seq.length, split.records.get(entry.id));
		const pileup = scanSam(refSam, entry.seq, { collectBases: true });
		const consensus = callConsensus(entry.seq, pileup, { minSupport: 1, minFreq: 0.5 });
		rows.push({ ...summarizeReference({ refId: entry.id, segment: entry.seg, refSeq: entry.seq, pileup, consensus }), consensus });
	}

	const [rowA, rowB] = rows;
	assert.equal(rowA.breadth_pct, 100);
	assert.equal(rowA.alignments, 2);
	assert.equal(rowA.consensus_length, 3000);
	assert.equal(rowA.consensus_n_pct, 0);
	// Mutations are covered by a single contig, so they become the consensus.
	assert.equal(rowA.consensus.sequence, mutate(refA, mutPositions));
	// Overlap region is identical in both contigs.
	assert.equal(rowA.consensus.sequence.slice(1400, 1500), refA.slice(1400, 1500));

	assert.equal(rowB.alignments, 1);
	assert.equal(rowB.consensus_length, 1499);
	assert.equal(rowB.consensus.sequence.slice(0, 800), expectedB);
	assert.equal(rowB.consensus.sequence.slice(800), 'N'.repeat(699));
	assert.equal(rowB.breadth_pct, Number(((801 / 1500) * 100).toFixed(2)));
	assert.ok(rowB.identity_pct > 99);

	const best = pickBestPerSegment(rows);
	assert.equal(best.get('|DNA-A').ref_id, 'refA');
	assert.equal(best.get('|DNA-B').ref_id, 'refB');
});

test('panel FASTA round-trips through parseFasta with unique ids', () => {
	const entries = [
		{ id: 'NC_000001.1', description: 'DNA-A 2700 bp', seq: randomSeq(600, 3) },
		{ id: 'NC_000002.1', description: 'DNA-B 2700 bp', seq: randomSeq(500, 4) },
	];
	const text = buildPanelFasta(entries);
	const parsed = parseFasta(text);
	assert.deepEqual(parsed.map((r) => r.id), ['NC_000001.1', 'NC_000002.1']);
	assert.equal(parsed[0].description, 'DNA-A 2700 bp');
	assert.equal(parsed[1].seq, entries[1].seq);
});

test('soft clips, reverse strand and supplementary alignments are handled', () => {
	const ref = randomSeq(2000, 77);
	// 10 bp soft clip + 990M on the forward strand starting at reference index 500.
	const softClip = 'AAAAAAAAAA';
	const sam = [
		['q1', 16, 'refX', 501, 60, '10S990M', '*', 0, 0, softClip + ref.slice(500, 1490), '*'].join('\t'),
		['q1', 2048, 'refX', 1501, 60, '500M', '*', 0, 0, ref.slice(1500, 2000), '*'].join('\t'),
	].join('\n');

	const primaryOnly = scanSam(sam, ref, { collectBases: true });
	assert.equal(primaryOnly.nAlignments, 1);
	assert.equal(primaryOnly.clipBases, 10);
	assert.equal(primaryOnly.matches, 990);
	assert.equal(primaryOnly.span[500], 1);
	assert.equal(primaryOnly.span[1490], 0);
	assert.equal(primaryOnly.span[1500], 0);

	const withSupplementary = scanSam(sam, ref, { collectBases: true, includeSupplementary: true });
	assert.equal(withSupplementary.nAlignments, 2);
	assert.equal(withSupplementary.span[1500], 1);
	assert.equal(withSupplementary.matches, 1490);
	const consensus = callConsensus(ref, withSupplementary);
	assert.equal(consensus.sequence.slice(500, 1490), ref.slice(500, 1490));
	assert.equal(consensus.sequence.slice(1500).includes('N'), false);
});
