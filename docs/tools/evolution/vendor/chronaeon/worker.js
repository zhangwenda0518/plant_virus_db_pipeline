import init, { WasmChronAeon } from './pkg/chronaeon_wasm.js';

let wasmReady = false;
let core = null;

async function ensureReady() {
  if (!wasmReady) {
    await init();
    wasmReady = true;
  }
  if (!core) {
    core = new WasmChronAeon();
  }
}

async function decodeInputText(msg) {
  if (typeof msg.rawText === 'string' && msg.rawText.length > 0) {
    return msg.rawText;
  }
  if (msg.gzipBuffer) {
    const u8 = msg.gzipBuffer instanceof Uint8Array
      ? msg.gzipBuffer
      : new Uint8Array(msg.gzipBuffer);
    // Detect gzip magic bytes (1F 8B) vs plain UTF-8 text
    if (u8.length >= 2 && u8[0] === 0x1f && u8[1] === 0x8b) {
      if (typeof DecompressionStream === 'undefined') {
        throw new Error('Browser DecompressionStream API unavailable for .gz payload; please decompress locally.');
      }
      const ds = new DecompressionStream('gzip');
      const stream = new Blob([u8]).stream().pipeThrough(ds);
      return await new Response(stream).text();
    }
    return new TextDecoder('utf-8').decode(u8);
  }
  throw new Error('No sequence alignment, Newick tree, or compressed XML payload provided.');
}

function countLeadingZeroBits(bytes) {
  let bits = 0;
  for (let i = 0; i < bytes.length; i++) {
    const b = bytes[i];
    if (b === 0) {
      bits += 8;
    } else {
      bits += Math.clz32(b) - 24;
      break;
    }
  }
  return bits;
}

async function solvePowChallenge({ challenge, difficultyBits = 18, maxIters = 10_000_000, onProgress }) {
  const enc = new TextEncoder();
  const targetBits = Math.max(1, Math.min(32, Number(difficultyBits) || 18));
  for (let nonce = 0; nonce < maxIters; nonce++) {
    const digest = await crypto.subtle.digest('SHA-256', enc.encode(`${challenge}:${nonce}`));
    const u8 = new Uint8Array(digest);
    if (countLeadingZeroBits(u8) >= targetBits) {
      return { nonce: String(nonce), hashHex: Array.from(u8, (b) => b.toString(16).padStart(2, '0')).join('') };
    }
    if (nonce > 0 && nonce % 25000 === 0 && typeof onProgress === 'function') {
      onProgress(nonce);
    }
  }
  throw new Error(`Proof-of-Work exceeded ${maxIters} hashes without meeting ${targetBits}-bit difficulty.`);
}

self.onmessage = async (ev) => {
  const msg = ev.data || {};
  const { id, type } = msg;
  try {
    let result;
    if (type === 'init') {
      await ensureReady();
      result = { ready: true };
    } else if (type === 'reset') {
      if (core) {
        core.free();
        core = null;
      }
      await ensureReady();
      result = { reset: true };
    } else if (type === 'ingest') {
      await ensureReady();
      const rawText = await decodeInputText(msg);
      const t0 = performance.now();
      const jsonStr = core.ingest(rawText, msg.companionText ?? null);
      result = JSON.parse(jsonStr);
      result.ingest_ms = performance.now() - t0;
    } else if (type === 'update_dates') {
      await ensureReady();
      const jsonStr = core.update_dates(JSON.stringify(msg.updates || []));
      result = JSON.parse(jsonStr);
    } else if (type === 'run_stage1') {
      await ensureReady();
      const t0 = performance.now();
      const jsonStr = core.run_stage1(
        msg.rootMode || 'time_decay',
        JSON.stringify(msg.excludeIndices || [])
      );
      result = JSON.parse(jsonStr);
      result.elapsed_ms = performance.now() - t0;
    } else if (type === 'run_stage2') {
      await ensureReady();
      const t0 = performance.now();
      const overrideK = Number.isInteger(msg.overrideK) && msg.overrideK > 0 ? msg.overrideK : -1;
      const dtDays = Number.isFinite(Number(msg.dtWindowDays)) ? Number(msg.dtWindowDays) : 90.0;
      const jsonStr = core.run_stage2(
        overrideK,
        JSON.stringify(msg.quarantineIndices || []),
        dtDays
      );
      result = JSON.parse(jsonStr);
      result.elapsed_ms = performance.now() - t0;
    } else if (type === 'export_beast') {
      await ensureReady();
      const xml = core.export_beast_xml(
        msg.clockType || 'auto',
        Number(msg.chainLength) || 50_000_000,
        JSON.stringify(msg.quarantineIndices || [])
      );
      result = { xml };
    } else if (type === 'solve_pow') {
      result = await solvePowChallenge({
        challenge: msg.challenge,
        difficultyBits: msg.difficultyBits,
        maxIters: msg.maxIters || 10_000_000,
        onProgress: (hashes) => {
          self.postMessage({ id, progress: true, type, hashes });
        },
      });
    } else {
      throw new Error(`Unknown worker message type: ${String(type)}`);
    }
    self.postMessage({ id, ok: true, type, result });
  } catch (err) {
    self.postMessage({
      id,
      ok: false,
      type,
      error: err && err.message ? err.message : String(err),
    });
  }
};
