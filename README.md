# Book Indexer

`book-index` reads your course books as PDFs and writes the index you take into an open-book exam: every term, with the book and the printed page numbers where it is taught, laid out to print.

```
book-index books/ -o exam --title "Exam index"
```

```
golden ticket  1(41, 57) | 3(112)
Group Policy  2(18-20, 77)
IDS (intrusion detection system)  2(4, 31) | 4(9)
incident response  1(1, 6, 13, 60)
  – policy  1(7, 8, 12, 17-19)
  – team  1(13, 14, 18, 19)
nmap  3(22, 23, 40)
TCP port 445  3(25)
```

It runs on your own computer. No model, no account and no network connection are needed, and the PDF files are never changed.

## Install

Python 3.11 or newer.

```sh
python3 -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install .
```

The only required package is PyMuPDF. `book-index --check` shows what the installation can do.

## Use

```sh
book-index books/                        # every PDF in the folder, in file-name order
book-index 1.pdf 2.pdf 3.pdf -o exam     # choose the books and their order
```

The order of the books sets their numbers. The output folder (default `index-output`) receives:

| File | For |
| --- | --- |
| `index.pdf` | Printing: two columns on A4, bold key pages, the first and last heading at the top of each page |
| `index.docx` | Editing the index in Word or LibreOffice before you print it |
| `index.html` | Checking the index on screen, with a filter box |
| `index.txt` | One line per heading: `Heading: 1(4, 9) \| 2(7)` |
| `index.csv`, `index.json` | Spreadsheets and scripts. Both say why each heading was kept |
| `report.txt` | What was read, how pages were numbered, which pages were left out |

Useful options (`book-index --help` lists all of them):

| Option | Effect |
| --- | --- |
| `--detail compact` | Fewer headings: mostly what the books themselves mark as a subject |
| `--detail full` | More headings: everything plausible |
| `--terms FILE` | Always index the words and phrases in this file (one per line) where the books mention them |
| `--ignore FILE` | Never print these headings |
| `--first-page N` | Printed page 1 is PDF page N, for when detection gets it wrong (`2=7` sets it for book 2 only) |
| `--pdf-pages` | Cite PDF page numbers instead of printed ones |
| `--name TEXT` | Name a book in the key instead of using its file name. Repeat in book order |
| `--paper letter`, `--columns 3`, `--font-size 8` | Change the print layout |
| `--ocr` | Read scanned pages with Tesseract (see below) |

Read `report.txt` after the first run. If a book's page numbers were detected wrongly, the index is wrong, and the report is where you see it.

## How it chooses headings

A human indexer looks for what the author treats as a subject. `book-index` reads the same signals from the PDF:

- section and slide titles, and PDF bookmarks
- terms set in bold, and terms set in italics at their first use
- definitions (`X is a ...`, `known as X`) and abbreviations: `IDS (intrusion detection system)` is listed under both spellings
- names of tools, products and protocols, recognised by their capitals in running text
- commands typed at a shell prompt, and words set in a code font
- exact lookup targets: Windows event IDs, ports, CVE numbers, MITRE ATT&CK technique IDs, SIDs, registry keys and file paths
- phrases a page keeps returning to

Everyday words, page headers and footers, tables of contents, existing indexes and personal license stamps are left out. A page is marked bold when the term is its title, is defined there, or is set in bold there.

Each heading records which signal earned its place. Hover over it in `index.html`, or read the `why` column of `index.csv`.

## Page numbers

The index cites the numbers printed on the pages, because those are what you see when you turn pages in the exam. They are found by reading the header and footer of every page and keeping the numbers that count up consistently. Roman-numbered front matter (`iv`), chapter-style numbers (`3-12`) and unnumbered pages inside a numbered run are handled. A page with no printed number is cited as `PDF 12`, its position in the file. When a book prints no usable numbers at all, the whole book is cited by PDF page.

## Your own terms

No program knows what your instructor stressed. Put those terms in a text file and pass it with `--terms`:

```
# my-terms.txt
pass the hash
Kerberoasting
ntds.dit
```

Each one is indexed on every page that mentions it, whatever the other rules think.

## Optional: model suggestions

`--ai` asks a language model, page by page, which subjects the page teaches. Its answers are added to the index, and only when the suggested words are written on that page.

| Option | Where the page text goes |
| --- | --- |
| `--ai ollama:MODEL` | Nowhere. The model runs on your computer (`ollama pull MODEL` first) |
| `--ai claude` | To Anthropic, through the Claude Code command line you are signed into |
| `--ai openrouter:VENDOR/MODEL` | To OpenRouter. Set `OPENROUTER_API_KEY` |
| `--ai chatgpt:MODEL` | To OpenAI. Needs `pip install ".[chatgpt]"` and `pdf2index-chatgpt login`. Experimental and untested |

Course books are usually licensed to you personally. Check that licence before you send their text to a service. Answers are cached, so a second run asks only about pages that changed.

## Scanned books

Books with selectable text need nothing extra. For scans, install Tesseract (`sudo apt install tesseract-ocr` on Debian, Ubuntu or Kali) and add `--ocr`. Only pages and pictures without usable text are sent through OCR. `--ocr-language eng+spa` selects other languages.

## Locked PDFs

You are asked for the password once, and it is tried on the other books too. In scripts, use `--password-stdin`, or `--no-prompt` to skip locked books. Passwords are never written to disk.

## How good is it?

Measured, not guessed. Three freely available books come with an index made by their authors. `scripts/gold_eval.py` builds an index from everything except those index pages and compares the two. A term counts as found when the generated index has the heading and cites a page within one page of the author's.

| Book (terms in the author's index) | Tool and setting | Headings written | Author's terms found |
| --- | --- | ---: | ---: |
| Think Python, 2nd ed. (678) | `book-index --detail compact` | 592 | 53% |
| | `book-index` | 798 | 60% |
| | `book-index --detail full` | 1,579 | 69% |
| | version 0.1 of this project, focused / broad | 361 / 2,671 | 15% / 42% |
| | original pdf2index, text strategies | 283 | 2% |
| The Linux Command Line, fifth internet edition (659) | `book-index --detail compact` | 1,142 | 51% |
| | `book-index` | 1,647 | 61% |
| | `book-index --detail full` | 3,401 | 72% |
| | version 0.1, focused / broad | 721 / 4,664 | 13% / 50% |
| | original pdf2index, text strategies | 1,017 | 10% |
| Pro Git, version 2.1 (103) | `book-index --detail compact` | 912 | 55% |
| | `book-index` | 1,361 | 63% |
| | `book-index --detail full` | 3,111 | 66% |
| | version 0.1, focused / broad | 939 / 4,426 | 30% / 66% |
| | original pdf2index, text strategies | 923 | 10% |

The original pdf2index was measured with its three text strategies only. Its two KeyBERT strategies add up to 20 keywords per page and were not run for this table.

To repeat a measurement:

```sh
python scripts/gold_eval.py thinkpython2.pdf --index-pages 233-244 --detail standard --misses 20
```

### Limits

- About a third of what a careful author indexes is still missed. These are mostly ordinary words used as subjects without any typographic mark (`testing`, `indentation`). `--detail full`, `--terms` and `--ai` are the ways to close that gap.
- The index is longer than a hand-made one. Budget time to delete lines in `index.docx`.
- The rules were tuned on English technical books with selectable text. Slide decks with notes, as used in course books, are the intended use, but none were available to test with. Other languages will index names, commands and marked terms and little else.
- OCR input is supported, but was not tested for this release because Tesseract was not installed on the development machine.
- Headings are flat, with one level of grouping in the printed formats. There are no "see also" references.

## The original pdf2index

This project began as a reimplementation of [Philipp Herkert's pdf2index](https://gitlab.com/philipp.herkert/pdf2index/-/tree/54529000fc4e96d419c4b57ad2200611bda18066). That behaviour is kept as a separate command for comparison:

```sh
python -m pip install ".[pdf2index]"
pdf2index "Book 1.pdf" "Book 2.pdf" --out index.txt
```

It reproduces the original strategies and output format, including its convention that PDF page 3 is page 1. `--no-keybert` skips the embedding model.

## Development

```sh
python -m pip install -e ".[pdf2index]"
python -m unittest discover -s tests -t .
```

The tests build small PDFs on the fly; no books are stored in the repository. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [roadmap](ROADMAP.md).
