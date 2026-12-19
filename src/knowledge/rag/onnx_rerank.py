# -*- coding: utf-8 -*-
"""ONNX cross-encoder reranker for the 3.5 GB production box.

The torch CrossEncoder path needs ~1.9 GB RSS (plus a 2.2 GB bge-m3 model for
the dense leg) and was rolled back on 39.106 the same day it was tried.  This
backend keeps the same `predict(pairs)` interface on top of onnxruntime +
tokenizers so `hybrid.rerank_passages` does not care which one it gets.

Model: `Xenova/ms-marco-MiniLM-L-6-v2` int8 ONNX (~23 MB), the export of the
`cross-encoder/ms-marco-MiniLM-L-6-v2` weights that measured R@10 0.9060 in
`eval/baselines_run.md`.

    from onnx_rerank import OnnxCrossEncoder
    ce = OnnxCrossEncoder("/opt/.../models/msmarco-minilm-l6-onnx")
    scores = ce.predict([(query, passage), ...])
"""
from __future__ import annotations

import os

import numpy as np


class OnnxCrossEncoder:
    def __init__(self, model_dir: str, max_length: int = 512, batch_size: int = 8,
                 threads: int | None = None):
        from tokenizers import Tokenizer
        import onnxruntime as ort

        model_path = os.path.join(model_dir, "onnx", "model_quantized.onnx")
        if not os.path.exists(model_path):
            model_path = os.path.join(model_dir, "model_quantized.onnx")
        if not os.path.exists(model_path):
            raise FileNotFoundError(model_path)
        tok_path = os.path.join(model_dir, "tokenizer.json")
        if not os.path.exists(tok_path):
            raise FileNotFoundError(tok_path)

        self.tok = Tokenizer.from_file(tok_path)
        self.tok.enable_truncation(max_length=max_length)
        pad_id = self.tok.token_to_id("[PAD]")
        self.tok.enable_padding(pad_id=0 if pad_id is None else pad_id,
                                pad_token="[PAD]")

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or int(
            os.environ.get("ONNX_RERANK_THREADS", "2"))
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(
            model_path, sess_options=so, providers=["CPUExecutionProvider"])
        self.inputs = [i.name for i in self.sess.get_inputs()]
        self.output = self.sess.get_outputs()[0].name
        self.batch_size = max(1, int(batch_size))

    def _feed(self, encs) -> dict:
        ids = np.asarray([e.ids for e in encs], dtype=np.int64)
        mask = np.asarray([e.attention_mask for e in encs], dtype=np.int64)
        types = np.asarray([e.type_ids for e in encs], dtype=np.int64)
        feed = {}
        for name in self.inputs:
            low = name.lower()
            if "input_ids" in low:
                feed[name] = ids
            elif "attention_mask" in low:
                feed[name] = mask
            elif "token_type_ids" in low:
                feed[name] = types
        return feed

    def predict(self, pairs) -> list:
        """Score (query, passage) pairs; higher is better."""
        scores = []
        for i in range(0, len(pairs), self.batch_size):
            chunk = [(str(q), str(p)) for q, p in pairs[i:i + self.batch_size]]
            encs = self.tok.encode_batch(chunk)
            logits = self.sess.run([self.output], self._feed(encs))[0]
            arr = np.asarray(logits, dtype=np.float32).reshape(len(chunk), -1)
            # ms-marco heads emit one regression logit; a 2-class head is
            # scored by its positive column.
            col = 0 if arr.shape[1] == 1 else arr.shape[1] - 1
            scores.extend(arr[:, col].tolist())
        return scores
