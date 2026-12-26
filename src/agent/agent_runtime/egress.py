# -*- coding: utf-8 -*-
"""Model-egress notices for chat attachments and deep analysis.

When a request sends user-supplied sequence/attachment text (or runs deep
analysis, which also sends the gathered evidence bundle) to the configured
model provider, the user must be told where the content goes and be offered
local, model-free alternatives.

Server policy (``PVDB_AGENT_EGRESS_CONSENT``):

* ``enforce`` (default): requests that need consent must carry
  ``egress_ack=true`` (chat body / upload form); otherwise HTTP 428
  ``egress_consent_required`` with the full notice is returned.
* ``warn``: execute, attach the notice to the response, no 428.
* ``off``: no notice, no gate.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

EGRESS_NOTICE_VERSION = "2026-12-26"
EGRESS_POLICY_DEFAULT = "enforce"
POLICY_VALUES = ("enforce", "warn", "off")

LOCAL_ALTERNATIVES: List[Dict[str, str]] = [
    {"key": "local_workbench", "label": "Local Workbench (browser; no upload)",
     "label_zh": "本地工作区（浏览器，不上传）", "url": "/local-workbench.html"},
    {"key": "sdt", "label": "SDT (browser WASM)", "label_zh": "SDT（浏览器 WASM）",
     "url": "/tools/sdt/"},
    {"key": "phylo", "label": "Phylo (browser WASM)", "label_zh": "Phylo（浏览器 WASM）",
     "url": "/tools/phylo/"},
    {"key": "consensus", "label": "Virus Consensus (browser WASM)",
     "label_zh": "病毒共识序列（浏览器 WASM）", "url": "/tools/wasm-consensus/"},
    {"key": "walrus", "label": "WALRUS (browser WASM)", "label_zh": "WALRUS（浏览器 WASM）",
     "url": "/tools/walrus/"},
    {"key": "docking", "label": "Docking (browser WASM)", "label_zh": "分子对接（浏览器 WASM）",
     "url": "/docking/wasm/"},
]


def normalize_policy(value: Any, default: str = EGRESS_POLICY_DEFAULT) -> str:
    raw = str(value or "").strip().lower()
    if raw in ("0", "off", "false", "no", "disabled"):
        return "off"
    if raw in ("warn", "observe", "log"):
        return "warn"
    if raw in POLICY_VALUES:
        return "enforce"
    return default


def chat_notice(*, has_attachments: bool, deep: bool,
                provider_label: str) -> Optional[Dict[str, Any]]:
    """Return the egress notice for a chat turn, or None when nothing leaves the host."""
    reasons = []
    if has_attachments:
        reasons.append("attachments")
    if deep:
        reasons.append("deep_mode")
    if not reasons:
        return None
    en = ("This request sends your question and attachment text/sequence data (including FASTA) "
          "to the model provider (%s) for analysis%s. Use a browser-local tool if the data must "
          "stay on this machine."
          % (provider_label,
             "; deep mode also sends the gathered evidence bundle" if deep else ""))
    zh = ("本次请求会把问题与附件文本/序列数据（含 FASTA）发送给模型提供方（%s）用于分析%s。"
          "如果数据不能离开本机，请改用浏览器本地工具。"
          % (provider_label,
             "；深度模式还会发送收集到的证据" if deep else ""))
    return {
        "version": EGRESS_NOTICE_VERSION,
        "reasons": reasons,
        "sent_to_model": True,
        "model_provider": provider_label,
        "message": en,
        "message_zh": zh,
        "ack_field": "egress_ack",
        "local_alternatives": [dict(x) for x in LOCAL_ALTERNATIVES],
    }


def upload_notice() -> Dict[str, Any]:
    """Return the egress notice shown before / with an upload."""
    en = ("Uploaded files are stored on the PVDP server (auto-cleaned after 30 days). Their text is "
          "sent to the model provider when attached to a question. Use a browser-local tool if the "
          "sequence must not be uploaded.")
    zh = ("上传文件会保存在 PVDP 服务器（30 天后自动清理），并在随问题发送时把文本传给模型提供方。"
          "如果序列不能上传，请改用浏览器本地工具。")
    return {
        "version": EGRESS_NOTICE_VERSION,
        "reasons": ["upload"],
        "stored_on_server": True,
        "message": en,
        "message_zh": zh,
        "ack_field": "egress_ack",
        "local_alternatives": [dict(x) for x in LOCAL_ALTERNATIVES],
    }
