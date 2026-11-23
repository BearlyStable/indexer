"""Load durable editorial edits and apply them to current evidence."""

from collections import defaultdict
import re
import tomllib


def heading(value):
    return " ".join(value.casefold().split())


def required_text(record, name):
    value = record.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected a nonempty {name}")
    return value.strip()


class Review:
    def __init__(self, path=None):
        data = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path else {}
        if data.keys() - {"aliases", "exclude", "pin", "label"}:
            raise ValueError("Unknown review setting")
        aliases = data.get("aliases", {})
        excluded = data.get("exclude", [])
        if not isinstance(aliases, dict) or not isinstance(excluded, list):
            raise ValueError("Expected an aliases table and an exclude array")
        self.aliases = {heading(key): required_text(aliases, key) for key in aliases}
        self.excluded = {heading(required_text({"term": value}, "term")) for value in excluded}
        for key, value in self.aliases.items():
            if heading(value) != key and heading(value) in self.aliases:
                raise ValueError("Aliases must point directly to a final heading")
        self.labels = defaultdict(dict)
        self.pins = defaultdict(list)
        for kind in ("label", "pin"):
            edits = data.get(kind, [])
            if not isinstance(edits, list) or any(not isinstance(edit, dict) for edit in edits):
                raise ValueError(f"Expected [[{kind}]] tables")
            for edit in edits:
                digest = required_text(edit, "document_sha256").lower()
                page = edit.get("physical_page")
                if not re.fullmatch(r"[0-9a-f]{64}", digest) or type(page) is not int or page < 1:
                    raise ValueError("Expected a SHA-256 fingerprint and a positive physical_page")
                if kind == "label":
                    if page in self.labels[digest]:
                        raise ValueError("Duplicate printed-label correction")
                    self.labels[digest][page] = required_text(edit, "printed_label")
                else:
                    term = heading(required_text(edit, "term"))
                    evidence = required_text(edit, "evidence_id").lower() if "evidence_id" in edit else None
                    if evidence and not re.fullmatch(r"[0-9a-f]{64}", evidence):
                        raise ValueError("Expected a SHA-256 evidence_id")
                    self.pins[digest, page, term].append(evidence)
        self.used_labels = set()
        self.used_pins = set()

    def labels_for(self, digest, count):
        labels = {page: text for page, text in self.labels.get(digest, {}).items() if page <= count}
        self.used_labels.update((digest, page) for page in labels)
        return labels

    def edit(self, rows):
        for row in rows:
            key = heading(row["term"])
            term = self.aliases.get(key, row["term"])
            canonical = heading(term)
            if key in self.excluded or canonical in self.excluded:
                continue
            locator = row["document_sha256"], row["physical_page"], canonical
            matches = {evidence for evidence in self.pins.get(locator, [])
                       if evidence is None or evidence == row["evidence_id"]}
            self.used_pins.update((*locator, evidence) for evidence in matches)
            yield dict(row, term=term, pinned=bool(matches))

    def audit(self):
        return {
            "applied_labels": len(self.used_labels),
            "applied_pins": len(self.used_pins),
            "stale_labels": [dict(document_sha256=digest, physical_page=page)
                             for digest, pages in self.labels.items() for page in pages
                             if (digest, page) not in self.used_labels],
            "stale_pins": [dict(document_sha256=digest, physical_page=page, term=term, evidence_id=evidence)
                           for (digest, page, term), values in self.pins.items() for evidence in values
                           if (digest, page, term, evidence) not in self.used_pins],
        }
