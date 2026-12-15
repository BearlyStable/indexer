"""The plain files: text, CSV, JSON, the headings a page budget cut, and the build report."""

from collections import Counter
import csv
import json

from .listing import indexed_books, reference_text
from .terms import TIERS


def write_text(stream, index):
    single = len(indexed_books(index)) <= 1
    for entry in index.entries:
        stream.write(f"{entry.heading}: {reference_text(entry, single)}\n")


def write_csv(stream, index):
    titles = {book.number: book.title for book in index.books}
    writer = csv.writer(stream)
    writer.writerow(("term", "kind", "why", "book", "book_title", "page", "pdf_page", "primary"))
    for entry in index.entries:
        for ref in entry.refs:
            writer.writerow((entry.heading, entry.kind, entry.why, ref.book, titles.get(ref.book, ""), ref.label,
                             ref.pdf_page, "yes" if ref.primary else ""))


def write_left_out(stream, index):
    """What a page budget cut, strongest first, with the lowest detail level that would have kept it."""
    writer = csv.writer(stream)
    writer.writerow(("term", "why", "kept_at_detail", "pages"))
    for entry in index.left_out:
        writer.writerow((entry.heading, entry.why, TIERS[entry.tier],
                         "; ".join(f"{ref.book}:{ref.label}" if len(index.books) > 1 else ref.label
                                   for ref in entry.refs)))


def write_json(stream, index, title):
    json.dump({
        "title": title,
        "detail": index.detail,
        "complete": index.complete,
        "rare_words": index.rarity,
        "technical_words": index.technical,
        "missing": index.missing,
        "books": [dict(number=book.number, title=book.title, file=book.path.name, pages=book.pages,
                       indexed_pages=book.indexed, numbering=book.numbering, status=book.status, notes=book.notes)
                  for book in index.books],
        "entries": [dict(term=entry.term, **({"sub": entry.sub} if entry.sub else {}), kind=entry.kind, why=entry.why,
                         refs=[dict(book=ref.book, page=ref.label, pdf_page=ref.pdf_page, primary=ref.primary)
                               for ref in entry.refs])
                    for entry in index.entries],
    }, stream, ensure_ascii=False, indent=1)


def write_report(stream, index, written=(), messages=()):
    """What was read, how pages were numbered, what was left out, and why headings were kept."""
    stream.write(f"{len(index.entries)} headings, {index.references} page references, detail: {index.detail}\n")
    stream.write(f"rare words: admitted using {index.rarity}\n" if index.rarity else
                 "rare words: not admitted, because wordfreq is not installed (pip install \"book-indexer[words]\")\n")
    stream.write(f"technical words: admitted using {index.technical}\n" if index.technical else
                 "technical words: not admitted, because the list is missing "
                 + ("(run book-index --fetch-technical-words)\n" if index.rarity else "and so is wordfreq\n"))
    if index.page_limit:
        stream.write(f"page budget: {index.page_limit} pages asked, {index.pages_used} used")
        stream.write(f"; {len(index.left_out)} headings left out (see left-out.csv)\n" if index.left_out
                     else "; everything the books support fits, nothing left out\n")
    if not index.complete:
        stream.write("INCOMPLETE: some books or pages could not be read; see below\n")
    for name in index.missing:
        stream.write(f"not found: {name}\n")
    stream.write("\n")
    for book in index.books:
        stream.write(f"Book {book.number}: {book.title} ({book.path.name})\n")
        stream.write(f"  status: {book.status}\n")
        for note in book.notes:
            stream.write(f"  note: {note}\n")
        if not book.pages:
            stream.write("\n")
            continue
        stream.write(f"  pages: {book.pages} in the file, {book.indexed} indexed\n")
        stream.write(f"  page numbers: {book.numbering}"
                     + (f" (found or inferred on {book.labelled} pages)\n" if book.labelled else "\n"))
        for reason, count in Counter(reason for _, reason in book.skipped).items():
            pages = [page for page, why in book.skipped if why == reason]
            shown = ", ".join(map(str, pages[:12])) + (", ..." if len(pages) > 12 else "")
            stream.write(f"  left out, {reason}: {count} (PDF pages {shown})\n")
        unnumbered = [page for page, label in book.labels.items() if label.startswith("PDF ")]
        if unnumbered and book.numbering != "PDF page numbers":
            shown = ", ".join(map(str, unnumbered[:12])) + (", ..." if len(unnumbered) > 12 else "")
            stream.write(f"  no printed number, cited as PDF n: {len(unnumbered)} (PDF pages {shown})\n")
        stream.write("\n")
    stream.write("Why headings were kept:\n")
    for reason, count in Counter(entry.why for entry in index.entries).most_common():
        stream.write(f"  {count:6}  {reason}\n")
    for message in messages:
        stream.write(f"\n{message}\n")
    if written:
        stream.write("\nFiles:\n" + "".join(f"  {path}\n" for path in written))
