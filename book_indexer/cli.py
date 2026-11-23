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
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf

from .candidates import METHODS, Wordbooks
from .cache import ExtractionCache, extraction_key
from .evaluate import evaluate, legacy_references, lookup_rows
from .html_export import locator, write_html
from .native import extract, line_evidence, merge_occurrences, occurrences
from .ocr import OCRSettings, available_languages, find_tesseract
from .review import Review
from .rerank import LocalReranker, OpenRouterReranker


FIELDS = ("term", "volume", "physical_page", "embedded_label", "printed_label", "label_status",
          "page_uri", "document_sha256", "evidence_id", "bbox", "evidence", "source", "role", "score", "methods",
          "ocr_confidence", "needs_review", "pinned")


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


def authenticate(document, passwords, alias):
    if not document.needs_pass:
        return True
    if any(document.authenticate(password) for password in passwords):
        return True
    for _ in range(3):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                password = getpass(f"Password for {alias} (Enter to skip): ")
        except (EOFError, GetPassWarning):
            return False
        if not password:
            return False
        if document.authenticate(password):
            passwords.insert(0, password)
            return True
        print("Incorrect password.", file=sys.stderr)
    return False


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


def export(output, rows, report, methods, search_pages, ocr, audit):
    def csv_output(stream):
        writer = csv.DictWriter(stream, FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    def text_output(stream):
        groups = {}
        for row in rows:
            display, locators = groups.setdefault(row["term"].casefold(), (row["term"], []))
            locators.append(locator(row))
        for display, locators in groups.values():
            stream.write(f"{display}    {'; '.join(locators)}\n")

    output.mkdir(parents=True, exist_ok=True)
    ocr_settings = (dict(language=ocr.language, dpi=ocr.dpi, retry_dpi=ocr.retry_dpi,
                         timeout=ocr.timeout, mode="full-page" if ocr.full_page else "hybrid")
                    if ocr else None)
    queue = [row for row in rows if row["needs_review"]]
    with TemporaryDirectory(dir=output) as temporary:
        staging = Path(temporary)
        atomic_write(staging / "index.csv", csv_output, "utf-8-sig")
        atomic_write(staging / "index.txt", text_output)
        atomic_write(staging / "index.html", lambda stream: write_html(stream, rows, search_pages))
        atomic_write(staging / "index.json", lambda stream: json.dump({"references": rows}, stream, ensure_ascii=False))
        atomic_write(staging / "review.json", lambda stream: json.dump(
            {**audit, "uncertain_references": queue}, stream, ensure_ascii=False, indent=2))
        files = ("index.csv", "index.txt", "index.html", "index.json", "review.json")
        digests = {}
        for name in files:
            with (staging / name).open("rb") as stream:
                digests[name] = file_digest(stream, "sha256").hexdigest()
        atomic_write(staging / "build-report.json", lambda stream: json.dump(
            {"inputs": report, "references": len(rows), "methods": sorted(methods),
             "ranking_version": 1, "ocr": ocr_settings, "exports_sha256": digests}, stream, indent=2))
        published = (*files, "build-report.json")
        with ZipFile(staging / "index-bundle.zip", "w", compression=ZIP_DEFLATED) as bundle:
            for name in published:
                bundle.write(staging / name, name)
        for name in (*published, "index-bundle.zip"):
            (staging / name).replace(output / name)


def build(args, methods, wordbooks, ocr, review, cache):
    report, rows, passwords, search_pages, uncertain = [], [], [], [], []
    settings = extraction_key(ocr) if cache else None
    if cache and settings is None:
        print("OCR cache bypassed because language data could not be fingerprinted.", file=sys.stderr)
    try:
        for path, alias, labels in inputs(args.pdf, args.manifest, report):
            record = dict(input=str(path), volume=alias)
            report.append(record)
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
                    labels.update(review.labels_for(digest, document.page_count))
                    hits = 0

                    def load(number):
                        nonlocal hits
                        page = cache.read(digest, settings, number)
                        hits += page is not None
                        return page

                    def save(page):
                        cache.write(digest, settings, page)

                    pages = extract(document, labels, ocr, load=load if settings else None,
                                    save=save if settings else None)
                    record["cache_hits"] = hits
                    rows.extend(list(occurrences(path, alias, digest, pages, methods, wordbooks)))
                    uncertain.extend(line_evidence(path, alias, digest, page, line)
                                     for page in pages for line in page.lines if line.review)
                    search_pages.extend(dict(volume=alias, physical_page=page.number, printed_label=page.printed,
                                             label_status=page.label_status, page_uri=f"{path.as_uri()}#page={page.number}",
                                             text="\n".join(line.text for line in page.lines)) for page in pages)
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
    export(args.output_dir, reviewed, report, methods, search_pages, ocr, audit)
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


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="book-index",
        epilog='Quick build: book-index "path/to/books" or book-index "path/to/books/*.pdf"',
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build")
    build_parser.add_argument("pdf", nargs="*", help="PDF paths, folders, or quoted globs")
    build_parser.add_argument("--manifest", type=Path)
    build_parser.add_argument("--output-dir", type=Path, default=Path("index-output"))
    build_parser.add_argument("--method", action="append", choices=METHODS,
                              help="enable only selected methods (repeatable, default: all)")
    build_parser.add_argument("--english-wordbook", action="append", type=Path, default=[])
    build_parser.add_argument("--technical-wordbook", action="append", type=Path, default=[])
    build_parser.add_argument("--review", type=Path, help="TOML editorial overrides")
    caching = build_parser.add_mutually_exclusive_group()
    caching.add_argument("--cache", type=Path, help="SQLite extraction cache path")
    caching.add_argument("--no-cache", action="store_true", help="disable the quick build cache")
    recognition = build_parser.add_mutually_exclusive_group()
    recognition.add_argument("--ocr", action="store_true", help="OCR scans and image regions with local Tesseract")
    recognition.add_argument("--ocr-all", action="store_true", help="OCR every full page, including pages with native text")
    recognition.add_argument("--no-ocr", action="store_true", help="use selectable text only")
    build_parser.add_argument("--open", action="store_true", help="open the finished study index in your browser")
    build_parser.add_argument("--ocr-languages", help="Tesseract languages joined with + (default: eng)")
    build_parser.add_argument("--ocr-timeout", type=float, help="seconds per OCR attempt (default: 30)")
    build_parser.add_argument("--ocr-dpi", type=int, help="initial render resolution (default: 200)")
    build_parser.add_argument("--ocr-retry-dpi", type=int, help="retry resolution (default: 300, 0 disables)")
    commands.add_parser("doctor")
    clear_parser = commands.add_parser("clear-cache")
    clear_parser.add_argument("cache", type=Path)
    evaluate_parser = commands.add_parser("evaluate")
    evaluate_parser.add_argument("targets", type=Path)
    evaluate_parser.add_argument("indices", nargs="+", type=Path)
    evaluate_parser.add_argument("--output", type=Path)
    evaluate_parser.add_argument("--ranking", choices=("exact", "lexical"), default="exact")
    add_model_options(evaluate_parser)
    evaluate_parser.add_argument("--compare-cpu", action="store_true", help="include the CPU-only lexical baseline")
    lookup_parser = commands.add_parser("lookup")
    lookup_parser.add_argument("index", type=Path)
    lookup_parser.add_argument("query")
    lookup_parser.add_argument("--ranking", choices=("exact", "lexical"), default="lexical")
    lookup_parser.add_argument("--limit", type=int, default=3)
    add_model_options(lookup_parser)
    ask_parser = commands.add_parser("ask", help="find study references in the latest default build")
    ask_parser.add_argument("query")
    ask_parser.add_argument("--index", type=Path, default=Path("index-output/index.json"))
    ask_parser.add_argument("--limit", type=int, default=3)
    add_model_options(ask_parser)
    ask_parser.set_defaults(ranking="lexical")
    legacy_parser = commands.add_parser("import-legacy")
    legacy_parser.add_argument("index", type=Path)
    legacy_parser.add_argument("--page-map", type=Path, required=True)
    legacy_parser.add_argument("--volume", action="append", required=True)
    legacy_parser.add_argument("--output", type=Path, required=True)
    crop_parser = commands.add_parser("crop")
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
    if args.command == "doctor":
        print(f"Python {sys.version.split()[0]}\nPyMuPDF {version('PyMuPDF')}\nNative PDF extraction available")
        describe_ocr()
        describe_pdf_viewer()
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
            references = json.loads(args.index.read_text(encoding="utf-8"))["references"]
            if args.command == "ask" and args.ollama_model:
                args.start_ollama = True
            with model_context(args) as reranker:
                result = lookup_rows(args.query, references, "lexical" if reranker else args.ranking,
                                     args.limit, reranker=reranker)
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
            result = legacy_references(args.index, args.page_map, args.volume)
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
    if quick and not (args.cache or args.no_cache):
        args.cache = args.output_dir / "extraction.sqlite3"
    try:
        wordbooks = Wordbooks(args.english_wordbook, args.technical_wordbook)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Could not load wordbooks: {error}\n")
    try:
        ocr = configure_ocr(args)
    except (RuntimeError, ValueError) as error:
        parser.exit(2, f"Could not configure OCR: {error}\n")
    try:
        if args.cache and args.cache.resolve().parent == args.output_dir.resolve() and args.cache.name in {
            "index.csv", "index.txt", "index.html", "index.json", "review.json", "build-report.json",
            "index-bundle.zip",
        }:
            raise ValueError("Cache path must differ from the generated export files")
        review = Review(args.review)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Could not load review: {error}\n")
    cache = None
    try:
        cache = ExtractionCache(args.cache) if args.cache else None
        if quick:
            mode = f"OCR ({ocr.language}) plus selectable text" if ocr else "selectable text"
            print(f"Building study index using {mode}...", flush=True)
        status = build(args, set(args.method or METHODS), wordbooks, ocr, review, cache)
        if quick or args.open:
            index = (args.output_dir / "index.html").resolve()
            print(f"{'Study index' if status == 0 else 'Partial study index'}: {index}")
            if args.open and status == 0 and not webbrowser.open(index.as_uri()):
                print("Open the study index path above in your browser.", file=sys.stderr)
        return status
    except (OSError, sqlite3.Error) as error:
        parser.exit(1, f"Could not write index: {error}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Build interrupted\n")
    finally:
        if cache:
            cache.close()
