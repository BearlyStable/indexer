"""The index as a Word document, to edit before printing."""

import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from .files import atomic_write
from .listing import indexed_books, key_title, legend, reference_parts, rows

PAPER = {"a4": (11906, 16838), "letter": (12240, 15840)}  # Word measures in twentieths of a point.
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ET.register_namespace("w", W)


def element(parent, tag, **attributes):
    return ET.SubElement(parent, f"{{{W}}}{tag}", {f"{{{W}}}{key}": str(value) for key, value in attributes.items()})


def paragraph(parent, runs, size=18, *, keep_next=False, keep_lines=False, page_break=False, after=20, hanging=0,
              left=0):
    """Add a paragraph. runs is a string or [(text, bold), ...]; size is in half-points."""
    node = element(parent, "p")
    properties = element(node, "pPr")
    if keep_next:
        element(properties, "keepNext")
    if keep_lines:
        element(properties, "keepLines")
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
        content.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)
    return node


RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def section(parent, paper, columns):
    """Section properties: the page, its margins and columns. Every section but the first starts continuously,
    which also makes Word balance the columns of the section before it.
    """
    layout = element(parent, "sectPr")
    element(layout, "footerReference", type="default").set(f"{{{RELATIONSHIPS}}}id", "rIdFooter")
    element(layout, "type", val="continuous")
    width, height = PAPER[paper]
    element(layout, "pgSz", w=width, h=height)
    element(layout, "pgMar", top=700, bottom=800, left=700, right=700, header=350, footer=350, gutter=0)
    element(layout, "cols", num=columns, space=350)
    return layout


def end_section(node, paper, columns):
    """End a section at this paragraph."""
    section(node.find(f"{{{W}}}pPr"), paper, columns)


SHORT_FAMILY = 8  # Entries a family may have and still be kept on one column; Word splits longer chains anywhere.


def keep_with_next(entries):
    """For each (entry, shown, nested): whether Word keeps it on the column of the entry after it.

    A short family is kept whole. A longer one keeps its heading with its first member only, because a chain
    longer than a column makes Word break it at any line, even inside an entry.
    """
    keep = [False] * len(entries)
    start = 0
    while start < len(entries):
        end = start + 1
        while end < len(entries) and entries[end][2]:
            end += 1
        if end - start > 1:
            last = end - 1 if end - start <= SHORT_FAMILY else start + 1
            for position in range(start, last):
                keep[position] = True
        start = end
    return keep


def write_docx(path, index, title, *, paper="a4", columns=2, font_size=9.0, letter_pages=False):
    """The title and key across the page, then the index in columns.

    An entry is kept on one column, a heading stays with its first sub-heading, a letter with its first entry,
    and the columns of the last page (with letter_pages, of each letter's last page) are balanced.
    """
    single = len(indexed_books(index)) <= 1
    size = round(font_size * 2)
    document = ET.Element(f"{{{W}}}document")
    body = element(document, "body")
    last = paragraph(body, [(title, True)], size + 14, keep_next=True, after=80)
    for line in legend(index):
        last = paragraph(body, line, size)
    if not single:
        for book in indexed_books(index):
            last = paragraph(body, [(str(book.number), True), (f" — {key_title(index, book)}", False)], size)
    end_section(last, paper, 1)
    letters = list(rows(index))
    for position, (letter, entries) in enumerate(letters):
        last = paragraph(body, [(letter, True)], size + 6, keep_next=True,
                         page_break=letter_pages and position > 0, after=40)
        for number, (entry, shown, nested), keep in zip(range(len(entries)), entries, keep_with_next(entries)):
            last = paragraph(body, [(shown + "  ", True), *reference_parts(entry, single)], size, keep_lines=True,
                             keep_next=keep, hanging=140, left=280 if nested else 0)
        if letter_pages or position == len(letters) - 1:
            end_section(last, paper, columns)
    paragraph(body, "", 2, after=0)
    section(body, paper, 1)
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
