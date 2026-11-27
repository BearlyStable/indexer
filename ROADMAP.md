# Exam indexer roadmap

## Upstream compatibility

The primary deliverable is a continuation of Philipp Herkert’s pdf2index. An ordinary `pdf2index` build should reproduce upstream headings, spellings, book order, locators and text formatting on the same inputs with the same model and dependencies. Recheck that contract against the pinned upstream revision whenever extraction or selection changes.

Cleaning and build-time LLM assistance are opt-in. Compare newly recovered lookups, false headings, elapsed time and provider usage against the baseline on the same books. The paper workflow and measurements below apply to `book-index`. [Upstream baseline](https://gitlab.com/philipp.herkert/pdf2index/-/tree/54529000fc4e96d419c4b57ad2200611bda18066)

## Paper index goal

Help a reader turn a clue they remember during an open-book exam into the book and page that answers the question. The index should surface definitions, comparisons, defaults, exceptions, identifiers, and information found in tables or screenshots. It should leave out licensing marks, running headers, generic fragments, and incidental references that make the answer harder to find.

The exam deliverable is an A4 printed index. Searchable HTML is outside the exam requirements. The saved pdf2index output is the comparison baseline because it was used successfully in an exam. The user recalls a printed length of roughly 160 A4 pages. Track page count against that reference without treating it as a cap. Representative paper lookup success, lookup time, and cleanup effort determine whether a change is an improvement.

## What the reader takes into the exam

The reader prints `index.docx` on A4, looks up a remembered clue alphabetically, identifies the physical book from the key, and turns to a page that answers the question. Under each heading, citations always follow book number and then physical page order. One or more bold page labels can mark the strongest evidence without moving a citation. The current rule gives manual pins precedence, then emphasizes the highest-scoring pages when scores differ. Equally scored, unpinned pages use regular type.

The saved index is still the exam baseline. The first focused export lost cited pages on eight of the 13 mapped practice misses. The combined paper edition now preserves every distinct mapped legacy citation. The next decision is whether a reader can choose the answering page quickly among the additional entries. Set a target citation count per heading only after measuring that task.

Use one edition per course. Preserve useful headings and citations from the reader's proven index, then add subjects supported by the current books and workbooks. Use practice material to evaluate the paper edition separately from index generation. Track coverage of numbered pages alongside successful topic lookups. A citation somewhere on a page cannot establish that every topic on it is discoverable.

| ID | Requirement | How we will check it |
| --- | --- | --- |
| R1 | A reader can find the topic using the term, acronym, alternate wording, or identifier they are likely to remember. | Use independently written practice cues. Report misses by cue type and distinguish missing text, missing headings, and bad ranking. |
| R2 | References lead to substantive explanations, definitions, comparisons, or distinct worked examples. Keep citations in book and page order and mark preferred pages in bold. | Label acceptable pages independently. Score coverage under the attempted heading, its first three printed citations, and the pages tried using bold cues. Check ties across books and manual pins. |
| R3 | The A4 print index is quick to scan. Book numbers have a key, alphabetical headings are easy to find, and repeated printed labels fall back to unambiguous locators. | Print a representative sample. Time lookups with paper and source books. Record wrong-page visits, page count, and any layout issues. |
| R4 | A reader can navigate each cited locator in the physical edition they will carry. | Verify the key, front matter, workbooks, and numbering resets against paper copies. For every sampled `PDF n` fallback, demonstrate a usable paper mapping or record a locator failure and supply a verified correction before printing. |
| R5 | Useful terms in screenshots, scans, diagrams, and tables can enter the index. Questionable OCR is visible for review. | Label visual cues separately and verify extracted text, punctuation, and locator accuracy against the source. |
| R6 | Recognized watermarks, licensing text, repeating headers, and low-value entries stay out of the exam index. Repeated substantive evidence can still qualify. | Check representative pages for known noise. Have a reader classify a sample of printed headings and citations, then report junk rate and cleanup time. |
| R7 | Manual aliases, exclusions, preferred pages, and label corrections survive rebuilds and stale edits are reported. | Make representative edits, rebuild after a source change, and verify that remaining edits and references still resolve correctly. |
| R8 | A Windows user can build, inspect, and print an index locally. Build results distinguish skipped inputs, failures, and partial output. | Start in a fresh environment, build representative PDFs, and check diagnostic output. Confirm sources remain byte-for-byte unchanged. |
| R9 | A separate command reference is available when requested. The current scope is supported local shell inspection commands with source links. | Verify provenance and argument accuracy on native and OCR fixtures. Evaluate wrapped lines and table layouts as separate coverage gaps. |

## Delivery order and exit checks

| Order | Work | Evidence needed to move on |
| --- | --- | --- |
| 1. Establish the paper baseline | Recheck the 14 marked misses in the physical editions. Record the clue, the heading a reader would try, every verified answer page, and a short reason the page answers it. Record unresolved citations and genuinely unsourced questions separately. Include some successful legacy lookups to catch regressions. | A private development set with verified answers and a timed sample using the saved index. Freeze the editions, book key, A4 print settings, and a lookup time limit for both indexes. |
| 2. Recover missing answers | Trace each verified miss from the paper heading back to the evidence. For absent text, inspect extraction, OCR or table layout. If text is present, inspect candidate generation and print filtering. For an unfamiliar heading, try a second alphabetical entry or a “see” reference. For a buried answer, check emphasis and editorial pins. | Rebuild a synthetic regression for each distinct cause. An expected page must appear under the attempted heading in the Word export. A reader must be able to follow any cross-reference on paper. |
| 3. Prepare a printable edition | Correct ambiguous labels, check repeated and low-confidence entries, and remove sampled junk. Test corrections after a rebuild. Print representative dense and sparse sections at actual A4 size. | Legible book key, bold labels and row breaks. Verify all sampled locators in the paper books. Count printed A4 pages at the same settings and record editing minutes, sampled headings and citations rejected. |
| 4. Decide exam readiness | Run the paper trial below with independently written held-out cues. Compare the focused print edition with the saved legacy edition on the same source books. | Publish a local scorecard with the agreed lookup-time and cleanup limits, misses, and a decision about which edition to carry. If a gate fails, fix the identified cause on development cases and reserve fresh cues for the next decision. |

### Paper trial and decision

- Prepare roughly 40–60 independent cues across books. Include acronyms, paraphrases, exact identifiers, defaults and exceptions, table and screenshot clues, plus some questions with no direct source. Declare development and held-out sets before tuning. Verify acceptable physical pages without consulting either index. Keep private notes, evidence, and timings outside the shared project.
- For a repeatable diagnostic, supply the heading a reader would try before seeing either index. `--ranking print` checks that heading, its visible citation order, the first acceptable position, and bold pages. Inspect missing headings separately from headings with missing or buried pages. Exact, lexical and full-text scores describe digital preparation.
- For the exam decision, start the timer with the cue and stop when the reader identifies the answering passage in the physical book. Record the attempted heading, pages visited, timeouts, wrong turns, and whether bold helped. Counterbalance which index is used first across cues or readers to reduce recall effects. Measure success within the time limit and within three **actual page visits**, then median time for successful lookups with the timeout count alongside it. Report native, visual and no-source cases separately.
- The provisional target is an acceptable answer within three visits on **90% of source-backed held-out cues**, with every sampled locator verified on paper. Compare success, time and cleanup with the saved index. Agree the time and effort limits from the baseline before opening the held-out results. Record print length alongside the remembered 160-page edition. Changing the number of citations or adopting a broader print profile requires measured gains on the paper task.

### Work after the paper trial

Keep the Windows CPU and local OCR build usable throughout. Explore broader keywords or a model only for a diagnosed coverage or emphasis problem. Offline search, evidence crops and review tools can support preparation. The separate command index has its own accuracy checks. Resolve distribution licensing before a public release.

## Current evidence

| Check | Result and limitation |
| --- | --- |
| Synthetic recovery | The full OCR index found 68/68 targets. Checking the focused printed headings initially found only 28/68. Preserving layout evidence during merging and retaining explicitly labeled codes brought the print result to 68/68, including all 28 image-only targets. These exact-heading fixtures serve as regressions. |
| Early private lookup pilot | The saved index, native build, and hybrid build each returned an acceptable page in the top three for 10 of 15 held-out lexical cues. The largely text-based cues came from existing citation notes. Human lookup time and broad visual coverage remain unmeasured. |
| Focused print build | One native run over eight PDFs produced 1,599 headings with zero recognized license-marker phrases in the print text. A human review of other low-value headings and missing material remains open. |
| Practice-notes comparison | Of 163 practice questions, 110 had mapped citations. Among the 14 marked misses, 13 had citations. For those 13, some matching heading reached a cited page in 13 cases for pdf2index and five for the focused print index. A lexical simulation reached a cited page in the first three references in five and one cases respectively. The cited pages came from course-index notes, so treat these results as a diagnostic. |
| Combined paper editions | One eight-volume edition retained all 37,560 distinct mapped legacy citations and printed on 105 A4 pages. Across 110 cited practice topics, some matching heading reached a cited page for 89 with the combined edition and 87 with the saved index. Trying bold citations first reached one within three simulated visits for 36 versus 30 overall and four versus five on the 13 marked misses. A second eight-volume edition printed on 34 A4 pages and covered 1,539 of 1,548 numbered pages. Its nine outstanding pages have a review sheet. Neither edition has a timed human result. |
| A4 layout and navigation | Desktop Word rendered the 68-heading synthetic index on four A4 pages. The letter heading repeated on a continuation page, and a separate two-book example showed tied strongest pages in bold. Tests check physical page numbers and link fragments. Timed navigation in the actual paper books remains open. |
| Local build performance | On a 775-page private collection, a recorded hybrid build took about 482 seconds cold and 6 seconds warm. On 24 synthetic pages, measured runs were about 0.6 seconds native, 5.7 seconds hybrid, and 13.7 seconds full-page OCR. These are single-machine observations. |

The CLI already has text, Word, HTML, CSV, and JSON exports, OCR, a page cache, durable TOML overrides, an optional command index, and comparison and evaluation commands. See the [README](README.md) for use and setup.
