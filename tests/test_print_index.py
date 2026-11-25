import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pymupdf

from book_indexer.cli import main
from book_indexer.evaluate import evaluate
from book_indexer.print_index import reference_terms


class PaperLookupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "output"
        self.index = self.output / "index.json"
        self.cues = self.root / "cues.json"
        self.cues.write_text(json.dumps([dict(query="where to measure the trees", heading=" CEDAR   plots ",
                                              pages=[dict(volume="Book 2", physical_page=2)]),
                                         dict(query="western slope", pages=[dict(volume="Book 2", physical_page=2)])]))

    def build_books(self):
        vocabulary = self.root / "terms.txt"
        vocabulary.write_text("Cedar plots\n")
        for book in (2, 1):
            with pymupdf.open() as document:
                for number in (1, 2):
                    page = document.new_page()
                    if number == 2:
                        page.insert_text((50, 130), "Cedar plots", fontsize=18)
                    page.insert_text((50, 180), f"Measure cedar plots along the western slope in study area {book}.")
                    page.insert_text((280, 810), str(number))
                document.save(self.root / f"Book {book}.pdf")
        self.args = ["build", str(self.root / "Book 2.pdf"), str(self.root / "Book 1.pdf"),
                     "--method", "structure", "--method", "wordbooks", "--technical-wordbook", str(vocabulary),
                     "--output-dir", str(self.output)]
        self.assertEqual(main(self.args), 0)

    def assert_printed_pages(self, expected_bold):
        self.assertIn("Cedar plots: 1(1, 2) 2(1, 2)", (self.output / "index.txt").read_text(encoding="utf-8"))
        with ZipFile(self.output / "index.docx") as document:
            body = ET.fromstring(document.read("word/document.xml"))
        self.assertIsNotNone(body.find(".//{*}trPr/{*}tblHeader"))
        for row in body.findall(".//{*}tr"):
            cells = row.findall("{*}tc")
            if len(cells) == 1:
                continue  # Repeating section header.
            heading, references = cells
            if heading.find(".//{*}t").text == "Cedar plots":
                runs = references.findall(".//{*}r")
                self.assertEqual("".join(run.find("{*}t").text for run in runs), "1(1, 2) 2(1, 2)")
                self.assertEqual([run.find("{*}t").text for run in runs if run.find("{*}rPr/{*}b") is not None],
                                 expected_bold)
                return
        self.fail("Cedar plots missing from Word index")

    def test_tied_strongest_and_pinned_pages_stay_in_book_and_page_order(self):
        self.build_books()
        self.assert_printed_pages(["2", "2"])
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main(["evaluate", str(self.cues), str(self.index), "--ranking", "print"]), 0)
        hit, miss = json.loads(stdout.getvalue())[0]["lookups"]
        self.assertEqual(hit["first_acceptable_position"], 4)
        self.assertIsNone(hit["rank"])
        self.assertEqual(hit["bold_pages"], [["Book 1", 2], ["Book 2", 2]])
        self.assertEqual(hit["first_acceptable_bold_position"], 2)
        self.assertFalse(miss["heading_found"])
        self.assertIsNone(miss["rank"])
        self.assertTrue(evaluate(self.cues, [self.index], "full-text")[0]["lookups"][1]["pages"])

        report = json.loads((self.output / "build-report.json").read_text())
        digest = report["inputs"][0]["document_sha256"]  # Book 2 was supplied first.
        review = self.root / "review.toml"
        review.write_text(f'[[pin]]\nterm = "Cedar plots"\nphysical_page = 1\ndocument_sha256 = "{digest}"\n')
        self.assertEqual(main([*self.args, "--review", str(review)]), 0)
        self.assert_printed_pages(["1"])
        hit = evaluate(self.cues, [self.index], "print")[0]["lookups"][0]
        self.assertEqual(hit["bold_pages"], [("Book 2", 1)])

    def test_unresolved_legacy_slots_keep_their_position_and_old_builds_still_compare(self):
        self.build_books()
        legacy = self.root / "legacy.txt"
        legacy.write_text("Cedar plots: 2(97, 98, 99, 2)\n")
        args = ["compare", str(legacy), "--output-dir", str(self.output), "--exam-cues", str(self.cues)]
        self.assertEqual(main(args), 0)
        report_path = self.output / "exam-report.json"
        report = json.loads(report_path.read_text())
        legacy_print = next(item for item in report["comparisons"]
                            if item["index"] == "pdf2index" and item["ranking"] == "print")
        result = legacy_print["lookups"][0]
        self.assertEqual(result["pages"], [None] * 3)
        self.assertIsNone(result["rank"])
        self.assertEqual(result["first_acceptable_position"], 4)

        data = json.loads(self.index.read_text(encoding="utf-8"))
        del data["print_headings"]
        self.index.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(main(args), 0)
        report = json.loads(report_path.read_text())
        self.assertIn("Rebuild", report["print_evaluation_note"])
        self.assertEqual({item["ranking"] for item in report["comparisons"]}, {"exact", "lexical", "full-text"})
        with self.assertRaisesRegex(ValueError, "Rebuild"):
            evaluate(self.cues, [self.index], "print")

    def test_definition_keeps_layout_evidence_and_only_explicit_one_off_codes_print(self):
        source = self.root / "Atlas.pdf"
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((50, 130), "Terrace deposits", fontsize=20)
            page.insert_text((50, 170), "Terrace deposits is a category in the field guide.")
            page.insert_text((50, 200), "The survey assigns code:TR27. The notes also mention XZ99 once.")
            page.insert_text((50, 230), "Surface condition is a detail from the notes.")
            document.save(source)
        self.assertEqual(main(["build", str(source), "--output-dir", str(self.output)]), 0)
        data = json.loads(self.index.read_text(encoding="utf-8"))
        row = next(row for row in data["references"] if row["term"] == "Terrace deposits")
        self.assertEqual(row["role"], "definition")
        self.assertIn("heading", row["roles"].split(";"))
        self.assertIn("Terrace deposits", data["print_headings"])
        self.assertIn("TR27", data["print_headings"])
        self.assertNotIn("XZ99", data["print_headings"])
        self.assertNotIn("Surface condition", data["print_headings"])

    def test_paper_edition_preserves_saved_citations_and_checks_word_ranges(self):
        self.build_books()
        edition = self.root / "paper"
        legacy = self.root / "saved.txt"
        legacy.write_text("Old spelling: 2(2) | 1(1, 99)\nCedar plots: 1(1)\n", encoding="utf-8")
        word = self.root / "prior.docx"
        with ZipFile(word, "w") as archive:
            archive.writestr("word/document.xml", """<document><tbl>
              <tr><tc><p><t>Western slope</t></p></tc><tc><p><t>1:1-2, 2:99</t></p></tc></tr>
              <tr><tc><p><t>Western slop</t></p></tc><tc><p><t>1:1</t></p></tc></tr>
            </tbl></document>""")
        args = ["paper", str(self.output), "--keep-pdf2index", str(legacy), "--verify-word-index", str(word),
                "--title", "Field guide", "--output-dir", str(edition)]
        self.assertEqual(main(args), 1)
        report_path = edition / "paper-report.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["unresolved_legacy"], 1)
        self.assertEqual(report["verified_word_citations"], 2)
        self.assertEqual(report["word_index_checks"]["unmapped"], 1)
        self.assertEqual(report["word_index_checks"]["unconfirmed"], 1)
        old = report["print_headings"]["Old spelling"]
        self.assertEqual([(p["volume"], p["physical_page"]) for p in old], [("Book 1", 1), ("Book 2", 2)])
        self.assertIn("Western slope", set(reference_terms(edition / "exam-index.docx")))
        with pymupdf.open(edition / "exam-index.pdf") as document:
            self.assertEqual(len(document), report["a4_pages"])
            self.assertEqual(document[0].rect, pymupdf.paper_rect("a4"))
            self.assertIn("Old spelling:", document[0].get_text())
            self.assertIn("W", [item[1] for item in document.get_toc()])
        self.assertEqual(evaluate(self.cues, [report_path], "print")[0]["lookups"][0]["first_acceptable_position"], 4)

    def test_paper_coverage_only_adds_supported_subjects_to_uncited_pages(self):
        self.build_books()
        data = json.loads(self.index.read_text(encoding="utf-8"))
        for term, pages in data["print_headings"].items():
            data["print_headings"][term] = [p for p in pages if p["volume"] != "Book 2"]
        for row in data["references"]:
            if row["volume"] == "Book 2" and row["physical_page"] == 2:
                row["needs_review"] = True
        self.index.write_text(json.dumps(data), encoding="utf-8")
        edition = self.root / "paper"
        self.assertEqual(main(["paper", str(self.output), "--cover-pages", "--output-dir", str(edition)]), 0)
        report = json.loads((edition / "paper-report.json").read_text(encoding="utf-8"))
        self.assertEqual((report["cited_numbered_pages"], report["numbered_pages"], report["supplemental_pages"]),
                         (3, 4, 1))
        self.assertEqual(report["unrepresented_numbered_pages"],
                         [dict(volume="Book 2", physical_page=2, printed_label="2")])
