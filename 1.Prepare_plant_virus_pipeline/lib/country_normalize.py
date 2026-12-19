#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""country_normalize.py — Geo_Location → 国家/属地/州省归一

查表用 `data/country_aliases.tsv`（由 audit/build_country_aliases.py 生成），
运行时不需要 pycountry。

返回 5 个字段：
  Country             标准国家显示名（属地映射到主权国，如 Réunion→France）
  Country_ISO3        ISO 3166-1 alpha-3（科索沃 XKX 等手工补）
  Country_Subdivision 州/省/属地/历史名（country-only 为空）
  Country_Source      geo / geo_alias / geo_comma / subdivision / territory /
                      historical / usa_state / missing / non_country / unresolved
  Geo_Level           country / country_subdivision / subdivision / territory /
                      historical / missing / non_country / unresolved
"""
from __future__ import annotations

import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ALIASES = os.path.join(HERE, "..", "data", "country_aliases.tsv")

# USA 列是州缩写（不是国家）；补 Subdivision 用
US_STATE_BY_ABBR = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming", "DC": "District of Columbia",
    "PR": "Puerto Rico", "GU": "Guam", "VI": "U.S. Virgin Islands",
    "AS": "American Samoa", "MP": "Northern Mariana Islands",
}

_REGIONS = {
    "africa", "asia", "europe", "oceania", "south america", "north america",
    "atlantic ocean", "pacific ocean", "indian ocean", "mediterranean sea",
    "world", "multiple", "various",
}
_MISSING = {
    "missing", "unknown", "not applicable", "not available", "not collected",
    "uncollected", "na", "n a", "none", "null", "unresolved", "unclassified",
    "not determined", "not known", "undetermined", "unspecified",
}


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _clean(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*\(([^)]*)\)\s*", r", \1", text)
    text = re.sub(r"\s*;\s*", ", ", text)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = text.strip(" ,;.")
    return text


class CountryNormalizer:
    def __init__(self, aliases_path: str = DEFAULT_ALIASES):
        self.lookup = {}
        if os.path.exists(aliases_path):
            with open(aliases_path, encoding="utf-8") as fh:
                header = fh.readline().rstrip("\n").split("\t")
                idx = {name: i for i, name in enumerate(header)}
                for line in fh:
                    f = line.rstrip("\n").split("\t")
                    if len(f) < len(header):
                        f += [""] * (len(header) - len(f))
                    key = f[idx["Alias_Key"]]
                    self.lookup[key] = {
                        "Country": f[idx["Country"]],
                        "Country_ISO3": f[idx["Country_ISO3"]],
                        "Source": f[idx["Source"]],
                        "Subdivision": f[idx["Subdivision"]],
                    }

    def _lookup(self, text: str):
        return self.lookup.get(fold(text))

    @staticmethod
    def _out(country="", iso3="", subdivision="", source="", level=""):
        return {
            "Country": country,
            "Country_ISO3": iso3,
            "Country_Subdivision": subdivision,
            "Country_Source": source,
            "Geo_Level": level,
        }

    def normalize(self, raw, usa_state=""):
        usa = (usa_state or "").strip().upper()
        us_sub = US_STATE_BY_ABBR.get(usa, "")
        text = _clean(raw)
        if not text:
            if us_sub:
                return self._out("United States", "USA", us_sub, "usa_state", "subdivision")
            return self._out(source="missing", level="missing")

        # 1) 冒号：Country: State: City
        #    先按冒号切，再在冒号后的州/市里保留逗号（"Japan:Iwate, Yamagata"）
        if ":" in text:
            first, rest = text.split(":", 1)
            first, rest = first.strip(), rest.strip()
            hit = self._lookup(first)
            if hit and hit["Source"] == "missing":
                return self._out(source="missing", level="missing")
            if hit and hit["Source"] not in ("non_country",):
                src = hit["Source"]
                if src in ("territory", "historical"):
                    sub = hit["Subdivision"] or ""
                    if rest and rest.casefold() not in sub.casefold():
                        sub = f"{sub}, {rest}".strip(", ") if sub else rest
                    return self._out(hit["Country"], hit["Country_ISO3"], sub, src, src)
                if src == "subdivision":
                    sub = rest or hit["Subdivision"]
                    return self._out(hit["Country"], hit["Country_ISO3"], sub, src, "subdivision")
                sub = rest
                if hit["Country"] == "United States" and not sub and us_sub:
                    sub = us_sub
                return self._out(hit["Country"], hit["Country_ISO3"], sub, src,
                                 "country_subdivision" if sub else "country")
            # 首段是大陆/海洋：Africa: Kenya / Indian Ocean:Reunion Island,...
            if fold(first) in _REGIONS or (hit and hit["Source"] == "non_country"):
                parts = [p.strip() for p in rest.split(",") if p.strip()]
                for i, part in enumerate(parts):
                    rh = self._lookup(part)
                    if rh and rh["Country"]:
                        sub_parts = []
                        if rh["Source"] in ("territory", "historical") and rh["Subdivision"]:
                            sub_parts.append(rh["Subdivision"])
                        sub_parts += parts[i + 1:]
                        sub = ", ".join(sub_parts).strip(", ")
                        level = rh["Source"] if rh["Source"] in ("territory", "historical") else (
                            "country_subdivision" if sub else "country")
                        return self._out(rh["Country"], rh["Country_ISO3"], sub,
                                         "geo_after_region", level)
                return self._out(source="unresolved", level="unresolved")
            # 首段是州/省（California: ...）
            if us_sub and fold(first) in {fold(v) for v in US_STATE_BY_ABBR.values()}:
                return self._out("United States", "USA", rest or first, "usa_state", "subdivision")
            return self._out(source="unresolved", level="unresolved")

        # 2) 逗号（无冒号）：先找真正的国家 token（优先最后一段，
        #    如 "Casa Grande, Arizona, USA"），找不到国家再退回州/省 token。
        if "," in text:
            parts = [p.strip() for p in text.split(",") if p.strip()]
            hit_i = None
            for i in range(len(parts) - 1, -1, -1):
                hit = self._lookup(parts[i])
                if hit and hit["Country"] and hit["Source"] in (
                    "geo", "geo_alias", "territory", "historical"
                ):
                    hit_i = i
                    break
            if hit_i is None:
                for i in range(len(parts) - 1, -1, -1):
                    hit = self._lookup(parts[i])
                    if hit and hit["Country"]:
                        hit_i = i
                        break
            if hit_i is not None:
                hit = self._lookup(parts[hit_i])
                sub = ", ".join(parts[:hit_i] + parts[hit_i + 1:]).strip()
                if hit["Source"] in ("territory", "historical"):
                    sub = hit["Subdivision"] or sub
                    level = hit["Source"]
                elif hit["Source"] == "subdivision":
                    sub = hit["Subdivision"] or sub
                    level = "subdivision"
                else:
                    level = "country_subdivision" if sub else "country"
                if hit["Country"] == "United States" and not sub and us_sub:
                    sub = us_sub
                return self._out(hit["Country"], hit["Country_ISO3"], sub, "geo_comma", level)
            # 逗号但没有任何国家 token：继续按整串尝试

        # 3) 整串
        hit = self._lookup(text)
        if hit:
            if hit["Source"] in ("missing", "non_country"):
                return self._out(source=hit["Source"], level=hit["Source"])
            sub = hit["Subdivision"]
            level = hit["Source"] if hit["Source"] in ("territory", "historical", "subdivision") else "country"
            # 美国州名/缩写已由 subdivision 表覆盖；Georgia 若 USA=GA 则按州处理
            if fold(text) == "georgia" and usa == "GA":
                return self._out("United States", "USA", "Georgia", "usa_state", "subdivision")
            if hit["Country"] == "United States" and not sub and us_sub:
                sub = us_sub
                level = "country_subdivision"
            return self._out(hit["Country"], hit["Country_ISO3"], sub, hit["Source"], level)

        if fold(text) in _MISSING:
            return self._out(source="missing", level="missing")
        if fold(text) in _REGIONS:
            return self._out(source="non_country", level="non_country")
        return self._out(source="unresolved", level="unresolved")


_DEFAULT = None


def get_normalizer(path: str = DEFAULT_ALIASES) -> CountryNormalizer:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = CountryNormalizer(path)
    return _DEFAULT


def normalize_geo(raw, usa_state="", normalizer: CountryNormalizer | None = None):
    return (normalizer or get_normalizer()).normalize(raw, usa_state)
