"""book-index: build a printable back-of-book index from PDF books."""

import argparse
from importlib.metadata import PackageNotFoundError, version
import math
import os
from pathlib import Path
import shutil
import sqlite3
import sys

import pymupdf

from . import lexicon, rarity
from .budget import fit_pages
from .build import BuildOptions, build_index
from .cache import ExtractionCache, default_cache_path
from .files import collect_pdfs, collisions
from .ocr import OCRSettings, available_languages, find_tesseract
from .pdf import count_pages
from .render import FORMATS, output_names, previous_names, write_all
from .terms import LEVELS

EXAMPLES = """examples:
  book-index books/                       index every PDF in a folder, in file-name order
  book-index 1.pdf 2.pdf -o out           choose the books, their order and the output folder
  book-index books/ --detail compact      fewer headings: only what the books mark as a subject
  book-index books/ --pages 30            fit the printed index into 30 pages, strongest headings first
  book-index books/ --terms mine.txt      also index every word and phrase listed in mine.txt
  book-index books/ --first-page 3        printed page 1 is the third page of each PDF
  book-index books/ --ai ollama:qwen3:8b  let a local model propose more headings
"""


def package_version():
    try:
        return version("book-indexer")
    except PackageNotFoundError:
        return "development"


def word_list(path):
    """One heading per line. Blank lines and lines starting with # are skipped."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def first_pages(values):
    """Parse --first-page values: '5' for every book, '2=7' for book 2."""
    result = {}
    for value in values:
        book, _, page = value.rpartition("=")
        if not page.isdecimal() or int(page) < 1 or (book and (not book.isdecimal() or int(book) < 1)):
            raise ValueError(f"--first-page expects N or BOOK=N, not {value!r}")
        result[int(book) if book else 0] = int(page)
    return result


def check(stream):
    """Say what this installation can do."""
    stream.write(f"book-index {package_version()}, Python {sys.version.split()[0]}, PyMuPDF {pymupdf.__version__}\n")
    tesseract = find_tesseract()
    if tesseract:
        try:
            languages = ", ".join(available_languages(tesseract)) or "none"
        except RuntimeError as error:
            languages = str(error)
        stream.write(f"OCR: Tesseract at {tesseract}; languages: {languages}\n")
    else:
        stream.write("OCR: Tesseract is not installed, so --ocr is unavailable. Books with selectable text "
                     "do not need it.\n")
    cache = default_cache_path()
    size = f"{cache.stat().st_size / 1e6:.1f} MB" if cache.is_file() else "empty"
    stream.write(f"Cache: {cache} ({size})\n")
    stream.write(f"Rare words: {rarity.source() or 'wordfreq is not installed (pip install \"book-indexer[words]\")'}\n")
    stream.write(f"Technical words: {lexicon.source() or 'no list yet (book-index --fetch-technical-words)'}\n")
    stream.write("Model suggestions (--ai), all optional:\n")
    stream.write(f"  ollama:MODEL      {'ollama found' if shutil.which('ollama') else 'ollama is not installed'}\n")
    stream.write(f"  claude            {'claude found' if shutil.which('claude') else 'claude is not installed'}\n")
    stream.write(f"  openrouter:MODEL  OPENROUTER_API_KEY is {'set' if os.environ.get('OPENROUTER_API_KEY') else 'not set'}\n")
    return 0


def fetch_technical_words(stream, progress):
    """Download the technical word list, then say where it went and under what licence."""
    stream.write("Fetching Wiktionary's computing words. Only category names are requested, nothing from your books; "
                 "this takes a few minutes.\n")
    try:
        path, count = lexicon.fetch(say=lambda message: print(message, file=progress, flush=True))
    except OSError as error:
        stream.write(f"Could not fetch the list: {error}\n")
        return 1
    stream.write(f"{count:,} words written to {path}\nWiktionary text is available under CC BY-SA 4.0.\n")
    if not rarity.source():
        stream.write("The list is used together with wordfreq, which is not installed: "
                     "pip install \"book-indexer[words]\"\n")
    return 0


def parser():
    result = argparse.ArgumentParser(
        prog="book-index", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EXAMPLES,
        description="Build an alphabetical back-of-book index from PDF books: every term with the books and "
                    "printed page numbers where it appears, ready to print.")
    result.add_argument("books", nargs="*", metavar="PDF", help="PDF files, folders of PDFs, or quoted globs, "
                        "in book order")
    result.add_argument("-o", "--output", type=Path, default=Path("index-output"), metavar="DIR",
                        help="folder for the index files (default: index-output)")
    result.add_argument("--title", default="Index", help="title printed on the index")
    result.add_argument("--version", action="version", version=f"book-index {package_version()}")
    result.add_argument("--check", action="store_true", help="show what this installation can do, then exit")
    result.add_argument("--fetch-technical-words", action="store_true",
                        help="download Wiktionary's computing words into your cache folder, then exit. A common "
                             "word on that list that a book uses far more than English does becomes a heading")
    result.add_argument("-q", "--quiet", action="store_true", help="print only the result and problems")

    content = result.add_argument_group("what goes into the index")
    content.add_argument("--detail", choices=tuple(LEVELS),
                         help="compact: only what the books mark as a subject. standard: also recurring names, "
                              "phrases and commands. full: everything plausible (default: standard)")
    content.add_argument("--pages", type=int, metavar="N",
                         help="fit the printed index into N pages: keep the strongest headings that fit and list "
                              "the rest in left-out.csv. Replaces --detail; pages are counted in the PDF layout")
    content.add_argument("--refs", type=int, metavar="N",
                         help="most pages one heading cites (default: 6 compact, 10 standard, 16 full; pages the "
                              "book sets the term apart on can raise it to twice that). A lower number fits more "
                              "headings in a printed page, a higher one makes each heading easier to land on")
    content.add_argument("--subs", type=int, metavar="N",
                         help="most sub-entries for a heading found on many more pages than it cites, such as "
                              "'Kerberos – pass-the-ticket' (default: 3 compact, 6 standard, 10 full; 0 for none)")
    content.add_argument("--terms", type=Path, metavar="FILE", action="append", default=[],
                         help="text file of headings to index wherever the books mention them, one per line")
    content.add_argument("--ignore", type=Path, metavar="FILE", action="append", default=[],
                         help="text file of headings never to print, one per line")
    content.add_argument("--ai", metavar="MODEL", help="ask a language model for more headings per page: "
                         "ollama:MODEL (stays on this machine), claude, openrouter:VENDOR/MODEL or chatgpt:MODEL "
                         "(these send page text to that service)")
    content.add_argument("--ai-timeout", type=float, default=120, metavar="SECONDS",
                         help="time allowed per model request (default: 120)")

    pages = result.add_argument_group("page numbers")
    pages.add_argument("--first-page", action="append", default=[], metavar="[BOOK=]N",
                       help="PDF page that carries printed page number 1, when detection gets it wrong. "
                            "Repeat as 2=7 to set it for book 2 only")
    pages.add_argument("--pdf-pages", action="store_true", help="cite PDF page numbers instead of printed ones")

    reading = result.add_argument_group("reading the PDFs")
    reading.add_argument("--name", action="append", default=[], metavar="TEXT",
                         help="name of a book in the key, instead of its file name. Repeat in book order")
    reading.add_argument("--ocr", action="store_true", help="read scanned pages and pictures of text with Tesseract")
    reading.add_argument("--ocr-language", default="eng", metavar="CODES",
                         help="Tesseract languages, such as eng or eng+spa (default: eng)")
    reading.add_argument("--password-stdin", action="store_true", help="read the PDF password from standard input")
    reading.add_argument("--no-prompt", action="store_true", help="skip locked PDFs instead of asking for a password")
    reading.add_argument("--no-clean", action="store_true",
                         help="index personal license overlays too. By default they are left out of the index; "
                              "the PDF files are never changed")
    reading.add_argument("--no-cache", action="store_true", help="read every page again")
    reading.add_argument("--clear-cache", action="store_true", help="delete cached page text and model answers")

    layout = result.add_argument_group("output")
    layout.add_argument("--formats", default=",".join(FORMATS), metavar="LIST",
                        help=f"comma-separated files to write (default: {','.join(FORMATS)})")
    layout.add_argument("--paper", choices=("a4", "letter"), default="a4", help="paper size (default: a4)")
    layout.add_argument("--columns", type=int, choices=(1, 2, 3), default=2, help="columns per page (default: 2)")
    layout.add_argument("--letter-pages", action="store_true",
                        help="start each letter on a new page (PDF and Word; HTML when printed). With --pages the "
                             "breaks count toward the limit")
    layout.add_argument("--font-size", type=float, default=9.0, metavar="PT", help="type size (default: 9)")
    return result


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if args.check:
        return check(sys.stdout)
    if args.fetch_technical_words:
        return fetch_technical_words(sys.stdout, sys.stderr)

    def say(message):
        if not args.quiet:
            print(message, file=sys.stderr, flush=True)

    cache = None
    try:
        if args.clear_cache and default_cache_path().is_file():
            store = ExtractionCache(default_cache_path())
            try:
                store.clear()
            finally:
                store.close()
            say("Cache cleared.")
        if not args.books:
            if args.clear_cache:
                return 0
            cli.error("name at least one PDF or folder")
        formats = [name.strip().casefold() for name in args.formats.split(",") if name.strip()]
        if not formats or set(formats) - set(FORMATS):
            cli.error(f"--formats takes any of: {', '.join(FORMATS)}")
        if args.pages is not None and args.pages < 1:
            cli.error("--pages must be at least 1")
        if args.refs is not None and args.refs < 1:
            cli.error("--refs must be at least 1")
        if args.subs is not None and args.subs < 0:
            cli.error("--subs cannot be negative")
        if args.pages and args.detail:
            cli.error("--pages decides the detail itself; drop --detail")
        if not 6 <= args.font_size <= 14:
            cli.error("--font-size must be between 6 and 14")
        if not math.isfinite(args.ai_timeout) or args.ai_timeout <= 0:
            cli.error("--ai-timeout must be a positive number")
        if args.password_stdin and sys.stdin.isatty():
            cli.error("--password-stdin needs the password piped in")

        books, missing = collect_pdfs(args.books)
        for name in missing:
            print(f"No PDF found for {name}", file=sys.stderr)
        if not books:
            return 1
        if len(args.name) > len(books):
            cli.error(f"{len(args.name)} --name values for {len(books)} books")
        output = args.output.resolve()
        if output in books or output.suffix.casefold() == ".pdf":
            cli.error("--output is a folder, not a PDF")
        # Checked again just before writing; this check only saves reading the books for nothing.
        clashes = collisions([output / name for name in [*output_names(formats), *previous_names(output)]], books)
        if clashes:
            cli.error(f"writing the index would replace the input {clashes[0]}; choose another --output")

        options = BuildOptions(detail=args.detail or "standard", budget=args.pages or 0, refs=args.refs or 0,
                               subs=args.subs,
                               clean=not args.no_clean, progress=say)
        options.titles = dict(zip(books, args.name))
        options.first_page = {0: 1} if args.pdf_pages else first_pages(args.first_page)
        for path in args.terms:
            options.terms.extend(word_list(path))
        for path in args.ignore:
            options.ignore.extend(word_list(path))
        if args.password_stdin:
            options.passwords.append(sys.stdin.readline().rstrip("\r\n"))
        options.prompt = not (args.no_prompt or args.password_stdin) and sys.stdin.isatty()
        if args.ocr:
            tesseract = find_tesseract()
            if not tesseract:
                raise ValueError("--ocr needs Tesseract. On Debian, Ubuntu or Kali: sudo apt install tesseract-ocr")
            absent = set(args.ocr_language.split("+")) - set(available_languages(tesseract))
            if absent:
                raise ValueError(f"Tesseract has no language data for: {', '.join(sorted(absent))}")
            options.ocr = OCRSettings(executable=tesseract, language=args.ocr_language)
        if not args.no_cache:
            try:
                cache = options.cache = ExtractionCache(default_cache_path())
            except (OSError, sqlite3.Error) as error:
                say(f"Working without the cache: {error}")

        messages = []
        suggester = None
        if args.ai:
            from .suggest import Suggester, provider_from
            provider = provider_from(args.ai, args.ai_timeout)
            if not provider.local:
                say(f"Note: the text of every indexed page will be sent to {provider.name}.")
            suggester = options.suggest = Suggester(provider, cache)

        index = build_index(books, options)
        index.missing = missing
        if suggester:
            messages.append(suggester.summary())
        if cache is not None and any(book.locked for book in index.books):
            messages.append(f"The text of the password-protected books is kept in the cache, {default_cache_path()}, "
                            f"so later builds are faster. Run book-index --clear-cache to delete it, or build with "
                            f"--no-cache to keep none.")
        indexed = [book for book in index.books if book.indexed]
        for book in index.books:
            if not book.indexed:
                print(f"Book {book.number} ({book.path.name}) was not indexed: "
                      f"{'; '.join(book.notes) or book.status}", file=sys.stderr)
        if not index.entries:
            print("Nothing to index. If the books are scans, try --ocr.", file=sys.stderr)
            return 1
        if args.pages:
            say(f"Fitting {len(index.entries)} headings into {args.pages} pages")
            index = fit_pages(index, args.pages, lambda trial: count_pages(
                trial, args.title, paper=args.paper, columns=args.columns, font_size=args.font_size,
                letter_pages=args.letter_pages))
            if index.pages_used > args.pages:
                messages.append(f"The headings you listed alone take {index.pages_used} pages, over the {args.pages} "
                                f"asked for; they are all that was kept.")
        say("Writing the index")
        written = write_all(output, index, args.title, formats=formats, paper=args.paper, columns=args.columns,
                            font_size=args.font_size, letter_pages=args.letter_pages, messages=messages,
                            protect=books)

        if index.page_limit:
            print(f"Fitted to {index.pages_used} of {index.page_limit} pages: {len(index.entries)} headings kept, "
                  f"{len(index.left_out)} left out.")
        print(f"{len(index.entries)} headings and {index.references} page references from "
              f"{sum(book.indexed for book in indexed)} pages of {len(indexed)} "
              f"book{'s' if len(indexed) != 1 else ''}.")
        for book in indexed:
            notes = f"  [{'; '.join(book.notes)}]" if book.notes else ""
            print(f"  {book.number}  {book.title}: {book.indexed} of {book.pages} pages, {book.numbering}{notes}")
        for message in messages:
            print(message)
        try:
            shown = output.relative_to(Path.cwd())
        except ValueError:
            shown = output
        print(f"Wrote {', '.join(path.name for path in written)} to {shown}{os.sep}")
        if not index.complete:
            print("The index is incomplete; report.txt lists what could not be read.", file=sys.stderr)
        return 0 if index.complete else 1
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        print(f"book-index: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    finally:
        if cache is not None:
            cache.close()


if __name__ == "__main__":
    raise SystemExit(main())
