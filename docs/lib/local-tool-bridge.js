/* ============================================================
 * Plant Virus DB — browser-local WASM tool bridge
 * ============================================================
 * Loaded by the five browser-local tool pages (SDT, Phylogeny & Synteny,
 * Consensus, WALRUS, Docking).  When the Agent queues a local job via
 * PVDBLocalWorkbench.queueLocalJob(), the page opened with
 * ?pvdb_local_job=<id> consumes the job, pre-fills the tool UI, runs the
 * existing WebAssembly workflow, captures generated downloads into the OPFS
 * workspace outputs/ directory, and records the result as a local-browser
 * task.  Nothing is uploaded to the server Task Center.
 */
(function (global) {
  'use strict';

  var wb = global.PVDBLocalWorkbench;
  if (!wb) return;
  var RUNNER_URL = '/data/browser_tool_runners.json';
  var runnerConfig = null;
  var DEFAULT_RUNNERS = {
    sdt: {path: '/tools/sdt/', status: '#status', run: '#run', downloads: ['#dlTsv', '#dlMat', '#dlSdt', '#downloadAlignedFasta', '#dlPng', '#dlSvg', '#dlCol'], status_output: 'sdt_status.txt'},
    phylo: {path: '/tools/phylo/', status: '#buildStatus', run: '#buildTree', outputs: ['tree.nwk', 'alignment.trimmed.fa', 'phylo_status.txt']},
    consensus: {path: '/tools/wasm-consensus/', status: '#output-text', run: 'button[data-testid="run"]', downloads: '#result button'},
    walrus: {path: '/tools/walrus/app/index.html', ready: '#wasmStatusText', status: '#wasmStatusText'},
    docking: {path: '/docking/wasm/', status: '#statusBadge', run: '#runBtn', downloads: '#downloads a[download]'}
  };
  function runnerFor(toolId) {
    var configured = runnerConfig && runnerConfig.tools && runnerConfig.tools[toolId];
    return configured || DEFAULT_RUNNERS[toolId] || {};
  }
  function find(selectorOrId) {
    if (!selectorOrId) return null;
    var text = String(selectorOrId);
    return text.charAt(0) === '#' || text.indexOf('[') >= 0 || text.indexOf(' ') >= 0
      ? document.querySelector(text) : document.getElementById(text);
  }
  async function loadRunnerConfig() {
    try {
      var response = await global.fetch(RUNNER_URL, {headers: {'Accept': 'application/json'}});
      if (!response.ok) return null;
      var doc = await response.json();
      if (doc && doc.tools && typeof doc.tools === 'object') runnerConfig = doc;
    } catch (e) { /* defaults remain active */ }
    return runnerConfig;
  }

  function toolFromLocation() {
    var path = String(global.location.pathname || '');
    if (path.indexOf('/tools/sdt') === 0) return 'sdt';
    if (path.indexOf('/tools/phylo') === 0) return 'phylo';
    if (path.indexOf('/tools/wasm-consensus') === 0) return 'consensus';
    if (path.indexOf('/tools/walrus') === 0) return 'walrus';
    if (path.indexOf('/docking/wasm') === 0) return 'docking';
    return '';
  }

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function waitFor(predicate, timeoutMs, intervalMs, ctx) {
    return new Promise(function (resolve, reject) {
      var started = Date.now();
      function check() {
        if (ctx && ctx.cancelled) { reject(new Error('cancelled')); return; }
        try {
          if (ctx && ctx.alertMessage) throw new Error(ctx.alertMessage);
          var result = predicate();
          if (result) { resolve(result); return; }
        } catch (err) { reject(err); return; }
        if (Date.now() - started > timeoutMs) {
          reject(new Error('timeout after ' + Math.round(timeoutMs / 1000) + 's'));
          return;
        }
        setTimeout(check, intervalMs || 250);
      }
      setTimeout(check, Math.min(300, intervalMs || 250));
    });
  }

  function setValue(id, value, eventName) {
    var el = find(id);
    if (!el) return false;
    var str = String(value);
    if (el.tagName === 'SELECT') {
      var ok = false;
      for (var i = 0; i < el.options.length; i++) {
        if (el.options[i].value === str) { el.value = str; ok = true; break; }
      }
      if (!ok) return false;
    } else if (el.type === 'checkbox') {
      el.checked = str === 'true' || str === '1' || value === true;
    } else {
      el.value = str;
    }
    try { el.dispatchEvent(new Event(eventName || 'change', { bubbles: true })); } catch (e) {}
    return true;
  }

  function makeFile(name, content, mime) {
    var safe = String(name || 'input.txt').replace(/[\\/:*?"<>|]+/g, '_');
    return new File([content == null ? '' : content], safe, {
      type: mime || 'text/plain'
    });
  }

  function setFiles(input, files) {
    if (!input || !files || !files.length) return false;
    try {
      var dt = new DataTransfer();
      for (var i = 0; i < files.length; i++) dt.items.add(files[i]);
      input.files = dt.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    } catch (e) {
      return false;
    }
  }

  function extOf(name) {
    var low = String(name || '').toLowerCase();
    if (low.slice(-3) === '.gz') low = low.slice(0, -3);
    var idx = low.lastIndexOf('.');
    return idx >= 0 ? low.slice(idx) : '';
  }

  function banner() {
    var el = document.getElementById('pvdb-local-bridge-banner');
    if (el) return el;
    el = document.createElement('div');
    el.id = 'pvdb-local-bridge-banner';
    el.setAttribute('role', 'status');
    el.style.cssText = 'position:fixed;z-index:2147483647;right:14px;bottom:14px;max-width:460px;' +
      'background:#123f5a;color:#fff;padding:10px 13px;border-radius:10px;font:12.5px/1.5 ' +
      '-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;box-shadow:0 6px 22px rgba(0,0,0,.25);';
    document.body.appendChild(el);
    return el;
  }

  function showBanner(text, isError, extraHtml) {
    if (!document.body) return;
    var el = banner();
    el.style.background = isError ? '#7f1d1d' : '#123f5a';
    el.textContent = '';
    var span = document.createElement('div');
    span.textContent = text;
    el.appendChild(span);
    if (extraHtml) {
      var link = document.createElement('a');
      link.href = '/local-workbench.html';
      link.textContent = extraHtml;
      link.style.cssText = 'color:#a7e3ff;text-decoration:underline;display:inline-block;margin-top:4px;';
      el.appendChild(link);
    }
  }

  function installCapture(ctx, captureOutput) {
    var origCreate = URL.createObjectURL;
    var blobUrls = new Map();
    if (origCreate) {
      URL.createObjectURL = function (obj) {
        var url = origCreate.call(URL, obj);
        try { blobUrls.set(url, obj); } catch (e) {}
        return url;
      };
    }
    function onClick(ev) {
      if (!ctx.active) return;
      var target = ev.target;
      var a = target && target.closest ? target.closest('a[download]') : null;
      if (!a) return;
      var href = a.getAttribute('href') || a.href || '';
      var blob = blobUrls.get(a.href) || blobUrls.get(href);
      if (!blob) return;
      ev.preventDefault();
      ev.stopPropagation();
      var name = a.getAttribute('download') || ('output_' + Date.now() + '.bin');
      captureOutput(name, blob);
    }
    document.addEventListener('click', onClick, true);
    return function restore() {
      document.removeEventListener('click', onClick, true);
      if (origCreate) URL.createObjectURL = origCreate;
    };
  }

  function makeContext() {
    return {
      active: true,
      cancelled: false,
      alertMessage: '',
      status: function (text) {
        if (this.active) showBanner('PVDB local job: ' + text, false, 'Open workspace');
      }
    };
  }

  // ------------------------------------------------------------------ SDT
  async function runSdt(job, ctx, appendOutput) {
    var cfg = runnerFor('sdt');
    var params = job.params || {};
    var input = find((cfg.inputs && cfg.inputs[0] && cfg.inputs[0].selector) || '#input');
    var runBtn = find(cfg.run || '#run');
    var statusEl = find(cfg.status || '#status');
    await waitFor(function () { return input && runBtn && statusEl; }, 20000, 250, ctx);
    if (params.mode) {
      setValue((cfg.params && cfg.params.mode) || '#modeSelect', params.mode, 'change');
      await sleep(80);
    }
    if (params.metric) setValue((cfg.params && cfg.params.metric) || '#metricSelect', params.metric, 'change');
    if (params.order_mode) setValue((cfg.params && cfg.params.order_mode) || '#orderMode', params.order_mode, 'change');
    if (params.codon_table) setValue('#codonTable', params.codon_table, 'change');
    var threshold = params.cluster_threshold != null ? params.cluster_threshold : params.threshold;
    if (threshold != null) setValue('threshold', threshold, 'input');
    input.value = String(job.inputs[0].content || '');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(120);
    ctx.status('running SDT (MUSCLE wasm + NJ)…');
    runBtn.click();
    await waitFor(function () {
      var txt = String(statusEl.textContent || '').trim();
      if (/^Error:/i.test(txt) || /^Codon input:/i.test(txt) ||
          /Need at least|Too many sequences|Empty sequence/.test(txt)) {
        throw new Error(txt);
      }
      return new RegExp(cfg.success || '^Done\\b').test(txt);
    }, 20 * 60 * 1000, 300, ctx);
    var ids = (cfg.downloads && cfg.downloads.length) ? cfg.downloads :
      ['#dlTsv', '#dlMat', '#dlSdt', '#downloadAlignedFasta', '#dlPng', '#dlSvg', '#dlCol'];
    for (var i = 0; i < ids.length; i++) {
      var btn = find(ids[i]);
      if (btn && !btn.disabled) {
        btn.click();
        await sleep(280);
      }
    }
    await appendOutput(cfg.status_output || 'sdt_status.txt', 'SDT status: ' + String(statusEl.textContent || '').trim() + '\n', 'text/plain');
  }

  // ---------------------------------------------------------- Phylogeny
  async function runPhylo(job, ctx, appendOutput) {
    var cfg = runnerFor('phylo');
    var input = find((cfg.inputs && cfg.inputs[0] && cfg.inputs[0].selector) || '#seqInput');
    var buildBtn = find(cfg.run || '#buildTree');
    var status = find(cfg.status || '#buildStatus');
    await waitFor(function () {
      return input && buildBtn && status && global.phyloApp &&
        typeof global.phyloApp.getAlignment === 'function';
    }, 25000, 250, ctx);
    var params = job.params || {};
    if (params.trim_method) setValue((cfg.params && cfg.params.trim_method) || '#trimMethod', params.trim_method, 'change');
    if (params.tree_method) setValue((cfg.params && cfg.params.tree_method) || '#treeMethod', params.tree_method, 'change');
    input.value = String(job.inputs[0].content || '');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(120);
    ctx.status('running Phylogeny & Synteny (MUSCLE + trimAl/FastTree wasm)…');
    buildBtn.click();
    await waitFor(function () {
      var txt = String(status.textContent || '').trim();
      if (status.classList.contains('error') || /^Build failed/i.test(txt) ||
          /Paste at least|Too many sequences|too long/i.test(txt)) {
        throw new Error(txt || 'Phylogeny build failed');
      }
      return new RegExp(cfg.success || '^Done\\b').test(txt);
    }, 20 * 60 * 1000, 300, ctx);
    var app = global.phyloApp || {};
    var nwk = app.lastNewick || (app.state && app.state.treeText) || '';
    if (nwk) await appendOutput('tree.nwk', nwk.endsWith('\n') ? nwk : (nwk + '\n'), 'text/plain');
    var aln = typeof app.getAlignment === 'function' ? app.getAlignment() : '';
    if (aln) await appendOutput('alignment.trimmed.fa', aln, 'text/plain');
    await appendOutput('phylo_status.txt', 'Phylogeny status: ' + String(status.textContent || '').trim() + '\n', 'text/plain');
  }

  // ------------------------------------------------------------ Consensus
  async function runConsensus(job, ctx, appendOutput) {
    await waitFor(function () {
      return document.getElementById('mode-contigs') && document.getElementById('input-files');
    }, 30000, 300, ctx);
    var cfg = runnerFor('consensus');
    var params = job.params || {};
    var inputs = job.inputs || [];
    var refs = inputs.filter(function (x) {
      return x.role === 'reference' || /^ref/i.test(x.name || '') || params.reference === x.name;
    });
    var main = inputs.filter(function (x) { return refs.indexOf(x) < 0; });
    if (!main.length && inputs.length > 1) {
      main = [inputs[0]];
      refs = [inputs[1]];
    }
    var mode = String(params.input_mode || '').toLowerCase();
    if (!mode) {
      var ext = extOf(main[0] && main[0].name);
      mode = ['.fastq', '.fq', '.bam', '.sam'].indexOf(ext) >= 0 ? 'reads' : 'contigs';
    }
    if (mode === 'contigs') {
      var radio = find((cfg.mode && cfg.mode.contigs) || '#mode-contigs');
      if (radio && !radio.checked) { radio.click(); await sleep(250); }
    }
    if (params.contig_min_support != null) setValue('contig-min-support', params.contig_min_support, 'change');
    if (refs.length) {
      var refEl = find((cfg.inputs && cfg.inputs[1] && cfg.inputs[1].selector) || '#reference-file');
      if (refEl) {
        setFiles(refEl, refs.map(function (x) { return makeFile(x.name, x.content, x.mime || 'text/plain'); }));
        await sleep(350);
      }
    }
    var inEl = find((cfg.inputs && cfg.inputs[0] && cfg.inputs[0].selector) || '#input-files');
    if (!inEl) throw new Error('Consensus input file control not found');
    setFiles(inEl, main.map(function (x) { return makeFile(x.name, x.content, x.mime || 'text/plain'); }));
    await sleep(350);
    var runBtn = find(cfg.run || 'button[data-testid="run"]') ||
      Array.prototype.slice.call(document.querySelectorAll('button')).filter(function (b) {
        return /Run ViralWasm-Consensus/i.test(b.textContent || '');
      })[0];
    if (!runBtn) throw new Error('Consensus Run button not found');
    ctx.status('running Consensus Genome (minimap2 / ViralConsensus wasm)…');
    runBtn.click();
    await waitFor(function () {
      var out = find(cfg.status || '#output-text');
      var txt = out ? String(out.value || '') : '';
      var errEl = document.querySelector('.alert-danger');
      if (errEl && String(errEl.textContent || '').trim()) throw new Error(String(errEl.textContent).trim());
      if (/Done! Time Elapsed:/i.test(txt)) return true;
      if (/Invalid input|Error:/i.test(txt) && !/Deleting old files/.test(txt)) {
        // only throw on terminal error lines
        var lines = txt.split(/\r?\n/).filter(function (l) { return /Invalid input|Error:/i.test(l); });
        if (lines.length) throw new Error(lines[lines.length - 1]);
      }
      return false;
    }, 25 * 60 * 1000, 500, ctx);
    // Trigger the result download buttons; anchor click capture saves each blob.
    var dlButtons = Array.prototype.slice.call(document.querySelectorAll(cfg.downloads || '#result button')).filter(function (b) {
      return /^Download\b/i.test(String(b.textContent || '').trim());
    });
    for (var i = 0; i < dlButtons.length; i++) {
      dlButtons[i].click();
      await sleep(450);
    }
    var out = find(cfg.status || '#output-text');
    if (out) await appendOutput('consensus_log.txt', String(out.value || ''), 'text/plain');
  }

  // --------------------------------------------------------------- WALRUS
  async function runWalrus(job, ctx, appendOutput) {
    var cfg = runnerFor('walrus');
    await waitFor(function () {
      return find((cfg.inputs && cfg.inputs[0] && cfg.inputs[0].selector) || '#pasteSeqTextarea') &&
        (typeof global.applyPastedSequences === 'function' || find('#fileInput'));
    }, 30000, 300, ctx);
    // Wait for the WASM worker to finish booting.
    await waitFor(function () {
      var led = find('#wasmLed');
      var txt = String((find(cfg.ready || '#wasmStatusText') || {}).textContent || '');
      if (led && /ready/.test(led.className || '')) return true;
      return /Engine Ready|Ready •/.test(txt) && !/Booting/i.test(txt);
    }, 150000, 400, ctx);
    if (typeof global.setLaunchMode === 'function') global.setLaunchMode('full_auto');
    var labelEl = find('#pasteLabelInput');
    var seqEl = find((cfg.inputs && cfg.inputs[0] && cfg.inputs[0].selector) || '#pasteSeqTextarea');
    if (!labelEl || !seqEl) throw new Error('WALRUS paste controls not found');
    labelEl.value = String(job.inputs[0].name || 'local_job.fa').replace(/\.[^.]+$/, '');
    seqEl.value = String(job.inputs[0].content || '');
    seqEl.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(150);
    ctx.status('running WALRUS full auto pipeline (HyPhy wasm stages 0–4)…');
    if (typeof global.applyPastedSequences === 'function') {
      global.applyPastedSequences();
    } else if (typeof global.openPasteModal === 'function') {
      global.openPasteModal();
      await sleep(150);
      var btns = Array.prototype.slice.call(document.querySelectorAll('#pasteModal button'));
      var go = btns.filter(function (b) { return /Run Stage 0|Admission/i.test(b.textContent || ''); })[0];
      if (go) go.click(); else throw new Error('WALRUS run button not found');
    } else {
      throw new Error('WALRUS launch function unavailable');
    }
    await sleep(250);
    var pf = find('#preflightModal');
    if (pf && /open/.test(pf.className || '')) {
      var proceed = find('#pfBtnProceed');
      if (proceed) proceed.click();
    }
    await waitFor(function () {
      var tab = document.getElementById('tabFullReport');
      var iframe = document.getElementById('reportIframe');
      if (tab && !tab.disabled) return true;
      if (iframe && iframe.getAttribute('srcdoc')) return true;
      // Full-auto can legitimately stop after an early stage (e.g. cohort QA
      // gate) and show "Ready • N/5 Stages Done"; treat that as terminal.
      var txt = String((find(cfg.status || '#wasmStatusText') || {}).textContent || '');
      if (/^Ready • \d+\/5 Stages Done/.test(txt)) return true;
      return false;
    }, 25 * 60 * 1000, 500, ctx);
    await sleep(300);
    var exportNames = cfg.exports || ['exportFullPipelineHtml', 'exportFullPipelineJson',
      'exportStage0CleanFasta', 'exportStage2Newick'];
    var exports = exportNames.map(function (n) { return [n, n]; });
    for (var i = 0; i < exports.length; i++) {
      var fn = global[exports[i][0]];
      if (typeof fn === 'function') {
        try { fn(); } catch (e) { /* optional export */ }
        await sleep(350);
      }
    }
    var finalTxt = String((find(cfg.status || '#wasmStatusText') || {}).textContent || '');
    var fullTab = document.getElementById('tabFullReport');
    var fullDone = !!(fullTab && !fullTab.disabled);
    await appendOutput('walrus_status.txt',
      'WALRUS local job finished for ' + String(job.inputs[0].name || '') + '\n' +
      'status: ' + finalTxt + '\nfull_report: ' + (fullDone ? 'yes' : 'partial') + '\n', 'text/plain');
  }

  // -------------------------------------------------------------- Docking
  async function runDocking(job, ctx, appendOutput) {
    await waitFor(function () {
      return document.getElementById('recFile') && document.getElementById('ligFile') &&
        document.getElementById('runBtn');
    }, 25000, 300, ctx);
    var cfg = runnerFor('docking');
    var inputs = job.inputs || [];
    var rec = inputs.filter(function (x) {
      return x.role === 'receptor' || ['.pdb', '.cif', '.mmcif', '.ent'].indexOf(extOf(x.name)) >= 0;
    })[0];
    var lig = inputs.filter(function (x) {
      return x.role === 'ligand' || ['.sdf', '.mol', '.mol2', '.smi', '.smiles', '.txt'].indexOf(extOf(x.name)) >= 0;
    })[0];
    if (!rec || !lig) throw new Error('Docking needs both a receptor (.pdb/.cif) and a ligand (.sdf/.smi/.txt) input');
    setFiles(find((cfg.inputs && cfg.inputs[0] && cfg.inputs[0].selector) || '#recFile'), [makeFile(rec.name, rec.content, rec.mime || 'text/plain')]);
    setFiles(find((cfg.inputs && cfg.inputs[1] && cfg.inputs[1].selector) || '#ligFile'), [makeFile(lig.name, lig.content, lig.mime || 'text/plain')]);
    await sleep(250);
    var params = job.params || {};
    if (params.exhaustiveness != null) setValue((cfg.params && cfg.params.exhaustiveness) || '#exh', params.exhaustiveness, 'change');
    else if (params.exh != null) setValue((cfg.params && cfg.params.exhaustiveness) || '#exh', params.exh, 'change');
    if (params.engine) setValue((cfg.params && cfg.params.engine) || '#engine', params.engine, 'change');
    var runBtn = find(cfg.run || '#runBtn');
    await waitFor(function () { return !runBtn.disabled; }, 10000, 150, ctx);
    ctx.status('running browser docking (AutoDock Vina wasm)…');
    runBtn.click();
    await waitFor(function () {
      var badge = find(cfg.status || '#statusBadge');
      var txt = String(badge ? badge.textContent : '').trim();
      if (txt === '失败' || /失败|error/i.test(txt)) {
        var line = String((find('#statusLine') || {}).textContent || txt);
        throw new Error(line);
      }
      var res = document.getElementById('resPanel');
      return txt === '完成' || (res && !res.hidden);
    }, 25 * 60 * 1000, 500, ctx);
    var links = Array.prototype.slice.call(document.querySelectorAll(cfg.downloads || '#downloads a[download]'));
    for (var i = 0; i < links.length; i++) {
      links[i].click();
      await sleep(250);
    }
    var scores = [];
    Array.prototype.slice.call(document.querySelectorAll('#scoreRows tr')).forEach(function (tr) {
      scores.push(Array.prototype.slice.call(tr.children).map(function (td) { return String(td.textContent || '').trim(); }));
    });
    var summary = {
      job_id: String((find('#jobNo') || {}).textContent || ''),
      engine: String((find('#engineName') || {}).textContent || ''),
      box_center: String((find('#boxCenter') || {}).textContent || ''),
      box_size: String((find('#boxSize') || {}).textContent || ''),
      elapsed: String((find('#elapsed') || {}).textContent || ''),
      scores: scores
    };
    await appendOutput('docking_summary.json', JSON.stringify(summary, null, 2) + '\n', 'application/json');
  }

  var ADAPTERS = {
    sdt: runSdt,
    phylo: runPhylo,
    consensus: runConsensus,
    walrus: runWalrus,
    docking: runDocking
  };

  async function main() {
    var toolId = toolFromLocation();
    if (!toolId || !ADAPTERS[toolId]) return;
    var params = new URLSearchParams(global.location.search || '');
    var requestedId = params.get('pvdb_local_job');
    if (!requestedId) return;
    await loadRunnerConfig();
    await wb.init();
    var job = wb.consumeLocalJob(toolId, requestedId);
    if (!job) return;
    var ctx = makeContext();
    var task = wb.createTask(toolId, {
      id: job.id,
      title: job.title || toolId,
      params: job.params || {}
    });
    var outputs = [];
    var outputNames = {};
    var pending = [];
    var inputDescs = [];
    var restore = function () {};
    try {
      for (var i = 0; i < job.inputs.length; i++) {
        var inp = job.inputs[i];
        try {
          var d = await wb.writeFile('inputs', inp.name, inp.content, inp.mime || 'text/plain');
          inputDescs.push({ name: d.name, path: d.path, size: d.size, sha256: d.sha256 });
        } catch (e) { /* input workspace save is best-effort */ }
      }
      wb.updateTask(job.id, { inputs: inputDescs, stage: 'running', message: 'Running in browser' });
      showBanner('PVDB local job: ' + toolId + ' — ' + (job.title || 'running'), false, 'Open workspace');
      restore = installCapture(ctx, function (name, blob) {
        var clean = String(name || 'output.bin').replace(/[\\/:*?"<>|]+/g, '_');
        var p = wb.writeFile('outputs', clean, blob, blob.type || 'application/octet-stream').then(function (desc) {
          if (!outputNames[desc.name]) {
            outputNames[desc.name] = true;
            outputs.push({ name: desc.name, path: desc.path, size: desc.size, sha256: desc.sha256, mime: desc.mime, updated: desc.updated });
            wb.updateTask(job.id, { outputs: outputs });
          }
          return desc;
        }).catch(function () {});
        pending.push(p);
        return p;
      });
      async function appendOutput(name, content, mime) {
        var blob = new Blob([content], { type: mime || 'text/plain' });
        return await new Promise(function (resolve) {
          var p = wb.writeFile('outputs', name, blob, mime || 'text/plain').then(function (desc) {
            if (!outputNames[desc.name]) {
              outputNames[desc.name] = true;
              outputs.push({ name: desc.name, path: desc.path, size: desc.size, sha256: desc.sha256, mime: desc.mime, updated: desc.updated });
              wb.updateTask(job.id, { outputs: outputs });
            }
            resolve(desc);
          }).catch(function () { resolve(null); });
          pending.push(p);
        });
      }
      var origAlert = global.alert;
      var origConfirm = global.confirm;
      global.alert = function (msg) {
        ctx.alertMessage = String(msg == null ? '' : msg);
        showBanner('PVDB local job error: ' + ctx.alertMessage, true, 'Open workspace');
      };
      try { global.confirm = function () { return true; }; } catch (e) {}
      var started = Date.now();
      try {
        await ADAPTERS[toolId](job, ctx, appendOutput);
      } finally {
        try { global.alert = origAlert; global.confirm = origConfirm; } catch (e) {}
      }
      await Promise.allSettled(pending);
      await sleep(350);
      // Snapshot any late captured downloads.
      await Promise.allSettled(pending);
      ctx.active = false;
      try { restore(); } catch (e) {}
      var elapsed = Date.now() - started;
      var done = wb.finishTask(job.id, {
        status: 'completed', outputs: outputs, message: 'Completed in browser', elapsed_ms: elapsed
      });
      wb.recordBridgeResult({ task_id: job.id, tool: toolId, status: 'completed', outputs: outputs });
      showBanner('PVDB local job completed: ' + outputs.length + ' output(s) saved to browser workspace.',
        false, 'Open workspace');
      try {
        if (global.history && global.history.replaceState) {
          var u = new URL(global.location.href);
          u.searchParams.delete('pvdb_local_job');
          global.history.replaceState({}, '', u.toString());
        }
      } catch (e) {}
      return done;
    } catch (err) {
      ctx.active = false;
      try { restore(); } catch (e) {}
      try { await Promise.allSettled(pending); } catch (e) {}
      var msg = String((err && err.message) || err || 'local tool failed');
      var failed = wb.finishTask(job.id, {
        status: 'failed', outputs: outputs, error: msg, message: 'Failed in browser'
      });
      wb.recordBridgeResult({ task_id: job.id, tool: toolId, status: 'failed', outputs: outputs, error: msg });
      showBanner('PVDB local job failed: ' + msg, true, 'Open workspace');
      return failed;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { main().catch(function () {}); });
  } else {
    main().catch(function () {});
  }
})(window);
