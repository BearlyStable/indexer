"""What every format of the index shares: sections, families of headings, page ranges and the key."""

from html import escape

from .ordering import section, sort_key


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
            if entry.sub:  # Printed under its heading, which comes just before it.
                group.append((entry, "– " + entry.sub, True))
                continue
            folded = entry.term.casefold()
            rest = folded[len(parent) + 1:] if parent and folded.startswith(parent + " ") else ""
            # "Berkeley Packet Filters (BPF)" is one heading spelled out, not a family member "– (BPF)".
            if rest and not rest.startswith("("):
                group.append((entry, "– " + entry.term[len(parent) + 1:], True))
            else:
                parent = folded
                group.append((entry, entry.term, False))
        yield letter, alphabetical_families(group)


def alphabetical_families(group):
    """Put the members of each family in one alphabetical run: sub-entries come after their heading and
    longer headings after them, so '– Pass-the-Hash' would otherwise print before '– challenge'."""
    result, start = [], 0
    while start < len(group):
        end = start + 1
        while end < len(group) and group[end][2]:
            end += 1
        result.append(group[start])
        result.extend(sorted(group[start + 1:end], key=lambda row: sort_key(row[1].removeprefix("– "))))
        start = end
    return result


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
        lines.append("Bold marks the one or two pages that treat a term most: try them first.")
    return lines
