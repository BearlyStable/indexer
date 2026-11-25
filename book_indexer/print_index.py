"""Compact book-and-page references for text and Word study indexes."""

from collections import Counter, defaultdict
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


def useful(row, term_frequency, headings):
    role = row["role"]
    if row.get("pinned"):
        return True
    if row["needs_review"]:
        return False
    if "identifiers" in row["methods"].split(";") or "wordbooks" in row["methods"].split(";"):
        return True
    term = row["term"].strip()
    words = term.split()
    if (not words or len(words) > 7 or len(term) > 84 or not any(character.isalpha() for character in term)
            or LOW_SIGNAL.match(term) or term.casefold() in FILLER or "@" in term
            or re.fullmatch(r"[0-9a-f]{12,}", term, re.I)):
        return False
    if role in {"page keyword", "definition description"}:
        return False
    if role == "definition" and not (term in headings or EXPLICIT_DEFINITION.search(row["evidence"])):
        return False
    if role == "technical token" and term.isalnum() and term_frequency[term] < 2:
        return re.search(rf"\(\s*{re.escape(term)}\s*\)", row["evidence"]) is not None
    if role == "heading" and (term.endswith((".", "?", "!")) or re.search(r"[,;]\s", term)):
        return False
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
    try:
        with ZipFile(path) as archive:
            member = archive.getinfo("word/document.xml")
            if member.file_size > 16 * 1024 * 1024:
                raise ValueError("Reference index document is too large")
            root = ET.fromstring(archive.read(member))
    except (KeyError, ET.ParseError) as error:
        raise ValueError("Reference index is missing a readable Word document") from error
    for row in root.findall(".//{*}tr"):
        cells = row.findall("{*}tc")
        if len(cells) != 2:
            continue
        term, locators = ("".join(node.text or "" for node in cell.findall(".//{*}t")).strip() for cell in cells)
        if term and re.match(r"^\d+\s*[:(]", locators):
            yield term


def entries(rows, report, broad=False, preferred=None):
    numbers = book_numbers(report)
    labels = {
        Path(item["input"]).as_uri(): Counter(page["printed_label"].casefold() for page in item["pages"]
                                               if page["printed_label"])
        for item in report if "pages" in item
    }
    frequency = Counter(row["term"] for row in rows)
    headings = {row["term"] for row in rows if row["role"] == "heading"}
    grouped = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        if not broad and not useful(row, frequency, headings):
            continue
        if (not broad and preferred is not None and not row.get("pinned")
                and row["term"].casefold() not in preferred and row["role"] not in EXACT_LOOKUPS):
            continue
        source = row["page_uri"].split("#page=", 1)[0]
        number = numbers[source]
        physical = row["physical_page"]
        label = row["printed_label"]
        if (not label or row["label_status"] not in {"detected", "override"}
                or labels[source][label.casefold()] > 1):
            label = f"PDF {physical}"
        grouped[row["term"]][number][physical] = label
    for term, books in sorted(grouped.items(), key=lambda pair: (section(pair[0]), pair[0].casefold())):
        yield section(term), term, " ".join(
            f"{number}({', '.join(label for _, label in sorted(pages.items()))})"
            for number, pages in sorted(books.items())
        )


def write_text(stream, rows, books=()):
    if books:
        stream.write("Books\n")
        for number, alias in books:
            stream.write(f"{number} — {alias}\n")
        stream.write("\nPDF marks a physical page.\n\n")
    current = None
    for letter, term, references in rows:
        if letter != current:
            if current is not None:
                stream.write("\n")
            stream.write(f"{letter}\n")
            current = letter
        stream.write(f"{term}: {references}\n")


def element(parent, tag, **attrs):
    return ET.SubElement(parent, f"{{{W}}}{tag}", {f"{{{W}}}{key}": str(value) for key, value in attrs.items()})


def paragraph(parent, value, size=20, bold=False, keep=False):
    p = element(parent, "p")
    properties = element(p, "pPr")
    if keep:
        element(properties, "keepNext")
    element(properties, "spacing", after=55)
    if keep:
        element(properties, "outlineLvl", val=0)
    run = element(p, "r")
    style = element(run, "rPr")
    if bold:
        element(style, "b")
    element(style, "sz", val=size)
    element(run, "t").text = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", value)


def write_docx(path, rows, books=()):
    document = ET.Element(f"{{{W}}}document")
    body = element(document, "body")
    paragraph(body, "Index", 34, True)
    paragraph(body, "References use book number (page). PDF marks a physical page.", 18)
    for number, alias in books:
        paragraph(body, f"{number} — {alias}", 18)
    current = None
    for letter, term, references in rows:
        if letter != current:
            paragraph(body, letter, 28, True, True)
            current = letter
            table = element(body, "tbl")
            properties = element(table, "tblPr")
            element(properties, "tblW", w=9600, type="dxa")
            borders = element(properties, "tblBorders")
            element(borders, "insideH", val="single", sz=4, color="E1E6EB")
            grid = element(table, "tblGrid")
            for width in (5750, 3850):
                element(grid, "gridCol", w=width)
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
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""")
        archive.writestr("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""")
        archive.writestr("word/document.xml", ET.tostring(document, encoding="utf-8", xml_declaration=True))
