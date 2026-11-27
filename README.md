# Book Indexer

Generate an alphabetical subject index from an ordered set of books. The primary command, `pdf2index`, follows Philipp Herkert’s page extraction, five keyword strategies and plain-text format. The PDF cleaner and build-time AI are optional. [Upstream source at the baseline revision](https://gitlab.com/philipp.herkert/pdf2index/-/tree/54529000fc4e96d419c4b57ad2200611bda18066)

## Get started on Windows

Install Python 3.11 or newer. From the checkout, use a dedicated environment so the command points to this version.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
pdf2index "Book 1.pdf" "Book 2.pdf" --out index.txt
```

The order you supply sets the book numbers. An entry such as `Tide gauge: 1(4, 9) | 2(7)` refers to two pages in book 1 and one in book 2. In each book the first two physical pages are skipped and physical page 3 is locator 1. This upstream convention assumes two preliminary pages. Folders and quoted globs sort by filename.

The baseline uses PDFium page text, KeyBERT’s top 15 single words and five two-word phrases, both orders of abbreviation expansions, capitalized strings, and the first four words of the second line. It preserves case distinctions and upstream hyphen-to-underscore normalization. Blank and single-line pages can be indexed even when there is no title line.

KeyBERT runs on the computer doing the build. On first use it can download the public `sentence-transformers/paraphrase-mpnet-base-v2` embedding model. Once cached, set `HF_HUB_OFFLINE=1` for offline builds, or pass `--embedding-model` with a local directory. A Hugging Face token is optional for this public model. For a smaller index using only the three text strategies, pass `--no-keybert`.

### Unattended builds with optional cleaning and AI

Add `--clean` to run the integrated cleaner before extracting text. It removes recognized repeated overlays and watermark annotations in memory. Originals keep their bytes. `--non-interactive` fails immediately if a PDF needs a password. For encrypted batches, pipe one password from your secret manager into `--password-stdin`. An interactive terminal prompts without echo and reuses successful passwords.

Each AI option runs **during indexing**. The model can add up to six headings per page from the first 4,000 normalized characters. The indexer checks each suggestion against the excerpt and assigns the book and page. Selecting a hosted provider sends those excerpts to that provider. If a model request fails, the build writes the baseline plus any verified additions, reports how many pages received AI processing, and returns a nonzero status.

| AI option | One-time setup | Build flag |
| --- | --- | --- |
| Local Ollama | Install Ollama and run `ollama pull qwen2.5:0.5b`, or pull another local instruct model. | `--ollama-model qwen2.5:0.5b --start-ollama` launches a local server for the build. Omit `--start-ollama` for an existing local server. |
| OpenRouter | Set `OPENROUTER_API_KEY` and choose a model with structured output support. | `--openrouter-model <provider/model>`, optionally with `--openrouter-zdr` |
| ChatGPT plan | Install `python -m pip install ".[chatgpt]"` and run `pdf2index-chatgpt login` once. Authorize plan usage in the browser, then run `pdf2index-chatgpt models` to see the model IDs available to that account. | `--chatgpt-model <model-id>` renews access with the saved registration. |
| Claude Code | Install a current native Claude Code CLI with `--safe-mode`, sign in using `claude auth login`, and check its billing source under the OS user running the build. | `--claude` runs the signed-in CLI in print mode with tools disabled. |

```powershell
pdf2index ".\books\*.pdf" --clean --non-interactive --ollama-model qwen2.5:0.5b --start-ollama --out index-local.txt
```

Managed Ollama startup first looks on `PATH`. It also recognizes a portable runtime under `.venv/ollama/` with its platform executable, libraries and optional `models/` directory. The build starts it on loopback and shuts it down on exit.

Run scheduled builds under the same OS account used during setup, with access to the model cache and any required keychain. ChatGPT sign-in stores encrypted session data outside the project, with the encryption key in the OS keychain. Use `pdf2index-chatgpt logout` to disconnect. Use `--account NAME` during setup and `--chatgpt-account NAME` during a build to select another registration. Provider plan eligibility, usage limits and billing apply. [ChatGPT plan usage](https://developers.openai.com/siwc/token-sharing-open-source) · [Claude Code automation](https://code.claude.com/docs/en/headless) · [Claude Code authentication terms](https://code.claude.com/docs/en/legal-and-compliance)

### Existing study, OCR and paper workflow

The separate `book-index` command generates Word, printable A4, HTML and evidence exports. Its folder shortcut uses selectable text plus OCR when Tesseract is installed. It uses its own ranking and page-label rules. The remaining sections describe this workflow. [Paper lookup criteria](ROADMAP.md)

```powershell
$indexer = ".\.venv\Scripts\book-index.exe"
& $indexer doctor
& $indexer "C:\path\to\books"
Invoke-Item ".\index-output\index.docx"
```

If you installed into an activated environment, you can use `book-index` directly. On macOS and Linux, create the environment with `python3 -m venv .venv` and activate it with `. .venv/bin/activate`.

Pass a folder, ordered PDF paths, a quoted glob, or a collection TOML file. Folders scan their immediate children, and glob matches sort deterministically. A [collection manifest](sample.collection.toml) lets you set volume order, display aliases, and page-label overrides.

## Find and print references

| File | Use |
| --- | --- |
| `index.html` | Search headings and excerpts, expand evidence, or switch to full-page text search. |
| `index.docx` and `index.txt` | Print or edit the compact alphabetical index. |
| `index.csv` and `index.json` | Inspect ranked evidence, one-based physical pages, printed labels, and source links. |
| `build-report.json` and `review.json` | Inspect input failures, OCR diagnostics, uncertain extraction, and editorial edits. |
| `index-bundle.zip` | Keep the exported index and reports together. |

The default output is `index-output` in the current directory. Set `--output-dir` to keep separate indexes for different collections. For terminal lookup against a custom output, use `book-index ask "your clue" --index "path/to/index.json"`.

Use the key at the start of the print index to match numbers to books. A reference such as `2(42, 43)` uses printed page labels. `2(PDF 45)` identifies physical page 45, counting the first PDF page as page 1. The print export uses physical pages when a label is missing, uncertain, or repeated in the volume. Test a browser link with a known physical page in your PDF viewer before relying on navigation.

References always follow book number and then physical page order. In Word, **bold page labels** mark the pinned pages for a heading. When there are no pins and scores differ, all pages tied for the highest evidence score are bold. Plain text preserves the same sequence. Before printing for an exam, check any `PDF` locators against the paper edition and supply verified label corrections where needed.

The default focused print index retains definitions, explanations, exact identifiers, and useful labels. When a term has a definition, comparison, or documented default, the print index omits weaker keyword and token references for that term. The searchable index retains the broader evidence. Recognized license stamps and repeated layout noise are filtered before indexing.

Use `--reference-index "prior-index.docx"` to guide weaker heading choices with an existing two-column Word index or pdf2index text file. New terms with strong evidence can still appear. References come from the current PDFs. Use a [review TOML file](sample.review.toml) with `--review` to preserve aliases, exclusions, pins, and label corrections across builds. The `crop` command can render the source region for an evidence ID.

### Prepare the edition to take into an exam

Build each course separately using its individual books and workbooks. Keep the original index and practice materials in their own directories. A manifest can give the books short aliases and correct a printed page label after you have checked it.

```powershell
book-index build --manifest collection.toml --ocr --reference-index course-index.docx --output-dir prepared
book-index paper prepared --output-dir paper --title "Course exam index" --cover-pages --verify-word-index course-index.docx --keep-pdf2index saved-index.txt --legacy-locators pdf2index-0.1.0
```

Print `paper/exam-index.pdf` at actual size on A4. It has two columns, a book key, bold preferred pages, running letter ranges, page numbers, and alphabet bookmarks. The edition also includes editable Word and plain-text copies.

- `--keep-pdf2index` retains every mapped heading and citation from the saved index, including entries outside the current focused selection. Use it with the same books and editions. Check volume order and use repeatable `--volume NUMBER=ALIAS` mappings when needed. Unresolved legacy citations or a partial source build produce a nonzero status and a report.
- `--verify-word-index` checks a two-column subject index with locators such as `1:12, 2:30–32`. A citation qualifies when its printed label resolves uniquely and the heading, acronym, or expansion occurs on that page. If the automatic ranking supplies no bold choice, these corroborated pages can mark a preferred subset. The report counts unmatched text, unreadable groups, and unmapped labels. Agreement with the source establishes a mention. A reader still needs to judge whether the page answers a clue.
- `--cover-pages` tries up to two reliable extracted subjects for a numbered page with no citation. The short `paper-check.txt` sheet lists the pages still lacking one and leaves space to record a heading. `book-index evaluate cues.json paper/paper-report.json --ranking print` checks the edition's actual heading and citation order.

## Build a separate command index

```powershell
book-index "C:\path\to\guides" --command-index --open
```

`--command-index` adds searchable and printable `command-index.html` and an editable `command-index.csv` to the regular build. Open **Command index** from the study index or the terminal path. Each reference links to the physical PDF page and identifies the source as native text or OCR.

The extractor recognizes single-line local inspection commands such as `ls -la`, `cat ./notes.txt`, and `Get-Content ".\notes.txt"`. It preserves arguments and quotes from extraction. Use the source link to verify OCR punctuation before copying. The command index covers a fixed set of local file and directory inspection commands.

## Compare with pdf2index

### Try the pdf2index-style print profile

Request the broad study profile explicitly.

```powershell
book-index "C:\path\to\books" --print-profile pdf2index --output-dir "C:\path\to\study-broad"
```

This profile adds local KeyBERT single-word and two-word subjects using the same default embedding model as pdf2index. It also adds both orders of acronym expansions and includes broader coverage in Word and text. Book Indexer keeps OCR, layout-based headings, and exact physical-page links. For broader print output using only built-in methods, use `--print-profile broad` or `--broad`.

The first model load can download weights from Hugging Face. The default model is public. If your setup needs authenticated Hugging Face access, enter your token in PowerShell before the first run:

```powershell
$env:HF_TOKEN = [System.Net.NetworkCredential]::new(
    "", (Read-Host "Hugging Face token" -AsSecureString)
).Password
```

After setup, set `HF_HUB_OFFLINE=1` in your environment to use the cached model offline, or use `--pdf2index-model "C:\path\to\local-model"`. Hugging Face supplies the model weights, and inference runs locally on CPU. `OPENROUTER_API_KEY` is for the separate hosted lookup feature.

### Compare saved outputs

Use an existing pdf2index text export from the same PDF editions and order used to produce it. The comparison can run against a completed Book Indexer build.

```powershell
book-index "C:\path\to\books" --output-dir "C:\path\to\study"
book-index compare "C:\path\to\pdf2index.txt" --output-dir "C:\path\to\study" --legacy-locators pdf2index-0.1.0
```

For the published [pdf2index 0.1.0](https://pypi.org/project/pdf2index/), locator 1 identifies physical page 3. The `pdf2index-0.1.0` mode applies that offset. The default `printed` mode resolves printed labels for hand-edited or renumbered indexes. Use `--volume "1=Guide"` once per legacy volume when its numbering differs from the current print book key. An in-range locator can still point into the wrong volume if the mapping or edition differs.

Read `exam-report.txt` for the counts and `exam-report.json` for structured results. The report compares legacy headings with current print headings, and compares distinct heading plus physical-page pairs against the full current index. Unresolved legacy locators count toward heading overlap when their headings can be read, but are excluded from citation overlap.

Add `--exam-cues "path/to/cues.json"` to compare the first three **printed** citations under a chosen heading in both exports. Each cue records a query and its acceptable physical pages. An optional `heading` gives the alphabetical entry the reader would try for a paraphrase. It defaults to the query and matches ignoring case and repeated whitespace. Choose it before inspecting either index. The report records missing headings, the first acceptable position, and which bold pages lead to an answer. Unresolved legacy citations consume their printed positions. The report also scores digital search in exact, lexical and full-text modes. See [sample.lookups.json](sample.lookups.json).

To check the printed index on its own, run the following command. Older Book Indexer exports need a rebuild to record their print order. Time actual lookups with the paper index and books to measure exam speed.

```powershell
book-index evaluate sample.lookups.json index-output/index.json --ranking print
```

You can also pass `--exam-cues` and `--legacy-index` during a build. With a single folder and an exam cue file, quick mode automatically checks that folder for `index.txt`. Set a separate output directory to preserve the legacy input.

## OCR, privacy, and troubleshooting

- Install [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) and the language data you need, then use `book-index doctor` to check availability. Quick mode falls back to selectable text if OCR is unavailable. Use `--ocr` for explicit hybrid OCR, `--ocr-all` for full-page OCR, or `--no-ocr` for a native-only run. Use `--ocr-languages eng+spa` if both language packs are installed.
- Locked PDFs prompt for a password without echo. A successful password can unlock later files in the same run. Press Enter at the prompt to skip a file. Indexing and supported overlay cleaning happen in memory. Source PDFs keep their original bytes. Use `--no-clean` to bypass overlay cleaning.
- Quick builds cache page extraction locally. Use `--no-cache` to disable the cache or `book-index clear-cache index-output/extraction.sqlite3` to clear it. Treat the cache and generated indexes as private whenever the PDFs are private.
- A partial build returns a nonzero status and records affected inputs in the build report. Fix the failing inputs and rerun with the same cache to reuse completed extraction.
- Lookup is local by default. For optional reranking, pass `--ollama-model "<installed-model>"` to `ask`, or add `--start-ollama` when running `compare`. An explicit `--openrouter-model` uses `OPENROUTER_API_KEY` and sends the cue and shortlisted excerpts to the provider. See command help for model and OCR options.

### Use OpenRouter from PowerShell

Create a key in [OpenRouter](https://openrouter.ai/settings/keys) and choose an available model ID. Enter the key at the hidden prompt to set it for this PowerShell session.

```powershell
$env:OPENROUTER_API_KEY = [System.Net.NetworkCredential]::new(
    "", (Read-Host "OpenRouter API key" -AsSecureString)
).Password
book-index ask "your clue" --openrouter-model "<provider/model>"
Remove-Item Env:OPENROUTER_API_KEY
```

For `book-index ask`, OpenRouter reranks up to 12 already retrieved references. For the primary `pdf2index` command it adds headings during the build when selected explicitly.

## Verify a checkout

To run the live compatibility test, clone the upstream revision linked above and install its CLI dependency `typer` in the test environment. Cache the default embedding model once. Set `PDF2INDEX_UPSTREAM` to the checkout directory. To run the additional local LLM test, set `PDF2INDEX_TEST_OLLAMA_MODEL=qwen2.5:0.5b` with the model installed. Run `python -m unittest discover -s tests -p test_upstream.py -v`. The first comparison uses upstream’s two public example books. The local LLM comparison uses three synthetic subject pages.

Install the source package, then run the tests and build the synthetic collection. With local English OCR installed, the benchmark expects all 68 targets, including 28 image-only targets.

```powershell
python -m unittest discover -s tests -v
python benchmark.py benchmark-data
book-index benchmark-data --output-dir index-output/synthetic
python benchmark.py benchmark-data --score index-output/synthetic/index.csv --require all
book-index evaluate benchmark-data/lookup-cues.json index-output/synthetic/index.json --ranking print
book-index ask "Field marker 41" --index index-output/synthetic/index.json
```

For offline installation, prepare a wheelhouse for the target OS and Python version with `python -m pip wheel . -w wheelhouse`. Copy it to the offline machine and install with `python -m pip install --no-index --find-links wheelhouse book-indexer`. Set up Tesseract and any local model separately. See the [roadmap](ROADMAP.md) for the measured lookup results, remaining quality gates, and distribution licensing status.
