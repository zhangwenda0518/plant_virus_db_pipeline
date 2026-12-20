"""Dedicated PVDP project queue consumer. Run alongside primer-web; no HTTP listener."""

import logging
import signal
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import agent_chat as chat
from agent_reviews import ReviewQueue
from agent_schedule import PARALLEL

LOG = logging.getLogger("pvdp.project-worker")


def production_queue():
    cfg = chat._load_env()
    root = Path("/var/lib/pvdb-agent")
    tasks = Path(
        chat._env_value(cfg, "PVDB_AGENT_TASKS_DB", str(root / "agent_chat_tasks.db"))
    )
    db = Path(
        chat._env_value(
            cfg, "PVDB_AGENT_WORKSPACE_DB", str(tasks.parent / "agent_workspace.db")
        )
    )
    if not db.is_file():
        # Never silently create a separate queue if the web database was not mounted.
        raise FileNotFoundError("Agent workspace is not initialized")

    def reviewer(_):
        return chat.DeepSeekClient(
            api_key=chat._env_value(cfg, "AI_API_KEY", ""),
            model=chat.default_model(cfg),
        )

    return ReviewQueue(chat.WorkspaceStore(db), tasks, reviewer)


def serve(queue, stop, interval=1.0):
    """Use a wall clock for persistent deadlines and a monotonic clock for local waits."""
    since = time.time()
    heartbeat = 0
    active = set()
    with ThreadPoolExecutor(
        max_workers=PARALLEL, thread_name_prefix="project-check"
    ) as pool:
        while not stop.is_set():
            try:
                if time.monotonic() >= heartbeat:
                    queue.beat(since)
                    heartbeat = time.monotonic() + 5
                finished = {job for job in active if job.done()}
                active -= finished
                for future in finished:
                    if future.exception():
                        LOG.error(
                            "Worker interrupted, lease recovery pending (%s)",
                            type(future.exception()).__name__,
                        )
                if len(active) < PARALLEL and queue.waiting():
                    while len(active) < PARALLEL and not stop.is_set():
                        job = queue.claim()
                        if not job:
                            break
                        active.add(pool.submit(queue.execute, job))
            except sqlite3.OperationalError as exc:
                LOG.warning("Workspace busy or unavailable (%s)", type(exc).__name__)
            stop.wait(interval)
    LOG.info("Worker stopped after draining active jobs")


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    serve(production_queue(), stop)


if __name__ == "__main__":
    main()
