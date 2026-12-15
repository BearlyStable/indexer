# Changelog

## Unreleased

- A name set in monospace beside a word that says what it is (`the built-in function getattr`, `a module called shelve`, `the bisect module`) is a heading from its first use, because the author is teaching it there. Before, a name in monospace needed two uses, at least half of all its uses in monospace, so a built-in named once had no heading below `--detail full`. A word the book also uses as plain prose (`list`, `write`, `create`) needs two such introductions, or monospace for at least 15 percent of its uses; a word from the stop list (`else`) and `--detail compact` ask for two. The report names the reason as `introduced code`. On Think Python the authors' terms with a citation within a page rise from 61 to 64 percent at the default setting (right page among the first three tried: 56 to 60), from 53 to 56 at `--detail compact` and from 70 to 72 at `--detail full`, with 64 more headings at the default. The scores of The Linux Command Line and Pro Git do not change (6 and 1 more headings); a set of eight slide-style books gains 5 entries, four of them module names (`smb_login`, `autoroute`). Without the share rule, ordinary words such as `create` came in with sub-entries of their own.
- Section labels are left out: a title repeated over at least eight sections and used little anywhere else (`Expected Results`, `Module Objectives`, `Summing Up`) is neither a heading nor a sub-entry qualifier, unless it is in your `--terms` file. On the three public books this removes only TLCL's `Summing Up` and changes no score.
- Sub-entries. A heading found on more than twice the pages it may cite is divided by what those pages are about: `Kerberos – pass-the-ticket 8(136, 138, 155)`. A qualifier is another heading the page is titled, headed or marked with; each sub-entry cites up to three pages. `--subs N` sets how many a heading may have (3, 6 or 10 by detail level, 0 for none), and `--pages` cuts them before any heading. On two sets of practice exams the share of questions answered on the first page opened rose from 27 and 26 percent to 31 and 31 percent; the printed index is about half again as long. Sub-entries are printed as `Heading, sub-entry` in text and CSV and carry a `sub` key in JSON.
- Bold now marks the one or two best-ranked pages of a heading, the second only when it scores within 60 percent of the first. Before, it marked up to three pages the book had titled, defined or set in bold, and seldom anything else. With sub-entries in place the first page opened answered 35 and 33 percent of the practice questions instead of 31 and 31, and on Pro Git the author's page is among the first three tried for 56 instead of 52 percent of the terms. About 17 percent of references are now bold, instead of 6.
- A family of headings prints in one alphabetical run: sub-entries and longer headings that share the first words are sorted together. A sub-entry that repeats such a heading (`authentication, challenge` beside `authentication challenge`) is left out.
- Two spellings of one subject print once: a path with and without its final slash, and an all-lowercase plural with its singular. Names such as `getBeacons` and `getBeacon` stay apart.
- Word keeps a short family (up to eight entries) on one column and a longer one's heading with its first member. Checked in Word: an entry is never split, and a column opens with a bare family member only inside a family longer than that.
- `scripts/lookup_eval.py` matches an abbreviation heading only in the same capitals (`COM` is not `evil.com`), tries sub-entries whose qualifier is in the question first, and reads the `sub` key; `scripts/gold_eval.py` scores a sub-entry as `heading sub-entry`, the way it reads the author's sub-entries.
- The reading half of `terms.py` (tokens, occurrences, evidence bits) is now `reading.py`; `terms.py` keeps the detail levels and the choice of headings.
- The PDF never splits an entry between two columns or pages. A column that opens inside a family of headings repeats its heading as `heading (continued)`, a letter is never left alone at the foot of a column, and the columns of the last page (with `--letter-pages`, of each letter's last page) are balanced. Before, on one set of eight books, 75 of 78 columns opened mid-entry and 16 pages of the `--letter-pages` index had an empty right column. The PDF is now about one page longer.
- Words with `fi`, `fl` and `ff` can be found with the viewer's search; they were printed as ligature glyphs that search did not match. The running head prints its dash and ellipsis correctly instead of `·` and `-`.
- The Word file keeps each entry on one column, a heading with its first sub-heading, and balances the columns of the last page. Pagination in Word itself has not been checked.
- A spelled-out abbreviation such as `Berkeley Packet Filters (BPF)` is its own heading in the printed formats, not `– (BPF)` under `Berkeley Packet Filters`.
- `scripts/lookup_eval.py` also reports how many pages a reader opens before reaching an answer: the most specific heading in the question first, bold pages first.
- The printed formats are written by separate modules (`pdf`, `word`, `webpage`, `plain`, with `listing` shared); `render` only stages and publishes them.
- A book named like an output file (`index.pdf` in the output folder) was replaced by the index. The command now refuses such a build before reading the books, and checks again before writing.
- The output files are written into a private folder and published together. A file held open by another program leaves the previous index untouched, two runs never write into one folder at once, and files the previous run wrote but this one does not (`left-out.csv`, a format no longer asked for) are removed.
- A build that missed an input, could not open a book or failed OCR on some pages now exits with status 1. `report.txt` names the missing input and the failed PDF pages, and `index.json` says `"complete": false`.
- Page numbers no longer depend on the Python hash seed. When a footer prints two numbering sequences that fit equally well, the pages are cited by PDF page and the report says so. Two folios at the end of a book are no longer counted back over ten unnumbered pages.
- Exact identifiers in a table row at the same height on several pages (`Event ID 4611` to `4614`) were taken for a running header and lost. Lines in the body that name an exact identifier or a listed term are kept; footers and banners that repeat word for word are still removed.
- With `--terms`, pages before printed page 1 are searched for the listed terms and cited as `PDF n`. Nothing else is taken from them.
- The legend no longer says "printed page numbers" when some books are numbered by PDF page or by `--first-page`; the key then names the scheme of each book.
- A bold page inside a range no longer makes the whole range bold: `4, **5**, 6` instead of **4-6**. Plain text keeps `4-6`.
- `pdf2index` unlocks a PDF before counting its pages, so encrypted files with compressed object streams open with the right password.
- `pdf2index-chatgpt` could not save a login or a refreshed token.
- Failed model requests are counted in the `--ai` summary.
- `scripts/lookup_eval.py` reads exported labels such as `1:A-3` and `1:PDF 12` as one page; `1:=3-12` means the printed label `3-12`. The script is in the source archive, and the release checks run the tests from it.
- `--letter-pages` starts each letter on a new page in the PDF and the Word file, and in the HTML when it is printed. The title and key share the first page with the first letter. With `--pages` the breaks count toward the limit, so the printed index still fits.
- `--refs N` sets how many pages one heading may cite. The default stays 6 with `--detail compact`, 10 with `standard` and 16 with `full`, and it also applies with `--pages`. Pages where the book sets a term apart can bring a heading to twice that number; terms from `--terms` and exact lookups cite every page.
- `--pages N` fits the printed index into N pages. Every detail level is built at once, the weakest headings are cut first (the `full` level, then `standard`, then by weaker evidence, then by fewer pages cited), and what was cut is written to `left-out.csv`. Terms from `--terms`, model suggestions and exact lookups the books discuss are never cut. At the size of each detail level, the fitted index cites the author's pages for 1 to 5 points more of the terms on the three public books.
- `scripts/lookup_eval.py` checks whether a reader can find the answer to a question: for each question with known answer pages it reports whether a heading cites them and whether a heading from the question leads there.
- Locked PDFs are unlocked before their pages are counted. Books with encrypted object streams were reported as "not a PDF with pages" even with the right password.
- Command output is no longer taken for a table of contents: hash-cracker status, `ipconfig` and log lines with a repeated final number keep their pages in the index.
- Lines of code now contribute names: PowerShell cmdlets (`Set-DomainObject`, `Invoke-WebRequest`) and two-word CamelCase names (`CreateInstance`, `AllowTcpForwarding`) are headings from their first use, and a cmdlet is also listed under its bare name. `--detail compact` asks for a second use. On the three public books the scores are unchanged or one point higher, with 2 to 44 headings more; on two sets of slide-style books about 6 to 8 percent more headings, most of them real function, setting and cmdlet names.
- Terms listed with `--terms` are now found everywhere the books use them. Before, a term that appeared only in a line of code, or was written with symbols (`sekurlsa::pth`, `ipconfig /displaydns`), got no heading, and a listed plural did not match the plural in a code line. Words in code lines are matched only against your list, so nothing else changes.
- Names built from three or more joined words (`DisableRestrictedAdmin`, `getUserName`, `FileNotFoundError`) are headings from their first use, in prose and inside command lines. Before, only the typed command of a code line was considered, so parameter values, registry value names and API names there were never headings. `--detail compact` asks for a second use. On the three public books the scores are unchanged and 3 to 20 headings are added; on two sets of slide-style books about 3 percent more headings, about 1 percent of the new ones random strings.
- PowerShell cmdlets are also listed under the name after the verb: `Invoke-AADIntReconAsOutsider` can be found under `AADIntReconAsOutsider`, the way a question or a script may spell it. Only distinctive CamelCase names get the second entry (`ChildItem`, `SecureString`), not `Process` or `Content`.
- Email addresses and random-looking keys (API tokens, base32 secrets) are left out of the index unless they are in your `--terms` file.
- The output is reproducible: the same books give the same index on every run, whatever the Python hash seed.

## 0.2.0

A redesign around one job: a printable back-of-book index built from PDF books.

- `book-index BOOKS...` is the whole interface. It replaces the eleven subcommands, the collection manifest, review overrides, wordbooks, reranking and the legacy-index comparison.
- Headings are chosen from the evidence a human indexer uses: titles, bold and italic terms, definitions, abbreviations, names, commands, exact identifiers and phrases a page dwells on. The fixed starter-term list is gone.
- References cite printed page numbers, detected per book from headers and footers, including roman front matter and chapter-style numbers. `--first-page` and `--pdf-pages` override detection.
- Output is a two-column A4 or Letter PDF, an editable Word file, HTML with a filter box, text, CSV and JSON. Every heading records why it was kept. `report.txt` says how each book was read.
- `--detail compact|standard|full`, `--terms FILE` and `--ignore FILE` control what goes in.
- `--ai ollama:MODEL|claude|openrouter:MODEL|chatgpt:MODEL` adds model suggestions, verified against the page and cached.
- `scripts/gold_eval.py` scores an index against a book's own back-of-book index. The README reports the results.
- PyMuPDF is the only required dependency, held below version 2. `pdf2index`, the reimplementation of the original tool, moved its KeyBERT and pypdfium2 requirements to the `pdf2index` extra and lost its AI flags.
- The extraction cache moved to the user cache folder.

## 0.1.1

- Corrected locator tests to account for macOS temporary-directory symlinks and Windows short paths.

## 0.1.0

- One-command PDF indexing with automatic local OCR and resumable page extraction.
- Searchable and printable study index with physical page links, source evidence, and exact identifier lookup.
- Wordbooks, editable review overrides, evidence crops, and legacy-index comparison.
- Optional managed Ollama and OpenRouter reranking.
- Source and wheel distributions with SHA-256 checksums.
