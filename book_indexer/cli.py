import argparse
from contextlib import nullcontext
import csv
from getpass import GetPassWarning, getpass
from glob import glob
from hashlib import file_digest
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import tomllib
import warnings
import webbrowser
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import pymupdf

from .candidates import METHODS, Wordbooks
from .cache import ExtractionCache, extraction_key
from .cleaning import CLEANING_VERSION, clean_for_index
from .command_index import command_rows
from .evaluate import evaluate, evaluate_index, key, legacy_references, lookup_rows, page_key, read_targets
from .html_export import locator, write_html
from .native import extract, indexable_pages, line_evidence, merge_occurrences, occurrences
from .ocr import OCRSettings, available_languages, find_tesseract
from .paper import paper_edition
from .print_index import book_numbers, build_print_index, reference_terms, write_docx, write_text
from .review import Review
from .rerank import LocalReranker, OpenRouterReranker
from .semantic import DEFAULT_MODEL, PageKeywords


FIELDS = ("term", "volume", "physical_page", "embedded_label", "printed_label", "label_status",
          "page_uri", "document_sha256", "evidence_id", "bbox", "evidence", "source", "role", "score", "methods",
          "ocr_confidence", "needs_review", "pinned", "roles")


def inputs(patterns, manifest, report):
    seen = set()
    if manifest:
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        volumes = data.get("volume")
        if not isinstance(volumes, list) or not volumes:
            raise ValueError("Manifest requires at least one [[volume]]")
        items = []
        for volume in volumes:
            if not isinstance(volume, dict):
                raise ValueError("Each volume must be a table")
            if not isinstance(volume.get("path"), str) or not volume["path"]:
                raise ValueError("Each volume requires a path")
            path = manifest.parent / volume["path"]
            alias = volume.get("alias", path.stem)
            labels = volume.get("printed_labels", {})
            if not isinstance(alias, str) or not alias.strip() or not isinstance(labels, dict):
                raise ValueError("Invalid volume alias or printed_labels")
            if any(not key.isascii() or not key.isdecimal() or int(key) < 1
                   or not isinstance(value, str) or not value.strip() for key, value in labels.items()):
                raise ValueError("Printed label overrides require positive page numbers and nonempty strings")
            items.append((path, alias, {int(key): value for key, value in labels.items()}))
    else:
        items = []
        for pattern in patterns:
            path = Path(pattern)
            if path.is_dir():
                matches = [str(child) for child in path.iterdir() if child.is_file() and child.suffix.casefold() == ".pdf"]
            elif path.is_file():
                matches = [pattern]
            else:
                matches = [name for name in glob(pattern, recursive=True) if Path(name).is_file()]
            matches.sort(key=lambda name: (name.casefold(), name))
            if not matches:
                items.append((None, pattern, {}))
            items.extend((Path(name), Path(name).stem, {}) for name in matches)
    for path, alias, labels in items:
        if path is None:
            report.append(dict(input=alias, status="missing"))
            continue
        path = path.resolve()
        key = os.path.normcase(str(path))
        if key in seen:
            report.append(dict(input=str(path), status="duplicate path"))
        elif not path.is_file():
            report.append(dict(input=str(path), status="missing"))
        else:
            seen.add(key)
            yield path, alias, labels


def unlock_password(document, passwords, alias, *, prompt=True):
    if not document.needs_pass:
        return ""
    for password in passwords:
        if document.authenticate(password):
            return password
    if not prompt:
        return None
    for _ in range(3):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                password = getpass(f"Password for {alias} (Enter to skip): ")
        except (EOFError, GetPassWarning):
            return None
        if not password:
            return None
        if document.authenticate(password):
            passwords.insert(0, password)
            return password
        print("Incorrect password.", file=sys.stderr)
    return None


def authenticate(document, passwords, alias):
    return unlock_password(document, passwords, alias) is not None


def atomic_write(path, writer, encoding="utf-8"):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding=encoding, newline="", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            writer(stream)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def export(output, rows, report, methods, search_pages, ocr, audit, broad, preferred, commands=None,
           *, semantic_model=None):
    def csv_output(stream):
        writer = csv.DictWriter(stream, FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    def command_csv(stream):
        fields = ("command", "volume", "physical_page", "printed_label", "page_uri", "source",
                  "ocr_confidence", "needs_review", "bbox")
        writer = csv.DictWriter(stream, fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(dict(row, command=row["term"]) for row in commands)

    output.mkdir(parents=True, exist_ok=True)
    printable = build_print_index(rows, report, broad, preferred)
    ocr_settings = (dict(language=ocr.language, dpi=ocr.dpi, retry_dpi=ocr.retry_dpi,
                         timeout=ocr.timeout, mode="full-page" if ocr.full_page else "hybrid")
                    if ocr else None)
    queue = [row for row in rows if row["needs_review"]]
    with TemporaryDirectory(dir=output) as temporary:
        staging = Path(temporary)
        atomic_write(staging / "index.csv", csv_output, "utf-8-sig")
        atomic_write(staging / "index.txt", lambda stream: write_text(stream, printable))
        write_docx(staging / "index.docx", printable)
        atomic_write(staging / "index.html",
                     lambda stream: write_html(stream, rows, search_pages, command_link=commands is not None))
        atomic_write(staging / "index.json", lambda stream: json.dump(
            {"references": rows, "pages": search_pages, "print_headings": printable.page_map()},
            stream, ensure_ascii=False))
        atomic_write(staging / "review.json", lambda stream: json.dump(
            {**audit, "uncertain_references": queue}, stream, ensure_ascii=False, indent=2))
        files = ("index.csv", "index.txt", "index.docx", "index.html", "index.json", "review.json")
        if commands is not None:
            atomic_write(staging / "command-index.html", lambda stream: write_html(stream, commands, [], commands=True))
            atomic_write(staging / "command-index.csv", command_csv, "utf-8-sig")
            files += ("command-index.html", "command-index.csv")
        digests = {}
        for name in files:
            with (staging / name).open("rb") as stream:
                digests[name] = file_digest(stream, "sha256").hexdigest()
        atomic_write(staging / "build-report.json", lambda stream: json.dump(
            {"inputs": report, "references": len(rows), "printed_entries": len(printable.headings),
             "command_references": None if commands is None else len(commands),
             "methods": sorted(methods | ({"keybert"} if semantic_model else set())),
             "print_profile": "pdf2index" if semantic_model else "broad" if broad else "focused",
             "semantic_model": semantic_model, "ranking_version": 2, "ocr": ocr_settings,
             "exports_sha256": digests}, stream, indent=2))
        published = (*files, "build-report.json")
        with ZipFile(staging / "index-bundle.zip", "w", compression=ZIP_DEFLATED) as bundle:
            for name in published:
                bundle.write(staging / name, name)
        for name in (*published, "index-bundle.zip"):
            (staging / name).replace(output / name)


def build(args, methods, wordbooks, ocr, review, cache, semantic=None):
    report, rows, passwords, search_pages, uncertain = [], [], [], [], []
    commands = [] if args.command_index else None
    settings = extraction_key(ocr) if cache else None
    cleaned_settings = extraction_key(ocr, CLEANING_VERSION) if settings and not args.no_clean else None
    if cache and settings is None:
        print("OCR cache bypassed because language data could not be fingerprinted.", file=sys.stderr)
    try:
        for path, alias, labels in inputs(args.pdf, args.manifest, report):
            record = dict(input=str(path), volume=alias)
            report.append(record)
            if args.quick:
                print(f"Indexing {alias}...", flush=True)
            try:
                with path.open("rb") as stream:
                    digest = file_digest(stream, "sha256").hexdigest()
                with pymupdf.open(path) as document:
                    if not document.is_pdf or not document.page_count:
                        raise ValueError("Expected a nonempty PDF")
                    if not authenticate(document, passwords, alias):
                        record.update(status="locked")
                        continue
                    if any(page > document.page_count for page in labels):
                        raise ValueError("Printed label override exceeds page count")
                    cleaning = clean_for_index(document) if not args.no_clean else {"status": "disabled"}
                    record["cleaning"] = cleaning
                    page_settings = cleaned_settings if cleaning.get("overlays") or cleaning.get("annotations") else settings
                    labels.update(review.labels_for(digest, document.page_count))
                    hits = 0

                    def load(number):
                        nonlocal hits
                        page = cache.read(digest, page_settings, number)
                        hits += page is not None
                        return page

                    def save(page):
                        cache.write(digest, page_settings, page)

                    pages = extract(document, labels, ocr, load=load if settings else None,
                                    save=save if settings else None)
                    record["cache_hits"] = hits
                    rows.extend(list(occurrences(path, alias, digest, pages, methods, wordbooks, semantic)))
                    if commands is not None:
                        for page in pages:
                            commands.extend(command_rows(path, alias, digest, page, page.lines))
                    uncertain.extend(line_evidence(path, alias, digest, page, line)
                                     for page in pages for line in page.lines if line.review)
                    search_pages.extend(dict(volume=alias, physical_page=page.number, printed_label=page.printed,
                                             label_status=page.label_status, page_uri=f"{path.as_uri()}#page={page.number}",
                                             text="\n".join(line.text for line in lines))
                                        for page, lines in indexable_pages(pages))
                status = "partial" if any(page.ocr_errors for page in pages) else "indexed"
                record.update(status=status, document_sha256=digest, pages=[
                    dict(physical_page=page.number, embedded_label=page.embedded, printed_label=page.printed,
                         label_status=page.label_status, candidates=sorted(page.folios),
                         native_lines=sum(line.source == "native" for line in page.lines),
                         ocr_lines=sum(line.source != "native" for line in page.lines),
                         ocr_review_lines=sum(line.review for line in page.lines),
                         ocr_regions=page.ocr_regions, ocr_retries=page.ocr_retries,
                         ocr_empty=page.ocr_empty, ocr_errors=page.ocr_errors)
                    for page in pages])
            except (OSError, RuntimeError, ValueError) as error:
                record.update(status="failed", reason=str(error))
    except (OSError, ValueError) as error:
        report.append(dict(input=str(args.manifest), status="failed", reason=str(error)))
    finally:
        passwords.clear()
    reviewed = list(merge_occurrences(review.edit(rows)))
    audit = review.audit()
    audit["uncertain_lines"] = uncertain
    audit["uncertain_labels"] = [dict(volume=item["volume"], document_sha256=item["document_sha256"], **page)
                                 for item in report for page in item.get("pages", [])
                                 if page["label_status"] in {"ambiguous", "conflict", "uncertain"}]
    preferred = {term.casefold() for term in wordbooks.terms.values()} if args.reference_index else None
    if commands is not None:
        commands.sort(key=lambda row: (row["term"].casefold(), row["term"], row["volume"], row["physical_page"]))
    semantic_model = (args.pdf2index_model or DEFAULT_MODEL) if semantic is not None else None
    export(args.output_dir, reviewed, report, methods, search_pages, ocr, audit,
           args.broad or semantic is not None, preferred, commands, semantic_model=semantic_model)
    if args.exam_cues:
        exam_report(args, report)
    for item in report:
        print(f'{item["status"]}  {item["input"]}', file=sys.stderr)
    if audit["stale_labels"] or audit["stale_pins"]:
        print("Some review edits could not be applied. See review.json.", file=sys.stderr)
    return int(bool(audit["stale_labels"] or audit["stale_pins"]) or
               any(item["status"] not in {"indexed", "duplicate path"} for item in report))


def describe_ocr():
    executable = find_tesseract()
    if not executable:
        print("Tesseract unavailable. Native indexing is available.")
        return
    try:
        languages = available_languages(executable)
    except RuntimeError as error:
        print(f"Tesseract language check failed: {error}")
        return
    print(f"Tesseract languages: {', '.join(sorted(languages)) or 'none'}")


def describe_pdf_viewer():
    if os.name != "nt":
        return
    import winreg
    locations = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice", "ProgId"),
        (winreg.HKEY_CLASSES_ROOT, ".pdf", ""),
    )
    for hive, path, name in locations:
        try:
            with winreg.OpenKey(hive, path) as key:
                handler = winreg.QueryValueEx(key, name)[0]
            if handler:
                print(f"Windows PDF association: {handler}")
                return
        except OSError:
            continue
    print("Windows PDF association unavailable")


def configure_ocr(args):
    if args.no_ocr or not (args.ocr or args.ocr_all or args.quick):
        if any(value is not None for value in (args.ocr_languages, args.ocr_timeout, args.ocr_dpi, args.ocr_retry_dpi)):
            raise ValueError("OCR settings require --ocr or --ocr-all")
        return None
    language = args.ocr_languages if args.ocr_languages is not None else "eng"
    timeout = args.ocr_timeout if args.ocr_timeout is not None else 30.0
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("OCR timeout must be a finite positive number")
    try:
        executable = find_tesseract()
        if not executable:
            raise RuntimeError("Tesseract could not be found")
        available = set(available_languages(executable))
        if args.quick and args.ocr_languages is None and "eng" not in available:
            language = next(iter(sorted(available - {"osd", "equ"})), "eng")
        missing = sorted(set(language.split("+")) - available)
        if missing:
            raise RuntimeError(f"Missing OCR languages: {', '.join(repr(code) for code in missing)}")
    except RuntimeError as error:
        if not args.quick or args.ocr or args.ocr_all or args.ocr_languages is not None:
            raise
        print(f"{error}. Using selectable PDF text. Run book-index doctor for OCR setup.", file=sys.stderr)
        return None
    settings = dict(executable=executable, language=language, timeout=timeout, full_page=args.ocr_all)
    if args.ocr_dpi is not None:
        settings["dpi"] = args.ocr_dpi
    if args.ocr_retry_dpi is not None:
        settings["retry_dpi"] = args.ocr_retry_dpi
    return OCRSettings(**settings)


def crop_evidence(args):
    data = json.loads(args.index.read_text(encoding="utf-8"))
    rows = data.get("references", data.get("uncertain_lines", []) + data.get("uncertain_references", []))
    row = next((row for row in rows if row["evidence_id"] == args.evidence_id), None)
    if row is None:
        raise ValueError("Evidence ID is absent from this index")
    if args.output.suffix.lower() != ".png":
        raise ValueError("Crop output must be a PNG")
    with args.pdf.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    if digest != row["document_sha256"]:
        raise ValueError("PDF fingerprint does not match the indexed source")
    with pymupdf.open(args.pdf) as document:
        if not authenticate(document, [], args.pdf.stem):
            raise ValueError("PDF is locked")
        number = row["physical_page"]
        if type(number) is not int or not 1 <= number <= document.page_count:
            raise ValueError("Invalid evidence page")
        page = document[number - 1]
        coordinates = [float(value) for value in row["bbox"].split()]
        if len(coordinates) != 4 or not all(math.isfinite(value) for value in coordinates):
            raise ValueError("Invalid evidence coordinates")
        clip = pymupdf.Rect(coordinates) * page.rotation_matrix
        clip = (clip + (-8, -8, 8, 8)) & page.rect
        if clip.is_empty or clip.get_area() > 900_000:
            raise ValueError("Evidence crop is empty or too large")
        image = page.get_pixmap(dpi=160, clip=clip, alpha=False).tobytes("png")
    temporary = None
    try:
        with NamedTemporaryFile(dir=args.output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(image)
        temporary.replace(args.output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def add_model_options(parser):
    model = parser.add_mutually_exclusive_group()
    model.add_argument("--ollama-model", help="rerank with a model installed in local Ollama")
    model.add_argument("--openrouter-model", help="send the cue and bounded excerpts to OpenRouter")
    parser.add_argument("--start-ollama", action="store_true", help="start and stop an isolated offline Ollama server")
    parser.add_argument("--openrouter-zdr", action="store_true", help="request zero-data-retention routing")
    parser.add_argument("--ai-timeout", type=float, default=20, help="model socket timeout in seconds")


def model_context(args):
    if args.start_ollama and not args.ollama_model:
        raise ValueError("--start-ollama requires --ollama-model")
    if args.openrouter_zdr and not args.openrouter_model:
        raise ValueError("--openrouter-zdr requires --openrouter-model")
    if not math.isfinite(args.ai_timeout) or args.ai_timeout <= 0:
        raise ValueError("--ai-timeout must be a finite positive number")
    if args.ollama_model:
        return LocalReranker(args.ollama_model, args.ai_timeout, start=args.start_ollama)
    if args.openrouter_model:
        return OpenRouterReranker(args.openrouter_model, os.environ.get("OPENROUTER_API_KEY"),
                                  zdr=args.openrouter_zdr, timeout=args.ai_timeout)
    return nullcontext()


def exam_report(args, report):
    index = args.output_dir / "index.json"
    legacy = args.legacy_index
    if legacy is None:
        legacy = next((path for path in args.reference_index if path.suffix.casefold() == ".txt"), None)
    input_paths = {path.resolve() for path in (legacy, args.exam_cues) if path}
    if input_paths & {
        (args.output_dir / name).resolve() for name in ("exam-report.txt", "exam-report.json")
    }:
        raise ValueError("Comparison inputs must differ from the comparison outputs")
    current = json.loads(index.read_text(encoding="utf-8"))
    sources = {}
    result = dict(legacy_locator_mode=None, legacy_volumes=None, legacy_unresolved=None,
                  print_heading_overlap=None, citation_overlap=None, comparisons=[])
    if legacy is not None:
        numbers = book_numbers(report)
        mappings = args.volume or [
            f'{numbers[Path(item["input"]).as_uri()]}={item["volume"]}' for item in report if "pages" in item
        ]
        converted = legacy_references(legacy, args.output_dir / "build-report.json", mappings, args.legacy_locators)
        sources["pdf2index"] = converted
        print_terms = current.get("print_headings")
        if print_terms is None:
            print_terms = reference_terms(args.output_dir / "index.txt")
        result.update(legacy_locator_mode=args.legacy_locators, legacy_volumes=mappings,
                      legacy_unresolved=converted["unresolved"], legacy_mapped=len(converted["references"]),
                      print_heading_overlap=overlap(set(converted["headings"]), {key(term) for term in print_terms}),
                      citation_overlap=overlap(citation_pairs(converted), citation_pairs(current)))
    sources["book-indexer"] = current
    if args.exam_cues:
        targets = read_targets(args.exam_cues)
        modes = ["exact", "lexical"]
        if "print_headings" in current:
            modes.insert(0, "print")
        else:
            result["print_evaluation_note"] = "Rebuild the current index to compare printed citation order."
        comparisons = result["comparisons"]
        for mode in modes:
            comparisons.extend(evaluate_index(targets, name, data, mode) for name, data in sources.items())
        comparisons.append(evaluate_index(targets, "book-indexer", current, "full-text"))
        with model_context(args) as reranker:
            if reranker:
                comparisons.append(evaluate_index(targets, "book-indexer", current, "full-text", reranker))

    atomic_write(args.output_dir / "exam-report.json",
                 lambda stream: json.dump(result, stream, ensure_ascii=False, indent=2))
    summary = args.output_dir / "exam-report.txt"
    atomic_write(summary, lambda stream: write_exam_summary(stream, result))
    print(f"Exam comparison: {summary.resolve()}")


def citation_pairs(data):
    return {(key(row["term"]), page_key(row)) for row in data["references"]}


def overlap(legacy, current):
    return dict(both=len(legacy & current), pdf2index_only=len(legacy - current),
                book_indexer_only=len(current - legacy))


def write_exam_summary(stream, report):
    stream.write("Exam lookup comparison\n")
    if report["legacy_locator_mode"]:
        stream.write(f"Legacy locator mode: {report['legacy_locator_mode']}\n")
        stream.write(f"Mapped legacy references: {report['legacy_mapped']}\n")
        stream.write(f"Unresolved legacy references: {report['legacy_unresolved']}\n")
        fields = (("Print headings", "print_heading_overlap"),
                  ("Full index heading and physical-page pairs", "citation_overlap"))
        for label, field in fields:
            counts = report[field]
            stream.write(f"{label}: {counts['both']} shared, {counts['pdf2index_only']} legacy only, "
                         f"{counts['book_indexer_only']} book-indexer only\n")
    if note := report.get("print_evaluation_note"):
        stream.write(note + "\n")
    for item in report["comparisons"]:
        rankings = item["summary"]
        model = f' + {item["model"]}' if item["model"] else ""
        stream.write(f'\n{item["index"]} / {item["ranking"]}{model}\n')
        if item["model_failure"]:
            stream.write(item["model_failure"] + "\n")
        for split in sorted({group["split"] for group in rankings}):
            groups = [group for group in rankings if group["split"] == split]
            scored = sum(group["scored"] for group in groups)
            one = sum(group["top_one"] for group in groups)
            three = sum(group["top_three"] for group in groups)
            stream.write(f"  {split}: top one {one}/{scored}, top three {three}/{scored}\n")


def add_legacy_mapping_options(parser):
    parser.add_argument("--volume", action="append", metavar="NUMBER=ALIAS",
                        help="map a legacy book number to a build volume (repeatable)")
    parser.add_argument("--legacy-locators", choices=("printed", "pdf2index-0.1.0"), default="printed",
                        help="use printed labels or the published pdf2index 0.1.0 page offset")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="book-index",
        description="Build, search, and compare study indexes from PDFs.",
        epilog='Use pdf2index for the original alphabetical text index. '
               'For study exports use book-index "path/to/books" --open.',
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser(
        "build", help="build an index from PDFs or a collection manifest",
        description="Build a subject index. The folder-first shortcut also enables auto OCR and caching.",
    )
    build_parser.add_argument("pdf", nargs="*", help="PDF paths, folders, or quoted globs")
    build_parser.add_argument("--manifest", type=Path, help="TOML collection in place of PDF paths")
    build_parser.add_argument("--output-dir", type=Path, default=Path("index-output"),
                              help="write exports to this directory (default: ./index-output)")
    build_parser.add_argument("--open", action="store_true", help="open the finished study index in your browser")
    build_parser.add_argument("--command-index", action="store_true",
                              help="also export supported local shell commands to searchable HTML and CSV")
    indexing = build_parser.add_argument_group("Subject index and review")
    indexing.add_argument("--method", action="append", choices=METHODS,
                              help="enable only selected methods (repeatable, default: all)")
    indexing.add_argument("--english-wordbook", action="append", type=Path, default=[],
                          help="add an English vocabulary file (repeatable)")
    indexing.add_argument("--technical-wordbook", action="append", type=Path, default=[],
                          help="add a technical vocabulary file (repeatable)")
    indexing.add_argument("--reference-index", action="append", type=Path, default=[],
                              help="use headings from an existing Word or pdf2index text index")
    indexing.add_argument("--review", type=Path, help="TOML editorial overrides")
    indexing.add_argument("--broad", action="store_true", help="include lower-signal entries in text and Word")
    indexing.add_argument("--print-profile", choices=("focused", "broad", "pdf2index"), default="focused",
                          help="choose a compact index, broad coverage, or broad coverage with local KeyBERT")
    indexing.add_argument("--pdf2index-model", help="Hugging Face model ID or local model directory for the pdf2index profile")
    extraction = build_parser.add_argument_group("Extraction and OCR")
    extraction.add_argument("--no-clean", action="store_true", help="skip in-memory overlay cleaning")
    caching = extraction.add_mutually_exclusive_group()
    caching.add_argument("--cache", type=Path, help="SQLite extraction cache path")
    caching.add_argument("--no-cache", action="store_true", help="disable the quick build cache")
    recognition = extraction.add_mutually_exclusive_group()
    recognition.add_argument("--ocr", action="store_true", help="OCR scans and image regions with local Tesseract")
    recognition.add_argument("--ocr-all", action="store_true", help="OCR every full page, including pages with native text")
    recognition.add_argument("--no-ocr", action="store_true", help="use selectable text only")
    extraction.add_argument("--ocr-languages", help="Tesseract languages joined with + (default: eng)")
    extraction.add_argument("--ocr-timeout", type=float, help="seconds per OCR attempt (default: 30)")
    extraction.add_argument("--ocr-dpi", type=int, help="initial render resolution (default: 200)")
    extraction.add_argument("--ocr-retry-dpi", type=int, help="retry resolution (default: 300, 0 disables)")
    comparison = build_parser.add_argument_group("Exam comparison (optional)")
    comparison.add_argument("--exam-cues", type=Path, help="evaluate a labeled lookup set after building")
    comparison.add_argument("--legacy-index", type=Path, help="compare this pdf2index text index in the exam report")
    add_legacy_mapping_options(comparison)
    add_model_options(comparison)
    paper = commands.add_parser("paper", help="make a two-column A4 edition with optional saved pdf2index citations")
    paper.add_argument("build_dir", type=Path, help="completed build containing index.json and build-report.json")
    paper.add_argument("--output-dir", type=Path, required=True)
    paper.add_argument("--title", default="Exam index")
    paper.add_argument("--keep-pdf2index", type=Path, help="retain the headings and mapped pages of a saved text index")
    paper.add_argument("--verify-word-index", type=Path,
                       help="add two-column Word index citations confirmed by current book labels and page text")
    paper.add_argument("--cover-pages", action="store_true",
                       help="try reliable subject candidates for numbered pages with no printed citation")
    add_legacy_mapping_options(paper)
    commands.add_parser("doctor", help="check PDF extraction, OCR, and the Windows PDF viewer")
    compare_parser = commands.add_parser("compare", help="compare a completed build with a pdf2index text index")
    compare_parser.add_argument("legacy_index", type=Path)
    compare_parser.add_argument("--output-dir", type=Path, default=Path("index-output"),
                                help="directory containing the completed build")
    compare_parser.add_argument("--exam-cues", type=Path, help="optional labeled lookup cues")
    add_legacy_mapping_options(compare_parser)
    add_model_options(compare_parser)
    clear_parser = commands.add_parser("clear-cache", help="clear a local extraction cache")
    clear_parser.add_argument("cache", type=Path)
    evaluate_parser = commands.add_parser("evaluate", help="score lookup results against labeled source pages")
    evaluate_parser.add_argument("targets", type=Path)
    evaluate_parser.add_argument("indices", nargs="+", type=Path)
    evaluate_parser.add_argument("--output", type=Path)
    evaluate_parser.add_argument("--ranking", choices=("exact", "lexical", "full-text", "print"), default="exact",
                                 help="print checks the citations under the chosen heading in their paper order")
    add_model_options(evaluate_parser)
    evaluate_parser.add_argument("--compare-cpu", action="store_true", help="include the CPU-only lexical baseline")
    lookup_parser = commands.add_parser("lookup", help="return matching source references as JSON")
    lookup_parser.add_argument("index", type=Path)
    lookup_parser.add_argument("query")
    lookup_parser.add_argument("--ranking", choices=("exact", "lexical", "full-text"), default="lexical")
    lookup_parser.add_argument("--limit", type=int, default=3)
    add_model_options(lookup_parser)
    ask_parser = commands.add_parser("ask", help="find study references in the latest default build")
    ask_parser.add_argument("query")
    ask_parser.add_argument("--index", type=Path, default=Path("index-output/index.json"))
    ask_parser.add_argument("--limit", type=int, default=3)
    add_model_options(ask_parser)
    ask_parser.set_defaults(ranking="full-text")
    legacy_parser = commands.add_parser("import-legacy", help="convert a pdf2index text export to physical-page JSON")
    legacy_parser.add_argument("index", type=Path)
    legacy_parser.add_argument("--page-map", type=Path, required=True)
    add_legacy_mapping_options(legacy_parser)
    legacy_parser.add_argument("--output", type=Path, required=True)
    crop_parser = commands.add_parser("crop", help="save the source region for an evidence ID")
    crop_parser.add_argument("pdf", type=Path)
    crop_parser.add_argument("--index", type=Path, required=True)
    crop_parser.add_argument("--evidence-id", required=True)
    crop_parser.add_argument("--output", type=Path, required=True)
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments:
        parser.print_help()
        return 0
    quick = arguments[0] not in commands.choices and arguments[0] not in {"-h", "--help"}
    args = parser.parse_args(["build", *arguments] if quick else arguments)
    args.quick = quick
    if args.command == "paper":
        try:
            if args.volume and not args.keep_pdf2index:
                raise ValueError("--volume maps books in a saved pdf2index file and requires --keep-pdf2index")
            result = paper_edition(args.build_dir, args.output_dir, args.title, args.keep_pdf2index,
                                   args.volume, args.legacy_locators, args.verify_word_index, args.cover_pages)
        except (OSError, BadZipFile, KeyError, TypeError, ValueError) as error:
            parser.exit(2, f"Could not prepare paper index: {error}\n")
        print(f"{result['headings']} headings, {result['citations']} citations, {result['a4_pages']} A4 pages. "
              f"Print index: {(args.output_dir / 'exam-index.pdf').resolve()}")
        if result["unresolved_legacy"]:
            print(f"{result['unresolved_legacy']} legacy locators could not be mapped.", file=sys.stderr)
        if result["source_issues"]:
            print("The source build was partial. See paper-report.json for affected inputs.", file=sys.stderr)
        if result["unresolved_legacy"] or result["source_issues"]:
            return 1
        return 0
    if args.command == "doctor":
        print(f"Python {sys.version.split()[0]}\nPyMuPDF {version('PyMuPDF')}\nNative PDF extraction available")
        describe_ocr()
        describe_pdf_viewer()
        return 0
    if args.command == "compare":
        try:
            if not args.exam_cues and (args.ollama_model or args.openrouter_model or args.start_ollama):
                raise ValueError("Model comparison requires --exam-cues")
            report = json.loads((args.output_dir / "build-report.json").read_text(encoding="utf-8"))
            exam_report(args, report["inputs"])
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
            parser.exit(2, f"Could not compare indices: {error}\n")
        return 0
    if args.command == "clear-cache":
        if args.cache.exists():
            try:
                cache = ExtractionCache(args.cache)
                try:
                    cache.clear()
                finally:
                    cache.close()
            except (OSError, sqlite3.Error) as error:
                parser.exit(1, f"Could not clear cache: {error}\n")
        return 0
    if args.command == "evaluate":
        try:
            if args.ranking == "print" and (args.ollama_model or args.openrouter_model):
                raise ValueError("Print evaluation uses the citation order already on paper")
            if args.output and args.output.resolve() in {path.resolve() for path in (args.targets, *args.indices)}:
                raise ValueError("Evaluation output must differ from all input files")
            with model_context(args) as reranker:
                if args.compare_cpu and not reranker:
                    raise ValueError("--compare-cpu requires a model")
                result = evaluate(args.targets, args.indices, "lexical" if reranker else args.ranking, reranker)
            if args.compare_cpu:
                result = evaluate(args.targets, args.indices, "lexical") + result
            if args.output:
                atomic_write(args.output, lambda stream: json.dump(result, stream, ensure_ascii=False, indent=2))
            else:
                print(json.dumps(result, ensure_ascii=True, indent=2))
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
            parser.exit(2, f"Could not evaluate index: {error}\n")
        return 0
    if args.command in {"lookup", "ask"}:
        try:
            data = json.loads(args.index.read_text(encoding="utf-8"))
            references = data["references"]
            if args.command == "ask":
                if not args.ollama_model and not args.openrouter_model:
                    args.ollama_model = os.environ.get("BOOK_INDEX_OLLAMA_MODEL")
                if args.ollama_model:
                    args.start_ollama = True
            with model_context(args) as reranker:
                result = lookup_rows(args.query, references, "full-text" if reranker else args.ranking,
                                     args.limit, reranker=reranker, pages=data.get("pages", ()))
            if reranker and reranker.failure:
                print(reranker.failure, file=sys.stderr)
            if args.command == "lookup":
                print(json.dumps(result, ensure_ascii=True, indent=2))
            elif result:
                for row in result:
                    print(f"{row['term']} | {locator(row)}")
                    if row.get("evidence"):
                        print(f"  {row['evidence']}")
                    print(f"  {row['page_uri']}")
            else:
                print("No matching references. Try a shorter clue or search full page text in index.html.")
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
            parser.exit(2, f"Could not search index: {error}\n")
        return 0
    if args.command == "import-legacy":
        try:
            if args.output.resolve() in {args.index.resolve(), args.page_map.resolve()}:
                raise ValueError("Legacy output must differ from all input files")
            if not args.volume:
                raise ValueError("Provide at least one --volume NUMBER=ALIAS mapping")
            result = legacy_references(args.index, args.page_map, args.volume, args.legacy_locators)
            atomic_write(args.output, lambda stream: json.dump(result, stream, ensure_ascii=False))
            print(f'{len(result["references"])} legacy references mapped, {result["unresolved"]} unresolved')
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
            parser.exit(2, f"Could not import legacy index: {error}\n")
        return 0
    if args.command == "crop":
        try:
            crop_evidence(args)
        except (OSError, RuntimeError, KeyError, TypeError, ValueError, AttributeError) as error:
            parser.exit(2, f"Could not render evidence: {error}\n")
        return 0
    if quick and not args.manifest and len(args.pdf) == 1 and Path(args.pdf[0]).suffix.casefold() == ".toml":
        args.manifest = Path(args.pdf.pop())
    if bool(args.pdf) == bool(args.manifest):
        parser.error("Supply PDF paths/globs or --manifest")
    if args.pdf2index_model and args.print_profile != "pdf2index":
        parser.error("--pdf2index-model requires --print-profile pdf2index")
    args.broad = args.broad or args.print_profile == "broad"
    if quick and not (args.cache or args.no_cache):
        args.cache = args.output_dir / "extraction.sqlite3"
    if quick and not args.exam_cues and os.environ.get("BOOK_INDEX_EXAM_CUES"):
        args.exam_cues = Path(os.environ["BOOK_INDEX_EXAM_CUES"])
    if quick and args.exam_cues and not args.legacy_index and len(args.pdf) == 1 and Path(args.pdf[0]).is_dir():
        legacy = Path(args.pdf[0]) / "index.txt"
        if legacy.is_file():
            args.legacy_index = legacy
    if not args.exam_cues and (args.legacy_index or args.ollama_model or args.openrouter_model
                              or args.start_ollama or args.openrouter_zdr):
        parser.error("Build-time AI and legacy comparison require --exam-cues")
    if quick and args.exam_cues and not args.ollama_model and not args.openrouter_model:
        args.ollama_model = os.environ.get("BOOK_INDEX_OLLAMA_MODEL")
    if quick and args.ollama_model:
        args.start_ollama = True
    generated = {"index.csv", "index.txt", "index.docx", "index.html", "index.json", "review.json",
                 "build-report.json", "index-bundle.zip", "exam-report.json", "exam-report.txt",
                 "command-index.html", "command-index.csv"}
    output_paths = {(args.output_dir / name).resolve() for name in generated}
    for path in (args.legacy_index, args.exam_cues, *args.reference_index):
        if path and path.resolve() in output_paths:
            parser.error("Comparison and reference inputs must be outside the generated export paths. "
                         "Choose a different --output-dir.")
    try:
        reference = [term for path in args.reference_index for term in reference_terms(path)]
        if args.reference_index and not reference:
            raise ValueError("No headings found in the supplied reference index")
        wordbooks = Wordbooks(args.english_wordbook, args.technical_wordbook, reference)
    except (OSError, BadZipFile, ValueError) as error:
        parser.exit(2, f"Could not load wordbooks: {error}\n")
    try:
        ocr = configure_ocr(args)
    except (RuntimeError, ValueError) as error:
        parser.exit(2, f"Could not configure OCR: {error}\n")
    semantic = None
    if args.print_profile == "pdf2index":
        try:
            print("Loading the local KeyBERT model...", file=sys.stderr, flush=True)
            semantic = PageKeywords(args.pdf2index_model or DEFAULT_MODEL)
        except (OSError, RuntimeError, ValueError) as error:
            parser.exit(2, f"Could not load the pdf2index model: {error}\n")
    try:
        if args.cache and args.cache.resolve() in output_paths:
            raise ValueError("Cache path must differ from the generated export files")
        review = Review(args.review)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Could not load review: {error}\n")
    cache = None
    try:
        if args.exam_cues:
            model_context(args)
        cache = ExtractionCache(args.cache) if args.cache else None
        if quick:
            mode = f"OCR ({ocr.language}) plus selectable text" if ocr else "selectable text"
            print(f"Building study index using {mode}...", flush=True)
        status = build(args, set(args.method or METHODS), wordbooks, ocr, review, cache, semantic)
        if args.command_index:
            print(f"Command index: {(args.output_dir / 'command-index.html').resolve()}")
        if quick or args.open:
            index = (args.output_dir / "index.html").resolve()
            print(f"{'Study index' if status == 0 else 'Partial study index'}: {index}")
            if quick:
                print(f"Print index: {index.with_suffix('.docx')}")
            if args.open and status == 0 and not webbrowser.open(index.as_uri()):
                print("Open the study index path above in your browser.", file=sys.stderr)
        return status
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(1, f"Could not write index: {error}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Build interrupted\n")
    finally:
        if cache:
            cache.close()
