import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from book_indexer.build import BuildOptions, build_index
from book_indexer.cache import ExtractionCache
from book_indexer.suggest import ClaudeCLI, Suggester, on_page, parse_headings, provider_from
from tests.support import FILLER, course_book, make_book

PAGE = "A tide gauge measures sea level at the coast. " + FILLER * 2


class Model:
    local, name = True, "test model"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def complete(self, messages, schema):
        self.calls.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class SuggestTests(unittest.TestCase):
    def test_only_headings_written_on_the_page_survive(self):
        self.assertEqual(on_page(["tide gauge", "Sea Level", "tsunami", "tide", "x", "sea level"], PAGE),
                         ["tide gauge", "sea level", "tide"])
        self.assertEqual(parse_headings('Sure:\n```json\n{"headings": ["tide gauge"]}\n```'), ["tide gauge"])
        with self.assertRaises(ValueError):
            parse_headings('{"headings": "tide gauge"}')

    def test_answers_are_cached_and_three_failures_end_the_asking(self):
        with TemporaryDirectory() as root:
            cache = ExtractionCache(Path(root) / "cache.sqlite3")
            try:
                model = Model('{"headings": ["tide gauge", "made up"]}')
                suggester = Suggester(model, cache)
                self.assertEqual(suggester(PAGE), ["tide gauge"])
                self.assertEqual(suggester(PAGE), ["tide gauge"])
                self.assertEqual((len(model.calls), suggester.asked, suggester.cached), (1, 1, 1))
                self.assertEqual(suggester("Too short to ask about."), [])
                failing = Suggester(Model(ValueError("down"), "not json", OSError("down"), '{"headings": []}'), cache)
                for number in range(4):
                    self.assertEqual(failing(PAGE + str(number)), [])
                self.assertEqual(len(failing.provider.calls), 3)
                self.assertIn("stopped answering", failing.summary())
                self.assertEqual((failing.asked, failing.failed), (3, 3))
                self.assertIn("3 pages asked (3 failed)", failing.summary())
                once = Suggester(Model(OSError("timed out"), '{"headings": ["tide gauge"]}'))
                self.assertEqual((once(PAGE + "a"), once(PAGE + "b")), ([], ["tide gauge"]))
                self.assertIn("2 pages asked (1 failed)", once.summary())
            finally:
                cache.close()

    def test_model_headings_enter_the_index_on_the_page_they_came_from(self):
        pages, numbers = course_book()
        with TemporaryDirectory() as root:
            path = Path(root) / "book.pdf"
            make_book(path, pages, numbers=numbers)
            suggester = Suggester(Model(*['{"headings": ["krbtgt hash", "not on the page"]}'] * 10))
            index = build_index([path], BuildOptions(prompt=False, suggest=suggester))
        found = {entry.term: entry for entry in index.entries}
        self.assertEqual([ref.label for ref in found["krbtgt hash"].refs], ["2"])
        self.assertEqual(found["krbtgt hash"].why, "model suggestion")
        self.assertNotIn("not on the page", found)

    def test_claude_gets_the_page_on_stdin_with_no_tools(self):
        with patch("book_indexer.suggest.shutil.which", return_value="/bin/claude"), \
                patch("book_indexer.suggest.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps({"result": '{"headings": ["tide gauge"]}'})
            self.assertEqual(Suggester(ClaudeCLI("", 9))(PAGE), ["tide gauge"])
        command, options = run.call_args
        self.assertEqual(command[0][command[0].index("--tools") + 1], "")
        self.assertIn("--safe-mode", command[0])
        self.assertNotIn("tide gauge", " ".join(command[0]))
        self.assertIn("tide gauge", options["input"])
        self.assertEqual(options["timeout"], 9)

    def test_provider_names(self):
        self.assertTrue(provider_from("ollama:qwen3:8b").local)
        self.assertFalse(provider_from("claude").local)
        for bad in ("ollama", "gpt", "ollama:some model", "openrouter:nomodel"):
            with self.assertRaises(ValueError):
                provider_from(bad)
        with patch.dict("os.environ", {"OPENROUTER_API_KEY": ""}), self.assertRaises(ValueError):
            provider_from("openrouter:vendor/model")


if __name__ == "__main__":
    unittest.main()
