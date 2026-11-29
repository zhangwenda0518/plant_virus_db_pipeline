#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Apply Windows / Python 3.12 compatibility patches to the LucaProtApp bundle.

The upstream release targets Linux + Python 3.9.  On Windows + CPython 3.12:

  * `csv.field_size_limit(sys.maxsize)` raises OverflowError because C `long`
    is 32-bit on Windows.
  * `np.float` / `np.int` aliases no longer exist in NumPy >= 1.24.
  * `torch.load` defaults to `weights_only=True` in torch >= 2.6, which breaks
    loading the SSFN checkpoint and the ESM weight shards.
  * `FullyShardedDataParallel`/`CPUOffload` moved out of `torch.distributed.fsdp`
    import path in torch >= 2.5 (only needed for the GPU path, but the import is
    at module scope so it must at least succeed).

Every patch is idempotent: running twice changes nothing.

Usage:
    python -I patch_compat.py <bundle_dir>
"""
import os
import sys

PATCHES = [
    # (relative path, old snippet, new snippet, label)
    (
        "algorithms/utils.py",
        "csv.field_size_limit(sys.maxsize)",
        "csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))",
        "csv.field_size_limit overflow on Windows",
    ),
    # Upstream keeps the leading '>' in the FASTA header.  Linux tolerates it in a
    # file name, Windows does not (torch.save of "<emb_dir>/>id.pt" -> OSError 22).
    (
        "algorithms/utils.py",
        "header = group.__next__().strip()",
        'header = group.__next__().strip().lstrip(">")',
        "fasta header keeps leading '>'",
    ),
    (
        "algorithms/predict_structure.py",
        "from torch.distributed.fsdp import CPUOffload, FullyShardedDataParallel\n"
        "from torch.distributed.fsdp.wrap import enable_wrap, wrap",
        "try:\n"
        "    from torch.distributed.fsdp import CPUOffload, FullyShardedDataParallel\n"
        "    from torch.distributed.fsdp.wrap import enable_wrap, wrap\n"
        "except Exception:  # torch >= 2.5 on Windows without distributed support\n"
        "    CPUOffload = FullyShardedDataParallel = enable_wrap = wrap = None",
        "torch.distributed.fsdp import path",
    ),
    # tfrecord is only needed for the training / tfrecords data path.  Making it
    # optional avoids dragging in TensorFlow (2 GB) just to run prediction.
    (
        "algorithms/data_loader.py",
        "from tfrecord.torch.dataset import TFRecordDataset, MultiTFRecordDataset",
        "try:\n"
        "    from tfrecord.torch.dataset import TFRecordDataset, MultiTFRecordDataset\n"
        "except ImportError:  # prediction path never touches tfrecords\n"
        "    TFRecordDataset = MultiTFRecordDataset = None",
        "optional tfrecord import",
    ),
]

TORCH_LOAD_FILES = [
    "algorithms/predict_one_sample.py",
    "algorithms/predict_structure.py",
]


def apply_text_patches(root):
    applied = []
    for rel, old, new, label in PATCHES:
        path = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.exists(path):
            applied.append((label, "MISSING FILE"))
            continue
        with open(path, "r", encoding="utf-8", errors="surrogateescape") as fh:
            text = fh.read()
        if new in text:
            applied.append((label, "already patched"))
            continue
        if old not in text:
            applied.append((label, "pattern not found"))
            continue
        text = text.replace(old, new, 1)
        with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.write(text)
        applied.append((label, "patched"))
    return applied


def patch_torch_load(root):
    """Force weights_only=False where a full pickle checkpoint is loaded."""
    applied = []
    for rel in TORCH_LOAD_FILES:
        path = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.exists(path):
            applied.append((rel, "MISSING FILE"))
            continue
        with open(path, "r", encoding="utf-8", errors="surrogateescape") as fh:
            text = fh.read()
        if "torch.load(" not in text:
            applied.append((rel, "no torch.load"))
            continue
        if "weights_only=False" in text:
            applied.append((rel, "already patched"))
            continue
        text = text.replace("torch.load(", "torch.load(weights_only=False, ", 1)
        with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.write(text)
        applied.append((rel, "patched torch.load"))
    return applied


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = os.path.abspath(sys.argv[1])
    if not os.path.isdir(root):
        print("not a directory: %s" % root)
        return 2
    for label, status in apply_text_patches(root) + patch_torch_load(root):
        print("  %-52s %s" % (label, status))
    return 0


if __name__ == "__main__":
    sys.exit(main())
