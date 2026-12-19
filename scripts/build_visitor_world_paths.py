#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build compact SVG country paths for the homepage visitor map.

Reads data/site/world.json (GeoJSON FeatureCollection) and writes
data/site/visitor_world_paths.json: {country name: "M…L…Z"} with a Mercator
projection into a 1000×500 viewBox. The homepage then only fetches the small
path file plus visitor_map.json and colours countries by unique visitors.

Usage:
    python scripts/build_visitor_world_paths.py
"""
import json
import math
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "site", "world.json")
OUT = os.path.join(ROOT, "data", "site", "visitor_world_paths.json")
W, H = 1000.0, 500.0


def project(lon, lat):
    lon = max(-180.0, min(180.0, float(lon)))
    lat = max(-85.0, min(85.0, float(lat)))
    x = (lon + 180.0) / 360.0 * W
    y = (1.0 - math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0)) / math.pi) / 2.0 * H
    return x, y


def ring_path(ring):
    parts = []
    for i, (lon, lat) in enumerate(ring):
        x, y = project(lon, lat)
        parts.append(("M" if i == 0 else "L") + ("%.1f %.1f" % (x, y)))
    return "".join(parts) + "Z"


def geom_path(geom):
    t = geom.get("type")
    cs = geom.get("coordinates") or []
    if t == "Polygon":
        return "".join(ring_path(r) for r in cs if len(r) >= 3)
    if t == "MultiPolygon":
        return "".join(ring_path(r) for poly in cs for r in poly if len(r) >= 3)
    return ""


def main():
    data = json.load(open(SRC, encoding="utf-8"))
    skip = {"Antarctica", "Fr. S. Antarctic Lands", "Heard I. and McDonald Is."}
    paths = {}
    for f in data["features"]:
        name = (f.get("properties") or {}).get("name") or ""
        if not name or name in skip:
            continue
        d = geom_path(f.get("geometry") or {})
        if d:
            paths[name] = d
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(paths, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s (%d countries, %.1f KB)" %
          (OUT, len(paths), os.path.getsize(OUT) / 1024.0))


if __name__ == "__main__":
    main()
