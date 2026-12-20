import requests, zipfile, io, struct, zlib, pathlib

url = "https://zenodo.org/records/5982577/files/agricultural_suitability_v3.zip"
here = pathlib.Path(__file__).resolve().parent
root = here.parents[2] / ".cache/zabel"
root.mkdir(parents=True, exist_ok=True)


def get(a, b):
    r = requests.get(url, headers={"Range": f"bytes={a}-{b}"}, timeout=30)
    assert r.status_code == 206 and len(r.content) == b - a + 1, (
        r.status_code,
        len(r.content),
    )
    return r.content


size = 11441916440
p = root / "tail"
if not p.exists():
    p.write_bytes(get(size - 262144, size - 1))
b = p.read_bytes()
z = zipfile.ZipFile(io.BytesIO(b))
from concurrent.futures import ThreadPoolExecutor

pool = ThreadPoolExecutor(6)


def chunk(pair):
    for retry in range(3):
        try:
            return get(*pair)
        except Exception:
            if retry == 2:
                raise


def fetch(a, b):
    step = 4000000
    return b"".join(
        pool.map(chunk, [(x, min(x + step - 1, b)) for x in range(a, b + 1, step)])
    )


def extract(i):
    a = i.header_offset + size - len(b)
    d = fetch(a, a + i.compress_size + 512)
    s = 30 + sum(struct.unpack_from("<HH", d, 26))
    v = d[s : s + i.compress_size]
    v = zlib.decompress(v, -15) if i.compress_type else v
    assert zlib.crc32(v) == i.CRC
    return v


import numpy as np, threading, sys, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

periods = ["1980-2009_hist"] + [
    f"{y}_rcp{r}"
    for y in ["2010-2039", "2040-2069", "2070-2099"]
    for r in ["2p6", "8p5"]
]
paths = {
    f"{n}-{j}-{w}": z.getinfo(f"{period}{suffix}/plantspecific_suitability_{n}.zip")
    for n in range(1, 24)
    for j, period in enumerate(periods)
    for w, suffix in enumerate(["_r", "_i", ""])
}
lock = threading.Lock()


def grid(key,refresh=False):
    i = paths[key]
    dst = root / (key + ".bin")
    if not refresh and dst.exists() and dst.stat().st_size == 2160 * 900:
        return dst.read_bytes()
    with lock:
        if not refresh and dst.exists() and dst.stat().st_size == 2160 * 900:
            return dst.read_bytes()
        src = root / ({"9-0-0": "rice.zip", "1-0-0": "test.zip"}.get(key, key + ".zip"))
        v = src.read_bytes() if src.exists() else extract(i)
        if zlib.crc32(v) != i.CRC:
            raise ValueError("CRC")
        with zipfile.ZipFile(io.BytesIO(v)) as t:
            hdr = dict(
                line.split()
                for line in t.read(next(n for n in t.namelist() if n.endswith(".hdr")))
                .decode()
                .splitlines()
                if line.strip()
            )
            if [int(hdr[k]) for k in ["ncols", "nrows", "nbits", "NODATA"]] != [
                43200,
                18000,
                8,
                255,
            ]:
                raise ValueError(hdr)
            out = np.full((900, 2160), 255, "u1")
            with t.open(next(n for n in t.namelist() if n.endswith(".bil"))) as f:
                for y in range(0, 900, 10):
                    a = np.frombuffer(f.read(43200 * 200), "u1").reshape(
                        10, 20, 2160, 20
                    )
                    count = (a != 255).sum((1, 3), dtype="uint32")
                    sm = a.sum((1, 3), dtype="uint32") - (400 - count) * 255
                    out[y : y + 10] = np.where(
                        count, np.rint(sm / np.maximum(1, count)), 255
                    )
        tmp = dst.with_suffix(".tmp")
        tmp.write_bytes(out.tobytes())
        tmp.replace(dst)
        print(key, "cached", flush=True)
        return out.tobytes()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") not in ("localhost:8769", "127.0.0.1:8769"):
            return self.send_error(403)
        if self.path == "/":
            body = (here / "zabel.html").read_bytes()
            kind = "text/html; charset=utf-8"
        elif self.path[1:] in paths:
            try:
                body = grid(self.path[1:])
                kind = "application/octet-stream"
            except Exception as e:
                print(e, flush=True)
                return self.send_error(502)
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    if "--warm" in sys.argv:
        for k in sys.argv[2:]:
            grid(k)
    else:
        server = ThreadingHTTPServer(("127.0.0.1", 8769), Handler)
        if "--quiet" not in sys.argv:
            webbrowser.open("http://127.0.0.1:8769/")
        server.serve_forever()
