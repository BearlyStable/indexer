"""Score a generated index against the index a human wrote for the same book.

A book that ships with its own back-of-book index gives an answer key that the
indexer never saw: every gold entry is a term a professional thought a reader
would look up, with the pages that answer it.

    python scripts/gold_eval.py BOOK.pdf --index-pages 233-244

builds the index from all pages before the book's own index and reports how
many gold terms a reader could find, and whether the cited pages are right.
Pass --json FILE to score an existing export instead of building one.
"""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

import pymupdf

TYPE_WORDS = frozenset("""
command commands function functions method methods statement statements operator operators class classes
module modules file files option options program programs keyword keywords type types object objects
variable variables utility protocol tool tools format attribute
""".split())
PAGE_LIST = re.compile(r"^(?P<term>.*?)[\s.,…·]*?(?P<pages>(?:\b\d{1,4}(?:p{1,2}\.)?(?:\s*[-–]\s*\d{1,4})?(?:\s*,\s*|\s*$))+)$")


def norm(text):
    """Fold spelling differences that do not matter to a reader scanning for a term."""
    text = text.casefold().replace("’", "'")
    text = re.sub(r"[-_/]+", " ", text)
    text = re.sub(r"[^\w\s+#.$@']", " ", text)
    words = []
    for word in text.split():
        word = word.strip(".'")
        if len(word) > 3 and word.isalpha():
            if word.endswith("ies"):
                word = word[:-3] + "y"
            elif word.endswith(("ches", "shes", "sses", "xes", "zes")):
                word = word[:-2]
            elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
                word = word[:-1]
        if word:
            words.append(word)
    return " ".join(words)


def forms(term, parent=None):
    """Spellings of a gold entry that a generated heading may reasonably use."""
    term = re.sub(r"\s*\(see[^)]*\)?", "", term).strip(" ,.")
    result = set()
    variants = [term]
    if "," in term:
        head, _, tail = term.partition(",")
        variants.append(f"{tail.strip()} {head.strip()}")
    if parent:
        variants = [f"{term} {parent}", f"{parent} {term}"]
    for variant in variants:
        key = norm(variant)
        if not key:
            continue
        result.add(key)
        words = key.split()
        if len(words) > 1 and words[-1] in TYPE_WORDS:
            result.add(" ".join(words[:-1]))
        if len(words) > 1 and words[0] in TYPE_WORDS:
            result.add(" ".join(words[1:]))
        expansion = re.fullmatch(r"(.+?)\s*\(([^()]+)\)", variant)
        if expansion:
            result.update(norm(part) for part in expansion.groups())
    result.discard("")
    return result


def spellings(heading):
    """A heading as the scorer looks it up: as printed, and 'Alan Turing' for 'Turing, Alan', the way a gold
    entry 'Turing, Alan' is read in either order."""
    keys = [norm(heading)]
    head, comma, tail = heading.partition(",")
    if comma and "," not in tail and head.strip() and tail.strip():
        keys.append(norm(f"{tail} {head}"))
    return keys


def page_numbers(text):
    pages = set()
    for first, last in re.findall(r"(\d{1,4})(?:p{1,2}\.)?(?:\s*[-–]\s*(\d{1,4}))?", text):
        start, end = int(first), int(last or first)
        if end < start or end - start > 40:
            end = start
        pages.update(range(start, end + 1))
    return pages


def read_gold(document, first, last):
    """Parse 'term, 12, 34' and 'term.....12' entries with one level of sub-entries."""
    entries = []
    parent = None
    for number in range(first - 1, last):
        page = document[number]
        middle = page.rect.width / 2
        lines = []
        for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]:
            for line in block.get("lines", []):
                text = "".join(span["text"] for span in line["spans"]).strip()
                if text:
                    lines.append((line["bbox"][0] >= middle, round(line["bbox"][1]), line["bbox"][0], text))
        for column in (False, True):
            rows = sorted((y, x, text) for right, y, x, text in lines if right == column)
            if not rows:
                continue
            margin = min(x for _, x, _ in rows)
            for _, x, text in rows:
                indented = x > margin + 4
                text = re.sub(r"\.{3,}|(?:\s\.){2,}", " ", text).strip()
                match = PAGE_LIST.match(text)
                term = (match["term"] if match else text).strip(" ,.")
                pages = page_numbers(match["pages"]) if match else set()
                if not any(character.isalpha() for character in term):
                    if pages and entries and (indented or not term):
                        entries[-1]["pages"] |= pages  # A wrapped list of page numbers.
                    continue
                if len(term) == 1 or term.casefold() == "index" or term.casefold().startswith("see "):
                    continue
                if indented and parent is not None:
                    parent["pages"] |= pages
                    entries.append(dict(term=f"{parent['term']} → {term}", forms=forms(term, parent["term"]),
                                        pages=pages, level=1))
                else:
                    parent = dict(term=term, forms=forms(term), pages=pages, level=0)
                    entries.append(parent)
    return [entry for entry in entries if entry["pages"] and entry["forms"]]


def numeric(label):
    return int(label) if label.isascii() and label.isdecimal() else None


def score(gold, headings, name):
    """headings maps a printed heading to its locators in reading order: (label, bold)."""
    lookup = defaultdict(list)
    for heading, locators in headings.items():
        for key in spellings(heading):
            lookup[key].append(locators)
    result = {}
    for level, title in ((0, "main entries"), (1, "sub-entries")):
        items = [entry for entry in gold if entry["level"] == level]
        found = located = quick = 0
        wanted = cited = 0
        for entry in items:
            matches = [locators for form in sorted(entry["forms"]) for locators in lookup.get(form, ())]
            if not matches:
                continue
            found += 1
            pages = [(numeric(label), bold) for locators in matches for label, bold in locators]
            near = lambda number: number is not None and any(abs(number - page) <= 1 for page in entry["pages"])
            if any(near(number) for number, _ in pages):
                located += 1
            # A reader tries the bold pages first, then the rest in printed order.
            tried = [number for number, bold in pages if bold] + [number for number, bold in pages if not bold]
            if any(near(number) for number in tried[:3]):
                quick += 1
            numbers = {number for number, _ in pages if number is not None}
            wanted += len(entry["pages"])
            cited += sum(any(abs(page - number) <= 1 for number in numbers) for page in entry["pages"])
        result[title] = dict(gold=len(items), heading_found=found, right_page_cited=located,
                             right_page_in_first_three=quick,
                             gold_pages_covered=round(cited / wanted, 3) if wanted else None)
    keys = {form for entry in gold for form in entry["forms"]}
    locators = sum(len(value) for value in headings.values())
    result.update(index=name, headings=len(headings), locators=locators,
                  headings_in_gold=sum(any(key in keys for key in spellings(heading)) for heading in headings))
    return result


def report(result):
    main = result["main entries"]
    sub = result["sub-entries"]
    total = main["gold"] or 1
    print(f"{result['index']}")
    print(f"  size            {result['headings']:>6} headings, {result['locators']:>7} page references, "
          f"{result['headings_in_gold'] / max(result['headings'], 1):.0%} of headings are gold terms")
    print(f"  gold main terms {main['heading_found'] / total:>6.0%} have a heading   "
          f"{main['right_page_cited'] / total:.0%} cite a right page   "
          f"{main['right_page_in_first_three'] / total:.0%} within the first three pages tried")
    if sub["gold"]:
        print(f"  gold sub-terms  {sub['heading_found'] / sub['gold']:>6.0%} have a heading   "
              f"{sub['right_page_cited'] / sub['gold']:.0%} cite a right page")


def load_export(path):
    """Read index.json from this tool, or the legacy {print_headings, physical pages} layout."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "entries" in data:
        # A sub-entry 'OpSec, Rubeus' is scored as the heading 'OpSec Rubeus', the way gold sub-entries are read.
        return {" ".join(filter(None, (entry["term"], entry.get("sub")))): [(ref["page"], ref["primary"])
                                                                            for ref in entry["refs"]]
                for entry in data["entries"]}
    raise SystemExit(f"{path}: not an index.json written by book-index")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("book", type=Path)
    parser.add_argument("--index-pages", required=True, metavar="FIRST-LAST",
                        help="PDF page range holding the book's own index, counted from 1")
    parser.add_argument("--json", type=Path, action="append", default=[], help="score this index.json")
    parser.add_argument("--detail", action="append", choices=("compact", "standard", "full"),
                        help="detail levels to build and score (default: standard)")
    parser.add_argument("--misses", type=int, default=0, help="list this many gold terms without a heading")
    parser.add_argument("--dump", type=Path, help="write the parsed gold entries as JSON")
    args = parser.parse_args(argv)
    first, _, last = args.index_pages.partition("-")
    with pymupdf.open(args.book) as document:
        gold = read_gold(document, int(first), int(last or first))
    print(f"{args.book.name}: {sum(e['level'] == 0 for e in gold)} gold main entries, "
          f"{sum(e['level'] == 1 for e in gold)} sub-entries")
    if args.dump:
        args.dump.write_text(json.dumps([dict(entry, forms=sorted(entry["forms"]), pages=sorted(entry["pages"]))
                                         for entry in gold], indent=1), encoding="utf-8")
    results = []
    for path in args.json:
        results.append((score(gold, load_export(path), str(path)), load_export(path)))
    if not args.json:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from book_indexer.build import build_index, BuildOptions
        for detail in args.detail or ["standard"]:
            index = build_index([args.book], BuildOptions(detail=detail, skip_pages={args.book: range(int(first), 10**6)}))
            headings = {" ".join(filter(None, (entry.term, entry.sub))): [(ref.label, ref.primary) for ref in entry.refs]
                        for entry in index.entries}
            results.append((score(gold, headings, f"book-index --detail {detail}"), headings))
    for result, headings in results:
        report(result)
        if args.misses:
            have = {key for heading in headings for key in spellings(heading)}
            missing = [entry["term"] for entry in gold if entry["level"] == 0 and not entry["forms"] & have]
            print("  missing: " + "; ".join(missing[:args.misses]))
    return results


if __name__ == "__main__":
    main()
