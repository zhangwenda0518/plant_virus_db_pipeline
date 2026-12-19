#!/usr/bin/env python3
"""Regenerate .gz siblings for nginx `gzip_static on`.

Why: `gzip on` makes nginx compress a 16 MB JSON on every request. That costs
~0.3 s of worker CPU each time, blocks the other requests handled by the same
worker, and forces a chunked response with no Content-Length (so browsers
cannot show download progress). With a pre-compressed .gz next to the source,
nginx serves it straight off disk with sendfile, keeps Content-Length, and
never touches the compressor.

Scope: docs/data/**/*.{json,tsv,csv} — the payloads that actually hurt.
  JSON: no size cap (data endpoints).
  TSV/CSV: <= 8 MB only. That covers the reference tables the browser fetches
  (/reference/ loads Plant_Virus_Ref.nr.Info.tsv, 3.4 MB -> 0.8 MB gzip) while
  skipping the 20–60 MB bulk dumps that are download-only and would just
  double disk usage.
  Brotli: same set, 256 KB–8 MB, written as a sibling .br for `brotli_static`.
  Smaller responses are cheaper to compress dynamically; the 97 MB miRNA dump
  is deliberately out of scope.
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
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.environ.get(
    "PVDB_DATA_ROOT",
    "/opt/plant_virus_db/plant_virus_db_pipeline/docs/data",
)
MIN_SIZE = 4096
LEVEL = 6
EXTENSIONS = (".json", ".tsv", ".csv")
# None = no cap. TSV/CSV cap keeps bulk FASTA-adjacent dumps out of the cron.
MAX_SIZE = {".json": None, ".tsv": 8 << 20, ".csv": 8 << 20}
# Brotli siblings: only medium/large files (small ones are cheaper dynamically),
# capped at 8 MB so the 97 MB miRNA dump is not precompressed.
BR_MIN = 256 << 10
BR_MAX = 8 << 20
BROTLI = shutil.which("brotli")
# Skip the taxonomy dumps and anything already compressed.
SKIP_SUFFIX = (".gz", ".zip", ".tar", ".tgz", ".bz2", ".xz", ".png", ".jpg")


def needs_refresh(src: str, dst: str) -> bool:
    try:
        # Brotli CLI preserves the source mtime but truncates it to whole
        # seconds; a sub-second source timestamp would otherwise rebuild the
        # .br on every cron run. Treat a <=1 s difference as fresh.
        return os.path.getmtime(src) - os.path.getmtime(dst) > 1.0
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


def brotli_one(src: str, dst: str) -> int:
    """Write dst = brotli(src) atomically. Returns compressed byte count."""
    if not BROTLI:
        raise OSError("brotli CLI not found")
    d = os.path.dirname(dst) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".br-", suffix=".tmp")
    os.close(fd)
    try:
        subprocess.run(
            [BROTLI, "-q", "5", "-f", "-o", tmp, src],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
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
    br_done = br_skipped = br_failed = 0
    br_raw = br_packed = 0
    t0 = time.time()
    for dirpath, _dirnames, filenames in os.walk(ROOT):
        for name in filenames:
            ext = os.path.splitext(name)[1].lower()
            if ext not in EXTENSIONS or name.endswith(SKIP_SUFFIX):
                continue
            src = os.path.join(dirpath, name)
            if not os.path.isfile(src):
                continue
            try:
                size = os.path.getsize(src)
            except OSError:
                continue
            cap = MAX_SIZE.get(ext)
            if size < MIN_SIZE or (cap and size > cap):
                continue
            dst = src + ".gz"
            gz_fresh = not needs_refresh(src, dst)
            if gz_fresh:
                skipped += 1
            else:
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
            # Brotli sibling for medium/large files, same freshness contract.
            if BROTLI and BR_MIN <= size <= BR_MAX:
                bdst = src + ".br"
                if not needs_refresh(src, bdst):
                    br_skipped += 1
                else:
                    try:
                        bn = brotli_one(src, bdst)
                    except (OSError, subprocess.CalledProcessError) as exc:
                        br_failed += 1
                        print("BR-FAIL %s: %s" % (src, exc), file=sys.stderr)
                    else:
                        br_done += 1
                        br_raw += size
                        br_packed += bn
                        print("br %s  %d -> %d" % (src, size, bn))
    dt = time.time() - t0
    if done:
        print(
            "done: %d rebuilt, %d up-to-date, %d failed | %.1f MB -> %.1f MB (%.1f%%) in %.1fs"
            % (done, skipped, failed, raw / 1048576, packed / 1048576,
               100.0 * packed / raw if raw else 0.0, dt)
        )
    if br_done:
        print(
            "brotli: %d rebuilt, %d up-to-date, %d failed | %.1f MB -> %.1f MB (%.1f%%)"
            % (br_done, br_skipped, br_failed, br_raw / 1048576,
               br_packed / 1048576, 100.0 * br_packed / br_raw if br_raw else 0.0)
        )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
