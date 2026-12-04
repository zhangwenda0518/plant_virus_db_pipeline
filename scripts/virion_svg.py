# -*- coding: utf-8 -*-
"""Pure-stdlib SVG renderers for plant-virus schematics.

Design rules (mirrors Contagium / virus-atlas discipline):

* Only fields that are curated are drawn.  ``confidence="established"`` gets a
  concrete particle shape; ``varies`` / ``unknown`` get a dashed generic panel
  marked ``data-confident="false"``.
* Every figure says "Schematic - not to scale" and carries the confidence and
  scope footer.
* No external images, fonts, scripts, CDN or href.  The only ``http://`` string
  in an output file is the SVG XML namespace.
* Deterministic output (no randomness, no timestamps) so builds are diffable.

Public API
----------
``render_virion(spec, title, subtitle="")``
``render_genome(segments, genome_type, title)``
``render_transmission(routes, title)``
``render_distribution(countries, title)``

All functions return a complete ``<svg>...</svg>`` document (UTF-8 str).
``render_genome`` returns ``""`` when there is no segment data.
"""
from __future__ import annotations

import html
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORLD_JSON = ROOT / "docs" / "data" / "world.json"

VIEW_W = 640
VIEW_H = 360
DIST_H = 540

FONT = "'Segoe UI','Noto Sans CJK SC','Microsoft YaHei',Arial,sans-serif"
INK = "#1f2d3a"
MUTED = "#5d6f7e"
FAINT = "#8a9aa8"
PANEL = "#fbfcfd"
BORDER = "#dfe7ed"
ACCENT = "#2b5d86"
ACCENT_LIGHT = "#dbe7f1"

CONF_COLOR = {
    "established": "#1a7f4b",
    "varies": "#a86a00",
    "unknown": "#7a7a7a",
}
CONF_LABEL = {
    "established": "established 已确立",
    "varies": "varies 因类群而异",
    "unknown": "unknown 未策展",
}
SHAPE_LABEL = {
    "rod": "杆状 rod",
    "flexuous": "线状弯曲 flexuous",
    "icosahedral": "二十面体 icosahedral",
    "geminate": "双生 geminate",
    "bacilliform": "杆菌状 bacilliform",
    "bullet": "弹状 bullet",
    "spherical_enveloped": "球形（具包膜）spherical enveloped",
    "filament": "丝状 filament",
    "capsidless": "无衣壳 capsidless",
    "generic": "形态未定 generic",
}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def esc(value) -> str:
    """XML-escape text and attribute values."""
    return html.escape("" if value is None else str(value), quote=True)


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fg(value, digits=1) -> str:
    """Compact number for SVG coordinates."""
    s = ("%." + str(digits) + "f") % _num(value)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _trim_number(value, digits=1) -> str:
    """Like _fg but does not strip a meaningful integer zero."""
    s = ("%." + str(digits) + "f") % _num(value)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s if s else "0"


def _text(x, y, value, size=12, fill=INK, anchor="start", weight="normal",
          opacity=None, extra=""):
    op = "" if opacity is None else ' opacity="%s"' % _fg(opacity)
    return (
        '<text x="%s" y="%s" font-family="%s" font-size="%s" fill="%s" '
        'text-anchor="%s" font-weight="%s"%s%s>%s</text>'
        % (_fg(x), _fg(y), FONT, _fg(size), fill, anchor, weight, op, extra,
           esc(value))
    )


def _wrap(value, width):
    """Greedy wrap by spaces, hard-splitting very long tokens."""
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    if not value:
        return []
    if len(value) <= width:
        return [value]
    words = value.split(" ")
    lines = []
    cur = ""
    for word in words:
        while len(word) > width:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:width])
            word = word[width:]
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= width:
            cur += " " + word
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _header(title, subtitle="", badge=None, badge_color=None):
    out = []
    lines = _wrap(title, 38)[:2]
    if not lines:
        lines = [""]
    out.append(_text(20, 24, lines[0], size=19, weight="bold", fill=INK))
    y = 24
    if len(lines) > 1:
        out.append(_text(20, 42, lines[1], size=14, fill=INK))
        y = 42
    if subtitle:
        sub = _wrap(subtitle, 56)
        if sub:
            line = sub[0] + ("…" if len(sub) > 1 else "")
            out.append(_text(20, y + 16, line, size=10.5, fill=MUTED))
    if badge:
        color = badge_color or CONF_COLOR.get(str(badge).split()[0].lower(),
                                              "#7a7a7a")
        w = max(96, 9 * len(str(badge)) + 16)
        out.append(
            '<rect x="%s" y="12" width="%s" height="21" rx="10.5" fill="%s" '
            'fill-opacity="0.12" stroke="%s" stroke-opacity="0.55"/>'
            % (_fg(620 - w), _fg(w), color, color)
        )
        out.append(_text(620 - w / 2.0, 26.5, badge, size=10.5, fill=color,
                         anchor="middle", weight="bold"))
    return "".join(out)


def _svg_open(width, height, attrs, label):
    attr_text = " ".join('%s="%s"' % (k, esc(v)) for k, v in attrs.items())
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
        'width="%d" height="%d" role="img" aria-label="%s" %s>'
        % (width, height, width, height, esc(label), attr_text)
    )


def _foot(lines, y=320, x=20):
    out = []
    for i, (line, size, color) in enumerate(lines):
        out.append(_text(x, y + i * 15, line, size=size, fill=color))
    return "".join(out)


def _fmt_kb(value):
    if value is None:
        return "未定"
    if isinstance(value, (list, tuple)):
        if len(value) == 2:
            digits = 2 if max(_num(v, 0) for v in value) < 1 else 1
            return "%s–%s kb" % (_trim_number(value[0], digits),
                                 _trim_number(value[1], digits))
        return "–".join(_trim_number(v, 2) for v in value) + " kb"
    n = _num(value, -1)
    if n <= 0:
        return "未定"
    return "~%s kb" % _trim_number(n, 2)


def _fmt_nm(value):
    if not value:
        return ""
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return "%s–%s nm" % (_fg(value[0], 1), _fg(value[1], 1))
    n = _num(value, -1)
    return "%s nm" % _fg(n, 1) if n > 0 else ""


def _arrow_marker_defs():
    # not used for external references; kept local to the document
    return ""


# ---------------------------------------------------------------------------
# particle shapes
# ---------------------------------------------------------------------------
def _helix_lines(x, y, w, h, step=11):
    out = []
    xx = x + step
    while xx < x + w - 2:
        out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#7fa6c2" '
                   'stroke-width="0.9" opacity="0.85"/>'
                   % (_fg(xx), _fg(y + 3), _fg(xx), _fg(y + h - 3)))
        xx += step
    return "".join(out)


def _shape_rod(cx, cy, spec):
    w, h = 420, 46
    x, y = cx - w / 2.0, cy - h / 2.0
    return (
        '<g>'
        '<rect x="%s" y="%s" width="%s" height="%s" rx="%s" fill="%s" '
        'stroke="%s" stroke-width="1.7"/>%s'
        '<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#ffffff" '
        'stroke-width="3" opacity="0.55"/>'
        '</g>'
        % (_fg(x), _fg(y), _fg(w), _fg(h), _fg(h / 2.0), ACCENT_LIGHT,
           ACCENT, _helix_lines(x, y, w, h), _fg(x + 14), _fg(y + 10),
           _fg(x + w - 14), _fg(y + 10))
    )


def _sine_points(x0, y0, span, amp, cycles, steps=72):
    pts = []
    for i in range(steps + 1):
        t = i / float(steps)
        pts.append((x0 + span * t, y0 + amp * math.sin(t * cycles * 2 * math.pi)))
    return pts


def _polyline_path(pts, close=False):
    if not pts:
        return ""
    d = "M %s %s" % (_fg(pts[0][0]), _fg(pts[0][1]))
    for x, y in pts[1:]:
        d += " L %s %s" % (_fg(x), _fg(y))
    if close:
        d += " Z"
    return d


def _shape_flexuous(cx, cy, spec, amp=17, thickness=11):
    span = 420
    pts = _sine_points(cx - span / 2.0, cy, span, amp, 2.6)
    d = _polyline_path(pts)
    return (
        '<g fill="none" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="%s" stroke="#7fa6c2" stroke-width="%s" opacity="0.55"/>'
        '<path d="%s" stroke="%s" stroke-width="%s"/>'
        '<path d="%s" stroke="#ffffff" stroke-width="2.2" opacity="0.5"/>'
        '</g>'
        % (d, _fg(thickness + 5), d, ACCENT, _fg(thickness), d)
    )


def _shape_filament(cx, cy, spec):
    span = 430
    pts = _sine_points(cx - span / 2.0, cy, span, 11, 3.4)
    d = _polyline_path(pts)
    return (
        '<g fill="none" stroke-linecap="round">'
        '<path d="%s" stroke="%s" stroke-width="4.2"/>'
        '<path d="%s" stroke="#ffffff" stroke-width="1.2" opacity="0.55"/>'
        '</g>' % (d, ACCENT, d)
    )


def _hexagon(cx, cy, r, rot=-math.pi / 6.0):
    pts = []
    for i in range(6):
        a = math.pi / 3.0 * i + rot
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _shape_icosahedral(cx, cy, spec):
    r = 68
    outer = _hexagon(cx, cy, r)
    inner = _hexagon(cx, cy, r * 0.55, math.pi / 6.0)
    out = ['<g>']
    out.append('<path d="%s" fill="%s"/>'
               % (_polyline_path(outer, close=True), ACCENT_LIGHT))
    # ring of six triangular facets around a smaller inner hexagon
    for i in range(6):
        a = outer[i]
        b = inner[i]
        c = inner[(i - 1) % 6]
        out.append('<path d="M %s %s L %s %s L %s %s Z" fill="#e9f2f8" '
                   'stroke="#8fb3cd" stroke-width="0.9"/>'
                   % (_fg(a[0]), _fg(a[1]), _fg(b[0]), _fg(b[1]),
                      _fg(c[0]), _fg(c[1])))
    out.append('<path d="%s" fill="#f4f9fc" stroke="#8fb3cd" '
               'stroke-width="0.9"/>'
               % _polyline_path(inner, close=True))
    out.append('<path d="%s" fill="none" stroke="%s" stroke-width="1.7"/>'
               % (_polyline_path(outer, close=True), ACCENT))
    out.append('<circle cx="%s" cy="%s" r="%s" fill="#ffffff" opacity="0.25"/>'
               % (_fg(cx - 18), _fg(cy - 20), _fg(14)))
    out.append('</g>')
    return "".join(out)


def _shape_geminate(cx, cy, spec):
    r = 50
    left = _hexagon(cx - 27, cy, r)
    right = _hexagon(cx + 27, cy, r)
    out = ['<g>']
    for pts in (left, right):
        out.append('<path d="%s" fill="%s" stroke="%s" stroke-width="1.6"/>'
                   % (_polyline_path(pts, close=True), ACCENT_LIGHT, ACCENT))
        for i in range(0, 6, 2):
            out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#8fb3cd" '
                       'stroke-width="0.8"/>'
                       % (_fg(pts[i][0]), _fg(pts[i][1]),
                          _fg(sum(p[0] for p in pts) / 6.0),
                          _fg(sum(p[1] for p in pts) / 6.0)))
    out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" '
               'stroke-width="1.4" opacity="0.75"/>'
               % (_fg(cx - 8), _fg(cy - 46), _fg(cx - 8), _fg(cy + 46),
                  ACCENT))
    out.append('</g>')
    return "".join(out)


def _shape_bacilliform(cx, cy, spec):
    w, h = 240, 58
    x, y = cx - w / 2.0, cy - h / 2.0
    return (
        '<g>'
        '<rect x="%s" y="%s" width="%s" height="%s" rx="%s" fill="%s" '
        'stroke="%s" stroke-width="1.7"/>%s'
        '</g>'
        % (_fg(x), _fg(y), _fg(w), _fg(h), _fg(h / 2.0), ACCENT_LIGHT, ACCENT,
           _helix_lines(x + 16, y, w - 32, h, 10))
    )


def _shape_bullet(cx, cy, spec):
    w, h = 300, 62
    r = h / 2.0
    x, y = cx - w / 2.0, cy - h / 2.0
    d = ("M %s %s L %s %s A %s %s 0 0 1 %s %s L %s %s Z"
         % (_fg(x), _fg(y), _fg(x + w - r), _fg(y), _fg(r), _fg(r),
            _fg(x + w - r), _fg(y + h), _fg(x), _fg(y + h)))
    return (
        '<g>'
        '<path d="%s" fill="%s" stroke="%s" stroke-width="1.7"/>%s'
        '<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#ffffff" '
        'stroke-width="2" opacity="0.55"/>'
        '</g>'
        % (d, ACCENT_LIGHT, ACCENT, _helix_lines(x, y, w - r, h, 11),
           _fg(x + 8), _fg(y + 10), _fg(x + w - r - 6), _fg(y + 10))
    )


def _shape_spherical(cx, cy, spec):
    r = 70
    out = ['<g>']
    out.append('<circle cx="%s" cy="%s" r="%s" fill="%s" stroke="%s" '
               'stroke-width="1.6"/>' % (_fg(cx), _fg(cy), _fg(r),
                                         ACCENT_LIGHT, ACCENT))
    out.append('<circle cx="%s" cy="%s" r="%s" fill="none" stroke="#8fb3cd" '
               'stroke-width="1.1"/>' % (_fg(cx), _fg(cy), _fg(r - 9)))
    out.append('<circle cx="%s" cy="%s" r="%s" fill="none" stroke="#8fb3cd" '
               'stroke-width="1.1"/>' % (_fg(cx), _fg(cy), _fg(r - 14)))
    # envelope spikes
    for i in range(28):
        a = 2 * math.pi * i / 28.0
        x1 = cx + (r + 2) * math.cos(a)
        y1 = cy + (r + 2) * math.sin(a)
        x2 = cx + (r + 10) * math.cos(a)
        y2 = cy + (r + 10) * math.sin(a)
        out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" '
                   'stroke-width="1.4"/>' % (_fg(x1), _fg(y1), _fg(x2),
                                             _fg(y2), ACCENT))
    out.append('<circle cx="%s" cy="%s" r="%s" fill="#ffffff" opacity="0.2"/>'
               % (_fg(cx - 20), _fg(cy - 22), _fg(15)))
    out.append('</g>')
    return "".join(out)


def _shape_capsidless(cx, cy, spec):
    # coiled naked RNA
    out = ['<g>']
    x0 = cx - 150
    y0 = cy
    d = "M %s %s" % (_fg(x0), _fg(y0))
    for i in range(9):
        x = x0 + i * 34
        d += " C %s %s, %s %s, %s %s" % (
            _fg(x + 10), _fg(y0 - 24), _fg(x + 24), _fg(y0 - 24),
            _fg(x + 34), _fg(y0))
    out.append('<path d="%s" fill="none" stroke="#b5651d" stroke-width="3.2" '
               'stroke-linecap="round"/>' % d)
    out.append('<rect x="%s" y="%s" width="320" height="70" rx="14" '
               'fill="none" stroke="%s" stroke-width="1.1" '
               'stroke-dasharray="5 4" opacity="0.75"/>'
               % (_fg(cx - 160), _fg(cy - 35), FAINT))
    out.append(_text(cx, cy + 50, "无衣壳 / no capsid", size=10.5, fill=FAINT,
                     anchor="middle"))
    out.append('</g>')
    return "".join(out)


def _shape_generic(cx, cy, spec):
    out = ['<g>']
    out.append('<rect x="%s" y="%s" width="300" height="120" rx="16" '
               'fill="#f4f6f8" stroke="%s" stroke-width="1.3" '
               'stroke-dasharray="6 5"/>' % (_fg(cx - 150), _fg(cy - 60), FAINT))
    out.append(_text(cx, cy + 6, "?", size=46, fill=FAINT, anchor="middle",
                     weight="bold"))
    out.append(_text(cx, cy + 30, "generic", size=11, fill=FAINT,
                     anchor="middle"))
    out.append('</g>')
    return "".join(out)


_SHAPE_FUNCS = {
    "rod": _shape_rod,
    "flexuous": _shape_flexuous,
    "icosahedral": _shape_icosahedral,
    "geminate": _shape_geminate,
    "bacilliform": _shape_bacilliform,
    "bullet": _shape_bullet,
    "spherical_enveloped": _shape_spherical,
    "filament": _shape_filament,
    "capsidless": _shape_capsidless,
    "generic": _shape_generic,
}

SHAPES = tuple(_SHAPE_FUNCS)


# ---------------------------------------------------------------------------
# scale bar
# ---------------------------------------------------------------------------
def _nice_step(max_value):
    if max_value <= 0:
        return 1.0
    raw = max_value / 4.0
    mag = 10 ** math.floor(math.log10(raw))
    for mult in (1, 2, 2.5, 5, 10):
        if raw <= mult * mag:
            return mult * mag
    return 10 * mag


def _scale_bar(nm):
    """Draw a labelled nm ruler.  Returns '' when nm is missing/invalid."""
    if not isinstance(nm, (list, tuple)) or len(nm) < 2:
        return ""
    hi = _num(nm[1], 0)
    if hi <= 0:
        return ""
    lo = _num(nm[0], 0)
    x0, x1, y = 40.0, 300.0, 286.0
    out = ['<g>']
    out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" '
               'stroke-width="1.2"/>' % (_fg(x0), _fg(y), _fg(x1), _fg(y),
                                         MUTED))
    step = _nice_step(hi)
    tick = 0.0
    while tick <= hi + 1e-9:
        tx = x0 + (x1 - x0) * (tick / hi)
        out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" '
                   'stroke-width="1.1"/>' % (_fg(tx), _fg(y - 4), _fg(tx),
                                             _fg(y + 4), MUTED))
        if tick > 0:
            out.append(_text(tx, y + 15, _fg(tick, 0), size=8.5, fill=FAINT,
                             anchor="middle"))
        tick += step
    out.append(_text(x0 - 6, y + 4, "0", size=9, fill=MUTED, anchor="end"))
    out.append(_text(x1 + 6, y + 4, "%s nm" % _fg(hi, 0), size=9, fill=MUTED))
    if lo > 0 and lo != hi:
        out.append(_text(x1 + 14, y + 14,
                         "粒径 %s–%s nm（标尺上限 %s nm）"
                         % (_fg(lo, 1), _fg(hi, 1), _fg(hi, 1)),
                         size=9, fill=MUTED))
    else:
        out.append(_text(x1 + 14, y + 14, "nm 标尺（示意刻度）",
                         size=9, fill=MUTED))
    out.append('</g>')
    return "".join(out)


# ---------------------------------------------------------------------------
# public: virion
# ---------------------------------------------------------------------------
def render_virion(spec, title, subtitle=""):
    """Render a particle schematic.  ``spec`` keys: shape, envelope, capsid,
    nm, segments, genome_kb, confidence, source, note."""
    spec = spec or {}
    shape = str(spec.get("shape") or "generic")
    if shape not in _SHAPE_FUNCS:
        shape = "generic"
    confidence = str(spec.get("confidence") or "unknown")
    if confidence not in CONF_COLOR:
        confidence = "unknown"
    source = str(spec.get("source") or "not curated")
    note = str(spec.get("note") or "")
    confident = confidence == "established" and shape != "generic"
    draw_shape = shape if confident else "generic"
    core = _SHAPE_FUNCS[draw_shape](320, 155, spec)

    # caption / detail only assert fields for established morphology
    if confident:
        shape_lbl = SHAPE_LABEL.get(shape, shape)
        bits = [shape_lbl]
        nm_txt = _fmt_nm(spec.get("nm"))
        if nm_txt:
            bits.append(nm_txt)
        cap1 = " · ".join(bits)
        env = spec.get("envelope")
        env_txt = {True: "有", False: "无"}.get(env, "未定")
        cap = str(spec.get("capsid") or "unknown")
        cap_txt = {"helical": "螺旋", "icosahedral": "二十面体",
                   "none": "无", "unknown": "未定"}.get(cap, cap)
        seg = spec.get("segments")
        seg_txt = ("%d 段" % int(seg)) if isinstance(seg, (int, float)) else "未定"
        detail = "包膜：%s · 衣壳：%s · 基因组：%s · %s" % (
            env_txt, cap_txt, seg_txt, _fmt_kb(spec.get("genome_kb")))
    else:
        cap1 = "形态未断言 / morphology not asserted"
        if confidence == "varies":
            detail = "该科/属形态因类群而异，未绘制具体形状"
        else:
            detail = "未策展该科/属形态，未绘制具体形状"

    note_short = note[:44] + ("…" if len(note) > 44 else "")
    foot = [
        ("示意，非比例 · Schematic — not to scale", 10.5, MUTED),
        ("confidence: %s · source: %s · scope: plant_virus"
         % (confidence, source), 9.5, FAINT),
        (note_short, 9, FAINT),
    ]

    parts = [
        _svg_open(VIEW_W, VIEW_H, {
            "data-kind": "virion",
            "data-shape": draw_shape,
            "data-declared-shape": shape,
            "data-confidence": confidence,
            "data-confident": "true" if confident else "false",
        }, "%s — virus particle schematic" % title),
        '<rect width="%d" height="%d" fill="#ffffff"/>' % (VIEW_W, VIEW_H),
        _header(title, subtitle,
                badge=CONF_LABEL.get(confidence, confidence),
                badge_color=CONF_COLOR.get(confidence)),
        '<rect x="18" y="64" width="604" height="204" rx="10" fill="%s" '
        'stroke="%s"/>' % (PANEL, BORDER),
        core,
        _text(320, 242, cap1, size=12.5, fill=INK, anchor="middle",
              weight="bold"),
        _text(320, 259, detail, size=11, fill=MUTED, anchor="middle"),
        _scale_bar(spec.get("nm")),
        _foot(foot, y=318),
        '</svg>',
    ]
    return "".join(parts)


# ---------------------------------------------------------------------------
# public: genome
# ---------------------------------------------------------------------------
def _segment_sort_key(label):
    label = str(label or "")
    m = re.match(r"^([A-Za-z]+)[-_ ]?(\d+)([A-Za-z]?)$", label)
    if m:
        return (m.group(1).upper(), int(m.group(2)), m.group(3))
    order = {"L": 0, "M": 1, "S": 2}
    base = label.upper()
    if base in order:
        return ("LMS", order[base], "")
    if base.startswith("DNA"):
        tail = base[3:].lstrip("-_ ")
        return ("DNA", 0, tail)
    return (base, 0, "")


def render_genome(segments, genome_type, title):
    """Render a segment map.  ``segments`` is a list of
    ``{"label": str, "kb": float|None}``.  Empty input returns ``""``."""
    if not segments:
        return ""

    segs = []
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        segs.append({
            "label": str(seg.get("label") or "基因组"),
            "kb": _num(seg.get("kb"), -1),
        })
    if not segs:
        return ""
    segs = sorted(segs, key=lambda s: _segment_sort_key(s["label"]))[:14]

    known = [s["kb"] for s in segs if s["kb"] and s["kb"] > 0]
    max_kb = max(known) if known else 1.0
    total_kb = sum(known) if known else 0.0

    x0, x1 = 104.0, 540.0
    top, bottom = 82.0, 250.0
    n = len(segs)
    row_h = min(28.0, (bottom - top) / float(n))
    bar_h = max(6.0, min(13.0, row_h * 0.52))
    cy0 = top + row_h / 2.0

    bars = ['<g>']
    for i, seg in enumerate(segs):
        cy = cy0 + i * row_h
        kb = seg["kb"]
        if kb and kb > 0:
            w = max(6.0, (x1 - x0) * (kb / max_kb))
            label_right = "%s kb" % _trim_number(kb, 2)
        else:
            w = (x1 - x0) * 0.32
            label_right = "长度未定"
        fill = ACCENT if i % 2 == 0 else "#4d7fa6"
        bars.append('<rect x="%s" y="%s" width="%s" height="%s" rx="%s" '
                    'fill="%s" opacity="0.88"/>'
                    % (_fg(x0), _fg(cy - bar_h / 2.0), _fg(w), _fg(bar_h),
                       _fg(bar_h / 2.0), fill))
        bars.append(_text(x0 - 8, cy + 3.6, seg["label"], size=10.5,
                          fill=INK, anchor="end"))
        bars.append(_text(x0 + w + 7, cy + 3.6, label_right, size=9.5,
                          fill=MUTED))
        if n <= 6:
            bars.append(_text(24, cy + 3.2, "5'", size=8.5, fill=FAINT))
            bars.append(_text(620, cy + 3.2, "3'", size=8.5, fill=FAINT,
                              anchor="end"))
    if n > 6:
        bars.append(_text(24, cy0 + 3.2, "5'", size=8.5, fill=FAINT))
        last_y = cy0 + (n - 1) * row_h
        bars.append(_text(620, last_y + 3.2, "3'", size=8.5, fill=FAINT,
                          anchor="end"))
    bars.append('</g>')

    # length scale
    ticks = ['<g>']
    y = 272.0
    ticks.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" '
                 'stroke-width="1"/>' % (_fg(x0), _fg(y), _fg(x1), _fg(y),
                                         MUTED))
    step = _nice_step(max_kb)
    t = 0.0
    while t <= max_kb + 1e-9:
        tx = x0 + (x1 - x0) * (t / max_kb)
        ticks.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" '
                     'stroke-width="0.9"/>' % (_fg(tx), _fg(y), _fg(tx),
                                               _fg(y + 5), MUTED))
        ticks.append(_text(tx, y + 16, _trim_number(t, 1),
                           size=8.5, fill=FAINT, anchor="middle"))
        t += step
    ticks.append(_text(x1 + 10, y + 16, "kb", size=9, fill=MUTED))
    ticks.append('</g>')

    gt = str(genome_type or "").strip() or "genome type not curated"
    sub = "%s · %d 段 · 合计 %s kb" % (gt, n, _fg(total_kb, 2).rstrip("0").rstrip("."))
    foot = [
        ("示意，非比例 · 长度按 Ref.Info 记录取中位数，仅绘制有记录的分段", 10, MUTED),
        ("5′/3′ 仅示意线性编码方向，未按实际链极性绘制", 9.5, FAINT),
        ("source: docs/data/Plant_Virus_Ref.Info.tsv (Segment_std / Length)"
         " · confidence: data-derived", 9, FAINT),
    ]

    return "".join([
        _svg_open(VIEW_W, VIEW_H, {
            "data-kind": "genome",
            "data-derived": "true",
            "data-segments": str(n),
        }, "%s — genome segment schematic" % title),
        '<rect width="%d" height="%d" fill="#ffffff"/>' % (VIEW_W, VIEW_H),
        _header(title, sub),
        '<rect x="18" y="66" width="604" height="224" rx="10" fill="%s" '
        'stroke="%s"/>' % (PANEL, BORDER),
        "".join(bars),
        "".join(ticks),
        _foot(foot, y=314),
        '</svg>',
    ])


# ---------------------------------------------------------------------------
# public: transmission
# ---------------------------------------------------------------------------
ROUTE_LABEL = {
    "aphid": "蚜虫",
    "whitefly": "粉虱",
    "leafhopper": "叶蝉",
    "planthopper": "飞虱",
    "thrips": "蓟马",
    "mite": "螨类",
    "beetle": "甲虫",
    "weevil": "象甲",
    "mealybug": "粉蚧",
    "nematode": "线虫",
    "fungus": "真菌/土传",
    "plasmodiophorid": "根肿菌",
    "seed": "种子",
    "sap": "汁液",
    "vegetative": "无性繁殖",
    "pollen": "花粉/蜂",
    "dodder": "菟丝子",
    "water": "水",
    "soil": "土壤",
    "grasshopper": "蝗虫",
    "mirid": "盲蝽",
    "unknown": "未报道",
}


def _icon_aphid(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="%s" stroke="%s" '
        'stroke-width="1.4" stroke-linecap="round">'
        '<ellipse cx="4" cy="2" rx="15" ry="9" transform="rotate(-18 4 2)"/>'
        '<circle cx="-12" cy="-6" r="6"/>'
        '<line x1="-16" y1="-10" x2="-26" y2="-20"/>'
        '<line x1="-9" y1="-11" x2="-13" y2="-24"/>'
        '<path d="M -6 8 L -14 20 M 2 9 L -2 22 M 10 8 L 14 20" fill="none"/>'
        '<path d="M 14 -6 L 26 -2 M 10 8 L 22 14" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT_LIGHT, ACCENT)
    )


def _icon_whitefly(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="%s" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<ellipse cx="0" cy="4" rx="9" ry="14"/>'
        '<ellipse cx="-12" cy="-8" rx="14" ry="7" transform="rotate(-28 -12 -8)"/>'
        '<ellipse cx="12" cy="-8" rx="14" ry="7" transform="rotate(28 12 -8)"/>'
        '<line x1="-3" y1="-10" x2="-10" y2="-22"/>'
        '<line x1="3" y1="-10" x2="10" y2="-22"/>'
        '<path d="M -6 14 L -10 22 M 6 14 L 10 22" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT_LIGHT, ACCENT)
    )


def _icon_leafhopper(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="%s" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<path d="M -18 4 L 14 0 L 20 6 L -14 10 Z"/>'
        '<path d="M 8 2 L 22 -8 L 20 2" fill="none"/>'
        '<line x1="-10" y1="9" x2="-16" y2="20"/>'
        '<line x1="2" y1="9" x2="4" y2="20"/>'
        '<line x1="12" y1="7" x2="20" y2="14"/>'
        '<line x1="-18" y1="4" x2="-25" y2="-4"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT_LIGHT, ACCENT)
    )


def _icon_planthopper(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="%s" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<path d="M -16 6 L 12 0 L 22 8 L -10 12 Z"/>'
        '<path d="M 6 1 L 24 -12 L 20 4" fill="none"/>'
        '<line x1="-8" y1="11" x2="-14" y2="21"/>'
        '<line x1="4" y1="10" x2="8" y2="21"/>'
        '<line x1="14" y1="8" x2="23" y2="15"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT_LIGHT, ACCENT)
    )


def _icon_thrips(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.4" stroke-linecap="round" fill="none">'
        '<path d="M -20 -2 C -10 -8, 8 -8, 20 2 C 8 8, -8 8, -20 -2 Z" '
        'fill="%s"/>'
        '<path d="M -12 4 L -16 15 M -2 6 L -2 16 M 8 5 L 12 15"/>'
        '<path d="M -20 -2 L -28 -8 M -20 0 L -29 2"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT_LIGHT)
    )


def _icon_mite(x, y, s=1.0):
    legs = "".join(
        '<path d="M %d %d L %d %d" fill="none"/>' % (dx, dy, dx * 2, dy * 2)
        for dx, dy in ((-6, -6), (0, -8), (6, -6), (-6, 6), (0, 8), (6, 6))
    )
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<circle cx="0" cy="0" r="10" fill="%s"/>'
        '<circle cx="0" cy="-12" r="5" fill="%s"/>%s'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT_LIGHT, ACCENT_LIGHT,
                  legs)
    )


def _icon_beetle(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<ellipse cx="0" cy="2" rx="10" ry="14" fill="%s"/>'
        '<line x1="0" y1="-12" x2="0" y2="16"/>'
        '<circle cx="0" cy="-13" r="5" fill="%s"/>'
        '<path d="M -9 -6 L -18 -2 M 9 -6 L 18 -2 M -9 6 L -18 12 '
        'M 9 6 L 18 12" fill="none"/>'
        '<path d="M -3 -17 L -9 -25 M 3 -17 L 9 -25" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT_LIGHT, ACCENT_LIGHT)
    )


def _icon_weevil(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<ellipse cx="0" cy="4" rx="11" ry="13" fill="%s"/>'
        '<path d="M -4 -8 C -10 -16, -20 -18, -24 -14" fill="none"/>'
        '<path d="M 4 -8 C 10 -16, 20 -18, 24 -14" fill="none"/>'
        '<path d="M -10 4 L -20 10 M 10 4 L 20 10 M -7 14 L -10 22 '
        'M 7 14 L 10 22" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT_LIGHT)
    )


def _icon_mealybug(x, y, s=1.0):
    spikes = []
    for i in range(8):
        a = math.pi * 2 * i / 8.0
        spikes.append('<line x1="%s" y1="%s" x2="%s" y2="%s"/>'
                      % (_fg(9 * math.cos(a)), _fg(2 + 12 * math.sin(a)),
                         _fg(15 * math.cos(a)), _fg(2 + 19 * math.sin(a))))
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.2" stroke-linecap="round">'
        '<ellipse cx="0" cy="2" rx="11" ry="15" fill="%s"/>%s'
        '<path d="M -6 -2 L 6 -2 M -7 5 L 7 5" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT_LIGHT,
                  "".join(spikes))
    )


def _icon_nematode(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="none" stroke="%s" '
        'stroke-width="3" stroke-linecap="round">'
        '<path d="M -26 -12 C -10 4, 6 -18, 18 0 C 26 12, 12 20, -4 12 '
        'C -18 5, -8 -2, 2 2"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT)
    )


def _icon_fungus(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="none" stroke="%s" '
        'stroke-width="1.5" stroke-linecap="round">'
        '<path d="M 0 18 L 0 0 M 0 6 L -14 -6 M 0 0 L 12 -12 '
        'M -14 -6 L -20 -14 M 12 -12 L 20 -8"/>'
        '<circle cx="-20" cy="-18" r="3" fill="%s"/>'
        '<circle cx="22" cy="-10" r="3" fill="%s"/>'
        '<circle cx="4" cy="-18" r="2.5" fill="%s"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT, ACCENT, ACCENT)
    )


def _icon_plasmodiophorid(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)">'
        '<rect x="-22" y="-16" width="44" height="32" rx="6" fill="#f6efe4" '
        'stroke="%s" stroke-width="1.2" stroke-dasharray="4 3"/>'
        '<circle cx="-8" cy="-3" r="4" fill="%s"/>'
        '<circle cx="2" cy="4" r="5" fill="%s"/>'
        '<circle cx="10" cy="-7" r="3.5" fill="%s"/>'
        '<circle cx="-2" cy="-9" r="2.5" fill="%s"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT, ACCENT, ACCENT,
                  ACCENT)
    )


def _icon_seed(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.4">'
        '<path d="M 0 -18 C 16 -10, 16 10, 0 18 C -16 10, -16 -10, 0 -18 Z" '
        'fill="%s"/>'
        '<path d="M 0 -10 L 0 11" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT_LIGHT)
    )


def _icon_sap(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.4">'
        '<path d="M 0 -20 C 13 -5, 13 6, 0 14 C -13 6, -13 -5, 0 -20 Z" '
        'fill="#d9eaf5"/>'
        '<path d="M -4 2 C -2 6, 2 7, 4 4" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT)
    )


def _icon_vegetative(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.5" fill="none" stroke-linecap="round">'
        '<path d="M 0 20 L 0 -4"/>'
        '<path d="M 0 2 C -16 -2, -20 -16, -4 -18 C 4 -18, 2 -6, 0 2 Z" '
        'fill="%s"/>'
        '<path d="M 0 8 C 14 4, 18 -8, 6 -10 C 0 -10, -1 0, 0 8 Z" '
        'fill="%s"/>'
        '<path d="M -18 20 L 18 20" stroke-dasharray="4 3"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, ACCENT_LIGHT, ACCENT_LIGHT)
    )


def _icon_pollen(x, y, s=1.0):
    petals = []
    for i in range(5):
        a = math.pi * 2 * i / 5.0 - math.pi / 2
        petals.append('<ellipse cx="%s" cy="%s" rx="6" ry="11" '
                      'transform="rotate(%s %s %s)"/>'
                      % (_fg(10 * math.cos(a)), _fg(10 * math.sin(a)),
                         _fg(math.degrees(a) + 90), _fg(10 * math.cos(a)),
                         _fg(10 * math.sin(a))))
    return (
        '<g transform="translate(%s %s) scale(%s)" stroke="%s" '
        'stroke-width="1.2">%s'
        '<circle cx="0" cy="0" r="5" fill="%s"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT, "".join(petals), ACCENT)
    )


def _icon_dodder(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="none" stroke="%s" '
        'stroke-width="1.8" stroke-linecap="round">'
        '<path d="M -24 18 C -6 22, -18 4, -4 0 C 10 -4, -8 -12, 4 -16 '
        'C 16 -20, 10 -26, 22 -24"/>'
        '<path d="M 2 -2 L 12 4 M 6 -13 L 17 -8" stroke-width="1.2"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), "#8a6a3a")
    )


def _icon_water(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="none" stroke="%s" '
        'stroke-width="2" stroke-linecap="round">'
        '<path d="M -24 -10 C -16 -18, -8 -2, 0 -10 C 8 -18, 16 -2, 24 -10"/>'
        '<path d="M -24 0 C -16 -8, -8 8, 0 0 C 8 -8, 16 8, 24 0"/>'
        '<path d="M -24 10 C -16 2, -8 18, 0 10 C 8 2, 16 18, 24 10"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT)
    )


def _icon_soil(x, y, s=1.0):
    dots = []
    for dx, dy, r in ((-16, -6, 3), (-4, -12, 2), (8, -5, 3.5), (18, -13, 2),
                      (-12, 8, 2.5), (2, 12, 3), (14, 7, 2)):
        dots.append('<circle cx="%d" cy="%d" r="%s" fill="%s"/>'
                    % (dx, dy, _fg(r), "#8a6a3a"))
    return (
        '<g transform="translate(%s %s) scale(%s)">'
        '<rect x="-26" y="-18" width="52" height="36" rx="5" fill="#f6efe4" '
        'stroke="%s" stroke-width="1.1"/>%s'
        '</g>' % (_fg(x), _fg(y), _fg(s), FAINT, "".join(dots))
    )


def _icon_grasshopper(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="%s" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<path d="M -18 6 L 6 0 L 18 6 L -6 10 Z"/>'
        '<path d="M -6 9 L -18 20 L -2 12" fill="none"/>'
        '<path d="M 8 2 L 22 12 L 14 2" fill="none"/>'
        '<line x1="-18" y1="5" x2="-27" y2="-2"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT_LIGHT, ACCENT)
    )


def _icon_mirid(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)" fill="%s" stroke="%s" '
        'stroke-width="1.3" stroke-linecap="round">'
        '<ellipse cx="0" cy="4" rx="16" ry="8"/>'
        '<circle cx="-16" cy="0" r="5"/>'
        '<path d="M -6 11 L -10 20 M 6 11 L 10 20" fill="none"/>'
        '<path d="M -18 -3 L -27 -10 M -15 -4 L -23 -14" fill="none"/>'
        '</g>' % (_fg(x), _fg(y), _fg(s), ACCENT_LIGHT, ACCENT)
    )


def _icon_unknown(x, y, s=1.0):
    return (
        '<g transform="translate(%s %s) scale(%s)">'
        '<circle cx="0" cy="0" r="18" fill="#f2f4f6" stroke="%s" '
        'stroke-width="1.3" stroke-dasharray="5 4"/>'
        '<text x="0" y="7" font-family="%s" font-size="20" fill="%s" '
        'text-anchor="middle" font-weight="bold">?</text>'
        '</g>' % (_fg(x), _fg(y), _fg(s), FAINT, FONT, FAINT)
    )


ROUTE_ICON = {
    "aphid": _icon_aphid,
    "whitefly": _icon_whitefly,
    "leafhopper": _icon_leafhopper,
    "planthopper": _icon_planthopper,
    "thrips": _icon_thrips,
    "mite": _icon_mite,
    "beetle": _icon_beetle,
    "weevil": _icon_weevil,
    "mealybug": _icon_mealybug,
    "nematode": _icon_nematode,
    "fungus": _icon_fungus,
    "plasmodiophorid": _icon_plasmodiophorid,
    "seed": _icon_seed,
    "sap": _icon_sap,
    "vegetative": _icon_vegetative,
    "pollen": _icon_pollen,
    "dodder": _icon_dodder,
    "water": _icon_water,
    "soil": _icon_soil,
    "grasshopper": _icon_grasshopper,
    "mirid": _icon_mirid,
    "unknown": _icon_unknown,
}


def render_transmission(routes, title):
    """Render up to 10 transmission routes as icon cards.

    ``routes`` items: ``{"route": key, "label": zh, "count": int}``.  An empty
    list renders an explicit "unknown / 未报道" card, never a blank panel.
    """
    items = []
    for route in routes or []:
        if not isinstance(route, dict):
            continue
        key = str(route.get("route") or "unknown").strip().lower()
        if key not in ROUTE_ICON:
            key = "unknown"
        label = str(route.get("label") or ROUTE_LABEL.get(key, key))
        try:
            count = int(route.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        items.append({"route": key, "label": label, "count": count})
    items = items[:10]

    cards = ['<g>']
    if items:
        for i, item in enumerate(items):
            col, row = i % 5, i // 5
            x = 26 + col * 118
            y = 74 + row * 102
            cards.append('<rect x="%s" y="%s" width="110" height="92" rx="9" '
                         'fill="#f7fafc" stroke="%s"/>'
                         % (_fg(x), _fg(y), BORDER))
            cards.append(ROUTE_ICON.get(item["route"], _icon_unknown)(
                x + 55, y + 30, 0.95))
            cards.append(_text(x + 55, y + 66, item["label"], size=10.5,
                               fill=INK, anchor="middle"))
            cards.append(_text(x + 55, y + 80,
                               ("%d 种" % item["count"]) if item["count"] else "记录",
                               size=8.5, fill=FAINT, anchor="middle"))
    else:
        cards.append(ROUTE_ICON["unknown"](320, 152, 1.6))
        cards.append(_text(320, 204, "unknown / 未报道", size=15, fill=MUTED,
                           anchor="middle", weight="bold"))
        cards.append(_text(320, 224,
                           "本地文献/数据库中没有匹配到传播途径记录",
                           size=10.5, fill=FAINT, anchor="middle"))
    cards.append('</g>')

    if items:
        note = "共 %d 条途径；按匹配到的植物病毒种数排序" % len(items)
    else:
        note = "共 0 条途径"
    foot = [
        ("传播途径来自 vector 文献/数据库聚合，计数为匹配到的植物病毒种数", 10, MUTED),
        ("未列出 = 未报道，不代表不传播 · 示意，非比例", 10, MUTED),
        ("source: virus_vector_merged.json · confidence: records", 9, FAINT),
    ]

    return "".join([
        _svg_open(VIEW_W, VIEW_H, {
            "data-kind": "transmission",
            "data-routes": str(len(items)),
        }, "%s — transmission routes" % title),
        '<rect width="%d" height="%d" fill="#ffffff"/>' % (VIEW_W, VIEW_H),
        _header(title, note),
        '<rect x="18" y="66" width="604" height="210" rx="10" fill="%s" '
        'stroke="%s"/>' % (PANEL, BORDER),
        "".join(cards),
        _foot(foot, y=302),
        '</svg>',
    ])


# ---------------------------------------------------------------------------
# distribution: a small map + top-10 bars
# ---------------------------------------------------------------------------
# ISO3 -> Natural Earth feature name used by docs/data/world.json.
_ISO_NAME = {
    "ARG": "Argentina", "ARM": "Armenia", "AUS": "Australia",
    "AUT": "Austria", "AZE": "Azerbaijan", "BGD": "Bangladesh",
    "BEL": "Belgium", "BLR": "Belarus", "BOL": "Bolivia",
    "BRA": "Brazil", "BGR": "Bulgaria", "CAN": "Canada",
    "CHE": "Switzerland", "CHL": "Chile", "CHN": "China",
    "COL": "Colombia", "CRI": "Costa Rica", "CUB": "Cuba",
    "CZE": "Czech Rep.", "DEU": "Germany", "DNK": "Denmark",
    "DOM": "Dominican Rep.", "DZA": "Algeria", "ECU": "Ecuador",
    "EGY": "Egypt", "ESP": "Spain", "EST": "Estonia",
    "ETH": "Ethiopia", "FIN": "Finland", "FRA": "France",
    "GBR": "United Kingdom", "GEO": "Georgia", "GHA": "Ghana",
    "GRC": "Greece", "GTM": "Guatemala", "HND": "Honduras",
    "HRV": "Croatia", "HUN": "Hungary", "IDN": "Indonesia",
    "IND": "India", "IRL": "Ireland", "IRN": "Iran",
    "ISR": "Israel", "ITA": "Italy", "JPN": "Japan",
    "KAZ": "Kazakhstan", "KEN": "Kenya", "KHM": "Cambodia",
    "KOR": "Korea", "LAO": "Lao PDR", "LKA": "Sri Lanka",
    "LTU": "Lithuania", "LVA": "Latvia", "LBY": "Libya",
    "MAR": "Morocco", "MDG": "Madagascar", "MEX": "Mexico",
    "MMR": "Myanmar", "MOZ": "Mozambique", "MYS": "Malaysia",
    "NGA": "Nigeria", "NLD": "Netherlands", "NOR": "Norway",
    "NPL": "Nepal", "NZL": "New Zealand", "PAK": "Pakistan",
    "PER": "Peru", "PHL": "Philippines", "POL": "Poland",
    "PRT": "Portugal", "PRY": "Paraguay", "RUS": "Russia",
    "SAU": "Saudi Arabia", "SEN": "Senegal", "SGP": "Singapore",
    "SRB": "Serbia", "SVK": "Slovakia", "SVN": "Slovenia",
    "SWE": "Sweden", "THA": "Thailand", "TUN": "Tunisia",
    "TUR": "Turkey", "TZA": "Tanzania", "UGA": "Uganda",
    "UKR": "Ukraine", "URY": "Uruguay", "USA": "United States",
    "UZB": "Uzbekistan", "VNM": "Vietnam", "ZAF": "South Africa",
    "ZMB": "Zambia", "ZWE": "Zimbabwe",
}

_WORLD_CACHE = None


def _load_world():
    """Return {iso3: [rings]} with lon/lat rings; empty when unavailable."""
    global _WORLD_CACHE
    if _WORLD_CACHE is not None:
        return _WORLD_CACHE
    data = {}
    try:
        payload = json.loads(WORLD_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _WORLD_CACHE = data
        return data
    by_name = {}
    for feat in payload.get("features") or []:
        name = (feat.get("properties") or {}).get("name")
        if name:
            by_name[name] = feat
    for iso, name in _ISO_NAME.items():
        feat = by_name.get(name)
        if not feat:
            continue
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        rings = []
        if gtype == "Polygon":
            for ring in coords:
                if ring:
                    rings.append(ring)
        elif gtype == "MultiPolygon":
            for poly in coords:
                for ring in poly or []:
                    if ring:
                        rings.append(ring)
        if rings:
            data[iso] = rings
    _WORLD_CACHE = data
    return data


def _simplify_ring(ring, max_points):
    n = len(ring)
    if n <= max_points:
        return ring
    step = int(math.ceil(n / float(max_points)))
    out = ring[::step]
    if out and ring[-1] is not out[-1]:
        out.append(ring[-1])
    return out


def _ring_path(ring, box):
    """Project a lon/lat ring, breaking at dateline jumps."""
    x0, y0, w, h = box
    parts = []
    prev = None
    for point in ring:
        try:
            lon, lat = _num(point[0], 0.0), _num(point[1], 0.0)
        except (TypeError, IndexError):
            continue
        lat = max(-58.0, min(83.0, lat))
        x = x0 + (lon + 180.0) / 360.0 * w
        y = y0 + (83.0 - lat) / 141.0 * h
        if prev is not None and abs(lon - prev) > 180.0:
            parts.append("M %s %s" % (_fg(x), _fg(y)))
        elif prev is None:
            parts.append("M %s %s" % (_fg(x), _fg(y)))
        else:
            parts.append("L %s %s" % (_fg(x), _fg(y)))
        prev = lon
    if not parts:
        return ""
    return " ".join(parts) + " Z"


def _map_panel(countries, box):
    x0, y0, w, h = box
    world = _load_world()
    out = ['<g>']
    out.append('<rect x="%s" y="%s" width="%s" height="%s" rx="8" '
               'fill="#eaf2f7" stroke="%s"/>'
               % (_fg(x0), _fg(y0), _fg(w), _fg(h), BORDER))
    # graticule
    for lon in (-120, -60, 0, 60, 120):
        x = x0 + (lon + 180.0) / 360.0 * w
        out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#d7e4ec" '
                   'stroke-width="0.6"/>' % (_fg(x), _fg(y0), _fg(x),
                                             _fg(y0 + h)))
    for lat in (-30, 0, 30, 60):
        y = y0 + (83.0 - lat) / 141.0 * h
        out.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#d7e4ec" '
                   'stroke-width="0.6"/>' % (_fg(x0), _fg(y), _fg(x0 + w),
                                             _fg(y)))
    if not world:
        out.append(_text(x0 + w / 2.0, y0 + h / 2.0,
                         "世界底图不可用 / world map unavailable",
                         size=11, fill=FAINT, anchor="middle"))
        out.append('</g>')
        return "".join(out)

    # context countries
    for iso in sorted(world):
        path_parts = []
        for ring in world[iso]:
            p = _ring_path(_simplify_ring(ring, 22), box)
            if p:
                path_parts.append(p)
        if path_parts:
            out.append('<path d="%s" fill="#f4f8fa" stroke="#cfdde6" '
                       'stroke-width="0.45"/>' % " ".join(path_parts))

    # highlighted countries
    highlight = [(c.get("name"), _num(c.get("count"), 0)) for c in countries
                 if isinstance(c, dict)]
    max_count = max([n for _, n in highlight] + [1])
    claimed = set()
    labels = []
    for iso, count in highlight:
        rings = world.get(iso)
        if not rings:
            continue
        claimed.add(iso)
        path_parts = []
        for ring in rings:
            p = _ring_path(_simplify_ring(ring, 90), box)
            if p:
                path_parts.append(p)
        if not path_parts:
            continue
        opacity = 0.55 + 0.4 * (count / float(max_count)) if max_count else 0.8
        out.append('<path d="%s" fill="#2f6f9f" fill-opacity="%s" '
                   'stroke="#16415f" stroke-width="0.7"/>'
                   % (" ".join(path_parts), _fg(opacity, 2)))
        biggest = max(rings, key=len)
        cx = sum(_num(p[0], 0) for p in biggest) / float(len(biggest))
        cy = sum(_num(p[1], 0) for p in biggest) / float(len(biggest))
        cx = max(-179.0, min(179.0, cx))
        cy = max(-57.0, min(82.0, cy))
        labels.append((iso, cx, cy))
    # labels for the first six highlighted entries
    for iso, lon, lat in labels[:6]:
        px = x0 + (lon + 180.0) / 360.0 * w
        py = y0 + (83.0 - lat) / 141.0 * h
        out.append(_text(px, py, iso, size=8.5, fill="#ffffff", anchor="middle",
                         weight="bold"))
    absent = [iso for iso, _ in highlight if iso not in world]
    legend_y = y0 + h - 8
    out.append(_text(x0 + 8, legend_y, "报告国家（本地记录）", size=8.5,
                     fill=MUTED))
    if absent:
        out.append(_text(x0 + w - 8, legend_y,
                         "底图缺失: " + ", ".join(absent[:4]), size=8,
                         fill=MUTED, anchor="end"))
    out.append('</g>')
    return "".join(out)


def render_distribution(countries, title, total_countries=None):
    """Render reported countries: world map (when available) plus Top-10 bars."""
    rows = []
    for country in countries or []:
        if not isinstance(country, dict):
            continue
        name = str(country.get("name") or country.get("iso3") or "").strip().upper()
        if not name:
            continue
        try:
            count = int(country.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        rows.append({"name": name, "count": count})
    rows.sort(key=lambda r: (-r["count"], r["name"]))
    total = total_countries if total_countries is not None else len(rows)
    rows = rows[:10]

    has_map = bool(_load_world()) and bool(rows)
    height = DIST_H if has_map else VIEW_H

    out = [
        _svg_open(VIEW_W, height, {
            "data-kind": "distribution",
            "data-countries": str(total),
            "data-map": "true" if has_map else "false",
        }, "%s — reported countries" % title),
        '<rect width="%d" height="%d" fill="#ffffff"/>' % (VIEW_W, height),
        _header(title, "本地记录中的报告国家（图中 Top 10），不代表流行度",
                badge="%d 国" % total if rows else "未报道",
                badge_color="#2f6f9f" if rows else "#7a7a7a"),
    ]

    if not rows:
        out.append('<rect x="18" y="62" width="604" height="220" rx="10" '
                   'fill="%s" stroke="%s"/>' % (PANEL, BORDER))
        out.append(_icon_unknown(320, 150, 1.4))
        out.append(_text(320, 206, "未报道 / no country records", size=15,
                         fill=MUTED, anchor="middle", weight="bold"))
        out.append(_text(320, 226,
                         "本地 Full.Info 中没有该组的国家记录", size=10.5,
                         fill=FAINT, anchor="middle"))
        out.append(_foot([
            ("报告国家，不代表流行度 · 示意，非比例", 10, MUTED),
            ("source: Plant_Virus_Full.Info.tsv · confidence: local records",
             9, FAINT),
        ], y=306))
        out.append('</svg>')
        return "".join(out)

    if has_map:
        out.append(_map_panel(rows, (24, 66, 592, 232)))
        bars_top = 344
    else:
        out.append('<rect x="18" y="62" width="604" height="40" rx="8" '
                   'fill="#f6f9fb" stroke="%s"/>' % BORDER)
        out.append(_text(32, 87, "世界底图不可用，仅显示 Top 10 条形图",
                         size=10.5, fill=MUTED))
        bars_top = 122

    max_count = max(r["count"] for r in rows) or 1
    out.append(_text(24, bars_top - 10,
                     "Top 10 报告国家（本地记录计数）", size=11, fill=INK,
                     weight="bold"))
    bar_x0, bar_max = 84.0, 460.0
    row_h = 16.0
    for i, row in enumerate(rows):
        y = bars_top + i * row_h
        w = max(2.0, bar_max * row["count"] / float(max_count))
        out.append(_text(24, y + 10, row["name"], size=9.5, fill=INK))
        out.append('<rect x="%s" y="%s" width="%s" height="11" rx="3" '
                   'fill="#2f6f9f" opacity="0.82"/>'
                   % (_fg(bar_x0), _fg(y + 1), _fg(w)))
        out.append(_text(bar_x0 + w + 6, y + 10, str(row["count"]), size=9,
                         fill=MUTED))

    note_y = bars_top + 10 * row_h + 12
    out.append(_text(24, note_y,
                     "报告国家（本地记录计数），不代表流行度 · 示意，非比例",
                     size=9.5, fill=MUTED))
    out.append(_text(24, note_y + 15,
                     "source: Plant_Virus_Full.Info.tsv"
                     " · confidence: local records", size=8.5, fill=FAINT))
    out.append('</svg>')
    return "".join(out)
