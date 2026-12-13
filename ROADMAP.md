# Roadmap

## Where the project stands

Version 0.2 does one thing: `book-index` turns PDF books into a printable back-of-book index that cites printed page numbers. Against the indexes that three authors made for their own books, the default setting finds 60 to 63 percent of the authors' terms on the right page. The README has the table and the method.

## Priority

**Recall.** The index should contain everything a reader might need, including subjects they would not have thought to look for. A longer index costs paper and a few minutes of deleting lines. A missing heading costs a lookup that fails. When two changes trade one for the other, prefer recall, and measure both.

## Verified

- **CI** passes on Linux, Windows and macOS with Python 3.11 and 3.13, including the OCR tests against a real Tesseract.
- **Page numbering** was checked on about 4,000 pages of slide-style books with notes (three sets, 24 volumes): every volume was numbered, with one consistent offset per volume and no fallback to PDF positions.
- **Output is reproducible.** The same books give the same index and the same scores on every run.
- **Model suggestions** (`--ai claude`) raised the score on Think Python from 60 to 71 percent. One book only, and a model may know it, so this is an upper bound.

## Not yet verified

- **Scoring on slide-style books.** They have no index of their own, so only the page numbering and the noise were checked, not recall.
- **ChatGPT plan sign-in.** `--ai chatgpt:MODEL` is carried over and has never been tested against the live service.

## Known defects

- **Real pages dropped as listings.** `is_listing` in `layout.py` takes a page for a table of contents or index when most of its lines end in rising numbers. Pages of command output (hash-cracker progress, `ipconfig`) look the same, so a few real pages per few thousand are left out of the index. Found on 8 pages in 2 sets.

## Worth doing next

1. Fix the listing check so command-output pages are indexed.
2. Recover ordinary words used as subjects (`testing`, `indentation`). They are most of the remaining misses and carry no typographic mark. Simple statistics (frequency, spread, page titles) do not separate them from noise: the best rules reached 6 to 10 percent precision, no better than `--detail full`. Model suggestions do help. A local embedding model is untested.
3. Merge near-duplicates such as `acquire data` and `acquiring data`.
4. Cross-references: `SAM, see Security Account Manager`.
5. Sub-entries chosen by meaning. Today the printed formats only group headings that share their first words.
