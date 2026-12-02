"""Find the PDFs named on the command line and write results without leaving half-written files."""

from glob import glob
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


def natural(name):
    """Sort key that puts 'Book 2' before 'Book 10'."""
    return [int(part) if part.isdecimal() else part.casefold() for part in re.split(r"(\d+)", name)]


def collect_pdfs(patterns):
    """Expand files, folders and globs into (PDF paths in book order, inputs that matched nothing)."""
    books, missing, seen = [], [], set()
    for pattern in patterns:
        path = Path(pattern)
        if path.is_dir():
            matches = [child for child in path.iterdir() if child.is_file() and child.suffix.casefold() == ".pdf"]
        elif path.is_file():
            matches = [path]
        else:
            matches = [Path(name) for name in glob(str(pattern), recursive=True) if Path(name).is_file()]
        matches.sort(key=lambda match: natural(match.name))
        if not matches:
            missing.append(str(pattern))
        for match in matches:
            match = match.resolve()
            key = os.path.normcase(str(match))
            if key not in seen:
                seen.add(key)
                books.append(match)
    return books, missing


def atomic_write(path, writer, *, binary=False):
    """Call writer(stream) on a temporary file beside path, then move it into place."""
    temporary = None
    options = dict(mode="wb") if binary else dict(mode="w", encoding="utf-8", newline="")
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False, **options) as stream:
            temporary = Path(stream.name)
            writer(stream)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
