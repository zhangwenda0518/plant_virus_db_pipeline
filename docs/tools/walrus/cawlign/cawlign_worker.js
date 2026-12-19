/* Browser worker for the cawlign 0.2.0 WebAssembly build.
 *
 * Input:
 *   {ref: ">name\nSEQ...", queries: ">name\nSEQ...\n..."}
 * Output:
 *   {type: "aligned", fasta: ">...\n"} or {type: "error", error: "..."}
 *
 * The Emscripten filesystem is in-memory; the preloaded scoring/genetic-code
 * resources live under /share/cawlign via --preload-file.
 */
importScripts('cawlign.js');

let modulePromise = null;
let stdout = [];
let stderr = [];

function getModule() {
  if (!modulePromise) {
    modulePromise = createCawlign({
      print: function (line) { stdout.push(String(line)); },
      printErr: function (line) { stderr.push(String(line)); }
    });
  }
  return modulePromise;
}

self.onmessage = async function (event) {
  const data = event.data || {};
  if (data.type !== 'align') return;
  stdout = [];
  stderr = [];
  try {
    const mod = await getModule();
    try { mod.FS.mkdir('/tmp'); } catch (e) { /* already exists */ }
    mod.FS.writeFile('/tmp/reference.fa', String(data.ref || ''));
    mod.FS.writeFile('/tmp/queries.fa', String(data.queries || ''));
    let caught = null;
    const datatype = (data.datatype === 'nucleotide' || data.datatype === 'protein') ? data.datatype : 'codon';
    const args = [
      '-t', datatype,
      '-r', '/tmp/reference.fa',
      '-f', data.format || 'refmap'
    ];
    if (datatype === 'codon') {
      args.push('-s', 'BLOSUM62', '-c', String(data.geneticCode || '1'));
    } else if (datatype === 'nucleotide') {
      // Whole-genome nucleotide mapping: linear-space DP; the quadratic
      // matrix can exceed 4 GB for a 19 kb closterovirus pair.
      args.push('-R', 'silent', '-S', 'linear');
    }
    args.push('-I', '/tmp/queries.fa');
    try {
      mod.callMain(args);
    } catch (e) {
      caught = e;
    }
    const fasta = stdout.join('\n').trim();
    if (!fasta.startsWith('>')) {
      const reason = (caught && caught.message) || stderr.join(' | ') || 'cawlign produced no FASTA';
      throw new Error(reason + ' [stdout=' + stdout.length + ' stderr=' + stderr.slice(0, 3).join(' | ') + ']');
    }
    self.postMessage({ type: 'aligned', fasta: fasta + '\n' });
  } catch (err) {
    self.postMessage({
      type: 'error',
      error: String((err && err.message) || err || 'cawlign WASM failed')
    });
  }
};
