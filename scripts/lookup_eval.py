"""Check whether a reader could look up the answer to a question in a generated index.

A back-of-book index is only useful if the heading a reader thinks of leads to the right page. Give this
script an index written by book-index (index.json) and a list of questions with the pages that answer
them, and it reports, for each question:

  cited       some heading cites one of the answer pages
  findable    one of those headings also occurs in the question or its answer options, so a reader
              who scans the index for a word of the question lands on the answer

    python scripts/lookup_eval.py out/index.json questions.json

The questions file is JSON, a list of objects. "text" is what a reader sees (the question and its
options), "pages" says where the answer is. Use the book number and the exported label, as in 1:A-3
or 1:PDF 12. Two numbers joined by a dash form an inclusive range (1:3-12). Prefix a label with =
to match it literally, even within --window (1:=3-12). BOOK: can be left out for the first book.
Questions without pages are counted and skipped.

    [{"id": "Q1", "text": "Which port does HTTPS use? 80, 443, 8080", "pages": ["1:58", "2:7-9"]},
     {"id": "Q2", "text": "...", "pages": "3:135, 3:140"},
     {"id": "Q3", "text": "A question that no book answers"}]

Pass several index files to compare detail levels. Answer keys are often a page or two out, so each
index is scored twice: on the exact pages and within --window pages of them.

Matching is deliberately generous in one way: a heading that occurs in a wrong option counts too, because
a reader scanning the index cannot know which option is right. Use --verbose to see which headings matched
and judge for yourself, or --lenient to also accept a heading whose words all occur in the text in any order.
"""

import argparse
import json
from pathlib import Path
import re
import sys

MIN_FORM = 3  # Characters a heading form needs before it can match; shorter ones would match anywhere.
PAGE_SPEC = re.compile(
    r"(?:(?P<book>\d+)\s*:\s*)?"
    r"(?:(?P<first>\d+)\s*[-–]\s*(?P<last>\d+)"
    r"|(?P<label>=.+|PDF \d+|[^\s:=–-]+(?:[-–][^\s:–-]+)*))"
)


def tokens(text):
    return re.findall(r"\w+[+#]*", text.casefold())


def normalise(text):
    return " ".join(tokens(text))


ABBREVIATION = re.compile(r"[A-Z][A-Z0-9]{1,5}s?")


def forms(heading):
    """The ways a reader may spell a heading: all of it, and each side of a trailing "(...)".

    An abbreviation such as COM or AD is kept in its own case: a reader does not take "evil.com" or "ad"
    for it, so it only matches the same capitals in the question.
    """
    sides = [heading.strip()]
    match = re.fullmatch(r"(.*?)\s*\((.*)\)", heading.strip())
    if match:
        sides = [match[1], match[2]]
    found = {side if ABBREVIATION.fullmatch(side) else normalise(side) for side in sides}
    if not match:
        found = {normalise(heading)} if not ABBREVIATION.fullmatch(heading.strip()) else found
        head, comma, tail = heading.partition(",")
        if comma and "," not in tail and head.strip() and tail.strip():
            found.add(normalise(f"{tail} {head}"))  # An index files 'Turing, Alan' under T; a question says "Alan Turing".
    return {form for form in found if len(form) >= MIN_FORM or ABBREVIATION.fullmatch(form)}


def parse_pages(spec, default_book=1):
    """Return (book, first, last) spans, keeping any literal '=' prefix for expand()."""
    if isinstance(spec, str):
        spec = [part for part in re.split(r"[;,]\s*", spec) if part.strip()]
    spans = []
    for item in spec:
        match = PAGE_SPEC.fullmatch(str(item).strip())
        if not match:
            raise ValueError(f"cannot read the page {item!r}. Use a label (1:A-3 or 1:PDF 12), "
                             "a numeric range (1:3-12), or an exact label (1:=3-12).")
        book = int(match["book"]) if match["book"] else default_book
        spans.append((book, match["label"] or match["first"], match["last"]))
    return spans


def expand(spans, window=0):
    """Every (book, label) a list of spans covers, widened by window pages on each side for numbers."""
    pages = set()
    for book, first, last in spans:
        if first.startswith("="):
            pages.add((book, first[1:]))
        elif first.isdecimal() and (last is None or last.isdecimal()):
            low, high = int(first), int(last if last is not None else first)
            if high < low:
                raise ValueError(f"the page range {first}-{last} runs backwards")
            pages |= {(book, str(number)) for number in range(max(low - window, 0), high + window + 1)}
        else:
            pages |= {(book, first)} | ({(book, last)} if last else set())
    return pages


def load_index(path):
    """Headings by page: {(book, label): {heading, ...}}."""
    try:
        entries = json.loads(Path(path).read_text(encoding="utf-8"))["entries"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"{path}: not an index.json written by book-index ({error})")
    by_page = {}
    for entry in entries:
        for ref in entry["refs"]:
            by_page.setdefault((ref["book"], str(ref["page"])), set()).add(entry["term"])  # A sub-entry is found under its heading.
    return by_page


def load_entries(path):
    """The headings in index order, each with its references in printed order and its qualifier if it is a
    sub-entry: [(heading, [(book, label, bold)], sub)]."""
    try:
        entries = json.loads(Path(path).read_text(encoding="utf-8"))["entries"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"{path}: not an index.json written by book-index ({error})")
    return [(entry["term"], [(ref["book"], str(ref["page"]), bool(ref.get("primary"))) for ref in entry["refs"]],
             entry.get("sub", "")) for entry in entries]


STOP = frozenset("a an and are as at be by can for from how in into is it its of on or that the this to was "
                 "what when which who why will with you your".split())


def specificity(heading):
    """How specific a heading is as a lookup: its content words, then its length."""
    words = normalise(heading).split()
    return sum(word not in STOP for word in words), len(" ".join(words))


def page_order(entries, question):
    """The pages a reader opens for a question, in order.

    The reader looks up the headings found in the question, those in its first line (the question itself)
    before those only in the answer options, and the most specific first. A sub-entry counts when its
    qualifier is in the question too, and is tried before its heading. Under each heading they open the bold
    pages first, then the others in printed order.
    """
    stem, _, rest = question["text"].partition("\n")
    stem_text, all_text = normalise(stem), normalise(question["text"])
    padded_stem, padded_all = f" {stem_text} ", f" {all_text} "
    found = []
    for heading, refs, *sub in entries:
        sub = sub[0] if sub else ""
        if matches(heading, padded_all, set(), False, question["text"]) and (
                not sub or matches(sub, padded_all, set(), False, question["text"])):
            in_stem = matches(heading, padded_stem, set(), False, stem)
            weight = [a + b for a, b in zip(specificity(heading), specificity(sub) if sub else (0, 0))]
            found.append(((not in_stem, *(-value for value in weight), heading, sub), heading, refs))
    order, seen = [], set()
    for _, heading, refs in sorted(found):
        for book, label, _ in sorted(refs, key=lambda ref: not ref[2]):
            if (book, label) not in seen:
                seen.add((book, label))
                order.append((book, label, heading))
    return order


def pages_opened(entries, question, window=0):
    """How many pages the reader opens before an answer page, or None when no matching heading leads there."""
    answers = expand(question["spans"], window)
    for opened, (book, label, _) in enumerate(page_order(entries, question), 1):
        if (book, label) in answers:
            return opened
    return None


def load_questions(path):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("expected a list of questions")
        questions = []
        for number, item in enumerate(raw, 1):
            label = str(item.get("id", number))
            try:
                spans = parse_pages(item["pages"]) if item.get("pages") else []
            except ValueError as error:
                raise ValueError(f"question {label}: {error}")
            questions.append({"id": label, "text": str(item.get("text", "")), "spans": spans})
    except (OSError, ValueError, AttributeError, TypeError) as error:
        raise SystemExit(f"{path}: {error}")
    return questions


def matches(heading, padded, words, lenient, raw=""):
    for form in forms(heading):
        if ABBREVIATION.fullmatch(form):
            if re.search(rf"(?<![\w.]){re.escape(form)}(?!\w)", raw):
                return True
            continue
        if f" {form} " in padded:
            return True
        if lenient and words.issuperset(form.split()):
            return True
    return False


def lookup(by_page, question, window=0, lenient=False):
    """Result for one question on the pages it names, widened by window."""
    pages = expand(question["spans"], window)
    headings = set().union(*(by_page.get(page, set()) for page in pages))
    text = normalise(question["text"])
    padded, words = f" {text} ", set(text.split())
    return {"cited": bool(headings),
            "matched": sorted(heading for heading in headings
                              if matches(heading, padded, words, lenient, question["text"])),
            "headings": len(headings)}


def evaluate(by_page, questions, window=2, lenient=False, entries=None):
    rows = []
    for question in questions:
        if not question["spans"]:
            continue
        exact = lookup(by_page, question, 0, lenient)
        near = lookup(by_page, question, window, lenient) if window else exact
        row = {"id": question["id"], "exact": exact, "near": near}
        if entries is not None:
            row["opened"] = pages_opened(entries, question, min(window, 1))
        rows.append(row)
    pages = set().union(*(expand(q["spans"]) for q in questions if q["spans"]))
    per_page = [len(by_page.get(page, ())) for page in pages]
    return {"rows": rows, "skipped": sum(not q["spans"] for q in questions),
            "per_page": sum(per_page) / len(per_page) if per_page else 0}


def percent(count, total):
    return f"{count}/{total} ({100 * count / total:.0f}%)" if total else "0/0"


def report(name, result, window, verbose, misses):
    rows = result["rows"]
    total = len(rows)
    print(f"{name}")
    print(f"  questions with answer pages   {total}   (skipped without pages: {result['skipped']})")
    if not total:
        return
    for label, key in (("exact pages", "exact"), (f"within {window} pages", "near")):
        if key == "near" and not window:
            continue
        cited = sum(row[key]["cited"] for row in rows)
        found = sum(bool(row[key]["matched"]) for row in rows)
        print(f"  {label:<28}  cited {percent(cited, total):<14} findable {percent(found, total)}")
    print(f"  headings on an answer page    {result['per_page']:.1f} on average")
    if rows and "opened" in rows[0]:
        opened = [row["opened"] for row in rows]
        reached = sorted(value for value in opened if value is not None)
        print("  pages opened, first match     " + "  ".join(
            f"<={limit}: {percent(sum(value <= limit for value in reached), total)}" for limit in (1, 3, 5)))
        if reached:
            print(f"                                median {reached[len(reached) // 2]} pages when reached at all; "
                  f"never {total - len(reached)}")
    key = "near" if window else "exact"
    lost = [row["id"] for row in rows if not row[key]["matched"]]
    if lost and misses > 0:
        shown = ", ".join(lost[:misses]) + (f" and {len(lost) - misses} more" if len(lost) > misses else "")
        print(f"  not findable{' within ' + str(window) + ' pages' if window else ''}: {shown}")
    if verbose:
        for row in rows:
            matched = row[key]["matched"]
            print(f"    {row['id']:<10} {len(matched):>3} matching   {'; '.join(matched[:5])}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("index", type=Path, nargs="+", help="index.json files written by book-index")
    parser.add_argument("questions", type=Path, help="JSON questions with answer pages such as 1:A-3, 1:PDF 12, "
                        "1:3-12 (numeric range), or 1:=3-12 (exact label)")
    parser.add_argument("--window", type=int, default=2, metavar="N",
                        help="also score pages within N of the answer pages (default 2; 0 for exact pages only)")
    parser.add_argument("--lenient", action="store_true",
                        help="also accept a heading whose words all occur in the text, in any order")
    parser.add_argument("--verbose", action="store_true", help="list the matching headings of every question")
    parser.add_argument("--misses", type=int, default=20, metavar="N", help="list up to N questions not found")
    args = parser.parse_args(argv)
    if args.window < 0:
        parser.error("--window cannot be negative")
    questions = load_questions(args.questions)
    for path in args.index:
        report(str(path), evaluate(load_index(path), questions, args.window, args.lenient, load_entries(path)),
               args.window, args.verbose, args.misses)
    return 0


if __name__ == "__main__":
    sys.exit(main())
