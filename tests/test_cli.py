from contextlib import redirect_stderr, redirect_stdout
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf

from book_indexer.cli import first_pages, main
from book_indexer.files import collect_pdfs
from tests.support import FILLER, course_book, make_book


def run(*arguments, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", io.StringIO(stdin)):
        try:
            code = main([str(argument) for argument in arguments])
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.books = self.root / "books"
        self.books.mkdir()
        pages, numbers = course_book()
        make_book(self.books / "Book 2.pdf", pages, numbers=[None, None, *range(41, 51)])
        make_book(self.books / "Book 10.pdf", pages, numbers=numbers, password="fixture")
        make_book(self.books / "Book 1.pdf", pages, numbers=numbers)
        environment = patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / "cache"),
                                              "LOCALAPPDATA": str(self.root / "cache")})
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(self.folder.cleanup)

    def test_folder_becomes_a_printable_index_and_sources_stay_untouched(self):
        before = {path.name: sha256(path.read_bytes()).hexdigest() for path in self.books.iterdir()}
        out = self.root / "out"
        code, stdout, stderr = run(self.books, "-o", out, "--title", "Sample", "--password-stdin", stdin="fixture\n")
        self.assertEqual(code, 0, stderr)
        self.assertEqual({path.name: sha256(path.read_bytes()).hexdigest() for path in self.books.iterdir()}, before)
        self.assertEqual(sorted(path.name for path in out.iterdir()),
                         ["index.csv", "index.docx", "index.html", "index.json", "index.pdf", "index.txt",
                          "report.txt"])
        lines = (out / "index.txt").read_text(encoding="utf-8").splitlines()
        # Books are numbered in natural file-name order: Book 1, Book 2, Book 10.
        self.assertIn("Mimikatz: 1(7) | 2(47) | 3(7)", lines)
        self.assertIn("golden ticket: 1(1, 2) | 2(41, 42) | 3(1, 2)", lines)
        terms = [line.split(":")[0] for line in lines]
        self.assertLess(terms.index("Kerberos"), terms.index("Kerberos Authentication"))
        self.assertLess(terms.index("Kerberos Authentication"), terms.index("lateral movement"))
        self.assertLess(terms.index("lateral movement"), terms.index("Mimikatz"))
        self.assertIn("3 books", stdout)
        self.assertIn("password-protected books is kept in the cache", stdout)
        self.assertTrue((self.root / "cache" / "book-indexer" / "cache.sqlite3").is_file())
        again, second, _ = run(self.books, "-o", out, "--password-stdin", "-q", stdin="fixture\n")
        self.assertEqual((again, second.splitlines()[0]), (0, stdout.splitlines()[0]))

    def test_locked_book_is_reported_and_the_rest_is_indexed(self):
        out = self.root / "out"
        code, _, stderr = run(self.books, "-o", out, "--no-prompt", "--formats", "txt,json")
        self.assertEqual(code, 1)
        self.assertIn("Book 10.pdf", stderr)
        self.assertIn("locked", stderr)
        self.assertEqual(sorted(path.name for path in out.iterdir()), ["index.json", "index.txt", "report.txt"])
        data = json.loads((out / "index.json").read_text(encoding="utf-8"))
        self.assertEqual([book["status"] for book in data["books"]], ["indexed", "indexed", "locked"])
        self.assertIn("Mimikatz: 1(7) | 2(47)", (out / "index.txt").read_text(encoding="utf-8").splitlines())

    def test_a_source_named_like_an_output_is_refused_and_kept(self):
        source = self.root / "index.pdf"
        pages, numbers = course_book()
        make_book(source, pages, numbers=numbers)
        before = sha256(source.read_bytes()).hexdigest()
        for arguments in ([source, "-o", self.root], [self.root / "*.pdf", "-o", self.root],
                          [self.root, "-o", self.root], [source, "-o", self.root / "." / ".." / self.root.name]):
            with self.subTest(arguments=arguments):
                code, _, stderr = run(*arguments, "--no-cache")
                self.assertEqual(code, 2)
                self.assertIn("would replace the input", stderr)
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), before)
        # Only the files the index would replace matter: another output name is fine.
        code, _, stderr = run(source, "-o", self.root, "--no-cache", "--formats", "txt")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(sha256(source.read_bytes()).hexdigest(), before)

    def test_missing_input_and_failed_ocr_make_an_incomplete_index(self):
        from book_indexer import build
        out = self.root / "out"
        real = build.read_book

        def failing_ocr(*arguments, **options):
            book = real(*arguments, **options)
            book.pages[5].ocr_errors.append("OCR raster exceeds 32 megapixels")
            return book

        with patch.object(build, "read_book", side_effect=failing_ocr):
            code, stdout, stderr = run(self.books / "Book 1.pdf", self.root / "absent.pdf", "-o", out, "--no-cache",
                                       "--formats", "json")
        self.assertEqual(code, 1, stderr)
        self.assertIn("incomplete", stderr)
        report = (out / "report.txt").read_text(encoding="utf-8")
        self.assertIn("not found: " + str(self.root / "absent.pdf"), report)
        self.assertIn("OCR failed on 1 page (PDF pages 6)", report)
        data = json.loads((out / "index.json").read_text(encoding="utf-8"))
        self.assertEqual((data["complete"], data["books"][0]["status"]), (False, "partial"))
        with patch.object(build, "read_book", side_effect=failing_ocr):
            self.assertEqual(run(self.books / "Book 1.pdf", "-o", out, "--no-cache", "--formats", "json")[0], 1)
        self.assertEqual(run(self.books / "Book 1.pdf", "-o", out, "--no-cache", "--formats", "json")[0], 0)

    def test_single_book_options(self):
        out = self.root / "out"
        words = self.root / "words.txt"
        words.write_text("# my list\npass the hash\n\n", encoding="utf-8")
        code, _, stderr = run(self.books / "Book 1.pdf", "-o", out, "--terms", words, "--pdf-pages", "--no-cache",
                              "--formats", "txt", "--detail", "compact", "--name", "Authentication")
        self.assertEqual(code, 0, stderr)
        lines = (out / "index.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("pass the hash: 12", lines)
        self.assertIn("golden ticket: 3, 4", lines)
        self.assertIn("Authentication", (out / "report.txt").read_text(encoding="utf-8"))
        self.assertFalse((self.root / "cache").exists())

    def test_mistakes_are_explained(self):
        self.assertEqual(run(self.root / "nothing-here")[0], 1)
        self.assertIn("No PDF found", run(self.root / "nothing-here")[2])
        self.assertEqual(run()[0], 2)
        self.assertEqual(run(self.books, "--formats", "odt")[0], 2)
        self.assertEqual(run(self.books, "--first-page", "x=1")[0], 1)
        self.assertEqual(run(self.books, "-o", self.books / "Book 1.pdf")[0], 2)
        self.assertEqual(run(self.books / "Book 1.pdf", "--ai", "nonsense")[0], 1)
        self.assertEqual(first_pages(["5", "2=7"]), {0: 5, 2: 7})

    def test_check_and_file_order(self):
        code, stdout, _ = run("--check")
        self.assertEqual(code, 0)
        self.assertIn("PyMuPDF", stdout)
        books, missing = collect_pdfs([str(self.books), str(self.books / "Book 1.pdf"), "absent*.pdf"])
        self.assertEqual([path.name for path in books], ["Book 1.pdf", "Book 2.pdf", "Book 10.pdf"])
        self.assertEqual(missing, ["absent*.pdf"])


if __name__ == "__main__":
    unittest.main()


class PageBudgetTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)
        first = "Alder Birch Cedar Dune Elm Fir Gorse Holly Iris Juniper Kelp Larch".split()
        second = "Beacon Canal Dome Engine Forge Garden Harbor Island".split()
        pages = [[("h2", f"{a} {b}"), ("p", f"Notes on the {a} {b}.")] for a in first for b in second]
        self.book = self.root / "long.pdf"
        make_book(self.book, pages, numbers=range(1, len(pages) + 1))
        environment = patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / "cache"),
                                              "LOCALAPPDATA": str(self.root / "cache")})
        environment.start()
        self.addCleanup(environment.stop)

    def terms(self, folder, name="index.csv"):
        with open(folder / name, encoding="utf-8", newline="") as stream:
            return {row["term"] for row in csv.DictReader(stream)}

    def test_the_printed_index_fits_and_what_was_cut_is_listed(self):
        everything, out = self.root / "all", self.root / "out"
        layout = ("--columns", "1", "--font-size", "14", "--no-cache")
        self.assertEqual(run(self.book, "-o", everything, "--detail", "full", "--formats", "pdf,csv", *layout)[0], 0)
        with pymupdf.open(everything / "index.pdf") as document:
            needed = len(document)
        self.assertGreater(needed, 2)
        code, stdout, stderr = run(self.book, "-o", out, "--pages", needed - 1, "--formats", "pdf,csv", *layout)
        self.assertEqual(code, 0, stderr)
        with pymupdf.open(out / "index.pdf") as document:
            used = len(document)
        self.assertLessEqual(used, needed - 1)
        kept, cut = self.terms(out), self.terms(out, "left-out.csv")
        self.assertTrue(cut)
        self.assertFalse(kept & cut)
        self.assertLessEqual(self.terms(everything), kept | cut)
        self.assertIn(f"Fitted to {used} of {needed - 1} pages", stdout)
        self.assertIn(f"page budget: {needed - 1} pages asked, {used} used", (out / "report.txt").read_text())

    def test_a_budget_the_books_do_not_fill_cuts_nothing(self):
        out = self.root / "out"
        code, stdout, stderr = run(self.book, "-o", out, "--pages", 200, "--formats", "csv", "--no-cache")
        self.assertEqual(code, 0, stderr)
        self.assertFalse((out / "left-out.csv").exists())
        self.assertIn("0 left out", stdout)

    def test_pages_and_detail_are_two_ways_to_say_the_same_thing(self):
        self.assertEqual(run(self.book, "--pages", 5, "--detail", "full")[0], 2)
        self.assertEqual(run(self.book, "--pages", 0)[0], 2)
        self.assertEqual(run(self.book, "--pages", -3)[0], 2)


    def test_letter_pages_start_every_letter_on_a_page_and_count_toward_the_limit(self):
        def pages_of(out):
            with pymupdf.open(out / "index.pdf") as document:
                return len(document), [page for _, _, page in document.get_toc()]

        layout = ("--formats", "pdf,csv", "--no-cache")
        plain, split, tight = self.root / "plain", self.root / "split", self.root / "tight"
        self.assertEqual(run(self.book, "-o", plain, "--detail", "full", *layout)[0], 0)
        self.assertEqual(run(self.book, "-o", split, "--detail", "full", "--letter-pages", *layout)[0], 0)
        letters = 12  # Alder to Larch.
        self.assertLess(pages_of(plain)[0], letters)
        self.assertEqual(pages_of(split), (letters, list(range(1, letters + 1))))
        code, stdout, stderr = run(self.book, "-o", tight, "--pages", 6, "--letter-pages", *layout)
        self.assertEqual(code, 0, stderr)
        used, bookmarks = pages_of(tight)
        self.assertLessEqual(used, 6)
        self.assertEqual(bookmarks, list(range(1, used + 1)))
        self.assertTrue((tight / "left-out.csv").exists())
        self.assertIn(f"Fitted to {used} of 6 pages", stdout)

class ReferenceOptionTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)
        words = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november".split()
        pages = [[("h2", f"Topic {word}"), ("p", f"On host {word} the intruder used lateral movement, and more "
                                                  f"lateral movement. {FILLER}")] for word in words]
        self.book = self.root / "book.pdf"
        make_book(self.book, pages, numbers=range(1, 15))
        environment = patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / "cache"),
                                              "LOCALAPPDATA": str(self.root / "cache")})
        environment.start()
        self.addCleanup(environment.stop)

    def line(self, *options):
        out = self.root / "out"
        code, _, stderr = run(self.book, "-o", out, "--formats", "txt", "--no-cache", *options)
        self.assertEqual(code, 0, stderr)
        return next(line for line in (out / "index.txt").read_text(encoding="utf-8").splitlines()
                    if line.startswith("lateral movement:"))

    def test_refs_sets_how_many_pages_a_heading_cites(self):
        self.assertEqual(self.line(), "lateral movement: 1-10")
        self.assertEqual(self.line("--refs", "4"), "lateral movement: 1-4")
        self.assertEqual(self.line("--refs", "30"), "lateral movement: 1-14")
        self.assertEqual(self.line("--pages", "5", "--refs", "2"), "lateral movement: 1, 2")

    def test_refs_must_be_a_positive_number(self):
        self.assertEqual(run(self.book, "--refs", "0")[0], 2)
        self.assertEqual(run(self.book, "--refs", "-2")[0], 2)
