"""Opt-in SQLite cache of authenticated extraction results."""

from dataclasses import asdict
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import sqlite3

from .native import Page
from .ocr import Line


def extraction_key(ocr, cleaning=0):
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
    payload = [1, version("PyMuPDF"), settings]
    if cleaning:
        payload.append(cleaning)
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class ExtractionCache:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=15)
        try:
            self.db.execute("CREATE TABLE IF NOT EXISTS pages (document TEXT, settings TEXT, page INTEGER,"
                            " payload TEXT NOT NULL, PRIMARY KEY(document, settings, page))")
        except sqlite3.Error:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def clear(self):
        with self.db:
            self.db.execute("DELETE FROM pages")
        self.db.execute("VACUUM")

    def read(self, document, settings, number):
        row = self.db.execute("SELECT payload FROM pages WHERE document=? AND settings=? AND page=?",
                              (document, settings, number)).fetchone()
        if row is not None:
            data = json.loads(row[0])
            data["folios"] = set(data["folios"])
            data["lines"] = [Line(**dict(line, box=tuple(line["box"]))) for line in data["lines"]]
            return Page(**data)
        return None

    def write(self, document, settings, page):
        if page.ocr_errors:
            return
        payload = asdict(page)
        payload["folios"] = sorted(page.folios)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?)",
                            (document, settings, page.number, json.dumps(payload, ensure_ascii=False)))
