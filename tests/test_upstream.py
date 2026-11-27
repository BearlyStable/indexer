import io
import json
import os
from contextlib import redirect_stderr
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import pymupdf

from book_indexer import upstream
from book_indexer.page_ai import ClaudeCLI, PageEditor


def make_book(path, pages, locked=False):
    with pymupdf.open() as document:
        for text in ["SKIPCOVER", "SKIPFRONT", *pages]:
            document.new_page().insert_text((60, 80), text)
        options = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="fixture", owner_pw="owner") if locked else {}
        document.save(path, **options)


class UpstreamTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PDF2INDEX_TEST_OLLAMA_MODEL"), "requires installed local test model")
    def test_local_model_adds_complete_subjects_on_their_source_pages(self):
        with TemporaryDirectory() as root:
            pdf, baseline, enhanced = (Path(root) / name for name in ("field.pdf", "base.txt", "ai.txt"))
            make_book(pdf, [
                "Field Guide\nMeasuring currents\nAn acoustic Doppler current profiler measures water velocity at several depths.\n"
                "A mechanical current meter measures flow at a single point.",
                "Field Guide\nSoil structure\nThe cation exchange capacity measures how much positive charge a soil can retain.\n"
                "Clay minerals help store calcium and magnesium.",
                "Field Guide\nWater supply\nA pressure reducing valve lowers the outlet pressure to protect downstream pipework.\n"
                "A backflow prevention assembly keeps contaminated water out of the supply.",
            ])
            args = [str(pdf), "--non-interactive", "--clean"]
            self.assertEqual(upstream.main([*args, "--out", str(baseline)]), 0)
            self.assertEqual(upstream.main([*args, "--out", str(enhanced), "--start-ollama",
                                            "--ollama-model", os.environ["PDF2INDEX_TEST_OLLAMA_MODEL"]]), 0)
            original = set(baseline.read_text(encoding="utf-8").splitlines())
            result = set(enhanced.read_text(encoding="utf-8").splitlines())
            self.assertTrue(original <= result)
            targets = {"acoustic Doppler current profiler: 1(1)", "mechanical current meter: 1(1)",
                       "cation exchange capacity: 1(2)", "pressure reducing valve: 1(3)",
                       "backflow prevention assembly: 1(3)"}
            self.assertTrue((result - original) & targets, "No additional complete subject with the correct locator")

    @unittest.skipUnless(os.environ.get("PDF2INDEX_UPSTREAM"), "requires upstream checkout and cached model")
    def test_matches_live_upstream_on_its_two_sample_books(self):
        checkout = Path(os.environ["PDF2INDEX_UPSTREAM"]).resolve()
        books = sorted((checkout / "data" / "nopasswd").glob("*.pdf"))
        self.assertEqual(len(books), 2)
        env = dict(os.environ, HF_HUB_OFFLINE="1", PYTHONUTF8="1", OMP_NUM_THREADS="4", MKL_NUM_THREADS="4")
        with TemporaryDirectory() as directory:
            expected, actual = (Path(directory) / name for name in ("upstream.txt", "actual.txt"))
            subprocess.run([sys.executable, "-c", "from pdf2index import app; app()", *books, "--out", expected],
                           env=dict(env, PYTHONPATH=str(checkout / "src")), cwd=directory, check=True)
            subprocess.run([sys.executable, "-m", "book_indexer.upstream", *books, "--out", actual],
                           env=env, check=True)
            self.assertEqual(actual.read_bytes(), expected.read_bytes())

    def test_upstream_strategies_and_exact_output(self):
        with TemporaryDirectory() as root:
            first, second, out = [Path(root) / name for name in ("z.pdf", "a.pdf", "out.txt")]
            make_book(first, ["ABC (Aerial\nBeacon Code) and sea-ice", "ABC\nsea-ice sample"])
            make_book(second, ["ABC\nsea-ice sample"])
            model = Mock()
            model.extract_keywords.side_effect = lambda text, **kw: [
                ("ice" if kw["top_n"] == 15 else "ice sample", 0.8)]
            with patch.object(upstream, "load_keybert", return_value=model):
                self.assertEqual(upstream.main([str(first), str(second), "--out", str(out)]), 0)
            self.assertEqual(out.read_text(encoding="utf-8").splitlines(), [
                "ABC: 1(1, 2) | 2(1)", "ABC (Aerial Beacon Code): 1(1)", "Aerial Beacon Code (ABC): 1(1)",
                "Beacon Code) and sea_ice: 1(1)", "ice: 1(1, 2) | 2(1)",
                "ice sample: 1(1, 2) | 2(1)", "sea_ice sample: 1(2) | 2(1)"])
            self.assertEqual(model.extract_keywords.call_count, 6)
            self.assertEqual([call.kwargs for call in model.extract_keywords.call_args_list[:2]], [
                dict(stop_words="english", top_n=15, keyphrase_ngram_range=(1, 1)),
                dict(stop_words="english", top_n=5, keyphrase_ngram_range=(2, 2))])
            self.assertIn("sea_ice", model.extract_keywords.call_args.args[0])

    def test_locked_cleaned_input_and_atomic_failure(self):
        with TemporaryDirectory() as root:
            path, out = Path(root) / "source.pdf", Path(root) / "index.txt"
            make_book(path, ["ORIGINAL"], locked=True)
            before = path.read_bytes()

            def clean(doc):
                doc[2].insert_text((70, 105), "CLEANED")
                return {"overlays": 1}

            args = [str(path), "--out", str(out), "--no-keybert", "--password-stdin", "--clean"]
            with patch.object(upstream, "clean_for_index", side_effect=clean), \
                    patch("sys.stdin", io.StringIO("fixture\n")):
                self.assertEqual(upstream.main(args), 0)
            self.assertIn("CLEANED: 1(1)", out.read_text())
            self.assertEqual(before, path.read_bytes())
            prior = out.read_bytes()
            with patch("sys.stdin", io.StringIO("wrong\n")), self.assertRaises(SystemExit):
                upstream.main(args)
            with self.assertRaises(SystemExit):
                upstream.main([str(path), "--out", str(path), "--non-interactive"])
            self.assertEqual(prior, out.read_bytes())
            self.assertEqual(before, path.read_bytes())

    def test_unattended_enrichment_uses_source_locators_and_retains_baseline_after_failure(self):
        with TemporaryDirectory() as root:
            path, out = Path(root) / "private-name.pdf", Path(root) / "index.txt"
            make_book(path, ["ABC\nThe coastal strip contains dune grass.", "XYZ\nA different excerpt."])
            stderr = io.StringIO()
            with patch("book_indexer.page_ai.LocalReranker.complete", side_effect=[
                    '{"headings":["dune grass","fiction","grassland","coast"]}', '{"pages":[999]}']) as call, \
                    redirect_stderr(stderr):
                self.assertEqual(upstream.main([str(path), "--ollama-model", "test", "--no-keybert",
                                                "--non-interactive", "--out", str(out)]), 1)
            text = out.read_text()
            self.assertIn("dune grass: 1(1)", text)
            self.assertIn("XYZ: 1(2)", text)
            for invalid in ("fiction:", "grassland:", "coast:", "999"):
                self.assertNotIn(invalid, text)
            sent = json.loads(call.call_args.args[0][1]["content"])
            self.assertEqual(set(sent), {"excerpt"})
            self.assertNotIn(path.name, str(call.call_args_list))
            self.assertIn("1/2", stderr.getvalue())

    def test_claude_runs_without_terminal_or_document_arguments(self):
        with patch("book_indexer.page_ai.shutil.which", return_value="/bin/claude"), \
                patch("book_indexer.page_ai.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps({"result": '{"headings":["tide gauge"]}'})
            self.assertEqual(PageEditor(ClaudeCLI(9)).headings("A tide gauge measures sea level.", set()),
                             {"tide gauge"})
        args, options = run.call_args
        self.assertIn("-p", args[0])
        self.assertIn("--safe-mode", args[0])
        self.assertEqual(args[0][args[0].index("--tools") + 1], "")
        self.assertNotIn("tide gauge", str(args[0]))
        self.assertIn("tide gauge", options["input"])
        self.assertEqual(options["timeout"], 9)
