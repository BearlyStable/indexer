# Roadmap

## Where the project stands

Version 0.2 does one thing: `book-index` turns PDF books into a printable back-of-book index that cites printed page numbers. Against the indexes that three authors made for their own books, the default setting finds 60 to 63 percent of the authors' terms on the right page. The README has the table and the method.

## Priority

**Recall.** The index should contain everything a reader might need, including subjects they would not have thought to look for. A longer index costs paper and a few minutes of deleting lines. A missing heading costs a lookup that fails. When two changes trade one for the other, prefer recall, and measure both.

## Verified

- **CI** passes on Linux, Windows and macOS with Python 3.11 and 3.13, including the OCR tests against a real Tesseract.
- **Page numbering** was checked on about 4,000 pages of slide-style books with notes (three sets, 24 volumes): every volume was numbered, with one consistent offset per volume and no fallback to PDF positions.
- **Output is reproducible.** The same books give the same index and the same scores on every run.
- **Contents and index pages** are told apart from command output: a dotted leader only counts when a page label follows it, and the page numbers must differ from line to line. Eight real pages in two sets had been dropped before; none are now, and the three public books skip the same pages as before.
- **Lookups by question** (`scripts/lookup_eval.py`). On 69 practice questions with answer pages in one set of eight slide-style books, every answer page is cited. A heading that occurs in the question leads to it for 94 percent of them at the default setting and 99 percent with `--detail full`, within two pages. The page keys were partly hand-made and several were wrong, and a heading in a wrong option counts as a match, so read this as a rough guide.
- **Model suggestions** (`--ai claude`) raised the score on Think Python from 60 to 71 percent. One book only, and a model may know it, so this is an upper bound.

## Not yet verified

- **Scoring on slide-style books.** They have no index of their own, so only the page numbering and the noise were checked, not recall.
- **ChatGPT plan sign-in.** `--ai chatgpt:MODEL` is carried over and has never been tested against the live service.

## Worth doing next

1. Recover ordinary words used as subjects (`testing`, `indentation`). They are most of the remaining misses and carry no typographic mark. Simple statistics (frequency, spread, page titles) do not separate them from noise: the best rules reached 6 to 10 percent precision, no better than `--detail full`. Model suggestions do help. A local embedding model is untested.
2. Merge near-duplicates such as `acquire data` and `acquiring data`.
3. Cross-references: `SAM, see Security Account Manager`.
4. Sub-entries chosen by meaning. Today the printed formats only group headings that share their first words.
