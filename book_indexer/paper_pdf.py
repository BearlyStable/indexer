"""Render the two-column A4 index locally, including running letter ranges and bookmarks."""

from html import escape
from io import BytesIO
import re

import pymupdf


def printable_html(text):
    # Give unusually long identifiers a break opportunity inside a narrow column.
    text = re.sub(r"\S{36,}", lambda m: "\u200b".join(m[0][i:i+20] for i in range(0, len(m[0]), 20)), text)
    return escape(text)


def write_paper_pdf(path, index, title):
    html = [f"<h1>{escape(title)}</h1>",
            "<p>Bold page numbers mark preferred starting points. PDF marks a physical page.</p>"]
    html.extend(f"<p>{number} — {escape(alias)}</p>" for number, alias in index.books)
    letters = []
    for letter, term, runs in index.rows():
        if not letters or letters[-1] != letter:
            html.append(f"<h2>{escape(letter)}</h2>")
        refs = "".join(f"<b>{printable_html(text)}</b>" if bold else printable_html(text) for text, bold in runs)
        html.append(f'<p id="entry{len(letters)}"><b>{printable_html(term)}:</b> {refs}</p>')
        letters.append(letter)
    css = """
        body { font-family: sans-serif; font-size: 9pt; line-height: 1.12; margin: 0; }
        p { margin: 0 0 1.4pt; }
        h1 { font-size: 16pt; margin: 0 0 4pt; }
        h2 { font-size: 12pt; margin: 5pt 0 2pt; page-break-after: avoid; }
    """
    story = pymupdf.Story("".join(html), user_css=css)
    sheet = pymupdf.paper_rect("a4")
    middle = sheet.width / 2
    columns = (pymupdf.Rect(34, 37, middle-9, sheet.height-37),
               pymupdf.Rect(middle+9, 37, sheet.width-34, sheet.height-37))
    ranges = []
    bookmarks = {}
    buffer = BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    more = True
    while more:
        device = writer.begin_page(sheet)
        page_letters = []

        def record(position):
            if position.id and position.id.startswith("entry"):
                letter = letters[int(position.id[5:])]
                page_letters.append(letter)
                bookmarks.setdefault(letter, len(ranges) + 1)

        for column in columns:
            more, _ = story.place(column)
            story.element_positions(record)
            story.draw(device)
            if not more:
                break
        writer.end_page()
        ranges.append(page_letters)
    writer.close()

    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as document:
        for page, on_page in zip(document, ranges):
            label = " - ".join(dict.fromkeys([on_page[0], on_page[-1]])) if on_page else ""
            page.insert_text((34, 24), label, fontsize=9, fontname="hebo")
            page.insert_text((34, sheet.height-20), title, fontsize=8)
            page.insert_text((sheet.width-52, sheet.height-20), str(page.number+1), fontsize=8)
        document.set_toc([[1, letter, page] for letter, page in bookmarks.items()])
        document.set_metadata({"title": title})
        document.save(path, garbage=4, deflate=True)
        return len(document)
