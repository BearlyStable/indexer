import io
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
import urllib.error
from unittest import mock

from book_indexer import lexicon, rarity
from book_indexer.build import Index
from book_indexer.plain import write_report
from tests.test_cli import run


class ListFile(unittest.TestCase):
    """Point the technical word list at a file of the test's own, and put things back afterwards."""

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.path = Path(self.folder.name) / "technical-words.txt"
        patcher = mock.patch.dict(os.environ, {"BOOK_INDEXER_TECHNICAL_WORDS": str(self.path)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(lexicon._load.cache_clear)
        lexicon._load.cache_clear()


class ReadingTheList(ListFile):
    def test_the_words_and_where_they_came_from(self):
        self.path.write_text("# Technical words\n# Fetched 2026-12-15 from the API\nbracket\nalphabet\n\n", encoding="utf-8")
        self.assertEqual(lexicon.words(), frozenset({"bracket", "alphabet"}))
        self.assertEqual(lexicon.source(), "technical-words.txt: 2 words from Wiktionary, fetched 2026-12-15")

    def test_without_a_list_there_are_no_words_and_no_source(self):
        self.assertEqual(lexicon.words(), frozenset())
        self.assertEqual(lexicon.source(), "")


class FetchingTheList(ListFile):
    """The Wiktionary API, answered from a table: category -> (kind -> pages, with a continuation on the first)."""

    CATEGORIES = {
        ("Category:en:Computing", "page"): [["Bracket", "hello world", "C++", "cache"], ["Alphabet"]],
        ("Category:en:Computing", "subcat"): [["Category:en:Computing/Data"]],
        ("Category:en:Computing/Data", "page"): [["Checksum", "ab"]],
        ("Category:en:Computing/Data", "subcat"): [["Category:en:Too deep"]],
        ("Category:en:Too deep", "page"): [["unreachable"]],
    }

    def answer(self, params):
        pages = self.CATEGORIES.get((params["cmtitle"], params["cmtype"]), [[]])
        part = int(params.get("cmcontinue", 0))
        reply = {"query": {"categorymembers": [{"title": title} for title in pages[part]]}}
        if part + 1 < len(pages):
            reply["continue"] = {"cmcontinue": str(part + 1)}
        return reply

    def fetch(self, **patches):
        values = {"PAUSE": 0, "ROOTS": ("Category:en:Computing",), **patches}
        with mock.patch.object(lexicon, "_get", self.answer), mock.patch.multiple(lexicon, **values):
            return lexicon.fetch(say=lambda message: None)

    def test_single_words_of_the_categories_and_their_subcategories_are_written_sorted(self):
        path, count = self.fetch()
        self.assertEqual((path, count), (self.path, 4))
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertTrue(all(line.startswith("#") for line in lines[:3]))
        self.assertIn("CC BY-SA 4.0", lines[1])
        self.assertEqual(lines[3:], ["alphabet", "bracket", "cache", "checksum"])  # No phrase, symbol or 2-letter word.
        self.assertEqual(lexicon.words(), frozenset({"alphabet", "bracket", "cache", "checksum"}))

    def test_a_second_level_of_subcategories_is_not_followed(self):
        self.fetch()
        self.assertNotIn("unreachable", lexicon.words())

    def test_the_number_of_categories_is_capped(self):
        self.fetch(CATEGORY_LIMIT=1)
        self.assertEqual(lexicon.words(), frozenset({"alphabet", "bracket", "cache"}))

    def test_a_site_that_says_slow_down_is_waited_for(self):
        slow = urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", {"Retry-After": "7"}, None)
        good = mock.MagicMock()
        good.__enter__.return_value = io.BytesIO(b'{"query": {"categorymembers": []}}')
        with mock.patch("urllib.request.urlopen", side_effect=[slow, good]), mock.patch("time.sleep") as sleep:
            self.assertEqual(lexicon._get({"action": "query"}), {"query": {"categorymembers": []}})
        sleep.assert_called_once_with(7)


class Command(ListFile):
    def test_fetching_says_where_the_words_went_and_under_what_licence(self):
        with mock.patch.object(lexicon, "fetch", return_value=(self.path, 9356)):
            code, out, _ = run("--fetch-technical-words")
        self.assertEqual(code, 0)
        self.assertIn("9,356 words written to", out)
        self.assertIn("CC BY-SA 4.0", out)

    def test_a_failed_fetch_is_reported_and_exits_nonzero(self):
        with mock.patch.object(lexicon, "fetch", side_effect=urllib.error.URLError("no route")):
            code, out, _ = run("--fetch-technical-words")
        self.assertEqual(code, 1)
        self.assertIn("Could not fetch the list", out)

    def test_check_reports_both_data_sources(self):
        _, out, _ = run("--check")
        self.assertIn("Rare words: wordfreq is not installed", out)
        self.assertIn("Technical words: no list yet (book-index --fetch-technical-words)", out)
        self.path.write_text("# Fetched 2026-12-15 from the API\nbracket\n", encoding="utf-8")
        lexicon._load.cache_clear()
        with mock.patch.object(rarity, "_load", lambda: (None, "fake 1.0")):
            _, out, _ = run("--check")
        self.assertIn("Rare words: fake 1.0", out)
        self.assertIn("Technical words: technical-words.txt: 1 words from Wiktionary, fetched 2026-12-15", out)


class Report(unittest.TestCase):
    def lines(self, **details):
        stream = io.StringIO()
        write_report(stream, Index([], [], **details))
        return stream.getvalue()

    def test_the_report_says_which_data_the_rules_used(self):
        used = self.lines(rarity="wordfreq 3.1.1", technical="technical-words.txt: 9 words from Wiktionary")
        self.assertIn("rare words: admitted using wordfreq 3.1.1", used)
        self.assertIn("technical words: admitted using technical-words.txt: 9 words from Wiktionary", used)

    def test_the_report_says_what_to_install_or_fetch_when_a_source_is_missing(self):
        nothing = self.lines()
        self.assertIn("rare words: not admitted, because wordfreq is not installed", nothing)
        self.assertIn("technical words: not admitted, because the list is missing and so is wordfreq", nothing)
        no_list = self.lines(rarity="wordfreq 3.1.1")
        self.assertIn("(run book-index --fetch-technical-words)", no_list)
