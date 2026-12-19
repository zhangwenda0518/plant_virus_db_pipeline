#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_country_aliases.py — 生成国家/属地/州省别名字典

输出 `data/country_aliases.tsv`，供 `lib/country_normalize.py` 运行时查表
（运行时不依赖 pycountry）。构建时需要 pycountry。

字段：
  Alias_Key        归一化后的查表键（小写、去重音、去标点）
  Alias_Display    原始别名（便于人工核对）
  Country          标准国家/属地显示名（属地映射到主权国时留主权国）
  Country_ISO3     ISO 3166-1 alpha-3（科索沃 XKX、留尼汪 REU 等手工补）
  Source           geo / geo_alias / territory / historical / subdivision
  Subdivision      属地名 / 历史名 / 州省名（country-only 行为空）
"""
from __future__ import annotations

import os
import re
import sys
import unicodedata

try:
    import pycountry
except ImportError:
    sys.exit("需要 pycountry：pip install pycountry")

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data", "country_aliases.tsv")

# 常用短名（覆盖 pycountry 的官方长名，便于站点显示）
COMMON = {
    "USA": "United States",
    "GBR": "United Kingdom",
    "KOR": "South Korea",
    "PRK": "North Korea",
    "RUS": "Russia",
    "IRN": "Iran",
    "TUR": "Turkey",
    "VNM": "Vietnam",
    "TWN": "Taiwan",
    "TZA": "Tanzania",
    "COD": "DR Congo",
    "COG": "Republic of the Congo",
    "VEN": "Venezuela",
    "SYR": "Syria",
    "LAO": "Laos",
    "BOL": "Bolivia",
    "MDA": "Moldova",
    "FSM": "Micronesia",
    "PSE": "Palestine",
    "BRN": "Brunei",
    "CPV": "Cabo Verde",
    "SWZ": "Eswatini",
    "MKD": "North Macedonia",
    "TLS": "Timor-Leste",
    "CZE": "Czech Republic",
    "CIV": "Côte d'Ivoire",
    "REU": "Réunion",
    "SRB": "Serbia",
    "ATA": "Antarctica",
    "XKX": "Kosovo",
    "SJM": "Svalbard and Jan Mayen",
}


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# 手工国家别名（补充 pycountry 未覆盖的常用写法）
COUNTRY_ALIASES = {
    "usa": ("United States", "USA"),
    "us": ("United States", "USA"),
    "u s": ("United States", "USA"),
    "u s a": ("United States", "USA"),
    "united states of america": ("United States", "USA"),
    "uk": ("United Kingdom", "GBR"),
    "u k": ("United Kingdom", "GBR"),
    "great britain": ("United Kingdom", "GBR"),
    "britain": ("United Kingdom", "GBR"),
    "england": ("United Kingdom", "GBR"),
    "scotland": ("United Kingdom", "GBR"),
    "wales": ("United Kingdom", "GBR"),
    "northern ireland": ("United Kingdom", "GBR"),
    "south korea": ("South Korea", "KOR"),
    "korea": ("South Korea", "KOR"),
    "republic of korea": ("South Korea", "KOR"),
    "korea republic of": ("South Korea", "KOR"),
    "north korea": ("North Korea", "PRK"),
    "dprk": ("North Korea", "PRK"),
    "russia": ("Russia", "RUS"),
    "russian federation": ("Russia", "RUS"),
    "iran": ("Iran", "IRN"),
    "islamic republic of iran": ("Iran", "IRN"),
    "turkey": ("Turkey", "TUR"),
    "turkiye": ("Turkey", "TUR"),
    "vietnam": ("Vietnam", "VNM"),
    "viet nam": ("Vietnam", "VNM"),
    "taiwan": ("Taiwan", "TWN"),
    "taiwan province of china": ("Taiwan", "TWN"),
    "tanzania": ("Tanzania", "TZA"),
    "united republic of tanzania": ("Tanzania", "TZA"),
    "democratic republic of the congo": ("DR Congo", "COD"),
    "dr congo": ("DR Congo", "COD"),
    "drc": ("DR Congo", "COD"),
    "congo democratic republic of the": ("DR Congo", "COD"),
    "republic of the congo": ("Republic of the Congo", "COG"),
    "congo": ("Republic of the Congo", "COG"),
    "congo brazzaville": ("Republic of the Congo", "COG"),
    "venezuela": ("Venezuela", "VEN"),
    "bolivarian republic of venezuela": ("Venezuela", "VEN"),
    "syria": ("Syria", "SYR"),
    "syrian arab republic": ("Syria", "SYR"),
    "laos": ("Laos", "LAO"),
    "lao pdr": ("Laos", "LAO"),
    "lao people s democratic republic": ("Laos", "LAO"),
    "bolivia": ("Bolivia", "BOL"),
    "plurinational state of bolivia": ("Bolivia", "BOL"),
    "moldova": ("Moldova", "MDA"),
    "republic of moldova": ("Moldova", "MDA"),
    "micronesia": ("Micronesia", "FSM"),
    "federated states of micronesia": ("Micronesia", "FSM"),
    "palestine": ("Palestine", "PSE"),
    "state of palestine": ("Palestine", "PSE"),
    "brunei": ("Brunei", "BRN"),
    "brunei darussalam": ("Brunei", "BRN"),
    "cape verde": ("Cabo Verde", "CPV"),
    "cabo verde": ("Cabo Verde", "CPV"),
    "swaziland": ("Eswatini", "SWZ"),
    "eswatini": ("Eswatini", "SWZ"),
    "macedonia": ("North Macedonia", "MKD"),
    "former yugoslav republic of macedonia": ("North Macedonia", "MKD"),
    "the former yugoslav republic of macedonia": ("North Macedonia", "MKD"),
    "fyr macedonia": ("North Macedonia", "MKD"),
    "north macedonia": ("North Macedonia", "MKD"),
    "east timor": ("Timor-Leste", "TLS"),
    "timor leste": ("Timor-Leste", "TLS"),
    "czech republic": ("Czech Republic", "CZE"),
    "czechia": ("Czech Republic", "CZE"),
    "cote d ivoire": ("Côte d'Ivoire", "CIV"),
    "côte d ivoire": ("Côte d'Ivoire", "CIV"),
    "ivory coast": ("Côte d'Ivoire", "CIV"),
    "reunion": ("Réunion", "REU"),
    "réunion": ("Réunion", "REU"),
    "kosovo": ("Kosovo", "XKX"),
    "svalbard": ("Norway", "NOR"),
    "tromelin island": ("France", "FRA"),
}

# 属地/海外领地 → 主权国（Subdivision 保留属地名）
TERRITORIES = {
    "puerto rico": ("United States", "USA", "Puerto Rico"),
    "guam": ("United States", "USA", "Guam"),
    "virgin islands": ("United States", "USA", "U.S. Virgin Islands"),
    "us virgin islands": ("United States", "USA", "U.S. Virgin Islands"),
    "american samoa": ("United States", "USA", "American Samoa"),
    "northern mariana islands": ("United States", "USA", "Northern Mariana Islands"),
    "reunion": ("France", "FRA", "Réunion"),
    "réunion": ("France", "FRA", "Réunion"),
    "reunion island": ("France", "FRA", "Réunion"),
    "mayotte island": ("France", "FRA", "Mayotte"),
    "guadeloupe": ("France", "FRA", "Guadeloupe"),
    "martinique": ("France", "FRA", "Martinique"),
    "mayotte": ("France", "FRA", "Mayotte"),
    "french guiana": ("France", "FRA", "French Guiana"),
    "new caledonia": ("France", "FRA", "New Caledonia"),
    "french polynesia": ("France", "FRA", "French Polynesia"),
    "wallis and futuna": ("France", "FRA", "Wallis and Futuna"),
    "saint barthelemy": ("France", "FRA", "Saint Barthélemy"),
    "saint martin": ("France", "FRA", "Saint Martin"),
    "saint pierre and miquelon": ("France", "FRA", "Saint Pierre and Miquelon"),
    "tromelin island": ("France", "FRA", "Tromelin Island"),
    "greenland": ("Denmark", "DNK", "Greenland"),
    "faroe islands": ("Denmark", "DNK", "Faroe Islands"),
    "svalbard": ("Norway", "NOR", "Svalbard"),
    "jan mayen": ("Norway", "NOR", "Jan Mayen"),
    "hong kong": ("China", "CHN", "Hong Kong"),
    "macau": ("China", "CHN", "Macau"),
    "macao": ("China", "CHN", "Macao"),
    "west bank": ("Palestine", "PSE", "West Bank"),
    "gaza strip": ("Palestine", "PSE", "Gaza Strip"),
    "palestinian territories": ("Palestine", "PSE", "Palestinian Territories"),
}

# 历史实体 → 现代继承国（Subdivision 保留历史名）
HISTORICAL = {
    "yugoslavia": ("Serbia", "SRB", "Yugoslavia"),
    "serbia and montenegro": ("Serbia", "SRB", "Serbia and Montenegro"),
    "czechoslovakia": ("Czech Republic", "CZE", "Czechoslovakia"),
    "ussr": ("Russia", "RUS", "USSR"),
    "soviet union": ("Russia", "RUS", "USSR"),
    "zaire": ("DR Congo", "COD", "Zaire"),
    "east germany": ("Germany", "DEU", "East Germany"),
    "west germany": ("Germany", "DEU", "West Germany"),
}

# 非国家/缺失标记
MISSING = {
    "missing", "unknown", "not applicable", "not available", "not collected",
    "uncollected", "na", "n a", "none", "null", "unresolved", "unclassified",
    "not determined", "not known", "undetermined", "unspecified",
}
NON_COUNTRY = {
    "indian ocean", "world", "multiple", "various", "asia", "africa",
    "europe", "oceania", "south america", "north america", "antarctica region",
    "atlantic ocean", "pacific ocean", "mediterranean sea",
}

# 州/省/府 → 国家（Subdivision 保留州省名）
SUBDIVISIONS: dict[str, tuple[str, str, str]] = {}


def _add_subdiv(names, country, iso3):
    for n in names:
        if n:
            SUBDIVISIONS[fold(n)] = (country, iso3, n)


US_STATES = [
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado",
    "Connecticut", "Delaware", "Florida", "Georgia", "Hawaii", "Idaho",
    "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
    "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi",
    "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey",
    "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio",
    "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina",
    "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia",
    "Washington", "West Virginia", "Wisconsin", "Wyoming", "District of Columbia",
]
US_ABBR = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID",
    "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS",
    "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK",
    "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
    "WI", "WY", "DC",
]
# 州名与 US 缩写映射（R3 用 `USA` 列补 Subdivision 时使用）
US_STATE_BY_ABBR = dict(zip(US_ABBR, US_STATES))
_add_subdiv(US_STATES, "United States", "USA")
_add_subdiv(US_ABBR, "United States", "USA")

CA_PROVINCES = [
    "Alberta", "British Columbia", "Manitoba", "New Brunswick",
    "Newfoundland and Labrador", "Northwest Territories", "Nova Scotia",
    "Nunavut", "Ontario", "Prince Edward Island", "Quebec", "Saskatchewan",
    "Yukon",
]
CA_ABBR = ["AB", "BC", "MB", "NB", "NL", "NT", "NS", "NU", "ON", "PE", "QC", "SK", "YT"]
_add_subdiv(CA_PROVINCES, "Canada", "CAN")
_add_subdiv(CA_ABBR, "Canada", "CAN")

CN_PROVINCES = [
    "Anhui", "Beijing", "Chongqing", "Fujian", "Gansu", "Guangdong", "Guangxi",
    "Guizhou", "Hainan", "Hebei", "Heilongjiang", "Henan", "Hubei", "Hunan",
    "Inner Mongolia", "Jiangsu", "Jiangxi", "Jilin", "Liaoning", "Ningxia",
    "Qinghai", "Shaanxi", "Shandong", "Shanghai", "Shanxi", "Sichuan",
    "Tianjin", "Tibet", "Xizang", "Xinjiang", "Yunnan", "Zhejiang",
]
_add_subdiv(CN_PROVINCES, "China", "CHN")

IN_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Orissa", "Punjab", "Rajasthan",
    "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh",
    "Uttarakhand", "West Bengal", "Delhi", "Jammu and Kashmir", "Ladakh",
]
_add_subdiv(IN_STATES, "India", "IND")

BR_STATES = [
    "Acre", "Alagoas", "Amapá", "Amazonas", "Bahia", "Ceará",
    "Distrito Federal", "Espírito Santo", "Goiás", "Maranhão", "Mato Grosso",
    "Mato Grosso do Sul", "Minas Gerais", "Pará", "Paraíba", "Paraná",
    "Pernambuco", "Piauí", "Rio de Janeiro", "Rio Grande do Norte",
    "Rio Grande do Sul", "Rondônia", "Roraima", "Santa Catarina", "São Paulo",
    "Sergipe", "Tocantins",
]
BR_ABBR = [
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
]
_add_subdiv(BR_STATES, "Brazil", "BRA")
_add_subdiv(BR_ABBR, "Brazil", "BRA")

AU_STATES = [
    "Australian Capital Territory", "New South Wales", "Northern Territory",
    "Queensland", "South Australia", "Tasmania", "Victoria", "Western Australia",
]
AU_ABBR = ["ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA"]
_add_subdiv(AU_STATES, "Australia", "AUS")
_add_subdiv(AU_ABBR, "Australia", "AUS")

JP_PREF = [
    "Hokkaido", "Aomori", "Iwate", "Miyagi", "Akita", "Yamagata", "Fukushima",
    "Ibaraki", "Tochigi", "Gunma", "Saitama", "Chiba", "Tokyo", "Kanagawa",
    "Niigata", "Toyama", "Ishikawa", "Fukui", "Yamanashi", "Nagano", "Gifu",
    "Shizuoka", "Aichi", "Mie", "Shiga", "Kyoto", "Osaka", "Hyogo", "Nara",
    "Wakayama", "Tottori", "Shimane", "Okayama", "Hiroshima", "Yamaguchi",
    "Tokushima", "Kagawa", "Ehime", "Kochi", "Fukuoka", "Saga", "Nagasaki",
    "Kumamoto", "Oita", "Miyazaki", "Kagoshima", "Okinawa",
]
_add_subdiv(JP_PREF, "Japan", "JPN")

KR_PROV = [
    "Seoul", "Busan", "Daegu", "Incheon", "Gwangju", "Daejeon", "Ulsan",
    "Sejong", "Gyeonggi", "Gangwon", "Chungcheongbuk", "Chungcheongnam",
    "Jeollabuk", "Jeollanam", "Gyeongsangbuk", "Gyeongsangnam", "Jeju",
]
_add_subdiv(KR_PROV, "South Korea", "KOR")

ZA_PROV = [
    "Eastern Cape", "Free State", "Gauteng", "KwaZulu-Natal", "Limpopo",
    "Mpumalanga", "Northern Cape", "North West", "Western Cape",
]
_add_subdiv(ZA_PROV, "South Africa", "ZAF")

# 常见欧洲地区（可选，避免把地区当国家）
EU_REGIONS = {
    "Bavaria": ("Germany", "DEU"), "Baden-Wurttemberg": ("Germany", "DEU"),
    "Saxony": ("Germany", "DEU"), "Hesse": ("Germany", "DEU"),
    "Andalusia": ("Spain", "ESP"), "Catalonia": ("Spain", "ESP"),
    "Valencia": ("Spain", "ESP"), "Galicia": ("Spain", "ESP"),
    "Lombardy": ("Italy", "ITA"), "Tuscany": ("Italy", "ITA"),
    "Sicily": ("Italy", "ITA"), "Veneto": ("Italy", "ITA"),
    "Provence-Alpes-Cote d'Azur": ("France", "FRA"),
    "Occitanie": ("France", "FRA"), "Nouvelle-Aquitaine": ("France", "FRA"),
    "Brittany": ("France", "FRA"),
}
for _name, (_c, _i) in EU_REGIONS.items():
    SUBDIVISIONS[fold(_name)] = (_c, _i, _name)


def build():
    rows = {}
    # 1) pycountry 名称/官方名/alpha2/alpha3
    for c in pycountry.countries:
        display = COMMON.get(c.alpha_3, c.name)
        for alias in (c.name, getattr(c, "official_name", None), c.alpha_2, c.alpha_3):
            if alias:
                rows[fold(alias)] = (alias, display, c.alpha_3, "geo", "")
    # 2) 手工国家别名（覆盖 pycountry 长名）
    for alias, (display, iso3) in COUNTRY_ALIASES.items():
        rows[fold(alias)] = (alias, display, iso3, "geo_alias", "")
    # 3) 属地
    for alias, (display, iso3, sub) in TERRITORIES.items():
        rows[fold(alias)] = (alias, display, iso3, "territory", sub)
    # 4) 历史
    for alias, (display, iso3, sub) in HISTORICAL.items():
        rows[fold(alias)] = (alias, display, iso3, "historical", sub)
    # 5) 州省：不与已有国家名冲突才加入（Georgia / Washington 等上下文另处理）
    for alias, (display, iso3, sub) in SUBDIVISIONS.items():
        if alias not in rows:
            rows[alias] = (alias, display, iso3, "subdivision", sub)
    # 6) 缺失/非国家：仅当不是国家名时加入
    for alias in MISSING:
        if fold(alias) not in rows:
            rows[fold(alias)] = (alias, "", "", "missing", "")
    for alias in NON_COUNTRY:
        if fold(alias) not in rows:
            rows[fold(alias)] = (alias, "", "", "non_country", "")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        fh.write("Alias_Key\tAlias_Display\tCountry\tCountry_ISO3\tSource\tSubdivision\n")
        for key in sorted(rows):
            alias, display, iso3, source, sub = rows[key]
            fh.write(f"{key}\t{alias}\t{display}\t{iso3}\t{source}\t{sub}\n")
    print(f"wrote {OUT}: {len(rows)} aliases")
    from collections import Counter
    print(Counter(r[3] for r in rows.values()))


if __name__ == "__main__":
    build()
