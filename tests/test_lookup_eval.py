import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from book_indexer.build import BookInfo, Entry, Index, Ref
from book_indexer.plain import write_json

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "lookup_eval.py"
spec = importlib.util.spec_from_file_location("lookup_eval", SCRIPT)
lookup_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lookup_eval)


def index(*entries):
    """An index.json body: each entry is (heading, [(book, page), ...])."""
    return {"entries": [{"term": term, "refs": [{"book": book, "page": str(page)} for book, page in refs]}
                        for term, refs in entries]}


def by_page(*entries):
    pages = {}
    for entry in index(*entries)["entries"]:
        for ref in entry["refs"]:
            pages.setdefault((ref["book"], ref["page"]), set()).add(entry["term"])
    return pages


def question(text, *pages):
    return {"id": "Q", "text": text, "spans": lookup_eval.parse_pages(list(pages))}


class PageTests(unittest.TestCase):
    def test_pages_and_ranges(self):
        self.assertEqual(lookup_eval.parse_pages(["3:135", "5:57-72", "9"]),
                         [(3, "135", None), (5, "57", "72"), (1, "9", None)])
        self.assertEqual(lookup_eval.parse_pages("2:4, 2:9–11"), [(2, "4", None), (2, "9", "11")])

    def test_expand_widens_numbers_only(self):
        self.assertEqual(lookup_eval.expand([(1, "10", "12")]), {(1, "10"), (1, "11"), (1, "12")})
        self.assertEqual(lookup_eval.expand([(1, "5", None)], 1), {(1, "4"), (1, "5"), (1, "6")})
        self.assertEqual(lookup_eval.expand([(1, "xii", None)], 2), {(1, "xii")})
        self.assertEqual(lookup_eval.expand([(2, "1", None)], 3), {(2, str(n)) for n in range(0, 5)})
        self.assertEqual(lookup_eval.expand(lookup_eval.parse_pages("=003"), 2), {(1, "003")})

    def test_bad_pages_are_refused(self):
        for item in ("3:", "1:=", "1:3-", "1:PDF twelve"):
            with self.subTest(item=item), self.assertRaises(ValueError):
                lookup_eval.parse_pages([item])
        with self.assertRaises(ValueError):
            lookup_eval.expand(lookup_eval.parse_pages(["9-4"]))


class MatchTests(unittest.TestCase):
    def found(self, heading, text, lenient=False):
        pages = by_page((heading, [(1, 5)]))
        return lookup_eval.lookup(pages, question(text, "5"), 0, lenient)["matched"]

    def test_either_side_of_an_acronym_heading_matches(self):
        for heading in ("CSR (Certificate Signing Request)", "Certificate Signing Request (CSR)"):
            with self.subTest(heading=heading):
                self.assertTrue(self.found(heading, "Which file holds the CSR sent to the CA?"))
                self.assertTrue(self.found(heading, "What is a certificate signing request?"))

    def test_whole_words_only(self):
        self.assertEqual(self.found("sid", "What is inside the token?"), [])
        self.assertEqual(self.found("SID", "Which SID is shown?"), ["SID"])

    def test_punctuation_does_not_matter_and_short_forms_never_match(self):
        self.assertTrue(self.found("ntds.dit", "Where is NTDS.DIT stored?"))
        self.assertEqual(self.found("is", "What is it?"), [])

    def test_a_heading_filed_under_the_surname_matches_the_name_in_the_question(self):
        self.assertEqual(self.found("Turing, Alan", "Who proved this? Alan Turing, in 1936"), ["Turing, Alan"])
        self.assertEqual(self.found("Turing, Alan", "What did Turing say about Alan?"), [])

    def test_lenient_accepts_words_in_any_order(self):
        text = "The password file is read by which tool?"
        self.assertEqual(self.found("file password", text), [])
        self.assertEqual(self.found("file password", text, lenient=True), ["file password"])


class PagesOpenedTests(unittest.TestCase):
    """The reader looks up the most specific heading in the question first, and opens bold pages first."""
    entries = [("ticket", [(1, "2", False), (1, "9", False)]),
               ("golden ticket", [(1, "5", False), (1, "7", True)]),
               ("krbtgt", [(1, "40", False)])]

    def test_the_most_specific_heading_in_the_question_is_tried_first(self):
        found = question("How is a golden ticket forged?", "5")
        self.assertEqual([page for _, page, _ in lookup_eval.page_order(self.entries, found)], ["7", "5", "2", "9"])
        self.assertEqual(lookup_eval.pages_opened(self.entries, found), 2)

    def test_headings_in_the_question_come_before_those_only_in_the_options(self):
        found = question("Which account signs a ticket?\n- krbtgt\n- Guest", "40")
        self.assertEqual(lookup_eval.pages_opened(self.entries, found), 3)

    def test_a_sub_entry_whose_qualifier_is_in_the_question_is_tried_first(self):
        entries = [("Kerberos", [(1, "2", True), (1, "9", False)], ""),
                   ("Kerberos", [(1, "30", False)], "pass-the-ticket"),
                   ("Kerberos", [(1, "50", False)], "delegation")]
        found = question("Which Kerberos pass-the-ticket step comes first?", "30")
        self.assertEqual(lookup_eval.pages_opened(entries, found), 1)
        self.assertEqual(lookup_eval.pages_opened(entries, question("What is Kerberos?", "50")), None)

    def test_an_abbreviation_matches_only_in_capitals(self):
        entries = [("COM (Component Object Model)", [(1, "7", False)], "")]
        self.assertIsNone(lookup_eval.pages_opened(entries, question("Which site is evil.com or com?", "7")))
        self.assertEqual(lookup_eval.pages_opened(entries, question("Which COM object is hijacked?", "7")), 1)

    def test_an_answer_no_matching_heading_cites_is_never_reached(self):
        self.assertIsNone(lookup_eval.pages_opened(self.entries, question("What is a golden ticket?", "60")))
        self.assertEqual(lookup_eval.pages_opened(self.entries, question("What is a golden ticket?", "6"), 1), 1)


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        self.pages = by_page(("firewall", [(1, 10)]), ("DHCP", [(1, 11)]), ("unrelated", [(1, 30)]))

    def test_window_finds_a_heading_on_a_neighbouring_page(self):
        questions = [question("How does DHCP hand out addresses?", "1:10")]
        result = lookup_eval.evaluate(self.pages, questions, window=2)
        self.assertFalse(result["rows"][0]["exact"]["matched"])
        self.assertEqual(result["rows"][0]["near"]["matched"], ["DHCP"])

    def test_page_without_headings_is_not_cited(self):
        result = lookup_eval.evaluate(self.pages, [question("Anything", "1:99")], window=0)
        self.assertEqual(result["rows"][0]["exact"], {"cited": False, "matched": [], "headings": 0})

    def test_questions_without_pages_are_skipped_and_counted(self):
        none = {"id": "N", "text": "No page", "spans": []}
        result = lookup_eval.evaluate(self.pages, [none, question("firewall rules", "10")], window=0)
        self.assertEqual((len(result["rows"]), result["skipped"]), (1, 1))

    def test_exported_labels_round_trip_without_matching_plain_page_three(self):
        labels = [("Appendix", "A-3", 9), ("Chapter", "3-12", 10),
                  ("Unnumbered", "PDF 12", 12), ("Decoy", "3", 3)]
        entries = [Entry(term, "term", [Ref(1, physical, label, True)]) for term, label, physical in labels]
        book = BookInfo(1, "Sample", Path("sample.pdf"), pages=12)
        with tempfile.TemporaryDirectory() as folder:
            index_file, questions_file = Path(folder, "index.json"), Path(folder, "questions.json")
            with index_file.open("w", encoding="utf-8") as stream:
                write_json(stream, Index([book], entries), "Sample index")
            # Every heading occurs in the question, so only its page can rule out a decoy.
            text = "Appendix, Chapter, Unnumbered or Decoy?"
            questions_file.write_text(json.dumps([
                {"text": text, "pages": page} for page in ("1:A-3", "1:=3-12", "1:PDF 12", "1:3-12")
            ]), encoding="utf-8")
            result = lookup_eval.evaluate(lookup_eval.load_index(index_file),
                                          lookup_eval.load_questions(questions_file))
        for score in ("exact", "near"):
            self.assertEqual([row[score]["matched"] for row in result["rows"]],
                             [["Appendix"], ["Chapter"], ["Unnumbered"], ["Decoy"]])

    def test_command_line_report(self):
        with tempfile.TemporaryDirectory() as folder:
            index_file, questions_file = Path(folder, "index.json"), Path(folder, "questions.json")
            index_file.write_text(json.dumps(index(("firewall", [(1, 10)]), ("DHCP", [(1, 11)]))))
            questions_file.write_text(json.dumps([
                {"id": "A", "text": "Which firewall blocks it?", "pages": ["10"]},
                {"id": "B", "text": "What hands out addresses?", "pages": "1:11"},
                {"id": "C", "text": "Concept only"}]))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(lookup_eval.main([str(index_file), str(questions_file), "--window", "0"]), 0)
            text = out.getvalue()
            self.assertIn("questions with answer pages   2   (skipped without pages: 1)", text)
            self.assertIn("cited 2/2 (100%)", text)
            self.assertIn("findable 1/2 (50%)", text)
            self.assertIn("not findable: B", text)

    def test_unreadable_files_stop_with_a_message(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder, "bad.json")
            bad.write_text("{}")
            with self.assertRaises(SystemExit) as stop:
                lookup_eval.load_index(bad)
            self.assertIn("not an index.json", str(stop.exception))
            bad.write_text(json.dumps([{"id": "X", "pages": ["oops:"]}]))
            with self.assertRaises(SystemExit) as stop:
                lookup_eval.load_questions(bad)
            self.assertIn("question X", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
