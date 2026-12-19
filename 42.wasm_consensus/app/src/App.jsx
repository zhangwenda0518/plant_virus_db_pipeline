// TODO: PWA? 
import React, { Component } from 'react'
import { marked } from 'marked';
import { TarWriter } from '@gera2ld/tarjs';
import { BlobWriter, ZipWriter } from "@zip.js/zip.js";
import * as Pako from "pako";

import 'bootstrap/dist/css/bootstrap.min.css';
import "bootstrap-icons/font/bootstrap-icons.css";


import {
	VIRAL_CONSENSUS_VERSION,
	MINIMAP2_VERSION,
	FASTP_VERSION,
	OFFLINE_INSTRUCTIONS,
	OFFLINE_INSTRUCTIONS_KEYWORDS_START,
	OFFLINE_INSTRUCTIONS_KEYWORDS_END,
	REF_GENOMES_DIR,
	REF_GENOME_REPO_STRUCTURE_LINK,
	CLEAR_LOG,
	OUTPUT_ID,
	GET_TIME_WITH_MILLISECONDS,
	EXAMPLE_INPUT_FILE,
	DEFAULT_INPUT_BAM_FILE_NAME,
	DEFAULT_INPUT_SAM_FILE_NAME,
	TEMP_FASTP_INPUT,
	TEMP_FASTP_OUTPUT,
	TRIMMED_SEQUENCES_FILE_NAME,
	EXAMPLE_REF,
	BIOWASM_WORKING_DIR,
	DEFAULT_REF_FILE_NAME,
	DEFAULT_PRIMER_FILE_NAME,
	ARE_FASTQ,
	IS_GZIP,
	INPUT_IS_NONNEG_INTEGER,
	INSERTION_COUNTS_FILE_NAME,
	POSITION_COUNTS_FILE_NAME,
	CONSENSUS_FILE_NAME,
	DEFAULT_INPUT_STATE,
	ERROR_MSG,
	SEQUENCES_FILE_NAME,
	REF_PANEL_INDEX,
	REF_PANEL_SHARD_DIR,
	EXAMPLE_INDEX,
	PANEL_FASTA_FILE_NAME,
	PANEL_SAM_FILE_NAME,
	PANEL_SUMMARY_FILE_NAME,
	PANEL_CONSENSUS_FILE_NAME,
	CONTIG_SEQUENCES_FILE_NAME
} from './constants'

import {
	parseFasta,
	buildPanelFasta,
	formatFastaRecord,
	splitSamByRef,
	buildRefSam,
	scanSam,
	callConsensus,
	buildCoverageProfile,
	summarizeReference,
	formatSummaryTsv,
	pickBestPerSegment,
	sanitizeRefId
} from './plantPanel'

import './App.scss'

import loading from './assets/loading.png'

const COV_W = 1000;
const COV_H = 236;
const COV_PAD = { l: 48, r: 16, t: 16, b: 28 };

function niceCeil(value) {
	const v = Number(value);
	if (!Number.isFinite(v) || v <= 0) return 1;
	const exp = Math.pow(10, Math.floor(Math.log10(v)));
	const f = v / exp;
	let nf;
	if (f <= 1) nf = 1;
	else if (f <= 2) nf = 2;
	else if (f <= 5) nf = 5;
	else nf = 10;
	return nf * exp;
}

function fmtInt(value) {
	const n = Number(value);
	return Number.isFinite(n) ? Math.round(n).toLocaleString('en-US') : '0';
}

/** SVG geometry for the coverage depth profile + gap bands of one reference. */
function buildCoverageGeometry(row) {
	const cov = row && row.coverage;
	const profile = cov && Array.isArray(cov.profile) && cov.profile.length ? cov.profile : [0];
	const refLen = Math.max(1, Number(row && row.ref_length) || profile.length);
	const threshold = Number(cov && cov.threshold != null ? cov.threshold : 0);
	const maxDepth = Math.max(threshold, ...profile, 1);
	const yMax = niceCeil(maxDepth * 1.12);
	const plotW = COV_W - COV_PAD.l - COV_PAD.r;
	const plotH = COV_H - COV_PAD.t - COV_PAD.b;
	const baseY = COV_PAD.t + plotH;
	const xForIndex = (i) => COV_PAD.l + (profile.length <= 1 ? plotW / 2 : (i / (profile.length - 1)) * plotW);
	const yForValue = (v) => COV_PAD.t + (1 - Math.min(Number(v) || 0, yMax) / yMax) * plotH;
	const pts = profile.map((v, i) => `${xForIndex(i).toFixed(1)},${yForValue(v).toFixed(1)}`);
	const linePath = `M ${pts.join(' L ')}`;
	const areaPath = `${linePath} L ${xForIndex(profile.length - 1).toFixed(1)},${baseY} L ${xForIndex(0).toFixed(1)},${baseY} Z`;
	const toRects = (regions) => (regions || []).slice(0, 250).map((region) => {
		const x1 = COV_PAD.l + ((Math.max(1, region.start) - 1) / refLen) * plotW;
		const x2 = COV_PAD.l + (Math.min(refLen, region.end) / refLen) * plotW;
		return { x: x1, w: Math.max(1.5, x2 - x1), key: `${region.start}-${region.end}` };
	});
	const xTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => ({
		x: COV_PAD.l + f * plotW,
		label: fmtInt(Math.round(refLen * f)),
	}));
	const yTicks = [0, 0.5, 1].map((f) => ({
		y: yForValue(yMax * f),
		label: fmtInt(Math.round(yMax * f)),
	}));
	return {
		profile, refLen, threshold, yMax, plotW, plotH, baseY,
		xForIndex, yForValue, linePath, areaPath,
		gapRects: toRects(cov && cov.gaps),
		consensusRects: toRects(cov && cov.consensus_gaps),
		xTicks, yTicks,
		thresholdY: threshold > 0 ? yForValue(threshold) : null,
	};
}

const coverageRowKey = (row) => `${row.ref_id}|${row.segment || 'NA'}`;

function CoverageChart({ row }) {
	const [hover, setHover] = React.useState(null);
	const svgRef = React.useRef(null);
	const geom = buildCoverageGeometry(row);
	const cov = row && row.coverage;
	const profile = geom.profile;

	const handleMove = (event) => {
		if (!profile.length) return;
		const rect = event.currentTarget.getBoundingClientRect();
		if (!rect.width) return;
		const svgX = ((event.clientX - rect.left) / rect.width) * COV_W;
		const rel = Math.min(1, Math.max(0, (svgX - COV_PAD.l) / geom.plotW));
		const bin = Math.min(profile.length - 1, Math.max(0, Math.round(rel * (profile.length - 1))));
		setHover((prev) => (prev && prev.bin === bin ? prev : { bin }));
	};

	let covTooltip = null;
	if (hover) {
		const n = profile.length;
		const bin = Math.min(n - 1, Math.max(0, hover.bin));
		const bpStart = n ? Math.floor((bin * geom.refLen) / n) + 1 : 1;
		const bpEnd = n ? Math.max(bpStart, Math.floor(((bin + 1) * geom.refLen) / n)) : geom.refLen;
		const depthVal = profile[bin] || 0;
		const xPct = (geom.xForIndex(bin) / COV_W) * 100;
		covTooltip = {
			left: Math.min(86, Math.max(14, xPct)),
			x: geom.xForIndex(bin),
			y: geom.yForValue(depthVal),
			bpStart, bpEnd, depth: depthVal,
			below: depthVal < geom.threshold,
		};
	}

	const chartBaseName = () => {
		const raw = `${row.ref_id || 'reference'}${row.segment ? '_' + row.segment : ''}`;
		return 'coverage_' + raw.replace(/[^A-Za-z0-9_.-]+/g, '_');
	};

	const exportSvgMarkup = () => {
		const svg = svgRef.current;
		if (!svg) return null;
		const clone = svg.cloneNode(true);
		clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
		clone.setAttribute('width', String(COV_W));
		clone.setAttribute('height', String(COV_H));
		const st = document.createElementNS('http://www.w3.org/2000/svg', 'style');
		st.textContent = '.pvdb-cov-axis{font-size:10px;fill:#5b6b7a;font-family:system-ui,sans-serif}';
		clone.insertBefore(st, clone.firstChild);
		return new XMLSerializer().serializeToString(clone);
	};

	const downloadBlob = (name, blob) => {
		const url = URL.createObjectURL(blob);
		const a = document.createElement('a');
		a.href = url;
		a.download = name;
		document.body.appendChild(a);
		a.click();
		document.body.removeChild(a);
		setTimeout(() => URL.revokeObjectURL(url), 2000);
	};

	const exportCoverageSvg = () => {
		const markup = exportSvgMarkup();
		if (!markup) return;
		downloadBlob(chartBaseName() + '.svg', new Blob([markup], { type: 'image/svg+xml;charset=utf-8' }));
	};

	const exportCoveragePng = () => {
		const markup = exportSvgMarkup();
		if (!markup) return;
		const svgBlob = new Blob([markup], { type: 'image/svg+xml;charset=utf-8' });
		const url = URL.createObjectURL(svgBlob);
		const img = new Image();
		img.onload = () => {
			const scale = 2;
			const canvas = document.createElement('canvas');
			canvas.width = COV_W * scale;
			canvas.height = COV_H * scale;
			const ctx = canvas.getContext('2d');
			ctx.fillStyle = '#ffffff';
			ctx.fillRect(0, 0, canvas.width, canvas.height);
			ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
			URL.revokeObjectURL(url);
			canvas.toBlob((blob) => { if (blob) downloadBlob(chartBaseName() + '.png', blob); }, 'image/png');
		};
		img.onerror = () => URL.revokeObjectURL(url);
		img.src = url;
	};

	return (
		<div className="pvdb-cov-chart">
			<div className="pvdb-cov-legend">
				<span><i className="swatch depth"></i><span>Depth</span></span>
				<span><i className="swatch gap"></i><span>Low-coverage gap</span> (&lt;{geom.threshold}×)</span>
				{geom.thresholdY != null && <span><i className="swatch threshold"></i><span>Threshold</span> {geom.threshold}×</span>}
				{cov && cov.consensus_gap_bases > 0 && <span><i className="swatch ambiguous"></i><span>Ambiguous</span></span>}
				<button type="button" className="btn btn-sm btn-outline-secondary" onClick={exportCoverageSvg} title="Download this coverage chart as vector SVG">Download SVG</button>
				<button type="button" className="btn btn-sm btn-outline-secondary" onClick={exportCoveragePng} title="Download this coverage chart as PNG (2x)">Download PNG</button>
			</div>
			<div className="pvdb-cov-scroll">
				<svg
					ref={svgRef}
					viewBox={`0 0 ${COV_W} ${COV_H}`}
					role="img"
					aria-label={`Coverage depth across ${row.ref_id}`}
					onMouseMove={handleMove}
					onMouseLeave={() => setHover(null)}
				>
					<defs>
						<linearGradient id="pvdbCovGrad" x1="0" y1="0" x2="0" y2="1">
							<stop offset="0%" stopColor="#1a5276" stopOpacity="0.35" />
							<stop offset="100%" stopColor="#2c6e49" stopOpacity="0.08" />
						</linearGradient>
					</defs>
					{geom.yTicks.map((tick) => (
						<g key={`y-${tick.y}`}>
							<line x1={COV_PAD.l} x2={COV_W - COV_PAD.r} y1={tick.y} y2={tick.y} stroke="#e6edf3" strokeWidth="1" />
							<text x={COV_PAD.l - 8} y={tick.y + 3} textAnchor="end" className="pvdb-cov-axis">{tick.label}</text>
						</g>
					))}
					{geom.gapRects.map((rect) => (
						<rect key={`gap-${rect.key}`} x={rect.x} y={COV_PAD.t} width={rect.w} height={geom.plotH} fill="#b3402e" opacity="0.13" />
					))}
					<path d={geom.areaPath} fill="url(#pvdbCovGrad)" />
					<path d={geom.linePath} fill="none" stroke="#1a5276" strokeWidth="1.6" strokeLinejoin="round" />
					{geom.thresholdY != null &&
						<line x1={COV_PAD.l} x2={COV_W - COV_PAD.r} y1={geom.thresholdY} y2={geom.thresholdY} stroke="#d97706" strokeWidth="1.2" strokeDasharray="5 4" />}
					{geom.consensusRects.map((rect) => (
						<rect key={`cons-${rect.key}`} x={rect.x} y={geom.baseY + 5} width={rect.w} height={4} rx="1" fill="#e67e22" opacity="0.85" />
					))}
					<line x1={COV_PAD.l} x2={COV_W - COV_PAD.r} y1={geom.baseY} y2={geom.baseY} stroke="#cfdae2" strokeWidth="1" />
					{geom.xTicks.map((tick) => (
						<g key={`x-${tick.x}`}>
							<line x1={tick.x} x2={tick.x} y1={geom.baseY} y2={geom.baseY + 4} stroke="#cfdae2" strokeWidth="1" />
							<text x={tick.x} y={COV_H - 10} textAnchor="middle" className="pvdb-cov-axis">{tick.label}</text>
						</g>
					))}
					{covTooltip &&
						<g>
							<line x1={covTooltip.x} x2={covTooltip.x} y1={COV_PAD.t} y2={geom.baseY} stroke="#1a5276" strokeWidth="1" strokeDasharray="3 3" opacity="0.6" />
							<circle cx={covTooltip.x} cy={covTooltip.y} r="3.2" fill="#1a5276" stroke="#fff" strokeWidth="1.2" />
						</g>}
				</svg>
			</div>
			{covTooltip &&
				<div className="pvdb-cov-tooltip" style={{ left: `${covTooltip.left}%` }} data-testid="coverage-tooltip">
					<strong>{fmtInt(covTooltip.bpStart)}–{fmtInt(covTooltip.bpEnd)} bp</strong>
					<span><span>depth</span> {covTooltip.depth}×</span>
					{covTooltip.below
						? <span className="pvdb-cov-tooltip-warn"><span>below threshold</span> ({geom.threshold}×)</span>
						: <span className="pvdb-cov-tooltip-ok"><span>≥ threshold</span> ({geom.threshold}×)</span>}
				</div>}
		</div>
	);
}


export class App extends Component {
	constructor(props) {
		super(props)

		this.state = {
			expandedContainer: undefined,
			consoleOpen: false,
			additionalArgsOpen: false,
			showOfflineInstructions: false,
			offlineInstructions: undefined,
			outputAutoscroll: true,

			refGenomes: undefined,

			exampleInputFile: undefined,

			fastpCompressionLevelDefault: 9,
			trimFront1Default: 0,
			trimTail1Default: 0,
			primerOffsetDefault: 0,
			minBaseQualityDefault: 20,
			minDepthDefault: 10,
			minFreqDefault: 0,
			ambigSymbolDefault: 'N',

			...DEFAULT_INPUT_STATE,

			// ------- Biowasm & output states -------
			CLI: undefined,
			done: false,
			errorMessage: undefined,
			timeElapsed: undefined,
			consensusFiles: undefined,
			posCountsFiles: undefined,
			insCountsFiles: undefined,
			trimmedOutputFiles: undefined,
			alignedOutputFiles: undefined,
			loading: false,
			inputChanged: false,
			compressSingle: false,
			downloadZip: false,
			summaryFiles: undefined,
			combinedConsensusFiles: undefined,
			panelRows: undefined,
			coverageRefId: undefined,
			panelLoading: false,
			refPanelError: undefined,
			exampleLoading: false,
			exampleKind: undefined,
			exampleError: undefined,
		}
	}

	async componentDidMount() {
		this.preventNumberInputScrolling();
		this.fetchOfflineInstructions();
		this.addOfflineInstructionsListener();

		// Load the wasm tools without blocking the reference panel: even if the
		// wasm bundle fails, users can still browse the plant panel.
		try {
			const CLI = await new window.Aioli([{
				tool: "ViralConsensus",
				program: "viral_consensus",
				version: VIRAL_CONSENSUS_VERSION,
				urlPrefix: `${window.location.origin}${import.meta.env.BASE_URL || ''}tools/viral_consensus`,
			}, {
				tool: "minimap2",
				version: MINIMAP2_VERSION,
				urlPrefix: `${window.location.origin}${import.meta.env.BASE_URL || ''}tools/minimap2`,
			}, {
				tool: "fastp",
				version: FASTP_VERSION,
				urlPrefix: `${window.location.origin}${import.meta.env.BASE_URL || ''}tools/fastp`,
			}], {
				printInterleaved: false,
				printStream: true,
				callback: (msg) => this.log((msg.stderr ?? msg.stdout) + '\n', false),
			});
			this.setState({ CLI }, () => {
				CLEAR_LOG();
				this.log("ViralWasm-Consensus loaded.");
			});
		} catch (error) {
			console.error('WASM tool initialization failed:', error);
			this.log(`WASM tools failed to initialize: ${error.message}`);
			this.setState({ errorMessage: `WASM 工具加载失败：${error.message}` });
		}
	}

	preventNumberInputScrolling = () => {
		const numberInputs = document.querySelectorAll('input[type=number]');
		for (const numberInput of numberInputs) {
			numberInput.addEventListener('wheel', function (e) {
				e.preventDefault();
			});
		}
	}

	// Fetch example file data (only once on mount)
	fetchExampleFiles = async () => {
		const exampleInputFile = await (await fetch(`${import.meta.env.BASE_URL || ''}${EXAMPLE_INPUT_FILE}`)).arrayBuffer();

		this.setState({ exampleInputFile: exampleInputFile })
	}

	initPreloadedRefs = async () => {
		const REFS = await (await fetch(`${import.meta.env.BASE_URL || ''}${REF_GENOME_REPO_STRUCTURE_LINK}`)).json();
		const preloadRefOptions = Object.entries(REFS).map(arr =>
			<option value={arr[0]} key={arr[1].name}>{arr[1].name}</option>
		)

		preloadRefOptions.sort((a, b) => a.key.localeCompare(b.key));
		this.setState({ preloadRefOptions })
	}

	// ---------------- Plant reference panel ----------------
	loadPanelIndex = async () => {
		try {
			const res = await fetch(`${import.meta.env.BASE_URL || ''}${REF_PANEL_INDEX}`);
			if (!res.ok) throw new Error(`HTTP ${res.status}`);
			const panelIndex = await res.json();
			this.setState({ panelIndex, refPanelError: undefined });
			this.log(`Plant reference panel loaded: ${panelIndex.n_species ?? (panelIndex.species || []).length} species.`);
		} catch (error) {
			this.setState({ refPanelError: '参考面板未部署（缺少 refpanel/index.json），可直接上传自定义参考 FASTA。' });
			console.log('Reference panel unavailable:', error);
		}
	}

	panelMatches = () => {
		const index = this.state.panelIndex;
		if (!index || !Array.isArray(index.species)) return [];
		const query = (this.state.panelQuery || '').trim().toLowerCase();
		const rows = index.species;
		if (!query) return rows.slice(0, 30);
		return rows
			.filter((row) => [row.name, row.family, row.genus]
				.filter(Boolean)
				.some((value) => value.toLowerCase().includes(query)))
			.slice(0, 30);
	}

	setPanelQuery = (e) => {
		this.setState({ panelQuery: e.target.value });
	}

	setReferenceText = (e) => {
		const value = e.target.value;
		this.setState((prev) => ({
			referenceText: value,
			panelDoc: value.trim() ? undefined : prev.panelDoc,
			panelSelected: value.trim() ? [] : prev.panelSelected,
			inputChanged: true,
		}));
	}

	loadPanelDoc = async (entry) => {
		if (!entry || !entry.id) return;
		this.setState({ panelLoading: true, panelQuery: entry.name, inputChanged: true, exampleKind: undefined });
		try {
			const res = await fetch(`${import.meta.env.BASE_URL || ''}${REF_PANEL_SHARD_DIR}${entry.id}.json`);
			if (!res.ok) throw new Error(`HTTP ${res.status}`);
			const panelDoc = await res.json();
			const panelSelected = (panelDoc.refs || []).map((ref) => ref.acc);
			this.setState({ panelDoc, panelSelected });
			this.log(`Reference panel: ${panelDoc.name} (${panelSelected.length} sequences).`);
		} catch (error) {
			this.log(`Failed to load reference panel ${entry.name}: ${error.message}`);
		} finally {
			this.setState({ panelLoading: false });
		}
	}

	togglePanelRef = (acc) => {
		this.setState((prevState) => {
			const selected = new Set(prevState.panelSelected || []);
			if (selected.has(acc)) selected.delete(acc);
			else selected.add(acc);
			return { panelSelected: Array.from(selected), inputChanged: true };
		});
	}

	setAllPanelRefs = (checked) => {
		const refs = this.state.panelDoc?.refs || [];
		this.setState({ panelSelected: checked ? refs.map((ref) => ref.acc) : [], inputChanged: true });
	}

	clearPanel = () => {
		this.setState({ panelDoc: undefined, panelSelected: [], panelQuery: '', inputChanged: true, exampleKind: undefined });
	}

	// ---------------- Multi-virus cart (multiple species in one run) ----------------
	addPanelToCart = () => {
		const doc = this.state.panelDoc;
		if (!doc) return;
		const selected = new Set(this.state.panelSelected || []);
		const refs = (doc.refs || []).filter((ref) => selected.has(ref.acc));
		if (refs.length === 0) return;
		this.setState((prevState) => {
			const cart = new Map((prevState.multiRefs || []).map((ref) => [ref.acc, ref]));
			for (const ref of refs) {
				cart.set(ref.acc, {
					acc: ref.acc,
					species: doc.name,
					seg: ref.seg || 'NA',
					len: ref.len || ref.seq.length,
					completeness: ref.completeness,
					seq: ref.seq,
				});
			}
			return { multiRefs: Array.from(cart.values()), inputChanged: true };
		});
		this.log(`Added ${refs.length} reference(s) from ${doc.name} to the multi-virus set.`);
	}

	removeCartRef = (acc) => {
		this.setState((prevState) => ({
			multiRefs: (prevState.multiRefs || []).filter((ref) => ref.acc !== acc),
			inputChanged: true,
		}));
	}

	clearCart = () => {
		this.setState({ multiRefs: [], inputChanged: true });
	}

	setKeepMultimapped = (e) => {
		this.setState({ keepMultimapped: e.target.value, inputChanged: true });
	}

	setInputMode = (e) => {
		const mode = e.target.value;
		this.setState({
			inputMode: mode,
			inputChanged: true,
			exampleKind: undefined,
			inputFiles: undefined,
			inputFilesValid: true,
			inputFilesAreFASTQ: false,
		});
		const input = document.getElementById('input-files');
		if (input) input.value = null;
	}

	setReadsInputType = (e) => {
		const readsInputType = e.target.value;
		this.setState({
			readsInputType,
			inputChanged: true,
			exampleKind: undefined,
			inputFiles: undefined,
			inputFilesValid: true,
			inputFilesAreFASTQ: false,
		});
		const input = document.getElementById('input-files');
		if (input) input.value = null;
	}

	setAlignPreset = (e) => {
		this.setState({ alignPreset: e.target.value, inputChanged: true });
	}

	setContigMinSupport = (e) => {
		const contigMinSupportValid = INPUT_IS_NONNEG_INTEGER(e.target.value, 0, 1000);
		this.setState({ contigMinSupport: e.target.value, contigMinSupportValid, inputChanged: true });
	}

	setUseIupac = (e) => {
		this.setState({ useIupac: e.target.checked, inputChanged: true });
	}

	/**
	 * Resolve the reference sequences for the current form state.
	 * Returns [{id, seg, description, seq}] with unique ids.
	 */
	resolveReferences = async () => {
		// Multi-virus cart wins over everything else (kept for legacy state).
		if ((this.state.multiRefs || []).length > 0) {
			return this.state.multiRefs.map((ref) => ({
				id: sanitizeRefId(ref.acc, 'ref'),
				species: ref.species,
				seg: ref.seg || 'NA',
				description: [ref.seg, `${ref.len || ref.seq.length} bp`, ref.completeness].filter(Boolean).join(' '),
				seq: ref.seq.toUpperCase(),
			}));
		}

		let records = [];
		if (this.state.refFiles !== undefined && this.state.refFiles.length > 0) {
			const text = await this.fileReaderReadAndMergeFiles(this.state.refFiles);
			records = parseFasta(text);
		} else if (this.state.referenceText && this.state.referenceText.trim()) {
			records = parseFasta(this.state.referenceText);
		} else if (this.state.panelDoc && Array.isArray(this.state.panelDoc.refs)) {
			// References auto-loaded by the built-in demo (no manual panel selection).
			const panelDoc = this.state.panelDoc;
			const selected = new Set(this.state.panelSelected || []);
			const refs = selected.size > 0
				? panelDoc.refs.filter((ref) => selected.has(ref.acc))
				: panelDoc.refs;
			if (refs.length > 0) {
				return refs.map((ref) => ({
					id: sanitizeRefId(ref.acc, 'ref'),
					species: panelDoc.name,
					seg: ref.seg || 'NA',
					description: [ref.seg, `${ref.len || ref.seq.length} bp`, ref.completeness].filter(Boolean).join(' '),
					seq: ref.seq.toUpperCase(),
				}));
			}
		} else if (this.state.preloadedRef) {
			const ref = this.state.preloadedRef;
			const text = await (await fetch(`${import.meta.env.BASE_URL || ''}${REF_GENOMES_DIR}${ref}/${ref}.fas`)).text();
			records = parseFasta(text);
		}
		if (records.length === 0) return [];

		const used = new Map();
		return records.map((record, i) => {
			const base = sanitizeRefId(record.id, `ref${i + 1}`);
			const count = (used.get(base) || 0) + 1;
			used.set(base, count);
			return {
				id: count === 1 ? base : `${base}_${count}`,
				species: 'custom',
				seg: 'NA',
				description: record.description,
				seq: record.seq.toUpperCase(),
			};
		});
	}

	fetchOfflineInstructions = async () => {
		try {
			const res = await fetch(`${import.meta.env.BASE_URL || ''}${OFFLINE_INSTRUCTIONS}`);
			if (!res.ok) throw new Error(`HTTP ${res.status}`);
			const text = await res.text();
			const html = marked(text);
			let offlineInstructions = html.slice(html.indexOf(OFFLINE_INSTRUCTIONS_KEYWORDS_START) + OFFLINE_INSTRUCTIONS_KEYWORDS_START.length)
			offlineInstructions = offlineInstructions.slice(0, offlineInstructions.indexOf(OFFLINE_INSTRUCTIONS_KEYWORDS_END))
			this.setState({ offlineInstructions });
		} catch (error) {
			console.log('Offline instructions unavailable:', error);
		}
	}

	addOfflineInstructionsListener = () => {
		document.addEventListener('keydown', (e) => {
			if (e.key === 'Escape') {
				this.hideOfflineInstructions();
			}
		})
	}

	selectRefFiles = (e) => {
		const refFiles = [...(this.state.refFiles || []), ...Array.from(e.target.files)];
		this.setState({
			exampleDataLoaded: false,
			exampleKind: undefined,
			preloadedRef: undefined,
			panelDoc: undefined,
			panelSelected: [],
			referenceText: '',
			refFiles,
			refFilesValid: true,
			inputChanged: true,
		})
		if (refFiles.length > 1) {
			document.getElementById('reference-file').value = null;
		}
	}

	clearRefFiles = () => {
		if (this.state.refFiles !== undefined) {
			this.setState({ inputChanged: true })
		}
		this.setState({ refFiles: undefined, exampleKind: undefined })
		document.getElementById('reference-file').value = null;
	}

	deleteRefFile = (index) => {
		document.getElementById("reference-file").value = null;

		const refFiles = [...this.state.refFiles];
		refFiles.splice(index, 1);

		this.setState({
			refFiles,
			refFilesValid: refFiles.length > 0,
			inputChanged: true
		})
	}

	setPreloadedRef = (event) => {
		this.setState(prevState => {
			return {
				exampleDataLoaded: false,
				preloadedRef: event.target.value === '' ? undefined : event.target.value,
				inputChanged: true,
				refFilesValid: true,
				inputFiles: prevState.exampleDataLoaded ? undefined : prevState.inputFiles,
			}
		})
	}

	selectInputFiles = (e) => {
		const picked = Array.from(e.target.files);
		const replaceMode = this.state.inputMode === 'reads' && this.state.readsInputType === 'bam';
		const currentInputFiles = this.state.exampleDataLoaded ? [] : this.state.inputFiles;
		const inputFiles = replaceMode ? picked.slice(0, 1) : [...(currentInputFiles || []), ...picked];
		this.setState({
			exampleDataLoaded: false,
			exampleKind: undefined,
			inputFiles: inputFiles,
			inputFilesValid: this.validInputFiles(inputFiles),
			inputChanged: true,
			inputFilesAreFASTQ: ARE_FASTQ(inputFiles),
		})
		if (inputFiles.length > 1) {
			document.getElementById('input-files').value = null;
		}
	}

	validInputFiles = (files) => {
		if (!files || files.length === 0) return false;
		const isFasta = (file) => /\.(fa|fasta|fas|fna)(\.gz)?$/i.test(file.name);
		if (this.state.inputMode === 'contigs') return files.every(isFasta);
		const type = this.state.readsInputType || 'se';
		const isFastq = (file) => /\.(fastq|fq)(\.gz)?$/i.test(file.name);
		const isAligned = (file) => /\.(bam|sam)$/i.test(file.name);
		if (type === 'bam') return files.length === 1 && isAligned(files[0]);
		if (type === 'pe') return files.length === 2 && files.every(isFastq);
		return files.length >= 1 && files.every(isFastq);
	}

	clearInputFiles = () => {
		this.setState({
			inputFiles: undefined,
			inputFilesValid: true,
			inputChanged: true,
			inputFilesAreFASTQ: false,
			exampleKind: undefined,
		})
		document.getElementById('input-files').value = null;
	}

	deleteInputFile = (index) => {
		document.getElementById("input-files").value = null;

		const inputFiles = [...this.state.inputFiles];
		inputFiles.splice(index, 1);

		const inputFilesValid = this.validInputFiles(inputFiles);
		const inputFilesAreFASTQ = ARE_FASTQ(inputFiles);
		this.setState({
			inputFiles,
			inputFilesValid,
			inputFilesAreFASTQ,
			inputChanged: true,
			exampleKind: undefined,
		})
	}

	setTrimInput = (e) => {
		this.setState({ trimInput: e.target.checked, inputChanged: true })
	}

	setFastpCompressionLevel = (e) => {
		let fastpCompressionLevelValid = INPUT_IS_NONNEG_INTEGER(e.target.value, 1, 9)

		this.setState({ fastpCompressionLevel: e.target.value, fastpCompressionLevelValid, inputChanged: true })
	}

	setTrimFront1 = (e) => {
		let trimFront1Valid = INPUT_IS_NONNEG_INTEGER(e.target.value);

		this.setState({ trimFront1: e.target.value, trimFront1Valid, inputChanged: true })
	}

	setTrimTail1 = (e) => {
		let trimTail1Valid = INPUT_IS_NONNEG_INTEGER(e.target.value);

		this.setState({ trimTail1: e.target.value, trimTail1Valid, inputChanged: true })
	}

	setTrimPolyG = (e) => {
		this.setState({ trimPolyG: e.target.checked, inputChanged: true })
	}

	setTrimPolyX = (e) => {
		this.setState({ trimPolyX: e.target.checked, inputChanged: true })
	}

	selectPrimerFile = (e) => {
		this.setState({ primerFile: e.target.files[0], inputChanged: true })
	}

	setPrimerOffset = (e) => {
		let primerOffsetValid = INPUT_IS_NONNEG_INTEGER(e.target.value);

		this.setState({ primerOffset: e.target.value, primerOffsetValid, inputChanged: true })
	}

	setMinBaseQuality = (e) => {
		// ViralConsensus rejects -q 0; minimum is 1.
		let minBaseQualityValid = INPUT_IS_NONNEG_INTEGER(e.target.value, 1);

		this.setState({ minBaseQuality: e.target.value, minBaseQualityValid, inputChanged: true })
	}

	setMinDepth = (e) => {
		// ViralConsensus rejects -d 0; minimum is 1.
		let minDepthValid = INPUT_IS_NONNEG_INTEGER(e.target.value, 1);

		this.setState({ minDepth: e.target.value, minDepthValid, inputChanged: true })
	}

	setMinFreq = (e) => {
		let minFreqValid = true;

		if (e.target.value < 0 || e.target.value > 1) {
			minFreqValid = false;
		}

		this.setState({ minFreq: e.target.value, minFreqValid, inputChanged: true })
	}

	setAmbigSymbol = (e) => {
		let ambigSymbolValid = true;

		if (e.target.value.length !== 1) {
			ambigSymbolValid = false;
		}

		this.setState({ ambigSymbol: e.target.value, ambigSymbolValid, inputChanged: true })
	}

	setGenPosCounts = (e) => {
		this.setState({ genPosCounts: e.target.checked, inputChanged: true })
	}

	setGenInsCounts = (e) => {
		this.setState({ genInsCounts: e.target.checked, inputChanged: true })
	}

	toggleAdditionalArgs = (open = undefined) => {
		this.setState(prevState => {
			return { additionalArgsOpen: open === undefined ? !prevState.additionalArgsOpen : open }
		})
	}

	toggleLoadExampleData = () => {
		this.setState(prevState => {
			const notExampleOrEmptyData = (prevState.exampleDataLoaded && prevState.inputFiles !== undefined && prevState.inputFiles.length > 0)
				|| (prevState.refFiles !== undefined && prevState.refFileName.length > 0)
				|| (prevState.preloadedRef !== EXAMPLE_REF && prevState.preloadedRef !== undefined);
			if (notExampleOrEmptyData && !window.confirm("Are you sure you want to load example data? All current input data will be lost.")) {
				return;
			}
			document.getElementById('input-files').value = null;
			document.getElementById('reference-file').value = null;
			return {
				preloadedRef: EXAMPLE_REF,
				exampleDataLoaded: true,
				refFiles: undefined,
				inputFiles: undefined,
				inputFilesAreFASTQ: false,
				refFilesValid: true,
				inputFilesValid: true,
				inputChanged: true,
			}
		})
	}

	/**
	 * Load a built-in demo dataset from <base>/example/.
	 * Files are fetched once and wrapped as File objects so the rest of the
	 * pipeline (FileReader, minimap2, ViralConsensus) works unchanged.
	 */
	loadExample = async (kind) => {
		if (this.state.exampleLoading) return;
		const hasExisting = (this.state.inputFiles || []).length > 0
			|| (this.state.panelSelected || []).length > 0
			|| (this.state.multiRefs || []).length > 0
			|| (this.state.refFiles || []).length > 0
			|| !!(this.state.referenceText || '').trim()
			|| !!this.state.preloadedRef;
		if (hasExisting && !window.confirm('Loading the example will replace the current input. Continue?')) {
			return;
		}
		this.setState({ exampleLoading: true, exampleError: undefined });
		const base = import.meta.env.BASE_URL || '';
		try {
			const metaRes = await fetch(`${base}${EXAMPLE_INDEX}`);
			if (!metaRes.ok) throw new Error(`HTTP ${metaRes.status}`);
			const meta = await metaRes.json();
			const example = meta.examples?.[kind];
			if (!example) throw new Error(`example "${kind}" missing`);
			const shardRes = await fetch(`${base}${REF_PANEL_SHARD_DIR}${meta.species_id}.json`);
			if (!shardRes.ok) throw new Error(`HTTP ${shardRes.status}`);
			const panelDoc = await shardRes.json();
			const wanted = new Set(example.refs || meta.refs || (panelDoc.refs || []).map((ref) => ref.acc));
			const panelSelected = (panelDoc.refs || [])
				.filter((ref) => wanted.has(ref.acc))
				.map((ref) => ref.acc);

			const files = [];
			for (const spec of example.files || []) {
				const res = await fetch(`${base}${spec.path}`);
				if (!res.ok) throw new Error(`HTTP ${res.status} for ${spec.path}`);
				const buffer = await res.arrayBuffer();
				files.push(new File([buffer], spec.name || spec.path.split('/').pop(), {
					type: spec.type || 'application/octet-stream',
				}));
			}
			if (files.length === 0) throw new Error('example has no input files');

			const isReads = (example.input_mode || kind) !== 'contigs';
			const p = example.params || {};
			this.setState({
				exampleLoading: false,
				exampleKind: kind,
				exampleError: undefined,
				exampleDataLoaded: false,
				// clear any other input sources so references/input stay unambiguous
				refFiles: undefined,
				refFilesValid: true,
				referenceText: '',
				preloadedRef: undefined,
				multiRefs: [],
				primerFile: undefined,
				// reference panel selection
				panelLoading: false,
				panelDoc,
				panelQuery: panelDoc.name || meta.species_name,
				panelSelected,
				refPanelError: undefined,
				// input files / mode
				inputMode: example.input_mode || (isReads ? 'reads' : 'contigs'),
				readsInputType: 'se',
				inputFiles: files,
				inputFilesValid: true,
				inputFilesAreFASTQ: isReads,
				// recommended parameters
				trimInput: !!p.trimInput,
				keepMultimapped: p.keepMultimapped || 'none',
				alignPreset: p.alignPreset || 'sr',
				contigMinSupport: p.contigMinSupport ?? 1,
				contigMinSupportValid: true,
				useIupac: !!p.useIupac,
				minDepth: p.minDepth ?? this.state.minDepthDefault,
				minDepthValid: true,
				minBaseQuality: p.minBaseQuality ?? this.state.minBaseQualityDefault,
				minBaseQualityValid: true,
				minFreq: p.minFreq ?? this.state.minFreqDefault,
				minFreqValid: true,
				ambigSymbol: p.ambigSymbol ?? this.state.ambigSymbolDefault,
				ambigSymbolValid: true,
				inputChanged: true,
			}, () => {
				const fileInput = document.getElementById('input-files');
				if (fileInput) fileInput.value = null;
				const refInput = document.getElementById('reference-file');
				if (refInput) refInput.value = null;
				this.log(`Loaded built-in example (${kind}): ${meta.species_name} / ${panelSelected.join(', ')}`);
			});
		} catch (error) {
			this.setState({
				exampleLoading: false,
				exampleError: `Example failed to load: ${error.message}`,
			});
			this.log(`Failed to load built-in example: ${error.message}`);
		}
	}

	toggleExpandContainer = (container) => {
		this.setState(prevState => {
			return { expandedContainer: prevState.expandedContainer === container ? undefined : container }
		});
	}

	toggleConsole = () => {
		this.setState(prevState => ({ consoleOpen: !prevState.consoleOpen }));
	}

	setCoverageRef = (row) => {
		this.setState({ coverageRefId: coverageRowKey(row) });
	}

	toggleOutputAutoscroll = () => {
		this.setState(prevState => { return { outputAutoscroll: !prevState.outputAutoscroll } });
	}

	promptResetInput = () => {
		if (window.confirm("Are you sure you want to reset? All input data will be lost.")) {
			this.resetInput();
		}
	}

	resetInput = () => {
		this.setState(Object.assign({}, DEFAULT_INPUT_STATE, {
			exampleLoading: false,
			exampleKind: undefined,
			exampleError: undefined,
		}), () => {
			const defaults = {};
			for (const stateKey of Object.keys(this.state)) {
				if (stateKey.endsWith('Default')) {
					defaults[stateKey.slice(0, -7)] = this.state[stateKey];
				}
			}
			this.setState(defaults);
		});
		document.getElementById('reference-file').value = null;
		document.getElementById('input-files').value = null;
		document.getElementById('primer-file').value = null;
	}

	validInput = () => {
		let valid = true;
		let refFilesValid = true;
		let inputFilesValid = true;
		// Note: Other input validation is done in the setters

		CLEAR_LOG()
		this.log("Validating input...")

		const hasPanelRefs = (this.state.panelSelected || []).length > 0 && !!this.state.panelDoc;
		const hasReferenceText = !!(this.state.referenceText || '').trim();

		if ((!this.state.refFiles || this.state.refFiles.length === 0) && !this.state.preloadedRef && !hasPanelRefs && !hasReferenceText) {
			refFilesValid = false;
		}

		if (!this.state.exampleDataLoaded && !this.validInputFiles(this.state.inputFiles)) {
			inputFilesValid = false;
		}

		valid = refFilesValid && inputFilesValid &&
			this.state.primerOffsetValid &&
			this.state.minBaseQualityValid &&
			this.state.minDepthValid &&
			this.state.minFreqValid &&
			this.state.ambigSymbolValid &&
			this.state.contigMinSupportValid &&
			this.state.trimFront1Valid &&
			this.state.trimTail1Valid &&
			this.state.fastpCompressionLevelValid;

		this.setState({ refFilesValid, inputFilesValid })

		return valid;
	}

	run = async () => {
		if (this.state.loading) {
			alert('Current job is running. To run a new job, please wait for the current job to finish or refresh the page.');
			return;
		}

		if (!this.validInput()) {
			alert("Invalid input. Please check your input and try again.")
			this.log("Invalid input. Please check your input and try again.")
			return;
		}

		if (this.state.CLI === undefined) {
			setTimeout(this.run, 1000)
		} else {
			window.scrollTo({
				top: window.innerHeight / 4,
				left: 0,
				behavior: 'instant'
			});

			// Delete old files
			this.log("Deleting old files...")
			await this.clearFiles();

			const startTime = performance.now();
			try {
				if (this.state.inputMode === 'contigs') {
					const outputFiles = await this.runContigConsensus();
					this.setState(outputFiles);
				} else {
					await this.runViralConsensus();
				}
			} catch (e) {
				this.log('\n', false);
				this.log(ERROR_MSG(e.message));
				console.log(e);
				this.setState({ errorMessage: ERROR_MSG(e.message) })
			}
			this.setState({ loading: false, done: true, timeElapsed: ((performance.now() - startTime) / 1000).toFixed(3) })
			this.log(`Done! Time Elapsed: ${((performance.now() - startTime) / 1000).toFixed(3)} seconds`);
			const peakMemory = await this.getMemory();
			if (Number.isFinite(peakMemory)) this.log(`Estimated Peak Memory: ${(peakMemory / 1000000).toFixed(3)} MB`);
		}
	}

	runViralConsensus = async () => {
		const CLI = this.state.CLI;
		this.setState({
			errorMessage: undefined,
			done: false,
			timeElapsed: undefined,
			loading: true,
			inputChanged: false,
			consensusFiles: undefined,
			posCountsFiles: undefined,
			insCountsFiles: undefined,
			trimmedOutputFiles: undefined,
			alignedOutputFiles: undefined,
			summaryFiles: undefined,
			combinedConsensusFiles: undefined,
			panelRows: undefined
		})

		let sequencesFileName = undefined;

		// handle fastq files, need to gzip / run fastp
		if (this.state.inputFilesAreFASTQ) {
			sequencesFileName = this.state.trimInput ? TRIMMED_SEQUENCES_FILE_NAME : SEQUENCES_FILE_NAME;
			let totalFastp = 0;
			for (let i = 0; i < this.state.inputFiles.length; i++) {
				const inputFile = this.state.inputFiles[i];
				let inputFileData = await this.fileReaderReadFile(inputFile, true);
				if (!IS_GZIP(inputFileData)) {
					this.log("Gzipping selected input file " + inputFile.name + " before running minimap2...")
					inputFileData = Pako.gzip(inputFileData);
				} else {
					this.log("Input file " + inputFile.name + " is already gzipped, skipping gzip...")
				}
				if (this.state.trimInput) {
					const fastpStartTime = performance.now();
					inputFileData = await this.trimInput(inputFileData)
					const time = (performance.now() - fastpStartTime);
					this.log('\n', false)
					this.log(`${inputFile.name} trimming finished in ${(time / 1000).toFixed(3)} seconds\n`)
					totalFastp += time;
				}
				await CLI.fs.writeFile(sequencesFileName, new Uint8Array(inputFileData), { flags: 'a' });
				inputFileData = undefined;
			}
			if (this.state.trimInput) {
				this.log(`Fastp finished in ${(totalFastp / 1000).toFixed(3)} seconds`)
			}
			await this.deleteFile(TEMP_FASTP_INPUT);
			await this.deleteFile(TEMP_FASTP_OUTPUT);
			const trimmedOutputFiles = this.state.inputFilesAreFASTQ && this.state.trimInput && (await CLI.ls(TRIMMED_SEQUENCES_FILE_NAME))?.size > 0;
			this.setState({ trimmedOutputFiles: trimmedOutputFiles ? [TRIMMED_SEQUENCES_FILE_NAME] : undefined });
		}

		this.log("Reading reference sequence(s)...")
		const entries = await this.resolveReferences();
		if (entries.length === 0) {
			this.log("Error: no reference sequence selected. Pick a plant panel or upload a reference FASTA.")
			throw new Error('reference');
		}
		this.log(`Using ${entries.length} reference sequence(s).`)

		// FASTQ reads (single custom reference or panel): align once, split per reference,
		// and attach coverage profiles so the results view can plot depth + gaps.
		if (this.state.inputFilesAreFASTQ) {
			const outputFiles = await this.runPanelFromFastq(entries, sequencesFileName, 'sr');
			this.setState(outputFiles);
			return;
		}

		const singleRefInputFileName = (this.state.exampleDataLoaded || this.state.inputFiles[0]?.name?.endsWith('.bam')) ?
			DEFAULT_INPUT_BAM_FILE_NAME : DEFAULT_INPUT_SAM_FILE_NAME;

		// don't do special file creation / handling if there's only one sequence
		if (entries.length === 1) {
			const entry = entries[0];
			await CLI.fs.writeFile(DEFAULT_REF_FILE_NAME, formatFastaRecord(entry.id, entry.seq));
			const outputFiles = await this.runViralConsensusSingleReference(singleRefInputFileName, sequencesFileName, DEFAULT_REF_FILE_NAME, CONSENSUS_FILE_NAME, POSITION_COUNTS_FILE_NAME, INSERTION_COUNTS_FILE_NAME, entry.id);
			this.setState({ ...outputFiles });
		} else {
			// Already-aligned BAM/SAM cannot be re-mapped; run ViralConsensus once per reference.
			this.log(`Input is already aligned; running consensus for each of ${entries.length} reference sequence(s)...`)
			const allFiles = {};
			for (let i = 0; i < entries.length; i++) {
				const entry = entries[i];
				const refFileName = `${BIOWASM_WORKING_DIR}${entry.id}.ref.fas`;
				const consenusFileName = `${BIOWASM_WORKING_DIR}${entry.id}.consensus.fas`;
				const positionCountsFileName = `${BIOWASM_WORKING_DIR}${entry.id}.positionCounts.tsv`;
				const insertionCountsFileName = `${BIOWASM_WORKING_DIR}${entry.id}.insertionCounts.tsv`;
				await CLI.fs.writeFile(refFileName, formatFastaRecord(entry.id, entry.seq));
				const outputFiles = await this.runViralConsensusSingleReference(
					singleRefInputFileName,
					sequencesFileName,
					refFileName,
					consenusFileName,
					positionCountsFileName,
					insertionCountsFileName,
					entry.id
				);
				for (const key of Object.keys(outputFiles)) {
					if (outputFiles[key] === undefined) {
						continue;
					}
					if (allFiles[key] === undefined) {
						allFiles[key] = [];
					}
					allFiles[key].push(...outputFiles[key]);
				}
			}
			this.setState({ ...allFiles });
		}
	}

	/**
	 * Align FASTQ reads once to a multi-FASTA panel, split the SAM per reference,
	 * then call consensus with ViralConsensus for each panel reference.
	 */
	runPanelFromFastq = async (entries, sequencesFileName, preset = 'sr') => {
		const CLI = this.state.CLI;
		const panelText = buildPanelFasta(entries);
		await CLI.fs.writeFile(PANEL_FASTA_FILE_NAME, panelText);

		const minimap2Command = `minimap2 -t 1 -a -x ${preset} -o ${PANEL_SAM_FILE_NAME} ${PANEL_FASTA_FILE_NAME} ${sequencesFileName}`;
		this.log("Aligning reads once against the whole reference panel...")
		this.log("Running command: " + minimap2Command + "\n");
		const alignStart = performance.now();
		await CLI.exec(minimap2Command);
		const samText = await this.readTextFile(PANEL_SAM_FILE_NAME);
		if (!samText || !samText.startsWith('@')) {
			throw new Error('minimap2');
		}
		this.log(`Minimap2 finished in ${((performance.now() - alignStart) / 1000).toFixed(3)} seconds`);

		const { header, records } = splitSamByRef(samText, entries.map((entry) => entry.id), {
			keepMultimapped: this.state.keepMultimapped || 'none',
		});
		const minBaseQuality = this.state.minBaseQuality === '' ? this.state.minBaseQualityDefault : this.state.minBaseQuality;
		const minDepth = this.state.minDepth === '' ? this.state.minDepthDefault : this.state.minDepth;
		const minFreq = this.state.minFreq === '' ? this.state.minFreqDefault : this.state.minFreq;
		const ambigSymbol = this.state.ambigSymbol === '' ? this.state.ambigSymbolDefault : this.state.ambigSymbol;

		const consensusFiles = [];
		const posCountFiles = [];
		const summaryRows = [];
		const combinedBlocks = [];

		if (this.state.primerFile) {
			const primerData = await this.fileReaderReadFile(this.state.primerFile, true);
			await CLI.fs.writeFile(DEFAULT_PRIMER_FILE_NAME, new Uint8Array(primerData));
		}

		for (const entry of entries) {
			const refRecords = records.get(entry.id) || [];
			const emptyPileup = scanSam('', entry.seq, { collectBases: false });
			if (refRecords.length === 0) {
				summaryRows.push({
					...summarizeReference({ refId: entry.id, species: entry.species, segment: entry.seg, refSeq: entry.seq, pileup: emptyPileup, consensus: null, minDepth: Number(minDepth) }),
					coverage: buildCoverageProfile(emptyPileup, entry.seq, { threshold: Number(minDepth), consensus: null }),
					status: 'no_alignment',
					likely_exists: 'no',
				});
				this.log(`  ${entry.id}: no reads aligned, skipped.`);
				continue;
			}

			const refFileName = `${BIOWASM_WORKING_DIR}${entry.id}.ref.fas`;
			const samFileName = `${BIOWASM_WORKING_DIR}${entry.id}.sam`;
			const consensusFileName = `${BIOWASM_WORKING_DIR}${entry.id}.consensus.fas`;
			await CLI.fs.writeFile(refFileName, formatFastaRecord(entry.id, entry.seq));
			const refSam = buildRefSam(header, entry.id, entry.seq.length, refRecords);
			await CLI.fs.writeFile(samFileName, refSam);

			let command = `viral_consensus -i ${samFileName} -r ${refFileName} -o ${consensusFileName} -q ${minBaseQuality} -d ${minDepth} -f ${minFreq} -a ${ambigSymbol}`;
			if (this.state.primerFile) {
				command += ` -p ${DEFAULT_PRIMER_FILE_NAME} -po ${this.state.primerOffset}`;
			}
			if (this.state.genPosCounts) {
				command += ` -op ${BIOWASM_WORKING_DIR}${entry.id}.positionCounts.tsv`;
			}
			this.log(`  ${entry.id}: running ViralConsensus (${refRecords.length} alignments)...`);
			let consensusSeq = '';
			let consensusError = null;
			try {
				const commandResult = await CLI.exec(command);
				if (commandResult && typeof commandResult.stderr === 'string' && commandResult.stderr.trim() !== '') {
					throw new Error(commandResult.stderr.trim().split('\n').slice(-1)[0].slice(0, 200));
				}
				const consensusText = await this.readTextFile(consensusFileName);
				const consensusRecords = parseFasta(consensusText || '');
				consensusSeq = consensusRecords[0]?.seq || '';
			} catch (error) {
				consensusError = error;
				this.log(`  ${entry.id}: ViralConsensus failed (${error.message}), skipped.`);
			}

			const pileup = scanSam(refSam, entry.seq, { collectBases: false });
			const row = {
				...summarizeReference({
					refId: entry.id,
					species: entry.species,
					segment: entry.seg,
					refSeq: entry.seq,
					pileup,
					consensus: { length: consensusSeq.length, ambiguous: (consensusSeq.match(/N/g) || []).length },
					minDepth: Number(minDepth),
				}),
				coverage: buildCoverageProfile(pileup, entry.seq, { threshold: Number(minDepth), consensus: consensusSeq || null }),
				status: consensusError ? 'error' : (consensusSeq ? (pileup.breadth >= 50 ? 'ok' : 'partial') : 'no_consensus'),
			};
			// MultiVirusConsensus-compatible presence heuristic (defaults: coverage>=1, completeness>=10%).
			row.likely_exists = row.mean_depth >= 1 && row.depth_ge_pct >= 10 ? 'yes' : 'no';
			summaryRows.push(row);
			if (consensusSeq) {
				consensusFiles.push(consensusFileName);
				if (this.state.genPosCounts) {
					posCountFiles.push(`${BIOWASM_WORKING_DIR}${entry.id}.positionCounts.tsv`);
				}
				combinedBlocks.push(`>${entry.id}${entry.species ? ' ' + entry.species : ''}${entry.seg && entry.seg !== 'NA' ? ' ' + entry.seg : ''}\n${consensusSeq}`);
			}
		}

		if (combinedBlocks.length === 0) {
			throw new Error('ViralConsensus');
		}

		summaryRows.sort((a, b) => String(a.species).localeCompare(String(b.species)) || String(a.segment).localeCompare(String(b.segment)) || b.breadth_pct - a.breadth_pct);
		const best = pickBestPerSegment(summaryRows);
		for (const row of summaryRows) {
			row.best_for_segment = best.get(`${row.species || ''}|${row.segment || 'NA'}`)?.ref_id === row.ref_id ? 'yes' : '';
		}

		await CLI.fs.writeFile(PANEL_CONSENSUS_FILE_NAME, combinedBlocks.join('\n') + '\n');
		await CLI.fs.writeFile(PANEL_SUMMARY_FILE_NAME, formatSummaryTsv(summaryRows));
		this.setState({ panelRows: summaryRows });

		return {
			consensusFiles,
			posCountsFiles: posCountFiles.length ? posCountFiles : undefined,
			summaryFiles: [PANEL_SUMMARY_FILE_NAME],
			combinedConsensusFiles: [PANEL_CONSENSUS_FILE_NAME],
			alignedOutputFiles: [PANEL_SAM_FILE_NAME],
		};
	}

	/**
	 * Contig mode: align assembled contigs to the panel and call consensus from the
	 * CIGAR pileup. Unlike the read mode this does not need ViralConsensus, because
	 * a handful of long contigs cannot satisfy depth thresholds designed for reads.
	 */
	runContigConsensus = async () => {
		const CLI = this.state.CLI;
		this.setState({
			errorMessage: undefined,
			done: false,
			timeElapsed: undefined,
			loading: true,
			inputChanged: false,
			consensusFiles: undefined,
			posCountsFiles: undefined,
			insCountsFiles: undefined,
			trimmedOutputFiles: undefined,
			alignedOutputFiles: undefined,
			summaryFiles: undefined,
			combinedConsensusFiles: undefined,
			panelRows: undefined,
		})

		const files = this.state.inputFiles || [];
		if (files.length === 0) {
			throw new Error('contig input');
		}
		let contigText = '';
		for (const file of files) {
			let data = await this.fileReaderReadFile(file, true);
			if (IS_GZIP(data)) {
				data = Pako.ungzip(new Uint8Array(data));
			}
			const text = typeof data === 'string' ? data : new TextDecoder().decode(data);
			contigText += (contigText ? '\n' : '') + text;
		}
		const contigs = parseFasta(contigText);
		if (contigs.length === 0) {
			this.log("Error: no contig sequences found in the input FASTA.");
			throw new Error('contig input');
		}
		this.log(`Loaded ${contigs.length} contig(s).`);

		const entries = await this.resolveReferences();
		if (entries.length === 0) {
			this.log("Error: no reference sequence selected.")
			throw new Error('reference');
		}

		await CLI.fs.writeFile(CONTIG_SEQUENCES_FILE_NAME, contigText);
		await CLI.fs.writeFile(PANEL_FASTA_FILE_NAME, buildPanelFasta(entries));

		// Default preset is -x sr; asm5/asm10/asm20 remain selectable for contigs.
		const preset = this.state.alignPreset || 'sr';
		const minimap2Command = `minimap2 -t 1 -a -x ${preset} -o ${PANEL_SAM_FILE_NAME} ${PANEL_FASTA_FILE_NAME} ${CONTIG_SEQUENCES_FILE_NAME}`;
		this.log(`Aligning contigs to ${entries.length} panel reference(s) (-x ${preset})...`);
		this.log("Running command: " + minimap2Command + "\n");
		const alignStart = performance.now();
		await CLI.exec(minimap2Command);
		const samText = await this.readTextFile(PANEL_SAM_FILE_NAME);
		if (!samText || !samText.startsWith('@')) {
			throw new Error('minimap2');
		}
		this.log(`Minimap2 finished in ${((performance.now() - alignStart) / 1000).toFixed(3)} seconds`);

		const { header, records } = splitSamByRef(samText, entries.map((entry) => entry.id), {
			keepMultimapped: this.state.keepMultimapped || 'none',
		});
		const minSupport = this.state.contigMinSupport === '' ? 1 : Number(this.state.contigMinSupport);
		const minFreq = this.state.minFreq === '' ? this.state.minFreqDefault : Number(this.state.minFreq);
		const ambigSymbol = this.state.ambigSymbol === '' ? this.state.ambigSymbolDefault : this.state.ambigSymbol;

		const consensusFiles = [];
		const summaryRows = [];
		const combinedBlocks = [];

		for (const entry of entries) {
			const refRecords = records.get(entry.id) || [];
			const refSam = buildRefSam(header, entry.id, entry.seq.length, refRecords);
			// Keep supplementary alignments: contigs spanning a circular-genome origin
			// are reported as split alignments and each piece is genuine coverage.
			const pileup = scanSam(refSam, entry.seq, { collectBases: true, includeSupplementary: true });

			let consensus = null;
			if (refRecords.length > 0) {
				consensus = callConsensus(entry.seq, pileup, {
					minSupport,
					minFreq,
					ambig: ambigSymbol,
					iupac: this.state.useIupac,
				});
				const consensusFileName = `${BIOWASM_WORKING_DIR}${entry.id}.contig.consensus.fas`;
				await CLI.fs.writeFile(consensusFileName, formatFastaRecord(
					`${entry.id}${entry.seg && entry.seg !== 'NA' ? '_' + entry.seg : ''}`,
					consensus.sequence,
				));
				consensusFiles.push(consensusFileName);
				combinedBlocks.push(`>${entry.id}${entry.species ? ' ' + entry.species : ''}${entry.seg && entry.seg !== 'NA' ? ' ' + entry.seg : ''}\n${consensus.sequence}`);
				this.log(`  ${entry.id}${entry.seg !== 'NA' ? ' (' + entry.seg + ')' : ''}: ${refRecords.length} contig alignment(s), ${consensus.called}/${consensus.length} bases called.`);
			} else {
				this.log(`  ${entry.id}: no contig aligned, skipped.`);
			}

			const row = {
				...summarizeReference({
					refId: entry.id,
					species: entry.species,
					segment: entry.seg,
					refSeq: entry.seq,
					pileup,
					consensus,
					minDepth: minSupport,
				}),
				coverage: buildCoverageProfile(pileup, entry.seq, {
					threshold: minSupport,
					consensus: consensus ? consensus.sequence : null,
				}),
				status: refRecords.length === 0 ? 'no_alignment' : (pileup.breadth >= 50 ? 'ok' : 'partial'),
			};
			row.likely_exists = row.mean_depth >= 1 && row.depth_ge_pct >= 10 ? 'yes' : 'no';
			summaryRows.push(row);
		}

		summaryRows.sort((a, b) => String(a.species).localeCompare(String(b.species)) || String(a.segment).localeCompare(String(b.segment)) || b.breadth_pct - a.breadth_pct);
		const best = pickBestPerSegment(summaryRows);
		for (const row of summaryRows) {
			row.best_for_segment = best.get(`${row.species || ''}|${row.segment || 'NA'}`)?.ref_id === row.ref_id ? 'yes' : '';
		}

		await CLI.fs.writeFile(PANEL_CONSENSUS_FILE_NAME, combinedBlocks.length ? combinedBlocks.join('\n') + '\n' : '');
		await CLI.fs.writeFile(PANEL_SUMMARY_FILE_NAME, formatSummaryTsv(summaryRows));
		this.setState({ panelRows: summaryRows });

		return {
			consensusFiles: consensusFiles.length ? consensusFiles : undefined,
			summaryFiles: [PANEL_SUMMARY_FILE_NAME],
			combinedConsensusFiles: combinedBlocks.length ? [PANEL_CONSENSUS_FILE_NAME] : undefined,
			alignedOutputFiles: [PANEL_SAM_FILE_NAME],
		};
	}

	runViralConsensusSingleReference = async (inputFileName, sequencesFileName, refFileName = DEFAULT_REF_FILE_NAME, consensusFileName = CONSENSUS_FILE_NAME, positionCountsFileName = POSITION_COUNTS_FILE_NAME, insertionCountsFileName = INSERTION_COUNTS_FILE_NAME, seqHeaderPrefix) => {
		const CLI = this.state.CLI;

		if (seqHeaderPrefix) {
			this.log(`Starting consensus job for sequence: ${seqHeaderPrefix}...`)
		} else {
			this.log("Starting consensus job...")
		}

		const primerFileName = DEFAULT_PRIMER_FILE_NAME;

		let command = `viral_consensus -i ${inputFileName} -r ${refFileName} -o ${consensusFileName}`;

		// Handle input read files, run fastp (trimming) and minimap2 (input), as necessary
		this.log("Reading input read file(s)...")
		if (this.state.exampleDataLoaded) {
			await CLI.fs.writeFile(DEFAULT_INPUT_BAM_FILE_NAME, new Uint8Array(this.state.exampleInputFile));
		} else {
			const inputFileData = await this.fileReaderReadFile(this.state.inputFiles[0], true);
			const selectedFileName = this.state.inputFiles[0].name;
			if (selectedFileName.endsWith('.bam') ||
				selectedFileName.endsWith('.sam')) {
				// Handle bam/sam files, don't need to run minimap2 
				const inputFile = await CLI.ls(inputFileName);
				if (!inputFile || inputFile.size === 0) {
					this.log("Recognized input file as BAM/SAM, reading file...")
					await CLI.fs.writeFile(inputFileName, new Uint8Array(inputFileData));
				}
			} else if (this.state.inputFilesAreFASTQ) {
				// Handle fastq files, need to run minimap2
				this.log("Recognized input file(s) as FASTQ, reading file...")

				await CLI.fs.writeFile(inputFileName, new Uint8Array());

				// create the input file (aligned sequences) to be used by ViralConsensus
				const minimap2Command = `minimap2 -t 1 -a -x sr -o ${inputFileName} ${refFileName} ${sequencesFileName}`;
				this.log('\n', false);
				this.log('Aligning sequences...')
				this.log('Running command: ' + minimap2Command + '\n')
				const minimap2StartTime = performance.now();
				await CLI.exec(minimap2Command);
				const properRun = (new RegExp(/mapped \d+ sequences/gm)).test(document.getElementById("output-text").value) &&
					!(new RegExp(/failed to parse the FASTA\/FASTQ/gm)).test(document.getElementById("output-text").value);
				const inputFile = await CLI.ls(inputFileName);
				if (!properRun || !inputFile || inputFile.size === 0) {
					throw new Error('minimap2');
				}

				this.log('\n', false);
				this.log(`Minimap2 finished in ${((performance.now() - minimap2StartTime) / 1000).toFixed(3)} seconds`)

			} else {
				// Handle other file types, assuming bam/sam, but giving a warning
				const inputFile = await CLI.ls(inputFileName);
				if (!inputFile || inputFile.size === 0) {
					this.log("WARNING: Input file type not recognized. Assuming bam/sam format.")
					await CLI.fs.writeFile(inputFileName, new Uint8Array(inputFileData));
				}
			}
		}

		// Create example primer file
		if (this.state.primerFile) {
			const primerFileData = await this.fileReaderReadFile(this.state.primerFile, true);
			await CLI.fs.writeFile(primerFileName, new Uint8Array(primerFileData));
			command += ` -p ${primerFileName} -po ${this.state.primerOffset}`;
		}

		// Set parameters
		const minBaseQuality = this.state.minBaseQuality === '' ? this.state.minBaseQualityDefault : this.state.minBaseQuality;
		const minDepth = this.state.minDepth === '' ? this.state.minDepthDefault : this.state.minDepth;
		const minFreq = this.state.minFreq === '' ? this.state.minFreqDefault : this.state.minFreq;
		const ambigSymbol = this.state.ambigSymbol === '' ? this.state.ambigSymbolDefault : this.state.ambigSymbol;
		command += ` -q ${minBaseQuality} -d ${minDepth} -f ${minFreq} -a ${ambigSymbol}`;
		this.setState({ minBaseQuality, minDepth, minFreq, ambigSymbol });

		// Set output files
		if (this.state.genPosCounts) {
			command += ' -op ' + positionCountsFileName;
		}

		if (this.state.genInsCounts) {
			command += ' -oi ' + insertionCountsFileName;
		}

		// Generate consensus genome (run ViralConsensus)
		this.log('\n', false);
		this.log("Running command: " + command + "\n")
		const viralConsensusStartTime = performance.now();
		const commandError = await CLI.exec(command);

		// Error handling
		if (commandError.stderr !== '') {
			throw new Error('ViralConsensus');
		}
		const consensusFile = await CLI.ls(consensusFileName);
		if (!consensusFile || consensusFile.size === 0) {
			this.log("Error: No consensus genome generated. Please check your input files.")
			throw new Error('ViralConsensus');
		}

		this.log(`ViralConsensus finished in ${((performance.now() - viralConsensusStartTime) / 1000).toFixed(3)} seconds`)

		// Check if output files exist
		const posCountsFiles = (await CLI.ls(positionCountsFileName))?.size > 0;
		const insCountsFiles = (await CLI.ls(insertionCountsFileName))?.size > 0;
		const alignedOutputFiles = this.state.inputFilesAreFASTQ && (await CLI.ls(inputFileName))?.size > 0;
		// return output file names
		const outputFiles = {
			consensusFiles: [consensusFileName],
			posCountsFiles: posCountsFiles ? [positionCountsFileName] : undefined,
			insCountsFiles: insCountsFiles ? [insertionCountsFileName] : undefined,
			alignedOutputFiles: alignedOutputFiles ? [inputFileName] : undefined
		}
		return outputFiles;
	}

	readTextFile = async (path) => {
		const data = await this.state.CLI.fs.readFile(path, { encoding: 'binary' });
		return new TextDecoder().decode(new Uint8Array(data));
	}

	trimInput = async (inputFileData) => {
		const CLI = this.state.CLI;
		this.log("Trimming input reads...")
		await CLI.fs.writeFile(TEMP_FASTP_INPUT, new Uint8Array(inputFileData))

		let fastpCommand = `fastp -i ${TEMP_FASTP_INPUT} -o ${TEMP_FASTP_OUTPUT} --json /dev/null --html /dev/null`;

		// Set parameters
		const compressionLevel = this.state.fastpCompressionLevel === '' ? this.state.fastpCompressionLevelDefault : this.state.fastpCompressionLevel;
		fastpCommand += ` --compression ${compressionLevel}`;

		const trimFront1 = this.state.trimFront1 === '' ? this.state.trimFront1Default : this.state.trimFront1;
		fastpCommand += ` --trim_front1 ${trimFront1}`;

		const trimTail1 = this.state.trimTail1 === '' ? this.state.trimTail1Default : this.state.trimTail1;
		fastpCommand += ` --trim_tail1 ${trimTail1}`;

		if (this.state.trimPolyG) {
			fastpCommand += ' --trim_poly_g';
		}

		if (this.state.trimPolyX) {
			fastpCommand += ' --trim_poly_x';
		}

		this.log('\n', false)
		this.log("Running command: " + fastpCommand);
		await CLI.exec(fastpCommand);
		// TODO: Is there a better way to append data w/o an additional read + append? 
		return await CLI.fs.readFile(TEMP_FASTP_OUTPUT);
	}

	// Helper function to read file as text or arraybuffer and promisify
	fileReaderReadFile = async (file, asArrayBuffer = false) => {
		return new Promise((resolve) => {
			const fileReader = new FileReader();
			fileReader.onload = () => {
				resolve(fileReader.result);
			}
			if (asArrayBuffer) {
				fileReader.readAsArrayBuffer(file);
			} else {
				fileReader.readAsText(file);
			}
		})
	}

	// Helper function to read and concatenate multiple files
	fileReaderReadAndMergeFiles = async (files, asArrayBuffer = false) => {
		const fileDataPromises = [];
		for (const file of files) {
			fileDataPromises.push(this.fileReaderReadFile(file, asArrayBuffer));
		}
		const fileData = await Promise.all(fileDataPromises);
		return fileData.join('\n');
	}

	toggleCompressSingle = () => {
		this.setState(prevState => { return { compressSingle: !prevState.compressSingle } });
	}

	toggleDownloadZip = () => {
		this.setState(prevState => { return { downloadZip: !prevState.downloadZip } });
	}

	downloadFiles = async (outputFile, logName) => {
		const CLI = this.state.CLI;

		const files = this.state[outputFile];
		const fileNames = files.map(file => file.split('/').pop());

		let outputFileName = undefined;
		let objectUrl = undefined;
		if (files.length === 1 && !this.state.compressSingle) {
			outputFileName = fileNames[0];
			const fileData = await CLI.fs.readFile(files[0], { encoding: 'binary' });
			objectUrl = URL.createObjectURL(new Blob([fileData], { type: 'application/octet-stream' }));
		} else if (this.state.downloadZip) {
			outputFileName = "viralwasm-consensus-" + outputFile + ".zip";
			const zipWriter = new ZipWriter(new BlobWriter(), { level: 9 });
			for (let i = 0; i < files.length; i++) {
				const file = files[i];
				const fileName = fileNames[i];
				const fileData = await CLI.fs.readFile(file, { encoding: 'binary' });
				await zipWriter.add(fileName, new Blob([new Uint8Array(fileData)]).stream());
			}
			const zipBlob = await zipWriter.close();
			objectUrl = URL.createObjectURL(zipBlob);

		} else {
			outputFileName = "viralwasm-consensus-" + outputFile + ".tar.gz";
			const tarWriter = new TarWriter();
			for (let i = 0; i < files.length; i++) {
				const file = files[i];
				const fileName = fileNames[i];
				const fileData = await CLI.fs.readFile(file, { encoding: 'binary' });
				tarWriter.addFile(fileName, fileData);
			}
			const tarBlob = await tarWriter.write();
			const tarGzBlob = Pako.gzip(await tarBlob.arrayBuffer());
			objectUrl = URL.createObjectURL(new Blob([tarGzBlob], { type: 'application/octet-stream' }));
		}

		const element = document.createElement("a");
		element.href = objectUrl;
		element.download = outputFileName;
		document.body.appendChild(element);
		element.click();
		document.body.removeChild(element);
		this.log(`Downloaded ${logName} file(s): ${fileNames.join(', ')}`)
	}

	clearFiles = async () => {
		const CLI = this.state.CLI;
		const files = await CLI.ls('./');
		const fileDeletePromises = [];
		for (const file of files) {
			if (file === '.' || file === '..') {
				continue;
			} else {
				fileDeletePromises.push(this.deleteFile(file));
			}
		}
		return Promise.all(fileDeletePromises);
	}

	deleteFile = async (file) => {
		if (!(await this.state.CLI.ls(file))) {
			return;
		}

		await this.state.CLI.fs.truncate(file, 0);
		// await this.state.CLI.fs.unlink(file);
	}

	showOfflineInstructions = (e) => {
		e.preventDefault();
		this.setState({ showOfflineInstructions: true })
	}

	hideOfflineInstructions = () => {
		this.setState({ showOfflineInstructions: false })
	}

	getMemory = async () => {
		try {
			const result = await performance.measureUserAgentSpecificMemory();
			this.setState(prevState => ({ peakMemory: Math.max(result.bytes, prevState.peakMemory) }))
			return result.bytes;
		} catch (error) {
			console.log(error);
		}
	}

	log = (output, extraFormat = true) => {
		const textArea = document.getElementById(OUTPUT_ID);
		if (!textArea) return;
		const date = new Date();
		textArea.value += (extraFormat ? `${GET_TIME_WITH_MILLISECONDS(date)}: ` : '') + output + (extraFormat ? '\n' : '');
		if (this.state.outputAutoscroll) textArea.scrollTop = textArea.scrollHeight;
		const preview = document.getElementById('console-preview');
		if (preview) {
			const lines = String(output).split('\n').map((line) => line.trim()).filter(Boolean);
			if (lines.length > 0) preview.textContent = lines[lines.length - 1].slice(0, 180);
		}
	}

	render() {
		const inputMode = this.state.inputMode;
		const panelRows = this.state.panelRows || [];
		const selectedCovRow = panelRows.find((row) => coverageRowKey(row) === this.state.coverageRefId)
			|| panelRows.find((row) => row.alignments > 0 && row.best_for_segment === 'yes')
			|| panelRows.find((row) => row.alignments > 0)
			|| panelRows[0];
		const covChart = selectedCovRow ? buildCoverageGeometry(selectedCovRow) : null;
		const cov = selectedCovRow && selectedCovRow.coverage ? selectedCovRow.coverage : null;
		const hasOutputs = this.state.done && (
			this.state.combinedConsensusFiles || this.state.consensusFiles || this.state.summaryFiles
			|| this.state.posCountsFiles || this.state.insCountsFiles
			|| this.state.trimmedOutputFiles || this.state.alignedOutputFiles
			|| panelRows.length > 0
		);
		return (
			<div className="App pb-5">
				<h2 className="mt-5 mb-2 w-100 text-center">ViralWasm-Consensus <span className="text-muted fs-5">· 植物参考面板版</span></h2>




				<div className="mt-3" id="container">
					<div id="input" className="pvdb-input-panel">
						<div id="input-header" className="pvdb-panel-head">
							<h5 className="my-0">Input</h5>
						</div>
						<div id="input-content" className="pvdb-panel-body">
							<div className="pvdb-section">
								<div className="pvdb-section-title"><span className="pvdb-step">1</span>Input data</div>
								<div className="mb-3">
									<label className="form-label">Input Mode</label>
									<div className="btn-group w-100" role="group" aria-label="Input mode">
										<input type="radio" className="btn-check" name="input-mode" id="mode-reads" value="reads" checked={inputMode === 'reads'} onChange={this.setInputMode} />
										<label className="btn btn-outline-primary" htmlFor="mode-reads">测序 reads → 共识序列</label>
										<input type="radio" className="btn-check" name="input-mode" id="mode-contigs" value="contigs" checked={inputMode === 'contigs'} onChange={this.setInputMode} />
										<label className="btn btn-outline-primary" htmlFor="mode-contigs">组装 contigs → 共识序列</label>
									</div>
									<div className="form-text">
										{inputMode === 'contigs'
											? <span key="mode-contigs-note">Contig 模式：minimap2 将 contigs 比对到参考面板，按 CIGAR 堆积直接呼叫共识碱基（不受 reads 深度阈值限制）。</span>
											: <span key="mode-reads-note">Reads 模式：FASTQ 先比对到整个参考面板一次，再按参考拆分 SAM，逐条调用 ViralConsensus。</span>}
									</div>
								</div>
								{inputMode === 'reads' && (
									<div className="pvdb-read-layout">
										<label className="form-label">Read layout</label>
										<div className="btn-group btn-group-sm w-100 pvdb-read-type" role="group" aria-label="Read layout">
											<input type="radio" className="btn-check" name="reads-type" id="reads-se" value="se" checked={(this.state.readsInputType || 'se') === 'se'} onChange={this.setReadsInputType} />
											<label className="btn btn-outline-primary" htmlFor="reads-se">Single-end</label>
											<input type="radio" className="btn-check" name="reads-type" id="reads-pe" value="pe" checked={this.state.readsInputType === 'pe'} onChange={this.setReadsInputType} />
											<label className="btn btn-outline-primary" htmlFor="reads-pe">Paired-end (R1 + R2)</label>
											<input type="radio" className="btn-check" name="reads-type" id="reads-bam" value="bam" checked={this.state.readsInputType === 'bam'} onChange={this.setReadsInputType} />
											<label className="btn btn-outline-primary" htmlFor="reads-bam">BAM / SAM</label>
										</div>
										<div className="form-text pvdb-read-type-hint">
											{this.state.readsInputType === 'bam'
												? <span key="bam-hint">Choose one already-aligned BAM/SAM file; alignments must match the reference sequence below.</span>
												: this.state.readsInputType === 'pe'
													? <span key="pe-hint">Select both R1 and R2 FASTQ / FASTQ.gz files (2 files); reads are pooled for consensus, pairing is not required.</span>
													: <span key="se-hint">Choose one or more FASTQ / FASTQ.gz files (multiple lanes are pooled).</span>}
										</div>
									</div>
								)}
								<div className="pvdb-field">
									<label htmlFor="input-files" className="form-label">
										{inputMode === 'contigs'
											? 'Select Contig File(s) (FASTA / FASTA.gz)'
											: this.state.readsInputType === 'bam'
												? 'Select Aligned Reads File (BAM / SAM)'
												: this.state.readsInputType === 'pe'
													? 'Select Paired-end Reads Files (R1 + R2, FASTQ / FASTQ.gz)'
													: 'Select Single-end Reads File(s) (FASTQ / FASTQ.gz)'}
										<span className="text-danger"> *</span>
									</label>
									<input
										className={`form-control ${!this.state.inputFilesValid && 'is-invalid'}`}
										type="file"
										multiple={inputMode === 'contigs' || this.state.readsInputType !== 'bam'}
										accept={inputMode === 'contigs' ? '.fa,.fa.gz,.fas,.fas.gz,.fasta,.fasta.gz' : this.state.readsInputType === 'bam' ? '.bam,.sam' : '.fastq,.fastq.gz,.fq,.fq.gz'}
										id="input-files"
										data-testid="input-files"
										onChange={this.selectInputFiles}
									/>
								</div>

								{this.state.inputFiles?.length > 0 &&
									<div id="input-files-list" className="pvdb-selected-files">
										<div className="pvdb-selected-head">
											<span>
												{inputMode === 'contigs'
													? 'Selected Contig File(s):'
													: this.state.readsInputType === 'bam'
														? 'Selected Aligned Reads File:'
														: this.state.readsInputType === 'pe'
															? 'Selected Paired-end Reads Files (R1 + R2):'
															: 'Selected Single-end Reads File(s):'}
											</span>
											<button className="btn btn-sm btn-outline-danger" type="button" onClick={this.clearInputFiles}>Clear Input Reads Files</button>
										</div>
										<ul className="list-group list-group-flush">
											{this.state.inputFiles.map((file, i) => {
												const validFile = !ARE_FASTQ([file]) && this.state.inputFiles.length !== 1;
												return (
													<li key={i} className={`list-group-item d-flex justify-content-between align-items-center ${validFile ? 'text-danger' : ''}`}>
														<span className="pvdb-file-item"><i className="bi bi-file-earmark me-1"></i>{file.name}</span>
														<span>
															<i className="bi bi-trash text-danger cursor-pointer" onClick={() => this.deleteInputFile(i)}></i>
															{validFile && <i className="bi bi-exclamation-circle ms-2"></i>}
														</span>
													</li>
												)
											})}
										</ul>
									</div>
								}
							</div>

							<div className="pvdb-section">
								<div className="pvdb-section-head">
									<div className="pvdb-section-title"><span className="pvdb-step">2</span>Reference</div>
									<div className="pvdb-ref-upload-inline">
										<span className="pvdb-ref-upload-label">Upload FASTA</span>
										<input className={`form-control form-control-sm ${!this.state.refFilesValid && 'is-invalid'}`} type="file" multiple id="reference-file" data-testid="reference-file" onChange={this.selectRefFiles} />
										<button className="btn btn-sm btn-outline-danger" type="button" id="reference-file-addon" onClick={this.clearRefFiles} title="Clear reference files"><i className="bi bi-trash"></i></button>
									</div>
								</div>

								{this.state.panelDoc && (this.state.panelSelected || []).length > 0
									&& !(this.state.referenceText || '').trim()
									&& !((this.state.refFiles || []).length > 0) && (
									<div className="pvdb-auto-ref" data-testid="auto-reference">
										<div className="pvdb-auto-ref-head">
											<span className="pvdb-auto-ref-tag">Auto-selected</span>
											<strong>{this.state.panelDoc.name}</strong>
											<button type="button" className="btn btn-sm btn-outline-danger ms-auto" onClick={this.clearPanel}>Clear</button>
										</div>
										<div className="pvdb-auto-ref-list">
											{(this.state.panelDoc.refs || [])
												.filter((ref) => (this.state.panelSelected || []).includes(ref.acc))
												.map((ref) => (
													<span key={ref.acc} className="pvdb-auto-ref-chip">
														<code>{ref.acc}</code>
														{ref.seg && ref.seg !== 'NA' ? ` [${ref.seg}]` : ''} · {ref.len} bp
													</span>
												))}
										</div>
									</div>
								)}

								<div className="pvdb-field">
									<label htmlFor="reference-text" className="form-label">Paste reference sequence (FASTA)</label>
									<textarea
										id="reference-text"
										data-testid="reference-text"
										className="form-control pvdb-ref-textarea"
										rows="4"
										spellCheck="false"
										placeholder={">Reference_name\nATGGCCGCCCGCC..."}
										value={this.state.referenceText || ''}
										onChange={this.setReferenceText}
									/>
									<div className="form-text">Paste one or more FASTA records, or upload a FASTA file above.</div>
								</div>

								{this.state.refFiles?.length > 0 &&
									<div id="ref-files-list" className="pvdb-selected-files">
										<div className="pvdb-selected-head">
											<span>Selected Reference Files:</span>
											<button className="btn btn-sm btn-outline-danger" type="button" onClick={this.clearRefFiles}>Clear Reference Files</button>
										</div>
										<ul className="list-group list-group-flush">
											{this.state.refFiles.map((file, i) => (
												<li key={i} className="list-group-item d-flex justify-content-between align-items-center">
													<span className="pvdb-file-item"><i className="bi bi-file-earmark me-1"></i>{file.name}</span>
													<i className="bi bi-trash text-danger cursor-pointer" onClick={() => this.deleteRefFile(i)}></i>
												</li>
											))}
										</ul>
									</div>
								}
							</div>
						</div>
					</div>

					<div id="side-panel" className="pvdb-side-panel">
						<div id="params-header" className="pvdb-panel-head">
							<h5 className="my-0"><span className="pvdb-step">3</span>Parameters &amp; Output</h5>
						</div>
						<div id="params-content" className="pvdb-panel-body pvdb-side-body">
							<div className="pvdb-options-block">

								<div className="pvdb-subcard">
									<h6>Multi-mapped Reads / Contigs</h6>
									<select className="form-select" id="keep-multimapped" value={this.state.keepMultimapped} onChange={this.setKeepMultimapped}>
										<option value="none">none（默认；丢弃未比对与 MAPQ=0）</option>
										<option value="best">best（丢弃 secondary）</option>
										<option value="all">all（全部保留）</option>
									</select>
									<div className="form-text">
										语义与 MultiVirusConsensus 的 <code>--keep_multimapped</code> 一致；多病毒混合样本建议保持 none。
									</div>
								</div>

								{inputMode === 'contigs' &&
									<div className="pvdb-subcard">
										<h6>Contig Consensus Options</h6>
										<div className="pvdb-grid-2">
											<div>
												<label className="form-label" htmlFor="align-preset">Minimap2 preset</label>
												<select className="form-select" id="align-preset" value={this.state.alignPreset} onChange={this.setAlignPreset}>
													<option value="sr">sr（默认，短读/通用）</option>
													<option value="asm20">asm20（约 80–95% 相似度）</option>
													<option value="asm10">asm10（约 90–95% 相似度）</option>
													<option value="asm5">asm5（&gt;95%，近缘菌株）</option>
												</select>
											</div>
											<div>
												<label className="form-label" htmlFor="contig-min-support">Minimum contig support</label>
												<input id="contig-min-support" className={`form-control ${!this.state.contigMinSupportValid && 'is-invalid'}`} type="number" value={this.state.contigMinSupport} onChange={this.setContigMinSupport} />
											</div>
										</div>
										<div className="form-text">某位点至少需要多少条 contig 支持才呼叫碱基。单 contig 组装设为 1；多条重叠 contig 可设 2 以上。</div>
										<div className="form-check mt-2">
											<input className="form-check-input" type="checkbox" id="use-iupac" checked={this.state.useIupac} onChange={this.setUseIupac} />
											<label className="form-check-label" htmlFor="use-iupac">
												使用 IUPAC 简并码（如 R/Y/K），而非统一 N
											</label>
										</div>
									</div>
								}

								<div className='form-check pvdb-trim-toggle' style={{ opacity: this.state.inputFilesAreFASTQ ? 1 : 0.5 }}>
									<input className="form-check-input" type="checkbox" name="trim-input-fastq" id="trim-input-fastq" data-testid="trim-input-fastq" checked={this.state.trimInput} onChange={this.setTrimInput} disabled={!this.state.inputFilesAreFASTQ} />
									<label className="form-check-label" htmlFor="trim-input-fastq">
										Trim Input FASTQ Sequences
									</label>
								</div>

								<h6 className={`pvdb-fold-toggle ${this.state.trimInput ? '' : 'disabled'}`} id="fastp-arguments">Fastp Trim Arguments <i className={`bi bi-chevron-${this.state.trimInput ? 'up' : 'down'}`}></i></h6>
								<div className={`pvdb-fold-body ${this.state.trimInput ? '' : 'd-none'}`}>
									<div className="pvdb-grid-2">
										<div>
											<label htmlFor="fastp-compression-level" className="form-label">Compression Level (1-9)</label>
											<input id="fastp-compression-level" className={`form-control ${!this.state.fastpCompressionLevelValid && 'is-invalid'}`} type="number" placeholder="Compression Level" value={this.state.fastpCompressionLevel} onChange={this.setFastpCompressionLevel} />
											<div className="form-text">Compression level for gzip output (1-9). 1 is fastest, 9 is smallest (default: {this.state.fastpCompressionLevelDefault})</div>
										</div>
										<div>
											<label htmlFor="trim-front-1" className="form-label"># of Bases to Trim (Front)</label>
											<input id="trim-front-1" data-testid="trim-front-1" className={`form-control ${!this.state.trimFront1Valid && 'is-invalid'}`} type="number" placeholder="# of Bases to Trim (Front)" value={this.state.trimFront1} onChange={this.setTrimFront1} />
											<div className="form-text">Number of bases to trim in the front of every read (default: {this.state.trimFront1Default})</div>
										</div>
										<div>
											<label htmlFor="trim-tail-1" className="form-label"># of Bases to Trim (Tail)</label>
											<input id="trim-tail-1" data-testid="trim-tail-1" className={`form-control ${!this.state.trimTail1Valid && 'is-invalid'}`} type="number" placeholder="# of Bases to Trim (Tail)" value={this.state.trimTail1} onChange={this.setTrimTail1} />
											<div className="form-text">Number of bases to trim in the tail of every read (default: {this.state.trimTail1Default})</div>
										</div>
									</div>
									<div className="form-check mt-2">
										<input className="form-check-input" type="checkbox" name="trim-poly-g" id="trim-poly-g" checked={this.state.trimPolyG} onChange={this.setTrimPolyG} />
										<label className="form-check-label" htmlFor="trim-poly-g">
											Force PolyG Tail Trimming <span style={{ fontSize: '0.75rem' }}>(automatically enabled for Illumina NextSeq/NovaSeq data)</span>
										</label>
									</div>
									<div className="form-check mt-2">
										<input className="form-check-input" type="checkbox" name="trim-poly-x" id="trim-poly-x" checked={this.state.trimPolyX} onChange={this.setTrimPolyX} />
										<label className="form-check-label" htmlFor="trim-poly-x">
											Enable PolyX Trimming in 3&apos; Ends.
										</label>
									</div>
								</div>

								<h6 className="pvdb-fold-toggle" id="additional-arguments" onClick={() => this.toggleAdditionalArgs()}>ViralConsensus Additional Arguments <i className={`bi bi-chevron-${this.state.additionalArgsOpen ? 'up' : 'down'}`}></i></h6>
								<div className={`pvdb-fold-body ${this.state.additionalArgsOpen ? '' : 'd-none'}`}>
									<div className="pvdb-field mb-3">
										<label htmlFor="primer-file" className="form-label">Primer (BED) File</label>
										<input className="form-control" type="file" id="primer-file" onChange={this.selectPrimerFile} />
									</div>
									<div className="pvdb-grid-2">
										<div>
											<label htmlFor="primer-offset" className="form-label">Primer Offset</label>
											<input id="primer-offset" className={`form-control ${!this.state.primerOffsetValid && 'is-invalid'}`} type="number" placeholder="Primer Offset" value={this.state.primerOffset} onChange={this.setPrimerOffset} />
											<div className="form-text">Number of bases after primer to also trim (default: {this.state.primerOffsetDefault})</div>
										</div>
										<div>
											<label htmlFor="min-base-quality" className="form-label">Minimum Base Quality</label>
											<input id="min-base-quality" className={`form-control ${!this.state.minBaseQualityValid && 'is-invalid'}`} type="number" placeholder="Minimum Base Quality" value={this.state.minBaseQuality} onChange={this.setMinBaseQuality} />
											<div className="form-text">Min. base quality (≥1) to count base in counts (default: {this.state.minBaseQualityDefault})</div>
										</div>
										<div>
											<label htmlFor="min-depth" className="form-label">Minimum Depth</label>
											<input id="min-depth" className={`form-control ${!this.state.minDepthValid && 'is-invalid'}`} type="number" placeholder="Minimum Depth" value={this.state.minDepth} onChange={this.setMinDepth} />
											<div className="form-text">Min. depth (≥1) to call base in consensus (default: {this.state.minDepthDefault})</div>
										</div>
										<div>
											<label htmlFor="min-freq" className="form-label">Minimum Frequency</label>
											<input id="min-freq" className={`form-control ${!this.state.minFreqValid && 'is-invalid'}`} type="number" placeholder="Minimum Frequency" value={this.state.minFreq} onChange={this.setMinFreq} />
											<div className="form-text">Min. frequency to call base/insertion in consensus (default: {this.state.minFreqDefault})</div>
										</div>
										<div>
											<label htmlFor="ambig-symbol" className="form-label">Ambiguous Symbol</label>
											<input id="ambig-symbol" className={`form-control ${!this.state.ambigSymbolValid && 'is-invalid'}`} type="text" placeholder="Ambiguous Symbol" value={this.state.ambigSymbol} onChange={this.setAmbigSymbol} />
											<div className="form-text">Symbol to use for ambiguous bases (default: {this.state.ambigSymbolDefault})</div>
										</div>
									</div>
									<div className="form-check mt-2">
										<input className="form-check-input" type="checkbox" name="output-pos-counts" id="output-pos-counts" checked={this.state.genPosCounts} onChange={this.setGenPosCounts} />
										<label className="form-check-label" htmlFor="output-pos-counts">
											Generate Position Counts
										</label>
									</div>
									<div className="form-check mt-2">
										<input className="form-check-input" type="checkbox" name="output-ins-counts" id="output-ins-counts" checked={this.state.genInsCounts} onChange={this.setGenInsCounts} />
										<label className="form-check-label" htmlFor="output-ins-counts">
											Generate Insertion Counts
										</label>
									</div>
								</div>
							</div>

							<div className="pvdb-action-bar">
								<button type="button" className="btn btn-outline-danger" onClick={this.promptResetInput}>Reset Input</button>
								<button type="button" className="btn btn-primary btn-run" onClick={this.run} data-testid='run'>
									<i className="bi bi-play-fill me-1"></i>Run ViralWasm-Consensus
								</button>
							</div>

								<div className="pvdb-demo-inline" id="example-bar">
									<div className="pvdb-demo-inline-main">
										<span className="pvdb-demo-badge">DEMO</span>
										<span className="pvdb-demo-label">
											<strong>Try a built-in example</strong>
											<small>Tomato mosaic leaf curl virus · DNA-A + DNA-B</small>
										</span>
										<div className="pvdb-demo-buttons">
											<button
												type="button"
												className={`btn btn-sm ${this.state.exampleKind === 'reads' ? 'btn-primary' : 'btn-outline-primary'}`}
												onClick={() => this.loadExample('reads')}
												disabled={this.state.exampleLoading}
												data-testid="example-reads"
											>
												<i className="bi bi-file-earmark-text me-1"></i><span>Example · Sequencing reads</span>
											</button>
											<button
												type="button"
												className={`btn btn-sm ${this.state.exampleKind === 'contigs' ? 'btn-primary' : 'btn-outline-primary'}`}
												onClick={() => this.loadExample('contigs')}
												disabled={this.state.exampleLoading}
												data-testid="example-contigs"
											>
												<i className="bi bi-puzzle me-1"></i><span>Example · Assembled contigs</span>
											</button>
										</div>
									</div>
									{(this.state.exampleLoading || this.state.exampleKind || this.state.exampleError) && (
										<div className={`pvdb-example-status ${this.state.exampleError ? 'text-danger' : ''}`} data-testid="example-status">
											{this.state.exampleLoading && <span>Loading example…</span>}
											{!this.state.exampleLoading && this.state.exampleError && <span>{this.state.exampleError}</span>}
											{!this.state.exampleLoading && !this.state.exampleError && this.state.exampleKind && (
												<React.Fragment>
													<i className="bi bi-check-circle-fill me-1"></i>
													<span>{this.state.exampleKind === 'reads' ? 'Example loaded: sequencing reads' : 'Example loaded: assembled contigs'}</span>
													<span className="pvdb-example-meta">· {this.state.panelDoc?.name || 'Tomato mosaic leaf curl virus'} {this.state.inputMode === 'contigs' ? '· asm5' : '· 80× 150 bp'}</span>
													<span className="pvdb-example-hint">→ Click Run ViralWasm-Consensus to start.</span>
												</React.Fragment>
											)}
										</div>
									)}
								</div>

					<div id="output" className={`pvdb-console-section ${this.state.consoleOpen ? '' : 'pvdb-console-collapsed'}`}>
						<div id="output-header" className="pvdb-console-head">
							<label htmlFor="output-text" className="my-0"><h5 className="my-0">Console</h5></label>
							<div className="pvdb-console-head-right">
								{this.state.loading
									? <span className="pvdb-console-state is-running"><img id="loading" src={loading} alt="loading" /><span>Running…</span></span>
									: this.state.errorMessage
										? <span className="pvdb-console-state is-error"><span>Error</span></span>
										: (this.state.done && this.state.timeElapsed)
											? <span className="pvdb-console-state is-done"><span>Done in</span><span>{this.state.timeElapsed} s</span></span>
											: <span className="pvdb-console-state"><span>Ready</span></span>}
								<span className="pvdb-console-preview" id="console-preview" title=""></span>
								<button
									type="button"
									className="btn btn-sm btn-outline-secondary pvdb-console-toggle"
									onClick={this.toggleConsole}
									aria-expanded={this.state.consoleOpen}
								>
									<i className={`bi bi-chevron-${this.state.consoleOpen ? 'up' : 'down'}`}></i>
									<span>{this.state.consoleOpen ? 'Hide log' : 'Show log'}</span>
								</button>
							</div>
						</div>
						<div className="pvdb-console-panel">
							<textarea className="form-control" id="output-text" data-testid="output-text" rows="3" disabled></textarea>
							<div className="pvdb-console-bar">
								<div className="form-check my-0">
									<input className="form-check-input" type="checkbox" id="output-autoscroll" checked={this.state.outputAutoscroll} onChange={this.toggleOutputAutoscroll} />
									<label className="form-check-label ms-1" htmlFor="output-autoscroll">
										Autoscroll with output
									</label>
								</div>
								{this.state.loading &&
									<span className="pvdb-running"><span>Running…</span></span>
								}
							</div>
							{this.state.errorMessage && <div className="alert alert-danger py-2 mt-2 mb-0 text-center">{this.state.errorMessage}</div>}
							<div id="duration" className="pvdb-duration">
								{this.state.timeElapsed &&
									<p id="duration-text" data-testid="duration-text" className="mb-0">Total runtime: {this.state.timeElapsed} seconds</p>
								}
								{this.state.done && this.state.inputChanged &&
									<p className="text-warning text-center mb-0 mt-1">Warning: Form input has changed since last run, run again to download latest output files.</p>
								}
							</div>
						</div>
					</div>
				</div>
						</div>
					</div>
				{hasOutputs &&
					<section id="results" className="pvdb-results">
						<div className="pvdb-results-card">
							<div className="pvdb-results-head">
								<div>
									<h5 className="my-0">Results</h5>
									<span className="pvdb-results-sub">Consensus FASTA, per-reference coverage summary and alignment outputs</span>
								</div>
								{this.state.timeElapsed && <span className="pvdb-runtime"><span>Done in</span><span>{this.state.timeElapsed} s</span></span>}
							</div>

							<div className="pvdb-output-options">
								<span className="pvdb-output-label">Output Files:</span>
								<div className="form-check form-check-inline my-0">
									<input className="form-check-input" type="checkbox" id="compress-single-file" checked={this.state.compressSingle} onChange={this.toggleCompressSingle} />
									<label className="form-check-label" htmlFor="compress-single-file">Compress single-file outputs</label>
								</div>
								<div className="form-check form-check-inline my-0">
									<input className="form-check-input" type="checkbox" id="download-zip" checked={this.state.downloadZip} onChange={this.toggleDownloadZip} />
									<label className="form-check-label" htmlFor="download-zip">ZIP output (Default: GZIP)</label>
								</div>
							</div>

							<div className="pvdb-download-grid">
								{this.state.combinedConsensusFiles &&
									<button type="button" className="btn btn-success w-100" onClick={() => this.downloadFiles('combinedConsensusFiles', 'combined consensus')}>
										<strong>Combined Consensus FASTA</strong><span>Download Combined Consensus FASTA (all segments)</span>
									</button>
								}
								{this.state.consensusFiles &&
									<button type="button" className="btn btn-primary w-100" onClick={() => this.downloadFiles('consensusFiles', 'consensus')}>
										Download Per-Reference Consensus {this.state.consensusFiles.length > 1 && `(${this.state.consensusFiles.length} files)`}
									</button>
								}
								{this.state.summaryFiles &&
									<button type="button" className="btn btn-outline-primary w-100" onClick={() => this.downloadFiles('summaryFiles', 'coverage summary')}>
										Download Coverage Summary (TSV)
									</button>
								}
								{this.state.posCountsFiles &&
									<button type="button" className="btn btn-primary w-100" onClick={() => this.downloadFiles('posCountsFiles', 'position counts')}>
										Download Position Counts {this.state.posCountsFiles.length > 1 && `(${this.state.posCountsFiles.length} files)`}
									</button>
								}
								{this.state.insCountsFiles &&
									<button type="button" className="btn btn-primary w-100" onClick={() => this.downloadFiles('insCountsFiles', 'insertion counts')}>
										Download Insertion Counts {this.state.insCountsFiles.length > 1 && `(${this.state.insCountsFiles.length} files)`}
									</button>
								}
								{this.state.trimmedOutputFiles &&
									<button type="button" className="btn btn-outline-secondary w-100" onClick={() => this.downloadFiles('trimmedOutputFiles', 'trimmed sequences')}>
										Download Trimmed Sequences (FASTP)
									</button>
								}
								{this.state.alignedOutputFiles &&
									<button type="button" className="btn btn-outline-secondary w-100" onClick={() => this.downloadFiles('alignedOutputFiles', 'aligned sequences')}>
										Download Aligned Sequences (Minimap2) {this.state.alignedOutputFiles.length > 1 && `(${this.state.alignedOutputFiles.length} files)`}
									</button>
								}
							</div>


							{panelRows.length > 0 &&
								<div className="pvdb-summary-block">
									<h6>Per-reference Coverage / Consensus</h6>
									<div className="table-responsive">
										<table className="table table-sm table-striped small align-middle mb-2">
											<thead>
												<tr>
													<th>Reference</th>
													<th>Virus / Species</th>
													<th>Segment</th>
													<th>Length</th>
													<th>Alignments</th>
													<th>Breadth %</th>
													<th>Mean depth</th>
													<th>Depth≥D %</th>
													<th>Identity %</th>
													<th>Consensus bp</th>
													<th>N %</th>
													<th>Likely exist</th>
													<th>Status</th>
												</tr>
											</thead>
												<tbody>
													{panelRows.map((row) => (
														<tr
															key={`${row.species}|${row.ref_id}|${row.segment}`}
															className={`${row.best_for_segment === 'yes' ? 'table-success' : ''} ${selectedCovRow && coverageRowKey(row) === coverageRowKey(selectedCovRow) ? 'pvdb-row-active' : ''}`}
															onClick={() => this.setCoverageRef(row)}
															title="Show coverage profile and gaps"
														>
														<td><code>{row.ref_id}</code>{row.best_for_segment === 'yes' && <span className="badge bg-success ms-2">best</span>}</td>
														<td>{row.species || '—'}</td>
														<td>{row.segment}</td>
														<td>{row.ref_length}</td>
														<td>{row.alignments}</td>
														<td>{row.breadth_pct}</td>
														<td>{row.mean_depth}</td>
														<td>{row.depth_ge_pct}</td>
														<td>{row.identity_pct}</td>
														<td>{row.consensus_length}</td>
														<td>{row.consensus_n_pct}</td>
														<td>{row.likely_exists === 'yes' ? <span className="badge bg-primary">yes</span> : 'no'}</td>
														<td>{row.status}</td>
													</tr>
												))}
											</tbody>
										</table>
									</div>
									<p className="form-text mb-0">
										breadth = fraction of reference bases covered; Depth≥D% = fraction of sites with depth ≥ threshold D (min depth for reads, min support for contigs);
										identity = alignment identity (indel-penalised); best = reference with the highest breadth → identity per virus + segment (zero-coverage references excluded).
										<br />
										likely exist = mean depth ≥ 1 and Depth≥D% ≥ 10%, matching the default thresholds in MultiVirusConsensus summary.py (informational only).
										Reads/contigs align only to the best-matching reference, so close relatives within the same segment that receive no alignments are marked no_alignment, which is expected. The summary TSV is included in the downloads.
									</p>
								</div>
							}
							{panelRows.length > 0 && selectedCovRow && covChart && (
								<div className="pvdb-coverage-block" id="coverage-panel" data-testid="coverage-panel">
									<div className="pvdb-coverage-head">
										<div>
											<h6>Coverage profile &amp; gaps</h6>
											<span className="pvdb-coverage-sub">
												<span>Depth across the reference</span> · <span>low-coverage gaps</span> (&lt;{covChart.threshold}×) · <span>ambiguous consensus bases</span>
											</span>
										</div>
									</div>
									<div className="pvdb-cov-refs" role="tablist" aria-label="Coverage reference selector">
										{panelRows.map((row) => {
											const active = coverageRowKey(row) === coverageRowKey(selectedCovRow);
											return (
												<button
													key={coverageRowKey(row)}
													type="button"
													role="tab"
													aria-selected={active}
													className={`pvdb-cov-ref ${active ? 'active' : ''}`}
													onClick={() => this.setCoverageRef(row)}
												>
													<span className="pvdb-cov-ref-id">{row.ref_id}</span>
													{row.segment && row.segment !== 'NA' && <span className="pvdb-cov-ref-seg">{row.segment}</span>}
													<span className="pvdb-cov-ref-breadth">{row.breadth_pct}%</span>
													{row.best_for_segment === 'yes' && <span className="pvdb-cov-ref-best">best</span>}
												</button>
											);
										})}
									</div>
									<div className="pvdb-cov-stats">
										<div className="pvdb-cov-stat"><b>{selectedCovRow.breadth_pct}%</b><span>Breadth</span></div>
										<div className="pvdb-cov-stat"><b>{selectedCovRow.mean_depth}×</b><span>Mean depth</span></div>
										<div className="pvdb-cov-stat"><b>{selectedCovRow.depth_ge_pct}%</b><span>Depth ≥ D</span></div>
										<div className="pvdb-cov-stat"><b>{cov ? `${fmtInt(cov.gap_bases)} bp` : '—'}</b><span><span>Low-depth gaps</span>{cov && cov.gap_count > 0 ? ` · ${cov.gap_count}` : ''}</span></div>
										<div className="pvdb-cov-stat"><b>{selectedCovRow.consensus_n_pct ?? 0}%</b><span><span>Consensus N</span>{cov && cov.consensus_gap_bases > 0 ? ` · ${fmtInt(cov.consensus_gap_bases)} bp` : ''}</span></div>
										<div className="pvdb-cov-stat"><b>{selectedCovRow.identity_pct}%</b><span>Identity</span></div>
									</div>
									<CoverageChart key={coverageRowKey(selectedCovRow)} row={selectedCovRow} />
									<div className="pvdb-gap-summary">
										{cov && cov.gap_count > 0 ? (
											<React.Fragment>
												<span className="pvdb-gap-title"><span>Low-coverage gaps</span> (&lt;{covChart.threshold}×): <b>{fmtInt(cov.gap_bases)} bp</b> / <b>{fmtInt(cov.gap_count)}</b> <span>regions</span></span>
												{cov.gaps.slice(0, 8).map((gap) => (
													<span key={`${gap.start}-${gap.end}`} className="pvdb-gap-chip">{fmtInt(gap.start)}–{fmtInt(gap.end)}</span>
												))}
												{cov.gap_count > 8 && <span className="pvdb-gap-more">+{fmtInt(cov.gap_count - 8)} <span>more</span></span>}
											</React.Fragment>
										) : (
											<span className="pvdb-gap-ok"><i className="bi bi-check-circle-fill"></i><span>No low-coverage gaps</span> <span>(all positions ≥ threshold)</span></span>
										)}
										{cov && cov.consensus_gap_count > 0 &&
											<span className="pvdb-gap-chip pvdb-gap-chip-ambig"><span>Ambiguous consensus</span>: <b>{fmtInt(cov.consensus_gap_bases)} bp</b> / <b>{cov.consensus_gap_count}</b> <span>regions</span></span>}
									</div>
								</div>
							)}
						</div>
					</section>
				}

				<footer className="w-100 text-center px-5">
					Plant panel fork for the Plant Virus Database Platform. Upstream source:&nbsp;
					<a href="https://github.com/niema-lab/ViralWasm-Consensus/" target="_blank" rel="noreferrer">github.com/niema-lab/ViralWasm-Consensus</a> (GPL-3.0).
					<br /><br />
					<span>Citation: Ji D, Aboukhalil R, Moshiri N (2023). &quot;ViralWasm: a client-side user-friendly web application suite for viral genomics.&quot; <i>Bioinformatics</i>. btae018. <a href="https://doi.org/10.1093/bioinformatics/btae018" target="_blank" rel="noreferrer">doi:10.1093/bioinformatics/btae018</a></span>
					<br /><br />
					<span>Also cite ViralConsensus (Moshiri N, 2023), minimap2 (Li H, 2018), fastp (Chen S et al., 2018), and TN93/FastTree/LSD2 where applicable.</span>
					<br /><br />
					<a href="" onClick={this.showOfflineInstructions}>Want to run offline? Click here!</a>
				</footer>

				{
					this.state.showOfflineInstructions &&
					<div id="offline-instructions">
						<div className="card">
							<button type="button" className="btn-close" aria-label="Close" onClick={this.hideOfflineInstructions}></button>
							<div className="card-body">
								<h5 className="card-title text-center mt-3 mb-4">Running ViralWasm-Consensus Offline</h5>
								<div dangerouslySetInnerHTML={{ __html: this.state.offlineInstructions }} />
							</div>
						</div>
					</div>
				}
			</div >
		)
	}
}

export default App
