"""Independent candidate methods for a page of evidence lines."""

from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
import re


METHODS = ("structure", "tokens", "identifiers", "wordbooks", "keywords")
DEFINITION = re.compile(r"^(.{2,75}?)\s+(is defined as|refers to|means|denotes|is)\s+(.+)", re.I)
REVERSE_DEFINITION = re.compile(r"^(.{2,100}?)\s+(?:is (?:called|known as)|is referred to as)\s+(.+)", re.I)
DEFINITION_DETAIL = re.compile(r"[;.!?](?=\s|$)|,|\s+(?:in this|for example)\s+", re.I)
COMPARISON = re.compile(r"^(?:compare\s+)?([^,:;]{1,75}?)\s+(?:vs\.?|versus)\s+([^,:;]{1,75})(?=[:;]|$)", re.I)
UNLIKE = re.compile(
    r"^unlike\s+([^,]{1,75}),\s+(.{1,75}?)\s+"
    r"(?:is|are|uses?|has|have|can|will|does|contains?|supports?|provides?)\s+", re.I,
)
DEFAULTS = (
    re.compile(r"^by default,?\s+(.{2,75}?)\s+(?:is|are|defaults? to)\s+\S", re.I),
    re.compile(r"^default\s+(?:(?:value|setting) for\s+)?(.{2,75}?)(?:\s+(?:is|are)\s+|:\s*)\S", re.I),
    re.compile(r"^(.{2,75}?)\s+(?:defaults? to\s+\S|(?:is|are)\s+.+?\s+by default\b)", re.I),
)
CAPTION = re.compile(r"^(?:Figure|Table)\s+\d+[.:]\s*(.+)", re.I)
TECHNICAL = re.compile(r"(?<![\w-])(?:--[\w-]+|\.[A-Z][A-Z0-9]+|[A-Z][\w]*\+\+|[A-Z][A-Z0-9]{1,9})(?![\w+-])")
WORD = re.compile(r"(?:--|\.(?=[A-Za-z]))?[^\W_]+(?:[_.-][^\W_]+)*(?:\+\+|#)?")
STOP = frozenset("""
a about also an and are as at be been both but by can could did do does each for from had has have how
i if in into is it its may more most must no not of on one only or other our should so some such than
that the their them then there these they this those through to two up use used using was we were what
when where which who will with would you your
""".split())
EVENT_CONTEXT = re.compile(
    r"\b(?:event\s*ids?|event\s+codes?|event(?:\s+log)?\s+(?=\d))\s*[:=#]?\s*"
    r"(\d{1,5}(?:(?:\s*[,;/]\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)\d{1,5})*)(?![\w-]|\.\d)", re.I
)
EVENT_XML = re.compile(r"<EventID(?:\s+[^>]*)?>\s*(\d{1,5})\s*</EventID>", re.I)
AUDIT_HEADING = re.compile(r"^\s*(\d{4})\s*\([SF]\)(?!\w)", re.I)
EVENT_LABEL = re.compile(r"^\s*(?:windows\s+)?event\s*ids?\s*[:=]?\s*$", re.I)
EVENT_TABLE_HEADER = re.compile(r"^\s*(?:windows\s+)?event\s*ids?\s+(?:description|name|event)\b", re.I)
EVENT_ROW = re.compile(r"^\s*(\d{1,5})(?:\s*(?:[:|\u2013\u2014]|-(?=\s))\s*\S.*|\s+\S.*)?\s*$")
HTTP_STATUS = re.compile(r"\bHTTP\s+(?:(?:response\s+)?status(?:\s+code)?\s*[:=#]?\s*)?(\d{3})(?![\w-]|\.\d)", re.I)
PORT = re.compile(r"\b(?:(TCP|UDP)\s+)?ports?\s*[:=#]?\s*(\d{1,5})(?![\w-]|\.\d)", re.I)
TRANSPORT_PORT = re.compile(r"(?<![\w.-])(\d{1,5})\s*/\s*(TCP|UDP)\b", re.I)
IDENTIFIERS = {
    "sid": re.compile(r"(?<![\w-])S-\d+-\d+(?:-\d+){1,15}(?![\w-])", re.I),
    "cve": re.compile(r"(?<![\w-])CVE-\d{4}-\d{4,}(?![\w-])", re.I),
    "mitre technique": re.compile(r"(?<![\w.-])T\d{4}(?:\.\d{3})?(?![\w-]|\.\d)"),
}
ARTIFACT = re.compile(
    r"(?<![\w/@])(?:%[A-Za-z_][\w]*%|/(?:[\w.-]+/)+[\w.-]*"
    r"|[A-Za-z]:\\(?:[\w.-]+\\)*[\w.-]+"
    r"|[\w][\w.-]*\.(?:exe|dll|sys|evtx|json|xml|conf|ini|ps1|py|sh|yml|yaml|log)\b)", re.I
)
STARTER_TERMS = (
    "Active Directory", "access token", "audit policy", "event log", "Group Policy",
    "Kerberos", "logon session", "PowerShell", "process creation", "security identifier",
    "security principal", "Security Account Manager", "Sysmon", "Windows Event Log",
    "access control entry", "access control list", "command line", "digital signature",
    "endpoint detection", "incident response", "event correlation", "group membership",
    "network segmentation", "parent process", "process lineage", "registry key",
    "rules of engagement", "service account", "threat intelligence", "Windows Defender",
)


@dataclass(frozen=True)
class Candidate:
    term: str
    method: str
    role: str
    score: int


def read_wordbook(path: Path):
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = [" ".join(field.split()) for field in line.split("\t")]
        if any(not field for field in fields):
            raise ValueError(f"{path}, line {number}: empty wordbook field")
        yield fields


class Wordbooks:
    def __init__(self, english_paths=(), technical_paths=(), reference_terms=()):
        self.english = {word.casefold() for path in english_paths for (word,) in self.english_rows(path)}
        self.terms = {term.casefold(): term for term in STARTER_TERMS}
        for term in reference_terms:
            canonical = " ".join(term.split())
            if not canonical:
                continue
            self.terms[canonical.casefold()] = canonical
            base = re.sub(r"\s+\([A-Z][A-Z0-9]{1,9}\)$", "", canonical)
            if base != canonical:
                self.terms[base.casefold()] = canonical
        for path in technical_paths:
            for canonical, *aliases in read_wordbook(path):
                self.terms.update((spelling.casefold(), canonical) for spelling in (canonical, *aliases))
        self.widths = sorted({len(term.split()) for term in self.terms})

    @staticmethod
    def english_rows(path):
        for fields in read_wordbook(path):
            if len(fields) != 1 or not WORD.fullmatch(fields[0]):
                raise ValueError(f"{path}: expected one English word per line")
            yield fields

    def matches(self, text):
        # Use whitespace-delimited windows so dictionary spellings can include punctuation.
        words = text.split()
        for start in range(len(words)):
            for width in self.widths:
                if start + width > len(words):
                    break
                phrase = " ".join(words[start:start + width]).casefold()
                stripped = phrase.strip(",;:!?()[]{}<>\"'“”‘’").rstrip(".")
                term = self.terms.get(phrase) or self.terms.get(stripped)
                if term:
                    yield Candidate(term, "wordbooks", "technical term", 2)

    def canonical(self, term):
        return self.terms.get(" ".join(term.casefold().split()), term)


def lookup_phrase(text, min_words=1):
    phrase = " ".join(text.strip().rstrip(".").strip("\"\u201c\u201d").split())
    phrase = re.sub(r"^(?:a|an|the)\s+", "", phrase, flags=re.I)
    words = WORD.findall(phrase)
    if min_words <= len(words) <= 8 and any(word.casefold() not in STOP for word in words):
        return phrase
    return ""


def lookup_cues(text):
    default = next((match for pattern in DEFAULTS if (match := pattern.match(text))), None)
    if default:
        setting = lookup_phrase(default[1])
        if setting:
            yield Candidate(setting, "structure", "default", 5)
            yield Candidate(f"default {setting}", "structure", "default", 5)
        return

    comparison = COMPARISON.match(text) or UNLIKE.match(text)
    if comparison:
        left, right = (lookup_phrase(part) for part in comparison.groups())
        if left and right and left.casefold() != right.casefold():
            yield Candidate(f"{left} vs {right}", "structure", "comparison", 5)
            yield Candidate(left, "structure", "comparison", 4)
            yield Candidate(right, "structure", "comparison", 4)
        return

    reverse = REVERSE_DEFINITION.match(text)
    if reverse:
        term = lookup_phrase(DEFINITION_DETAIL.split(reverse[2], maxsplit=1)[0])
        descriptor = lookup_phrase(reverse[1], min_words=2)
    else:
        definition = DEFINITION.match(text)
        if not definition or len(definition[1].split()) > 8:
            return
        term = definition[1]
        detail = DEFINITION_DETAIL.split(definition[3], maxsplit=1)[0]
        descriptor = lookup_phrase(detail, min_words=2) if (
            definition[2].casefold() != "is" or re.match(r"^(?:a|an|the)\s+", detail, re.I)
        ) else ""
    if term:
        yield Candidate(term, "structure", "definition", 5)
    if descriptor and descriptor.casefold() != term.casefold():
        yield Candidate(descriptor, "structure", "definition description", 4)


def structure(text, heading):
    yield from lookup_cues(text)
    if heading and len(text.split()) <= 10:
        yield Candidate(text, "structure", "heading", 4)
    caption = CAPTION.match(text)
    if caption and 1 <= len(caption[1].split()) <= 10:
        yield Candidate(caption[1], "structure", "caption", 3)


def identifiers(text):
    for pattern in (EVENT_CONTEXT, EVENT_XML, AUDIT_HEADING):
        for match in pattern.finditer(text):
            for number in re.findall(r"\d+", match[1]):
                if int(number) <= 65535:
                    yield Candidate(f"Event ID {int(number)}", "identifiers", "event ID", 4)
    for match in HTTP_STATUS.finditer(text):
        number = int(match[1])
        if 100 <= number <= 599:
            yield Candidate(f"HTTP status {number}", "identifiers", "http status", 4)
    ports = ((match[1], match[2]) for match in PORT.finditer(text))
    transport_ports = ((match[2], match[1]) for match in TRANSPORT_PORT.finditer(text))
    for protocol, digits in (*ports, *transport_ports):
        number = int(digits)
        if 1 <= number <= 65535:
            yield Candidate(f"Port {number}", "identifiers", "port", 4)
            if protocol:
                yield Candidate(f"{protocol.upper()} port {number}", "identifiers", "port", 4)
    for match in ARTIFACT.finditer(text):
        yield Candidate(match[0].rstrip("."), "identifiers", "technical artifact", 4)
    for role, pattern in IDENTIFIERS.items():
        for match in pattern.finditer(text):
            yield Candidate(match[0].upper(), "identifiers", role, 4)


def event_table_rows(lines):
    header = previous = None
    ordered = sorted(lines, key=lambda line: (line.box[1], line.box[0]))
    for line in ordered:
        if EVENT_LABEL.fullmatch(line.text) or EVENT_TABLE_HEADER.match(line.text):
            header = previous = line
            continue
        if header is None:
            continue
        x0, y0, _, _ = line.box
        height = max(header.box[3] - header.box[1], 1)
        if y0 < previous.box[1] + height / 2:
            continue  # Another cell on the same row.
        if y0 - previous.box[3] > height * 2:
            header = None
            continue
        if x0 - header.box[0] > height * 2:
            continue  # A description or another column.
        row = EVENT_ROW.fullmatch(line.text)
        if abs(x0 - header.box[0]) > height * 2 or not row or int(row[1]) > 65535:
            header = None
            continue
        previous = line
        yield line, Candidate(f"Event ID {int(row[1])}", "identifiers", "event ID", 5)


def wrapped_identifiers(lines):
    for first, second in zip(lines, lines[1:]):
        x0, y0, x1, y1 = first.box
        left, top, right, bottom = second.box
        height = max(y1 - y0, 1)
        if (first.source != second.source or first.edge != second.edge
                or abs(x0 - left) > height or not 0 <= top - y0 <= height * 2 or top == y0):
            continue
        prefix, continuation = first.text.rstrip(), second.text.lstrip()
        if re.search(r"\b(?:Event\s*IDs?|HTTP\s+status|(?:TCP\s+|UDP\s+)?port)\s*[:=#]?$", prefix, re.I):
            if not re.match(r"\d", continuation):
                continue
            text = prefix + " " + continuation
        elif re.search(r"\b(?:S-\d+-\d+(?:-\d+)*|CVE-\d{4})-$", prefix, re.I):
            if not re.match(r"\d", continuation):
                continue
            text = prefix + continuation
        else:
            continue
        confidences = [line.confidence for line in (first, second) if line.confidence is not None]
        evidence = replace(first, text=text, box=(min(x0, left), y0, max(x1, right), max(y1, bottom)),
                           confidence=min(confidences) if confidences else None,
                           review=first.review or second.review)
        for item in identifiers(text):
            if item not in identifiers(prefix) and item not in identifiers(continuation):
                yield evidence, replace(item, score=6) if prefix.endswith((":", "=", "#")) else item


def keyword_phrases(text, tokens, english):
    for index, first in enumerate(tokens[:-1]):
        second = tokens[index + 1]
        if not text[first.end():second.start()].isspace():
            continue
        words = first[0], second[0]
        if any(not word.isalpha() or len(word) < 3 or word.casefold() in STOP for word in words):
            continue
        if english and not any(word.casefold() in english for word in words):
            continue
        yield " ".join(words)


def page_keywords(lines, english):
    tokens = [list(WORD.finditer(line.text)) for line in lines]
    singles = [{match[0].casefold(): match[0] for match in line
                if match[0].isalpha() and len(match[0]) >= 5 and match[0].casefold() not in STOP
                and (not english or match[0].casefold() in english)} for line in tokens]
    counts = Counter(key for line in singles for key in line)
    recurring_words = {word for word, count in counts.most_common(8) if count >= 2}
    phrases = [list(keyword_phrases(line.text, words, english)) for line, words in zip(lines, tokens)]
    frequency = Counter(phrase.casefold() for line in phrases for phrase in line)
    return [
        [word for key, word in single.items() if key in recurring_words]
        + [phrase for phrase in dict.fromkeys(pair) if frequency[phrase.casefold()] >= 2 or phrase.istitle()]
        for single, pair in zip(singles, phrases)
    ]


def page_candidates(lines, body_size, methods, wordbooks):
    keywords = page_keywords(lines, wordbooks.english) if "keywords" in methods else []
    if "identifiers" in methods:
        yield from event_table_rows(lines)
        yield from wrapped_identifiers(lines)
    for index, line in enumerate(lines):
        value = line.text
        if "structure" in methods:
            yield from ((line, item) for item in structure(value, line.size >= body_size * 1.18))
        if "tokens" in methods:
            for match in TECHNICAL.finditer(value):
                yield line, Candidate(match[0], "tokens", "technical token", 1)
        if "identifiers" in methods:
            yield from ((line, item) for item in identifiers(value))
        if "wordbooks" in methods:
            yield from ((line, item) for item in wordbooks.matches(value))
        if keywords:
            for term in keywords[index]:
                yield line, Candidate(term, "keywords", "page keyword", 1)
