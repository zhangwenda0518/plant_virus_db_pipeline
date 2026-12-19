# -*- coding: utf-8 -*-
"""build_contig_index.py — 从 246 rdrp1.mu.fa 的 run→contig 元数据构建独立索引库
输入: work/index/rdrp1_index.tsv(.zst)  列: run, contig(node), length, cov
输出: contig_index.db  表: contig(run, contig, length, depth)
"""
import gzip
import os
import sqlite3
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ZST = os.path.join(HERE, "work", "index", "rdrp1_index.tsv.zst")
TSV = os.path.join(HERE, "work", "index", "rdrp1_index.tsv")
OUT = os.path.join(HERE, "contig_index.db")


def open_stream():
    if os.path.exists(TSV):
        return open(TSV, encoding="utf-8", errors="replace")
    # Python zstandard 流式解压
    import io
    import zstandard as zstd
    fh = open(ZST, "rb")
    dctx = zstd.ZstdDecompressor()
    return io.TextIOWrapper(dctx.stream_reader(fh), encoding="utf-8", errors="replace")


def main():
    if os.path.exists(OUT):
        os.remove(OUT)
    db = sqlite3.connect(OUT)
    db.executescript("""
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        PRAGMA cache_size=-262144;
        CREATE TABLE contig (run TEXT, contig TEXT, length INTEGER, depth REAL);
    """)
    t0 = time.time(); n = 0; batch = []
    f = open_stream()
    for line in f:
        p = line.rstrip("\n").split("\t")
        if len(p) < 4:
            continue
        try:
            batch.append((p[0], p[1], int(p[2]), float(p[3])))
        except ValueError:
            continue
        n += 1
        if len(batch) >= 200000:
            db.executemany("INSERT INTO contig VALUES (?,?,?,?)", batch)
            batch = []
            print("  ", n, flush=True)
    if batch:
        db.executemany("INSERT INTO contig VALUES (?,?,?,?)", batch)
    db.commit()
    print("rows", n, "inserted in", round(time.time() - t0, 1), "s", flush=True)
    print("building index...", flush=True)
    db.execute("CREATE INDEX ix_contig_run ON contig(run)")
    db.commit()
    print("done", round(os.path.getsize(OUT) / 1048576, 1), "MB")
    db.close()


if __name__ == "__main__":
    main()
