"""Focused checks for editorial pages. Run with python scripts/test_publication.py."""
import json
from hashlib import sha256
import unittest
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from publication_check import compare, DOCS, OUT, EDITION, gallery_receipt


def page(path):
    return BeautifulSoup((DOCS / path).read_bytes(), "html.parser")


class PublicationTests(unittest.TestCase):
    def test_evidence_is_checked_in_its_own_row(self):
        from publication_check import ledger_evidence_matches as matches
        row = '<tr data-field="evidence_entries"><td>12</td></tr>'
        self.assertTrue(matches(row, 12))
        self.assertFalse(matches(row+'<p>13</p>', 13))
        self.assertFalse(matches(row+row, 12))
        self.assertFalse(matches('', 12))

    def test_sync_preserves_index_owned_counts(self):
        from sync_numbers import expected_platform
        stats = expected_platform({"full_records": 200, "ref_species_ictv": 42, "ref_records": 90})
        self.assertNotIn("full_sequences", stats)
        self.assertNotIn("species", stats)
        self.assertEqual(stats["reference_records"], 90)

    def test_identity(self):
        self.assertTrue(compare(["A.1", "B.1"], ["A.1", "B.1"]))
        for a, b in [([], []), (["A"], ["A.1"]), (["A"], ["A", "B"]),
                     (["A", "A"], ["A", "A"]), (["B", "A"], ["A", "B"])]:
            self.assertFalse(compare(a, b))

    def test_receipts(self):
        for line in (OUT / "SHA256SUMS.txt").read_text().splitlines():
            digest, name = line.split()
            self.assertEqual(sha256((OUT / name).read_bytes()).hexdigest(), digest)
        for name, text in gallery_receipt().items():
            self.assertEqual((OUT / name).read_text(encoding="utf8"), text)

    def test_editorial_links(self):
        for name in ["index.html", "help/index.html", "numbers.html", "citation.html",
                     "license.html", "download.html", "compare/databases.html", "coverage/index.html",
                     "full/index.html", "reference_index.html"]:
            doc = page(name)
            for tag in doc.select('script[type="application/ld+json"]'):
                json.loads(tag.get_text())
            for tag in doc.select('a[href^="/release/"], .pv-resources a'):
                url = urlsplit(tag["href"])
                target = DOCS / url.path.lstrip("/")
                if target.is_dir():
                    target /= "index.html"
                self.assertTrue(target.is_file(), tag)
                if url.fragment:
                    self.assertIsNotNone(page(target).find(id=url.fragment))
            if name in ("index.html", "download.html", "numbers.html", "help/index.html"):
                for old in ["8,611", "8,575", "213,112", "213,751", "5,084"]:
                    self.assertNotIn(old, str(doc), name)

    def test_downloads(self):
        # These four files live on the production mounts, not in the checkout.
        mounted = {"/reference/REF_ANNOTATION.md", "/structures3d/atlas/data/proteins.json",
                   "/structures3d/atlas/data/stats.json", "/structures3d/atlas/data/virus_coverage.json"}
        doc = page("download.html")
        for tag in doc.select("a[download]"):
            path = urlsplit(tag["href"]).path
            if path not in mounted:
                self.assertTrue((DOCS / path.lstrip("/")).is_file(), path)
        self.assertFalse(doc.select('a[href*="accession_map.tsv"]'))
        self.assertEqual(len(doc.select("#archive h2")), 1)
        self.assertIn(EDITION, doc.get_text())


if __name__ == "__main__":
    unittest.main()
