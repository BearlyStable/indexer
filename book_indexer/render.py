"""Write the index in every format into a folder, all files at once."""

from contextlib import suppress
import os
from pathlib import Path
import re
import shutil
from tempfile import mkdtemp

from .files import atomic_write, collisions, directory_lock
from .pdf import write_pdf
from .plain import write_csv, write_json, write_left_out, write_report, write_text
from .webpage import write_html
from .word import write_docx

FORMATS = ("pdf", "docx", "txt", "html", "csv", "json")
OWNED = re.compile(r"index\.(?:pdf|docx|txt|html|csv|json)|left-out\.csv|report\.txt")


def output_names(formats=FORMATS, left_out=True):
    """File names a run writes, in the order it writes them."""
    names = [f"index.{kind}" for kind in FORMATS if kind in formats]
    return [*names, *(["left-out.csv"] if left_out else []), "report.txt"]


def previous_names(directory):
    """Files the last complete run in directory published, as its report lists them.

    Only the names this program writes are trusted, so nothing else in the folder is ever removed.
    """
    try:
        text = (directory / "report.txt").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    _, found, listed = text.rpartition("\nFiles:\n")
    names = [re.split(r"[\\/]", line.strip())[-1] for line in listed.splitlines()] if found else []
    return [name for name in names if OWNED.fullmatch(name)]


def publish(stage, directory, names, retire):
    """Move the staged files into directory all at once.

    Existing files are moved aside first. If one of them cannot be moved, because another program holds it
    open, everything is put back and nothing in directory changes.
    """
    aside = stage / "previous"
    aside.mkdir()
    moved, placed = [], []
    try:
        for name in dict.fromkeys([*names, *retire]):
            if (directory / name).exists():
                try:
                    os.replace(directory / name, aside / name)
                except OSError as error:
                    raise OSError(f"Could not replace {directory / name}: {error.strerror or error}. Close it in "
                                  f"other programs and run again; the previous index was left as it was.") from None
                moved.append(name)
        for name in names:
            os.replace(stage / name, directory / name)
            placed.append(name)
    except BaseException:
        for name in placed:
            with suppress(OSError):
                os.replace(directory / name, stage / name)
        for name in moved:
            with suppress(OSError):
                os.replace(aside / name, directory / name)
        raise


def write_all(directory, index, title="Index", *, formats=FORMATS, paper="a4", columns=2, font_size=9.0,
              letter_pages=False, messages=(), protect=()):
    """Write the chosen formats and a report into directory. Returns the paths written.

    Files are written to a private folder first and published together, so directory holds either the
    previous complete index or this one. Files the previous run wrote and this one does not are removed.
    A destination that is one of the protect paths, such as an input book, stops the run before any writing.
    """
    directory.mkdir(parents=True, exist_ok=True)
    names = output_names(formats, bool(index.left_out))
    with directory_lock(directory):
        retire = [name for name in previous_names(directory) if name not in names]
        clashes = collisions([directory / name for name in [*names, *retire]], protect)
        if clashes:
            raise ValueError(f"Writing the index would replace the input {clashes[0]}. Choose another --output.")
        stage = Path(mkdtemp(prefix=".book-index-stage-", dir=directory))
        try:
            layout = dict(paper=paper, columns=columns, font_size=font_size, letter_pages=letter_pages)
            writers = {
                "pdf": lambda path: write_pdf(path, index, title, **layout),
                "docx": lambda path: write_docx(path, index, title, **layout),
                "txt": lambda path: atomic_write(path, lambda stream: write_text(stream, index)),
                "html": lambda path: atomic_write(path, lambda stream: write_html(stream, index, title, letter_pages)),
                "csv": lambda path: atomic_write(path, lambda stream: write_csv(stream, index)),
                "json": lambda path: atomic_write(path, lambda stream: write_json(stream, index, title)),
                "left-out.csv": lambda path: atomic_write(path, lambda stream: write_left_out(stream, index)),
            }
            written = [directory / name for name in names]
            for name in names[:-1]:
                writers[name.removeprefix("index.")](stage / name)
            atomic_write(stage / names[-1], lambda stream: write_report(stream, index, written, messages))
            publish(stage, directory, names, retire)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    return written
