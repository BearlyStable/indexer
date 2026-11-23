import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from unittest.mock import patch

import pymupdf

from book_indexer.cli import main
from book_indexer.evaluate import evaluate, legacy_references, lookup_rows
from book_indexer.rerank import LocalReranker, OpenRouterReranker


class RoadmapTests(unittest.TestCase):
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
