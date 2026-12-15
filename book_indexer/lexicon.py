"""A list of technical words, for telling the computing sense of an ordinary word from its everyday one.

`character`, `bracket`, `call` and `word` are common English, yet in a programming book they are subjects. Counting
cannot say so, but a dictionary of computing can: a common word that such a dictionary lists, and that the book
uses far more than everyday English does, is a subject. The words come from Wiktionary's computing categories
(Wiktionary text is available under CC BY-SA 4.0). They are fetched on request into the user's cache folder and
are never part of this package: run `book-index --fetch-technical-words` once.
"""

from datetime import date
from functools import cache
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .cache import default_cache_path

API = "https://en.wiktionary.org/w/api.php"
ROOTS = ("Category:en:Computing", "Category:en:Computer science", "Category:en:Programming",
         "Category:en:Computer security", "Category:en:Networking")
CATEGORY_LIMIT = 30  # Roots and their subcategories, so one run stays a few hundred polite requests.
PAUSE = 1.5  # Seconds between requests: the site asks bulk readers to be gentle.
WORD = re.compile(r"[a-z][a-z-]{2,}")


def default_path():
    """Where the list lives: BOOK_INDEXER_TECHNICAL_WORDS, or next to the extraction cache."""
    given = os.environ.get("BOOK_INDEXER_TECHNICAL_WORDS")
    return Path(given) if given else default_cache_path().parent / "technical-words.txt"


@cache
def _load():
    """(set of words, description) when the list has been fetched, else None."""
    path = default_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    words = frozenset(line.strip() for line in lines if line.strip() and not line.startswith("#"))
    fetched = next((line.split("Fetched", 1)[1].split()[0] for line in lines if line.startswith("# Fetched")), "")
    return words, f"{path.name}: {len(words):,} words from Wiktionary" + (f", fetched {fetched}" if fetched else "")


def words():
    """The technical words, lower case, or an empty set when none were fetched."""
    loaded = _load()
    return loaded[0] if loaded else frozenset()


def source():
    """What the list is, such as 'technical-words.txt: 9,356 words from Wiktionary, fetched 2026-12-15', or ''."""
    loaded = _load()
    return loaded[1] if loaded else ""


def _get(params):
    """One call to the Wiktionary API. Tests replace this with canned answers."""
    request = urllib.request.Request(f"{API}?{urllib.parse.urlencode(params)}",
                                     headers={"User-Agent": "book-index technical word list (one-time fetch)"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 5:
                raise
            time.sleep(int(error.headers.get("Retry-After") or 0) or 10 * 2 ** attempt)  # Asked to slow down.


def _members(title, kind):
    found, token = [], None
    while True:
        params = dict(action="query", list="categorymembers", cmtitle=title, cmlimit="500", cmtype=kind, format="json")
        if token:
            params["cmcontinue"] = token
        answer = _get(params)
        found += [member["title"] for member in answer["query"]["categorymembers"]]
        token = answer.get("continue", {}).get("cmcontinue")
        time.sleep(PAUSE)
        if not token:
            return found


def fetch(destination=None, say=lambda message: None):
    """Download the words of Wiktionary's computing categories and write the list. Returns (path, word count)."""
    destination = Path(destination or default_path())
    queue, seen, titles = [(root, 0) for root in ROOTS], set(), set()
    while queue and len(seen) < CATEGORY_LIMIT:
        category, depth = queue.pop(0)
        if category in seen:
            continue
        seen.add(category)
        say(f"{len(seen)}/{CATEGORY_LIMIT} {category}")
        titles.update(_members(category, "page"))
        if depth < 1:
            queue.extend((sub, depth + 1) for sub in _members(category, "subcat"))
    found = sorted({title.casefold() for title in titles if WORD.fullmatch(title.casefold())})
    destination.parent.mkdir(parents=True, exist_ok=True)
    header = ["# Technical words for book-index: single words from Wiktionary's computing categories.",
              "# Wiktionary text is available under CC BY-SA 4.0: https://creativecommons.org/licenses/by-sa/4.0/",
              f"# Fetched {date.today().isoformat()} from {API}"]
    destination.write_text("\n".join([*header, *found]) + "\n", encoding="utf-8")
    _load.cache_clear()
    return destination, len(found)
