"""Build an index from a set of books: read, number the pages, gather evidence, choose entries."""

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
import re
import sqlite3

from .extract import LockedPDF, read_book
from .labels import ROMAN, Label, resolve
from .layout import Unit, content_lines, is_listing, page_title, units
from .ordering import section, sort_key
from .terms import (E_AI, E_BOLD, E_CODE, E_COMMAND, E_DEFINED, E_EXACT, E_HEAD, E_ITALIC, E_ITEM, E_PAGE, E_TITLE,
                    E_USER, Harvest, LEVELS, PageEvidence, TIERS, phrase_key)
from .words import CMDLET_VERBS

PRIMARY = E_TITLE | E_PAGE | E_DEFINED | E_BOLD | E_AI

CMDLET = re.compile(r"([A-Z][a-z]+(?:From|To)?)-([A-Za-z][A-Za-z0-9]{7,})")


@dataclass
class BuildOptions:
    detail: str = "standard"
    budget: int = 0  # Fit the printed index into this many pages: build every tier and rank the headings.
    refs: int = 0  # Most pages a heading cites; 0 takes the number its detail level uses.
    clean: bool = True
    ocr: object = None
    cache: object = None
    terms: list = field(default_factory=list)  # Headings to include whenever the books mention them.
    ignore: list = field(default_factory=list)  # Headings never to print.
    titles: dict = field(default_factory=dict)  # path -> name shown in the book key
    first_page: dict = field(default_factory=dict)  # book number (or 0 for all) -> PDF page printed as page 1
    skip_pages: dict = field(default_factory=dict)  # path -> PDF page numbers to leave out
    passwords: list = field(default_factory=list)
    prompt: bool = True
    suggest: object = None  # Optional callable(page text) -> list of headings, e.g. a language model.
    progress: object = None  # Optional callable(message).


@dataclass(frozen=True)
class Ref:
    book: int
    pdf_page: int
    label: str
    primary: bool


@dataclass
class Entry:
    term: str
    kind: str  # term, code, acronym, or the kind of exact identifier
    refs: list
    why: str = ""  # The evidence that earned the heading.
    tier: int = 0  # 0, 1 or 2: the lowest detail level (compact, standard, full) that keeps it.
    protected: bool = False  # Listed by the reader, suggested by a model or an exact lookup: a budget never cuts it.


@dataclass
class BookInfo:
    number: int
    title: str
    path: Path
    pages: int = 0
    indexed: int = 0
    numbering: str = ""
    labelled: int = 0
    skipped: list = field(default_factory=list)  # (PDF page, reason)
    status: str = "indexed"
    locked: bool = False  # Read with a password.
    notes: list = field(default_factory=list)
    titles: dict = field(default_factory=dict)  # PDF page -> page title
    labels: dict = field(default_factory=dict)  # PDF page -> printed label
    text: dict = field(default_factory=dict)  # PDF page -> page text, for full-text search


@dataclass
class Index:
    books: list
    entries: list
    detail: str = "standard"
    left_out: list = field(default_factory=list)  # Headings a page budget cut, strongest first.
    page_limit: int = 0  # Pages asked for, and pages the printed index takes, when a page budget was set.
    pages_used: int = 0
    missing: list = field(default_factory=list)  # Inputs on the command line that matched no PDF.

    @property
    def complete(self):
        """True when every input was found and every book was read in full."""
        return not self.missing and all(book.status == "indexed" for book in self.books)

    @property
    def references(self):
        return sum(len(entry.refs) for entry in self.entries)


def numbering_from(first, pages):
    labels = {}
    for page in pages:
        number = page.number - first + 1
        labels[page.number] = Label(str(number), "printed") if number >= 1 else Label("", "none")
    return labels, "PDF page numbers" if first == 1 else f"page 1 is PDF page {first}"


def choose_pages(term, cap):
    """Rank the pages that mention a term and keep the ones worth turning to."""
    scored = []
    firsts = {}
    pages = term.pages
    if term.kind == "code":
        # "make" and "find" are also plain words. Cite the pages that type them, not the ones that say them.
        typed = E_CODE | E_COMMAND | E_HEAD | E_BOLD | E_DEFINED | E_AI
        pages = {page: record for page, record in pages.items() if record.bits & typed} or pages
    for book, page in pages:
        firsts[book] = min(firsts.get(book, page), page)
    for (book, page), record in pages.items():
        count, bits = record.count, record.bits
        score = .6 * min(count, 6)
        if bits & E_PAGE:
            score += 7
        elif bits & E_TITLE:
            score += 5
        elif bits & E_HEAD:
            score += 3
        if bits & (E_DEFINED | E_AI):
            score += 4
        if bits & E_BOLD:
            score += 3
        if bits & (E_ITALIC | E_ITEM):
            score += 1
        if bits & E_COMMAND:
            score += 1.5
        elif bits & E_CODE and term.kind == "code":
            score += 1
        if firsts[book] == page:
            score += 1  # Authors introduce a term where they first use it.
        scored.append((score, book, page, bits, count))
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    if len(scored) > cap and not term.bits & (E_USER | E_EXACT):
        strong = [item for item in scored if item[3] & PRIMARY][:cap * 2]
        rest = [item for item in scored if not item[3] & PRIMARY]
        scored = strong + rest[:max(cap - len(strong), 0)]
        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    primary = set()
    if len(scored) > 1:
        leaders = [item for item in scored if item[3] & PRIMARY][:3]
        if leaders and len(leaders) < len(scored):
            primary = {(item[1], item[2]) for item in leaders}
        elif not leaders and len(scored) >= 4 and scored[0][4] >= 3 and scored[0][0] >= 1.5 * scored[1][0]:
            primary = {(scored[0][1], scored[0][2])}
    return sorted((book, page, (book, page) in primary) for _, book, page, _, _ in scored)


def bare_cmdlet(heading):
    """The name after the verb of a cmdlet heading, when it is a distinctive CamelCase name; else ''."""
    match = CMDLET.fullmatch(heading)
    if match and match[1] in CMDLET_VERBS and re.search(r"[a-z0-9][A-Z]|[A-Z]{2,}[a-z]", match[2]):
        return match[2]
    return ""


def display(term):
    """The spelling readers will look for: the book's own most common form."""
    if not term.surfaces:
        return term.key
    best = max(term.surfaces.items(), key=lambda item: (item[1], item[0].islower(), item[0]))[0]
    return best.strip(" .,;:")


def make_entries(terms, labels, cap, tiers=None):
    by_key = {term.key: term for term in terms}
    tiers = tiers or {}
    entries = {}

    def add(heading, term, kind, pages):
        refs = [Ref(book, page, labels[book][page].text, primary) for book, page, primary in pages
                if labels[book][page].text]
        if not refs or not heading:
            return
        known = entries.get(heading.casefold())
        tier = tiers.get(term.key, 0)
        # Words the reader listed or a model suggested, and exact lookups the books discuss, are not budget cuts.
        protected = bool(term.bits & (E_USER | E_AI)) or (term.reason == "exact identifier" and tier < len(TIERS) - 1)
        if known is None:
            entries[heading.casefold()] = Entry(heading, kind, refs, term.reason, tier, protected)
        else:
            known.tier = min(known.tier, tier)
            known.protected = known.protected or protected
            merged = {(ref.book, ref.pdf_page): ref for ref in known.refs}
            for ref in refs:
                previous = merged.get((ref.book, ref.pdf_page))
                merged[ref.book, ref.pdf_page] = ref if previous is None or ref.primary else previous
            known.refs = sorted(merged.values(), key=lambda ref: (ref.book, ref.pdf_page))

    paired = set()  # Long forms printed beside their abbreviation.
    for term in terms:
        if not term.expansion:
            continue
        # "IDS (intrusion detection system)" and "intrusion detection system (IDS)" lead to the same pages,
        # so neither lookup needs a second hop.
        name = display(term)
        long_term = by_key.get(phrase_key(term.expansion))
        if long_term is not None and long_term is not term:
            for page, record in long_term.pages.items():
                mine = term.pages.setdefault(page, PageEvidence())
                mine.count += record.count
                mine.bits |= record.bits
            paired.add(long_term.key)
        pages = choose_pages(term, cap)
        add(f"{name} ({term.expansion})", term, "acronym", pages)
        add(f"{term.expansion} ({name})", term, "acronym", pages)
    for term in terms:
        if not term.expansion and term.key not in paired:
            heading, pages = display(term), choose_pages(term, cap)
            add(heading, term, term.kind, pages)
            add(bare_cmdlet(heading), term, term.kind, pages)
    return sorted(entries.values(), key=lambda entry: (section(entry.term) != "#", sort_key(entry.term)))


def read_books(paths, options, say):
    """Read each file in order. Returns [(book, info)] for the readable ones and every BookInfo."""
    books, infos = [], []
    for number, path in enumerate(paths, 1):
        path = Path(path)
        info = BookInfo(number, options.titles.get(path, path.stem), path)
        infos.append(info)
        say(f"Reading book {number}: {path.name}")
        try:
            book = read_book(path, number, info.title, options.passwords, clean=options.clean, ocr=options.ocr,
                             cache=options.cache, prompt=options.prompt)
        except LockedPDF as error:
            info.status = "locked"
            info.notes.append(str(error))
            continue
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
            info.status = "failed"
            info.notes.append(str(error))
            continue
        info.pages = len(book.pages)
        info.locked = book.locked
        failed = [page.number for page in book.pages if page.ocr_errors]
        if failed:
            # The native text of these pages is still indexed, but the build is not complete.
            info.status = "partial"
            shown = ", ".join(map(str, failed[:12])) + (", ..." if len(failed) > 12 else "")
            info.notes.append(f"OCR failed on {len(failed)} page{'s' if len(failed) != 1 else ''} (PDF pages {shown}); "
                              f"only their selectable text was indexed")
        if book.cleaning.get("overlays") or book.cleaning.get("annotations"):
            info.notes.append(f"left license overlays on {book.cleaning.get('overlays', 0)} pages out of the index")
        blank = sum(not page.lines for page in book.pages)
        if not options.ocr and blank > max(3, len(book.pages) // 10):
            info.notes.append(f"{blank} pages have no selectable text; if they are scans, add --ocr")
        books.append((book, info))
    return books, infos


def harvest_pages(books, options):
    """Number the pages, skip the ones that are not content, and feed the rest to a Harvest.

    Returns (harvest, labels, page_texts): labels maps book number to its page labels.
    """
    vocabulary = set()
    for book, _ in books:
        for page in book.pages:
            for line in page.lines:
                vocabulary.update(re.findall(r"[a-z]{4,}", line.text.casefold()))

    harvest = Harvest(options.detail, options.terms, options.ignore)
    labels = {}
    page_texts = []
    for book, info in books:
        first = options.first_page.get(book.number, options.first_page.get(0))
        if first:
            book_labels, info.numbering = numbering_from(first, book.pages)
        else:
            book_labels, info.numbering = resolve(book.pages, notes=info.notes)
        labels[book.number] = book_labels
        info.labelled = sum(label.status in {"printed", "inferred", "embedded"} for label in book_labels.values())
        info.labels = {number: label.text for number, label in book_labels.items()}
        skip = options.skip_pages.get(book.path, ())
        outline = defaultdict(list)
        for level, title, target in book.outline:
            outline[target].append(Unit(title, bytearray(len(title)), heading=2 if level <= 2 else 1))
        for page, lines in content_lines(book, book_labels, options.terms):
            unnumbered = not book_labels[page.number].text
            if page.number in skip:
                info.skipped.append((page.number, "left out on request"))
            elif unnumbered and not options.terms:
                info.skipped.append((page.number, "before the first numbered page"))
            elif is_listing(lines):
                info.skipped.append((page.number, "table of contents or index"))
            elif unnumbered:
                # Before the first printed number, such as a cover or a course overview. The page is searched
                # only for the reader's own terms, and cited by its PDF position.
                book_labels[page.number] = Label(f"PDF {page.number}", "none")
                info.labels[page.number] = book_labels[page.number].text
                info.skipped.append((page.number, "before the first numbered page, searched only for your terms"))
                harvest.add_page((book.number, page.number), units(lines, book.body_size, vocabulary), lines,
                                 unnumbered=True)
            else:
                page_units = units(lines, book.body_size, vocabulary)
                info.titles[page.number] = page_title(page_units)
                text = "\n".join(unit.text for unit in page_units)
                info.text[page.number] = text
                page_units.extend(outline.get(page.number, ()))
                label = book_labels[page.number]
                front = label.status != "pdf" and bool(ROMAN.fullmatch(label.text))
                harvest.add_page((book.number, page.number), page_units, lines, front)
                page_texts.append(((book.number, page.number), text))
                info.indexed += 1
    return harvest, labels, page_texts


def build_index(paths, options=None):
    """Read the books in the given order and return their combined Index."""
    options = options or BuildOptions()
    say = options.progress or (lambda message: None)
    books, infos = read_books(paths, options, say)
    harvest, labels, page_texts = harvest_pages(books, options)

    if options.suggest:
        for done, (page_id, text) in enumerate(page_texts, 1):
            suggestions = options.suggest(text)
            if suggestions:
                harvest.suggest(page_id, suggestions)
            if done % 25 == 0:
                say(f"Model suggestions: {done}/{len(page_texts)} pages")

    # A folio such as "A-1" or "ES-2" printed in a header is not a subject.
    harvest.ignored_terms.extend({label.text for book_labels in labels.values() for label in book_labels.values()
                                  if re.fullmatch(r"[A-Za-z]{1,3}[-.]\d+", label.text)})
    say("Choosing index entries")
    if options.budget:
        # Every tier is kept, each heading tagged with the weakest detail level that still keeps it. The page
        # budget then cuts from the weak end. Pages per heading follow the middle level.
        ranked = harvest.select_tiers()
        entries = make_entries([term for term, _ in ranked], labels, options.refs or LEVELS["standard"]["cap"],
                               {term.key: tier for term, tier in ranked})
        return Index(infos, entries, "budget")
    entries = make_entries(harvest.select(), labels, options.refs or LEVELS[options.detail]["cap"])
    return Index(infos, entries, options.detail)
