import hashlib, json, zlib, time, sys
from concurrent.futures import ProcessPoolExecutor, as_completed
import zabel as z
import numpy as np

out = z.here.parents[2] / "data/out/distribution"


def write(p, data):
    t = p.with_suffix(p.suffix + ".part")
    t.write_bytes(data)
    t.replace(p)


def run(k):
    i = z.paths[k]
    dst = z.root / (k + ".bin")
    meta = z.root / (k + ".json")
    raw = z.root / ({"9-0-0": "rice.zip", "1-0-0": "test.zip"}.get(k, k + ".zip"))
    try:
        v = raw.read_bytes() if raw.exists() else b""
        if zlib.crc32(v) != i.CRC:
            for n in range(3):
                try:
                    v = z.extract(i)
                    break
                except Exception:
                    if n == 2:
                        raise
                    time.sleep(10 * (n + 1))
            if zlib.crc32(v) != i.CRC:
                raise ValueError("source CRC")
            write(raw, v)
        if meta.exists() and dst.exists():
            old = json.loads(meta.read_bytes())
            if hashlib.sha256(dst.read_bytes()).hexdigest() == old["sha256"]:
                return old
        data = z.grid(k, refresh=True)
        a = np.frombuffer(data, "u1")
        valid = a[a != 255]
        if a.size != 1944000 or valid.max() > 100:
            raise ValueError("grid range")
        digest = hashlib.sha256(data).hexdigest()
        if hashlib.sha256(dst.read_bytes()).hexdigest() != digest:
            raise ValueError("disk")
        result = dict(
            file=i.filename,
            sha256=digest,
            valid=int(valid.size),
            minimum=int(valid.min()),
            maximum=int(valid.max()),
            crc=i.CRC,
        )
        write(meta, json.dumps(result).encode())
        return result
    except Exception as e:
        return {"error": str(e)[:200]}


if __name__ == "__main__":
    keys = sorted(
        z.paths,
        key=lambda k: (
            not (z.root / (k + ".json")).exists(),
            not (z.root / (k + ".bin")).exists(),
            int(k.split("-")[1]),
            int(k.split("-")[2]),
        ),
    )
    records = {}
    with ProcessPoolExecutor(3) as pool:
        jobs = {pool.submit(run, k): k for k in keys}
        for f in as_completed(jobs):
            k = jobs[f]
            records[k] = f.result()
            ok = sum("sha256" in v for v in records.values())
            write(
                out / "agri-check.json",
                json.dumps(
                    dict(
                        verified=ok,
                        total=len(keys),
                        processed=len(records),
                        layers=records,
                    ),
                    indent=1,
                ).encode(),
            )
            print(k, ok, records[k].get("error", "OK"), flush=True)
    if ok != 483:
        sys.exit(1)
