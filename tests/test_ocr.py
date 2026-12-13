import subprocess
import unittest
from unittest.mock import patch

import pymupdf

from book_indexer.extract import read_page
from book_indexer.ocr import Line, OCRSettings, Word, available_languages, find_tesseract, regions


def extract(document, settings):
    return [read_page(page, settings) for page in document]


class OCRTests(unittest.TestCase):
    def test_short_readable_header_does_not_mask_broken_text_layer(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            native = [Line("Title", (10, 10, 70, 30), 16, True),
                      Line("\ufffd" * 40, (10, 45, 130, 57), 12, False)]
            self.assertEqual(regions(page, native), [("ocr-page", page.rect)])

    def test_timeout_preserves_native_and_full_page_can_be_forced(self):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((50, 80), "Native title")
            with patch("book_indexer.ocr.subprocess.run", side_effect=subprocess.TimeoutExpired("tesseract", 1)) as run:
                page = extract(doc, OCRSettings())[0]
                run.assert_not_called()
                page = extract(doc, OCRSettings(full_page=True, timeout=1))[0]
                self.assertEqual(run.call_count, 1)
                self.assertIn("timed out", page.ocr_errors[0])
                self.assertEqual([line.text for line in page.lines], ["Native title"])
                self.assertEqual((page.ocr_regions, page.ocr_retries), (1, 0))

    def test_retry_and_uncertain_evidence(self):
        with pymupdf.open() as doc:
            doc.new_page()
            low = Word("Lamp", pymupdf.Rect(5, 90, 45, 105), 41)
            high = Word("Lamp", low.box, 95)
            with patch("book_indexer.ocr.recognize", side_effect=[[[low]], [[high]]]) as recognize:
                page = extract(doc, OCRSettings())[0]
                self.assertEqual([call.args[-1] for call in recognize.call_args_list], [200, 300])
                self.assertEqual((page.ocr_retries, page.ocr_empty), (1, 0))
                self.assertFalse(page.lines[0].review)
                self.assertEqual(page.lines[0].confidence, 95)
            with patch("book_indexer.ocr.recognize", side_effect=[[[low]], RuntimeError("retry failed")]):
                page = extract(doc, OCRSettings())[0]
                self.assertTrue(page.lines[0].review)
                self.assertIn("retry failed", page.ocr_errors[0])
            with patch("book_indexer.ocr.recognize", return_value=[]):
                page = extract(doc, OCRSettings())[0]
                self.assertEqual((page.ocr_retries, page.ocr_empty), (1, 1))

    def test_bad_engine_output_reported(self):
        with pymupdf.open() as doc:
            doc.new_page()
            with patch("book_indexer.ocr.subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"no TSV")):
                page = extract(doc, OCRSettings())[0]
                self.assertIn("invalid TSV", page.ocr_errors[0])


class RealTesseractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        binary = find_tesseract()
        if not binary or "eng" not in available_languages(binary):
            raise unittest.SkipTest("requires local Tesseract and English language data")
        cls.settings = OCRSettings(executable=binary)

    def test_rotated_and_cropped_pages_map_to_glyph_location(self):
        with pymupdf.open() as doc, pymupdf.open() as art:
            canvas = art.new_page(width=240, height=55)
            canvas.insert_text((6, 35), "Silver lantern", fontsize=20)
            image = canvas.get_pixmap(matrix=pymupdf.Matrix(2, 2))
            glyphs = canvas.search_for("Silver lantern")[0] * canvas.rect.torect(pymupdf.Rect(0, 0, 1, 1))
            for rotation in (0, 90, 180, 270):
                page = doc.new_page(width=500, height=700)
                page.insert_text((70, 80), "Native title", rotate=rotation)  # Upright once the page is rotated.
                target = (pymupdf.Rect(135, 185, 190, 425) if rotation % 180
                          else pymupdf.Rect(135, 185, 375, 240))
                page.insert_image(target, pixmap=image, rotate=rotation)
                page.set_cropbox(pymupdf.Rect(15, 30, 450, 610))
                page.set_rotation(rotation)
            for page, extracted in zip(doc, extract(doc, self.settings)):
                with self.subTest(rotation=page.rotation):
                    self.assertEqual(extracted.ocr_errors, [])
                    (line,) = [line for line in extracted.lines if line.source == "ocr-region"]
                    self.assertEqual(line.text, "Silver lantern")
                    expected = glyphs * pymupdf.Matrix(page.get_image_info()[0]["transform"])
                    found = pymupdf.Rect(line.box)
                    overlap = (expected & found).get_area()
                    self.assertGreater(overlap / found.get_area(), .90)
                    self.assertGreater(overlap / expected.get_area(), .40)

    def test_overlay_scan_and_spatial_deduplication(self):
        with pymupdf.open() as doc, pymupdf.open() as art:
            canvas = art.new_page(width=360, height=75)
            canvas.insert_text((10, 30), "Silver lantern", fontsize=19)
            image = canvas.get_pixmap(matrix=pymupdf.Matrix(2, 2))
            for mixed in (False, True):
                page = doc.new_page()
                page.insert_image(pymupdf.Rect(50, 100, 410, 175), pixmap=image)
                if mixed:
                    page.insert_text((60, 157), "Native caption", fontsize=16)
                    page.insert_text((60, 300), "Silver lantern", fontsize=16)
            scan, mixed = extract(doc, self.settings)
            self.assertEqual(scan.ocr_errors + mixed.ocr_errors, [])
            self.assertEqual([(l.text, l.source) for l in scan.lines], [("Silver lantern", "ocr-page")])
            self.assertCountEqual([(l.text, l.source) for l in mixed.lines], [
                ("Native caption", "native"), ("Silver lantern", "ocr-region"), ("Silver lantern", "native"),
            ])

    def test_low_resolution_event_id_in_mixed_page(self):
        with pymupdf.open() as doc, pymupdf.open() as art:
            canvas = art.new_page(width=180, height=48)
            canvas.insert_text((8, 30), "Event ID 4624", fontsize=14)
            page = doc.new_page()
            page.insert_text((55, 110), "A native caption", fontsize=16)
            page.insert_image(pymupdf.Rect(55, 180, 235, 228), pixmap=canvas.get_pixmap(dpi=72))
            extracted = extract(doc, self.settings)[0]
            self.assertIn(("Event ID 4624", "ocr-region"), [(line.text, line.source) for line in extracted.lines])
