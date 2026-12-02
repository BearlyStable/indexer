"""Build small PDFs that look like course books: headings, bold terms, code, footers with page numbers."""

import re

import pymupdf

FONTS = {"": "helv", "*": "hebo", "_": "heit", "`": "cour"}
LEFT, RIGHT = 72, 523


def pieces(text):
    """Split 'plain **bold** _italic_ `code`' into (marker, words) runs."""
    for part in re.split(r"(\*\*.+?\*\*|_.+?_|`.+?`)", text):
        if part.startswith("**"):
            yield "*", part[2:-2]
        elif part[:1] in {"_", "`"} and len(part) > 2:
            yield part[0], part[1:-1]
        elif part.strip():
            yield "", part


def paragraph(page, y, text, size=10):
    """Set one paragraph with word wrap, keeping each styled run in its own font. Returns the next y."""
    x = LEFT
    for marker, run in pieces(text):
        font = FONTS[marker]
        for word in run.split():
            width = pymupdf.get_text_length(word + " ", fontname=font, fontsize=size)
            if x + width > RIGHT and x > LEFT:
                x, y = LEFT, y + size * 1.25
            page.insert_text((x, y), word + " ", fontname=font, fontsize=size)
            x += width
    return y + size * 2.4


def make_book(path, pages, *, numbers=None, header=None, stamp=None, password=None):
    """Write a PDF. pages is a list of block lists; a block is ('h1'|'h2'|'p'|'code'|'toc', text).

    numbers gives the folio printed at the foot of each page, or None for a page without one.
    """
    with pymupdf.open() as document:
        for position, blocks in enumerate(pages):
            page = document.new_page()
            y = 96
            if header:
                page.insert_text((LEFT, 40), header, fontname="helv", fontsize=8)
            if stamp:
                page.insert_text((LEFT, 812), stamp, fontname="helv", fontsize=7)
            for kind, text in blocks:
                if kind == "h1":
                    page.insert_text((LEFT, y), text, fontname="helv", fontsize=19)
                    y += 34
                elif kind == "h2":
                    page.insert_text((LEFT, y), text, fontname="helv", fontsize=13)
                    y += 26
                elif kind == "code":
                    for line in text.splitlines():
                        page.insert_text((LEFT, y), line, fontname="cour", fontsize=10)
                        y += 12.5
                    y += 11.5
                elif kind == "toc":
                    for line in text.splitlines():
                        page.insert_text((LEFT, y), line, fontname="helv", fontsize=10)
                        y += 13
                    y += 11
                else:
                    y = paragraph(page, y, text)
            folio = numbers[position] if numbers else None
            if folio is not None:
                page.insert_text((290, 790), str(folio), fontname="helv", fontsize=9)
        options = {}
        if password:
            options = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password + "-owner")
        document.save(path, **options)


FILLER = ("Analysts review the available evidence before they decide what to do next, and they write down "
          "each step so that a colleague can repeat the work later without asking questions.")


def course_book():
    """Twelve pages: a cover, a contents page, then ten numbered pages about Windows authentication."""
    contents = "\n".join(f"Section {n} . . . . . . . . . . . . . . . . . . . . . . {n * 2}" for n in range(1, 13))
    pages = [
        [("h1", "Windows Authentication"), ("p", "Course book one.")],
        [("h1", "Contents"), ("toc", contents)],
        [("h1", "Kerberos Authentication"),
         ("p", "Kerberos issues tickets. A **golden ticket** is a forged ticket-granting ticket. " + FILLER),
         ("p", "The Security Account Manager (SAM) stores local password hashes. " + FILLER)],
        [("h2", "Ticket attacks"),
         ("p", "An attacker with the krbtgt hash can mint a **golden ticket** for any user. " + FILLER),
         ("p", "Successful logons are recorded as Event ID 4624 on the domain controller. " + FILLER)],
        [("h2", "Moving through the network"),
         ("p", "After the first foothold comes lateral movement. Defenders detect lateral movement by "
               "watching logons. Slow lateral movement is harder to see. " + FILLER),
         ("p", "File sharing listens on TCP port 445, the target of CVE-2017-0144. " + FILLER)],
        [("h2", "Scanning"), ("p", "Scan the subnet before anything else. " + FILLER),
         ("code", "$ nmap -sS 10.0.0.5\nStarting Nmap 7.94\n$ nmap -sV 10.0.0.5")],
        [("h2", "Reading the results"), ("p", "The following example shows a new list of hosts. " + FILLER),
         ("code", "$ nmap -p 445 10.0.0.0/24")],
        [("h2", "Password storage"),
         ("p", "The SAM is a registry hive. Offline tools read the SAM from a disk image. " + FILLER),
         ("p", "The following example shows a new list of accounts. " + FILLER)],
        [("h2", "Mimikatz"), ("p", "Mimikatz reads credentials from memory. Mimikatz can also forge tickets. "
                                   + FILLER)],
        [("h2", "Review"), ("p", "The following example shows a new list of questions. " + FILLER)],
        [("h2", "More review"), ("p", FILLER)],
        [("h2", "Last words"), ("p", "A defender once used pass the hash in a test. " + FILLER)],
    ]
    return pages, [None, None, *range(1, 11)]
