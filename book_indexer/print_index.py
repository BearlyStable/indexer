"""Compact book-and-page references for text and Word study indexes."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
from operator import attrgetter, itemgetter
from pathlib import Path
import re
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


VOLUME = re.compile(r"\b(workbook|book)\s*([1-9]\d*)(?=$|[ _.-])", re.I)
FILLER = frozenset("""
activity area book chapter click conclusion continued contents example exercise figure follow following
introduction lab lecture lesson note overview page process review section slide step summary table
target test tool usage use user value window work workbook
""".split())
LOW_SIGNAL = re.compile(r"^(?:this|these|those|you|your|we|our|see|click|follow|use|run|open|here|then)\b", re.I)
EXPLICIT_DEFINITION = re.compile(r"\b(?:means|refers to|denotes|is (?:defined as|called|known as|referred to as))\b", re.I)
EXACT_LOOKUPS = {"event ID", "sid", "cve", "mitre technique", "port", "http status"}
SUBSTANTIVE_ROLES = {"definition", "default", "comparison", "acronym expansion", "heading", "image label", "scan label"}
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ET.register_namespace("w", W)


def book_numbers(report):
    numbered, unspecified = {}, []
    used = set()
    for item in report:
        if "volume" not in item:
            continue
        path = Path(item["input"])
        key = path.as_uri()
        alias = item["volume"]
        match = VOLUME.search(path.stem) or VOLUME.search(alias)
        if alias.isascii() and alias.isdecimal() and int(alias) > 0:
            number = int(alias)
        elif match:
            number = int(match[2]) + (6 if match[1].casefold() == "workbook" else 0)
        else:
            number = 0
        if number and number not in used:
            numbered[key] = number
            used.add(number)
        else:
            unspecified.append(key)
    next_book = 1
    for key in unspecified:
        while next_book in used:
            next_book += 1
        numbered[key] = next_book
        used.add(next_book)
    return numbered


def useful(row, term_frequency, headings, preferred):
    role = row["role"]
    if row.get("pinned"):
        return True
    if row["needs_review"]:
        return False
    methods = row["methods"].split(";")
    if role in EXACT_LOOKUPS:
        return True
    term = row["term"].strip()
    words = term.split()
    if (not words or len(words) > 7 or len(term) > 84 or not any(character.isalpha() for character in term)
            or LOW_SIGNAL.match(term) or term.casefold() in FILLER or "@" in term
            or re.fullmatch(r"[0-9a-f]{12,}", term, re.I)):
        return False
    if role == "definition description":
        return False
    if role in {"page keyword", "semantic page keyword"}:
        return preferred is not None and term.casefold() in preferred
    if role == "definition" and not (term in headings or EXPLICIT_DEFINITION.search(row["evidence"])):
        return False
    if role == "technical token" and term.isalnum() and term_frequency[term] < 2:
        token = re.escape(term)
        if re.search(rf"\(\s*{token}\s*\)", row["evidence"]):
            return True
        # A one-off alphanumeric code can be a lookup target when the text explicitly labels it.
        return any(c.isdigit() for c in term) and re.search(
            rf"\b(?:code|identifier)(?:\s*[:=]\s*|\s+){token}(?![\w-]|\.\w)", row["evidence"], re.I
        ) is not None
    if role == "heading" and (term.endswith((".", "?", "!")) or re.search(r"[,;]\s", term)):
        return False
    if preferred is not None and term.casefold() not in preferred and role not in SUBSTANTIVE_ROLES:
        return "identifiers" in methods
    return True


def section(term):
    symbol = unicodedata.normalize("NFKD", term.strip().upper())[:1]
    return symbol if symbol.isascii() and symbol.isalpha() else "#"


def reference_terms(path):
    """Read headings from a two-column Word index or pdf2index-style text."""
    if path.suffix.casefold() == ".txt":
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"^(.+?):\s+\d+\(", line)
            if match:
                yield match[1].strip()
        return
    if path.suffix.casefold() != ".docx":
        raise ValueError("Reference index must be a .docx or .txt file")
    for term, _ in word_index_entries(path):
        yield term


def word_index_entries(path):
    try:
        with ZipFile(path) as archive:
            member = archive.getinfo("word/document.xml")
            if member.file_size > 16 * 1024 * 1024:
                raise ValueError("Reference index document is too large")
            root = ET.fromstring(archive.read(member))
    except (KeyError, ET.ParseError) as error:
        raise ValueError("Reference index is missing a readable Word document") from error
    tables = root.findall(".//{*}tr")
    if not tables:
        for para in root.findall(".//{*}p"):
            value = "".join(node.text or "" for node in para.findall(".//{*}t"))
            match = re.match(r"^(.+?):\s+(\d+\(.*)$", value)
            if match:
                yield match[1].strip(), match[2]
        return
    for row in tables:
        cells = row.findall("{*}tc")
        if len(cells) != 2:
            continue
        term, locators = ("".join(node.text or "" for node in cell.findall(".//{*}t")).strip() for cell in cells)
        if term and re.match(r"^\d+\s*[:(]", locators):
            yield term, locators


def focused_rows(rows, preferred):
    frequency = Counter(row["term"] for row in rows)
    headings = {row["term"] for row in rows if "heading" in row.get("roles", row["role"]).split(";")}
    selected = [row for row in rows if useful(row, frequency, headings, preferred)]
    explained = {
        row["term"] for row in selected if row["role"] in {"definition", "default", "comparison"}
    }
    for row in selected:
        passing = row["role"] in {"technical term", "technical token", "page keyword"}
        if row.get("pinned") or row["term"] not in explained or not passing:
            yield row


@dataclass(frozen=True)
class PrintPage:
    book: int
    volume: str
    physical_page: int
    label: str
    bold: bool


@dataclass
class PrintIndex:
    books: list[tuple[int, str]]
    headings: dict[str, list[PrintPage]]

    def rows(self):
        for term, pages in self.headings.items():
            yield section(term), term, list(reference_runs(pages))

    def page_map(self):
        """Keep physical identities in exactly the order seen on paper."""
        return {term: [dict(volume=page.volume, physical_page=page.physical_page, bold=page.bold) for page in pages]
                for term, pages in self.headings.items()}


def paper_label(page, label_counts):
    label = page["printed_label"]
    if label and page["label_status"] in {"detected", "override"} and label_counts[label.casefold()] == 1:
        return label
    return f"PDF {page['physical_page']}"


def reference_runs(pages):
    fragments = []
    for book, group in groupby(pages, attrgetter("book")):
        fragments.append((f"{' ' if fragments else ''}{book}(", False))
        for index, page in enumerate(group):
            if index:
                fragments.append((", ", False))
            fragments.append((page.label, page.bold))
        fragments.append((")", False))
    for bold, run in groupby(fragments, itemgetter(1)):
        yield "".join(text for text, _ in run), bold


def build_print_index(rows, report, broad=False, preferred=None):
    """Select and order the already merged, one-row-per-heading-and-page evidence."""
    numbers = book_numbers(report)
    books = []
    labels = {}
    for item in report:
        if "pages" in item:
            uri = Path(item["input"]).as_uri()
            books.append((numbers[uri], item["volume"]))
            labels[uri] = Counter(page["printed_label"].casefold() for page in item["pages"] if page["printed_label"])

    grouped = defaultdict(list)
    for row in rows if broad else focused_rows(rows, preferred):
        grouped[row["term"]].append(row)

    headings = {}
    for term in sorted(grouped, key=lambda term: (section(term), term.casefold())):
        pages = []
        evidence = grouped[term]
        pinned = any(row.get("pinned") for row in evidence)
        scores = {row["score"] for row in evidence}
        best = max(scores) if len(scores) > 1 else None
        for row in evidence:
            uri = row["page_uri"].partition("#page=")[0]
            label = paper_label(row, labels[uri])
            bold = bool(row.get("pinned")) if pinned else row["score"] == best
            pages.append(PrintPage(numbers[uri], row["volume"], row["physical_page"], label, bold))
        headings[term] = sorted(pages, key=attrgetter("book", "physical_page"))
    return PrintIndex(sorted(books), headings)


def write_text(stream, index):
    if index.books:
        stream.write("Books\n")
        for number, alias in index.books:
            stream.write(f"{number} — {alias}\n")
        stream.write("\nPDF marks a physical page.\n\n")
    current = None
    for letter, term, runs in index.rows():
        if letter != current:
            if current is not None:
                stream.write("\n")
            stream.write(f"{letter}\n")
            current = letter
        stream.write(f"{term}: {''.join(text for text, _ in runs)}\n")


def element(parent, tag, **attrs):
    return ET.SubElement(parent, f"{{{W}}}{tag}", {f"{{{W}}}{key}": str(value) for key, value in attrs.items()})


def paragraph(parent, value, size=20, bold=False, keep_next=False, after=55):
    p = element(parent, "p")
    properties = element(p, "pPr")
    if keep_next:
        element(properties, "keepNext")
    element(properties, "spacing", after=after)
    runs = [(value, bold)] if isinstance(value, str) else value
    for text, emphasis in runs:
        run = element(p, "r")
        style = element(run, "rPr")
        if emphasis:
            element(style, "b")
        element(style, "sz", val=size)
        node = element(run, "t")
        node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        node.text = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)
    return p


def write_docx(path, index):
    document = ET.Element(f"{{{W}}}document")
    body = element(document, "body")
    paragraph(body, "Index", 34, True)
    paragraph(body, "References use book number (page). PDF marks a physical page.", 18)
    paragraph(body, "Bold pages are preferred starting points.", 18)
    for number, alias in index.books:
        paragraph(body, f"{number} — {alias}", 18)
    current = None
    for letter, term, references in index.rows():
        if letter != current:
            if current is not None:
                # Word merges adjacent tables unless a paragraph separates them.
                paragraph(body, "", size=2)
            current = letter
            table = element(body, "tbl")
            properties = element(table, "tblPr")
            element(properties, "tblW", w=9600, type="dxa")
            borders = element(properties, "tblBorders")
            element(borders, "insideH", val="single", sz=4, color="E1E6EB")
            grid = element(table, "tblGrid")
            for width in (5750, 3850):
                element(grid, "gridCol", w=width)
            header = element(table, "tr")
            element(element(header, "trPr"), "tblHeader")
            cell = element(header, "tc")
            element(element(cell, "tcPr"), "gridSpan", val=2)
            paragraph(cell, letter, 28, bold=True, keep_next=True)
        row = element(table, "tr")
        element(element(row, "trPr"), "cantSplit")
        for text, width in ((term, 5750), (references, 3850)):
            cell = element(row, "tc")
            element(element(cell, "tcPr"), "tcW", w=width, type="dxa")
            paragraph(cell, text)
    section_properties = element(body, "sectPr")
    element(section_properties, "pgSz", w=11906, h=16838)
    element(section_properties, "pgMar", top=900, bottom=900, left=1100, right=1100,
            header=450, footer=450, gutter=0)
    package_docx(path, document)


def write_columns_docx(path, index, title):
    document = ET.Element(f"{{{W}}}document")
    body = element(document, "body")
    paragraph(body, title, 30, bold=True, keep_next=True)
    paragraph(body, "Bold page numbers mark preferred starting points. PDF marks a physical page.", 18)
    for number, alias in index.books:
        paragraph(body, f"{number} — {alias}", 18, after=0)
    previous = None
    for letter, term, references in index.rows():
        if letter != previous:
            paragraph(body, letter, 24, bold=True, keep_next=True)
            previous = letter
        paragraph(body, [(term + ": ", True), *references], 18, after=20)

    section_properties = element(body, "sectPr")
    relationship_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    reference = element(section_properties, "footerReference", type="default")
    reference.set(f"{{{relationship_ns}}}id", "rIdFooter")
    element(section_properties, "pgSz", w=11906, h=16838)
    element(section_properties, "pgMar", top=700, bottom=800, left=700, right=700, header=350, footer=350, gutter=0)
    element(section_properties, "cols", num=2, space=350)
    footer = ET.Element(f"{{{W}}}ftr")
    line = paragraph(footer, title + "   ·   ", 16)
    field = element(line, "fldSimple", instr="PAGE")
    element(element(field, "r"), "t").text = "1"
    package_docx(path, document, footer)


def package_docx(path, document, footer=None):
    footer_type = ('<Override PartName="/word/footer1.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
                   if footer is not None else "")
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", f"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
{footer_type}</Types>""")
        archive.writestr("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""")
        archive.writestr("word/document.xml", ET.tostring(document, encoding="utf-8", xml_declaration=True))
        if footer is not None:
            archive.writestr("word/footer1.xml", ET.tostring(footer, encoding="utf-8", xml_declaration=True))
            archive.writestr("word/_rels/document.xml.rels",
                             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                             '<Relationship Id="rIdFooter" Type="http://schemas.openxmlformats.org/'
                             'officeDocument/2006/relationships/footer" Target="footer1.xml"/></Relationships>')
