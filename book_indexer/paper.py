"""Assemble a paper edition from a completed build and a reader's saved subject index."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .candidates import STOP
from .evaluate import key, legacy_references, page_key
from .paper_pdf import write_paper_pdf
from .print_index import (FILLER, LOW_SIGNAL, PrintIndex, PrintPage, book_numbers, paper_label, section,
                          word_index_entries, write_columns_docx, write_text)


def confirmed_word_citations(path, books, locations, search_pages):
    """Check publisher's book:label ranges against this edition's labels and page text."""
    by_label = defaultdict(dict)
    for (alias, physical), label in locations.items():
        if label.isascii() and label.isdecimal() and str(int(label)) == label:
            by_label[books[alias]][int(label)] = (alias, physical)
    texts = {(p["volume"], p["physical_page"]): key(p["text"]) for p in search_pages}
    confirmed = defaultdict(set)
    counts = Counter()
    found_entries = False
    for term, locators in word_index_entries(path):
        found_entries = True
        forms = [term]
        expansion = re.fullmatch(r"(.+?)\s+\(([A-Z][A-Z0-9-]{1,9})\)", term)
        if expansion:
            forms.extend(expansion.groups())
        pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(key(f)) for f in forms) + r")(?!\w)")
        for group in locators.split(","):
            match = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)(?:\s*[-–—]\s*(\d+))?\s*", group)
            if not match:
                counts["unreadable_groups"] += 1
                continue
            book, first, last = int(match[1]), int(match[2]), int(match[3] or match[2])
            labels = by_label.get(book, {})
            if last < first:
                counts["unreadable_groups"] += 1
                continue
            # Iterate real labels, so even a malformed range cannot allocate unbounded pages.
            found = [page for label, page in labels.items() if first <= label <= last]
            counts["unmapped"] += last - first + 1 - len(found)
            for page in found:
                if pattern.search(texts.get(page, "")):
                    confirmed[term].add(page)
                else:
                    counts["unconfirmed"] += 1
    if not found_entries:
        raise ValueError("No subject and locator rows were found in the supplied Word index.")
    return confirmed, dict(counts)


def supplemental_subjects(references, missing, known):
    frequency = Counter(key(r["term"]) for r in references if not r["needs_review"])
    candidates = defaultdict(list)
    for row in references:
        page = page_key(row)
        if page not in missing or row["needs_review"]:
            continue
        term = key(row["term"])
        words = term.split()
        if (not words or len(words) > 5 or len(term) > 80 or not any(c.isalpha() for c in term)
                or term in FILLER or term in STOP or LOW_SIGNAL.match(term)):
            continue
        structural = row["role"] in {"technical term", "heading", "caption"}
        recurring = row["role"] == "page keyword" and len(words) >= 2 and frequency[term] >= 2
        if term in known or structural or recurring:
            priority = (term not in known, not structural, -row["score"], frequency[term], term)
            candidates[page].append((priority, row["term"]))
    for page, choices in candidates.items():
        for _, heading in sorted(choices)[:2]:
            yield heading, page


def paper_edition(build_dir, output_dir, title, legacy=None, mappings=None, locator_mode="printed",
                  word_index=None, cover_pages=False):
    report_path = build_dir / "build-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))["inputs"]
    source_path = build_dir / "index.json"
    data = json.loads(source_path.read_text(encoding="utf-8"))
    if "print_headings" not in data:
        raise ValueError("Rebuild with the current indexer to record the selected print headings.")
    issues = [dict(input=item["input"], status=item["status"]) for item in report
              if item["status"] not in {"indexed", "duplicate path"}]

    numbers = book_numbers(report)
    books = {}
    locations = {}
    for item in report:
        if "pages" not in item:
            continue
        alias = item["volume"]
        if alias in books:
            raise ValueError("Use unique collection aliases so the paper citations identify their books.")
        number = numbers[Path(item["input"]).as_uri()]
        books[alias] = number
        counts = Counter(p["printed_label"].casefold() for p in item["pages"] if p["printed_label"])
        for page in item["pages"]:
            locations[alias, page["physical_page"]] = paper_label(page, counts)

    # Keep the familiar spelling and every resolved citation from the saved index.
    names = {}
    citations = defaultdict(dict)
    unresolved = legacy_count = 0
    if legacy is not None:
        mappings = mappings or [f"{number}={alias}" for alias, number in books.items()]
        converted = legacy_references(legacy, report_path, mappings, locator_mode)
        if not converted["headings"]:
            raise ValueError("No headings with pdf2index locators found in the saved index.")
        unresolved = converted["unresolved"]
        for row in converted["references"]:
            term = key(row["term"])
            names.setdefault(term, row["term"])
            citations[term][row["volume"], row["physical_page"]] = False
        legacy_count = len(converted["references"])
    previous_headings = len(citations)
    for heading, pages in data["print_headings"].items():
        term = key(heading)
        names.setdefault(term, heading)
        for page in pages:
            citations[term][page["volume"], page["physical_page"]] = page["bold"]

    word_checks = {}
    confirmed = {}
    if word_index is not None:
        if not data.get("pages"):
            raise ValueError("The source build needs page text to check a supplied Word index.")
        confirmed, word_checks = confirmed_word_citations(word_index, books, locations, data["pages"])
        for heading, verified in confirmed.items():
            term = key(heading)
            names.setdefault(term, heading)
            pages = citations[term]
            for page in verified:
                pages.setdefault(page, False)
            if not any(pages.values()) and len(verified) < len(pages):
                pages.update(dict.fromkeys(verified, True))

    numbered = {page for page, label in locations.items() if label != f"PDF {page[1]}"}
    missing = numbered.difference(page for pages in citations.values() for page in pages)
    added = set()
    if cover_pages:
        for heading, page in supplemental_subjects(data["references"], missing, set(citations)):
            term = key(heading)
            names.setdefault(term, heading)
            citations[term][page] = False
            added.add(page)
        missing -= added

    headings = {}
    for term in sorted(citations, key=lambda t: (section(names[t]), t)):
        pages = []
        for (alias, physical), bold in citations[term].items():
            label = locations[alias, physical]
            pages.append(PrintPage(books[alias], alias, physical, label, bold))
        headings[names[term]] = sorted(pages, key=lambda page: (page.book, page.physical_page))
    index = PrintIndex(sorted((number, alias) for alias, number in books.items()), headings)
    summary = dict(headings=len(headings), citations=sum(map(len, headings.values())),
                   retained_legacy_headings=previous_headings, retained_legacy_citations=legacy_count,
                   unresolved_legacy=unresolved, source_issues=issues,
                   verified_word_headings=len(confirmed), verified_word_citations=sum(map(len, confirmed.values())),
                   word_index_checks=word_checks, numbered_pages=len(numbered), supplemental_pages=len(added),
                   cited_numbered_pages=len(numbered)-len(missing),
                   unrepresented_numbered_pages=[dict(volume=v, physical_page=p, printed_label=locations[v, p])
                                                 for v, p in sorted(missing)])

    files = ("exam-index.docx", "exam-index.txt", "exam-index.pdf", "paper-check.txt", "paper-report.json")
    inputs = {path.resolve() for path in (legacy, word_index, source_path, report_path) if path}
    if any((output_dir / name).resolve() in inputs for name in files):
        raise ValueError("Choose an output directory that preserves the input files.")
    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as temp:
        staging = Path(temp)
        write_columns_docx(staging / "exam-index.docx", index, title)
        with (staging / "exam-index.txt").open("w", encoding="utf-8") as stream:
            write_text(stream, index)
        summary["a4_pages"] = write_paper_pdf(staging / "exam-index.pdf", index, title)
        with (staging / "paper-report.json").open("w", encoding="utf-8") as stream:
            json.dump(dict(summary, print_headings=index.page_map()), stream, ensure_ascii=False)
        with (staging / "paper-check.txt").open("w", encoding="utf-8") as stream:
            stream.write(f"{title}\n{len(headings):,} headings, {summary['citations']:,} citations, "
                         f"{summary['a4_pages']} A4 pages.\n")
            stream.write(f"At least one citation on {len(numbered)-len(missing):,} of "
                         f"{len(numbered):,} source pages with verified unique labels.\n")
            if legacy is not None:
                stream.write(f"Saved index: {legacy_count:,} distinct citations retained, {unresolved:,} unresolved.\n")
            if issues:
                stream.write("Partial source build. See paper-report.json for affected inputs.\n")
            if missing:
                stream.write("\nPrinted pages to check for a subject heading\n")
                for volume, physical in sorted(missing, key=lambda page: (books[page[0]], page[1])):
                    stream.write(f"{volume}, page {locations[volume, physical]}  ____________________\n")
        for name in files:
            (staging / name).replace(output_dir / name)
    return summary
