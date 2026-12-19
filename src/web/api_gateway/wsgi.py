# -*- coding: utf-8 -*-
"""gunicorn 入口：gunicorn -c gunicorn.conf.py -w 2 --threads 4 -b 127.0.0.1:5010 wsgi:app

Data warm-up lives in gunicorn.conf.py post_fork: it runs per worker in the
background so a restart binds the port immediately instead of waiting ~13 s for
the master to parse the big indexes before preload/fork.
"""
from app import app  # noqa: F401
