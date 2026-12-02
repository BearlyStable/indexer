"""Local Tesseract OCR of complete pages and composited, visible image regions."""

from collections import defaultdict
import csv
from dataclasses import dataclass, field
import io
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata

import pymupdf


@dataclass
class Line:
    text: str
    box: tuple
    size: float
    edge: bool
    source: str = "native"
    confidence: float | None = None
    review: bool = False
    marks: list = field(default_factory=list)  # [start, end, style] runs; style holds b, i and m
    block: int = -1  # lines of one paragraph share a block number


@dataclass(frozen=True)
class OCRSettings:
    language: str = "eng"
    dpi: int = 200
    retry_dpi: int = 300
    timeout: float = 30.0
    executable: str = "tesseract"
    full_page: bool = False

    def __post_init__(self):
        code = r"[\w-]+(?:/[\w-]+)*"
        if not re.fullmatch(rf"{code}(?:\+{code})*", self.language):
            raise ValueError("Expected Tesseract language codes such as eng or eng+spa")
        if self.dpi <= 0 or self.retry_dpi < 0:
            raise ValueError("OCR DPI must be positive and retry DPI must be nonnegative")
        if self.timeout <= 0 or not math.isfinite(self.timeout):
            raise ValueError("OCR timeout must be a positive, finite duration")


@dataclass
class OCRResult:
    lines: list[Line] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    regions: int = 0
    retries: int = 0
    empty_regions: int = 0


def find_tesseract():
    binary = shutil.which("tesseract")
    if binary:
        return binary
    if os.name == "nt":
        for key in ("ProgramFiles", "LOCALAPPDATA", "ProgramFiles(x86)"):
            if folder := os.environ.get(key):
                for directory in (Path(folder), Path(folder) / "Programs"):
                    binary = directory / "Tesseract-OCR" / "tesseract.exe"
                    if binary.is_file():
                        return str(binary)
    return None


def available_languages(executable):
    try:
        result = subprocess.run([executable, "--list-langs"], capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError("Could not query Tesseract languages") from error
    return [line.strip() for line in result.stdout.decode("utf-8", "replace").splitlines()[1:] if line.strip()]


def readable(text):
    return any(c.isalnum() for c in text) and sum(
        c == "\ufffd" or unicodedata.category(c) in {"Co", "Cc"} for c in text
    ) <= len(text) * .1


def regions(page, native):
    lengths = [len(line.text.strip()) for line in native]
    readable_chars = sum(length for line, length in zip(native, lengths) if readable(line.text))
    if not readable_chars or readable_chars < .5 * sum(lengths):
        return [("ocr-page", page.rect)]
    clips = []
    for image in page.get_image_info():
        clip = (pymupdf.Rect(image["bbox"]) * page.rotation_matrix) & page.rect
        if clip.width >= 8 and clip.height >= 8:
            clips.append(clip)
    unique = []
    for clip in sorted(clips, key=lambda rect: -rect.get_area()):
        if not any(outer.contains(clip) for outer in unique):
            unique.append(clip)
    return [("ocr-region", clip) for clip in unique]


@dataclass
class Word:
    text: str
    box: pymupdf.Rect
    confidence: float


def recognize(page, clip, settings, dpi):
    scale = dpi / 72
    # Bound the raster allocation even on unusually large media boxes.
    if math.ceil(clip.width * scale + 1) * math.ceil(clip.height * scale + 1) > 32_000_000:
        raise ValueError("OCR raster exceeds 32 megapixels; select a lower DPI")
    pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace=pymupdf.csGRAY, alpha=False)
    command = [settings.executable, "stdin", "stdout", "-l", settings.language,
               "--dpi", str(dpi), "--psm", "11", "-c", "tessedit_create_tsv=1"]
    try:
        env = dict(os.environ)
        env.setdefault("OMP_THREAD_LIMIT", "1")
        result = subprocess.run(command, input=pix.tobytes("png"), capture_output=True,
                                timeout=settings.timeout, check=True, env=env)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"OCR timed out after {settings.timeout:g} seconds") from error
    except (subprocess.CalledProcessError, OSError) as error:
        raise RuntimeError("Tesseract failed; check the executable and language data") from error

    lines = defaultdict(list)
    reader = csv.DictReader(io.StringIO(result.stdout.decode("utf-8-sig")), delimiter="\t", quoting=csv.QUOTE_NONE)
    required = {"level", "block_num", "par_num", "line_num", "left", "top", "width", "height", "text", "conf"}
    if not required.issubset(reader.fieldnames or ()):
        raise ValueError("Tesseract returned an invalid TSV header")
    for row in reader:
        if row["level"] != "5" or not (value := (row["text"] or "").strip()):
            continue
        x, y, width, height = (int(row[key]) for key in ("left", "top", "width", "height"))
        confidence = float(row["conf"])
        if not (0 <= confidence <= 100 and width > 0 and height > 0):
            continue
        visible = pymupdf.Rect((pix.x + x) / scale, (pix.y + y) / scale,
                               (pix.x + x + width) / scale, (pix.y + y + height) / scale) & clip
        if not visible.is_empty:
            group = row["block_num"], row["par_num"], row["line_num"]
            lines[group].append(Word(value, visible * page.derotation_matrix, confidence))
    return list(lines.values())


def quality(lines):
    return sum(len(word.text) * word.confidence for line in lines for word in line)


def uncertain(lines):
    return not lines or any(word.confidence < 60 for line in lines for word in line)


def already_present(word, nearby):
    for text, box in nearby:
        overlap = (box & word.box).get_area()
        if overlap < .55 * min(box.get_area(), word.box.get_area()) or not overlap:
            continue
        if text.casefold() == word.text.casefold():
            return True
        # Native font boxes include ascenders and descenders. A close fit in
        # width and a shared center line can identify an OCR misspelling.
        if overlap >= .8 * word.box.get_area() and .75 <= box.width / word.box.width <= 1.35:
            return True
    return False


def append_run(result, page, run, source):
    if not run:
        return
    box = pymupdf.Rect(run[0].box)
    for word in run[1:]:
        box |= word.box
    visible = box * page.rotation_matrix
    edge = visible.y1 <= page.rect.height * .12 or visible.y0 >= page.rect.height * .88
    confidence = sum(word.confidence * len(word.text) for word in run) / sum(len(word.text) for word in run)
    result.lines.append(Line(" ".join(word.text for word in run), tuple(box), visible.height, edge, source,
                             round(confidence, 1), any(word.confidence < 60 for word in run)))


def extract_ocr(page, native, settings):
    result = OCRResult()
    try:
        clips = [("ocr-page", page.rect)] if settings.full_page else regions(page, native)
    except (RuntimeError, ValueError) as error:
        result.errors.append(f"Image region detection failed: {error}")
        return result
    if not clips:
        return result
    # Restrict spatial comparisons to words in intersecting horizontal bands.
    words = defaultdict(list)

    def bands(box):
        return range(math.floor(box.y0 / 32), math.floor(box.y1 / 32) + 1)

    def remember(text, box):
        for band in bands(box):
            words[band].append((text, box))

    for w in page.get_text("words"):
        if readable(w[4]):
            remember(w[4], pymupdf.Rect(w[:4]))
    for source, clip in clips:
        result.regions += 1
        try:
            lines = recognize(page, clip, settings, settings.dpi)
            if settings.retry_dpi > settings.dpi and uncertain(lines):
                result.retries += 1
                try:
                    retry = recognize(page, clip, settings, settings.retry_dpi)
                    if quality(retry) > quality(lines):
                        lines = retry
                except (RuntimeError, ValueError) as error:
                    result.errors.append(f"{source} {result.regions} retry: {error}")
        except (RuntimeError, ValueError) as error:
            result.errors.append(f"{source} {result.regions}: {error}")
            continue
        if not lines:
            result.empty_regions += 1
        for line in lines:
            run = []
            for word in line:
                nearby = (entry for band in bands(word.box) for entry in words[band])
                if already_present(word, nearby):
                    append_run(result, page, run, source)
                    run = []
                else:
                    run.append(word)
                    remember(word.text, word.box)
            append_run(result, page, run, source)
    return result
