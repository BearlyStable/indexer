"""How rare a word is in ordinary English, from the optional wordfreq package (the `words` extra).

A word such as `indentation` or `checksum` that a book uses again and again is a subject, while `word` and `read`
are only prose. Nothing in a single book says which is which, so the answer comes from outside it. Without
wordfreq, nothing here knows a word's rarity and the rule that uses it never fires.
"""

from functools import cache


@cache
def _load():
    """(zipf function, version text) when wordfreq is installed, else None."""
    try:
        from importlib.metadata import version
        from wordfreq import zipf_frequency
    except ImportError:
        return None
    return lambda word: zipf_frequency(word, "en"), f"wordfreq {version('wordfreq')}"


def source():
    """The data behind the rarity rule, such as 'wordfreq 3.1.1', or '' when it is not installed."""
    loaded = _load()
    return loaded[1] if loaded else ""


def zipf(word):
    """Zipf frequency of a word in English: about 7 for 'the', 5 for 'word', 2.6 for 'indentation', 0 if unknown.
    None when wordfreq is not installed."""
    loaded = _load()
    return loaded[0](word) if loaded else None
