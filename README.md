# Book Indexer

*Yet another indexing tool.* `book-index` reads PDF books and writes a back-of-book index: every term, with the book and the printed page numbers where it appears, laid out to print.

```
book-index books/ -o out --title "My index"
```

```
branch  1(41, 57) | 3(112)
garbage collection  2(18-20, 77)
IDE (integrated development environment)  2(4, 31) | 4(9)
merge  1(1, 6, 13, 60)
  – conflict  1(7, 8, 12, 17-19)
  – strategy  1(13, 14, 18, 19)
rebase  3(22, 23, 40)
TCP port 445  3(25)
```

- Runs on your own computer. No model, account or network connection is needed, and the PDF files are never changed.
- Chooses headings from the signals a human indexer uses: titles, bold and italic terms, definitions, names, commands and exact identifiers.
- Cites the page numbers printed on the pages, not the position in the file.
- Writes PDF, Word, HTML, text, CSV and JSON, and says in each why a heading was kept.
- Built to miss as little as possible: it lists subjects you would not have thought to look for, not only the ones you search for.
- One required dependency: PyMuPDF.

## Install

Python 3.11 or newer.

```sh
python3 -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install .
```

`book-index --check` shows what the installation can do.

## Use

```sh
book-index books/                        # every PDF in the folder, in file-name order
book-index 1.pdf 2.pdf 3.pdf -o out      # choose the books and their order
```

The order of the books sets their numbers. The output folder (default `index-output`) receives:

| File | For |
| --- | --- |
| `index.pdf` | Printing: two columns on A4, bold key pages, the first and last heading at the top of each page. An entry is never split between columns, and a column that opens inside a family repeats its heading as `(continued)` |
| `index.docx` | Editing the index in Word or LibreOffice before you print it |
| `index.html` | Checking the index on screen, with a filter box |
| `index.txt` | One line per heading: `Heading: 1(4, 9) \| 2(7)`, and `Heading, sub-entry: 4(135)` |
| `index.csv`, `index.json` | Spreadsheets and scripts. Both say why each heading was kept |
| `left-out.csv` | Only with `--pages`: the headings the page limit cut, and why they were kept otherwise |
| `report.txt` | What was read, how pages were numbered, which pages were left out |

Useful options (`book-index --help` lists all of them):

| Option | Effect |
| --- | --- |
| `--detail compact` | Fewer headings: mostly what the books themselves mark as a subject |
| `--detail full` | More headings: everything plausible |
| `--pages N` | Fit the printed index into N pages, keeping the strongest headings (see below) |
| `--refs N` | Most pages one heading cites: 6 with `--detail compact`, 10 by default, 16 with `--detail full` |
| `--subs N` | Most sub-entries for a heading found on more than twice the pages it cites: 3, 6 or 10 by detail level; `--subs 0` for none |
| `--terms FILE` | Always index the words and phrases in this file (one per line) where the books mention them |
| `--ignore FILE` | Never print these headings |
| `--first-page N` | Printed page 1 is PDF page N, for when detection gets it wrong (`2=7` sets it for book 2 only) |
| `--pdf-pages` | Cite PDF page numbers instead of printed ones |
| `--name TEXT` | Name a book in the key instead of using its file name. Repeat in book order |
| `--paper letter`, `--columns 3`, `--font-size 8` | Change the print layout |
| `--letter-pages` | Start each letter on a new page (PDF and Word, and the HTML when printed). The last page of each letter is part empty, which adds roughly half a page per letter; with `--pages` the breaks count toward the limit |
| `--ocr` | Read scanned pages with Tesseract (see below) |
| `--ai MODEL` | Add headings suggested by a language model (see below) |

Read `report.txt` after the first run. If a book's page numbers were detected wrongly, the index is wrong, and the report is where you see it.

The files are written together. If one of them is open in another program, nothing in the folder changes and the command says which file to close. Files an earlier run wrote that this run does not, such as `left-out.csv` after a build without `--pages`, are removed; other files in the folder are left alone. A book named like an output file, such as `index.pdf`, is never replaced: the command stops and asks for another `--output`.

The command exits with status 1 when the index is incomplete: an input matched no PDF, a book could not be opened, or OCR failed on some pages. `report.txt` then starts with `INCOMPLETE` and names each file and PDF page, and `index.json` has `"complete": false`.

## How it chooses headings

A human indexer looks for what the author treats as a subject. `book-index` reads the same signals from the PDF:

- section and slide titles, and PDF bookmarks
- terms set in bold, and terms set in italics at their first use
- definitions (`X is a ...`, `known as X`) and abbreviations: `IDS (intrusion detection system)` is listed under both spellings
- names of tools, products and protocols, recognised by their capitals in running text
- people, named once or often (`written by Julian Seward`): a first name and a surname, printed the way an index files them, under the surname (`Seward, Julian`). A name from your `--terms` file keeps your spelling
- commands typed at a shell prompt, and words set in a code font; a name set in a code font beside a word that says what it is (`the built-in function getattr`, `the bisect module`) counts from its first use
- names built from several joined words, such as `DisableRestrictedAdmin` or `getUserName`, even when used once, in prose or inside a command line
- PowerShell cmdlets (`Set-DomainObject`) and two-word CamelCase names in lines of code (`CreateInstance`, `LockoutThreshold`): the names of functions, parameters and settings that a reader may be asked about
- exact lookup targets: Windows event IDs, ports, CVE numbers, MITRE ATT&CK technique IDs, SIDs, registry keys and file paths
- words that everyday English hardly uses and that a page keeps returning to (`indentation`, `checksum`), and common words that a book uses far more than English does and that a computing dictionary lists (`character`, `bracket`). Both need optional data: see [Optional: word data](#optional-word-data)
- phrases a page keeps returning to

Everyday words, page headers and footers, tables of contents, existing indexes, personal license stamps, email addresses and random-looking keys are left out, and so are section labels: a title the books repeat over eight or more sections and hardly use otherwise, such as `Expected Results` or `Summing Up`. Two spellings of one subject are printed once: `/home/me/` under `/home/me`, and an all-lowercase plural (`implants`) with its singular. Names keep their spelling, since `getBeacons` and `getBeacon` are two functions.

Each heading's pages are ranked by the same evidence. The best one or two are bold: a page the term titles, defines or sets in bold ranks first, then pages that use it most. A second page is bold only when it scores within 60 percent of the first, and a heading whose pages are all alike has no bold page.

A heading found on more than twice the pages it may cite gets sub-entries, the way a hand-made index divides `Kerberos`:

```text
Kerberos 2(40, 44, 51-53) | 3(12) | 5(90)
  – constrained delegation 3(14, 15, 18)
  – pass-the-ticket 5(90, 94, 101)
  – service name 2(44, 47) | 3(6)
```

A sub-entry is another heading that a page of the term is about: its title, a heading on it or a term it marks. Each cites up to three pages, two sub-entries never lead to the same pages, and they share one alphabetical run with the longer headings that start with the same words. On two sets of practice exams, sub-entries raised the share of questions answered on the first page opened by 4 and 5 points; they add about half again to the printed length.

Each heading records which signal earned its place. Hover over it in `index.html`, or read the `why` column of `index.csv`. The output is reproducible: the same books give the same index on every run.

## Page numbers

The index cites the numbers printed on the pages, because those are what you see when you turn the pages. They are found by reading the header and footer of every page and keeping the numbers that count up consistently. Roman-numbered front matter (`iv`), chapter-style numbers (`3-12`) and unnumbered pages inside a numbered run are handled. A page with no printed number is cited as `PDF 12`, its position in the file. When a book prints no usable numbers at all, the whole book is cited by PDF page.

## Your own terms

No program knows what matters to you. Put those terms in a text file and pass it with `--terms`:

```
# my-terms.txt
pass the hash
Kerberoasting
ntds.dit
```

Each one is indexed on every page that mentions it, whatever the other rules think. That includes lines of code, singular or plural spellings, and terms written with symbols, such as `sekurlsa::pth` or `ipconfig /displaydns`. A good source for such a list is the questions you expect to be asked: the answer options, and the command and tool names in them. `--ignore` does the opposite for headings you never want printed.

## A page limit

An index you take into a room has to be small enough to turn through. `--pages N` fits the printed index into N pages:

```sh
book-index books/ --pages 30
```

The tool builds every level of detail at once, keeps the strongest headings that fit, and writes the others to `left-out.csv` with the evidence behind each, the lowest `--detail` level that would have kept it, and its pages. Nothing is dropped silently: a heading you miss is one line away in that file.

What goes first: headings that only `--detail full` keeps, then those that only `standard` keeps, and inside a level the ones with the weakest evidence (a phrase that is merely repeated before a term the book sets in bold), then those that cite the fewest pages. Never cut: the terms in your `--terms` file, model suggestions, and exact lookups that the books discuss (event IDs, ports, CVE numbers, file paths). If those alone take more than N pages, they are all that is kept, and the output says so.

Pages are counted in the PDF layout, so `--paper`, `--columns` and `--font-size` change how many headings fit; a Word file may break differently. `--pages` replaces `--detail`. A limit larger than the books can fill keeps everything, which is `--detail full` plus a few dozen headings that level drops as redundant.

At the page count of each level, the strongest headings beat the level itself, because the cut is ranked and the levels are not (author's terms with the right page cited, two columns on A4 at 9 pt):

| Book | Pages | `--detail compact` / `standard` | `--pages` at the same size |
| --- | --- | ---: | ---: |
| Think Python | 8 / 10 | 56% / 65% | 58% / 66% |
| The Linux Command Line | 15 / 21 | 52% / 61% | 53% / 63% |
| Pro Git | 12 / 18 | 56% / 64% | 60% / 65% |

`--refs N` sets how many pages one heading may cite: 6 with `--detail compact`, 10 by default, 16 with `--detail full`. Pages where the book sets a term apart (a title, a definition, bold type) can bring a heading to twice that, and the terms in your `--terms` file and exact lookups cite every page. With a page limit the number is a trade: a lower one fits a few more headings in the same pages, a higher one gives each heading more places to land on. On the three public books the default scored best at equal page counts (the author's pages cited: 57% with 4, 59% with 8, 60% with 10, 58% with 16). On question lookups in slide-style books a higher number found the answer page more often. Leave it alone unless you know which way you want to lean.

## Optional: word data

A book's own text cannot say that `indentation` is a subject and `word` is only prose. Two optional pieces of data can, and each is used only when it is there. `book-index --check` shows which are, and `report.txt` and `index.json` say which an index used.

**Word frequencies.** `pip install ".[words]"` adds the [wordfreq](https://pypi.org/project/wordfreq/) package. A word that English hardly uses (`indentation`, `concatenation`, `checksum`) becomes a heading when the book uses it at least three times and one page uses it twice. On the three books of the table below, at the default level, this adds 60, 81 and 110 headings (66, 87 and 121 lines with their sub-entries, 4 to 6 percent more) and raises the share of the authors' terms found with the right page by 1, 2 and 4 points. Nothing got worse at any level.

**Technical words.** `book-index --fetch-technical-words` downloads about 9,000 single words from Wiktionary's computing categories into your cache folder. Only category names are requested, nothing from your books, and the fetch takes a few minutes because the site asks for gentle requests. The text is available under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) and is not part of this package. It works together with the word frequencies: a common word on the list (`character`, `bracket`, `alphabet`) becomes a heading when the book uses it ten times as often as English does. This is a small gain. At the default level it adds 38, 56 and 57 headings, and the sub-entries that such common words attract bring that to 103, 169 and 181 lines; 24 percent of the headings are in the author's index of Think Python, 11 percent for The Linux Command Line and none for Pro Git. It suits a book that teaches programming and does little for one about a tool.

## Optional: model suggestions

`--ai` asks a language model, page by page, which subjects the page teaches. Its answers are added to the index, and only when the suggested words are written on that page.

| Option | Where the page text goes |
| --- | --- |
| `--ai ollama:MODEL` | Nowhere. The model runs on your computer (`ollama pull MODEL` first) |
| `--ai claude` | To Anthropic, through the Claude Code command line you are signed into |
| `--ai openrouter:VENDOR/MODEL` | To OpenRouter. Set `OPENROUTER_API_KEY` |
| `--ai chatgpt:MODEL` | To OpenAI. Needs `pip install ".[chatgpt]"` and `pdf2index-chatgpt login`. Experimental and untested |

Books are often licensed to you personally. Check the licence before you send a book's text to a service. Answers are cached, so a second run asks only about pages that changed.

## Scanned books

Books with selectable text need nothing extra. For scans, install Tesseract (`sudo apt install tesseract-ocr` on Debian, Ubuntu or Kali) and add `--ocr`. Only pages and pictures without usable text are sent through OCR. `--ocr-language eng+spa` selects other languages.

## Locked PDFs

You are asked for the password once, and it is tried on the other books too. In scripts, use `--password-stdin`, or `--no-prompt` to skip locked books. Passwords are never written to disk, but the text read from the pages is kept in the cache so a second build is fast. Build with `--no-cache` to keep none, or run `book-index --clear-cache` to delete it.

## How good is it?

Measured, not guessed. Three freely available books come with an index made by their authors. `scripts/gold_eval.py` builds an index from everything except those index pages and compares the two. A term counts as found when the generated index has the heading and cites a page within one page of the author's.

| Book (terms in the author's index) | Tool and setting | Headings written | Author's terms found |
| --- | --- | ---: | ---: |
| Think Python, 2nd ed. (678) | `book-index --detail compact` | 624 | 56% |
| | `book-index` | 861 | 65% |
| | `book-index --detail full` | 1,586 | 72% |
| | `book-index --ai claude`, earlier version | 1,171 | 71% |
| | version 0.1 of this project, focused / broad | 361 / 2,671 | 15% / 42% |
| | original pdf2index, text strategies | 283 | 2% |
| The Linux Command Line, fifth internet edition (659) | `book-index --detail compact` | 1,152 | 52% |
| | `book-index` | 1,662 | 61% |
| | `book-index --detail full` | 3,393 | 72% |
| | version 0.1, focused / broad | 721 / 4,664 | 13% / 50% |
| | original pdf2index, text strategies | 1,017 | 10% |
| Pro Git, version 2.1 (103) | `book-index --detail compact` | 931 | 56% |
| | `book-index` | 1,425 | 64% |
| | `book-index --detail full` | 3,152 | 66% |
| | version 0.1, focused / broad | 939 / 4,426 | 30% / 66% |
| | original pdf2index, text strategies | 923 | 10% |

Headings written counts main headings. The sub-entries under them are extra lines: at the default level 304, 848 and 815 more on these three books. The `--ai claude` row was measured on Think Python only, with an earlier version of this project, and has not been repeated because that sends the book's text to a service. The default levels have improved since, and `--detail full` now finds as many terms without a model. A language model may know that book and its index, so treat that row as an upper bound for its version. The original pdf2index was measured with its three text strategies only. Its two KeyBERT strategies add up to 20 keywords per page and were not run for this table.

To repeat a measurement:

```sh
python scripts/gold_eval.py thinkpython2.pdf --index-pages 233-244 --detail standard --misses 20
```

### Can a reader find it?

Matching an author's index measures one thing. Another is whether the heading you would think of leads to the page you need. `scripts/lookup_eval.py` takes one or more `index.json` files and a JSON list of questions you expect to look up, each with the pages that answer it:

```json
[{"id": "Q1", "text": "Which port does HTTPS use? 80, 443 or 8080", "pages": ["1:58", "2:7-9"]},
 {"id": "Q2", "text": "A question that no book answers"}]
```

Copy labels such as `1:A-3` and `1:PDF 12` directly into `pages`. Use `1:3-12` for pages 3 through 12
and `1:=3-12` for the single printed label `3-12`. The `=` prefix keeps the label exact even with `--window`.

```sh
python scripts/lookup_eval.py out/index.json questions.json
```

It reports how many answer pages are cited at all, and how many have a heading that also occurs in the question or its options, on the exact pages and within two pages of them. `--detail` levels can be compared by passing several index files. `--verbose` lists the matching headings and `--lenient` accepts a heading whose words occur in any order.

It also simulates a reader at the printed index: they look up the most specific heading in the question first (headings in the question before those only in its options), try a sub-entry first when its qualifier is in the question too, open the bold pages of that heading first and then the rest in order, and move on to the next heading. An abbreviation such as `COM` only matches the same capitals in the question, so `evil.com` does not lead to it. The report gives how many questions are answered within 1, 3 and 5 pages opened, and how many are never reached.

### Limits

- About a third of what a careful author indexes is still missed. These are mostly ordinary words used as subjects without any typographic mark (`testing`, `indentation`). `--detail full`, `--terms` and `--ai` are the ways to close that gap.
- The index is longer than a hand-made one. Budget time to delete lines in `index.docx`.
- The rules were tuned on English technical books with selectable text. Page numbering was also checked on about 4,000 pages of slide-style books with notes, which have no index of their own to score against. Other languages will index names, commands and marked terms and little else.
- One level of sub-entries, chosen from what the pages are about rather than by meaning; on slide decks some qualifiers are course boilerplate such as `Module Objectives`. There are no "see also" references.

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

The tests build small PDFs on the fly; no books are stored in the repository. CI runs them on Linux, Windows and macOS with Python 3.11 and 3.13, and runs the OCR tests against a real Tesseract. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [roadmap](ROADMAP.md).
