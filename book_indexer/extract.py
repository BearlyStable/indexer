"""Read PDFs into pages of text lines that keep the typography an indexer needs."""

from collections import Counter
from dataclasses import dataclass, field
from getpass import GetPassWarning, getpass
from hashlib import file_digest
from pathlib import Path
import re
import sys
import warnings

import pymupdf

from .cleaning import clean_for_index
from .ocr import Line, OCRResult, extract_ocr

SYMBOL_FONT = re.compile(r"webdings|wingdings|dingbat|marlett|fontawesome|symbol", re.I)
MONO_FONT = re.compile(r"mono|courier|consol|menlo|typewriter|cmtt|sftt|lucida ?console|source ?code|1mn|inconsolata"
                       r"|andale|terminal|fixedsys", re.I)
BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demi", re.I)
ITALIC_FONT = re.compile(r"italic|oblique", re.I)
EDGE = .12  # Share of the page height treated as header and footer zones.
LABEL_WORDS = frozenset("chapter appendix part section module lab step exercise unit lesson day".split())


@dataclass
class Page:
    number: int  # One-based position in the PDF.
    embedded: str  # The label stored in the PDF, often empty.
    lines: list[Line]
    ocr_errors: list[str] = field(default_factory=list)
    ocr_regions: int = 0
    ocr_retries: int = 0
    ocr_empty: int = 0


@dataclass
class Book:
    path: Path
    title: str
    number: int
    digest: str
    pages: list[Page]
    outline: list[tuple[int, str, int]]  # (level, title, page number) from PDF bookmarks.
    cleaning: dict
    cache_hits: int = 0
    body_size: float = 0.0
    locked: bool = False  # It needed a password.


class LockedPDF(ValueError):
    pass


def unlock_password(document, passwords, name, *, prompt=True):
    """Return the working password, trying earlier ones first. None means still locked."""
    if not document.needs_pass:
        return ""
    for password in passwords:
        if document.authenticate(password):
            return password
    if not prompt:
        return None
    for _ in range(3):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                password = getpass(f"Password for {name} (Enter to skip): ")
        except (EOFError, GetPassWarning):
            return None
        if not password:
            return None
        if document.authenticate(password):
            passwords.insert(0, password)
            return password
        print("Incorrect password.", file=sys.stderr)
    return None


def span_style(span):
    font, flags = span["font"], span["flags"]
    style = ""
    if flags & 8 or MONO_FONT.search(font):
        style += "m"
    if flags & 16 or BOLD_FONT.search(font):
        style += "b"
    if flags & 2 or ITALIC_FONT.search(font):
        style += "i"
    return style


def read_line(line):
    """Join a line's spans into text plus the runs that are bold, italic or monospaced."""
    text, marks, sizes = "", [], Counter()
    for span in line["spans"]:
        piece = span["text"]
        stripped = piece.strip()
        if SYMBOL_FONT.search(span["font"]):
            piece = "• " if stripped else piece  # Whatever the glyph draws, it separates items.
        elif span["flags"] & 1 and len(stripped) <= 4 and not any(c.isalpha() for c in stripped):
            continue  # A superscript footnote mark would glue itself to the previous word.
        start = len(text)
        text += piece
        if stripped:
            sizes[round(span["size"], 1)] += len(stripped)
            style = span_style(span)
            if style:
                if marks and marks[-1][2] == style and not text[marks[-1][1]:start].strip():
                    marks[-1][1] = len(text)
                else:
                    marks.append([start, len(text), style])
    lead = len(text) - len(text.lstrip())
    text = text.strip()
    marks = [[max(start - lead, 0), min(end - lead, len(text)), style] for start, end, style in marks]
    marks = [mark for mark in marks if mark[0] < mark[1]]
    return text, marks, (sizes.most_common(1)[0][0] if sizes else 0.0)


def is_label(text):
    """True for numbering and bullets: '4.2.3', 'A.1', 'b)', 'Lab 2:', '•'. A table cell is not one."""
    words = text.split()
    if words and words[0].casefold().rstrip(".:") in LABEL_WORDS:
        words = words[1:]
    return len(text) <= 12 and sum(character.isalpha() for word in words for character in word) <= 2


def join_fragments(lines):
    """Attach a short label such as '4.2.3' or a bullet to the text set beside it."""
    used = set()
    for index, label in enumerate(lines):
        if not is_label(label.text):
            continue
        height = label.box[3] - label.box[1]
        best = None
        for other_index, other in enumerate(lines):
            if other_index == index or other_index in used or other.block == -2:
                continue
            overlap = min(label.box[3], other.box[3]) - max(label.box[1], other.box[1])
            gap = other.box[0] - label.box[2]
            if overlap >= .6 * min(height, other.box[3] - other.box[1]) and -1 <= gap <= 4 * max(label.size, 6):
                if best is None or gap < best[0]:
                    best = gap, other_index
        if best is None:
            continue
        other = lines[best[1]]
        shift = len(label.text) + 1
        other.marks = [*label.marks, *([start + shift, end + shift, style] for start, end, style in other.marks)]
        other.text = f"{label.text} {other.text}"
        other.box = (min(label.box[0], other.box[0]), min(label.box[1], other.box[1]),
                     max(label.box[2], other.box[2]), max(label.box[3], other.box[3]))
        other.size = max(label.size, other.size)
        label.block = -2  # Consumed.
        used.add(index)
    return [line for line in lines if line.block != -2]


def native_lines(page):
    rotation = page.rotation_matrix
    upright = pymupdf.Matrix(rotation.a, rotation.b, rotation.c, rotation.d, 0, 0)
    height = page.rect.height
    lines = []
    data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    for block_number, block in enumerate(data["blocks"]):
        for line in block.get("lines", []):
            direction = pymupdf.Point(line["dir"]) * upright
            if abs(direction.y) > .2 or direction.x <= 0:
                continue  # Diagonal stamps and vertical figure labels are not running text.
            text, marks, size = read_line(line)
            if not text:
                continue
            box = tuple(line["bbox"])
            visible = pymupdf.Rect(box) * rotation
            edge = visible.y1 <= height * EDGE or visible.y0 >= height * (1 - EDGE)
            lines.append(Line(text, box, size, edge, marks=marks, block=block_number))
    return join_fragments(lines)


def read_page(page, ocr=None):
    lines = native_lines(page)
    scan = extract_ocr(page, lines, ocr) if ocr is not None else OCRResult()
    lines.extend(scan.lines)
    return Page(page.number + 1, page.get_label(), lines, scan.errors, scan.regions, scan.retries, scan.empty_regions)


def body_size(pages):
    """The type size carrying most of the book's running text."""
    sizes = Counter()
    for page in pages:
        for line in page.lines:
            if line.source == "native" and not line.edge:
                sizes[round(line.size, 1)] += len(line.text)
    return sizes.most_common(1)[0][0] if sizes else 0.0


def read_book(path, number, title, passwords, *, clean=True, ocr=None, cache=None, prompt=True, progress=None):
    """Open one PDF and return its pages. The file on disk is never modified."""
    with path.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    with pymupdf.open(path) as document:
        if not document.is_pdf:
            raise ValueError("not a PDF")
        # Count pages only after unlocking: with encrypted object streams, asking before the password
        # fails inside MuPDF and leaves the document unreadable even after authenticate().
        password = unlock_password(document, passwords, path.name, prompt=prompt)
        if password is None:
            raise LockedPDF("locked; supply the password")
        if not document.page_count:
            raise ValueError("not a PDF with pages")
        cleaning = clean_for_index(document) if clean else {"status": "disabled", "overlays": 0, "annotations": 0}
        changed = bool(cleaning.get("overlays") or cleaning.get("annotations"))
        settings = cache.settings(ocr, changed) if cache else None
        pages, hits = [], 0
        for page in document:
            cached = cache.read(digest, settings, page.number + 1) if settings else None
            if cached is not None:
                hits += 1
                pages.append(cached)
            else:
                result = read_page(page, ocr)
                if settings:
                    cache.write(digest, settings, result)
                pages.append(result)
            if progress:
                progress(page.number + 1, document.page_count)
        outline = [(level, " ".join(title.split()), target) for level, title, target, *_ in document.get_toc()
                   if 1 <= target <= document.page_count and title.strip()]
    return Book(path, title, number, digest, pages, outline, cleaning, hits, body_size(pages), bool(password))
