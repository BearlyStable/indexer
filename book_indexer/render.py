"""Write the index: a print-ready PDF, an editable Word file, plain text, HTML, CSV and JSON."""

from collections import Counter
from contextlib import suppress
import csv
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import mkdtemp
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf

from .files import atomic_write, collisions, directory_lock
from .ordering import section
from .terms import TIERS

FORMATS = ("pdf", "docx", "txt", "html", "csv", "json")
PAPER = {"a4": (11906, 16838), "letter": (12240, 15840)}  # Word measures in twentieths of a point.
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ET.register_namespace("w", W)


# -- references ---------------------------------------------------------------------------------

def page_runs(refs, emphasis=True):
    """Collapse three or more consecutive numbered pages into a range: [(text, primary), ...]."""
    runs, group = [], []

    def flush():
        # A range is bold only when every page in it is: 3, 4-6 keeps page 3 apart from bold 4-6. Without
        # emphasis, as in plain text, the pages run together.
        start = 0
        for end in range(1, len(group) + 1):
            if end == len(group) or (emphasis and group[end].primary != group[start].primary):
                part = group[start:end]
                if len(part) >= 3:
                    runs.append((f"{part[0].label}-{part[-1].label}", emphasis and part[0].primary))
                else:
                    runs.extend((ref.label, emphasis and ref.primary) for ref in part)
                start = end
        group.clear()

    for ref in refs:
        plain = ref.label.isascii() and ref.label.isdecimal()
        if group and not (plain and ref.pdf_page == group[-1].pdf_page + 1
                          and int(ref.label) == int(group[-1].label) + 1):
            flush()
        if plain:
            group.append(ref)
        else:
            flush()
            runs.append((ref.label, emphasis and ref.primary))
    flush()
    return runs


def reference_parts(entry, single, emphasis=True):
    """The references as [(text, bold), ...]: '4, 9' for one book, '1(4, 9) | 2(7)' for several."""
    books = {}
    for ref in entry.refs:
        books.setdefault(ref.book, []).append(ref)
    parts = []
    for position, (book, refs) in enumerate(sorted(books.items())):
        if position:
            parts.append((" | ", False))
        if not single:
            parts.append((f"{book}(", False))
        for index, (text, primary) in enumerate(page_runs(refs, emphasis)):
            if index:
                parts.append((", ", False))
            parts.append((text, primary))
        if not single:
            parts.append((")", False))
    return parts


def marked(entry, single, escaper=escape):
    """The references as markup, with the bold runs in <b>."""
    return "".join(f"<b>{escaper(text)}</b>" if bold else escaper(text) for text, bold in reference_parts(entry, single))


def reference_text(entry, single):
    return "".join(text for text, _ in reference_parts(entry, single, emphasis=False))


def sections(index):
    """Yield (letter, entries) in index order."""
    letter, group = None, []
    for entry in index.entries:
        current = section(entry.term)
        if current != letter and group:
            yield letter, group
            group = []
        letter = current
        group.append(entry)
    if group:
        yield letter, group


def rows(index):
    """Yield (letter, [(entry, shown, nested), ...]) with families gathered under their first member.

    'incident response policy' and 'incident response team' print as '– policy' and '– team' under
    'incident response', as a hand-made index would set them.
    """
    for letter, entries in sections(index):
        group, parent = [], None
        for entry in entries:
            folded = entry.term.casefold()
            if parent and folded.startswith(parent + " ") and len(folded) > len(parent) + 1:
                group.append((entry, "– " + entry.term[len(parent) + 1:], True))
            else:
                parent = folded
                group.append((entry, entry.term, False))
        yield letter, group


def indexed_books(index):
    return [book for book in index.books if book.indexed]


def scheme_line(numbering):
    """How a book's pages are numbered, as the legend says it."""
    if numbering == "PDF page numbers":
        return "Page numbers count the pages of the PDF file."
    if numbering.startswith("page 1 is PDF page "):
        return f"Page numbers count {numbering.removeprefix('page 1 is ')} as page 1."
    return "Page numbers are the ones printed in the books."


def key_title(index, book):
    """A book's line in the key. When the books are numbered differently, it says how this one is."""
    mixed = len({other.numbering for other in indexed_books(index)}) > 1
    return f"{book.title} ({book.numbering})" if mixed else book.title


def legend(index):
    """The lines under the title that say how to read a reference."""
    books = indexed_books(index)
    lines = []
    if len(books) > 1:
        lines.append("A reference reads book(pages): 2(41, 57) is pages 41 and 57 of book 2.")
    numbering = {book.numbering for book in books}
    if len(numbering) == 1:
        lines.append(scheme_line(numbering.pop()))
    else:
        lines.append("The key below says how the pages of each book are numbered.")
    if any(ref.label.startswith("PDF ") for entry in index.entries for ref in entry.refs):
        lines.append("PDF 12 is the twelfth page of the file, used where a page carries no reliable printed number.")
    if any(ref.primary for entry in index.entries for ref in entry.refs):
        lines.append("Bold marks the page where a term is introduced or treated at length.")
    return lines


# -- plain formats ------------------------------------------------------------------------------

def write_text(stream, index):
    single = len(indexed_books(index)) <= 1
    for entry in index.entries:
        stream.write(f"{entry.term}: {reference_text(entry, single)}\n")


def write_csv(stream, index):
    titles = {book.number: book.title for book in index.books}
    writer = csv.writer(stream)
    writer.writerow(("term", "kind", "why", "book", "book_title", "page", "pdf_page", "primary"))
    for entry in index.entries:
        for ref in entry.refs:
            writer.writerow((entry.term, entry.kind, entry.why, ref.book, titles.get(ref.book, ""), ref.label,
                             ref.pdf_page, "yes" if ref.primary else ""))


def write_left_out(stream, index):
    """What a page budget cut, strongest first, with the lowest detail level that would have kept it."""
    writer = csv.writer(stream)
    writer.writerow(("term", "why", "kept_at_detail", "pages"))
    for entry in index.left_out:
        writer.writerow((entry.term, entry.why, TIERS[entry.tier],
                         "; ".join(f"{ref.book}:{ref.label}" if len(index.books) > 1 else ref.label
                                   for ref in entry.refs)))


def write_json(stream, index, title):
    json.dump({
        "title": title,
        "detail": index.detail,
        "complete": index.complete,
        "missing": index.missing,
        "books": [dict(number=book.number, title=book.title, file=book.path.name, pages=book.pages,
                       indexed_pages=book.indexed, numbering=book.numbering, status=book.status, notes=book.notes)
                  for book in index.books],
        "entries": [dict(term=entry.term, kind=entry.kind, why=entry.why,
                         refs=[dict(book=ref.book, page=ref.label, pdf_page=ref.pdf_page, primary=ref.primary)
                               for ref in entry.refs])
                    for entry in index.entries],
    }, stream, ensure_ascii=False, indent=1)


def write_report(stream, index, written=(), messages=()):
    """What was read, how pages were numbered, what was left out, and why headings were kept."""
    stream.write(f"{len(index.entries)} headings, {index.references} page references, detail: {index.detail}\n")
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


# -- HTML ---------------------------------------------------------------------------------------

PAGE_STYLE = """
:root { color-scheme: light dark; --ink: #1b1f24; --soft: #5c6670; --line: #d9dee3; --paper: #fff; --mark: #0b57d0; }
@media (prefers-color-scheme: dark) {
  :root { --ink: #e6e8ea; --soft: #9aa4ae; --line: #343b43; --paper: #15181c; --mark: #8ab4f8; } }
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.45 system-ui, sans-serif; color: var(--ink); background: var(--paper); }
header { position: sticky; top: 0; background: var(--paper); border-bottom: 1px solid var(--line); padding: 12px 20px; }
h1 { font-size: 20px; margin: 0 0 8px; }
input { width: min(520px, 100%); padding: 8px 10px; font: inherit; color: inherit; background: transparent;
        border: 1px solid var(--line); border-radius: 6px; }
nav { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 2px 10px; }
nav a { color: var(--mark); text-decoration: none; }
main { padding: 8px 20px 60px; max-width: 1100px; }
.note { color: var(--soft); margin: 2px 0; font-size: 13px; }
h2 { font-size: 17px; margin: 22px 0 6px; border-bottom: 1px solid var(--line); }
.entries { columns: 2 340px; column-gap: 32px; }
p.e { margin: 0 0 3px; break-inside: avoid; padding-left: 14px; text-indent: -14px; overflow-wrap: anywhere; }
p.e.sub { margin-left: 14px; }
p.e b.t { font-weight: 600; }
p.e span { color: var(--soft); }
p.e span b { color: var(--ink); }
#none { display: none; color: var(--soft); margin-top: 20px; }
@media print { header { position: static; } input, nav { display: none; } body { font-size: 9pt; } }
"""
PAGE_SCRIPT = """
const box = document.getElementById('q'), none = document.getElementById('none');
const groups = [...document.querySelectorAll('section')];
box.addEventListener('input', () => {
  const words = box.value.toLowerCase().split(/\\s+/).filter(Boolean);
  let shown = 0;
  for (const group of groups) {
    let any = false;
    for (const entry of group.querySelectorAll('p.e')) {
      const hit = words.every(word => entry.dataset.k.includes(word));
      entry.hidden = !hit; any = any || hit; shown += hit;
    }
    group.hidden = !any;
  }
  none.style.display = shown ? 'none' : 'block';
});
"""


PRINT_LETTERS = "@media print { section + section { break-before: page; } }"


def write_html(stream, index, title, letter_pages=False):
    single = len(indexed_books(index)) <= 1
    groups = list(rows(index))
    out = stream.write
    out(f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title>'
        f"<style>{PAGE_STYLE}{PRINT_LETTERS if letter_pages else ''}</style></head><body>\n<header><h1>{escape(title)}</h1>"
        f'<input id="q" type="search" placeholder="Filter {len(index.entries)} headings" autofocus>\n<nav>')
    out("".join(f'<a href="#s{position}">{escape(letter)}</a>' for position, (letter, _) in enumerate(groups)))
    out("</nav></header>\n<main>\n")
    for line in legend(index):
        out(f'<p class="note">{escape(line)}</p>\n')
    if not single:
        for book in indexed_books(index):
            out(f'<p class="note"><b>{book.number}</b> — {escape(key_title(index, book))}</p>\n')
    for position, (letter, entries) in enumerate(groups):
        out(f'<section id="s{position}"><h2>{escape(letter)}</h2><div class="entries">\n')
        for entry, shown, nested in entries:
            refs = marked(entry, single)
            out(f'<p class="e{" sub" if nested else ""}" data-k="{escape(entry.term.casefold(), quote=True)}" '
                f'title="{escape(entry.term)}: {escape(entry.why)}"><b class="t">{escape(shown)}</b> '
                f"<span>{refs}</span></p>\n")
        out("</div></section>\n")
    out(f'<p id="none">No heading matches.</p>\n</main><script>{PAGE_SCRIPT}</script></body></html>\n')


# -- PDF ----------------------------------------------------------------------------------------

def breakable(text):
    """Escape text for the page, giving a long path somewhere to wrap inside a narrow column."""
    text = re.sub(r"\S{28,}", lambda found: "​".join(
        found[0][start:start + 14] for start in range(0, len(found[0]), 14)), text)
    return escape(text)


def pdf_stories(index, title, font_size, letter_pages=False):
    """The index as PyMuPDF stories, each with the term and the letter of its numbered paragraphs.

    One story holds everything, or with letter_pages one holds each letter, so that a letter starts a page.
    The title and the key share the first page with the first letter.
    """
    single = len(indexed_books(index)) <= 1
    html = [f"<h1>{escape(title)}</h1>"]
    html.extend(f'<p class="n">{escape(line)}</p>' for line in legend(index))
    if not single:
        html.extend(f'<p class="n"><b>{book.number}</b> — {escape(key_title(index, book))}</p>'
                    for book in indexed_books(index))
    parts, terms, letters = [], [], []
    for letter, entries in rows(index):
        if letter_pages and terms:
            parts.append((html, terms, letters))
            html, terms, letters = [], [], []
        html.append(f"<h2>{escape(letter)}</h2>")
        for entry, shown, nested in entries:
            refs = marked(entry, single, breakable)
            sub = ' class="s"' if nested else ""
            html.append(f'<p id="e{len(terms)}"{sub}>'
                        f'<span class="t">{breakable(shown)}</span> {refs}</p>')
            terms.append(entry.term)
            letters.append(letter)
    parts.append((html, terms, letters))
    css = f"""
        body {{ font-family: sans-serif; font-size: {font_size}pt; line-height: 1.14; margin: 0; }}
        p {{ margin: 0 0 1.3pt; padding-left: 7pt; text-indent: -7pt; }}
        p.s {{ padding-left: 14pt; }}
        p.n {{ color: #444; padding-left: 0; text-indent: 0; }}
        span.t {{ font-weight: bold; color: #10314f; }}
        h1 {{ font-size: {font_size + 7}pt; margin: 0 0 4pt; }}
        h2 {{ font-size: {font_size + 3}pt; margin: 6pt 0 2pt; page-break-after: avoid; }}
    """
    return [(pymupdf.Story("".join(html), user_css=css), terms, letters) for html, terms, letters in parts]


def pdf_boxes(paper, columns):
    """The sheet, the column boxes on it and the left margin."""
    sheet = pymupdf.paper_rect(paper)
    left, top, gutter = 34, 40, 16
    width = (sheet.width - 2 * left - gutter * (columns - 1)) / columns
    return sheet, [pymupdf.Rect(left + position * (width + gutter), top, left + position * (width + gutter) + width,
                                sheet.height - top) for position in range(columns)], left


def count_pages(index, title, *, paper="a4", columns=2, font_size=9.0, letter_pages=False):
    """How many pages write_pdf would print, found by laying the index out without drawing it."""
    _, boxes, _ = pdf_boxes(paper, columns)
    pages = 0
    for story, _, _ in pdf_stories(index, title, font_size, letter_pages):
        more = True
        while more:
            pages += 1
            for box in boxes:
                more, _ = story.place(box)
                story.draw(None)
                if not more:
                    break
    return pages


def write_pdf(path, index, title, *, paper="a4", columns=2, font_size=9.0, letter_pages=False):
    """Lay the index out in columns, with the first and last heading in each page's running head."""
    sheet, boxes, left = pdf_boxes(paper, columns)
    heads, bookmarks = [], {}
    buffer = BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    for story, terms, letters in pdf_stories(index, title, font_size, letter_pages):
        more = True
        while more:
            device = writer.begin_page(sheet)
            seen = []

            def record(position):
                if position.id and position.id.startswith("e"):
                    number = int(position.id[1:])
                    seen.append(number)
                    bookmarks.setdefault(letters[number], len(heads) + 1)

            for box in boxes:
                more, _ = story.place(box)
                story.element_positions(record)
                story.draw(device)
                if not more:
                    break
            writer.end_page()
            heads.append((terms[min(seen)], terms[max(seen)]) if seen else None)
    writer.close()

    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as document:
        for page, head in zip(document, heads):
            if head:
                first, last = (term if len(term) <= 34 else term[:33] + "…" for term in head)
                page.insert_text((left, 26), first if first == last else f"{first} – {last}", fontsize=8.5,
                                 fontname="hebo")
            page.insert_text((left, sheet.height - 20), title[:90], fontsize=8)
            number = f"{page.number + 1} / {len(document)}"
            page.insert_text((sheet.width - left - pymupdf.get_text_length(number, fontsize=8), sheet.height - 20),
                             number, fontsize=8)
        document.set_toc([[1, letter, page] for letter, page in bookmarks.items()])
        document.set_metadata({"title": title, "creator": "book-index"})
        document.save(path, garbage=4, deflate=True)
        return len(document)


# -- Word ---------------------------------------------------------------------------------------

def element(parent, tag, **attributes):
    return ET.SubElement(parent, f"{{{W}}}{tag}", {f"{{{W}}}{key}": str(value) for key, value in attributes.items()})


def paragraph(parent, runs, size=18, *, keep_next=False, page_break=False, after=20, hanging=0, left=0):
    """Add a paragraph. runs is a string or [(text, bold), ...]; size is in half-points."""
    node = element(parent, "p")
    properties = element(node, "pPr")
    if keep_next:
        element(properties, "keepNext")
    if page_break:
        element(properties, "pageBreakBefore")
    element(properties, "spacing", after=after)
    if hanging or left:
        element(properties, "ind", left=left + hanging, hanging=hanging)
    for text, bold in ([(runs, False)] if isinstance(runs, str) else runs):
        run = element(node, "r")
        style = element(run, "rPr")
        if bold:
            element(style, "b")
        element(style, "sz", val=size)
        content = element(run, "t")
        content.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        content.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]", "", text)
    return node


def write_docx(path, index, title, *, paper="a4", columns=2, font_size=9.0, letter_pages=False):
    single = len(indexed_books(index)) <= 1
    size = round(font_size * 2)
    document = ET.Element(f"{{{W}}}document")
    body = element(document, "body")
    paragraph(body, [(title, True)], size + 14, keep_next=True, after=80)
    for line in legend(index):
        paragraph(body, line, size)
    if not single:
        for book in indexed_books(index):
            paragraph(body, [(str(book.number), True), (f" — {key_title(index, book)}", False)], size)
    for position, (letter, entries) in enumerate(rows(index)):
        paragraph(body, [(letter, True)], size + 6, keep_next=True, page_break=letter_pages and position > 0,
                  after=40)
        for entry, shown, nested in entries:
            paragraph(body, [(shown + "  ", True), *reference_parts(entry, single)], size, hanging=140,
                      left=280 if nested else 0)

    layout = element(body, "sectPr")
    relationships = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    element(layout, "footerReference", type="default").set(f"{{{relationships}}}id", "rIdFooter")
    width, height = PAPER[paper]
    element(layout, "pgSz", w=width, h=height)
    element(layout, "pgMar", top=700, bottom=800, left=700, right=700, header=350, footer=350, gutter=0)
    element(layout, "cols", num=columns, space=350)
    footer = ET.Element(f"{{{W}}}ftr")
    line = paragraph(footer, title + "   ·   ", 16)
    field = element(line, "fldSimple", instr="PAGE")
    element(element(field, "r"), "t").text = "1"

    def package(stream):
        with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", (
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument'
                '.wordprocessingml.document.main+xml"/>'
                '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument'
                '.wordprocessingml.footer+xml"/></Types>'))
            archive.writestr("_rels/.rels", (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'officeDocument" Target="word/document.xml"/></Relationships>'))
            archive.writestr("word/_rels/document.xml.rels", (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rIdFooter" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/footer" Target="footer1.xml"/></Relationships>'))
            archive.writestr("word/document.xml", ET.tostring(document, encoding="utf-8", xml_declaration=True))
            archive.writestr("word/footer1.xml", ET.tostring(footer, encoding="utf-8", xml_declaration=True))

    atomic_write(path, package, binary=True)


# -- everything ---------------------------------------------------------------------------------

OWNED = re.compile(r"index\.(?:pdf|docx|txt|html|csv|json)|left-out\.csv|report\.txt")


def output_names(formats=FORMATS, left_out=True):
    """File names a run writes, in the order it writes them."""
    names = [f"index.{kind}" for kind in FORMATS if kind in formats]
    return [*names, *(["left-out.csv"] if left_out else []), "report.txt"]


def previous_names(directory):
    """Files the last complete run in directory published, as its report lists them.

    Only the names this program writes are trusted, so nothing else in the folder is ever removed.
    """
    try:
        text = (directory / "report.txt").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    _, found, listed = text.rpartition("\nFiles:\n")
    names = [re.split(r"[\\/]", line.strip())[-1] for line in listed.splitlines()] if found else []
    return [name for name in names if OWNED.fullmatch(name)]


def publish(stage, directory, names, retire):
    """Move the staged files into directory all at once.

    Existing files are moved aside first. If one of them cannot be moved, because another program holds it
    open, everything is put back and nothing in directory changes.
    """
    aside = stage / "previous"
    aside.mkdir()
    moved, placed = [], []
    try:
        for name in dict.fromkeys([*names, *retire]):
            if (directory / name).exists():
                try:
                    os.replace(directory / name, aside / name)
                except OSError as error:
                    raise OSError(f"Could not replace {directory / name}: {error.strerror or error}. Close it in "
                                  f"other programs and run again; the previous index was left as it was.") from None
                moved.append(name)
        for name in names:
            os.replace(stage / name, directory / name)
            placed.append(name)
    except BaseException:
        for name in placed:
            with suppress(OSError):
                os.replace(directory / name, stage / name)
        for name in moved:
            with suppress(OSError):
                os.replace(aside / name, directory / name)
        raise


def write_all(directory, index, title="Index", *, formats=FORMATS, paper="a4", columns=2, font_size=9.0,
              letter_pages=False, messages=(), protect=()):
    """Write the chosen formats and a report into directory. Returns the paths written.

    Files are written to a private folder first and published together, so directory holds either the
    previous complete index or this one. Files the previous run wrote and this one does not are removed.
    A destination that is one of the protect paths, such as an input book, stops the run before any writing.
    """
    directory.mkdir(parents=True, exist_ok=True)
    names = output_names(formats, bool(index.left_out))
    with directory_lock(directory):
        retire = [name for name in previous_names(directory) if name not in names]
        clashes = collisions([directory / name for name in [*names, *retire]], protect)
        if clashes:
            raise ValueError(f"Writing the index would replace the input {clashes[0]}. Choose another --output.")
        stage = Path(mkdtemp(prefix=".book-index-stage-", dir=directory))
        try:
            layout = dict(paper=paper, columns=columns, font_size=font_size, letter_pages=letter_pages)
            writers = {
                "pdf": lambda path: write_pdf(path, index, title, **layout),
                "docx": lambda path: write_docx(path, index, title, **layout),
                "txt": lambda path: atomic_write(path, lambda stream: write_text(stream, index)),
                "html": lambda path: atomic_write(path, lambda stream: write_html(stream, index, title, letter_pages)),
                "csv": lambda path: atomic_write(path, lambda stream: write_csv(stream, index)),
                "json": lambda path: atomic_write(path, lambda stream: write_json(stream, index, title)),
                "left-out.csv": lambda path: atomic_write(path, lambda stream: write_left_out(stream, index)),
            }
            written = [directory / name for name in names]
            for name in names[:-1]:
                writers[name.removeprefix("index.")](stage / name)
            atomic_write(stage / names[-1], lambda stream: write_report(stream, index, written, messages))
            publish(stage, directory, names, retire)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    return written
