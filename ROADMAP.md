# Roadmap

## Where the project stands

Version 0.2 does one thing: `book-index` turns course PDFs into a printed exam index that cites printed page numbers. Against the indexes that three authors made for their own books, the default setting finds 60 to 63 percent of the authors' terms on the right page. The README has the table and the method.

## Not yet verified

- **Real course books.** The rules were tuned on textbooks. Slide-and-notes course books, the intended use, have not been tested because none were available. The first thing to do with one is read `report.txt` and check the page numbering.
- **OCR.** The OCR path is carried over from 0.1 with its tests, but was not run for this release.
- **ChatGPT plan sign-in.** `--ai chatgpt:MODEL` is carried over and has never been tested against the live service.
- **Windows and macOS.** Development and testing happened on Linux. CI covers all three, but has not run on this version yet.

## Worth doing next

1. Score a slide-style course book that has its own index, and tune for it.
2. Recover ordinary words used as subjects (`testing`, `indentation`). They are most of the remaining misses and carry no typographic mark. Candidates: a local embedding model to compare a word with the page titles it appears under, or the existing `--ai` suggestions measured with `gold_eval.py`.
3. Merge near-duplicates such as `acquire data` and `acquiring data`.
4. Cross-references: `SAM, see Security Account Manager`.
5. Sub-entries chosen by meaning. Today the printed formats only group headings that share their first words.
6. Languages other than English: stop-word and weak-word lists per language.
