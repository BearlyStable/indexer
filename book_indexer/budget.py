"""Fit an index into a number of printed pages by leaving out the weakest headings."""

from dataclasses import replace

# The evidence behind a heading, strongest first. What a book sets apart as a subject outranks a name it uses,
# which outranks a phrase it only repeats. A reason that is not listed ranks in the middle.
STRENGTH = (
    ("marked", "defined", "heading"),
    ("command", "subcommand", "name", "person"),
    ("acronym", "abbreviation"),
    ("code", "introduced code", "identifier"),
    ("recurring heading word", "list item", "rare word", "technical word"),
    ("concentrated word",),
    ("recurring phrase",),
    ("exact identifier",),
    ("sub-entry",),  # After every heading, so a heading is never cut before its own sub-entries.
)
RANK = {reason: rank for rank, group in enumerate(STRENGTH) for reason in group}
MIDDLE = 4


def cut_order(entries):
    """The headings a budget may cut, strongest first: weaker detail levels go before stronger ones, weaker
    evidence before stronger within a level, and a heading that cites few pages before one that cites many."""
    return sorted(entries, key=lambda entry: (entry.tier, RANK.get(entry.why, MIDDLE), -len(entry.refs),
                                              entry.heading.casefold()))


def largest_fit(pages_for, size, limit):
    """The largest k up to size for which pages_for(k) is at most limit, if pages_for(0) fits.

    A page count only grows with k, so this narrows in on the answer: it interpolates from the counts at both
    ends, and bisects on every second step so a run of equal counts cannot make it crawl.
    """
    low, high = 0, size
    low_pages, high_pages = pages_for(0), pages_for(size)
    if high_pages <= limit:
        return size
    step = 0
    while high - low > 1:
        step += 1
        if step % 2 and high_pages > low_pages:
            guess = low + round((high - low) * (limit - low_pages) / (high_pages - low_pages))
        else:
            guess = (low + high) // 2
        guess = min(max(guess, low + 1), high - 1)
        pages = pages_for(guess)
        if pages <= limit:
            low, low_pages = guess, pages
        else:
            high, high_pages = guess, pages
    return low


def fit_pages(index, limit, count):
    """Return a copy of index that takes at most limit pages, and the pages it takes.

    count(index) gives the pages an index prints on. Entries that are protected stay however small the limit;
    if they alone take more pages than that, they are all that is kept. What was cut goes in left_out.
    """
    sure = [entry for entry in index.entries if entry.protected]
    ranked = cut_order(entry for entry in index.entries if not entry.protected)
    position = {id(entry): number for number, entry in enumerate(index.entries)}

    def with_first(k):
        kept = sorted(sure + ranked[:k], key=lambda entry: position[id(entry)])
        return replace(index, entries=kept)

    sizes = {}

    def pages_for(k):
        if k not in sizes:
            sizes[k] = count(with_first(k))
        return sizes[k]

    if pages_for(0) > limit:
        keep = 0
    else:
        keep = largest_fit(pages_for, len(ranked), limit)
    fitted = with_first(keep)
    fitted.left_out = ranked[keep:]
    fitted.page_limit, fitted.pages_used = limit, pages_for(keep)
    return fitted
