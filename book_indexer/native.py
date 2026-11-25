from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
import hashlib
from itertools import chain
from pathlib import Path
import re

import pymupdf

from .candidates import Candidate, identifiers, page_candidates, structure
from .ocr import Line, OCRResult, extract_ocr

LABEL = re.compile(r"(?:[0-9]{1,5}|(?i:(?=[ivxlcdm]+$)m{0,4}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})))\Z")
WATERMARK = re.compile(
    r"\b(?:licensed\s+(?:to|for)|watermarked\s+for|registered\s+to)\s*:|"
    r"^\s*(?:all rights reserved|for personal use only|do not distribute)(?:[.!]|$)",
    re.I,
)


@dataclass
class Page:
    number: int
    embedded: str
    printed: str
    label_status: str
    lines: list[Line]
    folios: set[str]
    ocr_errors: list[str] = field(default_factory=list)
    ocr_regions: int = 0
    ocr_retries: int = 0
    ocr_empty: int = 0


def extract(document, overrides, ocr=None, *, load=None, save=None):
    pages = []
    for page in document:
        number = page.number + 1
        cached = load(number) if load else None
        if cached is not None:
            pages.append(apply_label(resolve_folio(cached), overrides))
            continue
        lines = []
        for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]:
            for line in block.get("lines", []):
                spans = line["spans"]
                value = "".join(span["text"] for span in spans).strip()
                if not value:
                    continue
                box = tuple(line["bbox"])
                visible = pymupdf.Rect(box) * page.rotation_matrix
                edge = visible.y1 <= page.rect.height * .12 or visible.y0 >= page.rect.height * .88
                lines.append(Line(value, box, max(span["size"] for span in spans), edge))
        scan = extract_ocr(page, lines, ocr) if ocr is not None else OCRResult()
        lines.extend(scan.lines)
        result = resolve_folio(Page(number, page.get_label(), "", "missing", lines, set(), scan.errors,
                                    scan.regions, scan.retries, scan.empty_regions))
        if save:
            save(result)
        pages.append(apply_label(result, overrides))
    return pages


def resolve_folio(page):
    candidates = [line for line in page.lines if line.edge and LABEL.fullmatch(line.text)]
    folio_lines = ([line for line in candidates if line.source == "native"]
                   or [line for line in candidates if line.source == "ocr-page"])
    folios = {line.text for line in folio_lines}
    printed = next(iter(folios)) if len(folios) == 1 else ""
    status = ("ambiguous" if len(folios) > 1 else "missing" if not printed else
              "conflict" if page.embedded and printed.casefold() != page.embedded.casefold() else "detected")
    if status == "detected" and all(line.review for line in folio_lines):
        status = "uncertain"
    return replace(page, printed=printed, label_status=status, folios=folios)


def apply_label(page, overrides):
    if page.number in overrides:
        return replace(page, printed=overrides[page.number], label_status="override")
    return page


def noise_key(line):
    return re.sub(r"\s+", " ", line.text.casefold())


def indexable_pages(pages):
    edges = Counter(key for page in pages for key in {noise_key(line) for line in page.lines if line.edge})
    overlays = Counter(key for page in pages for key in {
        (noise_key(line), round(line.box[0] / 8), round(line.box[1] / 8)) for line in page.lines
    })
    threshold = max(4, (len(pages) * 3 + 3) // 4)
    for page in pages:
        lines = []
        for line in page.lines:
            if WATERMARK.search(line.text) or (line.edge and line.text in page.folios):
                continue
            key = noise_key(line)
            position = key, round(line.box[0] / 8), round(line.box[1] / 8)
            repeated = (line.edge and edges[key] >= 3) or overlays[position] >= threshold
            if not repeated or substantive_line(line):
                lines.append(line)
        yield page, lines


def substantive_line(line):
    return any(item.role != "technical artifact" for item in identifiers(line.text)) or any(
        item.role in {"definition", "default", "comparison"} for item in structure(line.text, False)
    )


def candidates(lines, body_size, methods, wordbooks):
    yield from page_candidates(lines, body_size, methods, wordbooks)
    if "structure" in methods:
        for line in lines:
            if (line.source != "native" and not line.review and line.confidence >= 75
                    and 2 <= len(line.text.split()) <= 6 and len(line.text) <= 65
                    and line.text[0].isupper() and line.text[-1].isalnum()):
                role = "image label" if line.source == "ocr-region" else "scan label"
                yield line, Candidate(line.text, "structure", role, 2)


def occurrences(path: Path, alias, fingerprint, pages, methods, wordbooks, semantic=None):
    for page, lines in indexable_pages(pages):
        sizes = Counter()
        for line in [line for line in lines if line.source == "native"] or lines:
            sizes[round(line.size, 1)] += len(line.text)
        body_size = sizes.most_common(1)[0][0] if sizes else 0
        page_candidates = candidates(lines, body_size, methods, wordbooks)
        if semantic is not None:
            page_candidates = chain(page_candidates, semantic(lines))
        for line, candidate in page_candidates:
            term = candidate.term
            if "wordbooks" in methods and candidate.method != "identifiers":
                term = wordbooks.canonical(term)
            yield dict(line_evidence(path, alias, fingerprint, page, line),
                       term=term, role=candidate.role, score=candidate.score, method=candidate.method)


def line_evidence(path, alias, fingerprint, page, line):
    identity = f"{fingerprint}:{page.number}:{line.box}:{line.text}"
    if line.source != "native":
        identity = f"{line.source}:{identity}"
    return dict(volume=alias, physical_page=page.number, embedded_label=page.embedded, printed_label=page.printed,
                label_status=page.label_status, page_uri=f"{path.as_uri()}#page={page.number}",
                document_sha256=fingerprint, evidence_id=hashlib.sha256(identity.encode()).hexdigest(),
                bbox=" ".join(f"{coordinate:.3f}" for coordinate in line.box), evidence=line.text,
                source=line.source, ocr_confidence=line.confidence, needs_review=line.review)


@dataclass
class PageEvidence:
    best_by_method: dict = field(default_factory=dict)
    roles: set[str] = field(default_factory=set)

    def add(self, row):
        self.roles.add(row["role"])
        method = row["method"]
        previous = self.best_by_method.get(method)
        if previous is None or evidence_rank(previous) < evidence_rank(row):
            self.best_by_method[method] = row

    def reference(self):
        best = max(self.best_by_method.values(), key=evidence_rank)
        row = {key: value for key, value in best.items() if key != "method"}
        return dict(row, roles=";".join(sorted(self.roles)), methods=";".join(sorted(self.best_by_method)),
                    score=best["score"] + min(2, len(self.best_by_method) - 1))


def merge_occurrences(rows):
    entries = defaultdict(lambda: defaultdict(PageEvidence))
    for row in rows:
        key = " ".join(row["term"].casefold().split())
        entries[key][row["page_uri"]].add(row)
    for term in sorted(entries):
        combined = (page.reference() for page in entries[term].values())
        ranked = sorted(combined, key=lambda row: (not row.get("pinned", False), -row["score"]))
        heading = ranked[0]["term"]
        yield from (dict(row, term=heading) for row in ranked)


def evidence_rank(row):
    return row.get("pinned", False), row["score"], not row.get("needs_review", False)
