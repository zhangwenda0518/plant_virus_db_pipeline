'use strict';

const $ = (id) => document.getElementById(id);
const box = $('treeBox');
const statusEl = $('status');
const metaEl = $('meta');
const controlHost = $('controlHost');

const state = {
	treeText: null,
	treeName: 'tree.nwk',
	overlay: null,
	handle: null,
};

function setStatus(text, isError = false) {
	statusEl.textContent = text;
	statusEl.classList.toggle('error', Boolean(isError));
}

function overlayCounts(overlay) {
	if (!overlay || typeof overlay !== 'object') return null;
	const tracks = Array.isArray(overlay.tracks) ? overlay.tracks : [];
	const links = Array.isArray(overlay.links) ? overlay.links : [];
	const genes = tracks.reduce((sum, track) => sum + (Array.isArray(track.genes) ? track.genes.length : 0), 0);
	return { tracks: tracks.length, genes, links: links.length };
}

function launch() {
	if (!state.treeText) {
		setStatus('A Newick tree is required.', true);
		return;
	}
	if (state.handle && typeof state.handle.destroy === 'function') {
		try { state.handle.destroy(); } catch (error) { /* already detached */ }
	}
	state.handle = null;
	box.innerHTML = '';
	if (controlHost) controlHost.innerHTML = '';
	const counts = overlayCounts(state.overlay);
	try {
		state.handle = window.archaeopteryx.launchArchaeopteryx(
			box,
			state.treeName,
			state.treeText,
			{
				layout: 'rectangular',
				nhConfidenceValuesInBrackets: false,
				nhConfidenceValuesAsInternalNames: true,
				enableAccessToDatabases: false,
				enableDownloads: true,
				pngExportScale: 2,
				collapseControlPanel: false,
				genomeOverlay: state.overlay || null,
			}
		);
	} catch (error) {
		box.innerHTML = '<div id="empty">Tree rendering failed. Check the Newick syntax / overlay JSON.</div>';
		metaEl.textContent = 'render failed';
		setStatus(`Render failed: ${error && error.message ? error.message : error}`, true);
		return false;
	}
	const panel = box.querySelector('.aptx-panel');
	if (panel && controlHost) controlHost.appendChild(panel);
	if (counts) {
		metaEl.textContent = `${counts.tracks} tracks · ${counts.genes} genes · ${counts.links} homology links`;
		setStatus(`Tree loaded · ${state.treeName} · overlay ${counts.tracks} tracks / ${counts.links} links`);
	} else {
		metaEl.textContent = 'tree only · no overlay';
		setStatus(`Tree loaded · ${state.treeName}`);
	}
	return true;
}

async function loadDemo() {
	setStatus('Loading demo…');
	try {
		const [tree, overlay] = await Promise.all([
			fetch('demo/example.nwk').then((response) => response.text()),
			fetch('demo/example.overlay.json').then((response) => response.json()),
		]);
		state.treeText = tree;
		state.treeName = 'example.nwk';
		state.overlay = overlay;
		launch();
	} catch (error) {
		setStatus(`Demo failed to load: ${error.message}`, true);
	}
}

function readFile(file, asJson) {
	return new Promise((resolve, reject) => {
		const reader = new FileReader();
		reader.onerror = () => reject(new Error(`Could not read ${file.name}`));
		reader.onload = () => {
			if (!asJson) { resolve(String(reader.result || '')); return; }
			try { resolve(JSON.parse(String(reader.result || ''))); }
			catch (error) { reject(new Error(`${file.name} is not valid JSON`)); }
		};
		reader.readAsText(file);
	});
}

$('loadDemo').addEventListener('click', loadDemo);

$('treeFile').addEventListener('change', async (event) => {
	const file = event.target.files && event.target.files[0];
	if (!file) return;
	try {
		const text = await readFile(file, false);
		if (!text.trim()) throw new Error('Newick file is empty');
		state.treeText = text;
		state.treeName = file.name;
		// A new tree must not inherit the previous/demo overlay: track names
		// usually no longer match and can break the overlay layout.
		state.overlay = null;
		if (launch()) {
			setStatus(`Tree loaded · ${file.name} · upload overlay JSON to add synteny`);
		}
	} catch (error) {
		setStatus(error.message, true);
	}
	event.target.value = '';
});

$('overlayFile').addEventListener('change', async (event) => {
	const file = event.target.files && event.target.files[0];
	if (!file) return;
	try {
		const overlay = await readFile(file, true);
		if (!overlay || typeof overlay !== 'object' || Array.isArray(overlay)) {
			throw new Error('Overlay must be an object: {tracks, links}');
		}
		state.overlay = overlay;
		const counts = overlayCounts(overlay);
		if (!state.treeText) {
			setStatus(`Overlay loaded (${counts.tracks} tracks / ${counts.links} links); upload a Newick tree.`);
			metaEl.textContent = `overlay ready · ${counts.tracks} tracks · ${counts.links} links`;
		} else {
			launch();
		}
	} catch (error) {
		setStatus(error.message, true);
	}
	event.target.value = '';
});

$('clearView').addEventListener('click', () => {
	if (state.handle && typeof state.handle.destroy === 'function') {
		try { state.handle.destroy(); } catch (error) { /* already detached */ }
	}
	state.treeText = null;
	state.overlay = null;
	state.handle = null;
	box.innerHTML = '<div id="empty">Load a Newick tree to start.<br />The demo includes 17 taxa, 141 genes and 129 homology links.</div>';
	if (controlHost) controlHost.innerHTML = '<div class="control-host-empty">Controls appear after a tree is loaded.</div>';
	metaEl.textContent = '–';
	setStatus('Cleared. Load the demo or upload a tree.');
});

// Shared facade for the optional sequence -> alignment -> NJ workflow.
window.phyloApp = { launch, state, setStatus };

// Auto-load the demo once so the page is not empty on first visit.
loadDemo();

