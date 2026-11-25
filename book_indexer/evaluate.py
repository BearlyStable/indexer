"""Evaluate query-to-page retrieval on a local labeled lookup set."""

from collections import Counter, defaultdict
from functools import lru_cache
import json
from math import log1p
import re
from statistics import median
from time import perf_counter

from .candidates import STOP, WORD


def key(text):
    return " ".join(text.casefold().split())


def page_key(row):
    return row["volume"], row["physical_page"]


def legacy_references(index_path, report_path, mappings, locator_mode="printed"):
    data = json.loads(report_path.read_text(encoding="utf-8"))
    aliases = {}
    for mapping in mappings:
        number, separator, alias = mapping.partition("=")
        if not separator or not number.isascii() or not number.isdecimal() or int(number) < 1 or not alias:
            raise ValueError("Use --volume NUMBER=ALIAS")
        if int(number) in aliases:
            raise ValueError("Duplicate legacy volume number")
        aliases[int(number)] = alias
    pages = {}
    for alias in aliases.values():
        matches = [item for item in data["inputs"] if item.get("volume") == alias and "pages" in item]
        if len(matches) != 1:
            raise ValueError(f"Expected a unique indexed volume for {alias}")
        by_label = defaultdict(list)
        for page in matches[0]["pages"]:
            if locator_mode == "pdf2index-0.1.0":
                if page["physical_page"] >= 3:
                    by_label[str(page["physical_page"] - 2)].append(page["physical_page"])
            elif page["label_status"] in {"detected", "override"} and page["printed_label"]:
                by_label[page["printed_label"].casefold()].append(page["physical_page"])
        pages[alias] = {label: values[0] for label, values in by_label.items() if len(values) == 1}
    references = []
    seen = set()
    unresolved = 0
    headings = set()
    for line in index_path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^(.+?):\s+(?=\d+\()", line)
        if not match:
            continue
        term = match[1]
        headings.add(key(term))
        for volume, labels in re.findall(r"(\d+)\(([^)]+)\)", line[match.end():]):
            alias = aliases.get(int(volume))
            for label in map(str.strip, labels.split(",")):
                physical = pages.get(alias, {}).get(label.casefold())
                if physical is None:
                    unresolved += 1
                    continue
                identity = key(term), alias, physical
                if identity not in seen:
                    seen.add(identity)
                    references.append(dict(term=term, volume=alias, physical_page=physical,
                                           evidence="", score=0, source="legacy"))
    return dict(references=references, unresolved=unresolved, headings=sorted(headings))


@lru_cache(maxsize=256)
def identifier_pattern(word):
    return re.compile(rf"(?<![\w.-]){re.escape(word)}(?![\w-]|\.\d)")


def contains(text, word):
    if any(character.isdigit() for character in word):
        return bool(identifier_pattern(word).search(text))
    return word in text


def match_score(query, words, row):
    term = key(row["term"])
    evidence = key(row.get("evidence", ""))
    if not all(contains(term, word) or contains(evidence, word) for word in words):
        return -1
    if query == term:
        return 3
    in_heading = all(contains(term, word) for word in words)
    if in_heading and query in term:
        return 2
    return int(in_heading)


def lookup(query, references):
    query = key(query)
    words = query.split()
    ranked = {}
    for row in references:
        match = match_score(query, words, row)
        if match < 0:
            continue
        page = page_key(row)
        score = match, bool(row.get("pinned")), row.get("score", 0)
        if page not in ranked or score > ranked[page]:
            ranked[page] = score
    return sorted(ranked, key=ranked.get, reverse=True)


def lookup_rows(query, references, ranking, limit, *, lexical=None, reranker=None, pages=()):
    query = key(query)
    if not query or limit < 1:
        raise ValueError("Supply a nonempty query and a positive result limit")
    if ranking in {"lexical", "full-text"}:
        lexical = lexical or LexicalLookup(references, pages if ranking == "full-text" else ())
        found = lexical.search(query)
    else:
        found = lookup(query, references)
    found = found[:max(12, limit) if reranker else limit]
    by_page = defaultdict(list)
    for row in references:
        by_page[page_key(row)].append(row)
    words = query.split()
    wanted = tokens(query)

    def relevance(row):
        match = match_score(query, words, row)
        overlap = len(wanted & tokens(row["term"] + " " + row.get("evidence", "")))
        return match, overlap, bool(row.get("pinned")), row.get("score", 0)

    rows = []
    for page in found:
        evidence = by_page[page]
        if lexical and page in lexical.text_pages:
            metadata = lexical.text_pages[page]
            best_line = max(metadata["text"].splitlines(), default="", key=lambda line: len(wanted & tokens(line)))
            row = {key: value for key, value in metadata.items() if key != "text"}
            evidence.append(dict(row, term="Page text", evidence=best_line, source="page-text", score=0))
        rows.append(max(evidence, key=relevance))
    if reranker:
        rows = reranker.rank(query, rows[:12]) + rows[12:]
    return rows[:limit]


def tokens(text):
    result = set()
    for match in WORD.finditer(text.casefold()):
        word = match[0]
        if word in STOP or len(word) < 2:
            continue
        if word.isalpha() and len(word) >= 5:
            word = re.sub(r"(?:ing|ed|s)$", "", word)
        result.add(word)
    return result


class LexicalLookup:
    def __init__(self, references, search_pages=()):
        self.references = references
        self.text_pages = {page_key(page): page for page in search_pages}
        self.baseline = LexicalLookup(references) if self.text_pages else None
        pages = defaultdict(set)
        for row in references:
            pages[page_key(row)].update(tokens(row["term"] + " " + row.get("evidence", "")))
        self.index_words = {page: words.copy() for page, words in pages.items()}
        for page, record in self.text_pages.items():
            pages[page].update(tokens(record["text"]))
        frequency = Counter(token for words in pages.values() for token in words)
        self.weight = {token: log1p(len(pages) / count) for token, count in frequency.items()}
        self.pages = pages

    def search(self, query):
        exact = lookup(query, self.references)
        wanted = tokens(query)
        if not wanted:
            return exact
        scores = {}
        identifiers = {token for token in wanted if any(character.isdigit() for character in token)}
        for page, words in self.pages.items():
            hits = words & wanted
            if identifiers <= hits and len(hits) >= min(2, len(wanted)):
                indexed = hits & self.index_words.get(page, set())
                scores[page] = sum(self.weight[token] * (1.25 if token in indexed else 1) for token in sorted(hits))
        ranked = sorted(scores, key=scores.get, reverse=True)
        if self.baseline:
            indexed = self.baseline.search(query)
            return list(dict.fromkeys([*indexed[:3], *ranked, *indexed[3:]]))
        return list(dict.fromkeys([*exact, *ranked]))


def evaluate(target_path, index_paths, ranking="exact", reranker=None):
    targets = json.loads(target_path.read_text(encoding="utf-8-sig"))
    if not isinstance(targets, list) or not targets:
        raise ValueError("Expected a nonempty array of lookup targets")
    reports = []
    for index in index_paths:
        data = json.loads(index.read_text(encoding="utf-8-sig"))
        references = data["references"]
        lexical = (LexicalLookup(references, data.get("pages", []) if ranking == "full-text" else ())
                   if ranking in {"lexical", "full-text"} else None)
        groups = defaultdict(list)
        details = []
        for target in targets:
            query = target["query"].strip()
            pages = target["pages"]
            if not query or pages is not None and (not pages or any(
                not isinstance(row["volume"], str) or type(row["physical_page"]) is not int
                or row["physical_page"] < 1 for row in pages
            )):
                raise ValueError("Each target needs a query and either acceptable pages or null")
            start = perf_counter()
            if reranker:
                results = [page_key(row) for row in lookup_rows(query, references, ranking, 3,
                                                               lexical=lexical, reranker=reranker)]
            else:
                results = (lexical.search(query) if lexical else lookup(query, references))[:3]
            elapsed = perf_counter() - start
            expected = {page_key(row) for row in pages} if pages is not None else None
            rank = next((position for position, page in enumerate(results, 1) if page in expected), None) if expected else None
            group = target.get("split", "held-out"), target.get("kind", "unclassified")
            details.append(dict(query=query, split=group[0], kind=group[1], rank=rank,
                                no_direct_source=expected is None, pages=results, automatic_seconds=elapsed))
            groups[group].append((rank, expected is None, target.get("seconds"),
                                  len(results) if expected is None else sum(page not in expected for page in results),
                                  elapsed))
        summary = []
        for (split, kind), results in sorted(groups.items()):
            timings = [seconds for _, _, seconds, _, _ in results if seconds is not None]
            summary.append(dict(split=split, kind=kind, scored=sum(not absent for _, absent, *_ in results),
                                top_one=sum(rank == 1 for rank, *_ in results),
                                top_three=sum(rank is not None for rank, *_ in results),
                                no_direct_source=sum(absent for _, absent, *_ in results),
                                other_result_pages=sum(other for *_, other, elapsed in results),
                                median_automatic_seconds=median(elapsed for *_, elapsed in results),
                                median_recorded_seconds=median(timings) if timings else None))
        reports.append(dict(index=str(index), ranking=ranking, model=reranker.model if reranker else None,
                            model_provider=reranker.provider if reranker else None,
                            model_failure=reranker.failure if reranker else None, summary=summary, lookups=details))
    return reports
