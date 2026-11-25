# Exam indexer roadmap

An exam lookup succeeds when a clue you can recall leads quickly to a source page that answers the question. The index needs exact identifiers, alternative wording, and evidence from figures as well as prose. The project ships synthetic examples and accepts private material as local input.

## Current release slice

| Workstream | Delivered | Verification |
| --- | --- | --- |
| PDF and OCR | Native geometry, optional full scan and image-region OCR, confidence, retry, and source-aware deduplication | Recover mixed, scanned, and rotated fixtures. Preserve source hashes and native results when OCR fails. |
| Retrieval | Exact identifiers and wordbooks, structural evidence, page keywords, and ranking across methods | Exercise exact punctuation, ambiguous numbers, alternate clues, and results with distractor pages. |
| Study output | Searchable offline HTML with full-page search, ranked print layout, evidence links, JSON, CSV, and text | Check searching and printing in Edge. Check that private source text renders as text. |
| Independent QA | Reproduce builds and challenge retrieval and output claims | Distinguish fixture recovery from useful rank, printed output from browser view, and physical fragments from actual viewer landing. |

## Next milestones

1. **Measure exam lookup quality.** Build a local set of roughly 40–60 paraphrased cues from multiple books and practice sessions. Write each cue before showing the answer. Label one or more acceptable physical pages, or mark the cue as having no direct source. Hold out a book or layout. Track top-one and top-three success, median lookup time, and false matches by cue type. Compare native, hybrid OCR, and the existing index on the same set. Keep the notes and labels outside the shared package.
2. **Recover harder visual evidence.** Add table header and cell associations, multi-line identifiers, low-confidence review crops, and rotated or low-resolution screenshot fixtures. Compare targeted and full-page OCR on recovery, runtime, and peak memory. Treat missing visual text and a misread digit as different failures. Require every accepted locator to land on the intended physical PDF page in the target viewer.
3. **Add durable review.** Store aliases, exclusions, pinned pages, and printed-label corrections as editable overrides. Route ambiguous clues, questionable OCR, and concepts without direct sources into a review queue. Resolve edits against fingerprints and evidence IDs, flag stale references, and retain an audit trail for manual changes.
4. **Make warm builds incremental.** Cache page extraction and OCR locally by fingerprint and settings. Version the ranking rules and keep manual edits outside the cache. Resume interrupted work, allow cache deletion, and publish a complete export set together. Measure warm rebuilds after editing one volume and after changing only a wordbook.
5. **Evaluate optional semantic ranking.** Use failed paraphrase lookups to decide whether a local reranker is worth testing. Give it snippets with evidence IDs and a bounded rubric. Keep locators derived from stored evidence, validate responses, and preserve CPU fallback. Enable it only if a held-out benchmark shows meaningful improvement in retrieval or cleanup time.
6. **Package for Windows.** Review dependency and model licenses, test a fresh install from a local wheelhouse, document Tesseract language setup, and verify offline execution and packaging hygiene. Add portable diagnostics for PDF viewers and record supported backend versions.

The first quality gate is 90% top-three on a representative held-out set, with results reported separately for exact identifiers, scenario cues, comparisons, and visual lookups. The synthetic regression set is useful for detecting extraction breakage. The representative benchmark must also test distractors, search time, and print size.

## Match the pdf2index study workflow

Use the saved pdf2index export as the reference for a dense alphabetical index. Compare it with the current focused print output and a broad profile on the same editions, volume order, and independently labeled cues. Record top-one and top-three recall, median manual lookup time, and printed page count for each output.

The first extraction experiment is optional offline KeyBERT-style page-level keyword generation using the upstream embedding model. Measure it alongside the deterministic methods before choosing which signals to include in a broad print profile. Evaluate acronym expansion, title phrases, and page-level keyword coverage separately. Measure whether the correct page enters the shortlist before comparing CPU, local model, and OpenRouter reranking.

## Implementation and pilot status

| Milestone | Available in the CLI | Still to verify or improve |
| --- | --- | --- |
| Lookup evaluation | `evaluate`, `lookup`, and `import-legacy` compare labeled physical-page hits, record automatic latency, and accept separate human timings. | Blinded human timings and a wider held-out set with image clues. |
| Visual evidence | Bounded multi-line identifiers, geometry-ordered Event ID table rows, low-resolution OCR regression, and fingerprint-checked evidence crops. | Multi-column tables outside the Event ID format, varied screenshots, and actual page-fragment landing in the target desktop PDF viewer. |
| Editorial review | TOML aliases, exclusions, pins, label corrections, and stale-edit and uncertain-evidence exports. | A visual editor and a cross-edition migration workflow. |
| Incremental builds | Per-page SQLite commits, extraction invalidation, explicit cache clearing, and atomic export bundles. | Larger-collection stress testing and sharing a cache across concurrent processes. |
| Semantic experiment | Lexical retrieval, managed offline Ollama, opt-in OpenRouter, validated response IDs, CPU fallback, and paired CPU/model evaluation. | Live model quality, latency, and license review before choosing a model. |
| Windows packaging | Wheelhouse installation, PDF association diagnostics, and clean-venv synthetic verification. | Distribution license and an independently tested release on another Windows machine. |

The private pilot contains 42 cues, with 33 mapped citations and 15 cited held-out cues. It uses existing citation notes and includes no human timings. Legacy, native, and hybrid retrieved 3/15, 5/15, and 5/15 in exact mode. Lexical mode retrieved 10/15 for each, with top-one results of 8/15 legacy and 6/15 for both native and hybrid. The legacy importer omits references outside the mapped books and other unresolved locators. The pilot covered text-oriented cues, so the equal native and hybrid scores do not measure their relative performance on visual lookups.

| Build mode | Wall time | Sampled process-tree peak |
| --- | ---: | ---: |
| Synthetic native | 0.63 s | 53.9 MiB |
| Synthetic hybrid OCR | 5.67 s | 115.2 MiB |
| Synthetic full-page OCR | 13.66 s | 133.0 MiB |
| Synthetic hybrid warm | 0.53 s | 52.9 MiB |

These are single local runs on 24 synthetic pages. On the 775-page private collection, hybrid OCR took about 482 seconds cold and 6.2 seconds warm, reusing all 775 pages. The held-out pilot is below the quality gate. Use the remaining misses to choose the next retrieval changes and expand the visual cue set before drawing conclusions about exam readiness.
