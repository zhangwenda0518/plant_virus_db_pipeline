import test from 'node:test';
import assert from 'node:assert/strict';

import { buildCoverageProfile } from '../src/plantPanel.js';

test('buildCoverageProfile averages bins and reports low-depth gap intervals', () => {
	const depth = new Array(1000).fill(0);
	for (let i = 0; i < 100; i++) depth[i] = 12;
	for (let i = 100; i < 300; i++) depth[i] = 5;
	for (let i = 300; i < 1000; i++) depth[i] = 20;
	const pileup = { depth };
	const cov = buildCoverageProfile(pileup, 'A'.repeat(1000), { threshold: 10, bins: 100 });
	assert.equal(cov.bins, 100);
	assert.equal(cov.bin_bp, 10);
	assert.equal(cov.profile.length, 100);
	assert.equal(cov.profile[0], 12);
	assert.equal(cov.profile[15], 5);
	assert.equal(cov.profile[50], 20);
	assert.equal(cov.threshold, 10);
	assert.equal(cov.max_depth, 20);
	assert.equal(cov.gap_count, 1);
	assert.equal(cov.gap_bases, 200);
	assert.deepEqual(cov.gaps, [{ start: 101, end: 300, length: 200 }]);
});

test('buildCoverageProfile reports no gaps when every base meets the threshold', () => {
	const cov = buildCoverageProfile({ depth: new Array(120).fill(30) }, 'A'.repeat(120), { threshold: 10, bins: 40 });
	assert.equal(cov.gap_count, 0);
	assert.equal(cov.gap_bases, 0);
	assert.deepEqual(cov.gaps, []);
	assert.equal(cov.profile.every((value) => value === 30), true);
});

test('buildCoverageProfile flags whole-reference gaps and consensus ambiguities', () => {
	const cov = buildCoverageProfile(
		{ depth: new Array(60).fill(0) },
		'A'.repeat(60),
		{ threshold: 10, bins: 30, consensus: 'ACGTNNNNNRYACGT' },
	);
	assert.equal(cov.profile.every((value) => value === 0), true);
	assert.equal(cov.gap_count, 1);
	assert.equal(cov.gap_bases, 60);
	assert.deepEqual(cov.gaps, [{ start: 1, end: 60, length: 60 }]);
	// NNNNNRY is one contiguous ambiguous run (1-based 5-11, 7 bases)
	assert.equal(cov.consensus_gap_count, 1);
	assert.equal(cov.consensus_gap_bases, 7);
	assert.deepEqual(cov.consensus_gaps, [
		{ start: 5, end: 11, length: 7 },
	]);
});
