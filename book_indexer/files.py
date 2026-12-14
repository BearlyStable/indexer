"""Find the PDFs named on the command line and write results without leaving half-written files."""

from contextlib import contextmanager
from glob import glob
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile, gettempdir
from time import monotonic, sleep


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


def same_file(first, second):
    """True when two paths name one file, through links, case or Windows short names."""
    try:
        return os.path.samefile(first, second)
    except OSError:
        return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def collisions(destinations, sources):
    """The destinations that would overwrite one of the sources."""
    return [path for path in destinations if any(same_file(path, source) for source in sources)]


@contextmanager
def directory_lock(directory, wait=300.0):
    """Hold an exclusive lock on directory, so two runs never publish into it at once.

    The operating system drops the lock when the process ends, so a crash leaves nothing to clean up.
    """
    # The lock lives in the temporary folder, so the output folder holds only the index files.
    key = sha256(os.path.normcase(str(Path(directory).resolve())).encode()).hexdigest()[:24]
    path = Path(gettempdir()) / f"book-index-{key}.lock"
    with open(path, "a+b") as stream:
        deadline = monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if monotonic() > deadline:
                    raise OSError(f"Another book-index run is still writing to {directory}") from None
                sleep(.2)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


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
