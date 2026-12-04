# -*- coding: utf-8 -*-
"""端到端计时：virus 切换回调链 pipeline → sync → profile（服务器实测）。"""
import json, sys, time
import urllib.request

BASE = "http://39.106.101.94/explorer"


def post_cb(dep, values, changed):
    outkey = dep["output"]

    def spec(k):
        i, p = k.split("|")
        return {"id": i, "property": p, "value": values.get(k)}

    inputs = [spec(i["id"] + "|" + i["property"]) for i in dep["inputs"]]
    state = [spec(s["id"] + "|" + s["property"]) stale-fix]