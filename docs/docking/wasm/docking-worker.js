// AutoDock Vina 1.2.7 (WASM, single-threaded) worker.
// Build: TCMScience studio/vina-wasm (https://github.com/psknlr/TCMScience),
// vendored as vina-1.2.7.js + vina-1.2.7.wasm (Vina/Boost licenses in LICENSES-vina.txt).
import createVina from './vina-1.2.7.js';

let modulePromise = null;

function getVina() {
  if (!modulePromise) {
    modulePromise = (async () => {
      const bytes = await (await fetch(new URL('./vina-1.2.7.wasm', import.meta.url))).arrayBuffer();
      const compiled = await WebAssembly.compile(bytes);
      let rejectInit = null;
      const initFailed = new Promise((_, reject) => { rejectInit = reject; });
      const V = await Promise.race([
        createVina({
          print: () => {},
          printErr: () => {},
          instantiateWasm(imports, receive) {
            WebAssembly.instantiate(compiled, imports).then(
              (instance) => receive(instance),
              (err) => rejectInit(err)
            );
            return {};
          },
        }),
        initFailed,
      ]);
      if (!V || typeof V.run !== 'function') throw new Error('Vina 模块未导出 run');
      return V;
    })();
  }
  return modulePromise;
}

self.onmessage = async (e) => {
  const m = e.data || {};
  if (m.cmd !== 'dock') return;
  const t0 = performance.now();
  try {
    postMessage({ type: 'loading' });
    const V = await getVina();
    postMessage({ type: 'started', loadMs: performance.now() - t0 });
    const result = V.run('dock', m.receptor, m.ligand, {
      sf: 'vina',
      seed: m.seed,
      exhaustiveness: m.exhaustiveness,
      n_poses: 9,
      energy_range: 3.0,
      center: m.center,
      size: m.size,
      spacing: 0.375,
      min_rmsd: 1.0,
      max_evals: 0,
    });
    postMessage({ type: 'done', result, ms: performance.now() - t0 });
  } catch (err) {
    postMessage({ type: 'error', error: String(err && (err.stack || err)) });
  }
};
