# -*- coding: utf-8 -*-
"""Gunicorn entry point: gunicorn -w 1 --threads 8 wsgi:app"""
from app import app  # noqa: F401
