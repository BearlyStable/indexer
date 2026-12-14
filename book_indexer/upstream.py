"""pdf2index: the original tool's five strategies and output, reimplemented for comparison.

Based on Philipp Herkert's MIT-licensed pdf2index at revision 5452900; see
UPSTREAM-LICENSE.txt. It reproduces the original output, noise included. The
index most people want comes from the book-index command.
"""

import argparse
from collections import defaultdict
from contextlib import closing
import os
from pathlib import Path
import re
import sys

import pymupdf

from .cleaning import clean_for_index
from .extract import unlock_password
from .files import atomic_write, collect_pdfs

DEFAULT_MODEL = "sentence-transformers/paraphrase-mpnet-base-v2"
EXTRA = 'Install the extra first: python -m pip install "book-indexer[pdf2index]"'


def page_keywords(text, model):
    """The five upstream strategies, including its case and hyphen conventions."""
    text = text.replace("-", "_")
    terms = set(re.findall(r"[A-Z]{2,}", text))
    for abbreviation, expansion in re.findall(r"([A-Z]+)\s*\((.*?)\)", text, re.DOTALL):
        expansion = " ".join(expansion.split())
        terms.update((f"{abbreviation} ({expansion})", f"{expansion} ({abbreviation})"))
    lines = text.split("\r\n")
    if len(lines) > 1:
        terms.add(" ".join(lines[1].split(" ")[:4]))
    if model is not None:
        for size, limit in ((1, 15), (2, 5)):
            keywords = model.extract_keywords(text, stop_words="english", top_n=limit,
                                              keyphrase_ngram_range=(size, size))
            terms.update(term for term, _ in keywords)
    return terms


def load_keybert(model):
    try:
        from keybert import KeyBERT
    except ImportError as error:
        raise ValueError(f"The keyword model is not installed. {EXTRA}, or pass --no-keybert "
                         "for the text strategies alone.") from error
    return KeyBERT(model=model)


def book_pages(path, passwords, *, clean, prompt):
    """Yield (locator, text) as the original does: PDF page 3 is locator 1, text read by pdfium."""
    try:
        import pypdfium2
    except ImportError as error:
        raise ValueError(f"pdf2index reads text with pypdfium2, as the original does. {EXTRA}") from error
    with pymupdf.open(path) as source:
        if not source.is_pdf:
            raise ValueError(f"Expected a nonempty PDF: {path}")
        # Unlock before counting pages: with encrypted object streams, counting first fails inside MuPDF.
        password = unlock_password(source, passwords, path.name, prompt=prompt)
        if password is None:
            raise ValueError(f"Could not unlock {path.name}. Supply the password through --password-stdin.")
        if not source.page_count:
            raise ValueError(f"Expected a nonempty PDF: {path}")
        pdf_input = path
        if clean:
            report = clean_for_index(source)
            if report.get("annotations") or report.get("overlays"):
                pdf_input = source.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE)
                password = ""
        with pypdfium2.PdfDocument(pdf_input, password=password) as pdf:
            for physical_index in range(2, len(pdf)):
                with closing(pdf[physical_index]) as page, closing(page.get_textpage()) as textpage:
                    yield physical_index - 1, textpage.get_text_bounded()


def write_index(stream, index):
    for heading in sorted(index, key=lambda value: (value.lower(), value)):
        groups = [f"{book}({', '.join(map(str, sorted(pages)))})" for book, pages in index[heading].items()]
        stream.write(f"{heading}: {' | '.join(groups)}{os.linesep}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pdf2index", description=(
        "Reproduce the original pdf2index: its five strategies and its output format. Physical page 3 is "
        "locator 1 in each book. For a cleaner index with printed page numbers, use book-index."))
    parser.add_argument("pdf", nargs="+", help="ordered PDF paths, folders or quoted globs")
    parser.add_argument("--out", type=Path, default=Path("index.txt"), help="index text file (default: index.txt)")
    parser.add_argument("--clean", action="store_true", help="leave personal license overlays out of the index")
    parser.add_argument("--password-stdin", action="store_true", help="read one batch password from a pipe")
    parser.add_argument("--non-interactive", action="store_true", help="fail on a locked input without prompting")
    keywords = parser.add_mutually_exclusive_group()
    keywords.add_argument("--embedding-model", help="KeyBERT model ID or local model directory")
    keywords.add_argument("--no-keybert", action="store_true", help="use the text strategies without embeddings")
    args = parser.parse_args(argv)
    if args.password_stdin and sys.stdin.isatty():
        parser.error("--password-stdin requires a pipe")
    passwords = []
    try:
        books, missing = collect_pdfs(args.pdf)
        if missing:
            raise ValueError(f"missing: {missing[0]}")
        if args.out.resolve() in books or args.out.suffix.casefold() == ".pdf":
            raise ValueError("--out must be a separate index file")
        if args.password_stdin:
            passwords.append(sys.stdin.readline().rstrip("\r\n"))
        prompt = not (args.non_interactive or args.password_stdin) and sys.stdin.isatty()
        index = defaultdict(lambda: defaultdict(set))
        model = None if args.no_keybert else load_keybert(args.embedding_model or DEFAULT_MODEL)
        for book, path in enumerate(books, 1):
            print(f"Book {book}: {path.name}", file=sys.stderr, flush=True)
            for locator, text in book_pages(path, passwords, clean=args.clean, prompt=prompt):
                for heading in page_keywords(text, model):
                    index[heading][book].add(locator)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(args.out, lambda stream: write_index(stream, index))
        print(f"{len(index)} headings written to {args.out}")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"pdf2index: {error}\n")
    finally:
        passwords.clear()


if __name__ == "__main__":
    raise SystemExit(main())
