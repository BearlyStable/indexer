import contextlib
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from unittest.mock import MagicMock, patch

import pymupdf

from book_indexer.cli import main
from book_indexer.cleaning import remove_license_overlay
from book_indexer.command_index import command_rows
from book_indexer.native import Page, resolve_folio
from book_indexer.ocr import Line
from book_indexer.evaluate import evaluate, legacy_references, lookup_rows
from book_indexer.print_index import reference_terms
from book_indexer.rerank import LocalReranker, OpenRouterReranker
from book_indexer.semantic import PageKeywords


class RoadmapTests(unittest.TestCase):
    def test_focused_index_keeps_new_definitions_and_discards_watermarks_and_passing_mentions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "Guide.pdf"
            vocabulary = root / "prior.txt"
            vocabulary.write_text("Alpine snowpack: 1(8)\nLicensed For: Synthetic Reader: 1(9)\n", encoding="utf-8")
            with pymupdf.open() as document:
                for n in range(1, 6):
                    page = document.new_page()
                    page.insert_text((60, 150), "Event ID 4624")
                    page.insert_text((60, 175), f"Licensed For: Synthetic Reader {n}")
                    page.insert_text((60, 200), "Do not distribute.")
                    page.insert_text((60, 225), ("Logon session means a record of sign-in activity." if n == 2
                                                 else "See the logon session for another example."))
                    page.insert_text((60, 250), "Cedar index denotes a catalog of forest plots." if n == 4
                                     else f"Field notes for this location {n}")
                    page.insert_text((270, 810), str(n))
                document.save(source)
            output = root / "out"
            self.assertEqual(main(["build", str(source), "--reference-index", str(vocabulary),
                                   "--output-dir", str(output)]), 0)
            printed = (output / "index.txt").read_text(encoding="utf-8")
            self.assertIn("Cedar index: 1(4)", printed)
            self.assertIn("logon session: 1(2)", printed.casefold())
            self.assertIn("Event ID 4624: 1(1, 2, 3, 4, 5)", printed)
            for name in ("index.txt", "index.html", "index.json"):
                contents = (output / name).read_text(encoding="utf-8")
                self.assertNotIn("Synthetic Reader", contents)
                self.assertNotIn("Do not distribute", contents)

    def test_pdf2index_profile_adds_only_page_grounded_semantic_references(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "Guide.pdf"
            with pymupdf.open() as document:
                page = document.new_page()
                page.insert_text((60, 150), "Measure alpine snowpack with SWE (snow water equivalent).")
                page.insert_text((270, 810), "1")
                document.save(source)
            semantic = PageKeywords.__new__(PageKeywords)
            semantic.model = MagicMock()
            semantic.model.extract_keywords.side_effect = [[("snowpack", .8), ("invented", .7)],
                                                           [("alpine snowpack", .9)]]
            vectorizer = MagicMock()
            vectorizer.build_analyzer.return_value.return_value = ["snowpack", "alpine snowpack"]
            semantic.vectorizers = [(vectorizer, 15), (vectorizer, 5)]
            output = root / "out"
            with patch("book_indexer.cli.PageKeywords", return_value=semantic) as factory:
                self.assertEqual(main(["build", str(source), "--method", "identifiers", "--print-profile",
                                       "pdf2index", "--pdf2index-model", "local-fixture", "--output-dir", str(output)]), 0)
            factory.assert_called_once_with("local-fixture")
            rows = json.loads((output / "index.json").read_text(encoding="utf-8"))["references"]
            self.assertEqual({row["term"] for row in rows},
                             {"snowpack", "alpine snowpack", "SWE (snow water equivalent)", "snow water equivalent (SWE)"})
            self.assertTrue(all(row["page_uri"] == f"{source.resolve().as_uri()}#page=1" for row in rows))
            self.assertIn("alpine snowpack: 1(1)", (output / "index.txt").read_text(encoding="utf-8"))
            report = json.loads((output / "build-report.json").read_text(encoding="utf-8"))
            self.assertEqual((report["print_profile"], report["semantic_model"]), ("pdf2index", "local-fixture"))

    def test_command_index_reassembles_aligned_ocr_fragments_for_review(self):
        tool = Line("cat", (10, 100, 25, 110), 10, False, "ocr-page", 95)
        argument = Line("./notes.txt", (30, 101, 75, 111), 10, False, "ocr-page", 83)
        next_line = Line("./other.txt", (30, 121, 75, 131), 10, False, "ocr-page", 99)
        page = Page(1, "", "", "missing", [tool, argument, next_line], set())
        rows = list(command_rows(Path("guide.pdf").resolve(), "Guide", "fixture", page, page.lines))
        self.assertEqual([(row["term"], row["needs_review"], row["ocr_confidence"]) for row in rows],
                         [("cat ./notes.txt", True, 83)])

    def test_image_region_digits_cannot_replace_printed_page(self):
        native = Line("12", (10, 100, 24, 110), 10, True)
        image = Line("99", (40, 100, 54, 110), 10, True, "ocr-region")
        page = Page(1, "", "", "missing", [native, image], set())
        labeled = resolve_folio(page)
        self.assertEqual((labeled.printed, labeled.label_status), ("12", "detected"))

    def test_full_text_finds_a_page_without_an_index_heading(self):
        pages = [{"volume": "Guide", "physical_page": 2, "text": "Review the archive retention schedule.",
                  "page_uri": "file:///guide.pdf#page=2", "printed_label": "3", "label_status": "detected"}]
        result = lookup_rows("archive retention schedule", [], "full-text", 3, pages=pages)
        self.assertEqual(result[0]["physical_page"], 2)
        self.assertEqual(result[0]["evidence"], "Review the archive retention schedule.")

    def test_cleaner_allows_an_unwrapped_cover_only(self):
        document = MagicMock()
        pages = [MagicMock() for _ in range(4)]
        for page in pages:
            page.get_contents.return_value = [11]
            page.get_text.return_value = "Course content"
        document.__iter__.return_value = iter(pages)
        document.__getitem__.side_effect = pages.__getitem__
        candidate = b"body", (b"overlay", 12, "Synthetic stamp"), (13, "<< /Body 14 0 R >>")
        with patch("book_indexer.cleaning.license_overlay", side_effect=[candidate, None, candidate, candidate]):
            self.assertEqual(remove_license_overlay(document), 3)
        pages[1].get_contents.assert_not_called()
        self.assertEqual(document.update_stream.call_count, 3)

    def test_build_produces_exam_comparison_from_adjacent_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            books = root / "books"
            books.mkdir()
            with pymupdf.open() as document:
                page = document.new_page()
                page.insert_text((50, 150), "Event ID 4624")
                page.insert_text((260, 810), "12")
                document.save(books / "Book 1.pdf")
            (books / "index.txt").write_text("Event ID 4624: 1(12)\n", encoding="utf-8")
            cues = root / "cues.json"
            cues.write_text(json.dumps([{"query": "Event ID 4624", "pages": [
                {"volume": "Book 1", "physical_page": 1}
            ]}]), encoding="utf-8")
            output = root / "out"
            status = main([str(books), "--no-ocr", "--exam-cues", str(cues), "--output-dir", str(output)])
            self.assertEqual(status, 0)
            report = json.loads((output / "exam-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["legacy_unresolved"], 0)
            self.assertEqual(report["print_heading_overlap"]["both"], 1)
            self.assertEqual(report["citation_overlap"]["both"], 1)
            self.assertEqual({item["index"] for item in report["comparisons"]}, {"pdf2index", "book-indexer"})
            self.assertEqual(main(["compare", str(books / "index.txt"), "--output-dir", str(output),
                                   "--exam-cues", str(cues), "--volume", "1=Book 1"]), 0)
            compared = json.loads((output / "exam-report.json").read_text(encoding="utf-8"))
            self.assertEqual([(item["index"], item["ranking"], item["lookups"][0]["rank"])
                              for item in compared["comparisons"]],
                             [(item["index"], item["ranking"], item["lookups"][0]["rank"])
                              for item in report["comparisons"]])
            (books / "index.txt").write_text("Event ID 4624: 1(12)\nUnmapped heading: 1(99)\n", encoding="utf-8")
            self.assertEqual(main(["compare", str(books / "index.txt"), "--output-dir", str(output)]), 0)
            report = json.loads((output / "exam-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["legacy_unresolved"], 1)
            self.assertEqual(report["print_heading_overlap"]["pdf2index_only"], 1)
            self.assertEqual(report["comparisons"], [])

    def test_print_index_books_workbooks_and_noise(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [root / name for name in ("Sample - Workbook 1_99.pdf", "Sample - Book 2_99.pdf")]
            for path in paths:
                with pymupdf.open() as document:
                    for number in range(1, 6):
                        page = document.new_page()
                        page.insert_text((60, 160), "Event ID 4624" if number == 1 else "Labeled audit record")
                        page.insert_text((60, 185), "Licensed To: Synthetic Name")
                        page.insert_text((60, 250), "QZMARKER123")
                        page.insert_text((270, 810), "11" if number == 5 and "Workbook" in path.name else str(number + 10))
                    document.save(path)
            output = root / "output"
            self.assertEqual(main(["build", *map(str, paths), "--output-dir", str(output)]), 0)
            text = (output / "index.txt").read_text(encoding="utf-8")
            self.assertIn("7 — Sample - Workbook 1_99", text)
            self.assertIn("E\nEvent ID 4624: 2(11) 7(PDF 1)", text)
            self.assertNotIn("Synthetic Name", text)
            self.assertNotIn("QZMARKER123", (output / "index.csv").read_text(encoding="utf-8-sig"))
            with ZipFile(output / "index.docx") as word:
                self.assertIsNone(word.testzip())
                xml = ET.fromstring(word.read("word/document.xml"))
                text_runs = [node.text for node in xml.findall(".//{*}t")]
                self.assertIn("E", text_runs)
                self.assertIn("2(11) 7(PDF 1)", text_runs)
            self.assertIn("Event ID 4624", list(reference_terms(output / "index.docx")))

    def test_quick_folder_build_and_ask_without_ocr_installed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            books = root / "Books with spaces"
            books.mkdir()
            with pymupdf.open() as doc:
                doc.new_page().insert_text((60, 160), "Event ID 4624")
                doc.save(books / "audit.PDF")
            (books / "notes.txt").write_text("Ignore this file.")
            output = root / "Study"
            args = [str(books), "--output-dir", str(output)]
            with patch("book_indexer.cli.find_tesseract", return_value=None):
                self.assertEqual(main(args), 0)
                self.assertEqual(main(args), 0)
            report = json.loads((output / "build-report.json").read_text())
            self.assertEqual(len(report["inputs"]), 1)
            self.assertEqual(report["inputs"][0]["cache_hits"], 1)
            self.assertTrue((output / "index.html").is_file())
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(main(["ask", "Event ID 4624", "--index", str(output / "index.json")]), 0)
            self.assertIn("Event ID 4624 | audit PDF p. 1", stdout.getvalue())

    def test_optional_command_index_preserves_arguments_and_source_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "Guide.pdf"
            lines = (
                '$ head -n 5 "meeting notes.txt"',
                '$ head -n 5 "meeting notes.txt"',
                "cat ./notes.txt",
                "head is used to show the start of a file",
                "$ cat ./notes.txt | wc -l",
            )
            with pymupdf.open() as document:
                page = document.new_page()
                for y, line in enumerate(lines, 10):
                    page.insert_text((60, y * 15), line)
                document.new_page().insert_text((60, 150), 'PS C:\\Study> Get-Content ".\\notes.txt"')
                document.save(source)
            plain = root / "plain"
            command = root / "commands"
            self.assertEqual(main(["build", str(source), "--output-dir", str(plain)]), 0)
            self.assertFalse((plain / "command-index.csv").exists())
            self.assertEqual(main([str(source), "--no-ocr", "--command-index", "--output-dir", str(command)]), 0)
            for name in ("index.csv", "index.json"):
                self.assertEqual((command / name).read_bytes(), (plain / name).read_bytes())
            with (command / "command-index.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual({(row["command"], row["physical_page"]) for row in rows}, {
                ('head -n 5 "meeting notes.txt"', "1"),
                ("cat ./notes.txt", "1"),
                ('Get-Content ".\\notes.txt"', "2"),
            })
            self.assertEqual(len(rows), 3)
            for row in rows:
                self.assertEqual(row["page_uri"], f'{source.resolve().as_uri()}#page={row["physical_page"]}')
            self.assertIn('href="command-index.html"', (command / "index.html").read_text(encoding="utf-8"))
            with ZipFile(command / "index-bundle.zip") as bundle:
                self.assertIn("command-index.html", bundle.namelist())
                self.assertIn("command-index.csv", bundle.namelist())

    def test_resume_from_last_completed_page(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pdf, output = root / "two-pages.pdf", root / "output"
            with pymupdf.open() as doc:
                for number in (1, 2):
                    doc.new_page().insert_text((60, 160), f"Event ID 462{number}")
                doc.save(pdf)
            arguments = ["build", str(pdf), "--cache", str(root / "cache.sqlite3"), "--output-dir", str(output)]
            original = pymupdf.Page.get_text

            def interrupted(page, *args, **kwargs):
                if page.number == 1:
                    raise KeyboardInterrupt
                return original(page, *args, **kwargs)

            with patch.object(pymupdf.Page, "get_text", interrupted):
                with self.assertRaises(SystemExit) as result:
                    main(arguments)
                self.assertEqual(result.exception.code, 130)
            self.assertFalse(output.exists())
            self.assertEqual(main(arguments), 0)
            report = json.loads((output / "build-report.json").read_text())
            self.assertEqual(report["inputs"][0]["cache_hits"], 1)

    def test_cache_review_snapshot_and_crop(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "out"
            cache = root / "extraction.sqlite3"
            pdf = root / "audit.pdf"
            second_pdf = root / "other.pdf"

            def write_pdf(path, lines):
                with pymupdf.open() as doc:
                    page = doc.new_page()
                    for number, text in enumerate(lines):
                        page.insert_text((45, 150 + number * 15), text)
                    doc.save(path)

            write_pdf(pdf, ["Event ID:", "4624 sign-in", "Excluded is a test heading."])
            write_pdf(second_pdf, ["Event ID 4624 is an audit event."])
            build = ["build", str(second_pdf), str(pdf), "--cache", str(cache), "--output-dir", str(output)]
            self.assertEqual(main(build), 0)
            initial = json.loads((output / "index.json").read_text(encoding="utf-8"))["references"]
            wrapped = next(row for row in initial if row["volume"] == "audit" and row["term"] == "Event ID 4624")
            self.assertIn("Event ID: 4624", wrapped["evidence"])

            review = root / "review.toml"
            review.write_text(f'''
exclude = ["Excluded"]
[aliases]
"Event ID 4624" = "Audit sign-in"
[[pin]]
term = "Audit sign-in"
document_sha256 = "{wrapped['document_sha256']}"
physical_page = 1
evidence_id = "{wrapped['evidence_id']}"
[[label]]
document_sha256 = "{wrapped['document_sha256']}"
physical_page = 1
printed_label = "A-1"
''', encoding="utf-8")
            edited = [*build, "--review", str(review)]
            self.assertEqual(main(edited), 0)
            report = json.loads((output / "build-report.json").read_text())
            self.assertEqual([item["cache_hits"] for item in report["inputs"]], [1, 1])
            rows = json.loads((output / "index.json").read_text(encoding="utf-8"))["references"]
            matches = [row for row in rows if row["term"] == "Audit sign-in"]
            self.assertEqual([row["volume"] for row in matches], ["audit", "other"])
            self.assertTrue(matches[0]["pinned"])
            self.assertEqual(matches[0]["printed_label"], "A-1")
            self.assertNotIn("Excluded", {row["term"] for row in rows})

            with ZipFile(output / "index-bundle.zip") as bundle:
                for name, expected in report["exports_sha256"].items():
                    self.assertEqual(hashlib.sha256(bundle.read(name)).hexdigest(), expected)
            crop = root / "evidence.png"
            self.assertEqual(main(["crop", str(pdf), "--index", str(output / "index.json"),
                                   "--evidence-id", matches[0]["evidence_id"], "--output", str(crop)]), 0)
            self.assertTrue(crop.read_bytes().startswith(b"\x89PNG"))

            write_pdf(pdf, ["Event ID 4624 changed edition."])
            self.assertEqual(main(edited), 1)
            report = json.loads((output / "build-report.json").read_text())
            audit = json.loads((output / "review.json").read_text())
            self.assertEqual([item["cache_hits"] for item in report["inputs"]], [1, 0])
            self.assertEqual(len(audit["stale_pins"]), 1)
            self.assertEqual(len(audit["stale_labels"]), 1)
            self.assertEqual(main(["clear-cache", str(cache)]), 0)
            self.assertEqual(main(build), 0)
            report = json.loads((output / "build-report.json").read_text())
            self.assertEqual([item["cache_hits"] for item in report["inputs"]], [0, 0])

    def test_lookup_evaluation_separates_no_source_and_lexical_hits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target, index = root / "targets.json", root / "index.json"
            page = dict(volume="Guide", physical_page=4)
            target.write_text(json.dumps([
                dict(query="archive record after retention", kind="scenario", pages=[page], seconds=6),
                dict(query="unwritten rule", kind="scenario", pages=None),
            ]))
            index.write_text(json.dumps({"references": [
                dict(term="Retention", evidence="Archive records periodically", score=5, **page)
            ]}))
            exact = evaluate(target, [index])[0]["summary"][0]
            lexical = evaluate(target, [index], "lexical")[0]["summary"][0]
            self.assertEqual((exact["top_three"], lexical["top_three"]), (0, 1))
            self.assertEqual(lexical["no_direct_source"], 1)
            self.assertEqual(lexical["median_recorded_seconds"], 6)
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["lookup", str(index), "archive record after retention"]), 0)
            self.assertEqual(json.loads(output.getvalue())[0]["physical_page"], 4)

    def test_lookup_does_not_relax_numeric_identifiers(self):
        rows = [dict(term=f"Event ID {number}", evidence=f"Recorded event ID {number}.",
                     volume="Guide", physical_page=page, score=5)
                for page, number in enumerate((4624, 46240, 4688), 1)]
        self.assertEqual(lookup_rows("Event ID 4624", rows, "lexical", 3), rows[:1])

    def test_local_reranker_only_reorders_existing_evidence(self):
        rows = [dict(term="First", evidence="Example", pinned=False),
                dict(term="Second", evidence="Definition", pinned=False)]
        models = {"models": [{"name": "test:latest", "digest": "local"}]}

        def message(order):
            return {"message": {"content": json.dumps({"order": order})}}

        reranker = LocalReranker("test")
        with patch.object(reranker, "request", side_effect=[models, message([1, 0])]) as request:
            self.assertEqual(reranker.rank("example cue", rows), rows[::-1])
        payload = request.call_args.args[1]
        self.assertNotIn("tools", payload)
        self.assertFalse(payload["stream"])

        reranker = LocalReranker("test")
        with patch.object(reranker, "request", side_effect=[models, message([0, 3])]):
            self.assertEqual(reranker.rank("example cue", rows), rows)
        self.assertIsNotNone(reranker.failure)

    def test_openrouter_sends_bounded_evidence_and_uses_existing_rows(self):
        rows = [dict(term="First", evidence="x" * 900, page_uri="file:///private-path", pinned=True),
                dict(term="Second", evidence="Definition", pinned=False)]
        response = {"choices": [{"message": {"content": '{"order": [1, 0]}'}}]}
        with patch("book_indexer.rerank.request_json", return_value=response) as request:
            result = OpenRouterReranker("vendor/model", "synthetic-key", zdr=True).rank("cue", rows)
        self.assertEqual(result, rows)
        connection, route, payload, headers = request.call_args.args
        self.assertEqual((connection.host, route), ("openrouter.ai", "/api/v1/chat/completions"))
        self.assertEqual(headers["Authorization"], "Bearer synthetic-key")
        self.assertTrue(payload["provider"]["zdr"])
        self.assertNotIn("private-path", json.dumps(payload))
        self.assertEqual(len(json.loads(payload["messages"][1]["content"])["candidates"][0]["excerpt"]), 600)

    def test_managed_ollama_disables_cloud_and_stops_its_process(self):
        reranker = LocalReranker("test", start=True)
        with patch("book_indexer.rerank.shutil.which", return_value="ollama.exe"), \
             patch("book_indexer.rerank.subprocess.Popen") as spawn, \
             patch("book_indexer.rerank.socket.create_connection"):
            spawn.return_value.poll.return_value = None
            with reranker:
                reranker.launch()
            env = spawn.call_args.kwargs["env"]
            self.assertEqual(env["OLLAMA_NO_CLOUD"], "1")
            self.assertEqual(env["OLLAMA_HOST"], f"127.0.0.1:{reranker.port}")
            self.assertNotIn("OPENROUTER_API_KEY", env)
            spawn.return_value.terminate.assert_called_once()

    def test_legacy_import_maps_only_unique_printed_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "legacy.txt"
            legacy.write_text("Alpine snowpack: 1(i, 2, 3) 2(1)\n", encoding="utf-8")
            report = root / "report.json"
            report.write_text(json.dumps({"inputs": [{"volume": "Guide", "pages": [
                dict(physical_page=2, printed_label="i", label_status="detected"),
                dict(physical_page=4, printed_label="2", label_status="detected"),
                dict(physical_page=6, printed_label="2", label_status="detected"),
                dict(physical_page=7, printed_label="3", label_status="uncertain"),
            ]}]}), encoding="utf-8")
            data = legacy_references(legacy, report, ["1=Guide"])
            self.assertEqual([(row["term"], row["physical_page"]) for row in data["references"]],
                             [("Alpine snowpack", 2)])
            self.assertEqual(data["unresolved"], 3)
            offset = legacy_references(legacy, report, ["1=Guide"], "pdf2index-0.1.0")
            self.assertEqual([row["physical_page"] for row in offset["references"]], [4])
            self.assertEqual(offset["unresolved"], 3)
