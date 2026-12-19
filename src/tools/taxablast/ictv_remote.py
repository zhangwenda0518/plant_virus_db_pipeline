# -*- coding: utf-8 -*-
"""ICTV TaxaBLAST 公共服务客户端。

不依赖本地镜像：从 https://ictv.global/search/taxablast 页面读取公开的
Drupal settings（appServerURL + authToken），再按页面自身的调用方式访问
https://app.ictv.global 的 REST 接口。

注意：
  * 这是 ICTV 官网前端使用的接口，不是对外承诺的稳定 API；token、路径、
    返回结构都可能随官网改版变化。
  * 使用前应确认 ICTV 的许可/使用条款；生产环境建议先向 ICTV 申请授权。
  * 本模块只应在服务端调用，token 不得下发给浏览器或写入日志。
"""

import base64
import gzip
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request

PAGE_URL = "https://ictv.global/search/taxablast"
USER_AGENT = (
    "Mozilla/5.0 (compatible; PlantVirusDB-TaxaBLAST/1.0; "
    "+https://39.106.101.94/)"
)
SETTINGS_RE = re.compile(
    r'<script type="application/json" data-drupal-selector="drupal-settings-json">'
    r"(.*?)</script>",
    re.S,
)


class RemoteError(RuntimeError):
    pass


def anonymous_uid(owner: str) -> str:
    """把本站访客/账号映射成 ICTV 接口接受的稳定数字 UID。

    ICTV 的 job.user_uid 是有符号 32 位整数，必须 < 2^31；取 10 位时间戳
    量级的数值，既满足约束，也避开真实 Drupal uid 常见的低位段。
    """
    digest = hashlib.sha256(("pvdb-taxablast:" + (owner or "anonymous")).encode("utf-8")).hexdigest()
    return str(int(digest[:8], 16) % 1_000_000_000 + 1_000_000_000)


class IctvClient:
    def __init__(self, page_url=PAGE_URL, timeout=60, csrf_ttl=300, settings_ttl=3600):
        self.page_url = page_url
        self.timeout = timeout
        self.csrf_ttl = csrf_ttl
        self.settings_ttl = settings_ttl
        self._lock = threading.Lock()
        self._app_url = None
        self._token = None
        self._settings_at = 0.0
        self._csrf = None
        self._csrf_at = 0.0
        self.last_error = None

    # ------------------------------------------------------------ HTTP
    def _open(self, url, data=None, headers=None, method=None):
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        req.add_header("User-Agent", USER_AGENT)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            except Exception:
                pass
            raise RemoteError(f"ICTV HTTP {exc.code}: {body[:300].decode('utf-8', 'replace')}")
        except urllib.error.URLError as exc:
            raise RemoteError(f"ICTV connection failed: {exc.reason}")
        except Exception as exc:  # noqa: BLE001
            raise RemoteError(f"ICTV request failed: {type(exc).__name__}: {exc}")

    def _load_settings(self):
        html = self._open(self.page_url, headers={"Accept": "text/html"}).decode(
            "utf-8", "replace"
        )
        match = SETTINGS_RE.search(html)
        if not match:
            raise RemoteError("ICTV page does not contain Drupal settings")
        try:
            settings = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise RemoteError(f"ICTV Drupal settings are invalid JSON: {exc}")
        app_url = (settings.get("appServerURL") or "").rstrip("/")
        token = settings.get("authToken") or ""
        if not app_url.startswith("https://") or not token:
            raise RemoteError("ICTV settings are missing appServerURL/authToken")
        self._app_url = app_url
        self._token = token
        self._settings_at = time.time()

    def _ensure_settings(self, force=False):
        with self._lock:
            if force or not self._token or time.time() - self._settings_at > self.settings_ttl:
                self._load_settings()

    def _ensure_csrf(self, force=False):
        self._ensure_settings(force)
        with self._lock:
            if not force and self._csrf and time.time() - self._csrf_at < self.csrf_ttl:
                return self._csrf
            url = f"{self._app_url}/session/token"
            raw = self._open(url, headers={"Authorization": f"Bearer {self._token}"})
            token = raw.decode("utf-8", "replace").strip()
            if not token:
                raise RemoteError("ICTV returned an empty CSRF token")
            self._csrf = token
            self._csrf_at = time.time()
            return token

    def _post(self, path, payload):
        last_exc = None
        for attempt in (0, 1):
            csrf = self._ensure_csrf(force=attempt == 1)
            url = f"{self._app_url}/{path.lstrip('/')}"
            body = json.dumps(payload).encode("utf-8")
            headers = {
                "Authorization": f"Bearer {self._token}",
                "X-CSRF-TOKEN": csrf,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            try:
                raw = self._open(url, data=body, headers=headers, method="POST")
                return json.loads(raw.decode("utf-8"))
            except (RemoteError, json.JSONDecodeError) as exc:
                last_exc = exc
                text = str(exc)
                if attempt == 0 and any(k in text for k in ("401", "403", "CSRF", "token")):
                    continue
                break
        raise RemoteError(str(last_exc) if last_exc else "ICTV request failed")

    # ------------------------------------------------------------ API
    def probe(self):
        try:
            self._ensure_csrf()
            self.last_error = None
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            return False

    def submit(self, files, task, max_hsps, max_target_seqs, job_name, user_uid):
        """files: iterable of (filename, fasta_text).  Returns remote job UID."""
        payload = {
            "files": [{"name": name, "contents": contents} for name, contents in files],
            "jobName": (job_name or "")[:200],
            "maxHSPS": int(max_hsps),
            "maxTargetSeqs": int(max_target_seqs),
            "task": task,
            "userEmail": "NO_EMAIL",
            "userUID": str(user_uid),
        }
        data = self._post("upload-sequences", payload)
        if not isinstance(data, dict):
            raise RemoteError("ICTV upload returned an invalid response")
        if data.get("errorMessage"):
            raise RemoteError(f"ICTV upload rejected: {data['errorMessage']}")
        job_uid = data.get("jobUID")
        if not job_uid:
            raise RemoteError(f"ICTV upload did not return a job UID (status={data.get('status')})")
        return job_uid

    def get_job(self, job_uid):
        data = self._post("get-taxablast-job", {"jobUID": job_uid})
        if not isinstance(data, dict):
            raise RemoteError("ICTV job response is invalid")
        return data

    def get_output_file(self, job_uid, user_uid, filename):
        """Return (bytes, upstream_filename)."""
        data = self._post(
            "get-taxablast-output-file",
            {"filename": filename, "jobUID": job_uid, "userUID": str(user_uid)},
        )
        if not isinstance(data, dict):
            raise RemoteError("ICTV output-file response is invalid")
        if data.get("error"):
            raise RemoteError(f"ICTV output-file error: {data['error']}")
        contents = data.get("contents")
        if not contents:
            raise RemoteError("ICTV output file is empty")
        try:
            raw = base64.b64decode(contents)
            if data.get("isCompressed"):
                raw = gzip.decompress(raw)
        except Exception as exc:  # noqa: BLE001
            raise RemoteError(f"ICTV output file could not be decoded: {exc}")
        return raw, data.get("filename") or filename


client = IctvClient()
