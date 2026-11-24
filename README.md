# PDF book indexer

The CLI builds an exam-oriented subject index from PDF pages. It combines selectable text with optional OCR, runs several local candidate methods on each page, and merges their hits across volumes. It uses the page-first, multi-strategy design of [pdf2index](https://pypi.org/project/pdf2index/) with deterministic CPU methods. See the [roadmap](ROADMAP.md) for evaluation, review, caching, and packaging milestones.

## Quick start

Install from a checkout with `python -m pip install .`, or download the wheel from [GitHub Releases](https://github.com/lazyfp/indexer/releases) and pass its filename to `python -m pip install`.

```powershell
book-index "C:\path\to\books"
book-index "C:\path\to\Book 1.pdf" "C:\path\to\Book 2.pdf" --open
book-index ask "Event ID 4624"
```

Pass a folder, individual PDFs, a quoted glob, or a collection TOML file. Folder inputs include PDFs directly inside the folder. The quick build detects an installed Tesseract and prefers English, prompts for locked books, and saves a searchable and printable study index and a resumable extraction cache in `index-output`. It prints the path to `index.html`. Add `--open` to open it automatically, `--no-ocr` for selectable text only, or `--no-cache` to avoid storing reusable extraction. If Tesseract is unavailable the quick build continues with native text and reports that choice.

`book-index ask` uses the default build in the current folder. Use `--index` for a different output location. It can use either optional AI provider below. Passing `--ollama-model` to `ask` starts managed local Ollama automatically. Quick builds and ordinary `ask` calls stay local.

## Cleaning and exam comparison

Each build runs the supported overlay-cleaning rules from `pdf_cleaner` on the open PDF before extracting text or rendering OCR regions. The source PDF keeps its original bytes and page numbering. `build-report.json` records what the cleaner found. Use `--no-clean` to disable this step. Unrecognized overlays remain subject to repeated-text filtering.

For an exam practice run, supply a labeled cue set. If the book folder contains a pdf2index `index.txt`, it is compared automatically. You can also point to a different legacy index with `--legacy-index`.

```powershell
book-index "C:\path\to\books" --exam-cues "C:\path\to\lookup-cues.json"
book-index "C:\path\to\books" --exam-cues "C:\path\to\lookup-cues.json" --ollama-model "<installed-model>"
```

`exam-report.txt` summarizes the results and `exam-report.json` includes each query. The report measures full-page lookup, which `book-index ask` uses when the clue has no suitable heading. The shortlist can be reranked with managed Ollama or an explicitly selected OpenRouter model. Set `BOOK_INDEX_EXAM_CUES` and `BOOK_INDEX_OLLAMA_MODEL` once to reuse a private cue file and installed local model with the folder-only command.

## Windows setup

Run these commands from the `book_indexer` directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\book-index.exe doctor
.\.venv\Scripts\book-index.exe build "C:\path\to\books\*.pdf" --output-dir "C:\path\to\private-index"
```

Explicit paths retain their argument order. Each quoted glob expands in deterministic path order. Use `build --manifest collection.toml` for ordered aliases and printed-label overrides. Paths in a manifest resolve relative to its directory. See [sample.collection.toml](sample.collection.toml).

## Linux and macOS setup

From a source checkout, use Python 3.11 or newer and install in a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
book-index doctor
book-index "/path/to/books"
```

OCR requires Tesseract and the desired language data installed separately. Windows was tested locally, including OCR. A GitHub Actions matrix covers the core package on Windows, Ubuntu, and macOS. [Tesseract installation](https://tesseract-ocr.github.io/tessdoc/Installation.html) · [PyMuPDF installation](https://pymupdf.readthedocs.io/en/latest/installation.html)

Encrypted PDFs prompt without echo. A successful password can unlock later files in the same run. Enter an empty password to skip a volume. Source PDFs are opened read-only by the build workflow.

- `index.txt` and `index.docx` provide the compact alphabetical study index. Word uses one two-column table per letter. References use `1(42, 43) 7(18)`. The six named books retain numbers 1–6, and Workbook 1 and Workbook 2 become 7 and 8. A positive integer manifest alias can explicitly assign a book number. Other inputs fill unused numbers in input order. A reference marked `PDF` uses the physical page because the printed label could not be confirmed.
- `index.csv` includes the one-based physical page, separate embedded and printed labels, evidence text, and the source URI with a `#page=N` fragment. Opening at that page depends on the PDF viewer. Bounding boxes use unrotated PyMuPDF page coordinates in points with a top-left origin.
- `index.html` is a self-contained browser index. Search headings and evidence with exact headings first, or select **Search full page text** for words that did not become index entries. Expand **Evidence** to see the source line. Print from the browser for a two-column index with up to three references per heading. Printing from full-page search prints the compact index.
- `index.json` contains the ranked reference rows for local integration.
- `review.json` lists uncertain OCR lines, ambiguous labels, and applied or stale edits.
- `build-report.json` lists input outcomes, page-label candidates, OCR counts, and OCR failures. Missing, failed, locked, and partial inputs produce exit status 1 and retain available results from successful inputs.
- `index-bundle.zip` publishes the complete export set as one atomic file. The standalone exports remain convenient for browsing. Their hashes in the build report can identify a mixed set after an interrupted publication.

Exports can contain source paths and excerpts. Keep private-collection exports outside this project when sharing it.

The print index favors identifiers, technical wordbook terms, supported acronyms, real headings, and explicitly worded definitions. Generic page keywords and weak definition fragments are easier to inspect in the searchable index. Use `--broad` to include the broader set in Word and plain text. Recurring overlays at the same position are excluded from candidate generation.

If you already have a useful index, pass it as a vocabulary guide. The print output focuses on matching headings and exact identifiers found in the supplied books. Page references are calculated from the current PDFs.

```powershell
book-index "C:\path\to\books" --reference-index "C:\path\to\existing-index.docx"
```

The reference can also be a pdf2index-style text file.

## OCR for scans, screenshots, and figures

Install Tesseract and the trained data for the languages you need. The Windows installer and language setup are documented by Tesseract. The CLI looks on PATH and in common Windows installation directories. [Tesseract installation](https://tesseract-ocr.github.io/tessdoc/Installation.html#32-and-64-bit-installers) · [Official language data](https://tesseract-ocr.github.io/tessdoc/Data-Files.html)

```powershell
book-index doctor
book-index build "C:\path\to\books\*.pdf" --ocr --ocr-languages eng --output-dir "C:\path\to\private-index"
Start-Process "C:\path\to\private-index\index.html"
```

`--ocr` runs full-page recognition on scans and renders image regions on mixed pages, including visible text over the image. Native and recognized text are matched by position to remove duplicates. `--ocr-all` renders every page and can help when labels are outlined as vectors or sit outside identified image regions. Recognition runs locally after setup.

The initial render is 200 DPI. Empty or uncertain results are retried at 300 DPI when possible. Use `--ocr-dpi`, `--ocr-retry-dpi`, and `--ocr-timeout` to adjust this behavior. The CSV and JSON record OCR provenance and confidence, and low-confidence snippets are flagged for review. OCR can miss small or stylized text and confuse similar letters or digits.

## Indexing methods and wordbooks

| Method | What it finds |
| --- | --- |
| `structure` | Headings, definitions, reverse definition cues, comparisons, defaults, and captions |
| `tokens` | Acronyms, command flags, and terms such as `C++` and `.NET` |
| `identifiers` | Windows SIDs and event IDs, contextual ports and HTTP status codes, CVEs, and MITRE technique IDs |
| `wordbooks` | Exact terms and aliases from a small built-in technical vocabulary and optional files |
| `keywords` | Words recurring across lines on a page, plus recurring or title-case two-word phrases |

All methods run by default. Repeat `--method` to run a subset. The combined export keeps one row per term and physical page, retains the strongest evidence snippet, and lists every contributing method in the `methods` CSV column. Agreement gives a small ranking boost.

```powershell
book-index build "C:\path\to\books\*.pdf" --method identifiers --output-dir "C:\path\to\private-ids"
book-index build --manifest sample.collection.toml --english-wordbook sample.english.txt --technical-wordbook sample.technical.txt --output-dir index-output/wordbooks
```

Wordbooks are UTF-8 files. An [English wordbook](sample.english.txt) contains one word per line and filters the keyword method. A two-word phrase can still contain a specialized word if its other word is in the English list. A [technical wordbook](sample.technical.txt) contains one canonical heading per line, followed by optional tab-separated aliases. Both flags are repeatable. Blank lines and comments starting with `#` are ignored.

An event ID can be found in text such as `Event IDs 4624, 4625, and 4688`, an audit heading such as `4688(S)`, XML such as `<EventID>4624</EventID>`, or a number aligned below an Event ID table header. These forms share an `Event ID N` heading. Full SID strings get their own headings. Some identifiers split over multiple lines or irregular tables still need manual terms or a source check. [Microsoft security identifiers](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/understand-security-identifiers) · [Microsoft Windows event 4624](https://learn.microsoft.com/windows/security/threat-protection/auditing/event-4624)

## Lookup evaluation

To compare query-to-page retrieval across builds, provide a local file in the format of [sample.lookups.json](sample.lookups.json). Each item has a query, a category, a split, and acceptable volume and physical-page pairs. Use `null` for a concept with no direct source. An optional `seconds` records a human timing and is summarized separately from automatic retrieval latency.

```powershell
book-index evaluate sample.lookups.json index-output/index.json index-output/hybrid/index.json --ranking lexical
book-index lookup index-output/hybrid/index.json "field marker 41"
```

The evaluator counts top-one and top-three hits and reports other returned pages by category. `--ranking exact` uses matches in headings or evidence. Lexical lookup prioritizes the same matches, then fills remaining slots using weighted clue terms across the page's indexed evidence.

To compare a legacy index written as `heading: 1(12, 15) 2(5)`, run `book-index import-legacy legacy.txt --page-map index-output/build-report.json --volume 1=volume-1 --volume 2=volume-2 --output legacy.json`. Repeat `--volume` for each mapped volume. The importer reports unresolved locators and maps only unambiguous printed labels to physical pages. Pass the resulting JSON to `evaluate` alongside current builds.

## Editorial review and warm builds

```powershell
book-index build "benchmark-data/*.pdf" --ocr --review sample.review.toml --cache index-output/extraction.sqlite3 --output-dir index-output/study
book-index crop benchmark-data/volume-4.pdf --index index-output/study/review.json --evidence-id "<evidence ID>" --output index-output/evidence.png
book-index clear-cache index-output/extraction.sqlite3
```

Keep the [editorial review file](sample.review.toml) alongside your private collection. Aliases and exclusions take effect on rebuild. Pins and printed-label edits use the source fingerprint, with an optional evidence ID for a pin. Edits whose source or evidence disappeared are reported as stale and return exit status 1. Crops verify the PDF fingerprint before rendering the stored evidence box. You can also crop any indexed reference using `--index index.json`.

SQLite caching is automatic in quick builds and opt-in with the explicit `build` command. It stores authenticated extraction and OCR text by source fingerprint, page, and extraction settings. Builds authenticate the original PDFs before checking the cache. A successful page is reusable after interruption. Failed OCR pages are retried on the next build. Wordbook and editorial changes reuse cached extraction. A cache is private document data. Keep it outside shared folders and clear it when it is no longer needed. OCR caching requires the engine and trained data files to be fingerprintable. Windows installs with adjacent `tessdata` work, and `TESSDATA_PREFIX` can point to another language-data directory.

## Optional AI lookup

The CLI can rerank the first 12 CPU candidates for `lookup` or `evaluate`. Its prompt favors exact identifiers, direct explanations, comparisons, defaults, and exceptions. Both providers receive a bounded lookup cue and excerpts with temporary IDs. Page references remain tied to the local index, and invalid responses fall back to CPU ranking.

**Local.** Install Ollama and pull a model once. With `--start-ollama`, the CLI starts an isolated loopback server with cloud features disabled and stops that process when the command exits. Omit that flag to use an existing server at port 11434. Configure an existing server with cloud features disabled for offline use. [Ollama local setup](https://docs.ollama.com/faq)

```powershell
ollama pull "<local-model>"
book-index lookup index-output/hybrid/index.json "What distinguishes the two reporting sections?" --ollama-model "<local-model>" --start-ollama
```

**OpenRouter.** Set `OPENROUTER_API_KEY` in your environment and select a specific model that supports structured outputs. Using this option sends the query and evidence excerpts to OpenRouter and its routed provider, so use it only for material you can share. It can incur API charges. `--openrouter-zdr` requests zero-data-retention routing for compatible providers. [OpenRouter API and structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs)

```powershell
book-index lookup index-output/hybrid/index.json "Compare the reporting sections" --openrouter-model "<provider/model>" --openrouter-zdr
book-index evaluate sample.lookups.json index-output/hybrid/index.json --ollama-model "<local-model>" --start-ollama --compare-cpu
```

Use `--compare-cpu` to include the lexical baseline in the same evaluation. The report identifies the model, provider, and any CPU fallback. The browser index and PDF extraction continue to run locally.

## Synthetic extraction benchmark

```powershell
python benchmark.py benchmark-data
python -m book_indexer build "benchmark-data/*.pdf"
python benchmark.py benchmark-data --score index-output/index.csv
python -m book_indexer build "benchmark-data/*.pdf" --ocr --output-dir index-output/hybrid
python benchmark.py benchmark-data --score index-output/hybrid/index.csv
python -m unittest discover -s tests -v
```

The generated collection contains 68 lookup targets, with the fourth volume held out. It includes definitions and incidental mentions, mixed pages, scans, repeated headers, Roman folios, a numbering reset, and competing folio candidates. The scorer validates the physical page URI and native printed label for each hit. The integration suite also checks evidence against its referenced source page.

| Mode and split | Native top three | Image only on mixed pages | Scan only |
| --- | ---: | ---: | ---: |
| Native, development | 30/30 | 0/15 | 0/6 |
| Native, held out | 10/10 | 0/5 | 0/2 |
| Hybrid OCR, development | 30/30 | 15/15 | 6/6 |
| Hybrid OCR, held out | 10/10 | 5/5 | 2/2 |
| Full-page OCR, development | 30/30 | 15/15 | 6/6 |
| Full-page OCR, held out | 10/10 | 5/5 | 2/2 |

These fixtures use the same layout across both splits. Their scores measure recovery in that layout. The test suite separately covers rotated and cropped artwork, spatial deduplication, OCR timeout, and ranking with distractor pages. Diverse held-out layouts, duplicate-volume detection, and timed exam lookups remain open. The published pdf2index wheel initializes a KeyBERT model and depends on PyTorch. This Windows environment lacks that stack, so a head-to-head benchmark is still pending. [pdf2index 0.1.0](https://pypi.org/project/pdf2index/)

## Backend and distribution

The local prototype uses PyMuPDF for password authentication, page labels, and text geometry. PyMuPDF is dual-licensed under AGPLv3 or an Artifex commercial license. A shareable release still needs a distribution-license decision. [PyMuPDF licensing](https://pymupdf.io/licensing)

For a Windows offline install, prepare wheels online on a machine with the same architecture. The example backend version was tested in a clean virtual environment. Copy the wheelhouse to the offline machine, then install using `--no-index`.

```powershell
python -m pip wheel . --no-deps --wheel-dir wheelhouse
python -m pip download --no-deps --only-binary=:all: --dest wheelhouse "PyMuPDF==1.26.7"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --find-links wheelhouse book-indexer
.\.venv\Scripts\book-index.exe doctor
```

`doctor` reports the registered Windows PDF handler. Verify that your viewer honors `#page=N` using a known reference before the exam.

See [CONTRIBUTING.md](CONTRIBUTING.md) for local checks and the release procedure.
