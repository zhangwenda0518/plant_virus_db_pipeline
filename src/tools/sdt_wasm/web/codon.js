/*
 * Codon-aware pairwise identity (nt + aa), compatible with BioAider's
 * "Sequence Identity Matrix -> Combination nt and aa (nt/aa)".
 *
 * Input must be a codon-aligned nucleotide alignment. For every pair:
 *   nt identity = (equal non-gap columns) / (equal non-gap + mismatching columns)
 *   aa identity = the same formula after translating each codon.
 * With "Condense gap", every gap column adds 1/3 of a difference instead of 1,
 * i.e. three consecutive gap columns count as one (BioAider's exact formula).
 *
 * The module is a classic script so the existing SDT page can load it without a
 * bundler. It also exports itself for Node unit tests.
 */
(function (root) {
	'use strict';

	// Standard code (NCBI table 1), 64 codons plus the all-gap codon.
	const STANDARD = {
		TTT: 'F', TTC: 'F', TTA: 'L', TTG: 'L', TCT: 'S', TCC: 'S', TCA: 'S', TCG: 'S',
		TAT: 'Y', TAC: 'Y', TAA: '*', TAG: '*', TGT: 'C', TGC: 'C', TGA: '*', TGG: 'W',
		CTT: 'L', CTC: 'L', CTA: 'L', CTG: 'L', CCT: 'P', CCC: 'P', CCA: 'P', CCG: 'P',
		CAT: 'H', CAC: 'H', CAA: 'Q', CAG: 'Q', CGT: 'R', CGC: 'R', CGA: 'R', CGG: 'R',
		ATT: 'I', ATC: 'I', ATA: 'I', ATG: 'M', ACT: 'T', ACC: 'T', ACA: 'T', ACG: 'T',
		AAT: 'N', AAC: 'N', AAA: 'K', AAG: 'K', AGT: 'S', AGC: 'S', AGA: 'R', AGG: 'R',
		GTT: 'V', GTC: 'V', GTA: 'V', GTG: 'V', GCT: 'A', GCC: 'A', GCA: 'A', GCG: 'A',
		GAT: 'D', GAC: 'D', GAA: 'E', GAG: 'E', GGT: 'G', GGC: 'G', GGA: 'G', GGG: 'G',
		'---': '-',
	};

	// NCBI tables used by BioAider, stored as differences from the standard code.
	// Extracted from BioAider v1.727 (custom_libraries/codon_trans.pyc).
	const OVERRIDES = {
		'2.The Vertebrate Mitochondrial Code': { ATA: 'M', AGA: '*', AGG: '*', TGA: 'W' },
		'3.The Yeast Mitochondrial Code': { ATA: 'M', CTA: 'T', CTC: 'T', CTG: 'T', CTT: 'T', TGA: 'W' },
		'4.The Mold, Protozoan,... and the Mycoplasma/Spiroplasma Code': { TGA: 'W' },
		'5.The Invertebrate Mitochondrial Code': { ATA: 'M', AGA: 'S', AGG: 'S', TGA: 'W' },
		'6.The Ciliate, Dasycladacean and Hexamita Nuclear Code': { TAA: 'Q', TAG: 'Q' },
		'9.The Echinoderm and Flatworm Mitochondrial Code': { AAA: 'N', AGA: 'S', AGG: 'S', TGA: 'W' },
		'10.The Euplotid Nuclear Code': { TGA: 'C' },
		'11.The Bacterial, Archaeal and Plant Plastid Code': {},
		'12.The Alternative Yeast Nuclear Code': { CTG: 'S' },
		'13.The Ascidian Mitochondrial Code': { ATA: 'M', AGA: 'G', AGG: 'G', TGA: 'W' },
		'14.The Alternative Flatworm Mitochondrial Code': { AAA: 'N', AGA: 'S', AGG: 'S', TAA: 'Y', TGA: 'W' },
		'16.Chlorophycean Mitochondrial Code': { TAG: 'L' },
		'21.Trematode Mitochondrial Code': { ATA: 'M', AAA: 'N', AGA: 'S', AGG: 'S', TGA: 'W' },
		'22.Scenedesmus obliquus Mitochondrial Code': { TCA: '*', TAG: 'L' },
		'23.Thraustochytrium Mitochondrial Code': { TTA: '*' },
		'24.Rhabdopleuridae Mitochondrial Code': { AGA: 'S', AGG: 'K', TGA: 'W' },
		'25.Candidate Division SR1 and Gracilibacteria Code': { TGA: 'G' },
		'26.Pachysolen tannophilus Nuclear Code': { CTG: 'A' },
		'27.Karyorelict Nuclear Code': { TAA: 'Q', TAG: 'Q' },
		'29.Mesodinium Nuclear Code': { TAA: 'Y', TAG: 'Y' },
		'30.Peritrich Nuclear Code': { TAA: 'E', TAG: 'E' },
		'31.Blastocrithidia Nuclear Code': { TGA: 'W' },
		'33.Cephalodiscidae Mitochondrial UAA-Tyr Code': { AGA: 'S', AGG: 'K', TAA: 'Y', TGA: 'W' },
	};

	const TABLE_LABELS = [
		'1.The Standard Code',
		'2.The Vertebrate Mitochondrial Code',
		'3.The Yeast Mitochondrial Code',
		'4.The Mold, Protozoan,... and the Mycoplasma/Spiroplasma Code',
		'5.The Invertebrate Mitochondrial Code',
		'6.The Ciliate, Dasycladacean and Hexamita Nuclear Code',
		'9.The Echinoderm and Flatworm Mitochondrial Code',
		'10.The Euplotid Nuclear Code',
		'11.The Bacterial, Archaeal and Plant Plastid Code',
		'12.The Alternative Yeast Nuclear Code',
		'13.The Ascidian Mitochondrial Code',
		'14.The Alternative Flatworm Mitochondrial Code',
		'16.Chlorophycean Mitochondrial Code',
		'21.Trematode Mitochondrial Code',
		'22.Scenedesmus obliquus Mitochondrial Code',
		'23.Thraustochytrium Mitochondrial Code',
		'24.Rhabdopleuridae Mitochondrial Code',
		'25.Candidate Division SR1 and Gracilibacteria Code',
		'26.Pachysolen tannophilus Nuclear Code',
		'27.Karyorelict Nuclear Code',
		'28.Condylostoma Nuclear Code',
		'29.Mesodinium Nuclear Code',
		'30.Peritrich Nuclear Code',
		'31.Blastocrithidia Nuclear Code',
		'33.Cephalodiscidae Mitochondrial UAA-Tyr Code',
	];

	const tableCache = new Map();

	function normalizeSequence(sequence) {
		return String(sequence == null ? '' : sequence)
			.toUpperCase()
			.replace(/U/g, 'T')
			.replace(/\s+/g, '');
	}

	function getTable(label) {
		const key = label || TABLE_LABELS[0];
		if (tableCache.has(key)) return tableCache.get(key);
		const table = Object.assign({}, STANDARD, OVERRIDES[key] || {});
		tableCache.set(key, table);
		return table;
	}

	function translateSequence(sequence, tableLabel) {
		const seq = normalizeSequence(sequence);
		const table = getTable(tableLabel);
		const amino = [];
		for (let i = 0; i < seq.length; i += 3) {
			const codon = seq.slice(i, i + 3);
			if (codon === '---') {
				amino.push('-');
			} else if (codon.length < 3 || codon.indexOf('-') !== -1) {
				// BioAider only has a table entry for the complete all-gap codon.
				// A partially gapped codon cannot be translated; use X (unknown).
				amino.push('X');
			} else {
				amino.push(Object.prototype.hasOwnProperty.call(table, codon) ? table[codon] : 'X');
			}
		}
		return amino.join('');
	}

	/*
	 * BioAider's seqIndetity: a pair of gap columns is ignored; a one-sided gap
	 * is a mismatch. Condense-gap subtracts 2/3 of every one-sided gap column
	 * from the denominator, so three gap columns count as one difference.
	 */
	function identityStats(a, b, condenseGap) {
		const left = String(a == null ? '' : a);
		const right = String(b == null ? '' : b);
		const length = Math.max(left.length, right.length);
		let match = 0;
		let mismatch = 0;
		let insertion = 0;
		for (let i = 0; i < length; i += 1) {
			const x = i < left.length ? left[i] : '-';
			const y = i < right.length ? right[i] : '-';
			if (x === y) {
				if (x !== '-') match += 1;
			} else {
				mismatch += 1;
				if (x === '-' || y === '-') insertion += 1;
			}
		}
		const denominator = match + mismatch - (condenseGap ? (2 * insertion) / 3 : 0);
		return {
			match,
			mismatch,
			insertion,
			denominator,
			identity: denominator > 0 ? match / denominator : 0,
		};
	}

	function identity(a, b, condenseGap) {
		return identityStats(a, b, condenseGap).identity;
	}

	function inspect(records) {
		const errors = [];
		const warnings = [];
		if (!Array.isArray(records) || records.length < 2) {
			errors.push('Need at least two sequences.');
			return { ok: false, errors, warnings, maxLength: 0 };
		}
		const seen = new Set();
		let maxLength = 0;
		let unequal = false;
		let badCharacters = false;
		for (let i = 0; i < records.length; i += 1) {
			const record = records[i] || {};
			const id = String(record.id == null ? '' : record.id).trim();
			if (!id) errors.push(`Sequence ${i + 1} has an empty ID.`);
			if (seen.has(id)) errors.push(`Duplicate sequence ID: ${id}`);
			seen.add(id);
			const seq = normalizeSequence(record.seq);
			if (!seq) {
				errors.push(`Sequence ${id || i + 1} is empty.`);
				continue;
			}
			if (!/^[A-Z.-]+$/.test(seq)) badCharacters = true;
			if (maxLength && seq.length !== maxLength) unequal = true;
			maxLength = Math.max(maxLength, seq.length);
		}
		if (maxLength > 0 && maxLength % 3 !== 0) {
			errors.push(`Alignment length is ${maxLength} nt, which is not a multiple of 3; codon translation would be out of frame.`);
		}
		if (unequal) {
			warnings.push('Sequences have different lengths; shorter sequences were padded with "-" (same as BioAider).');
		}
		if (badCharacters) {
			warnings.push('Sequences contain characters outside A-Z, ".", or "-"; unknown codons are translated as X.');
		}
		return { ok: errors.length === 0, errors, warnings, maxLength };
	}

	function prepare(records, options) {
		const opts = options || {};
		const report = inspect(records);
		if (!report.ok) {
			const error = new Error(report.errors[0]);
			error.details = report.errors;
			throw error;
		}
		const maxLength = report.maxLength;
		const prepared = records.map((record, index) => {
			let seq = normalizeSequence(record.seq);
			if (seq.length < maxLength) seq += '-'.repeat(maxLength - seq.length);
			return {
				id: String(record.id == null ? '' : record.id).trim(),
				index,
				seq,
				aa: translateSequence(seq, opts.table),
			};
		});
		return {
			records: prepared,
			maxLength,
			codonCount: maxLength / 3,
			warnings: report.warnings,
		};
	}

	function pairIdentities(left, right, options) {
		const opts = options || {};
		const condense = Boolean(opts.condenseGap);
		const nt = identity(left.seq, right.seq, condense);
		const aa = identity(left.aa, right.aa, false);
		return {
			nt,
			aa,
			ntStats: identityStats(left.seq, right.seq, condense),
			aaStats: identityStats(left.aa, right.aa, false),
		};
	}

	function computeMatrices(records, options, onProgress) {
		const prepared = prepare(records, options);
		const n = prepared.records.length;
		const ntMatrix = Array.from({ length: n }, () => new Array(n).fill(1));
		const aaMatrix = Array.from({ length: n }, () => new Array(n).fill(1));
		const pairs = [];
		let done = 0;
		const total = (n * (n - 1)) / 2;
		for (let i = 0; i < n; i += 1) {
			for (let j = i + 1; j < n; j += 1) {
				const value = pairIdentities(prepared.records[i], prepared.records[j], options);
				ntMatrix[i][j] = ntMatrix[j][i] = value.nt;
				aaMatrix[i][j] = aaMatrix[j][i] = value.aa;
				pairs.push({ i, j, nt: value.nt, aa: value.aa });
				done += 1;
				if (onProgress && (done % 200 === 0 || done === total)) onProgress(done, total);
			}
		}
		return {
			records: prepared.records,
			ntMatrix,
			aaMatrix,
			pairs,
			maxLength: prepared.maxLength,
			codonCount: prepared.codonCount,
			warnings: prepared.warnings,
		};
	}

	function formatPercent(value) {
		return (Number(value || 0) * 100).toFixed(2);
	}

	function formatPair(nt, aa) {
		return `${formatPercent(nt)}/${formatPercent(aa)}`;
	}

	const api = {
		STANDARD,
		OVERRIDES,
		TABLE_LABELS,
		DEFAULT_TABLE: TABLE_LABELS[0],
		normalizeSequence,
		getTable,
		translateSequence,
		identityStats,
		identity,
		inspect,
		prepare,
		pairIdentities,
		computeMatrices,
		formatPercent,
		formatPair,
	};

	root.CodonIdentity = api;
	if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
