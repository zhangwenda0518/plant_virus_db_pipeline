# -*- coding: utf-8 -*-
"""Signed, hash-chained audit receipts for agent turns and approvals.

Each receipt is an Ed25519-signed canonical JSON envelope (JCS-compatible
canonicalization; the ``jcs`` package is used when installed, otherwise a
deterministic RFC-8785-style subset: sorted keys, UTF-8, no extra whitespace,
no NaN/Infinity).  Receipts form a per-owner hash chain (``prev_hash`` links
to the previous receipt of the same owner) so deletion/reordering breaks
verification.  Only digests/metadata are stored — never raw questions, tool
arguments or answer bodies — so receipts do not duplicate private content.

What a receipt CAN prove:
- attribution: the holder of the Ed25519 key signed this exact canonical
  envelope (possession of the signing key at signing time);
- integrity: any change to the envelope/payload changes the hash/signature;
- order: the per-owner hash chain has not been truncated/re-ordered in the
  middle without breaking a later ``prev_hash``;
- that the server recorded an approval request/decision for an action digest.

What a receipt CANNOT prove:
- that the answer is correct or that a tool returned truthful data;
- that the model or tools actually followed policy (only what was recorded);
- that a human user personally approved (only that the server accepted a
  ``confirm_mutating=true`` request / recorded the pending request);
- non-repudiation against someone who also holds the private signing key.

Keep the key file private; rotate keys by starting a new chain id/key.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:  # RFC 8785 canonicalization if available
    import jcs as _jcs  # type: ignore
except Exception:  # pragma: no cover
    _jcs = None

try:
    from nacl.signing import SigningKey, VerifyKey  # type: ignore
except Exception:  # pragma: no cover
    SigningKey = None
    VerifyKey = None

GENESIS_HASH = "0" * 64


def canonical_json(obj: Any) -> bytes:
    """Deterministic canonical JSON bytes (JCS when package is installed)."""
    if _jcs is not None:
        try:
            out = _jcs.canonicalize(obj)
            return out.encode("utf-8") if isinstance(out, str) else bytes(out)
        except Exception:
            pass
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def sha256_hex(value: Any) -> str:
    if isinstance(value, str):
        raw = value.encode("utf-8")
    elif isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        raw = canonical_json(value)
    return hashlib.sha256(raw).hexdigest()


def _now_iso(ts: Optional[float] = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(),
                                  timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _owner_key(owner: str) -> str:
    return hashlib.sha256(str(owner or "").encode("utf-8")).hexdigest()[:32]


class ReceiptSigner:
    """Ed25519 signer backed by an explicit seed, env var, or key file."""

    def __init__(self, *, key_file: Optional[str] = None, key_hex: Optional[str] = None):
        if SigningKey is None:
            raise RuntimeError("PyNaCl is required for signed receipts")
        seed_hex = ""
        if key_hex:
            seed_hex = str(key_hex).strip()
        elif os.environ.get("PVDB_AGENT_RECEIPT_KEY"):
            seed_hex = str(os.environ["PVDB_AGENT_RECEIPT_KEY"]).strip()
        else:
            path = Path(key_file or os.environ.get("PVDB_AGENT_RECEIPT_KEY_FILE")
                        or (Path.home() / ".pvdb_agent_receipt.key"))
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                try:
                    seed_hex = path.read_text(encoding="utf-8").strip()
                except OSError:
                    seed_hex = ""
            if not seed_hex:
                seed_hex = os.urandom(32).hex()
                try:
                    path.write_text(seed_hex, encoding="utf-8")
                    try:
                        os.chmod(str(path), 0o600)
                    except OSError:
                        pass
                except OSError:
                    pass
        try:
            seed = bytes.fromhex(seed_hex)
            if len(seed) != 32:
                raise ValueError("seed must be 32 bytes")
        except ValueError:
            seed = os.urandom(32)
        self._key = SigningKey(seed)
        self.verify_key = self._key.verify_key
        self.public_key_hex = self.verify_key.encode().hex()
        self.key_id = "ed25519:" + hashlib.sha256(self.verify_key.encode()).hexdigest()[:16]

    def sign(self, data: bytes) -> str:
        sig = self._key.sign(data).signature
        return base64.b64encode(sig).decode("ascii")

    @staticmethod
    def verify_signature(public_key_hex: str, data: bytes, signature_b64: str) -> bool:
        if VerifyKey is None:
            return False
        try:
            vk = VerifyKey(bytes.fromhex(public_key_hex))
            vk.verify(data, base64.b64decode(signature_b64))
            return True
        except Exception:
            return False


class ReceiptStore:
    """SQLite receipt chain, owner-scoped queries, full-chain verification."""

    def __init__(self, path: str, *, signer: Optional[ReceiptSigner] = None,
                 key_file: Optional[str] = None):
        self.path = str(path)
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self.signer = signer or ReceiptSigner(key_file=key_file or (self.path + ".key"))
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _session(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init(self) -> None:
        with self._lock, self._session() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS agent_receipts ("
                "seq INTEGER PRIMARY KEY AUTOINCREMENT, receipt_id TEXT NOT NULL UNIQUE, "
                "owner_key TEXT NOT NULL, action_type TEXT NOT NULL, "
                "action_digest TEXT NOT NULL, payload_json TEXT NOT NULL, "
                "prev_hash TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, "
                "signature TEXT NOT NULL, key_id TEXT NOT NULL, public_key TEXT NOT NULL, "
                "created_at TEXT NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_receipts_owner "
                         "ON agent_receipts(owner_key, seq)")

    @staticmethod
    def _envelope(owner_key: str, action_type: str, action_digest: str,
                  payload: Dict[str, Any], prev_hash: str, created_at: str) -> Dict[str, Any]:
        return {"v": 1, "owner_key": owner_key, "action_type": action_type,
                "action_digest": action_digest, "payload": payload,
                "prev_hash": prev_hash, "created_at": created_at}

    @staticmethod
    def _row(row: sqlite3.Row) -> Dict[str, Any]:
        return {"seq": int(row["seq"]), "receipt_id": row["receipt_id"],
                "action_type": row["action_type"], "action_digest": row["action_digest"],
                "prev_hash": row["prev_hash"], "hash": row["hash"],
                "signature": row["signature"], "key_id": row["key_id"],
                "public_key": row["public_key"], "created_at": row["created_at"]}

    def record(self, owner: str, action_type: str, action: Any,
               payload: Optional[Dict[str, Any]] = None,
               created_at: Optional[str] = None) -> Dict[str, Any]:
        owner_key = _owner_key(owner)
        action_type = str(action_type or "action").strip()[:80] or "action"
        action_digest = sha256_hex(action)
        payload_clean = payload if isinstance(payload, dict) else {}
        payload_json = canonical_json(payload_clean).decode("utf-8")
        ts = str(created_at or _now_iso())
        with self._lock, self._session() as conn:
            last = conn.execute(
                "SELECT hash FROM agent_receipts WHERE owner_key=? ORDER BY seq DESC LIMIT 1",
                (owner_key,)).fetchone()
            prev_hash = last["hash"] if last is not None else GENESIS_HASH
            envelope = self._envelope(owner_key, action_type, action_digest,
                                      payload_clean, prev_hash, ts)
            canonical = canonical_json(envelope)
            digest = hashlib.sha256(canonical).hexdigest()
            signature = self.signer.sign(canonical)
            receipt_id = "rcpt_" + digest[:20]
            conn.execute(
                "INSERT INTO agent_receipts(receipt_id, owner_key, action_type, action_digest, "
                "payload_json, prev_hash, hash, signature, key_id, public_key, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (receipt_id, owner_key, action_type, action_digest, payload_json,
                 prev_hash, digest, signature, self.signer.key_id,
                 self.signer.public_key_hex, ts))
            row = conn.execute("SELECT * FROM agent_receipts WHERE receipt_id=?",
                               (receipt_id,)).fetchone()
        return self._row(row)

    def list(self, owner: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_receipts WHERE owner_key=? ORDER BY seq ASC LIMIT ?",
                (_owner_key(owner), max(1, min(500, int(limit or 100))))).fetchall()
        return [self._row(r) for r in rows]

    def get(self, owner: str, receipt_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_receipts WHERE owner_key=? AND receipt_id=?",
                (_owner_key(owner), str(receipt_id))).fetchone()
        return self._row(row) if row else None

    def verify(self, owner: Optional[str] = None) -> Dict[str, Any]:
        """Verify signatures, hashes, and the per-owner chain (optional owner filter)."""
        errors: List[Dict[str, Any]] = []
        with self._connect() as conn:
            if owner is None:
                rows = conn.execute("SELECT * FROM agent_receipts ORDER BY seq ASC").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_receipts WHERE owner_key=? ORDER BY seq ASC",
                    (_owner_key(owner),)).fetchall()
        last_hash: Dict[str, str] = {}
        head_hash = GENESIS_HASH
        for row in rows:
            owner_key = row["owner_key"]
            expected_prev = last_hash.get(owner_key, GENESIS_HASH)
            if row["prev_hash"] != expected_prev:
                errors.append({"seq": int(row["seq"]), "receipt_id": row["receipt_id"],
                               "error": "prev_hash_mismatch"})
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except (TypeError, ValueError):
                payload = None
                errors.append({"seq": int(row["seq"]), "receipt_id": row["receipt_id"],
                               "error": "payload_not_json"})
            envelope = self._envelope(owner_key, row["action_type"], row["action_digest"],
                                      payload if isinstance(payload, dict) else {},
                                      row["prev_hash"], row["created_at"])
            canonical = canonical_json(envelope)
            recomputed = hashlib.sha256(canonical).hexdigest()
            if recomputed != row["hash"]:
                errors.append({"seq": int(row["seq"]), "receipt_id": row["receipt_id"],
                               "error": "hash_mismatch"})
            if not ReceiptSigner.verify_signature(row["public_key"], canonical, row["signature"]):
                errors.append({"seq": int(row["seq"]), "receipt_id": row["receipt_id"],
                               "error": "signature_invalid"})
            if row["receipt_id"] != "rcpt_" + row["hash"][:20]:
                errors.append({"seq": int(row["seq"]), "receipt_id": row["receipt_id"],
                               "error": "receipt_id_mismatch"})
            last_hash[owner_key] = row["hash"]
            head_hash = row["hash"]
        return {"valid": not errors, "count": len(rows), "errors": errors,
                "head_hash": head_hash, "key_id": self.signer.key_id,
                "public_key": self.signer.public_key_hex,
                "algorithm": "Ed25519 + canonical-JSON + sha256 hash chain"}


def args_digest(tool: str, args: Any) -> str:
    return sha256_hex({"tool": str(tool or ""), "args": args if isinstance(args, dict) else {}})


def record_turn_receipt(store: ReceiptStore, owner: str, payload: Dict[str, Any],
                        result: Optional[Dict[str, Any]] = None,
                        *, confirm_mutating: bool = False) -> Dict[str, Any]:
    """Record a privacy-preserving receipt for one agent turn (digests only)."""
    payload = payload if isinstance(payload, dict) else {}
    result = result if isinstance(result, dict) else {}
    answer = str(payload.get("answer") or "")
    steps = payload.get("steps") if isinstance(payload.get("steps"), list) else []
    step_digests = []
    for step in steps[-60:]:
        if not isinstance(step, dict):
            continue
        step_digests.append({
            "step": step.get("step"), "tool": step.get("tool"),
            "is_error": bool(step.get("is_error")),
            "args_digest": sha256_hex({
                "tool": step.get("tool"), "args_keys": step.get("args_keys") or [],
                "query": step.get("query") or {}}),
            "result_digest": sha256_hex(str(step.get("result_preview") or "")),
        })
    action = {"type": "agent_turn", "trace_id": str(payload.get("trace_id") or ""),
              "stopped": str(payload.get("stopped") or ""),
              "answer_sha256": sha256_hex(answer),
              "steps_digest": sha256_hex(step_digests)}
    details = {
        "answer_sha256": sha256_hex(answer), "answer_chars": len(answer),
        "stopped": str(payload.get("stopped") or ""),
        "answer_status": str(payload.get("answer_status") or ""),
        "trace_id": str(payload.get("trace_id") or ""),
        "request_id": str(payload.get("request_id") or ""),
        "tool_calls": len(steps),
        "tool_errors": int(payload.get("tool_errors") or 0),
        "steps": step_digests,
        "citations_count": len(payload.get("citations") or []),
        "verification_status": ((payload.get("verification") or {}).get("status")
                                if isinstance(payload.get("verification"), dict) else ""),
        "confirm_mutating": bool(confirm_mutating),
        "pending_confirmations": int(payload.get("pending_confirmations") or 0),
    }
    turn = store.record(owner, "agent_turn", action, details)
    out = {"turn": turn}
    if bool(payload.get("pending_confirmations")):
        pending = result.get("pending_calls") if isinstance(result.get("pending_calls"), list) else []
        approvals = []
        for call in pending:
            if not isinstance(call, dict):
                continue
            approvals.append(record_approval_receipt(
                store, owner, tool=str(call.get("name") or call.get("tool") or "unknown"),
                args=call.get("args") if isinstance(call.get("args"), dict) else {},
                approved=False, state="requested", trace_id=str(payload.get("trace_id") or ""),
                reason="pending_confirmation"))
        out["approvals"] = approvals
    elif confirm_mutating:
        out["approvals"] = [record_approval_receipt(
            store, owner, tool="_turn", args={"trace_id": payload.get("trace_id"),
                                              "steps_digest": action["steps_digest"]},
            approved=True, state="accepted", trace_id=str(payload.get("trace_id") or ""),
            reason="confirm_mutating=true")]
    return out


def record_approval_receipt(store: ReceiptStore, owner: str, *, tool: str, args: Any,
                            approved: bool, state: str = "", trace_id: str = "",
                            reason: str = "") -> Dict[str, Any]:
    """Record an approval request/decision receipt bound to a tool+args digest."""
    digest = args_digest(tool, args)
    action = {"tool": str(tool or ""), "args": args if isinstance(args, dict) else {}}
    details = {"args_digest": digest, "approved": bool(approved),
               "state": str(state or ""), "trace_id": str(trace_id or ""),
               "reason": str(reason or "")[:200]}
    return store.record(owner, "approval", action, details)


RECEIPT_BOUNDARIES = {
    "can_prove": ["attribution_to_signing_key", "integrity_of_envelope",
                  "per_owner_chain_order", "recorded_approval_request_or_decision"],
    "cannot_prove": ["answer_correctness", "tool_data_truthfulness",
                     "model_or_tool_policy_compliance", "human_identity_of_approver",
                     "non_repudiation_against_key_holder"],
}
