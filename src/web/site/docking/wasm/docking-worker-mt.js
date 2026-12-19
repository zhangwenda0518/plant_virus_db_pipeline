// AutoDock Vina 1.2.7 (WASM, pthread build) worker.
// Built from Vina 1.2.7 + Emscripten 4.0.23 + Boost 1.83 headers;
// parallel.h is a std::thread port (see mt/LICENSES-vina.txt).
import createVina from './mt/vina-1.2.7-mt.js';

let modulePromise = null;

function getVina() {
  if (!modulePromise) {
    modulePromise = (async () => {
      // Let Emscripten load and compile the wasm itself: with pthreads it
      // passes the compiled module to its worker pool. A custom
      // instantiateWasm here leaves the pthread workers without a module.
      const V = await createVina({
        print: () => {},
        printErr: () => {},
      });
      if (!V || typeof V.run !== 'function') throw new Error('Vina 1.2.7-mt 模块未导出 run');
      return V;
    })();
  }
  return modulePromise;
}

self.onmessage = async (e) => {
  const m = e.data || {};
  if (m.cmd !== 'dock') return;
  try {
    postMessage({ type: 'loading' });
    const V = await getVina();
    postMessage({ type: 'started' });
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
      cpu: m.cpu,
    });
    postMessage({ type: 'done', result });
  } catch (err) {
    postMessage({ type: 'error', error: String(err && (err.stack || err)) });
  }
};
