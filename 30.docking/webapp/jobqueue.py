#!/usr/bin/env python3
"""全局任务队列: 所有分析工具经此执行, 子进程隔离 + 限并发 + 超时 + 可取消."""
import json
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
VENV_PY = PKG / 'venv' / 'Scripts' / 'python.exe'
BELOW_NORMAL = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)

@dataclass
class Job:
    id: str
    tool: str
    args: dict
    user: str
    status: str = 'queued'   # queued running done failed cancelled
    created: float = field(default_factory=time.time)
    started: float = 0.0
    finished: float = 0.0
    timeout: int = 900
    result: dict = None
    error: str = ''

def run_tool_subprocess(tool, args, timeout):
    r = subprocess.run(
        [str(VENV_PY), '-I', str(HERE / 'tools_runner.py'), tool,
         json.dumps(args, ensure_ascii=False)],
        capture_output=True, text=True, errors='replace',
        timeout=timeout, creationflags=BELOW_NORMAL)
    err = (r.stderr or '')[-400:]
    for line in reversed(r.stdout.splitlines()):
        if line.startswith('RESULT_JSON: '):
            return json.loads(line[13:]), err
    return dict(ok=False, images=[], text=r.stdout[-400:]), err

class JobQueue:
    def __init__(self, max_workers=1, default_timeout=900):
        self.pending = []
        self.jobs = {}
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.max_workers = max_workers
        self.default_timeout = default_timeout
        self.running = 0
        for _ in range(max_workers):
            t = threading.Thread(target=self._worker, daemon=True)
            t.start()

    def submit(self, tool, args, user='anon', timeout=None):
        j = Job(id=uuid.uuid4().hex[:10], tool=tool, args=args, user=user,
                timeout=timeout or self.default_timeout)
        with self.lock:
            self.jobs[j.id] = j
            self.pending.append(j.id)
        self.wake.set()
        return j.id

    def position(self, jid):
        with self.lock:
            if jid in self.pending:
                return self.pending.index(jid) + 1
        return 0

    def cancel(self, jid):
        with self.lock:
            j = self.jobs.get(jid)
            if not j or j.status != 'queued':
                return False
            j.status = 'cancelled'
            self.pending = [x for x in self.pending if x != jid]
            return True

    def get(self, jid):
        with self.lock:
            return self.jobs.get(jid)

    def snapshot(self, limit=80):
        with self.lock:
            js = sorted(self.jobs.values(), key=lambda x: -x.created)[:limit]
            return [dict(id=j.id, tool=j.tool, user=j.user, status=j.status,
                         timeout=j.timeout,
                         created=j.created, started=j.started, finished=j.finished,
                         error=j.error,
                         images=(j.result or {}).get('images', []),
                         text=(j.result or {}).get('text', '')) for j in js]

    def wait(self, jid, timeout=1800):
        t0 = time.time()
        while time.time() - t0 < timeout:
            j = self.jobs.get(jid)
            if j and j.status in ('done', 'failed', 'cancelled'):
                return j
            time.sleep(0.6)
        return self.jobs.get(jid)

    def _worker(self):
        while True:
            jid = None
            with self.lock:
                for x in self.pending:
                    if self.jobs[x].status == 'queued':
                        jid = x
                        break
            if not jid:
                self.wake.wait(2.0)
                self.wake.clear()
                continue
            with self.lock:
                j = self.jobs[jid]
                if j.status == 'cancelled':
                    self.pending = [x for x in self.pending if x != jid]
                    continue
                j.status = 'running'
                j.started = time.time()
            try:
                result, err = run_tool_subprocess(j.tool, j.args, j.timeout)
                j.result = result
                if err:
                    j.error = err
                j.status = 'done' if result.get('ok') else 'failed'
                if not result.get('ok'):
                    j.error = j.error or str(result.get('text', ''))[:300]
            except subprocess.TimeoutExpired:
                j.status = 'failed'
                j.error = 'job timeout after %ds' % j.timeout
            except Exception as e:
                j.status = 'failed'
                j.error = str(e)[:400]
            j.finished = time.time()
            self.wake.set()

if __name__ == '__main__':
    q = JobQueue(max_workers=1)
    jid = q.submit('get_top_scores', {'receptor': '7XCD', 'n': 2}, user='selftest')
    j = q.wait(jid, 120)
    print('job:', j.id, j.status, j.error)
    print('result:', str(j.result)[:200])
