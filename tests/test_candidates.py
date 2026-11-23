from pathlib import Path
import unittest

from book_indexer.candidates import Wordbooks, identifiers, page_candidates, structure
from book_indexer.native import Line, Page, merge_occurrences, occurrences


def line(text, x=55, y=140):
    return Line(text, (x, y, x + len(text) * 5, y + 11), 11, False)


class CandidateTests(unittest.TestCase):
    def test_definition_descriptions_comparisons_and_defaults(self):
        examples = (
            ("A device that measures ambient pressure is called a barometer.", {
                "barometer": "definition", "device that measures ambient pressure": "definition description",
            }),
            ("Bulk density is the mass per unit volume.", {
                "Bulk density": "definition", "mass per unit volume": "definition description",
            }),
            ("C++ vs. .NET", {"C++ vs .NET": "comparison", "C++": "comparison", ".NET": "comparison"}),
            ("Unlike rock salt, table salt contains added minerals.", {
                "rock salt vs table salt": "comparison", "rock salt": "comparison", "table salt": "comparison",
            }),
            ("By default, the quiet period is fifteen minutes.", {
                "quiet period": "default", "default quiet period": "default",
            }),
            ("The quiet period defaults to fifteen minutes.", {
                "quiet period": "default", "default quiet period": "default",
            }),
            ("Default value for the quiet period: fifteen minutes.", {
                "quiet period": "default", "default quiet period": "default",
            }),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                self.assertEqual({candidate.term: candidate.role for candidate in structure(text, False)}, expected)

    def test_default_and_comparison_rank_above_incidental_lookup_pages(self):
        books = Wordbooks()
        books.terms.update({"quiet period": "quiet period", "dry storage": "dry storage"})
        books.widths = sorted({len(term.split()) for term in books.terms})
        pages = [
            Page(1, "", "", "missing", [line("The manual mentions quiet period and dry storage.")], set()),
            Page(2, "", "", "missing", [line("The quiet period defaults to fifteen minutes.")], set()),
            Page(3, "", "", "missing", [line("Dry storage versus cold storage")], set()),
        ]
        rows = list(merge_occurrences(occurrences(
            Path("synthetic.pdf").resolve(), "Volume", "fingerprint", pages,
            {"structure", "wordbooks", "keywords"}, books,
        )))
        for term, expected in (("quiet period", [2, 1]), ("dry storage", [3, 1])):
            with self.subTest(term=term):
                self.assertEqual([row["physical_page"] for row in rows if row["term"].casefold() == term], expected)

    def test_context_numbers_and_table_evidence(self):
        self.assertEqual({candidate.term for candidate in identifiers("TCP port 443. HTTP status code 204. 53/udp.")}, {
            "Port 443", "TCP port 443", "HTTP status 204", "Port 53", "UDP port 53",
        })
        self.assertEqual(list(identifiers("Port 65536, HTTP status 600, and the year 2024.")), [])
        lines = [
            line("2019 Report date", y=120),
            line("Event ID", y=140), line("Description", x=185, y=140),
            line("1234", y=160), line("Recording started", x=185, y=160),
            line("1235 Recording ended", y=180),
            line("2025 Report date", y=250),
        ]
        matches = list(page_candidates(lines, 11, {"identifiers"}, Wordbooks()))
        self.assertEqual([(candidate.term, evidence.text) for evidence, candidate in matches], [
            ("Event ID 1234", "1234"), ("Event ID 1235", "1235 Recording ended"),
        ])


if __name__ == "__main__":
    unittest.main()
