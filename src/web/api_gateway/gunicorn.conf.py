# -*- coding: utf-8 -*-
"""Gunicorn config for the read-only API gateway.

Why not --preload: preloading the datasets in the master delays binding the
listening socket by ~13 s on every restart (all requests 502 meanwhile). Here
each worker starts serving immediately, then warms its read-only caches in a
background thread. The two workers are staggered so they don't parse the same
400 MB of TSV at the same instant.

Disable with PVDB_WARM=0.
"""
import os
import threading
import time


def post_fork(server, worker):
    if os.environ.get('PVDB_WARM', '1') == '0':
        return

    delay = 45 + (worker.pid % 2) * 30  # stagger: ~45 s / ~75 s after start

    def _warm():
        time.sleep(delay)
        try:
            import app
            for rel in (
                app._MIRNA_TARGET_FILE,
                app._PVDCDB_FILE,
                'data/site/target_index.json',
                'data/site/antivirals.json',
                'src/tools/rvpsd_structures/webapp/data/structures_index.json',
            ):
                try:
                    app.load_json(rel)
                except Exception:
                    pass
            try:
                import virus360
                virus360._Idx.ensure(app.ROOT)
            except Exception:
                pass
        except Exception:
            pass

    threading.Thread(target=_warm, name='pvdb-warm', daemon=True).start()
