# Roadmap

## Where the project stands

Version 0.2 does one thing: `book-index` turns PDF books into a printable back-of-book index that cites printed page numbers. Against the indexes that three authors made for their own books, the default setting finds 61 to 65 percent of the authors' terms on the right page. The README has the table and the method.

**Fixed, 14 December 2026.** A build could overwrite a source book named `index.pdf` when its folder was also the output folder. Every finding of the Windows review below is now fixed and covered by a regression test; see [the status after the fixes](#status-after-the-fixes).

## Priority

**Recall.** The index should contain everything a reader might need, including subjects they would not have thought to look for. A longer index costs paper and a few minutes of deleting lines. A missing heading costs a lookup that fails. When two changes trade one for the other, prefer recall, and measure both.

## Verified

- **CI** passes on Linux, Windows and macOS with Python 3.11 and 3.13, including the OCR tests against a real Tesseract.
- **Page numbering** was checked on about 4,000 pages of slide-style books with notes (three sets, 24 volumes): every volume was numbered, with one consistent offset per volume and no fallback to PDF positions.
- **Repeat builds** produced identical JSON on the two-volume Windows fixture and on *Think Python*. A footer with two competing numbering sequences produced different citations across Python hash seeds in the review below.
- **Contents and index pages** are told apart from command output: a dotted leader only counts when a page label follows it, and the page numbers must differ from line to line. Eight real pages in two sets had been dropped before; none are now, and the three public books skip the same pages as before.
- **Simulated exam lookups** (`scripts/lookup_eval.py`, pages opened). On two sets of practice questions for two sets of eight slide-style books (110 and 148 questions with answer pages), a reader following the default index opens the answer page first for 35 and 33 percent, within three pages for 48 and 45 percent, and never reaches it for 6 and 8 questions. Before sub-entries and the new bold rule the same index reached 27 and 26 percent first and 40 percent within three; the saved output of the original pdf2index reached 17 and 28 percent on the first set. The changes were tuned on these two sets, so each was kept only when the three public books did not get worse on the authors' indexes; Pro Git improved from 52 to 56 percent with the author's page among the first three tried. The remaining first-page misses are mostly questions whose words are not on the answer page (a screenshot, a registry path, a paraphrase) or whose most specific heading is a generic word. Answer pages were labelled by hand or by a model from the page text, so treat a few points as noise.
- **Lookups by question** (`scripts/lookup_eval.py`). On 69 practice questions with answer pages in one set of eight slide-style books, every answer page is cited. A heading that occurs in the question leads to it for 94 percent of them at the default setting and 99 percent with `--detail full`, within two pages. The page keys were partly hand-made and several were wrong, and a heading in a wrong option counts as a match, so read this as a rough guide.
- **Model suggestions** (`--ai claude`) raised the score on Think Python from 60 to 71 percent, measured on an earlier version and not repeated. The default is now 65 percent and `--detail full` 72 without a model. One book only, and a model may know it, so this is an upper bound for that version.

## Not yet verified

- **Scoring on slide-style books.** They have no index of their own, so only the page numbering and the noise were checked, not recall.
- **ChatGPT plan sign-in.** The account-save step is fixed and its round-trip test now runs in CI. Live sign-in remains unverified.

## Worth doing next

1. Recover ordinary words used as subjects (`testing`, `indentation`). They are most of the remaining misses and carry no typographic mark. Simple statistics (frequency, spread, page titles) do not separate them from noise: the best rules reached 6 to 10 percent precision, no better than `--detail full`. Model suggestions do help. A local embedding model is untested.
2. Merge inflected near-duplicates such as `acquire data` and `acquiring data`. Plurals of lowercase headings and trailing slashes are merged; verb forms and mixed case are not, because `getBeacon` and `getBeacons` are two names.
3. Cross-references: `SAM, see Security Account Manager`. Abbreviations are printed under both spellings with their pages, so this matters mainly for synonyms.
4. Sub-entry qualifiers still include some course boilerplate set in bold rather than as a title (`Option B`, `Red Team Tip`). Titles repeated over eight or more sections are now left out as section labels; extending the rule to bold callouts also removed real terms (`domain fronting`), and lowering the share to 60 percent removed `debugging` from Think Python, so both were left as they are.
5. Word cannot repeat a heading as `(continued)` at the top of a column; a family longer than eight entries may open a Word column with a bare `– member`. The PDF does repeat it.

## Windows code and application review

**14 December 2026 · version 0.2.0 · commit `6933307`.** The review covered the three console entry points, PDF input and cleaning, extraction, OCR, cache, numbering, heading selection, print budgeting, exports, optional providers, evaluation tools and release workflows. The source-overwrite case takes priority over recall tuning. The next two fixes should make a failed export distinguishable from a completed edition and keep uncertain locators off the printed page.

### Findings and regression checks

| Priority | Observed behavior and impact | Fix and acceptance check |
| --- | --- | --- |
| Critical | **A successful build can destroy its input.** A disposable twelve-page source named `index.pdf` became a one-page generated index, with a different SHA-256, after building into its parent folder. Exit code was 0. The CLI compares the output *directory* with each input, then the renderer replaces `directory/index.pdf`. | Resolve each intended destination before writing and reject collisions with any input. Exercise explicit paths, folders, globs and Windows path aliases. The command must exit nonzero and preserve every source byte. See `cli.main` and `render.write_all`. |
| High | **An output folder can contain two editions.** Holding the previous `index.docx` open on Windows caused the second build to exit 1 after publishing its new PDF. The JSON and report still described the first edition. A later successful text-only build also left the old JSON in place. The PDF writer uses the same `.index.pdf.part` name for every run in the directory. | Stage each run separately, serialize publication to a shared destination, and make the last complete edition identifiable. Test a locked second file, concurrent publishers, and a budgeted build followed by an unrestricted build. Retire only obsolete files owned by the previous build. See `render.write_pdf_atomically` and `write_all`. |
| High | **Ambiguous folios change between runs.** On twelve pages with footers reading `1 sheet 101` through `12 sheet 112`, the first physical page was cited as 101 with `PYTHONHASHSEED=1` and 1 with seed 2. Both runs switched sequences within the book. Each end of the line enters an unordered set, and the first equally supported offset wins. | Resolve competing sequences across the book. When support is tied, flag ambiguity and cite the physical page. Require identical exported locators across seeds and a review note for the tie. See `labels.candidates` and `consistent_runs`. |
| High | **A partial OCR build reports success.** A two-page fixture had a blank 3,500 × 3,500 pt scan area beyond the OCR raster limit and a usable native page. JSON marked the book `partial`, stdout counted both pages as indexed, and the process exited 0. Separately, a missing input alongside a good book returned 1 but its name was absent from `report.txt`. | Derive the exit status and persistent report from the same per-input and per-page outcomes. Keep surviving native evidence. Check exit code, failed physical page and missing filename together. See `build.read_books`, `build.harvest_pages`, `cli.main` and `render.write_report`. |
| High | **Repeated body rows erase requested subjects.** Four pages placed `Event ID 4611` through `Event ID 4614` at the same body height. All four entries disappeared, even with all four in `--terms`. Digit normalization made them look like one running header, and the filter removed them before identifier extraction. | Preserve substantive identifiers and user-listed matches at repeated body positions. Require four correct physical citations alongside a repeated footer that still gets suppressed. See `layout.running_lines` and `content_lines`. |
| High for `pdf2index` | **Some encrypted PDFs fail with the correct password.** An AES-256 fixture saved with PyMuPDF `use_objstms=1` passed through `book-index --password-stdin`. The same input and password gave “Expected a nonempty PDF” in `pdf2index --password-stdin --no-keybert`. The compatibility reader checks page count before authentication. | Use the authentication order already exercised in `extract.read_book`. Add the compressed-object fixture to `tests/test_upstream.py` and verify the first exported locator still refers to physical page 3. See `upstream.book_pages`. |
| High for ChatGPT users | **Account persistence is broken.** The existing encrypted account round-trip test errored on both Python versions. `chatgpt.Account.write` imports `atomic_write` from `cli`, and its call also supplies a third positional argument that the helper in `files` does not accept. Saving a login or refreshed token takes this path. | Use the current helper and signature. Run the existing round-trip test in CI with the `chatgpt` extra, then exercise refresh persistence and local logout with a synthetic account. No live credentials are needed for these regressions. |
| Medium | **The print legend can give the wrong numbering instructions.** Combining one book with detected folios and another with only PDF positions produced “Page numbers are the ones printed in the books.” A separate fixture with only its final two folios visible, 101 and 102, assigned 91–100 to ten earlier unnumbered pages. In another book, substantive material before printed page 1 disappeared even with its heading in `--terms`. | Identify the scheme beside each book in the key. Bound extrapolation and provide physical references for substantive pages without a reliable folio. Check the printed key and the individual JSON locators. See `render.legend`, `labels.fill`, `labels.resolve` and `build.harvest_pages`. |
| Medium | **The lookup evaluator misreads labels that the app exports.** `1:A-3` looks up labels `A` and `3`. `1:3-12` expands to ten integer pages even if the book prints the single chapter label `3-12`. `1:PDF 12` is rejected. This can both hide correct citations and award false matches. | Give exact labels an unambiguous representation and retain numeric range support. Round-trip all three labels from generated JSON, including a decoy heading on plain page 3. See `scripts/lookup_eval.py`, `parse_pages` and `expand`. |
| Medium | **The source archive omits a documented evaluation tool.** Both release checks passed. Running the shipped `tests.test_lookup_eval` from the unpacked source archive then raised `FileNotFoundError` for `scripts/lookup_eval.py`. The manifest and release checker include only `gold_eval.py` from that directory. | Ship the lookup evaluator, require its presence in the archive, and run test discovery from the extracted source distribution in release CI. See `MANIFEST.in`, `scripts/check_release.py` and `tests/test_lookup_eval.py`. |

### Status after the fixes

Each finding was reproduced on the reviewed commit before it was fixed, and each fix has a regression test that fails on that commit. The suite grew from 105 to 120 tests; all pass on Windows with Python 3.13, also when run from the unpacked source archive. Native builds of three private course collections (23 books, about 4,400 pages) gave the same headings, citations and `index.txt` as before the fixes, and the same number of printed pages. The page labels of all 23 books were unchanged.

| Finding | Fix |
| --- | --- |
| Source overwrite | Every destination is compared with every input (`os.path.samefile`, so short names, case and links count) before reading and again before writing. The command exits 2 and the source is untouched. |
| Two editions in one folder | Files are written to a private staging folder and published together under an OS lock. If one destination is held open, everything moves back and the command names the file. Files the previous run listed in its `report.txt` but this run does not write are removed. Checked with a real Windows lock on `index.docx`: exit 1 and all seven files byte-identical. |
| Ambiguous folios | Candidates are ranked in a fixed order, ties go to the offset more pages support, and an exact tie leaves the page unnumbered with a note in the report. Identical labels under four hash seeds. Backward inference from the first folio is limited to three pages, as forward inference was. |
| Partial OCR reported as success | The exit status, `report.txt` and `index.json` (`complete`) come from the same per-book status. Missing inputs and failed PDF pages are named. |
| Repeated body rows | A line at a running position is kept when it is in the body, its exact text differs from page to page, and it names an exact identifier or a listed term. |
| `pdf2index` encrypted object streams | Unlock before counting pages. |
| ChatGPT account save | Uses `files.atomic_write`. CI installs the `chatgpt` extra. |
| Legend | One line per scheme when all books agree; otherwise the key names each book's scheme. With `--terms`, pages before printed page 1 are searched for the listed terms only and cited as `PDF n`. |
| Lookup evaluator | `A-3` and `PDF 12` are single labels, `3-12` is a range, `=3-12` is the exact label. |
| Source archive | Ships `lookup_eval.py`; the release checker requires both scripts and the release job runs the tests from the unpacked archive. |

Of the further improvements, the cache note for locked PDFs, precise bold ranges and failed-request counts are done. Profiling memory and repeated work on large CPU-only builds remains open.

### Windows test results

Windows 11 x64, build 26300. A clean source snapshot produced the wheel and source archive. The wheel was installed outside the checkout with PyMuPDF 1.26.7. Real OCR used Tesseract 5.5.0 with English data. The Python 3.13 parity test reused the installed optional CPU stack and cached model. Account tests used synthetic credentials and a mocked keyring.

| Check | Result |
| --- | --- |
| Python 3.13.17, complete suite with optional account dependencies and live upstream comparison | **104 passed, 1 error, 0 skipped** out of 105. The sole error was the account-save import. |
| Python 3.11.9, same wheel with optional account dependencies | **103 passed, 1 error, 1 skipped** out of 105. Same account error. The pinned upstream application requires Python 3.12 or newer, so its live comparison ran on 3.13. The earlier 3.11 run without account extras passed 101 with four skips. |
| Original `pdf2index` against the compatibility implementation | **Byte-for-byte match, 340 headings** across upstream's two sample books, revision `54529000fc4e96d419c4b57ad2200611bda18066`. Both ran all five strategies with the cached model offline. |
| Installed `book-index` module, two twelve-page synthetic volumes | A quoted glob plus a repeated path indexed each book once. One book required a password. All six formats and the report were written. CSV and JSON agreed on all 49 physical citations across 17 headings. Physical page 9 mapped to printed pages 7 and 47 in the respective volumes. Both input hashes and the cold/warm JSON comparisons matched. The cache held 24 pages. |
| OCR and print | With OCR enabled, a raster-only term was cited on physical pages 1 and 2, including a mixed page. Native-only mode retained the native caption on page 2. The real-engine rotation, crop, deduplication and small-text tests passed. The synthetic PDF opened as one A4 page with 12 bookmarks. The DOCX ZIP and XML parts parsed. |
| Packaging and host integration | Wheel and sdist passed `twine check --strict` and the archive allow-list/checksum check. Windows Application Control blocked the fresh 3.13 `book-index.exe` and `pdf2index.exe` launchers from the temporary environment (error 4551). The installed Python modules ran, and the 3.13 account launcher's help opened. Desktop Word failed COM activation with `0x80080005` before opening the DOCX, leaving Word pagination unverified. |

**Public-book recall.** With PDF pages 233–244 held out, the evaluator found 678 author main headings in Allen Downey's *Think Python*, second edition, version 2.4.1. The share with a citation within one printed page matched the README at every detail level. Standard produced one more heading than the README and full produced one fewer. This rerun covers one of the three published books. [Publisher's benchmark PDF](https://greenteapress.com/thinkpython2/thinkpython2.pdf)

| Detail | Headings | Main headings with a correct citation | Correct within first three pages tried | Subentries with a correct citation |
| --- | ---: | ---: | ---: | ---: |
| Compact | 602 | 53% | 50% | 34% |
| Standard | 813 | 61% | 56% | 38% |
| Full | 1,585 | 70% | 65% | 44% |

On the same public PDF, one default build with all exports took **5.35 s cold and 3.03 s warm**. The indexing process reached **84.2 and 79.8 MiB peak Windows working set**, respectively. It wrote seven A4 pages. These are single-machine measurements. Private-course recall, timed human lookups, physical printing and live hosted model quality were outside this run.

### Further improvements

- **Show what stays on disk.** The default SQLite cache contained 12 page records for the password-protected test volume, including readable source text. Explain this in the locked-PDF instructions and surface the existing `--no-cache` and `--clear-cache` controls there. [Extraction cache](book_indexer/cache.py)
- **Keep print emphasis precise.** A reference run with only page 2 marked primary prints the entire range **1–3** in bold. Split ranges at changes in emphasis so the paper index retains the distinction already present in CSV and JSON. [Reference rendering](book_indexer/render.py)
- **Count failed model requests.** One simulated provider error resulted in “0 pages asked” with no failure in the summary. Track attempts, successes and failures separately, including failures before the three-consecutive-error cutoff. [Suggestion reporting](book_indexer/suggest.py)
- **Reduce work on large CPU-only builds.** The build retains joined page text in `BookInfo.text` and collects page-text references for model suggestions even when suggestions are off. Budget mode repeats page-level evidence collection at each tier. Profile these paths on a multi-volume corpus and compare peak memory and output equality before changing the ranking rules. [Build pipeline](book_indexer/build.py) · [Heading selection](book_indexer/terms.py)

### Reproducing the review

From a clean checkout in a fresh Windows virtual environment, install `.[pdf2index,chatgpt]` and Tesseract English data. For live parity on Python 3.13, point `PDF2INDEX_UPSTREAM` at the checkout of revision `5452900` and cache `sentence-transformers/paraphrase-mpnet-base-v2` first. The ordinary suite skips parity when that variable is unset.

```powershell
python -m book_indexer --check
python -m unittest discover -s tests -t . -v
python -m unittest tests.test_chatgpt.ChatGPTTests.test_account_storage_is_encrypted_and_separate_for_each_registration -v
python -m unittest tests.test_upstream.UpstreamTests.test_matches_live_upstream_on_its_two_sample_books -v
python scripts/gold_eval.py "<thinkpython2.pdf>" --index-pages 233-244 --detail compact --detail standard --detail full
```

The following regression creates its own disposable input. On the reviewed commit it prints exit code 0 and `source preserved: False`. A fixed build should refuse the collision and print `True`.

```powershell
@'
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from book_indexer.cli import main
from tests.support import course_book, make_book

with TemporaryDirectory() as folder:
    source = Path(folder) / "index.pdf"
    pages, numbers = course_book()
    make_book(source, pages, numbers=numbers)
    before = sha256(source.read_bytes()).digest()
    try:
        code = main([str(source), "-o", folder, "--no-cache"])
    except SystemExit as result:
        code = result.code
    print("exit:", code, "source preserved:", before == sha256(source.read_bytes()).digest())
'@ | python -
```
