"""Sub-entries: a heading met on more pages than it can cite is divided by what those pages are about.

'OpSec' on 78 pages cannot cite them all, and ten pages in a row are slow to search. A hand-made index
divides such a heading: 'OpSec, Rubeus 4(135)'. The qualifier here is another heading that the page is about,
because the page sets it as a title or heading or marks it, so the reader who looks for OpSec with Rubeus in
mind finds the one page that has both.
"""

from collections import defaultdict
import re

from .reading import E_BOLD, E_DEFINED, E_HEAD, E_PAGE, E_TITLE, E_USER

TOPIC = E_TITLE | E_PAGE | E_HEAD | E_DEFINED | E_BOLD
TITLE = E_TITLE | E_PAGE | E_HEAD
LABEL_PAGES, LABEL_SHARE = 8, .8  # A title heading this many sections, and little else, is a section label.
PAGES = 3  # Pages one sub-entry cites.
OVERFLOW = 2  # A heading is divided when it is on more than twice the pages it may cite.


def words(term):
    return set(re.findall(r"\w+", term.key.casefold())) | set(re.findall(r"\w+", term.expansion.casefold()))


def is_label(term):
    """True for a title the books repeat over many sections and hardly use otherwise: 'Expected Results',
    'Module Objectives', 'Summing Up'. It labels a kind of section rather than naming a subject, so it is
    neither a heading nor a qualifier, unless the reader listed it.
    """
    titled = sum(1 for record in term.pages.values() if record.bits & TITLE)
    return titled >= LABEL_PAGES and titled >= LABEL_SHARE * len(term.pages) and not term.bits & E_USER


def topics(terms):
    """Page id -> the chosen terms the page is about."""
    about = defaultdict(list)
    for term in terms:
        if is_label(term):
            continue
        for page, record in term.pages.items():
            if record.bits & TOPIC:
                about[page].append(term)
    return about


def qualifiers(term, about, cap, limit):
    """Up to limit (qualifier, [page ids]) for a term on more than twice cap pages, the most useful first.

    A qualifier is narrower than the term (it is on fewer pages) and shares no word with it, so that
    'incident response team' stays the family member it already is. Qualifiers that lead to pages where the
    term itself is used most come first; among equals, the narrower one.
    """
    if limit <= 0 or len(term.pages) <= OVERFLOW * cap:
        return []
    mine = words(term)
    groups = defaultdict(list)
    for page, record in term.pages.items():
        for other in about.get(page, ()):
            if (other is not term and len(other.pages) < len(term.pages) and not mine & words(other)
                    and other.reason != "abbreviation"):
                groups[other.key].append((min(record.count, 4), page))
    ranked = []
    by_key = {other.key: other for page in term.pages for other in about.get(page, ())}
    for key, found in groups.items():
        found.sort(key=lambda item: (-item[0], item[1]))
        pages = sorted(page for _, page in found[:PAGES])
        ranked.append((-sum(weight for weight, _ in found[:PAGES]), len(by_key[key].pages), key, pages))
    ranked.sort()
    chosen, covered = [], set()
    for _, _, key, pages in ranked:
        if not set(pages) <= covered:  # Two sub-entries that lead to the same pages are one too many.
            chosen.append((by_key[key], pages))
            covered.update(pages)
            if len(chosen) == limit:
                break
    return chosen
