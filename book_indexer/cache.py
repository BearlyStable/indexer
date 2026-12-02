"""SQLite cache of page extraction and model suggestions, keyed by file content."""

from dataclasses import asdict
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import sqlite3

from .cleaning import CLEANING_VERSION
from .extract import Page
from .ocr import Line

CACHE_VERSION = 3


def default_cache_path():
    """Where page text is kept between runs: the user's cache folder, never beside the books."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "book-indexer" / "cache.sqlite3"


def extraction_key(ocr, cleaning=0):
    """Fingerprint everything that changes extracted text. None means OCR cannot be fingerprinted."""
    settings = asdict(ocr) if ocr else None
    if ocr:
        executable = Path(ocr.executable)
        data = Path(os.environ.get("TESSDATA_PREFIX") or executable.parent / "tessdata")
        files = [executable, *(data / f"{code}.traineddata" for code in ocr.language.split("+"))]
        if not all(path.is_file() for path in files):
            return None
        signatures = []
        for path in files:
            with path.open("rb") as stream:
                signatures.append(file_digest(stream, "sha256").hexdigest())
        settings["signatures"] = signatures
    payload = [CACHE_VERSION, version("PyMuPDF"), settings]
    if cleaning:
        payload.append(cleaning)
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class ExtractionCache:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        self.keys = {}
        try:
            self.db.execute("CREATE TABLE IF NOT EXISTS pages (document TEXT, settings TEXT, page INTEGER,"
                            " payload TEXT NOT NULL, PRIMARY KEY(document, settings, page))")
            self.db.execute("CREATE TABLE IF NOT EXISTS suggestions (key TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        except sqlite3.Error:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def clear(self):
        with self.db:
            self.db.execute("DELETE FROM pages")
            self.db.execute("DELETE FROM suggestions")
        self.db.execute("VACUUM")

    def settings(self, ocr, cleaned):
        """The cache partition for these extraction settings, or None to bypass the cache."""
        identity = ocr, cleaned
        if identity not in self.keys:
            self.keys[identity] = extraction_key(ocr, CLEANING_VERSION if cleaned else 0)
        return self.keys[identity]

    def read(self, document, settings, number):
        row = self.db.execute("SELECT payload FROM pages WHERE document=? AND settings=? AND page=?",
                              (document, settings, number)).fetchone()
        if row is None:
            return None
        data = json.loads(row[0])
        data["lines"] = [Line(**dict(line, box=tuple(line["box"]))) for line in data["lines"]]
        return Page(**data)

    def write(self, document, settings, page):
        if page.ocr_errors:
            return  # Retry failed OCR on the next run instead of freezing the failure.
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?)",
                            (document, settings, page.number, json.dumps(asdict(page), ensure_ascii=False)))

    def suggestion(self, key):
        row = self.db.execute("SELECT payload FROM suggestions WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_suggestion(self, key, terms):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO suggestions VALUES (?, ?)", (key, json.dumps(terms)))
