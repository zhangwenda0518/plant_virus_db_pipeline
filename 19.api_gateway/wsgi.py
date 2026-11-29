# -*- coding: utf-8 -*-
"""gunicorn 入口：gunicorn -w 2 --threads 4 -b 127.0.0.1:5010 wsgi:app"""
from app import app  # noqa: F401
