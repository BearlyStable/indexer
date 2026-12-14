"""Validate release archives and write a checksum manifest."""

import argparse
from hashlib import file_digest
from pathlib import Path, PurePosixPath
import re
import tarfile
import tomllib
from zipfile import ZipFile


SOURCE_FILES = {
    "PKG-INFO", "README.md", "CHANGELOG.md", "CONTRIBUTING.md", "ROADMAP.md", "MANIFEST.in", "pyproject.toml",
    "setup.cfg",
}
EVALUATORS = {"gold_eval.py", "lookup_eval.py"}
METADATA = {"PKG-INFO", "SOURCES.txt", "dependency_links.txt", "entry_points.txt",
            "requires.txt", "top_level.txt", "METADATA", "WHEEL", "RECORD"}


def allowed(parts, *, source):
    if source and len(parts) == 1:
        return parts[0] in SOURCE_FILES
    if len(parts) != 2:
        return False
    directory, name = parts
    if directory == "book_indexer":
        return name == "UPSTREAM-LICENSE.txt" or re.fullmatch(r"[a-z_]+\.py", name) is not None
    if source and directory == "tests":
        return re.fullmatch(r"(?:test_[a-z_]+|support|__init__)\.py", name) is not None
    if source and directory == "scripts":
        return name in EVALUATORS
    metadata = directory == "book_indexer.egg-info" if source else (
        re.fullmatch(r"book_indexer-[\w.]+\.dist-info", directory) is not None
    )
    return metadata and name in METADATA


def check(directory, tag):
    version = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if tag != f"v{version}":
        raise SystemExit(f"Tag {tag} does not match package version {version}")
    wheel = directory / f"book_indexer-{version}-py3-none-any.whl"
    source = directory / f"book_indexer-{version}.tar.gz"
    if set(directory.glob("*.whl")) != {wheel} or set(directory.glob("*.tar.gz")) != {source}:
        raise SystemExit("Expected exactly one matching wheel and source archive")
    with ZipFile(wheel) as archive:
        for item in archive.infolist():
            if not item.is_dir() and not allowed(PurePosixPath(item.filename).parts, source=False):
                raise SystemExit(f"Unexpected wheel member: {item.filename}")
    with tarfile.open(source, "r:gz") as archive:
        missing = EVALUATORS.copy()
        for item in archive:
            parts = PurePosixPath(item.name).parts
            if item.isdir():
                continue
            if not item.isfile() or parts[:1] != (f"book_indexer-{version}",) or not allowed(parts[1:], source=True):
                raise SystemExit(f"Unexpected source archive member: {item.name}")
            if parts[1] == "scripts":
                missing.discard(parts[2])
        if missing:
            raise SystemExit(f"Missing source archive scripts: {', '.join(sorted(missing))}")
    checksums = []
    for path in (wheel, source):
        with path.open("rb") as stream:
            checksums.append(f"{file_digest(stream, 'sha256').hexdigest()}  {path.name}\n")
    (directory / "SHA256SUMS.txt").write_text("".join(checksums), encoding="ascii", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("tag")
    args = parser.parse_args()
    check(args.directory, args.tag)
