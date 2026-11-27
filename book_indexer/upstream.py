"""pdf2index build, based on Philipp Herkert's MIT-licensed implementation at 5452900.

See UPSTREAM-LICENSE.txt for the upstream license.
"""

import argparse
from collections import defaultdict
from contextlib import closing
import math
import os
from pathlib import Path
import re
import sys

import pymupdf
import pypdfium2

from .cleaning import clean_for_index
from .cli import atomic_write, inputs, unlock_password
from .page_ai import PageEditor, provider_for
from .semantic import DEFAULT_MODEL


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
        raise ValueError('Install the baseline with python -m pip install . '
                         'or select --no-keybert for the three text strategies.') from error
    return KeyBERT(model=model)


def book_pages(path, passwords, *, clean, prompt):
    with pymupdf.open(path) as source:
        if not source.is_pdf or not source.page_count:
            raise ValueError(f"Expected a nonempty PDF: {path}")
        password = unlock_password(source, passwords, path.name, prompt=prompt)
        if password is None:
            raise ValueError(f"Could not unlock {path.name}. Supply the password through --password-stdin.")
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
        "Build an alphabetical index in pdf2index format. Physical page 3 is locator 1 in each book."))
    parser.add_argument("pdf", nargs="+", help="ordered PDF paths, folders or quoted globs")
    parser.add_argument("--out", type=Path, default=Path("index.txt"), help="index text file (default: index.txt)")
    parser.add_argument("--clean", action="store_true", help="apply the integrated PDF cleaner in memory")
    parser.add_argument("--password-stdin", action="store_true", help="read one batch password from a pipe")
    parser.add_argument("--non-interactive", action="store_true", help="fail on a locked input without prompting")
    keywords = parser.add_mutually_exclusive_group()
    keywords.add_argument("--embedding-model", help="KeyBERT model ID or local model directory")
    keywords.add_argument("--no-keybert", action="store_true", help="use the upstream text strategies without embeddings")
    ai = parser.add_mutually_exclusive_group()
    ai.add_argument("--ollama-model", help="add headings using this installed local Ollama model")
    ai.add_argument("--openrouter-model", help="send page excerpts to this OpenRouter model")
    ai.add_argument("--claude", action="store_true", help="send excerpts through the signed-in Claude Code CLI")
    ai.add_argument("--chatgpt-model", help="send excerpts using a ChatGPT plan authorized during setup")
    parser.add_argument("--chatgpt-account", help="saved ChatGPT registration (default: default)")
    parser.add_argument("--start-ollama", action="store_true", help="launch an isolated local Ollama server")
    parser.add_argument("--openrouter-zdr", action="store_true", help="require zero-data-retention routing")
    parser.add_argument("--ai-timeout", type=float, default=120, help="seconds per model request (default: 120)")
    args = parser.parse_args(argv)
    if not math.isfinite(args.ai_timeout) or args.ai_timeout <= 0:
        parser.error("--ai-timeout must be finite and positive")
    if args.start_ollama and not args.ollama_model:
        parser.error("--start-ollama requires --ollama-model")
    if args.openrouter_zdr and not args.openrouter_model:
        parser.error("--openrouter-zdr requires --openrouter-model")
    if args.chatgpt_account and not args.chatgpt_model:
        parser.error("--chatgpt-account requires --chatgpt-model")
    if args.password_stdin and sys.stdin.isatty():
        parser.error("--password-stdin requires a pipe")
    issues = []
    passwords = []
    try:
        books = [path for path, _, _ in inputs(args.pdf, None, issues)]
        for item in issues:
            if item["status"] != "duplicate path":
                raise ValueError(f"{item['status']}: {item['input']}")
        if args.out.resolve() in books or args.out.suffix.casefold() == ".pdf":
            raise ValueError("--out must be a separate index file")
        if args.password_stdin:
            passwords.append(sys.stdin.readline().rstrip("\r\n"))
        prompt = not (args.non_interactive or args.password_stdin) and sys.stdin.isatty()
        index = defaultdict(lambda: defaultdict(set))
        with provider_for(args) as provider:
            editor = PageEditor(provider) if provider else None
            model = None if args.no_keybert else load_keybert(args.embedding_model or DEFAULT_MODEL)
            for book, path in enumerate(books, 1):
                print(f"Book {book}: {path.name}", file=sys.stderr, flush=True)
                for locator, text in book_pages(path, passwords, clean=args.clean, prompt=prompt):
                    headings = page_keywords(text, model)
                    if editor:
                        headings.update(editor.headings(text, headings))
                    for heading in headings:
                        index[heading][book].add(locator)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(args.out, lambda stream: write_index(stream, index))
        print(f"{len(index)} headings written to {args.out}")
        if editor:
            print(editor.summary(), file=sys.stderr)
            return int(bool(editor.failure))
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"pdf2index: {error}\n")
    finally:
        passwords.clear()


if __name__ == "__main__":
    raise SystemExit(main())
