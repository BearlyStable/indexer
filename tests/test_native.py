import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

from benchmark import generate
from book_indexer.cli import main


class NativeBuildTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.output = self.root / "output"

    def build(self, *args):
        return main(["build", "--output-dir", str(self.output), *map(str, args)])

    def report(self):
        return json.loads((self.output / "build-report.json").read_text(encoding="utf-8"))["inputs"]

    def rows(self):
        with (self.output / "index.csv").open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_labels_navigation_and_noise(self):
        generate(self.root)
        path = self.root / "volume-1.pdf"
        self.assertEqual(self.build(path, self.root / "volume-*.pdf"), 0)
        report = self.report()
        self.assertEqual([item["status"] for item in report], ["indexed", "duplicate path"] + ["indexed"] * 3)
        pages = report[0]["pages"]
        self.assertEqual([page["embedded_label"] for page in pages], ["i", "ii", "1", "2", "1", "2"])
        self.assertEqual(pages[3]["label_status"], "ambiguous")
        self.assertEqual(pages[3]["candidates"], ["2", "99"])
        self.assertEqual(pages[5]["native_lines"], 0)
        rows = self.rows()
        self.assertNotIn("Synthetic Field Course", {row["term"] for row in rows})
        target = next(row for row in rows if row["term"] == "Estuary salinity")
        self.assertEqual(target["page_uri"], f"{path.resolve().as_uri()}#page=5")
        with pymupdf.open(path) as document:
            self.assertIn(target["evidence"], document[int(target["physical_page"]) - 1].get_text())

    def test_wrong_password_retry_reuse_and_unchanged_sources(self):
        paths = [self.root / f"encrypted-{index}.pdf" for index in range(2)]
        for path in paths:
            with pymupdf.open() as document:
                document.new_page().insert_text((70, 180), "C++ and .NET use --flag")
                document.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                              owner_pw="synthetic-owner", user_pw="synthetic-reader")
        before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
        with patch("book_indexer.cli.getpass", side_effect=["wrong", "synthetic-reader"]) as prompt:
            self.assertEqual(self.build(*paths), 0)
            self.assertEqual(prompt.call_count, 2)
        self.assertEqual({row["term"] for row in self.rows()}, {"C++", ".NET", "--flag"})
        self.assertEqual(before, [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths])
        self.assertNotIn("synthetic-reader", (self.output / "build-report.json").read_text())
        with patch("book_indexer.cli.getpass", return_value=""):
            self.assertEqual(self.build(paths[0]), 1)
        self.assertEqual(self.report()[0]["status"], "locked")

    def test_partial_build_and_manifest_override(self):
        generate(self.root)
        corrupt = self.root / "bad.pdf"
        corrupt.write_bytes(b"broken")
        self.assertEqual(self.build(corrupt, self.root / "missing*.pdf", self.root / "volume-2.pdf"), 1)
        self.assertCountEqual([item["status"] for item in self.report()], ["failed", "missing", "indexed"])
        manifest = self.root / "collection.toml"
        manifest.write_text('[[volume]]\npath = "volume-1.pdf"\nalias = "First"\nprinted_labels = { "4" = "2" }\n')
        self.assertEqual(self.build("--manifest", manifest), 0)
        self.assertEqual(self.report()[0]["pages"][3]["label_status"], "override")
        self.assertEqual({row["volume"] for row in self.rows()}, {"First"})

    def test_html_and_json_keep_page_text_and_escape_markup(self):
        path = self.root / "Field & Study #1.pdf"
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((55, 140), "Event ID 4624 <b>visible markup</b>")
            page.insert_text((55, 160), "Unindexed prose can still be searched.")
            document.save(path)
        self.assertEqual(self.build(path, "--method", "identifiers"), 0)
        data = json.loads((self.output / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["references"]), 1)
        self.assertEqual(data["references"][0]["page_uri"], f"{path.resolve().as_uri()}#page=1")
        html = (self.output / "index.html").read_text(encoding="utf-8")
        self.assertIn("Unindexed prose can still be searched.", html)
        self.assertNotIn("<b>visible markup</b>", html)
        self.assertIn("&lt;b&gt;visible markup&lt;/b&gt;", html)

    def test_combined_methods_and_identifier_only_export(self):
        path = self.root / "audit.pdf"
        with pymupdf.open() as document:
            for lines in (
                ["Active Directory", "Active Directory is a directory service.",
                 "AD records support retention policy. Review retention policy periodically.",
                 "Event IDs 4624, 4625, and 4688 appear in the summary.",
                 "Sample SID: S-1-5-21-1234-2345-3456-500.", "The manual was printed in 2024."],
                ["4688(S): Process creation", "<EventID>4624</EventID>",
                 "The auditing guide covers Active Directory.", "Sample account: S-1-5-18"],
            ):
                page = document.new_page()
                for index, line in enumerate(lines):
                    page.insert_text((55, 140 + 22 * index), line, fontsize=11)
            document.save(path)

        technical = self.root / "technical.txt"
        technical.write_text("Active Directory\tAD\n", encoding="utf-8")
        english = self.root / "english.txt"
        english.write_text("directory\nretention\n", encoding="utf-8")
        self.assertEqual(self.build(path, "--technical-wordbook", technical, "--english-wordbook", english), 0)
        rows = self.rows()
        directory = [row for row in rows if row["term"] == "Active Directory"]
        self.assertEqual([row["physical_page"] for row in directory], ["1", "2"])
        self.assertEqual(directory[0]["methods"], "keywords;structure;tokens;wordbooks")
        self.assertEqual(directory[0]["role"], "definition")
        self.assertIn("retention policy", {row["term"] for row in rows})
        self.assertIn("Directory", {row["term"] for row in rows})
        self.assertNotIn("AD", {row["term"] for row in rows})
        self.assertEqual(self.build(path, "--method", "identifiers"), 0)
        identifiers = [(row["term"], row["physical_page"]) for row in self.rows()]
        self.assertCountEqual(identifiers, [
            ("Event ID 4624", "1"), ("Event ID 4624", "2"), ("Event ID 4625", "1"),
            ("Event ID 4688", "1"), ("Event ID 4688", "2"), ("S-1-5-18", "2"),
            ("S-1-5-21-1234-2345-3456-500", "1"),
        ])
