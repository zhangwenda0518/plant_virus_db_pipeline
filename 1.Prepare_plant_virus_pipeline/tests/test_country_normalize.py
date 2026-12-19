#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_country_normalize.py — Geo_Location 国家/州省归一回归

覆盖：
  - Country:Subdivision（China:Yunnan / USA:California / Japan:Iwate, Yamagata）
  - 国家别名（Turkey / South Korea / Iran / Russia）
  - 属地映射（Reunion→France, Puerto Rico→United States, West Bank→Palestine）
  - 州省单独出现（California / Yunnan）与 USA 州缩写
  - 逗号地址（Casa Grande, Arizona, USA）
  - 大陆前缀（Africa: Kenya / Indian Ocean:Reunion Island,...）
  - 缺失/非国家（missing / Indian Ocean）
  - Georgia 的美国州 vs 国家歧义（USA=GA）
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(MOD, "lib"))

from country_normalize import CountryNormalizer  # noqa: E402


class CountryNormalizeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.n = CountryNormalizer()

    def check(self, raw, usa, country, iso3, sub, source, level):
        r = self.n.normalize(raw, usa)
        self.assertEqual(r["Country"], country, r)
        self.assertEqual(r["Country_ISO3"], iso3, r)
        self.assertEqual(r["Country_Subdivision"], sub, r)
        self.assertEqual(r["Country_Source"], source, r)
        self.assertEqual(r["Geo_Level"], level, r)

    def test_country_colon(self):
        self.check("China:Yunnan", "", "China", "CHN", "Yunnan", "geo", "country_subdivision")
        self.check("USA:California", "", "United States", "USA", "California", "geo_alias", "country_subdivision")
        self.check("Japan:Iwate, Yamagata", "", "Japan", "JPN", "Iwate, Yamagata", "geo", "country_subdivision")

    def test_aliases(self):
        self.check("Turkey", "", "Turkey", "TUR", "", "geo_alias", "country")
        self.check("South Korea", "", "South Korea", "KOR", "", "geo_alias", "country")
        self.check("Iran", "", "Iran", "IRN", "", "geo_alias", "country")
        self.check("Russia", "", "Russia", "RUS", "", "geo_alias", "country")

    def test_territories(self):
        self.check("Reunion", "", "France", "FRA", "Réunion", "territory", "territory")
        self.check("Puerto Rico", "", "United States", "USA", "Puerto Rico", "territory", "territory")
        self.check("West Bank", "", "Palestine", "PSE", "West Bank", "territory", "territory")

    def test_subdivisions(self):
        self.check("California", "", "United States", "USA", "California", "subdivision", "subdivision")
        self.check("Yunnan", "", "China", "CHN", "Yunnan", "subdivision", "subdivision")

    def test_usa_state_code(self):
        self.check("USA", "CA", "United States", "USA", "California", "geo_alias", "country_subdivision")
        self.check("", "CA", "United States", "USA", "California", "usa_state", "subdivision")

    def test_comma_address(self):
        self.check("Casa Grande, Arizona, USA", "", "United States", "USA",
                   "Casa Grande, Arizona", "geo_comma", "country_subdivision")

    def test_region_prefix(self):
        self.check("Africa: Kenya", "", "Kenya", "KEN", "", "geo_after_region", "country")
        self.check("Indian Ocean:Reunion Island,Plaine des Cafres", "", "France", "FRA",
                   "Réunion, Plaine des Cafres", "geo_after_region", "territory")

    def test_missing_and_non_country(self):
        self.check("", "", "", "", "", "missing", "missing")
        self.check("missing", "", "", "", "", "missing", "missing")
        self.check("Indian Ocean", "", "", "", "", "non_country", "non_country")

    def test_georgia_context(self):
        self.check("Georgia", "GA", "United States", "USA", "Georgia", "usa_state", "subdivision")
        self.check("Georgia", "", "Georgia", "GEO", "", "geo", "country")


if __name__ == "__main__":
    unittest.main(verbosity=2)
