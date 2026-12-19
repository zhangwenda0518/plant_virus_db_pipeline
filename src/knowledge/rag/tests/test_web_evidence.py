"""Unit tests for ``src/knowledge/rag/web_evidence.py`` -- no real network.

Every HTTP call is mocked with ``unittest.mock``; the suite is a standalone
``unittest`` module so it can be run either with::

    python -m unittest discover -s src/knowledge/rag/tests -p "test_web_evidence.py" -v

or with pytest (``unittest.TestCase`` classes are collected normally).
"""

import contextlib
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import web_evidence as we  # noqa: E402  (import after sys.path bootstrap)

_ENV_KEYS = (
    "SERPER_KEY_ID",
    "JINA_API_KEYS",
    "PVDB_WEB_EVIDENCE",
    "PVDB_WEB_TIMEOUT",
    "PVDB_WEB_MAX_VISITS",
)


@contextlib.contextmanager
def clean_env(**overrides):
    """Run with the module's env vars cleared, then apply ``overrides``."""
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    try:
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        for key, value in overrides.items():
            os.environ[key] = str(value)
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class FakeResponse:
    """Just enough of ``requests.Response`` for the module under test."""

    def __init__(self, text="", *, json_data=None, status_code=200, headers=None,
                 encoding="utf-8"):
        self._text = text
        self.content = text.encode("utf-8")
        self.status_code = status_code
        self._json = json_data
        self.headers = dict(headers or {"Content-Type": "text/html; charset=utf-8"})
        self.encoding = encoding

    @property
    def text(self):
        return self._text

    def json(self):
        if self._json is None:
            raise ValueError("response has no JSON body")
        return self._json

    def iter_content(self, chunk_size=65536):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start:start + chunk_size]


EPMC_PAYLOAD = {
    "resultList": {
        "result": [
            {
                "id": "12345678",
                "source": "MED",
                "title": "Tobacco mosaic virus <i>in</i> tomato",
                "authorString": "Doe J, Roe R.",
                "journalTitle": "Plant Pathology",
                "pubYear": "2019",
                "doi": "10.1000/xyz123",
                "abstractText": "<h4>Abstract</h4>Tobacco mosaic virus causes mosaic symptoms.",
            },
            {
                "id": "PMC7654321",
                "source": "PMC",
                "title": "Cucumber mosaic virus transmission by aphids",
                "authorString": "Smith A.",
                "journalTitle": "Virology",
                "pubYear": "2021",
                "doi": "",
                "abstractText": "Aphids transmit cucumber mosaic virus.",
            },
        ]
    }
}

ARTICLE_HTML = """<!doctype html>
<html><head>
  <title>Tobacco mosaic virus transmission</title>
  <style>.hidden { color: red; }</style>
  <script>/* check_secrets: ignore (test fixture) */ var secret = "SCRIPT_TEXT_SHOULD_NOT_APPEAR";</script>
</head>
<body>
  <nav>Home | About | Login</nav>
  <h1>Tobacco mosaic virus</h1>
  <p>Tobacco mosaic virus (TMV) is transmitted mechanically and causes mosaic
     symptoms in tomato and pepper.</p>
  <p>Seed transmission of tobacco mosaic virus is rare, whereas aphid
     transmission of TMV has never been reported.</p>
  <noscript>NOSCRIPT_TEXT_SHOULD_NOT_APPEAR</noscript>
  <p>Unrelated paragraph about weather patterns in the northern hemisphere and
     the price of coffee in Brazil.</p>
</body></html>
"""


class SearchEuropePmcTest(unittest.TestCase):
    def test_parse_two_records(self):
        with clean_env():
            with mock.patch.object(we.requests, "get", return_value=FakeResponse(
                json_data=EPMC_PAYLOAD
            )) as get:
                rows = we.search("tobacco mosaic virus", top_k=5)

        self.assertEqual(len(rows), 2)
        self.assertEqual(get.call_count, 1)
        requested = get.call_args[0][0]
        self.assertIn("europepmc/webservices/rest/search", requested)
        self.assertIn("format=json", requested)
        self.assertIn("resultType=core", requested)
        self.assertIn("pageSize=5", requested)
        self.assertIn("query=tobacco%20mosaic%20virus", requested)

        first, second = rows
        self.assertEqual(first["source"], "europepmc")
        self.assertEqual(first["url"], "https://doi.org/10.1000/xyz123")
        self.assertEqual(first["doi"], "10.1000/xyz123")
        self.assertEqual(first["year"], "2019")
        self.assertEqual(first["journal"], "Plant Pathology")
        self.assertEqual(first["authors"], "Doe J, Roe R.")
        self.assertNotIn("<i>", first["title"])
        self.assertIn("Tobacco mosaic virus", first["title"])
        self.assertNotIn("<h4>", first["abstract"])
        self.assertIn("mosaic symptoms", first["abstract"])
        self.assertTrue(first["fetched_at"].endswith("Z"))

        # no DOI -> canonical Europe PMC article URL
        self.assertEqual(second["url"], "https://europepmc.org/article/PMC/PMC7654321")
        self.assertEqual(second["doi"], "")

    def test_status_reports_keyless_defaults(self):
        with clean_env():
            cfg = we.status()
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["providers"], {"search": "europepmc", "visit": "direct-html"})
        self.assertIn("Europe PMC", cfg["note"])

    def test_search_returns_empty_on_network_error(self):
        with clean_env():
            with mock.patch.object(we.requests, "get", side_effect=OSError("boom")):
                self.assertEqual(we.search("tobacco mosaic virus"), [])


class SearchSerperTest(unittest.TestCase):
    def test_serper_parse_when_key_set(self):
        payload = {
            "organic": [
                {
                    "title": "Aphid transmission of potyviruses",
                    "link": "https://example.org/aphids",
                    "snippet": "Non-persistent transmission by aphids is common.",
                    "date": "Mar 12, 2020",
                },
                {
                    "title": "Second hit",
                    "link": "https://example.org/second",
                    "snippet": "Another snippet.",
                    "date": "",
                },
            ]
        }
        with clean_env(SERPER_KEY_ID="test-key-123"):
            with mock.patch.object(
                we.requests, "post", return_value=FakeResponse(json_data=payload)
            ) as post:
                rows = we.search("potyvirus aphid transmission", top_k=2)
            cfg = we.status()

        self.assertEqual(len(rows), 2)
        self.assertEqual(post.call_count, 1)
        url = post.call_args[0][0]
        self.assertEqual(url, "https://google.serper.dev/search")
        headers = post.call_args[1]["headers"]
        self.assertEqual(headers["X-API-KEY"], "test-key-123")
        self.assertEqual(post.call_args[1]["json"], {"q": "potyvirus aphid transmission", "num": 2})

        first = rows[0]
        self.assertEqual(first["source"], "serper")
        self.assertEqual(first["url"], "https://example.org/aphids")
        self.assertEqual(first["abstract"], "Non-persistent transmission by aphids is common.")
        self.assertEqual(first["year"], "2020")
        self.assertEqual(first["title"], "Aphid transmission of potyviruses")
        self.assertEqual(rows[1]["year"], "")

        self.assertEqual(cfg["providers"]["search"], "serper")
        self.assertNotIn("test-key-123", json.dumps(cfg))

    def test_serper_with_jina_reported_in_status(self):
        with clean_env(SERPER_KEY_ID="k1", JINA_API_KEYS="j1,j2"):
            cfg = we.status()
        self.assertEqual(cfg["providers"], {"search": "serper", "visit": "jina"})
        self.assertNotIn("k1", json.dumps(cfg))
        self.assertNotIn("j1", json.dumps(cfg))


class DisabledTest(unittest.TestCase):
    def test_env_switch_disables_everything_without_network(self):
        with clean_env(PVDB_WEB_EVIDENCE="0"):
            with mock.patch.object(we.requests, "get") as get, mock.patch.object(
                we.requests, "post"
            ) as post:
                cfg = we.status()
                rows = we.search("tobacco mosaic virus")
                combined = we.search_and_visit("tobacco mosaic virus", "transmission")
                blocked_visit = we.visit("https://example.org/paper", "transmission")

        self.assertFalse(cfg["enabled"])
        self.assertIn("PVDB_WEB_EVIDENCE", cfg["note"])
        self.assertEqual(rows, [])
        self.assertFalse(combined["enabled"])
        self.assertEqual(combined["results"], [])
        self.assertFalse(blocked_visit["ok"])
        self.assertIsNotNone(blocked_visit["error"])
        get.assert_not_called()
        post.assert_not_called()


class SsrfGuardTest(unittest.TestCase):
    BLOCKED = [
        "file:///etc/passwd",
        "ftp://example.org/file",
        "http://localhost/admin",
        "http://LOCALHOST:8080/",
        "http://127.0.0.1/",
        "http://127.0.0.1:5000/health",
        "http://127.1/",
        "http://10.1.2.3/",
        "http://172.16.5.5/",
        "http://172.31.255.254/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://intranet/",
        "http://metadata.google.internal/",
        "http://user:pass@example.org/",
        "javascript:alert(1)",
        "",
    ]

    def test_blocked_urls_never_hit_the_network(self):
        with clean_env():
            with mock.patch.object(we.requests, "get") as get:
                for url in self.BLOCKED:
                    result = we.visit(url, "transmission")
                    self.assertFalse(result["ok"], url)
                    self.assertTrue(result["error"], url)
                    self.assertEqual(result["evidence"], "")
                get.assert_not_called()

    def test_public_urls_pass_the_guard(self):
        self.assertTrue(we._url_allowed("https://europepmc.org/article/MED/123"))
        self.assertTrue(we._url_allowed("http://example.org/a?b=1"))
        self.assertTrue(we._url_allowed("https://doi.org/10.1000/xyz123"))
        self.assertTrue(we._url_allowed("https://93.184.216.34/"))
        self.assertFalse(we._url_allowed("http://0.0.0.0/"))


class VisitExtractionTest(unittest.TestCase):
    def test_html_text_extraction_and_ranking(self):
        with clean_env():
            with mock.patch.object(
                we.requests, "get", return_value=FakeResponse(ARTICLE_HTML)
            ) as get:
                result = we.visit(
                    "https://example.org/tmv", "tobacco mosaic virus transmission"
                )

        self.assertTrue(result["ok"], result["error"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["title"], "Tobacco mosaic virus transmission")
        self.assertEqual(result["url"], "https://example.org/tmv")
        self.assertTrue(result["fetched_at"].endswith("Z"))
        self.assertNotIn("SCRIPT_TEXT_SHOULD_NOT_APPEAR", result["evidence"])
        self.assertNotIn("NOSCRIPT_TEXT_SHOULD_NOT_APPEAR", result["evidence"])
        self.assertNotIn("color: red", result["evidence"])
        self.assertIn("transmitted mechanically", result["evidence"])
        self.assertIn("Seed transmission", result["evidence"])
        # the unrelated sentence should lose to the two on-topic paragraphs
        self.assertNotIn("price of coffee", result["evidence"])
        self.assertIn("tobacco", result["rational"])
        self.assertIn("transmission", result["rational"])
        self.assertTrue(result["summary"])
        self.assertEqual(len(result["summary"]), min(400, len(we._collapse(result["evidence"]))))
        self.assertNotIn("\n", result["summary"])

        # direct fetch uses the descriptive UA + configured timeout
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args[1]["headers"]["User-Agent"], we.USER_AGENT)
        self.assertEqual(get.call_args[1]["timeout"], 8.0)

    def test_max_chars_truncates_evidence(self):
        long_html = "<html><body>" + "".join(
            "<p>Tobacco mosaic virus paragraph number %d describes transmission.</p>" % i
            for i in range(30)
        ) + "</body></html>"
        with clean_env():
            with mock.patch.object(we.requests, "get", return_value=FakeResponse(long_html)):
                result = we.visit("https://example.org/long", "tobacco transmission",
                                  max_chars=300)
        self.assertTrue(result["ok"])
        self.assertLessEqual(len(result["evidence"]), 300)
        self.assertGreater(len(result["evidence"]), 100)

    def test_env_timeout_is_honoured(self):
        with clean_env(PVDB_WEB_TIMEOUT="3"):
            with mock.patch.object(
                we.requests, "get", return_value=FakeResponse(ARTICLE_HTML)
            ) as get:
                we.visit("https://example.org/tmv", "tobacco")
        self.assertEqual(get.call_args[1]["timeout"], 3.0)

    def test_pmc_fulltext_xml_is_preferred(self):
        xml = """<article><front><article-meta>
            <title-group><article-title>Aphid transmission of cucumber mosaic virus</article-title>
            </title-group></article-meta></front>
            <body><p>Cucumber mosaic virus is transmitted by aphids in a non-persistent
            manner. This paragraph is long enough to be kept as evidence text.</p></body>
            </article>"""
        with clean_env():
            with mock.patch.object(
                we.requests, "get", return_value=FakeResponse(xml)
            ) as get:
                result = we.visit(
                    "https://europepmc.org/article/PMC/PMC7654321",
                    "aphid transmission cucumber mosaic virus",
                )
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["title"], "Aphid transmission of cucumber mosaic virus")
        self.assertIn("non-persistent", result["evidence"])
        self.assertEqual(get.call_count, 1)
        self.assertIn("PMC7654321/fullTextXML", get.call_args[0][0])

    def test_doi_url_resolves_pmcid_and_uses_fulltext(self):
        lookup = {"resultList": {"result": [{"id": "123", "pmcid": "PMC999"}]}}
        xml = (
            "<article><front><article-meta><title-group>"
            "<article-title>Whitefly transmission of TYLCV</article-title>"
            "</title-group></article-meta></front><body><p>"
            "Tomato yellow leaf curl virus is transmitted by the whitefly Bemisia tabaci "
            "in a persistent manner, which is the key epidemiological trait of this virus."
            "</p></body></article>"
        )
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            if "resultType=lite" in url:
                return FakeResponse(json_data=lookup)
            if "PMC999/fullTextXML" in url:
                return FakeResponse(xml)
            return FakeResponse(ARTICLE_HTML)

        with clean_env():
            with mock.patch.object(we.requests, "get", side_effect=fake_get):
                result = we.visit("https://doi.org/10.1000/xyz999", "whitefly transmission")

        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(len(calls), 2)  # DOI lookup, then fullTextXML (no HTML fetch)
        self.assertIn("europepmc/webservices/rest/search", calls[0])
        self.assertIn("DOI%3A%2210.1000%2Fxyz999%22", calls[0])
        self.assertIn("PMC999/fullTextXML", calls[1])
        self.assertEqual(result["title"], "Whitefly transmission of TYLCV")
        self.assertIn("Bemisia tabaci", result["evidence"])

    def test_jina_reader_path(self):
        jina_text = (
            "Title: Aphid transmission review\n"
            "URL Source: https://example.org/review\n"
            "Markdown Content:\n"
            "# Aphids\n\n"
            "Aphids transmit cucumber mosaic virus in a non-persistent manner, which makes "
            "control of this virus difficult in field crops.\n\n"
            "[Link text](https://example.org/x) about seed transmission of the virus in "
            "cucurbit crops and weeds.\n"
        )
        with clean_env(JINA_API_KEYS="jina-secret"):
            with mock.patch.object(
                we.requests, "get", return_value=FakeResponse(jina_text)
            ) as get:
                result = we.visit("https://example.org/review", "aphid transmission")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["title"], "Aphid transmission review")
        self.assertIn("non-persistent", result["evidence"])
        self.assertIn("Link text", result["evidence"])  # markdown link unwrapped
        self.assertNotIn("jina-secret", json.dumps(result))
        called_url = get.call_args[0][0]
        self.assertEqual(called_url, "https://r.jina.ai/https://example.org/review")
        self.assertEqual(get.call_args[1]["headers"]["Authorization"], "Bearer jina-secret")


class ErrorPathTest(unittest.TestCase):
    def test_visit_returns_ok_false_on_connection_error(self):
        with clean_env():
            with mock.patch.object(we.requests, "get", side_effect=OSError("connection refused")):
                result = we.visit("https://example.org/paper", "transmission")
        self.assertFalse(result["ok"])
        self.assertIn("connection refused", result["error"])
        self.assertEqual(result["evidence"], "")
        self.assertEqual(result["summary"], "")

    def test_visit_returns_ok_false_on_http_500(self):
        with clean_env():
            with mock.patch.object(
                we.requests, "get", return_value=FakeResponse("oops", status_code=500)
            ):
                result = we.visit("https://example.org/paper", "transmission")
        self.assertFalse(result["ok"])
        self.assertIn("500", result["error"])

    def test_unreadable_page_returns_ok_false(self):
        with clean_env():
            with mock.patch.object(
                we.requests, "get", return_value=FakeResponse("<html><body></body></html>")
            ):
                result = we.visit("https://example.org/empty", "transmission")
        self.assertFalse(result["ok"])
        self.assertIn("no readable text", result["error"])


class SearchAndVisitTest(unittest.TestCase):
    def test_dedupe_limit_and_snippet_fallback(self):
        payload = {
            "resultList": {
                "result": [
                    {
                        "id": "1", "source": "MED",
                        "title": "Tobacco mosaic virus review",
                        "authorString": "Doe J.", "journalTitle": "J Virol",
                        "pubYear": "2018", "doi": "10.1000/aaa",
                        "abstractText": "Tobacco mosaic virus causes mosaic disease.",
                    },
                    {  # duplicate DOI -> must be dropped
                        "id": "2", "source": "MED",
                        "title": "Tobacco mosaic virus review (duplicate)",
                        "authorString": "Doe J.", "journalTitle": "J Virol",
                        "pubYear": "2018", "doi": "10.1000/aaa",
                        "abstractText": "Duplicate record with the same DOI.",
                    },
                    {
                        "id": "PMC333", "source": "PMC",
                        "title": "Aphid transmission of cucumber mosaic virus",
                        "authorString": "Smith A.", "journalTitle": "Virology",
                        "pubYear": "2020", "doi": "",
                        "abstractText": "Aphids transmit cucumber mosaic virus.",
                    },
                    {
                        "id": "4", "source": "MED",
                        "title": "Third distinct paper",
                        "authorString": "Roe R.", "journalTitle": "Plant Dis",
                        "pubYear": "2021", "doi": "10.1000/bbb",
                        "abstractText": "Snippet for the third paper.",
                    },
                ]
            }
        }

        def fake_get(url, **kwargs):
            if "europepmc/webservices/rest/search" in url:
                return FakeResponse(json_data=payload)
            return FakeResponse(ARTICLE_HTML)

        with clean_env(PVDB_WEB_MAX_VISITS="1"):
            with mock.patch.object(we.requests, "get", side_effect=fake_get) as get:
                combined = we.search_and_visit(
                    "tobacco mosaic virus", "transmission", top_k=4
                )
            page_fetches = [
                call for call in get.call_args_list
                if "europepmc/webservices/rest/search" not in call[0][0]
            ]

        self.assertTrue(combined["enabled"])
        self.assertEqual(len(combined["results"]), 3)  # 4 records, 1 duplicate
        self.assertEqual(len(page_fetches), 1)         # PVDB_WEB_MAX_VISITS=1

        visited, snippet_two, snippet_three = combined["results"]
        self.assertTrue(visited["ok"])
        self.assertIn("transmitted mechanically", visited["evidence"])
        self.assertEqual(visited["url"], "https://doi.org/10.1000/aaa")

        self.assertTrue(snippet_two["ok"])
        self.assertEqual(snippet_two["rational"], we.SNIPPET_RATIONAL)
        self.assertEqual(snippet_two["evidence"], "Aphids transmit cucumber mosaic virus.")
        self.assertEqual(
            snippet_two["summary"], "Aphids transmit cucumber mosaic virus."
        )
        self.assertEqual(snippet_two["url"], "https://europepmc.org/article/PMC/PMC333")

        self.assertEqual(snippet_three["rational"], we.SNIPPET_RATIONAL)
        self.assertEqual(snippet_three["title"], "Third distinct paper")
        self.assertIn("visited 1 page(s)", combined["note"])
        self.assertIn("2 result(s) from search snippets", combined["note"])

        # every visit dict keeps the documented keys; search metadata is additive
        required = {"ok", "url", "title", "fetched_at", "rational", "evidence",
                    "summary", "error"}
        for result in combined["results"]:
            self.assertTrue(required.issubset(set(result)), result.keys())
            self.assertEqual(result["source"], "europepmc")
            self.assertTrue(result.get("doi") or result["url"])
        self.assertNotIn("doi", snippet_two)  # no DOI -> key omitted, not empty
        self.assertEqual(snippet_two["year"], "2020")
        self.assertEqual(snippet_two["journal"], "Virology")
        self.assertEqual(visited["doi"], "10.1000/aaa")

    def test_visit_failure_falls_back_to_abstract(self):
        payload = {
            "resultList": {
                "result": [
                    {
                        "id": "1", "source": "MED", "title": "Paper with dead link",
                        "authorString": "Doe J.", "journalTitle": "J Virol",
                        "pubYear": "2018", "doi": "10.1000/ccc",
                        "abstractText": "Abstract survives even when the page does not.",
                    }
                ]
            }
        }

        def fake_get(url, **kwargs):
            if "europepmc/webservices/rest/search" in url:
                return FakeResponse(json_data=payload)
            raise OSError("publisher blocked the request")

        with clean_env():
            with mock.patch.object(we.requests, "get", side_effect=fake_get):
                combined = we.search_and_visit("tobacco", "transmission", top_k=1)

        self.assertTrue(combined["enabled"])
        result = combined["results"][0]
        self.assertTrue(result["ok"])
        self.assertIn("Abstract survives", result["evidence"])
        self.assertIn(we.SNIPPET_RATIONAL, result["rational"])
        self.assertIn("publisher blocked", result["rational"])

    def test_no_results_disables(self):
        with clean_env():
            with mock.patch.object(
                we.requests, "get", return_value=FakeResponse(json_data={"resultList": {}})
            ):
                combined = we.search_and_visit("no hits expected", "goal", top_k=2)
        self.assertFalse(combined["enabled"])
        self.assertEqual(combined["results"], [])
        self.assertIn("no results", combined["note"])

    def test_redirect_to_private_host_is_blocked(self):
        redirect = FakeResponse(
            "", status_code=302, headers={"Location": "http://127.0.0.1/secret"}
        )
        with clean_env():
            with mock.patch.object(we.requests, "get", return_value=redirect) as get:
                result = we.visit("https://example.org/redirect", "transmission")
        self.assertFalse(result["ok"])
        self.assertIn("redirect blocked", result["error"])
        self.assertEqual(get.call_count, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
