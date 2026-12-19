/**
 * Plant-panel helpers for ViralWasm-Consensus (plant virus fork).
 *
 * Everything here is dependency-free and runs both in the browser and in Node,
 * so the consensus logic can be unit-tested without WebAssembly.
 *
 * Coordinate conventions follow the SAM spec:
 *  - POS is 1-based, CIGAR is left-to-right on the reference strand.
 *  - When FLAG & 0x10 is set, SEQ is already reverse-complemented, so walking
 *    SEQ in CIGAR order yields reference-oriented bases.
 */

const BASE_INDEX = { A: 0, C: 1, G: 2, T: 3 };
const INDEX_BASE = ['A', 'C', 'G', 'T'];
const COMPLEMENT = {
	A: 'T', C: 'G', G: 'C', T: 'A', U: 'A',
	R: 'Y', Y: 'R', S: 'S', W: 'W', K: 'M', M: 'K',
	B: 'V', V: 'B', D: 'H', H: 'D', N: 'N',
};

// Two-bit IUPAC lookup: bit 0=A, 1=C, 2=G, 3=T.
const IUPAC_CODES = {
	1: 'A', 2: 'C', 4: 'G', 8: 'T',
	3: 'M', 5: 'R', 9: 'W', 6: 'S', 10: 'Y', 12: 'K',
	7: 'V', 11: 'H', 13: 'D', 14: 'B', 15: 'N',
};

/** Reverse-complement a nucleotide string (IUPAC aware, case preserved loosely). */
export function reverseComplement(seq) {
	let out = '';
	for (let i = seq.length - 1; i >= 0; i--) {
		const base = seq[i].toUpperCase();
		out += COMPLEMENT[base] ?? 'N';
	}
	return out;
}

/**
 * Parse a (multi-)FASTA string.
 * @param {string} text
 * @returns {{id: string, description: string, seq: string}[]}
 */
export function parseFasta(text) {
	const records = [];
	let header = null;
	let chunks = [];
	const flush = () => {
		if (header === null) return;
		const seq = chunks.join('').replace(/[\s]+/g, '').toUpperCase();
		records.push({ id: header.id, description: header.description, seq });
	};
	for (const rawLine of String(text).split(/\r?\n/)) {
		const line = rawLine.trim();
		if (!line) continue;
		if (line.startsWith('>')) {
			flush();
			const body = line.slice(1).trim();
			const space = body.search(/\s/);
			header = space === -1
				? { id: body, description: '' }
				: { id: body.slice(0, space), description: body.slice(space + 1).trim() };
			chunks = [];
		} else if (header !== null) {
			chunks.push(line);
		}
	}
	flush();
	return records;
}

/** Make a FASTA header-safe identifier. */
export function sanitizeRefId(id, fallback = 'ref') {
	const cleaned = String(id || '')
		.replace(/[/\\?%*:|"<>]/g, '-')
		.replace(/\s+/g, '_')
		.replace(/^_+|_+$/g, '');
	return cleaned || fallback;
}

/**
 * Build a minimap2/ViralConsensus-ready multi-FASTA from panel entries.
 * @param {{id: string, seq: string, description?: string}[]} entries
 * @param {number} width
 */
export function buildPanelFasta(entries, width = 70) {
	const blocks = [];
	for (const entry of entries) {
		const header = entry.description ? `>${entry.id} ${entry.description}` : `>${entry.id}`;
		const seq = entry.seq.toUpperCase();
		const lines = [];
		for (let i = 0; i < seq.length; i += width) lines.push(seq.slice(i, i + width));
		blocks.push(`${header}\n${lines.join('\n')}`);
	}
	return blocks.join('\n') + '\n';
}

/** Wrap a single sequence for writing a per-reference FASTA. */
export function formatFastaRecord(id, seq, width = 70) {
	return buildPanelFasta([{ id, seq }], width);
}

/**
 * Split a SAM file by reference name in one pass.
 * @param {string} samText
 * @param {Iterable<string>} wantedRefs
 * @param {object} [options]
 * @param {'none'|'best'|'all'} [options.keepMultimapped='none'] mirroring MultiVirusConsensus:
 *   none = drop unmapped / MAPQ 0, best = drop secondary, all = keep everything.
 * @returns {{header: string[], sq: Map<string, number>, records: Map<string, string[]>}}
 */
export function splitSamByRef(samText, wantedRefs, options = {}) {
	const { keepMultimapped = 'none' } = options;
	const wanted = wantedRefs instanceof Set ? wantedRefs : new Set(wantedRefs);
	const header = [];
	const sq = new Map();
	const records = new Map();
	for (const ref of wanted) records.set(ref, []);
	for (const line of String(samText).split(/\r?\n/)) {
		if (!line) continue;
		if (line[0] === '@') {
			header.push(line);
			if (line.startsWith('@SQ')) {
				const fields = line.split('\t');
				let name = null;
				let len = null;
				for (const f of fields) {
					if (f.startsWith('SN:')) name = f.slice(3);
					else if (f.startsWith('LN:')) len = Number(f.slice(3));
				}
				if (name !== null && Number.isFinite(len)) sq.set(name, len);
			}
			continue;
		}
		const fields = line.split('\t');
		if (fields.length < 11) continue;
		const flag = Number(fields[1]);
		const mapq = Number(fields[4]);
		if (keepMultimapped === 'none' && ((flag & 0x4) || !(mapq >= 1))) continue;
		if (keepMultimapped === 'best' && (flag & 0x100)) continue;
		const rname = fields[2];
		const bucket = records.get(rname);
		if (bucket) bucket.push(line);
	}
	return { header, sq, records };
}

/** Build a minimal SAM header containing exactly one @SQ record. */
export function makeSamHeader(refId, refLen, sourceHeader = []) {
	const lines = [];
	const hd = sourceHeader.find((l) => l.startsWith('@HD'));
	lines.push(hd || '@HD\tVN:1.6\tSO:unsorted');
	for (const line of sourceHeader) {
		if (line.startsWith('@PG')) lines.push(line);
	}
	lines.push(`@SQ\tSN:${refId}\tLN:${refLen}`);
	return lines.join('\n') + '\n';
}

/** Reassemble a per-reference SAM text. */
export function buildRefSam(headerLines, refId, refLen, records) {
	return makeSamHeader(refId, refLen, headerLines) + records.join('\n') + (records.length ? '\n' : '');
}

/** Parse a CIGAR string into [op, length] pairs. */
export function parseCigar(cigar) {
	const ops = [];
	const re = /(\d+)([MIDNSHP=X])/g;
	let match;
	while ((match = re.exec(cigar)) !== null) {
		ops.push([match[2], Number(match[1])]);
	}
	return ops;
}

/**
 * Walk SAM alignments against one reference and build a pileup.
 *
 * - depth[i] counts base observations (M/=/X) at reference position i
 * - span[i] counts alignments that cover i (including deletions)
 * - del[i] counts deletion observations
 * - bases[k][i] counts A/C/G/T observations
 *
 * @param {string} samText per-reference SAM text (header lines are ignored)
 * @param {string} refSeq reference sequence
 * @param {object} [options]
 * @param {boolean} [options.collectBases=true]
 * @param {boolean} [options.includeSupplementary=false]
 * @param {boolean} [options.includeSecondary=false]
 * @param {boolean} [options.includeDuplicates=true]
 */
export function scanSam(samText, refSeq, options = {}) {
	const {
		collectBases = true,
		includeSupplementary = false,
		includeSecondary = false,
		includeDuplicates = true,
	} = options;
	const refLen = refSeq.length;
	const refUpper = refSeq.toUpperCase();
	const depth = new Uint32Array(refLen);
	const span = new Uint32Array(refLen);
	const del = new Uint32Array(refLen);
	const bases = collectBases
		? [new Uint32Array(refLen), new Uint32Array(refLen), new Uint32Array(refLen), new Uint32Array(refLen)]
		: null;

	let nAlignments = 0;
	let matches = 0;
	let mismatches = 0;
	let ambiguousBases = 0;
	let insBases = 0;
	let delBases = 0;
	let clipBases = 0;

	for (const line of String(samText).split(/\r?\n/)) {
		if (!line || line[0] === '@') continue;
		const fields = line.split('\t');
		if (fields.length < 11) continue;
		const flag = Number(fields[1]);
		if (flag & 0x4) continue;
		if (!includeSecondary && (flag & 0x100)) continue;
		if (!includeSupplementary && (flag & 0x800)) continue;
		if (!includeDuplicates && (flag & 0x400)) continue;
		const pos = Number(fields[3]);
		if (!Number.isFinite(pos) || pos < 1) continue;
		const cigar = fields[5];
		if (!cigar || cigar === '*') continue;
		let seq = fields[9];
		if (!seq || seq === '*') seq = '';
		// SAM stores SEQ already oriented to the reference strand (reverse-complemented
		// when 0x10 is set), so no additional flip is needed here.

		const ops = parseCigar(cigar);
		let refPos = pos - 1;
		let seqPos = 0;
		let touched = false;

		for (const [op, len] of ops) {
			if (op === 'M' || op === '=' || op === 'X') {
				for (let k = 0; k < len; k++, refPos++, seqPos++) {
					if (refPos < 0 || refPos >= refLen) continue;
					span[refPos] += 1;
					touched = true;
					const base = seqPos < seq.length ? seq[seqPos].toUpperCase() : 'N';
					const idx = BASE_INDEX[base];
					if (idx === undefined) {
						ambiguousBases += 1;
						continue;
					}
					depth[refPos] += 1;
					if (bases) bases[idx][refPos] += 1;
					if (op === 'X') {
						mismatches += 1;
					} else if (op === '=') {
						matches += 1;
					} else if (base === refUpper[refPos]) {
						matches += 1;
					} else {
						mismatches += 1;
					}
				}
			} else if (op === 'I') {
				insBases += len;
				seqPos += len;
			} else if (op === 'D') {
				for (let k = 0; k < len; k++, refPos++) {
					if (refPos < 0 || refPos >= refLen) continue;
					span[refPos] += 1;
					del[refPos] += 1;
					touched = true;
				}
				delBases += len;
			} else if (op === 'N') {
				refPos += len;
			} else if (op === 'S') {
				clipBases += len;
				seqPos += len;
			}
			// H and P consume neither reference nor query.
		}
		if (touched) nAlignments += 1;
	}

	let covered = 0;
	let depthSum = 0;
	for (let i = 0; i < refLen; i++) {
		if (span[i] > 0) {
			covered += 1;
			depthSum += span[i];
		}
	}
	const aligned = matches + mismatches + insBases + delBases;
	return {
		refLength: refLen,
		nAlignments,
		depth,
		span,
		del,
		bases,
		matches,
		mismatches,
		ambiguousBases,
		insBases,
		delBases,
		clipBases,
		covered,
		meanDepth: refLen ? depthSum / refLen : 0,
		meanDepthCovered: covered ? depthSum / covered : 0,
		breadth: refLen ? (covered / refLen) * 100 : 0,
		identity: aligned ? (matches / aligned) * 100 : 0,
	};
}

/**
 * Call a consensus sequence from a pileup (used for contig input).
 *
 * @param {string} refSeq
 * @param {ReturnType<typeof scanSam>} pileup
 * @param {object} [options]
 * @param {number} [options.minSupport=1] minimum supporting observations
 * @param {number} [options.minFreq=0.5] minimum allele frequency
 * @param {string} [options.ambig='N'] symbol for uncalled bases
 * @param {boolean} [options.iupac=false] emit IUPAC codes instead of N on ties
 * @param {boolean} [options.callDeletions=true] drop bases with a deletion majority
 */
export function callConsensus(refSeq, pileup, options = {}) {
	const {
		minSupport = 1,
		minFreq = 0.5,
		ambig = 'N',
		iupac = false,
		callDeletions = true,
	} = options;
	const length = refSeq.length;
	const out = [];
	let called = 0;
	let ambiguous = 0;
	let gaps = 0;

	for (let i = 0; i < length; i++) {
		const delCount = pileup.del[i];
		let total = 0;
		const counts = [0, 0, 0, 0];
		if (pileup.bases) {
			for (let k = 0; k < 4; k++) {
				counts[k] = pileup.bases[k][i];
				total += counts[k];
			}
		} else {
			total = pileup.depth[i];
		}

		// Deletion majority: omit the reference base.
		if (callDeletions && delCount > 0 && delCount >= minSupport &&
			delCount > total && delCount / (delCount + total) >= minFreq) {
			gaps += 1;
			continue;
		}

		if (total < minSupport || total === 0) {
			out.push(ambig);
			ambiguous += 1;
			continue;
		}

		let maxCount = -1;
		let secondCount = -1;
		let maxIdx = -1;
		for (let k = 0; k < 4; k++) {
			if (counts[k] > maxCount) {
				secondCount = maxCount;
				maxCount = counts[k];
				maxIdx = k;
			} else if (counts[k] > secondCount) {
				secondCount = counts[k];
			}
		}

		if (maxCount / total < minFreq) {
			out.push(ambig);
			ambiguous += 1;
			continue;
		}

		const tie = secondCount > 0 && secondCount === maxCount;
		if (tie) {
			if (iupac) {
				let mask = 0;
				const limit = total * minFreq;
				for (let k = 0; k < 4; k++) {
					if (counts[k] >= Math.max(1, limit)) mask |= 1 << k;
				}
				out.push(IUPAC_CODES[mask] || ambig);
			} else {
				out.push(ambig);
			}
			ambiguous += 1;
			continue;
		}

		out.push(INDEX_BASE[maxIdx]);
		called += 1;
	}

	const sequence = out.join('');
	return {
		sequence,
		length: sequence.length,
		refLength: length,
		called,
		ambiguous,
		gaps,
	};
}

/** Compute identity/breadth/consensus metrics for one panel reference. */
export function summarizeReference({ refId, species = '', segment, refSeq, pileup, consensus, minDepth = 0 }) {
	let depthGe = 0;
	for (let i = 0; i < refSeq.length; i++) {
		if (pileup.depth[i] >= minDepth) depthGe += 1;
	}
	return {
		ref_id: refId,
		species,
		segment: segment || 'NA',
		ref_length: refSeq.length,
		alignments: pileup.nAlignments,
		covered_bases: pileup.covered,
		breadth_pct: Number(pileup.breadth.toFixed(2)),
		mean_depth: Number(pileup.meanDepth.toFixed(2)),
		depth_ge_pct: refSeq.length ? Number(((depthGe / refSeq.length) * 100).toFixed(2)) : 0,
		mean_depth_covered: Number(pileup.meanDepthCovered.toFixed(2)),
		identity_pct: Number(pileup.identity.toFixed(2)),
		inserted_bases: pileup.insBases,
		deleted_bases: pileup.delBases,
		consensus_length: consensus ? consensus.length : 0,
		consensus_n_pct: consensus && consensus.length
			? Number(((consensus.ambiguous / consensus.length) * 100).toFixed(2))
			: 0,
	};
}

/**
 * Build a compact depth profile and exact low-depth gap intervals for one
 * reference. Used by the interactive coverage chart / gap list in the UI.
 *
 * @param {object} pileup result of scanSam (uses pileup.depth)
 * @param {string} refSeq reference sequence
 * @param {object} [options]
 * @param {number} [options.threshold=0] low-depth threshold (min depth / min support)
 * @param {number} [options.bins=480] maximum number of profile bins
 * @param {string|null} [options.consensus=null] full consensus sequence for ambiguous regions
 */
export function buildCoverageProfile(pileup, refSeq, options = {}) {
	const { threshold = 0, bins = 480, consensus = null } = options;
	const length = refSeq ? refSeq.length : 0;
	const depth = pileup && pileup.depth ? pileup.depth : [];
	const binCount = Math.max(1, Math.min(bins, length || 1));
	const profile = new Array(binCount).fill(0);
	if (length > 0) {
		for (let b = 0; b < binCount; b++) {
			const start = Math.floor((b * length) / binCount);
			const end = Math.max(start + 1, Math.floor(((b + 1) * length) / binCount));
			let sum = 0;
			let count = 0;
			for (let i = start; i < end && i < length; i++) {
				sum += Number(depth[i] || 0);
				count += 1;
			}
			profile[b] = count ? Math.round((sum / count) * 10) / 10 : 0;
		}
	}

	const gaps = [];
	let gapStart = null;
	let gapCount = 0;
	let gapBases = 0;
	for (let i = 0; i <= length; i++) {
		const low = i < length && Number(depth[i] || 0) < threshold;
		if (low) {
			if (gapStart === null) gapStart = i;
		} else if (gapStart !== null) {
			const region = { start: gapStart + 1, end: i, length: i - gapStart };
			gapCount += 1;
			gapBases += region.length;
			if (gaps.length < 500) gaps.push(region);
			gapStart = null;
		}
	}

	const consensusGaps = [];
	let cStart = null;
	let consensusGapCount = 0;
	let consensusGapBases = 0;
	if (consensus) {
		for (let i = 0; i <= consensus.length; i++) {
			const uncalled = i < consensus.length && !/[ACGT]/i.test(consensus[i]);
			if (uncalled) {
				if (cStart === null) cStart = i;
			} else if (cStart !== null) {
				const region = { start: cStart + 1, end: i, length: i - cStart };
				consensusGapCount += 1;
				consensusGapBases += region.length;
				if (consensusGaps.length < 500) consensusGaps.push(region);
				cStart = null;
			}
		}
	}

	return {
		bins: binCount,
		bin_bp: length ? Number((length / binCount).toFixed(2)) : 0,
		profile,
		threshold: Number(threshold) || 0,
		max_depth: profile.reduce((max, value) => Math.max(max, value), 0),
		gaps,
		gap_count: gapCount,
		gap_bases: gapBases,
		consensus_gaps: consensusGaps,
		consensus_gap_count: consensusGapCount,
		consensus_gap_bases: consensusGapBases,
	};
}

export const SUMMARY_COLUMNS = [
	'ref_id', 'species', 'segment', 'ref_length', 'alignments', 'covered_bases', 'breadth_pct',
	'mean_depth', 'depth_ge_pct', 'mean_depth_covered', 'identity_pct', 'inserted_bases',
	'deleted_bases', 'consensus_length', 'consensus_n_pct', 'status', 'best_for_segment', 'likely_exists',
];

/** Serialize summary rows as TSV. */
export function formatSummaryTsv(rows, columns = SUMMARY_COLUMNS) {
	const header = columns.join('\t');
	const lines = rows.map((row) => columns.map((col) => row[col] ?? '').join('\t'));
	return `${header}\n${lines.join('\n')}\n`;
}

/** Pick the best reference per virus+segment: breadth first, then identity. */
export function pickBestPerSegment(rows) {
	const best = new Map();
	for (const row of rows) {
		// A reference with zero coverage is never "best", even when every candidate
		// in the segment has no alignment.
		if (!(row.breadth_pct > 0)) continue;
		const key = `${row.species || ''}|${row.segment || 'NA'}`;
		const prev = best.get(key);
		if (!prev ||
			row.breadth_pct > prev.breadth_pct ||
			(row.breadth_pct === prev.breadth_pct && row.identity_pct > prev.identity_pct)) {
			best.set(key, row);
		}
	}
	return best;
}
