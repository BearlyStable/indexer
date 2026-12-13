"""How headings are ordered and filed under letters."""

import re


def sort_key(term):
    """Alphabetical order as a reader scans it: '.gitignore' under G, '--force' under F."""
    stripped = re.sub(r"^[^\w]+", "", term).casefold()
    return (stripped or term.casefold()), term


def section(term):
    first = sort_key(term)[0][:1].upper()
    return first if first.isascii() and first.isalpha() else "#"
