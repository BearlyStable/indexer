# Book Indexer

Build a searchable study index and a printable Word index from one or more PDFs. Look up a term, identifier, or short clue and open the source page. The quick build uses selectable text and adds OCR for scans and images when local Tesseract is available.

## Get started on Windows

Install Python 3.11 or newer, then run these commands in PowerShell from the checkout.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
$indexer = ".\.venv\Scripts\book-index.exe"
& $indexer doctor
& $indexer "C:\path\to\books" --open
& $indexer ask "your topic or clue"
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

Use `--broad` to widen the print index or `--reference-index "prior-index.docx"` to focus on headings from an existing two-column Word index or pdf2index text file. References are derived from the current PDFs. Use a [review TOML file](sample.review.toml) with `--review` to preserve aliases, exclusions, pins, and label corrections across builds. The `crop` command can render the source region for an evidence ID.

## Build a separate command index

```powershell
book-index "C:\path\to\guides" --command-index --open
```

`--command-index` adds searchable and printable `command-index.html` and an editable `command-index.csv` to the regular build. Open **Command index** from the study index or the terminal path. Each reference links to the physical PDF page and identifies the source as native text or OCR.

The extractor recognizes single-line local inspection commands such as `ls -la`, `cat ./notes.txt`, and `Get-Content ".\notes.txt"`. It preserves arguments and quotes from extraction. Use the source link to verify OCR punctuation before copying. The command index covers a fixed set of local file and directory inspection commands.

## Compare with pdf2index

Use an existing pdf2index text export from the same PDF editions and order used to produce it. The comparison can run against a completed Book Indexer build.

```powershell
book-index "C:\path\to\books" --output-dir "C:\path\to\study"
book-index compare "C:\path\to\pdf2index.txt" --output-dir "C:\path\to\study" --legacy-locators pdf2index-0.1.0
```

For the published [pdf2index 0.1.0](https://pypi.org/project/pdf2index/), locator 1 identifies physical page 3. The `pdf2index-0.1.0` mode applies that offset. The default `printed` mode resolves printed labels for hand-edited or renumbered indexes. Use `--volume "1=Guide"` once per legacy volume when its numbering differs from the current print book key. An in-range locator can still point into the wrong volume if the mapping or edition differs.

Read `exam-report.txt` for the counts and `exam-report.json` for structured results. The report compares legacy headings with current print headings, and compares distinct heading plus physical-page pairs against the full current index. Unresolved legacy locators count toward heading overlap when their headings can be read, but are excluded from citation overlap.

To measure lookup quality, add `--exam-cues "path/to/cues.json"`. Use [sample.lookups.json](sample.lookups.json) as the format. Write cues independently of the generated headings and record all acceptable physical pages. Include paraphrases, image clues, and queries without a source. The report scores both indexes in exact and lexical modes and includes a Book Indexer full-text result. Heading overlap measures similarity between exports. The labeled lookups measure whether a reader would reach the right source.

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

OpenRouter reranks up to 12 already retrieved references for a lookup. Normal index generation runs locally, and the model uses page references from the local build. Use a synthetic index for your first hosted test.

## Verify a checkout

Install the source package, then run the tests and build the synthetic collection. With local English OCR installed, the benchmark expects all 68 targets, including 28 image-only targets.

```powershell
python -m unittest discover -s tests -v
python benchmark.py benchmark-data
book-index benchmark-data --output-dir index-output/synthetic
python benchmark.py benchmark-data --score index-output/synthetic/index.csv --require all
book-index ask "Field marker 41" --index index-output/synthetic/index.json
```

For offline installation, prepare a wheelhouse for the target OS and Python version with `python -m pip wheel . -w wheelhouse`. Copy it to the offline machine and install with `python -m pip install --no-index --find-links wheelhouse book-indexer`. Set up Tesseract and any local model separately. See the [roadmap](ROADMAP.md) for the measured lookup results, remaining quality gates, and distribution licensing status.
