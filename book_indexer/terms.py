"""Decide which words and phrases deserve an index heading, and on which pages.

The evidence is the kind a human indexer uses. A term the author put in a
heading, set in bold, defined, abbreviated, named, typed as a command or kept
coming back to is a subject. Everything else is the prose around it.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
import re

from . import lexicon, rarity
from .identifiers import event_table_rows, identifiers, wrapped_identifiers
from .layout import covered
from .reading import (ARTICLES, CAPF, E_ACRONYM, E_AI, E_BOLD, E_CODE, E_COMMAND, E_DEFINED, E_EXACT, E_HEAD, E_IDENT,
                      E_INTRO, E_ITALIC, E_ITEM, E_NAME, E_PARTIAL, E_TITLE, E_USER, HASH_LIKE, NUMF, PLAIN_COMMANDS,
                      ROMAN_NUMERAL, STARTF, STRONG, URL, expansions_in, is_noise, literal_key, occurrences,
                      phrase_key, prepare_keys, tokenize)
from .words import CONNECTORS, GENERIC_HEADINGS, GIVEN_NAMES, NOT_NAMES, PART_LABELS, STOP, VAGUE, WEAK

LEVELS = {
    # phrase/word: occurrences needed with no other evidence. cap: pages cited for a frequent term.
    # marked: uses needed by a term the author set in bold or italics.
    # ident: uses needed by a name built from several joined words, such as DisableRestrictedAdmin.
    # intro: uses needed by a name set in monospace beside a word that says what it is: "the function getattr".
    # dwell: uses per page that mentions it, for a phrase with nothing but repetition in its favour.
    # subs: sub-entries for a heading on many more pages than it may cite.
    # rare: a word whose frequency in English is at most this (Zipf scale, 7 is "the", 2.6 is "indentation") is a
    #   subject when it has rare_uses uses and one page uses it twice. Needs the `words` extra.
    # lift: a common word that the technical word list knows is a subject when the book uses it this much more than
    #   English does (Zipf points: 1 is ten times as often), with the same uses. Needs the list as well.
    "compact": dict(phrase=5, word=8, name=3, acronym=3, code=3, ident=2, intro=2, cap=6, marked=2, item=3, dwell=1.5,
                    subs=3, rare=3.0, rare_uses=3, lift=1.5),
    "standard": dict(phrase=3, word=5, name=2, acronym=2, code=2, ident=1, intro=1, cap=10, marked=2, item=2,
                     dwell=1.25, subs=6, rare=3.5, rare_uses=3, lift=1.0),
    "full": dict(phrase=2, word=3, name=1, acronym=1, code=1, ident=1, intro=1, cap=16, marked=1, item=1, dwell=1,
                 subs=10, rare=4.0, rare_uses=3, lift=.75),
}


TIERS = ("compact", "standard", "full")  # From the strongest evidence to the weakest.
INTRO_SHARE = .15  # Share of a word's uses that must be monospace for one introduction to make it a heading.


@dataclass
class PageEvidence:
    """What one term has on one page."""
    count: int = 0  # Occurrences.
    bits: int = 0  # Evidence bits.
    alone: int = 0  # Occurrences not inside a longer term.


@dataclass
class Gathered:
    """Whole-collection counts from the first pass, read by keep()."""
    vocabulary: set  # Lower-case words the book uses.
    tf: Counter = field(default_factory=Counter)
    evidence: dict = field(default_factory=lambda: defaultdict(int))
    counts: dict = field(default_factory=lambda: defaultdict(Counter))  # evidence bit -> key -> occurrences
    lower_mid: Counter = field(default_factory=Counter)
    page_tf: dict = field(default_factory=lambda: defaultdict(Counter))  # single words: key -> page -> count
    short_forms: dict = field(default_factory=lambda: defaultdict(Counter))
    definitions: dict = field(default_factory=lambda: defaultdict(set))  # key -> page ids where an abbreviation defines it
    page_counts: Counter = field(default_factory=Counter)  # key -> pages that use it
    introduced: set = field(default_factory=set)  # Terms set in bold or italics the first time the text uses them.
    inflected: Counter = field(default_factory=Counter)  # Phrases whose last word carried an ending, as verbs do.
    families: Counter = field(default_factory=Counter)
    words: int = 0  # Occurrences of single-word candidates: what a word's share of the book is measured against.


@dataclass
class Term:
    key: str
    tf: int = 0
    bits: int = 0
    pages: dict = field(default_factory=dict)  # page id -> PageEvidence
    surfaces: Counter = field(default_factory=Counter)
    kind: str = "term"
    expansion: str = ""
    reason: str = ""  # The evidence that earned the heading, in words.


class Harvest:
    """Collects term evidence over a whole collection and selects the index entries."""

    def __init__(self, detail="standard", vocabulary_terms=(), ignored=()):
        self.level = LEVELS[detail]
        self.detail = detail
        self.intern = {}
        self.pages = []  # (page id, [Text], lines)
        self.user_terms = list(vocabulary_terms)
        self.ignored_terms = list(ignored)
        self.suggestions = defaultdict(list)  # page id -> terms proposed by a model
        self.front = set()  # Page ids of front matter: cited, but no evidence for what the book is about.
        self.unnumbered = []  # Pages before the first printed number: searched only for the reader's own terms.
        self.page_count = 0

    def add_page(self, page_id, units, lines, front=False, unnumbered=False):
        if unnumbered:
            # A cover or a title page says little about the subjects and would only add its own words.
            self.unnumbered.append((page_id, [tokenize(unit, self.intern) for unit in units], lines))
            return
        self.pages.append((page_id, [tokenize(unit, self.intern) for unit in units], lines))
        self.page_count += 1
        if front:
            self.front.add(page_id)

    def suggest(self, page_id, terms):
        self.suggestions[page_id].extend(terms)

    # -- statistics ---------------------------------------------------------------------------

    def vocabulary(self):
        lower, capital = Counter(), Counter()
        for _, texts, _ in self.pages:
            for text in texts:
                if text.code or not text.plain_case:
                    continue
                for surface, word, flag in zip(text.surfaces, text.lowers, text.flags):
                    if flag & (NUMF | STARTF):
                        continue
                    if surface == word:
                        lower[word] += 1
                    elif flag & CAPF:
                        capital[word] += 1
        names = {word for word, count in capital.items() if count > lower[word]}
        return set(lower), names

    def _prepare(self):
        """Read the books once: the evidence for every candidate, and the terms the reader listed or ignored."""
        vocabulary, names = self.vocabulary()
        for _, texts, _ in (*self.pages, *self.unnumbered):
            prepare_keys(texts, vocabulary, names)
        gathered = self._gather_evidence(vocabulary)
        user, ignored, suggested = self._outside_terms(vocabulary)
        listed = {}
        for key, spelling in user.items():
            if key not in ignored:  # Code lines keep plurals, so a listed "secrets" must match as written too.
                listed[key] = key
                listed.setdefault(literal_key(spelling), key)
        return gathered, user, ignored, suggested, listed

    def _select_at_level(self, gathered, user, ignored, suggested, listed):
        chosen, reasons = self._choose(gathered, user, ignored)
        terms, artifacts = self._collect_pages(chosen, ignored, listed)
        self._add_marks(terms, gathered.definitions, suggested, user)
        return self._finalise(terms, artifacts, gathered.short_forms, reasons)

    def select(self):
        """Return the chosen terms, each with its evidence per page."""
        return self._select_at_level(*self._prepare())

    def select_tiers(self):
        """Select at every detail level from one reading of the books.

        Returns (term, tier) pairs, where tier is the index in TIERS of the lowest level that keeps the term.
        Each tier holds exactly what select() returns at that level, so a tier is also a ranking: what a book
        marks as a subject comes first, what only repetition suggests comes last.
        """
        prepared = self._prepare()
        seen = {}
        original = self.detail
        try:
            for tier, detail in enumerate(TIERS):
                self.detail, self.level = detail, LEVELS[detail]
                for term in self._select_at_level(*prepared):
                    seen.setdefault(term.key, (term, tier))
        finally:
            self.detail, self.level = original, LEVELS[original]
        return list(seen.values())

    def _gather_evidence(self, vocabulary):
        """First pass: count every candidate over the body pages and the evidence behind it."""
        found = Gathered(vocabulary)
        tf, evidence, counts, lower_mid = found.tf, found.evidence, found.counts, found.lower_mid
        last_page = {}
        body_seen = Counter()
        for page_id, texts, _ in self.pages:
            if page_id in self.front:
                continue
            for text in texts:
                for key, bits, i, j in occurrences(text):
                    tf[key] += 1
                    if last_page.get(key) != page_id:
                        last_page[key] = page_id
                        found.page_counts[key] += 1
                    if not text.heading and j is not None:
                        if bits & (E_BOLD | E_ITALIC) and not body_seen[key]:
                            found.introduced.add(key)
                        body_seen[key] += 1
                        if j != i and text.lowers[j] != text.singular[j]:
                            found.inflected[key] += 1
                    if bits:
                        evidence[key] |= bits
                        for bit in (E_NAME, E_ACRONYM, E_CODE, E_COMMAND, E_ITALIC, E_ITEM, E_HEAD, E_BOLD, E_TITLE,
                                    E_PARTIAL, E_INTRO):
                            if bits & bit:
                                counts[bit][key] += 1
                    if j == i:  # Never a command: those carry j=None.
                        found.page_tf[key][page_id] += 1
                        if not text.flags[i] & (CAPF | STARTF) and text.plain_case:
                            lower_mid[key] += 1
                if not text.code:
                    for short, long in expansions_in(text):
                        short_key, long_key = phrase_key(short), phrase_key(long, vocabulary)
                        if short_key and long_key and short_key != long_key:
                            found.short_forms[short_key][long] += 1
                            found.definitions[short_key].add(page_id)
                            found.definitions[long_key].add(page_id)
        found.families = Counter(key.split()[0] for key, typed in counts[E_COMMAND].items()
                                 if " " in key and typed >= 3)
        found.words = sum(count for key, count in tf.items() if " " not in key)
        return found

    def _outside_terms(self, vocabulary):
        """Keys of the author's word list, the ignore list and the model's suggestions."""
        user = {phrase_key(term, vocabulary): term for term in self.user_terms}
        user.pop("", None)
        ignored = {phrase_key(term, vocabulary) for term in self.ignored_terms}
        suggested = defaultdict(set)
        for page_id, terms in self.suggestions.items():
            for term in terms:
                key = phrase_key(term, vocabulary)
                if key:
                    suggested[key].add(page_id)
                    user.setdefault(key, term)
        return user, ignored, suggested

    def _choose(self, gathered, user, ignored):
        """Pick the candidate keys worth an entry. Returns (keys, key -> reason)."""
        total_pages = max(self.page_count - len(self.front), 1)
        reasons = {}
        chosen = set()
        for key, count in gathered.tf.items():
            if key in ignored:
                continue
            bits = gathered.evidence.get(key, 0)
            if key in gathered.definitions:
                bits |= E_DEFINED
            reason = self.keep(key, count, bits, gathered, gathered.page_tf.get(key), total_pages)
            if reason:
                chosen.add(key)
                reasons[key] = reason
        chosen |= {key for key in user if key not in ignored}
        chosen |= {key for key in gathered.definitions if key not in ignored and len(key.split()) <= 7}
        return chosen, reasons

    def _collect_pages(self, chosen, ignored, listed=None):
        """Second pass: page-level evidence for the chosen terms, and whether each stands alone."""
        terms = {key: Term(key) for key in sorted(chosen)}  # A set orders by hash seed, so sort for reproducible output.
        artifacts = defaultdict(lambda: [0, 0])  # key -> pages naming it in prose, pages only listing it
        for page_id, texts, lines in self.pages:
            for text in texts:
                found = []
                for key, bits, i, j in occurrences(text, listed or {}):
                    term = terms.get(key)
                    if term is None:
                        continue
                    record = term.pages.setdefault(page_id, PageEvidence())
                    record.count += 1
                    record.bits |= bits
                    term.tf += 1
                    term.bits |= bits
                    if j is None:  # A command: i carries its spelling.
                        term.surfaces[i] += 3
                        record.alone += 1
                        continue
                    weight = 1 if (text.flags[i] & STARTF or not text.plain_case) else 3
                    surface = text.text[text.starts[i]:text.ends[j]]
                    if text.shouted:
                        surface = surface.title()
                    term.surfaces[" ".join(surface.split())] += weight
                    found.append((i, j, record))
                # An occurrence inside a longer chosen term belongs to that longer term.
                for i, j, record in found:
                    if not any(a <= i and j <= b and (a, b) != (i, j) for a, b, _ in found):
                        record.alone += 1
            for (heading, kind), prose in self.page_identifiers(lines).items():
                key = heading.casefold()
                if key in ignored:
                    continue
                if kind == "artifact":
                    artifacts[key][0 if prose else 1] += 1
                term = terms.setdefault(key, Term(key, kind=kind))
                term.kind = kind if term.kind == "term" else term.kind
                record = term.pages.setdefault(page_id, PageEvidence())
                record.count += 1
                record.bits |= E_EXACT
                record.alone += 1
                term.tf += 1
                term.bits |= E_EXACT
                term.surfaces[heading] += 3
        own = set((listed or {}).values())
        for page_id, texts, _ in self.unnumbered:
            for text in texts:
                for key, bits, _, _ in occurrences(text, listed or {}):
                    if key in own and key in terms:
                        record = terms[key].pages.setdefault(page_id, PageEvidence())
                        record.count += 1
                        record.alone += 1
                        record.bits |= bits
        return terms, artifacts

    @staticmethod
    def _add_marks(terms, definitions, suggested, user):
        """Credit definitions, model suggestions and the author's word list to the terms they name."""
        for key, pages in definitions.items():
            if key in terms:
                for page_id in pages:
                    terms[key].pages.setdefault(page_id, PageEvidence(1, 0, 1)).bits |= E_DEFINED
                terms[key].bits |= E_DEFINED
        for key, pages in suggested.items():
            if key in terms:
                for page_id in pages:
                    terms[key].pages.setdefault(page_id, PageEvidence(1, 0, 1)).bits |= E_AI
                terms[key].bits |= E_AI
        for key, spelling in user.items():
            if key in terms:
                terms[key].bits |= E_USER if key not in suggested else 0
                terms[key].surfaces[spelling] += 1000 if key not in suggested else 0

    def _finalise(self, terms, artifacts, short_forms, reasons):
        """Drop terms that add no way in, trim front matter, and say why each remaining term was kept."""
        result = []
        for term in terms.values():
            if not term.pages:
                continue
            alone = sum(record.alone for record in term.pages.values())
            # A term seen only inside longer terms adds a line without adding a way in.
            if not term.bits & (STRONG | E_COMMAND) and alone < min(2, term.tf):
                if not (term.bits & E_ACRONYM and alone):
                    continue
            if term.kind == "artifact" and term.bits == E_EXACT and self.detail != "full":
                # A path the author discusses is a lookup target; one that only scrolls past in a listing is not.
                prose, listed = artifacts[term.key]
                if not (prose and prose + listed >= 2) if self.detail == "compact" else not (prose or listed >= 3):
                    continue
            if self.front and not term.bits & (E_USER | E_AI):
                # A title page that happens to print the word is not where a reader should turn.
                body = {page: record for page, record in term.pages.items() if page not in self.front}
                term.pages = body or term.pages
            if not term.bits & E_USER and is_noise(
                    max(term.surfaces.items(), key=lambda item: (item[1], item[0].islower(), item[0]))[0].strip(" .,;:")
                    if term.surfaces else term.key):
                continue
            reason = reasons.get(term.key, "")
            if reason in {"command", "subcommand", "code", "introduced code"}:
                term.kind = "code" if term.kind == "term" else term.kind
            elif reason == "person":
                term.kind = "person" if term.kind == "term" else term.kind
            if term.key in short_forms:
                term.expansion = short_forms[term.key].most_common(1)[0][0]
            term.reason = ("your word list" if term.bits & E_USER else "model suggestion" if term.bits & E_AI
                           else reason or ("exact identifier" if term.bits & E_EXACT else "abbreviation"))
            result.append(term)
        return result


    def page_identifiers(self, lines):
        """Map (heading, kind) to whether a line of prose, rather than a listing, names it."""
        found = {}
        for line in lines:
            prose = not (line.source == "native" and covered(line, "m") >= .8)
            for item in identifiers(URL.sub(" ", line.text)):
                found[item] = found.get(item, False) or prose
        for item in (*event_table_rows(lines), *wrapped_identifiers(lines)):
            found.setdefault(item, True)
        return found

    @staticmethod
    def verb_like(word, vocabulary):
        """True when the book also uses the word with a past-tense ending."""
        return (word + "ed" in vocabulary or word + "d" in vocabulary
                or (word.endswith("y") and word[:-1] + "ied" in vocabulary))

    def keep(self, key, count, bits, gathered, pages, total_pages):
        """Name the evidence that makes this candidate a subject of the book, or return ''."""
        level = self.level
        counts = gathered.counts
        words = key.split()
        commands = counts[E_COMMAND][key]
        if commands:
            if len(words) > 1:
                family = gathered.families[words[0]] >= 2 or commands >= 6
                return "subcommand" if commands >= 3 and family and words[0] not in PLAIN_COMMANDS else ""
            if commands >= (3 if key in STOP else level["code"]):
                return "command"
        if bits & E_IDENT and count >= level["ident"]:
            return "identifier"
        if key in STOP and not bits & E_CODE:
            return ""
        if key in GENERIC_HEADINGS:
            return ""
        if len(words) == 1:
            return (self._keep_word(key, count, bits, gathered, pages, total_pages)
                    or self._keep_rare_word(key, count, pages, gathered, total_pages))
        return self._keep_phrase(key, words, count, bits, gathered)

    def _keep_word(self, key, count, bits, gathered, pages, total_pages):
        """The single-word branch of keep()."""
        level, detail = self.level, self.detail
        counts, lower_mid = gathered.counts, gathered.lower_mid
        bold, italic, titles = counts[E_BOLD][key], counts[E_ITALIC][key], counts[E_TITLE][key]
        marked = bold + italic
        if key in PART_LABELS and not (bold >= 2 or (bold and bits & E_DEFINED)):
            return ""  # "module" and "table" are terms only where the author teaches them as such.
        if len(key) < 2 or key in NOT_NAMES or key in {"http", "https", "www"}:
            return ""
        if re.fullmatch(r"-\w", key) or HASH_LIKE.fullmatch(key):
            return ""  # A one-letter option or a commit hash means nothing out of context.
        code = counts[E_CODE][key]
        if code >= (3 if key in STOP else level["code"]) and (
                code >= .5 * count or (code >= 5 and code >= .15 * count)):
            return "code"
        introduced = counts[E_INTRO][key]
        if introduced >= (max(level["intro"], 2) if key in STOP else level["intro"]) and (
                introduced >= 2 or code >= INTRO_SHARE * count):
            # "The built-in function getattr takes...": the author names it once, to teach it. An everyday word
            # (list, string, write) set in monospace once in a hundred uses is not named, only quoted.
            return "introduced code"
        if key in STOP:
            return ""
        if key in WEAK:
            # An everyday word is a term only when the author keeps marking it as one.
            if bold >= 2 or marked >= 3:
                return "marked"
            return "heading" if titles >= 2 or (titles and bits & E_DEFINED) else ""
        acronyms = counts[E_ACRONYM][key]
        if acronyms >= level["acronym"] and acronyms >= .5 * count:
            if not ROMAN_NUMERAL.fullmatch(key.upper()) or bits & E_DEFINED:
                return "acronym"
        if bits & E_TITLE:
            return "heading"
        if count >= level["marked"]:
            if bold:
                return "marked"
            # Italics introduce a term at its first use; later in the text they only stress a word.
            if italic and len(key) >= 3 and (italic >= 2 or key in gathered.introduced):
                return "marked"
            if bits & E_DEFINED and (marked or bits & (E_HEAD | E_ITEM) or counts[E_NAME][key]):
                return "defined"
        names = counts[E_NAME][key]
        if names >= level["name"] and names >= 4 * lower_mid[key]:
            return "name"
        if count >= level["word"] and len(key) >= 4 and not key.endswith(("ing", "ed")):
            spread = len(pages) / total_pages if pages else 1
            peak = max(pages.values()) if pages else 0
            if spread > .25:
                return ""  # On every other page: the book's subject, not something to look up.
            if counts[E_HEAD][key] >= 2:
                return "recurring heading word"
            if detail == "full" and spread <= .12 and (peak >= 3 or len(key) >= 6):
                return "concentrated word"
            if detail == "standard" and count >= 6 and peak >= 4 and spread <= .08:
                return "concentrated word"
        return ""

    @staticmethod
    def person(words, joined, lowercase):
        """True for "Alan Turing" and "Arthur Conan Doyle": a first name and a surname. The surname is a word the
        book never writes in lower case, which keeps out "Grace Period", "Adam Optimizer" and "Rich Text Format"."""
        if joined or not 2 <= len(words) <= 3 or words[0] not in GIVEN_NAMES or lowercase:
            return False
        middle, last = words[1:-1], words[-1]
        if any(len(word) < 2 or word in STOP or word in WEAK or not word.isalpha() for word in middle):
            return False
        return (len(last) >= 3 and re.fullmatch(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", last) is not None
                and not {last} & (STOP | WEAK | NOT_NAMES | PART_LABELS | GENERIC_HEADINGS | GIVEN_NAMES))

    def _keep_rare_word(self, key, count, pages, gathered, total_pages):
        """A word that everyday English does not use, or uses far less than this book does, that the book keeps
        coming back to: 'indentation' is rare, 'character' and 'bracket' are technical words used often."""
        level = self.level
        if (count < level["rare_uses"] or len(key) < 4 or not key.isalpha() or not pages or max(pages.values()) < 2
                or len(pages) > .25 * total_pages):
            return ""  # Too few uses, no page that dwells on it, or on so many pages that it is the book's subject.
        frequency = rarity.zipf(key)
        if frequency is None:
            return ""
        if frequency <= level["rare"]:
            return "rare word"
        if key in lexicon.words() and math.log10(count / max(gathered.words, 1)) + 9 - frequency >= level["lift"]:
            return "technical word"
        return ""

    def _keep_phrase(self, key, words, count, bits, gathered):
        """The multi-word branch of keep()."""
        level, detail = self.level, self.detail
        counts = gathered.counts
        bold, italic, titles = counts[E_BOLD][key], counts[E_ITALIC][key], counts[E_TITLE][key]
        if (words[0] in PART_LABELS or words[0][:-1] in PART_LABELS or words[0][:4] == "line") \
                and all(len(word) == 1 or not word.isalpha() or ROMAN_NUMERAL.fullmatch(word.upper())
                        for word in words[1:]):
            return ""  # "chapter 5", "table 17 4", "lines 18 19", "appendix b"
        inner = words[1:-1]
        joined = [word for word in inner if word in CONNECTORS]
        simple = all(word == "of" or (word in ARTICLES and inner[index - 1] == "of")
                     for index, word in enumerate(inner) if word in CONNECTORS)
        content = [word for word in words if word not in CONNECTORS]
        weak_edge = words[0] in VAGUE or words[-1] in VAGUE
        if all(word in WEAK for word in content):
            # "return value", "special case": plain words that the author made into a term.
            if bold and count >= 2 and len(words) <= 3:
                return "marked"
            return "heading" if titles and count >= 3 and len(words) <= 3 else ""
        if bits & E_TITLE and (not weak_edge or len(words) <= 6):
            return "heading"
        emphasised = bold or (italic and simple)  # Italic sentences are stress, not terms.
        names = counts[E_NAME][key]
        whole = counts[E_PARTIAL][key] < .6 * names  # Not a slice of "Association of Computer Investigative ...".
        if names and self.person(words, joined, gathered.lower_mid[words[-1]]) and whole:
            return "person"  # A person is named once, as "written by Julian Seward", and is still worth a lookup.
        if names >= max(level["name"], 2) and names >= .5 * count and simple and len(words) <= 4 and whole:
            return "name"  # "Group Policy", "Task Manager": product names are built from plain words.
        if weak_edge:
            # "special value" and "word frequency" are terms when the author says so twice.
            return "marked" if emphasised and count >= max(level["marked"], 2) and len(words) <= 4 else ""
        if emphasised and len(words) <= 4 and (
                count >= level["marked"] or (len(words) <= 3 and not joined and detail != "compact")):
            return "marked"
        if bits & E_DEFINED and count >= level["marked"]:
            return "defined"
        if bits & E_ITEM and counts[E_ITEM][key] >= level["item"] and count >= 2 and simple:
            return "list item"
        if counts[E_NAME][key] >= max(level["name"], 1 if detail == "full" else 2):
            # "Perforce and Git" is two names; "World as the Shell Sees" is a slice of a title.
            if not {"and", "or", "vs"} & set(inner) and (simple or count >= 4) and whole:
                return "name"
        if counts[E_CODE][key] >= max(level["code"], 2) and not joined:
            return "code"
        if not simple or len(words[-1]) == 1 or len(set(content)) < len(content):
            return ""
        if gathered.inflected[key] >= count and self.verb_like(words[-1], gathered.vocabulary):
            return ""  # "loop traverses", "function modifies"
        needed = level["phrase"] * (2 if joined else 1) - (1 if bits & E_HEAD and level["phrase"] > 2 else 0)
        if count < needed:
            return ""
        # A subject is discussed somewhere: a page returns to it. A turn of phrase is used once per page.
        dwelt = count >= level["dwell"] * gathered.page_counts[key] or bits & E_HEAD
        return "recurring phrase" if dwelt else ""
