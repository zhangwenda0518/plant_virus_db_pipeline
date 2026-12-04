#!/usr/bin/env python3
"""Regenerate .gz siblings for nginx `gzip_static on`.

Why: `gzip on` makes nginx compress a 16 MB JSON on every request. That costs
~0.3 s of worker CPU each time, blocks the other requests handled by the same
worker, and forces a chunked response with no Content-Length (so browsers
cannot show download progress). With a pre-compressed .gz next to the source,
nginx serves it straight off disk with sendfile, keeps Content-Length, and
never touches the compressor.

Scope: only docs/data/**/*.json — the payloads that actually hurt.
Safety:
  * never deletes a source file;
  * writes to a temp file in the same directory then os.replace() (atomic);
  * skips a file when its .gz is already newer than the source;
  * skips files < MIN_SIZE (gzip overhead is not worth it);
  * uses level 6 (level 9 buys ~1% for ~3x the CPU).

Run from cron every couple of minutes:
  */2 * * * * /usr/bin/nice -n 10 /usr/bin/python3 /opt/plant_virus_db/tools/gz_static_refresh.py >> /var/log/pvdb_gzstatic.log 2>&1
"""

import gzip
import os
import sys
import tempfile
import time

ROOT = os.environ.get(
    "PVDB_DATA_ROOT",
    "/opt/plant_virus_db/plant_virus_db_pipeline/docs/data",
)
MIN_SIZE = 4096
LEVEL = 6
# Skip the taxonomy dumps and anything already compressed.
SKIP_SUFFIX = (".gz", ".zip", ".tar", ".tgz", ".bz2", ".xz", ".png", ".jpg")


def needs_refresh(src: str, dst: str) -> bool:
    try:
        return os.path.getmtime(src) > os.path.getmtime(dst)
    except FileNotFoundError:
        return True


def compress_one(src: str, dst: str) -> int:
    """Write dst = gzip(src) atomically. Returns compressed byte count."""
    d = os.path.dirname(dst) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".gz-", suffix=".tmp")
    os.close(fd)
    try:
        with open(src, "rb") as fin, open(tmp, "wb") as raw:
            # mtime=0 keeps the output byte-identical for identical input.
            with gzip.GzipFile(
                filename="", mode="wb", fileobj=raw, compresslevel=LEVEL, mtime=0
            ) as fout:
                while True:
                    chunk = fin.read(1 << 20)
                    if not chunk:
                        break
                    fout.write(chunk)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dst)
        return os.path.getsize(dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main() -> int:
    if not os.path.isdir(ROOT):
        print("data root not found: %s" % ROOT, file=sys.stderr)
        return 2
    done = skipped = failed = 0
    raw = packed = 0
    t0 = time.time()
    for dirpath, _dirnames, filenames in os.walk(ROOT):
        for name in filenames:
            if not name.endswith(".json") or name.endswith(SKIP_SUFFIX):
                continue
            src = os.path.join(dirpath, name)
            if not os.path.isfile(src):
                continue
            try:
                size = os.path.getsize(src)
            except OSError:
                continue
            if size < MIN_SIZE:
                continue
            dst = src + ".gz"
            if not needs_refresh(src, dst):
                skipped += 1
                continue
            try:
                n = compress_one(src, dst)
            except OSError as exc:
                failed += 1
                print("FAIL %s: %s" % (src, exc), file=sys.stderr)
                continue
            done += 1
            raw += size
            packed += n
            print("%s  %d -> %d" % (src, size, n))
    dt = time.time() - t0
    if done:
        print(
            "done: %d rebuilt, %d up-to-date, %d failed | %.1f MB -> %.1f MB (%.1f%%) in %.1fs"
            % (done, skipped, failed, raw / 1048576, packed / 1048576,
               100.0 * packed / raw if raw else 0.0, dt)
        )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
