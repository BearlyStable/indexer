"""Turn the lines of a page into headings, paragraphs and code, without the page furniture."""

from collections import Counter
from dataclasses import dataclass
import re

from .identifiers import identifiers
from .words import GENERIC_HEADINGS

WATERMARK = re.compile(
    r"\b(?:licensed\s+(?:to|for)|watermarked\s+for|registered\s+to)\s*:|"
    r"^\s*(?:all rights reserved|for personal use only|do not distribute)(?:[.!]|$)",
    re.I,
)
BULLET = re.compile(r"^\s*(?:[•▪◦●○■□▸►▶➢➤✓✔·∙‣⁃*]|[-–—](?=\s)|\(?(?:\d{1,2}|[a-zA-Z])[.)](?=\s))\s*")
# Dots, ellipses or underscores that run straight into a short page label at the end of the line:
# "Chapter 3 ........ 41". "Status.....: Cracked" and "IPv4 Address . . . : 10.0.0.1" put a colon and a value there.
LEADERS = re.compile(r"(?:(?:\.\s?){4,}|…{2,}|_{5,})\s*[\w.-]{1,8}\s*$")
PROMPT = re.compile(
    r"^\s*(?:(?:PS\s)?[A-Za-z]:\\[^>\n]{0,60}>|PS\s?>|\[[^\]\n]{1,60}\][$#]|[\w.-]+@[\w.-]+[:\s][^$#\n]{0,60}[$#]"
    r"|(?:msf\d?|meterpreter|mysql|sqlite|ftp|sftp|smb:\s?\\?|gdb|pwndbg|irb|nc|mimikatz\s?#?)[^>\n]{0,30}>"
    r"|>>>|[$#%>])\s+(?=\S)"
)
B, I, M = 1, 2, 4  # Character style bits.
STYLE_BITS = {"b": B, "i": I, "m": M}


@dataclass
class Unit:
    """A heading, a paragraph, or one line of code, with a style bit for every character."""
    text: str
    styles: bytearray
    heading: int = 0  # 0 for running text; 1 to 3 for headings, 3 being the page title.
    code: bool = False
    item: bool = False  # A list item or a short line standing alone.


def line_key(line):
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", line.text.casefold())).strip()


def running_lines(pages):
    """Text repeated at the same height on many pages: headers, footers, course banners."""
    seen = Counter()
    for page in pages:
        seen.update({(line_key(line), round(line.box[1] / 6)) for line in page.lines})
    needed = max(4, round(len(pages) * .3))
    return {identity for identity, count in seen.items() if count >= needed}


def substantive(line, listed):
    """True for a line that names an exact lookup target or a term the reader listed."""
    text = line.text
    if next(identifiers(text), None):
        return True
    folded = text.casefold()
    return any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", folded) for term in listed)


def content_lines(book, labels, listed=()):
    """Yield (page, lines) with headers, footers, folios, stamps and overlays removed.

    listed holds the reader's own terms, casefolded. A line in the body that recurs at one height with only
    its digits changing, such as Event ID 4611 to 4614 in the same table row on four pages, is kept when it
    names an exact identifier or a listed term. A banner whose text repeats unchanged is still removed.
    """
    pages = book.pages
    running = running_lines(pages)
    needed = max(4, round(len(pages) * .3))
    verbatim = Counter(key for page in pages for key in {
        (" ".join(line.text.casefold().split()), round(line.box[1] / 6)) for line in page.lines})
    listed = [" ".join(term.casefold().split()) for term in listed if term.strip()]
    edges = Counter(key for page in pages for key in {line_key(line) for line in page.lines if line.edge})
    overlays = Counter(key for page in pages for key in {
        (line.text.casefold(), round(line.box[0] / 8), round(line.box[1] / 8)) for line in page.lines})
    overlay_limit = max(4, (len(pages) * 3 + 3) // 4)
    for page in pages:
        label = labels[page.number].text.casefold() if page.number in labels else ""
        kept = []
        for line in page.lines:
            text = line.text.strip()
            key = line_key(line)
            if WATERMARK.search(text):
                continue
            if (key, round(line.box[1] / 6)) in running and (
                    line.edge or verbatim[" ".join(text.casefold().split()), round(line.box[1] / 6)] >= needed
                    or not substantive(line, listed)):
                continue
            if line.edge:
                if text.casefold() == label or not any(character.isalpha() for character in text):
                    continue  # The folio, or a bare number or rule.
                heading_sized = line.size >= book.body_size * 1.15
                if edges[key] >= 8 or (edges[key] >= 3 and not heading_sized):
                    continue
            if overlays[text.casefold(), round(line.box[0] / 8), round(line.box[1] / 8)] >= overlay_limit:
                continue
            kept.append(line)
        yield page, kept


def is_listing(lines):
    """True for a table of contents or a back-of-book index: lines that point at pages."""
    texts = [line.text.strip() for line in lines if line.text.strip()]
    if len(texts) < 8:
        return False
    leaders = sum(bool(LEADERS.search(text)) for text in texts)
    if leaders >= 5 and leaders >= .3 * len(texts):
        return True
    numbers = [int(match[1]) for text in texts if (match := re.search(r"(?:^|[\s,.])(\d{1,4})\W*$", text))]
    titled = any(text.casefold() in {"contents", "table of contents", "index", "brief contents"} for text in texts[:4])
    # Page numbers differ from line to line. A column of equal numbers is a log or a table of values.
    if len(numbers) >= (.35 if titled else .6) * len(texts) and len(numbers) >= 8 \
            and len(set(numbers)) >= .4 * len(numbers):
        rising = sum(later >= earlier for earlier, later in zip(numbers, numbers[1:]))
        commas = sum(bool(re.search(r",\s*\d{1,4}\W*$", text)) for text in texts)
        return rising >= .7 * (len(numbers) - 1) or commas >= .4 * len(texts)
    return False


def covered(line, bit):
    """Share of the line's visible characters set in a style."""
    visible = sum(not character.isspace() for character in line.text) or 1
    styled = 0
    for start, end, style in line.marks:
        if bit in style:
            styled += sum(not character.isspace() for character in line.text[start:end])
    return styled / visible


def heading_level(line, body):
    """0 for running text, else how prominent the heading is."""
    if line.source != "native" or not body:
        return 0
    text = line.text.strip()
    words = len(text.split())
    if not 1 <= words <= 14 or len(text) > 110 or not any(character.isalpha() for character in text):
        return 0
    if covered(line, "m") > .5:
        return 0
    ratio = line.size / body
    if ratio >= 1.15:
        return 3 if ratio >= 1.6 else 2
    if ratio >= .97 and covered(line, "b") >= .9 and words <= 12 and not text.endswith((".", ",", ";", ":")):
        return 1
    return 0


def in_bold_row(line, lines):
    """True when another bold line sits beside this one, as the cells of a table header do."""
    top, bottom = line.box[1], line.box[3]
    for other in lines:
        if other is line or (other.box[0] < line.box[2] and other.box[2] > line.box[0]):
            continue
        overlap = min(bottom, other.box[3]) - max(top, other.box[1])
        if overlap > .5 * (bottom - top) and covered(other, "b") >= .9:
            return True
    return False


def styles_of(line, offset=0, length=None):
    styles = bytearray(len(line.text) if length is None else length)
    for start, end, style in line.marks:
        bits = sum(STYLE_BITS[character] for character in style)
        for position in range(start + offset, min(end + offset, len(styles))):
            styles[position] |= bits
    return styles


class Flow:
    """Join the lines of one paragraph, undoing line wrapping and end-of-line hyphenation."""

    def __init__(self, vocabulary):
        self.vocabulary = vocabulary
        self.text = ""
        self.styles = bytearray()

    def add(self, line, joined):
        text = line.text.strip()
        styles = styles_of(line, 0, len(line.text))
        lead = len(line.text) - len(line.text.lstrip())
        styles = styles[lead:lead + len(text)]
        if not self.text:
            separator = ""
        elif not joined:
            separator = " \n "  # A new line of thought; phrases do not continue across it.
        elif self.text.endswith("-") and text[:1].islower():
            head = re.search(r"([A-Za-z]+)-$", self.text)
            tail = re.match(r"[a-z]+", text)
            if head and tail and (head[1] + tail[0]).casefold() in self.vocabulary:
                self.text = self.text[:-1]  # "de-" + "aliased" where the book also writes "dealiased".
                self.styles = self.styles[:-1]
            separator = ""
        else:
            separator = " "
        self.text += separator + text
        self.styles += bytearray(len(separator)) + styles


def units(lines, body, vocabulary):
    """Group a page's lines into units of meaning, in reading order."""
    result = []
    levels = [heading_level(line, body) for line in lines]
    for index, line in enumerate(lines):
        if levels[index] == 1 and in_bold_row(line, lines):
            levels[index] = 0  # A cell of a table's header row, not a heading.
    index = 0
    while index < len(lines):
        line, level = lines[index], levels[index]
        if level:
            # A long title wraps; its lines share a size and sit directly under each other.
            flow = Flow(vocabulary)
            flow.add(line, True)
            while (index + 1 < len(lines) and levels[index + 1] == level
                   and abs(lines[index + 1].size - line.size) < .6
                   and 0 <= lines[index + 1].box[1] - lines[index].box[1] <= 1.7 * line.size
                   and len(flow.text.split()) + len(lines[index + 1].text.split()) <= 16):
                index += 1
                flow.add(lines[index], True)
            result.append(Unit(flow.text, flow.styles, heading=level))
            index += 1
            continue
        if line.source == "native" and covered(line, "m") >= .8:
            text = line.text.strip()
            lead = len(line.text) - len(line.text.lstrip())
            result.append(Unit(text, styles_of(line)[lead:lead + len(text)], code=True))
            index += 1
            continue
        # Running text: the lines of one block form a paragraph.
        group = [line]
        while (index + 1 < len(lines) and not levels[index + 1] and lines[index + 1].block == line.block
               and line.block >= 0 and lines[index + 1].source == line.source
               and not (lines[index + 1].source == "native" and covered(lines[index + 1], "m") >= .8)):
            index += 1
            group.append(lines[index])
        index += 1
        right = max(member.box[2] for member in group)
        left = min(member.box[0] for member in group)
        width = max(right - left, 1)
        flow = Flow(vocabulary)
        previous = None
        for member in group:
            # A wrapped line runs to the right margin; a list item or a last line stops short.
            wrapped = (previous is not None and previous.box[2] >= right - .14 * width
                       and not BULLET.match(member.text))
            flow.add(member, wrapped)
            previous = member
        words = len(flow.text.split())
        item = "\n" not in flow.text and words <= 8 and not flow.text.rstrip().endswith((".", ":", ";", ",", "?"))
        result.append(Unit(flow.text, flow.styles, item=item or bool(BULLET.match(flow.text))))
    # The most prominent heading near the top names the page.
    titles = [unit for unit in result if unit.heading]
    if titles:
        top = max(unit.heading for unit in titles)
        first = next(unit for unit in titles if unit.heading == top)
        if top >= 2 and re.sub(r"[^a-z ]", "", first.text.casefold()).strip() not in GENERIC_HEADINGS:
            first.heading = 3
        for unit in titles:
            if unit is not first and unit.heading == 3:
                unit.heading = 2
    return result


def page_title(page_units):
    for unit in page_units:
        if unit.heading == 3:
            return " ".join(unit.text.split())
    for unit in page_units:
        if unit.heading:
            return " ".join(unit.text.split())
    return ""
