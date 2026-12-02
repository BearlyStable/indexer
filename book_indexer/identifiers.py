"""Exact lookup targets: event IDs, ports, status codes, CVEs, technique IDs, SIDs, paths and file names."""

import re

EVENT_CONTEXT = re.compile(
    r"\b(?:event\s*ids?|event\s+codes?|event(?:\s+log)?\s+(?=\d))\s*[:=#]?\s*"
    r"(\d{1,5}(?:(?:\s*[,;/]\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)\d{1,5})*)(?![\w-]|\.\d)", re.I
)
EVENT_XML = re.compile(r"<EventID(?:\s+[^>]*)?>\s*(\d{1,5})\s*</EventID>", re.I)
AUDIT_HEADING = re.compile(r"^\s*(\d{4})\s*\([SF]\)(?!\w)", re.I)
EVENT_LABEL = re.compile(r"^\s*(?:windows\s+)?event\s*ids?\s*[:=]?\s*$", re.I)
EVENT_TABLE_HEADER = re.compile(r"^\s*(?:windows\s+)?event\s*ids?\s+(?:description|name|event)\b", re.I)
EVENT_ROW = re.compile(r"^\s*(\d{1,5})(?:\s*(?:[:|–—]|-(?=\s))\s*\S.*|\s+\S.*)?\s*$")
HTTP_STATUS = re.compile(r"\bHTTP\s+(?:(?:response\s+)?status(?:\s+code)?\s*[:=#]?\s*)?(\d{3})(?![\w-]|\.\d)", re.I)
PORT = re.compile(r"\b(?:(TCP|UDP)\s+)?ports?\s*[:=#]?\s*(\d{1,5})(?![\w-]|\.\d)", re.I)
TRANSPORT_PORT = re.compile(r"(?<![\w.-])(\d{1,5})\s*/\s*(TCP|UDP)\b", re.I)
PATTERNS = {
    "sid": re.compile(r"(?<![\w-])S-\d+-\d+(?:-\d+){1,15}(?![\w-])", re.I),
    "cve": re.compile(r"(?<![\w-])CVE-\d{4}-\d{4,}(?![\w-])", re.I),
    "technique": re.compile(r"(?<![\w.-])T\d{4}(?:\.\d{3})?(?![\w-]|\.\d)"),
}
ARTIFACT = re.compile(
    r"(?<![\w/@.])(?:%[A-Za-z_][\w]*%(?:\\[\w.$-]+)*"
    r"|(?:HKLM|HKCU|HKCR|HKU|HKEY_[A-Z_]+)(?:\\[\w.$ -]*[\w.$-])+"
    r"|/(?:[\w.-]+/)+[\w.-]*"
    r"|[A-Za-z]:\\(?:[\w.$-]+\\)*[\w.$-]+"
    r"|[\w][\w.-]*\.(?:exe|dll|sys|evtx|json|xml|conf|cfg|ini|ps1|psm1|bat|cmd|vbs|py|sh|rb|pl|php|yml|yaml|log"
    r"|pcap|pcapng|db|sqlite|plist|reg|msi|lnk|pf|dmp|mem|vmem|raw|img|iso|e01|zip|tar|gz|key|pem|crt|csv)\b)", re.I
)


def identifiers(text):
    """Yield (heading, kind) for every exact identifier written in one line of text."""
    for pattern in (EVENT_CONTEXT, EVENT_XML, AUDIT_HEADING):
        for match in pattern.finditer(text):
            for number in re.findall(r"\d+", match[1]):
                if int(number) <= 65535:
                    yield f"Event ID {int(number)}", "event ID"
    for match in HTTP_STATUS.finditer(text):
        if 100 <= int(match[1]) <= 599:
            yield f"HTTP status {int(match[1])}", "http status"
    ports = ((match[1], match[2]) for match in PORT.finditer(text))
    transport_ports = ((match[2], match[1]) for match in TRANSPORT_PORT.finditer(text))
    for protocol, digits in (*ports, *transport_ports):
        number = int(digits)
        if 1 <= number <= 65535:
            yield f"Port {number}", "port"
            if protocol:
                yield f"{protocol.upper()} port {number}", "port"
    for match in ARTIFACT.finditer(text):
        value = match[0].rstrip(".")
        if len(value) > 3 and not value.startswith("//"):
            yield value, "artifact"
    for kind, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            yield match[0].upper(), kind


def event_table_rows(lines):
    """Event IDs listed in a table column under an 'Event ID' header."""
    header = previous = None
    for line in sorted(lines, key=lambda line: (line.box[1], line.box[0])):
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
        yield f"Event ID {int(row[1])}", "event ID"


def wrapped_identifiers(lines):
    """Identifiers split over two lines, such as 'Event ID:' followed by '4624'."""
    for first, second in zip(lines, lines[1:]):
        x0, y0, x1, y1 = first.box
        left, top, _, _ = second.box
        height = max(y1 - y0, 1)
        if (first.source != second.source or first.edge != second.edge
                or abs(x0 - left) > height or not 0 <= top - y0 <= height * 2 or top == y0):
            continue
        prefix, continuation = first.text.rstrip(), second.text.lstrip()
        if not re.match(r"\d", continuation):
            continue
        if re.search(r"\b(?:Event\s*IDs?|HTTP\s+status|(?:TCP\s+|UDP\s+)?port)\s*[:=#]?$", prefix, re.I):
            text = prefix + " " + continuation
        elif re.search(r"\b(?:S-\d+-\d+(?:-\d+)*|CVE-\d{4})-$", prefix, re.I):
            text = prefix + continuation
        else:
            continue
        alone = set(identifiers(prefix)) | set(identifiers(continuation))
        yield from (item for item in identifiers(text) if item not in alone)

