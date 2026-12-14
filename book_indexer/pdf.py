"""The printed index: a PDF in columns, laid out the way a reader turns to it.

An entry is never split between two columns or pages, so its page numbers always stand under its heading.
When a column opens inside a family of headings, the family's heading is repeated as "heading (continued)"
so that '– policy' is not left without the 'incident response' it belongs to. The last page of the index,
and with letter_pages the last page of each letter, has its columns balanced instead of one full column and
one empty one. Each page carries the first and last heading on it at the top, as a printed index does.
"""

from dataclasses import dataclass, field
from html import escape
from io import BytesIO
import re

import pymupdf

from .listing import indexed_books, key_title, legend, marked, rows

TALL = 1e7  # A column high enough to measure the whole index in one pass.
SLACK = 2.0  # Points left free at the foot of a planned column, for rounding in the layout engine.
HEAD_FONT, TEXT_FONT = "hebo", "helv"


def breakable(text):
    """Escape text for the page, giving a long path somewhere to wrap inside a narrow column."""
    text = re.sub(r"\S{28,}", lambda found: "​".join(
        found[0][start:start + 14] for start in range(0, len(found[0]), 14)), text)
    return unligatured(escape(text))


def unligatured(html):
    """Keep "fi", "fl" and "ff" as separate letters, so a search of the PDF for "configuration" finds it.

    The layout engine joins them into one ligature glyph, which most viewers then cannot match.
    """
    return re.sub(r"f(?=[fil])", "<span>f</span>", html)


def style(font_size):
    return f"""
        body {{ font-family: sans-serif; font-size: {font_size}pt; line-height: 1.14; margin: 0; }}
        p {{ margin: 0 0 1.3pt; padding-left: 7pt; text-indent: -7pt; }}
        p.s {{ padding-left: 14pt; }}
        p.n {{ color: #444; padding-left: 0; text-indent: 0; }}
        span.t {{ font-weight: bold; color: #10314f; }}
        span.c {{ font-weight: normal; font-style: italic; color: #444; }}
        h1 {{ font-size: {font_size + 7}pt; margin: 0 0 4pt; }}
        h2 {{ font-size: {font_size + 3}pt; margin: 6pt 0 2pt; }}
    """


@dataclass
class Block:
    """One heading, sub-heading or letter of the index, as it is set in a column."""
    html: str
    term: str = ""  # The heading, for the running head; empty for a letter.
    letter: str = ""
    parent: int = -1  # For a sub-heading: the position of its family's heading in the section.
    height: float = 0.0
    continued: str = ""  # For a family's heading: the line that repeats it at the top of a column.
    continued_height: float = 0.0


@dataclass
class Column:
    blocks: list = field(default_factory=list)  # Positions in the section, or -1 - position for a "(continued)".
    height: float = 0.0  # The height the column was planned in.
    flow: int = -1  # A block too tall for one column flows on from the column before.


@dataclass
class Layout:
    """The pages of the index: a list of pages, each a list of columns, and what each section holds."""
    pages: list
    sections: list
    title_height: float


def blocks_of(index, letter_pages):
    """The index as sections of blocks: one section, or with letter_pages one for each letter."""
    single = len(indexed_books(index)) <= 1
    sections, current = [], []
    for letter, entries in rows(index):
        if letter_pages and current:
            sections.append(current)
            current = []
        current.append(Block(f"<h2>{escape(letter)}</h2>", letter=letter))
        parent = -1
        for entry, shown, nested in entries:
            refs = marked(entry, single, breakable)
            if nested:
                current.append(Block(f'<p class="s"><span class="t">{breakable(shown)}</span> {refs}</p>',
                                     entry.term, letter, parent))
            else:
                parent = len(current)
                current.append(Block(f'<p><span class="t">{breakable(shown)}</span> {refs}</p>', entry.term,
                                     letter, continued=f'<p><span class="t">{breakable(shown)}</span> '
                                                       f'<span class="c">(continued)</span></p>'))
    if current:
        sections.append(current)
    return sections


def title_html(index, title):
    single = len(indexed_books(index)) <= 1
    html = [f"<h1>{escape(title)}</h1>"]
    html.extend(f'<p class="n">{unligatured(escape(line))}</p>' for line in legend(index))
    if not single:
        html.extend(f'<p class="n"><b>{book.number}</b> — {unligatured(escape(key_title(index, book)))}</p>'
                    for book in indexed_books(index))
    return "".join(html)


def measure(section, width, css):
    """Set each block's height, and the height of its "(continued)" line, in one pass through the engine."""
    parts = [f'<div id="b{position}">{block.html}</div>' for position, block in enumerate(section)]
    parts += [f'<div id="c{position}">{block.continued}</div>' for position, block in enumerate(section)
              if block.continued]
    story = pymupdf.Story("".join(parts), user_css=css)
    _, filled = story.place(pymupdf.Rect(0, 0, width, TALL))
    tops, bottoms = {}, {}

    def record(position):
        if position.id and position.id[0] in "bc":
            tops.setdefault(position.id, position.rect[1])
            bottoms[position.id] = position.rect[3]

    story.element_positions(record)
    order = sorted(tops, key=tops.get)
    for here, after in zip(order, [*order[1:], None]):
        height = (tops[after] if after else pymupdf.Rect(filled).y1) - tops[here]
        block = section[int(here[1:])]
        if here[0] == "b":
            block.height = height
        else:
            block.continued_height = height
    for block in section:
        if block.letter and not block.term:
            block.height += 6  # A letter keeps its space above at the top of a column too.


def fits(section, column, width, css):
    """Whether the column's blocks really fit in its height, asked of the layout engine itself."""
    story = pymupdf.Story(column_html(section, column), user_css=css)
    more, _ = story.place(pymupdf.Rect(0, 0, width, column.height))
    return not more


def column_html(section, column):
    return "".join(section[-1 - position].continued if position < 0 else section[position].html
                   for position in column.blocks)


def plan(section, heights, width, css, start=0, end=None):
    """Fill columns with whole blocks of section[start:end]. heights(n) is the height of column n.

    A letter stays with the block after it, and a column that opens inside a family repeats its heading.
    Returns the columns, or None when a block is taller than every column (only checked if verify is off).
    """
    end = len(section) if end is None else end
    columns = []

    def start_column():
        column = Column(height=heights(len(columns)))
        columns.append(column)
        return column, 0.0

    def opening(column, position):
        """Open a column inside a family with its heading, marked (continued)."""
        parent = section[position].parent
        if parent >= 0:
            column.blocks.append(-1 - parent)
            return section[parent].continued_height
        return 0.0

    column, used = start_column()
    used += opening(column, start) if start < end else 0.0
    position = start
    while position < end:
        block = section[position]
        need = block.height
        if not block.term and position + 1 < end:
            need += section[position + 1].height  # Never a letter alone at the foot of a column.
        alone = not any(item >= 0 for item in column.blocks)
        if not alone and used + need > column.height - SLACK:
            column, used = start_column()
            used += opening(column, position)
            continue
        if alone and used + block.height > column.height - SLACK:
            # Taller than a whole column, as a heading listed with --terms that cites hundreds of pages can
            # be: it gets columns of its own and flows through them.
            column.blocks.append(position)
            rest = used + block.height - column.height
            while rest > 0:
                columns.append(Column(height=heights(len(columns)), flow=len(columns) - 1))
                rest -= columns[-1].height
            column, used = start_column()
            position += 1
            if position < end:
                used += opening(column, position)
            continue
        column.blocks.append(position)
        used += block.height
        position += 1
    if not any(item >= 0 for item in columns[-1].blocks) and columns[-1].flow < 0:
        columns.pop()
    return columns


def verified(section, column, width, css):
    """The column as planned, or with a little more room when the engine needs it."""
    if column.flow >= 0 or len(column.blocks) <= 1 or fits(section, column, width, css):
        return column
    for extra in (SLACK, 2 * SLACK, 4 * SLACK, 8 * SLACK):
        trial = Column(column.blocks, column.height + extra)
        if fits(section, trial, width, css):
            return trial
    return column


def lay_out(index, title, *, paper="a4", columns=2, font_size=9.0, letter_pages=False):
    """Plan every page: which blocks go in which column."""
    sheet, boxes, _ = boxes_of(paper, columns)
    width, full = boxes[0].width, boxes[0].height
    css = style(font_size)
    title_story = pymupdf.Story(title_html(index, title), user_css=css)
    _, filled = title_story.place(pymupdf.Rect(0, 0, sheet.width - 2 * boxes[0].x0, TALL))
    title_height = pymupdf.Rect(filled).y1 + 10
    sections = blocks_of(index, letter_pages)
    pages = []
    for number, section in enumerate(sections):
        measure(section, width, css)
        first = full - title_height if number == 0 else full
        planned = [verified(section, column, width, css)
                   for column in plan(section, lambda n: first if n < columns else full, width, css)]
        # The last page of the section: as many columns as before, but balanced in height.
        whole = len(planned) - (len(planned) - 1) % columns - 1
        last = planned[whole:]
        if not any(column.flow >= 0 for column in last):
            positions = [position for column in last for position in column.blocks if position >= 0]
            height = first if whole < columns else full
            last = balance(section, positions, height, columns, width, css) or last
        planned = planned[:whole] + last
        for start in range(0, len(planned), columns):
            pages.append((number, planned[start:start + columns]))
    return Layout(pages, sections, title_height)


def balance(section, positions, height, columns, width, css):
    """Spread the blocks of a last page over its columns at the least height that holds them."""
    if not positions:
        return None
    start, end = positions[0], positions[-1] + 1
    low, high = max(section[position].height for position in positions), height
    best = None
    for _ in range(12):
        middle = (low + high) / 2
        trial = plan(section, lambda n: middle, width, css, start, end)
        if len(trial) <= columns and not any(column.flow >= 0 for column in trial):
            best, high = trial, middle
        else:
            low = middle
    if best is None:
        return None
    return [verified(section, column, width, css) for column in best]


def boxes_of(paper, columns):
    """The sheet, the column boxes on it and the left margin."""
    sheet = pymupdf.paper_rect(paper)
    left, top, gutter = 34, 40, 16
    width = (sheet.width - 2 * left - gutter * (columns - 1)) / columns
    return sheet, [pymupdf.Rect(left + position * (width + gutter), top, left + position * (width + gutter) + width,
                                sheet.height - top) for position in range(columns)], left


def count_pages(index, title, *, paper="a4", columns=2, font_size=9.0, letter_pages=False):
    """How many pages write_pdf would print."""
    return len(lay_out(index, title, paper=paper, columns=columns, font_size=font_size,
                       letter_pages=letter_pages).pages)


def write_pdf(path, index, title, *, paper="a4", columns=2, font_size=9.0, letter_pages=False):
    """Print the planned pages, then add running heads, page numbers and a bookmark for each letter."""
    layout = lay_out(index, title, paper=paper, columns=columns, font_size=font_size, letter_pages=letter_pages)
    sheet, boxes, left = boxes_of(paper, columns)
    css = style(font_size)
    heads, bookmarks = [], {}
    buffer = BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    flowing = None
    for page_number, (section_number, page) in enumerate(layout.pages):
        section = layout.sections[section_number]
        device = writer.begin_page(sheet)
        top = boxes[0].y0
        if page_number == 0:
            title_story = pymupdf.Story(title_html(index, title), user_css=css)
            title_story.place(pymupdf.Rect(left, top, sheet.width - left, top + layout.title_height))
            title_story.draw(device)
            top += layout.title_height
        terms = []
        for box, column in zip(boxes, page):
            rect = pymupdf.Rect(box.x0, top, box.x1, top + column.height)
            if column.flow < 0:
                flowing = pymupdf.Story(column_html(section, column), user_css=css)
            flowing.place(rect)
            flowing.draw(device)
            for position in column.blocks:
                block = section[position if position >= 0 else -1 - position]
                if block.term:
                    terms.append(block.term)
                elif position >= 0:
                    bookmarks.setdefault(block.letter, page_number + 1)
        writer.end_page()
        heads.append((terms[0], terms[-1]) if terms else None)
    writer.close()

    head_font, text_font = pymupdf.Font(HEAD_FONT), pymupdf.Font(TEXT_FONT)
    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as document:
        for page, head in zip(document, heads):
            page.wrap_contents()  # The writer leaves its own coordinate system in force; reset it first.
            writing = pymupdf.TextWriter(page.rect)
            if head:
                first, last = (term if len(term) <= 34 else term[:33] + "…" for term in head)
                writing.append((left, 26), first if first == last else f"{first} – {last}", font=head_font,
                               fontsize=8.5)
            writing.append((left, sheet.height - 20), title[:90], font=text_font, fontsize=8)
            number = f"{page.number + 1} / {len(document)}"
            writing.append((sheet.width - left - text_font.text_length(number, fontsize=8), sheet.height - 20),
                           number, font=text_font, fontsize=8)
            writing.write_text(page)
        document.set_toc([[1, letter, page] for letter, page in bookmarks.items()])
        document.set_metadata({"title": title, "creator": "book-index"})
        document.save(path, garbage=4, deflate=True)
        return len(document)
