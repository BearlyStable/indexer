import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import pymupdf

from book_indexer.build import BookInfo, Entry, Index, Ref
from book_indexer.ordering import section, sort_key
from book_indexer import render
from book_indexer.listing import key_title, legend, page_runs, reference_text, rows
from book_indexer.pdf import count_pages, write_pdf
from book_indexer.plain import write_json, write_text
from book_indexer.render import write_all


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
        self.assertEqual(page_runs(refs(1, 4, 5, 6, 9)), [("4-6", False), ("9", False)])
        self.assertEqual(page_runs(refs(1, 4, 5, 6, 9, primary=("4", "5", "6"))), [("4-6", True), ("9", False)])

    def test_bold_never_spreads_over_pages_that_are_not_bold(self):
        self.assertEqual(page_runs(refs(1, 1, 2, 3, primary=("2",))), [("1", False), ("2", True), ("3", False)])
        self.assertEqual(page_runs(refs(1, 1, 2, 3, 4, 5, 6, primary=("4", "5", "6"))),
                         [("1-3", False), ("4-6", True)])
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

    def test_a_sub_entry_prints_under_its_heading_and_names_both_in_plain_files(self):
        entries = [Entry("Kerberos", "term", refs(1, 3, 9), "heading"),
                   Entry("Kerberos", "term", refs(1, 40), "sub-entry", sub="pass-the-ticket"),
                   Entry("Kerberos delegation", "term", refs(1, 12), "heading")]
        shown = Index(sample().books, entries)
        (_, group), = rows(shown)
        self.assertEqual([(text, nested) for _, text, nested in group],
                         [("Kerberos", False), ("– delegation", True), ("– pass-the-ticket", True)])
        stream = io.StringIO()
        write_text(stream, shown)
        self.assertIn("Kerberos, pass-the-ticket: 1(40)", stream.getvalue())
        stream = io.StringIO()
        write_json(stream, shown, "T")
        found = json.loads(stream.getvalue())["entries"]
        self.assertEqual([entry.get("sub") for entry in found], [None, "pass-the-ticket", None])

    def test_a_spelled_out_acronym_is_its_own_heading_not_a_family_member(self):
        entries = [Entry("Berkeley Packet Filters", "term", refs(1, 3), "heading"),
                   Entry("Berkeley Packet Filters (BPF)", "term", refs(1, 4), "heading")]
        (_, group), = rows(Index(sample().books, entries))
        self.assertEqual([nested for _, _, nested in group], [False, False])


class PageCountTests(unittest.TestCase):
    def test_the_dry_run_counts_the_pages_the_pdf_gets(self):
        entries = [Entry(f"heading number {number:04}", "term", refs(1, number % 50 + 1, number % 7 + 60), "heading")
                   for number in range(900)]
        with TemporaryDirectory() as root:
            for columns, size in ((2, 9.0), (1, 12.0), (3, 7.0)):
                with self.subTest(columns=columns, size=size):
                    full = Index(sample().books, entries)
                    half = Index(sample().books, entries[:450])
                    for shown in (full, half):
                        counted = count_pages(shown, "T", columns=columns, font_size=size)
                        written = write_pdf(Path(root) / "x.pdf", shown, "T", columns=columns, font_size=size)
                        self.assertEqual(counted, written)
                    self.assertGreater(count_pages(full, "T", columns=columns, font_size=size),
                                       count_pages(half, "T", columns=columns, font_size=size))

    def test_headings_a_budget_cut_are_written_to_their_own_file(self):
        shown = sample(1)
        cut = next(entry for entry in shown.entries if entry.why == "exact identifier")
        shown.entries.remove(cut)
        shown.left_out, shown.page_limit, shown.pages_used = [cut], 1, 1
        with TemporaryDirectory() as root:
            written = write_all(Path(root), shown, formats=["txt"])
            self.assertEqual([path.name for path in written], ["index.txt", "left-out.csv", "report.txt"])
            lines = (Path(root) / "left-out.csv").read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "term,why,kept_at_detail,pages")
            self.assertTrue(lines[1].endswith(",exact identifier,compact,PDF 3"))
            report = (Path(root) / "report.txt").read_text(encoding="utf-8")
            self.assertIn("page budget: 1 pages asked, 1 used; 1 headings left out", report)

    def test_no_file_of_left_out_headings_when_nothing_was_cut(self):
        with TemporaryDirectory() as root:
            written = write_all(Path(root), sample(1), formats=["txt"])
            self.assertNotIn("left-out.csv", [path.name for path in written])


class LegendTests(unittest.TestCase):
    def test_the_key_says_how_each_book_is_numbered_when_they_differ(self):

        shown = sample(2)
        self.assertIn("Page numbers are the ones printed in the books.", legend(shown))
        self.assertEqual(key_title(shown, shown.books[0]), "Book <1>")
        shown.books[1].numbering = "PDF page numbers"
        lines = legend(shown)
        self.assertNotIn("Page numbers are the ones printed in the books.", lines)
        self.assertIn("The key below says how the pages of each book are numbered.", lines)
        self.assertEqual([key_title(shown, book) for book in shown.books],
                         ["Book <1> (printed page numbers)", "Book <2> (PDF page numbers)"])
        for book in shown.books:
            book.numbering = "page 1 is PDF page 3"
        self.assertIn("Page numbers count PDF page 3 as page 1.", legend(shown))

class PublishTests(unittest.TestCase):
    def test_an_input_named_like_an_output_is_never_replaced(self):
        with TemporaryDirectory() as root:
            source = Path(root) / "index.pdf"
            source.write_bytes(b"%PDF-1.7 the reader's book")
            with self.assertRaisesRegex(ValueError, "would replace the input"):
                write_all(Path(root), sample(1), protect=[source])
            self.assertEqual(source.read_bytes(), b"%PDF-1.7 the reader's book")
            self.assertEqual(sorted(path.name for path in Path(root).iterdir() if not path.name.startswith(".")),
                             ["index.pdf"])

    def test_a_file_held_open_leaves_the_previous_index_whole(self):
        with TemporaryDirectory() as root:
            root = Path(root)
            write_all(root, sample(1), formats=["docx", "txt", "json"])
            before = {path.name: path.read_bytes() for path in root.iterdir() if not path.name.startswith(".")}
            real = render.os.replace

            def locked(source, target):
                if Path(source) == root / "index.docx":
                    raise PermissionError(13, "The process cannot access the file")
                return real(source, target)

            with patch.object(render.os, "replace", side_effect=locked), \
                    self.assertRaisesRegex(OSError, "Close it in other programs"):
                write_all(root, sample(2), formats=["pdf", "docx", "txt", "json"])
            after = {path.name: path.read_bytes() for path in root.iterdir() if not path.name.startswith(".")}
            self.assertEqual(after, before)
            self.assertEqual([path.name for path in root.iterdir() if path.name.startswith(".book-index-stage-")], [])

    def test_two_runs_never_publish_into_one_folder_at_once(self):
        from book_indexer.files import directory_lock
        with TemporaryDirectory() as root, directory_lock(Path(root)):
            with self.assertRaisesRegex(OSError, "still writing"), directory_lock(Path(root), wait=.3):
                pass
            with directory_lock(Path(root) / "elsewhere", wait=.3):
                pass

    def test_files_the_previous_run_wrote_and_this_one_does_not_are_removed(self):
        shown = sample(1)
        cut = shown.entries.pop()
        shown.left_out, shown.page_limit, shown.pages_used = [cut], 1, 1
        with TemporaryDirectory() as root:
            root = Path(root)
            (root / "notes.txt").write_text("mine", encoding="utf-8")
            write_all(root, shown, formats=["txt", "json"])
            self.assertTrue((root / "left-out.csv").exists())
            written = write_all(root, sample(1), formats=["txt"])
            self.assertEqual(sorted(path.name for path in root.iterdir() if not path.name.startswith(".")),
                             ["index.txt", "notes.txt", "report.txt"])
            self.assertEqual([path.name for path in written], ["index.txt", "report.txt"])


class LetterPageTests(unittest.TestCase):
    def test_each_letter_starts_a_page_and_the_dry_run_counts_it(self):
        shown = sample()
        letters = [letter for letter, _ in rows(shown)]
        self.assertGreater(len(letters), 2)
        with TemporaryDirectory() as root:
            path = Path(root) / "x.pdf"
            self.assertEqual(write_pdf(path, shown, "T"), 1)
            self.assertEqual(write_pdf(path, shown, "T", letter_pages=True), len(letters))
            with pymupdf.open(path) as document:
                self.assertEqual(document.get_toc(), [[1, letter, number] for number, letter in enumerate(letters, 1)])
        self.assertEqual(count_pages(shown, "T"), 1)
        self.assertEqual(count_pages(shown, "T", letter_pages=True), len(letters))

    def test_the_dry_run_matches_the_pdf_when_letters_run_over_a_page(self):
        entries = sorted((Entry(f"{chr(97 + number % 26)}term number {number:04}", "term", refs(1, number % 50 + 1),
                                "heading") for number in range(900)), key=lambda entry: sort_key(entry.term))
        shown = Index(sample().books, entries)
        with TemporaryDirectory() as root:
            for columns, size in ((2, 9.0), (1, 12.0)):
                with self.subTest(columns=columns, size=size):
                    counted = count_pages(shown, "T", columns=columns, font_size=size, letter_pages=True)
                    written = write_pdf(Path(root) / "x.pdf", shown, "T", columns=columns, font_size=size,
                                        letter_pages=True)
                    self.assertEqual(counted, written)
                    self.assertGreater(counted, count_pages(shown, "T", columns=columns, font_size=size))

    def test_word_and_html_break_before_every_letter_but_the_first(self):
        shown = sample()
        letters = len(list(rows(shown)))
        with TemporaryDirectory() as root:
            for flag in (False, True):
                write_all(Path(root) / str(flag), shown, formats=["docx", "html"], letter_pages=flag)
                with ZipFile(Path(root) / str(flag) / "index.docx") as archive:
                    document = archive.read("word/document.xml").decode("utf-8")
                page = (Path(root) / str(flag) / "index.html").read_text(encoding="utf-8")
                self.assertEqual(document.count("pageBreakBefore"), letters - 1 if flag else 0)
                self.assertEqual("break-before: page" in page, flag)


def families(count=160):
    """Many families of headings with long page lists, so that columns break inside them."""
    entries = []
    for number in range(count):
        stem = f"{chr(97 + number * 26 // count)}topic {number:03}"
        entries.append(Entry(stem, "term", refs(1, *range(1, 30, 3)), "heading"))
        entries.extend(Entry(f"{stem} {word}", "term", refs(1, number % 40 + 1, 77), "heading")
                       for word in ("policy", "process", "review"))
    return Index(sample().books, sorted(entries, key=lambda entry: sort_key(entry.term)))


def column_tops(document):
    """For each column of each page: the text of its first line and whether that line is indented."""
    tops = []
    for page in document:
        lines = [line for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
                 if 36 < line["bbox"][1] < page.rect.height - 36]
        for right in (False, True):
            mine = sorted((line for line in lines if (line["bbox"][0] > page.rect.width / 2) == right),
                          key=lambda line: line["bbox"][1])
            if mine:
                tops.append((page.number, "".join(span["text"] for span in mine[0]["spans"]),
                             mine[0]["bbox"][3]))
    return tops


class PdfLayoutTests(unittest.TestCase):
    def test_no_column_opens_inside_an_entry_or_a_family(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "x.pdf"
            for letter_pages in (False, True):
                with self.subTest(letter_pages=letter_pages):
                    write_pdf(path, families(), "T", letter_pages=letter_pages)
                    with pymupdf.open(path) as document:
                        self.assertGreater(len(document), 3)
                        tops = column_tops(document)
                        text = "".join(page.get_text() for page in document)
                    for page, first, _ in tops[1:]:
                        self.assertNotRegex(first, r"^(–|\d)", f"page {page + 1} opens with {first!r}")
                    self.assertIn("(continued)", text)

    def test_the_columns_of_the_last_page_are_balanced(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "x.pdf"
            write_pdf(path, families(), "T")
            with pymupdf.open(path) as document:
                last = document[-1]
                lines = [line["bbox"] for block in last.get_text("dict")["blocks"] for line in block.get("lines", [])
                         if 36 < line["bbox"][1] < last.rect.height - 36]
                left = max(box[3] for box in lines if box[0] < last.rect.width / 2)
                right = max((box[3] for box in lines if box[0] > last.rect.width / 2), default=0)
        self.assertGreater(right, 0)
        self.assertLess(abs(left - right), 40)

    def test_an_entry_longer_than_a_column_flows_on_and_the_dry_run_counts_it(self):
        entries = [Entry("alpha", "term", refs(1, *range(1, 2400)), "heading"),
                   Entry("beta", "term", refs(1, 5), "heading")]
        shown = Index(sample().books, entries)
        with TemporaryDirectory() as root:
            path = Path(root) / "x.pdf"
            written = write_pdf(path, shown, "T")
            with pymupdf.open(path) as document:
                text = "".join(page.get_text() for page in document)
        self.assertEqual(written, count_pages(shown, "T"))
        self.assertIn("2399", text)
        self.assertIn("beta", text)

    def test_words_stay_searchable_and_the_running_head_keeps_its_dash(self):
        entries = [Entry(word, "term", refs(1, 5), "heading") for word in ("configuration", "file", "workflow")]
        with TemporaryDirectory() as root:
            path = Path(root) / "x.pdf"
            write_pdf(path, Index(sample().books, entries), "T")
            with pymupdf.open(path) as document:
                page = document[0]
                self.assertTrue(page.search_for("configuration"))
                self.assertTrue(page.search_for("workflow"))
                head = page.get_text(clip=pymupdf.Rect(0, 0, page.rect.width, 34)).strip()
        self.assertEqual(head, "configuration – workflow")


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
            self.assertEqual(sorted(path.name for path in Path(root).iterdir() if not path.name.startswith(".")),
                             ["index.txt", "report.txt"])


if __name__ == "__main__":
    unittest.main()
