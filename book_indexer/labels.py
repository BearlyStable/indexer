"""Work out the page number printed on each page, so references match the paper book.

A number in a header or footer only counts when its neighbours agree: page 41
is believed because the pages around it say 40 and 42. That rejects stray
numbers such as "Chapter 5" and lets unnumbered pages inside a numbered run
(chapter openings, full-page figures) take the number they must have.
"""

from collections import Counter
from dataclasses import dataclass
import re

ROMAN = re.compile(r"(?=[ivxlcdm]+$)m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})", re.I)
CHAPTER = re.compile(r"((?:[A-Z]{1,3}|\d{1,2}|[A-Z]\d))\s?[-–]\s?(\d{1,3})")
DECORATION = re.compile(r"^(?:page|p\.)\s*|\s+of\s+\d+$", re.I)
WINDOW = 4


@dataclass(frozen=True)
class Label:
    text: str  # What to print in a reference. Empty when the page has no usable number.
    status: str  # printed, inferred, embedded, pdf, duplicate or none


def roman_value(text):
    values = dict(i=1, v=5, x=10, l=50, c=100, d=500, m=1000)
    total = 0
    digits = [values[character] for character in text.casefold()]
    for index, value in enumerate(digits):
        total += -value if index + 1 < len(digits) and digits[index + 1] > value else value
    return total


def to_roman(number, upper=False):
    result = ""
    for value, digit in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"),
                         (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while number >= value:
            result += digit
            number -= value
    return result.upper() if upper else result


def running_positions(pages):
    """Heights at which the same text, give or take its digits, recurs on many pages."""
    seen = Counter()
    for page in pages:
        seen.update({(re.sub(r"\d+", "#", line.text.casefold()).strip(), round(line.box[1] / 6))
                     for line in page.lines})
    needed = max(4, round(len(pages) * .3))
    return {identity for identity, count in seen.items() if count >= needed}


def candidates(page, running=frozenset()):
    """Numbers that could be this page's folio.

    They come from the header and footer zones, and from any line that recurs
    at the same height through the book, such as a banner under each slide.
    """
    found = dict(arabic={}, roman={}, chapter={})
    for line in page.lines:
        placed = line.edge or (re.sub(r"\d+", "#", line.text.casefold()).strip(), round(line.box[1] / 6)) in running
        if not placed or line.review:
            continue
        native = line.source == "native"
        core = DECORATION.sub("", line.text.strip()).strip("-–—|·•[]() ")
        if not core or len(core) > 90:
            continue
        if core.isascii() and core.isdecimal() and len(core) <= 4:
            found["arabic"][int(core)] = max(found["arabic"].get(int(core), 0), 2 if native else 1)
        elif native and ROMAN.fullmatch(core):
            found["roman"][roman_value(core)] = core
        elif native and (match := CHAPTER.fullmatch(core)):
            found["chapter"][match[1], int(match[2])] = core
        else:
            words = core.split()
            for word in dict.fromkeys((words[0], words[-1])):  # Ordered: a set's order changes from run to run.
                word = word.strip("|·•-–—,.")
                if word.isascii() and word.isdecimal() and len(word) <= 4:
                    found["arabic"].setdefault(int(word), 1)  # Weaker: it shares a line with other text.
    return found


def consistent_runs(values, total, ambiguous=None):
    """Accept the candidate whose distance from the page position matches nearby pages.

    When two candidates are equally supported nearby, the offset more pages of the book support wins. When
    that ties too, as on a footer printing two numbering sequences, the page is left unnumbered rather than
    guessed, and its number is added to ambiguous.
    """
    offsets = {number: {number - value for value in page} for number, page in values.items()}
    across = Counter(offset for page in offsets.values() for offset in page)
    accepted = {}
    for number, page in sorted(values.items()):
        ranked = []
        for value, strength in sorted(page.items()):
            offset = number - value
            support = sum(offset in offsets.get(other, ()) for other in range(number - WINDOW, number + WINDOW + 1)
                          if other != number)
            ranked.append(((support, strength if isinstance(strength, int) else 2, across[offset]), offset))
        ranked.sort(key=lambda item: item[0], reverse=True)
        (rank, offset), rest = ranked[0], ranked[1:]
        needed = 1 if total <= 6 or rank[1] == 2 else 2
        if rank[0] < needed:
            continue
        if rest and rest[0][0] == rank and rest[0][1] != offset:
            if ambiguous is not None:
                ambiguous.add(number)
            continue
        accepted[number] = offset
    return accepted  # page number -> offset


def fill(accepted, total, blocked):
    """Give unnumbered pages the number implied by the run around them.

    Returns {page number: (offset, distance to the nearest numbered page)}.
    """
    ordered = sorted(accepted)
    inferred = {}
    for number in range(1, total + 1) if ordered else ():
        if number in accepted or number in blocked:
            continue
        before = max((page for page in ordered if page < number), default=None)
        after = min((page for page in ordered if page > number), default=None)
        if before is not None and after is not None:
            if accepted[before] != accepted[after]:
                continue
            offset, distance = accepted[before], min(number - before, after - number)
        elif before is not None and number - before <= 3:
            offset, distance = accepted[before], number - before
        elif before is None and after is not None and after - number <= 3:
            # Only a few pages back: a long unnumbered stretch before the first folio is front matter or a
            # different scheme, and counting back across it would print numbers the book never shows.
            offset, distance = accepted[after], after - number
        else:
            continue
        if number - offset >= 1:
            inferred[number] = offset, distance
    return inferred


def resolve(pages, overrides=None, notes=None):
    """Return {page number: Label} and a one-line description of the numbering.

    Anything a reader should check, such as competing numbering sequences, is appended to notes.
    """
    total = len(pages)
    running = running_positions(pages)
    found = {page.number: candidates(page, running) for page in pages}
    tied = set()
    arabic = consistent_runs({n: f["arabic"] for n, f in found.items() if f["arabic"]}, total, tied)

    def flag(labels):
        if tied and notes is not None:
            shown = ", ".join(map(str, sorted(tied)[:12])) + (", ..." if len(tied) > 12 else "")
            unsure = sum(not labels[number].text or labels[number].status in {"pdf", "none", "duplicate"}
                         for number in tied)
            notes.append(f"two printed numbering sequences fit equally on {len(tied)} page"
                         f"{'s' if len(tied) != 1 else ''} (PDF pages {shown}); {unsure} of them are cited by their "
                         f"PDF page. Use --first-page to choose a sequence")
        return labels
    roman = consistent_runs({n: {value: 2 for value in f["roman"]} for n, f in found.items() if f["roman"]}, total)
    roman = {number: offset for number, offset in roman.items() if number not in arabic}
    upper = Counter(text.isupper() for f in found.values() for text in f["roman"].values()).most_common(1)
    upper = bool(upper and upper[0][0])

    labels = {number: Label(str(number - offset), "printed") for number, offset in arabic.items()}
    labels.update((number, Label(to_roman(number - offset, upper), "printed")) for number, offset in roman.items())
    arabic_inferred = fill(arabic, total, set(roman))
    roman_inferred = fill(roman, total, set(arabic))
    for number in arabic_inferred.keys() | roman_inferred.keys():
        offset, distance = arabic_inferred.get(number, (0, total + 1))
        roman_offset, roman_distance = roman_inferred.get(number, (0, total + 1))
        # A chapter opening between "xii" and "2" is page 1; a blank before "iii" is page ii.
        if roman_distance < distance:
            labels[number] = Label(to_roman(number - roman_offset, upper), "inferred")
        else:
            labels[number] = Label(str(number - offset), "inferred")

    # Chapter-and-page folios such as 2-1 or A-3 are their own evidence when neighbours continue the count.
    chapter = {n: f["chapter"] for n, f in found.items() if f["chapter"] and n not in arabic}
    for number, options in chapter.items():
        for (prefix, count), text in options.items():
            neighbours = ((number - 1, count - 1), (number + 1, count + 1))
            if any((prefix, value) in chapter.get(other, ()) for other, value in neighbours):
                labels[number] = Label(text.replace("–", "-").replace(" ", ""), "printed")

    # Labels stored in the PDF are authoritative when they do not contradict what is printed.
    embedded = {page.number: page.embedded.strip() for page in pages if page.embedded.strip()}
    if any(text != str(number) for number, text in embedded.items()):
        both = [number for number in embedded if number in labels and labels[number].status == "printed"]
        agree = sum(embedded[number].casefold() == labels[number].text.casefold() for number in both)
        if not both or agree >= .8 * len(both):
            for number, text in embedded.items():
                if number not in labels or labels[number].status == "inferred":
                    labels[number] = Label(text, "embedded")

    for number, text in (overrides or {}).items():
        labels[number] = Label(text, "printed")

    counts = Counter(label.text.casefold() for label in labels.values())
    for number, label in list(labels.items()):
        if counts[label.text.casefold()] > 1:
            labels[number] = Label(f"PDF {number}", "duplicate")
    usable = sum(label.status != "duplicate" for label in labels.values())
    if usable < .5 * total:
        # Mixing a few printed numbers with PDF positions would be harder to use than one consistent scheme.
        return flag({page.number: Label(str(page.number), "pdf") for page in pages}), "PDF page numbers"
    first = min(labels)
    for page in pages:
        if page.number not in labels:
            labels[page.number] = Label(f"PDF {page.number}" if page.number > first else "", "none")
    return flag(labels), "printed page numbers"
