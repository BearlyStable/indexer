import io
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import pymupdf

from book_indexer import upstream


def make_book(path, pages, locked=False, object_streams=False):
    with pymupdf.open() as document:
        for text in ["SKIPCOVER", "SKIPFRONT", *pages]:
            document.new_page().insert_text((60, 80), text)
        options = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="fixture", owner_pw="owner") if locked else {}
        if object_streams:
            options["use_objstms"] = 1
        document.save(path, **options)


class UpstreamTests(unittest.TestCase):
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

    def test_encrypted_object_streams_unlock_before_counting_pages(self):
        try:
            import pypdfium2  # noqa: F401
        except ImportError:
            self.skipTest("pdf2index optional dependencies")
        with TemporaryDirectory() as root:
            path, out = Path(root) / "source.pdf", Path(root) / "index.txt"
            make_book(path, ["FIRSTREAL", "SECONDREAL"], locked=True, object_streams=True)
            pages = list(upstream.book_pages(path, ["fixture"], clean=False, prompt=False))
            self.assertEqual(pages[0][0], 1)  # Locator 1 is physical page 3.
            self.assertIn("FIRSTREAL", pages[0][1])
            with patch("sys.stdin", io.StringIO("fixture\n")):
                self.assertEqual(upstream.main([str(path), "--out", str(out), "--no-keybert", "--password-stdin"]), 0)


if __name__ == "__main__":
    unittest.main()
