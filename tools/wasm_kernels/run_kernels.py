"""Run pvdb-kernels.wasm under wasmtime-py and pwasm; print timing + a few metrics."""
import json
import os
import sys
import tempfile
import time

WASM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pvdb-kernels.wasm")


def run_wasmtime(fasta_bytes: bytes) -> tuple[dict, float]:
    from wasmtime import Engine, Store, Module, Linker, WasiConfig

    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "in.fa")
        out = os.path.join(td, "out.json")
        err = os.path.join(td, "err.txt")
        with open(inp, "wb") as fh:
            fh.write(fasta_bytes)

        engine = Engine()
        store = Store(engine)
        wasi = WasiConfig()
        wasi.stdin_file = inp
        wasi.stdout_file = out
        wasi.stderr_file = err
        store.set_wasi(wasi)
        linker = Linker(engine)
        linker.define_wasi()
        module = Module.from_file(engine, WASM)
        inst = linker.instantiate(store, module)

        t0 = time.perf_counter()
        inst.exports(store)["_start"](store)
        dt = time.perf_counter() - t0

        with open(out, "rb") as fh:
            raw = fh.read()
        if not raw:
            with open(err, "r", encoding="utf-8", errors="replace") as fh:
                raise RuntimeError("wasm stderr: " + fh.read()[:500])
        return json.loads(raw), dt


def run_pwasm(fasta_bytes: bytes, timeout_s: float = 300.0) -> tuple[dict, float]:
    from pwasm import decode_module, instantiate
    from pwasm.wasi import WasiLite
    from pwasm.runtime import Limits

    with open(WASM, "rb") as fh:
        module = decode_module(fh.read())
    wasi = WasiLite(stdin=fasta_bytes)
    imports: dict[str, dict] = {}
    for imp in module.imports:
        if imp.kind == "func" and imp.module in ("wasi_snapshot_preview1", "wasi_unstable"):
            has_result = bool(module.types[imp.desc].results)
            imports.setdefault(imp.module, {})[imp.name] = wasi.lookup(imp.name, has_result)
    inst = instantiate(module, imports, limits=Limits(fuel=5_000_000_000))
    wasi.bind(inst)
    t0 = time.perf_counter()
    inst.exports._start()
    dt = time.perf_counter() - t0
    return json.loads(bytes(wasi.stdout)), dt


def summarize(d: dict) -> dict:
    return {
        "n_seqs": d["n_seqs"],
        "n_sites": d["n_sites"],
        "identity_mean": d["identity"]["mean_pct"],
        "identity_min": d["identity"]["min_pct"],
        "S": d["diversity"]["S"],
        "pi": d["diversity"]["pi"],
        "theta_w": d["diversity"]["theta_w"],
        "tajima_d": d["diversity"]["tajima_d"],
        "fu_fs": d["diversity"].get("fu_fs"),
        "Hd": d["diversity"]["Hd"],
        "haplotypes": d["diversity"]["haplotypes"],
        "GC": d["composition"]["GC"],
        "GC3": d["composition"]["GC3"],
        "TsTv": d["composition"]["TsTv"],
        "codons": d["codon_usage"]["n_codons"],
        "ENC": d["codon_usage"].get("enc"),
        "ka_omega": d["ka_ks"].get("mean_omega"),
    }


if __name__ == "__main__":
    path = sys.argv[1]
    with open(path, "rb") as fh:
        data = fh.read()
    which = sys.argv[2] if len(sys.argv) > 2 else "both"
    if which in ("both", "wasmtime"):
        d, dt = run_wasmtime(data)
        print("wasmtime", round(dt * 1000, 1), "ms", json.dumps(summarize(d), ensure_ascii=False))
    if which in ("both", "pwasm"):
        d, dt = run_pwasm(data)
        print("pwasm", round(dt * 1000, 1), "ms", json.dumps(summarize(d), ensure_ascii=False))
