# Contributing

Use Python 3.11 or later and install the checkout in a virtual environment.

```sh
python -m pip install -e ".[pdf2index,words]"
python -m unittest discover -s tests -t .
```

The tests give the same answers with and without the optional `wordfreq` package and a fetched technical word list: `tests/__init__.py` switches both off, and the tests of those rules bring their own data. Only `tests/test_rarity.py` uses the real `wordfreq`, and skips itself when it is missing.

The tests generate their own PDFs. With Tesseract and English language data installed, `tests/test_ocr.py` also runs its real OCR checks; without them those tests are skipped.

## Changing which headings are chosen

Selection lives in `book_indexer/terms.py` (`Harvest.keep`). Judge a change by measurement, not by a favourite example. Get a book that has its own index, find the PDF pages of that index, and score before and after:

```sh
python scripts/gold_eval.py thinkpython2.pdf --index-pages 233-244 --detail compact --detail standard --detail full
python scripts/gold_eval.py thinkpython2.pdf --index-pages 233-244 --misses 40
```

The README table lists the three books used so far and their scores. A change should raise the share of the author's terms that are found, or cut the number of headings, without giving up much of the other. Report both numbers in the pull request.

## How the code is laid out

| Module | Job |
| --- | --- |
| `extract.py`, `ocr.py`, `cleaning.py`, `cache.py` | Read PDF pages into lines that keep their typography |
| `labels.py` | Work out the printed page number of every page |
| `layout.py` | Drop headers, footers and stamps; group lines into headings, paragraphs and code |
| `terms.py`, `identifiers.py`, `words.py` | Gather evidence and choose the headings |
| `build.py` | Run the steps above and choose the pages cited for each heading |
| `render.py` | Write the PDF, Word, HTML, text, CSV and JSON files |
| `rarity.py`, `lexicon.py` | Optional word data: how rare a word is in English (`wordfreq`), and the technical word list fetched by `--fetch-technical-words` |
| `suggest.py`, `chatgpt.py` | Optional model suggestions |
| `cli.py`, `files.py` | The `book-index` command |
| `upstream.py` | The `pdf2index` command, a reimplementation of the original tool |

## Reporting an issue

Include the command, Python version, platform, and a synthetic reproducer. Keep source books, generated indexes, caches and credentials out of the repository and the issue tracker.

## Releasing

Update the package version and changelog together. Confirm CI on the commit, then push an annotated tag matching the package version, such as `v0.2.0`. The release workflow reruns CI, checks the source and wheel distributions, and publishes them with SHA-256 checksums on GitHub.

```sh
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
python scripts/check_release.py dist v0.2.0
```

Use a clean `dist` directory for the local release check. Keep previous release tags and artifacts intact when publishing corrections.
