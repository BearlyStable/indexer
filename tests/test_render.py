import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

import pymupdf

from book_indexer.build import BookInfo, Entry, Index, Ref
from book_indexer.ordering import section, sort_key
from book_indexer.render import page_runs, reference_text, rows, write_all, write_text


def refs(book, *labels, primary=()):
    return [Ref(book, 100 + position, str(label), str(label) in primary) for position, label in enumerate(labels)]


def sample(books=2):
    infos = [BookInfo(number, f"Book <{number}>", Path(f"{number}.pdf"), pages=60, indexed=58,
                      numbering="printed page numbers") for number in range(1, books + 1)]
    entries = [
        Entry("access control", "term", refs(1, 4, 5, 6, 9, primary=("5",)), "marked"),
        Entry("access control list", "term", refs(1, 12), "recurring phrase"),
        Entry("access token", "term", refs(1, 13) + (refs(2, "2-1", "2-2", "2-3") if books > 1 else []), "heading"),
        Entry("<script>alert(1)</script>", "code", refs(1, 20), "code"),
        Entry("C:\\Windows\\System32\\config\\SAM\\" + "x" * 60, "artifact", refs(1, "PDF 3"), "exact identifier"),
    ]
    return Index(infos, sorted(entries, key=lambda entry: (section(entry.term) != "#", sort_key(entry.term))))


class ReferenceTests(unittest.TestCase):
    def test_three_consecutive_pages_become_a_range(self):
        self.assertEqual(page_runs(refs(1, 4, 5, 6, 9, primary=("5",))), [("4-6", True), ("9", False)])
        self.assertEqual(page_runs(refs(1, 4, 5, 9)), [("4", False), ("5", False), ("9", False)])

    def test_chapter_style_numbers_are_never_ranged(self):
        self.assertEqual([text for text, _ in page_runs(refs(1, "2-1", "2-2", "2-3"))], ["2-1", "2-2", "2-3"])

    def test_one_book_needs_no_book_number(self):
        self.assertEqual(reference_text(sample().entries[2], single=False), "1(13) | 2(2-1, 2-2, 2-3)")
        self.assertEqual(reference_text(sample(1).entries[0], single=True), "4-6, 9")
        stream = io.StringIO()
        write_text(stream, sample())
        self.assertEqual(stream.getvalue().splitlines()[0], "access control: 1(4-6, 9)")

    def test_families_nest_under_their_first_member(self):
        (_, group), *_ = rows(sample())
        self.assertEqual([(shown, nested) for _, shown, nested in group][:3],
                         [("access control", False), ("– list", True), ("access token", False)])


class FileTests(unittest.TestCase):
    def test_every_format_is_written_and_well_formed(self):
        with TemporaryDirectory() as root:
            written = write_all(Path(root) / "out", sample(), "Sample <Index>")
            self.assertEqual([path.name for path in written],
                             ["index.pdf", "index.docx", "index.txt", "index.html", "index.csv", "index.json",
                              "report.txt"])
            files = {path.name: path for path in written}
            with pymupdf.open(files["index.pdf"]) as document:
                text = document[0].get_text()
                self.assertIn("Sample <Index>", text)
                self.assertIn("access control", text)
                self.assertEqual([title for _, title, _ in document.get_toc()], ["A", "C", "S"])
                self.assertEqual(document.metadata["title"], "Sample <Index>")
            with ZipFile(files["index.docx"]) as archive:
                body = ElementTree.fromstring(archive.read("word/document.xml"))
                words = "".join(node.text or "" for node in body.iter() if node.tag.endswith("}t"))
                self.assertIn("access control", words)
                self.assertIn("Book <1>", words)
            page = files["index.html"].read_text(encoding="utf-8")
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
            self.assertNotIn("<script>alert(1)", page)
            with files["index.csv"].open(encoding="utf-8", newline="") as stream:
                table = list(csv.DictReader(stream))
            self.assertEqual((table[1]["term"], table[1]["page"], table[1]["primary"]), ("access control", "5", "yes"))
            data = json.loads(files["index.json"].read_text(encoding="utf-8"))
            self.assertEqual(data["entries"][0]["refs"][0], dict(book=1, page="4", pdf_page=100, primary=False))
            self.assertEqual(data["books"][1]["title"], "Book <2>")
            self.assertIn("printed page numbers", files["report.txt"].read_text(encoding="utf-8"))

    def test_chosen_formats_only(self):
        with TemporaryDirectory() as root:
            written = write_all(Path(root), sample(1), formats=["txt"])
            self.assertEqual([path.name for path in written], ["index.txt", "report.txt"])
            self.assertEqual(sorted(path.name for path in Path(root).iterdir()), ["index.txt", "report.txt"])


if __name__ == "__main__":
    unittest.main()
