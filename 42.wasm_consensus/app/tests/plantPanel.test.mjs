import test from 'node:test';
import assert from 'node:assert/strict';

import {
	parseFasta,
	sanitizeRefId,
	buildPanelFasta,
	splitSamByRef,
	buildRefSam,
	scanSam,
	callConsensus,
	summarizeReference,
	formatSummaryTsv,
	pickBestPerSegment,
	reverseComplement,
} from '../src/plantPanel.js';

const samLine = ({ qname = 'q1', flag = 0, rname = 'ref1', pos = 1, cigar = '10M', seq = '', qual = '*' }) =>
	[qname, flag, rname, pos, 60, cigar, '*', 0, 0, seq, qual].join('\t');

test('parseFasta handles multi-record CRLF input', () => {
	const records = parseFasta('>a desc here\r\nACGT\r\nAC\r\n\r\n>b\r\nTTTT\r\n');
	assert.equal(records.length, 2);
	assert.equal(records[0].id, 'a');
	assert.equal(records[0].description, 'desc here');
	assert.equal(records[0].seq, 'ACGTAC');
	assert.equal(records[1].id, 'b');
	assert.equal(records[1].seq, 'TTTT');
});

test('sanitizeRefId removes unsafe characters', () => {
	assert.equal(sanitizeRefId('NC_001/AB C'), 'NC_001-AB_C');
	assert.equal(sanitizeRefId(''), 'ref');
	assert.equal(sanitizeRefId('desc', 'seg1'), 'desc');
});

test('buildPanelFasta wraps sequences and keeps headers', () => {
	const fasta = buildPanelFasta([{ id: 'r1', description: 'seg DNA-A', seq: 'A'.repeat(80) }], 70);
	const lines = fasta.trimEnd().split('\n');
	assert.equal(lines[0], '>r1 seg DNA-A');
	assert.equal(lines[1].length, 70);
	assert.equal(lines[2].length, 10);
});

test('reverseComplement is IUPAC aware', () => {
	assert.equal(reverseComplement('ACGTN'), 'NACGT');
	assert.equal(reverseComplement('RYSWKM'), 'KMWSRY');
});

test('splitSamByRef keeps header and routes records by RNAME', () => {
	const sam = [
		'@HD\tVN:1.6\tSO:unsorted',
		'@SQ\tSN:ref1\tLN:10',
		'@SQ\tSN:ref2\tLN:8',
		'@PG\tID:minimap2\tPN:minimap2',
		samLine({ rname: 'ref1', pos: 1, cigar: '10M', seq: 'ACGTACGTAC' }),
		samLine({ qname: 'q2', rname: 'ref2', pos: 1, cigar: '8M', seq: 'AAAACCCC' }),
		samLine({ qname: 'q3', rname: 'other', pos: 1, cigar: '4M', seq: 'AAAA' }),
	].join('\n');

	const split = splitSamByRef(sam, ['ref1', 'ref2']);
	assert.equal(split.sq.get('ref1'), 10);
	assert.equal(split.sq.get('ref2'), 8);
	assert.equal(split.records.get('ref1').length, 1);
	assert.equal(split.records.get('ref2').length, 1);
	assert.equal(split.records.get('other'), undefined);

	const ref1Sam = buildRefSam(split.header, 'ref1', 10, split.records.get('ref1'));
	const sqLines = ref1Sam.split('\n').filter((l) => l.startsWith('@SQ'));
	assert.deepEqual(sqLines, ['@SQ\tSN:ref1\tLN:10']);
	assert.ok(ref1Sam.includes('@PG\tID:minimap2'));
});

test('scanSam counts matches, mismatches, depth and breadth', () => {
	const ref = 'ACGTACGTAC';
	const sam = [
		samLine({ qname: 'a', pos: 1, cigar: '10M', seq: 'ACGTACGTAC' }),
		samLine({ qname: 'b', pos: 1, cigar: '10M', seq: 'ACGTTCGTAC' }),
	].join('\n');
	const pileup = scanSam(sam, ref);
	assert.equal(pileup.nAlignments, 2);
	assert.equal(pileup.matches, 19);
	assert.equal(pileup.mismatches, 1);
	assert.equal(pileup.covered, 10);
	assert.equal(pileup.breadth, 100);
	assert.equal(pileup.meanDepth, 2);
	assert.equal(Number(pileup.identity.toFixed(2)), 95);

	const consensus = callConsensus(ref, pileup, { minSupport: 1, minFreq: 0.5 });
	assert.equal(consensus.sequence, 'ACGTNCGTAC');
	assert.equal(consensus.ambiguous, 1);
	assert.equal(consensus.called, 9);
});

test('consensus majority wins when support is not tied', () => {
	const ref = 'ACGTACGTAC';
	const sam = [
		samLine({ qname: 'a', cigar: '10M', seq: 'ACGTACGTAC' }),
		samLine({ qname: 'b', cigar: '10M', seq: 'ACGTACGTAC' }),
		samLine({ qname: 'c', cigar: '10M', seq: 'ACGTTCGTAC' }),
	].join('\n');
	const pileup = scanSam(sam, ref);
	const consensus = callConsensus(ref, pileup);
	assert.equal(consensus.sequence, ref);
	assert.equal(consensus.called, 10);
});

test('reverse-strand SAM SEQ is already reference-oriented', () => {
	const ref = 'ACGTACGTAC';
	// Per SAM spec, SEQ is stored reverse-complemented when 0x10 is set, so the
	// stored sequence already matches the forward reference.
	const sam = samLine({ flag: 16, cigar: '10M', seq: ref });
	const pileup = scanSam(sam, ref);
	assert.equal(pileup.matches, 10);
	assert.equal(Number(pileup.identity.toFixed(2)), 100);
});

test('deletion majority produces a gap and deletion coverage', () => {
	const ref = 'AAAAACCCCC';
	const sam = samLine({ cigar: '4M1D5M', seq: 'AAAACCCCC' });
	const pileup = scanSam(sam, ref);
	assert.equal(pileup.matches, 9);
	assert.equal(pileup.delBases, 1);
	assert.equal(pileup.covered, 10);
	assert.equal(pileup.span[4], 1);
	assert.equal(pileup.depth[4], 0);
	const consensus = callConsensus(ref, pileup);
	assert.equal(consensus.sequence, 'AAAACCCCC');
	assert.equal(consensus.gaps, 1);
});

test('insertions are counted but do not extend the consensus', () => {
	const ref = 'AAAAACCCCC';
	const sam = samLine({ cigar: '5M2I5M', seq: 'AAAAATTCCCCC' });
	const pileup = scanSam(sam, ref);
	assert.equal(pileup.matches, 10);
	assert.equal(pileup.insBases, 2);
	assert.equal(Number(pileup.identity.toFixed(2)), 83.33);
	const consensus = callConsensus(ref, pileup);
	assert.equal(consensus.sequence, ref);
});

test('ambiguous read bases are not counted as observations', () => {
	const ref = 'ACGT';
	const sam = samLine({ cigar: '4M', seq: 'ACNT' });
	const pileup = scanSam(sam, ref);
	assert.equal(pileup.ambiguousBases, 1);
	assert.equal(pileup.depth[2], 0);
	assert.equal(pileup.span[2], 1);
	const consensus = callConsensus(ref, pileup);
	assert.equal(consensus.sequence, 'ACNT');
});

test('unmapped and secondary alignments are skipped', () => {
	const ref = 'ACGTACGTAC';
	const sam = [
		samLine({ qname: 'unmapped', flag: 4, cigar: '10M', seq: ref }),
		samLine({ qname: 'secondary', flag: 256, cigar: '10M', seq: ref }),
		samLine({ qname: 'primary', cigar: '10M', seq: ref }),
	].join('\n');
	const pileup = scanSam(sam, ref);
	assert.equal(pileup.nAlignments, 1);
});

test('summarizeReference and TSV output are stable', () => {
	const ref = 'ACGTACGTAC';
	const sam = samLine({ cigar: '10M', seq: ref });
	const pileup = scanSam(sam, ref);
	const consensus = callConsensus(ref, pileup);
	const row = {
		...summarizeReference({ refId: 'r1', segment: 'DNA-A', refSeq: ref, pileup, consensus }),
		status: 'ok',
	};
	assert.equal(row.breadth_pct, 100);
	assert.equal(row.identity_pct, 100);
	const tsv = formatSummaryTsv([row]);
	const [header, values] = tsv.trimEnd().split('\n');
	assert.ok(header.startsWith('ref_id\tspecies\tsegment\tref_length'));
	assert.ok(values.startsWith('r1\t\tDNA-A\t10\t1\t10\t100'));
});

test('pickBestPerSegment prefers breadth then identity', () => {
	const rows = [
		{ ref_id: 'a', segment: 'S', breadth_pct: 90, identity_pct: 99 },
		{ ref_id: 'b', segment: 'S', breadth_pct: 95, identity_pct: 90 },
		{ ref_id: 'c', segment: 'L', breadth_pct: 50, identity_pct: 99 },
		{ ref_id: 'x', segment: 'M', breadth_pct: 0, identity_pct: 0 },
		{ ref_id: 'y', segment: 'M', breadth_pct: 0, identity_pct: 0 },
	];
	const best = pickBestPerSegment(rows);
	assert.equal(best.get('|S').ref_id, 'b');
	assert.equal(best.get('|L').ref_id, 'c');
	assert.equal(best.get('|M'), undefined);
});

test('splitSamByRef keepMultimapped mirrors MultiVirusConsensus', () => {
	const base = (qname, flag, mapq) => [qname, flag, 'ref1', 1, mapq, '4M', '*', 0, 0, 'ACGT', '*'].join('\t');
	const sam = [
		'@HD\tVN:1.6',
		'@SQ\tSN:ref1\tLN:4',
		base('primary', 0, 60),
		base('mapq0', 0, 0),
		base('secondary', 256, 60),
	].join('\n');
	assert.equal(splitSamByRef(sam, ['ref1'], { keepMultimapped: 'none' }).records.get('ref1').length, 2);
	assert.equal(splitSamByRef(sam, ['ref1'], { keepMultimapped: 'best' }).records.get('ref1').length, 2);
	assert.equal(splitSamByRef(sam, ['ref1'], { keepMultimapped: 'all' }).records.get('ref1').length, 3);
});

test('best reference is selected per virus and segment', () => {
	const rows = [
		{ ref_id: 'A1', species: 'Virus A', segment: 'S', breadth_pct: 90, identity_pct: 99 },
		{ ref_id: 'A2', species: 'Virus A', segment: 'S', breadth_pct: 95, identity_pct: 90 },
		{ ref_id: 'B1', species: 'Virus B', segment: 'S', breadth_pct: 80, identity_pct: 99 },
		{ ref_id: 'B2', species: 'Virus B', segment: 'S', breadth_pct: 70, identity_pct: 99 },
	];
	const best = pickBestPerSegment(rows);
	assert.equal(best.get('Virus A|S').ref_id, 'A2');
	assert.equal(best.get('Virus B|S').ref_id, 'B1');
});
