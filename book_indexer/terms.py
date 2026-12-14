"""Decide which words and phrases deserve an index heading, and on which pages.

The evidence is the kind a human indexer uses. A term the author put in a
heading, set in bold, defined, abbreviated, named, typed as a command or kept
coming back to is a subject. Everything else is the prose around it.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import re

from .identifiers import event_table_rows, identifiers, wrapped_identifiers
from .layout import B, I, M, PROMPT, covered
from .words import CMDLET_VERBS, CONNECTORS, GENERIC_HEADINGS, NOT_NAMES, PART_LABELS, STOP, VAGUE, WEAK

TOKEN = re.compile(
    r"[A-Z][A-Za-z0-9]{0,5}/[A-Z][A-Za-z0-9]{0,5}(?![\w/])"  # TCP/IP, I/O, S/MIME
    r"|(?:--?(?=[A-Za-z])|(?<![\w.])\.(?=[A-Za-z])|[$@](?=[A-Za-z_]))?"  # --flag, .NET, $VAR
    r"_*[^\W_]+(?:[_.'’-]+[^\W_]+)*_*(?:\+\+|#(?!\w))?"  # words, file.txt, pass-the-hash, C++, C#
)
URL = re.compile(r"\b(?:https?|ftp)://\S+|\bwww\.\S+|\b[\w.-]+\.(?:com|org|net|gov|edu|io)(?:/\S*)?", re.I)
SENTENCE_END = re.compile(r"[.!?:;•\n]")
AFTER_DEFINITION = re.compile(
    r"\s+(?:is|are)\s+(?:an?|the|one of|defined|called|known|used|when|where)\b"
    r"|\s+(?:refers? to|means|denotes|stands for|describes)\b", re.I)
AFTER_GLOSS = re.compile(r"\s*(?::|–|—|\s-\s)\s*\S")
BEFORE_DEFINITION = re.compile(
    r"(?:\bcalled|\bknown as|\btermed|\bnamed|\breferred to as|\bterm)\s+(?:an?\s+|the\s+)?[\"“'‘]?$", re.I)
SHORT_FORM = re.compile(r"\(([A-Za-z][\w&/-]{1,10}?)s?\)")
SHORT_FIRST = re.compile(r"(?<![\w-])([A-Z][A-Za-z0-9&/-]{1,9})\s+\(([^()]{4,90})\)")
COMMAND = re.compile(r"(?:\./)?([A-Za-z_][\w.+:-]{0,49})")
ROMAN_NUMERAL = re.compile(r"[IVX]+")
NUMBERING = re.compile(r"[A-Z](?:\.\d+)+|\d+(?:[.-]\d+)*[a-z]?")  # A.1, 4.2.3, 3a
CLI_SHAPE = re.compile(r"(?:^|\s)(?:--?[A-Za-z]|[~.]{0,2}/|[\w-]+\.\w+|[|>]|\d)")
HASH_LIKE = re.compile(r"(?=[a-f]*\d)(?=\d*[a-f])[0-9a-f]{6,40}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
MIXED_TOKEN = re.compile(r"(?=[A-Za-z0-9+/=]*\d)(?=[A-Za-z0-9+/=]*[a-z])(?=[A-Za-z0-9+/=]*[A-Z])[A-Za-z0-9+/=]{16,}")
SHOUTED_TOKEN = re.compile(r"(?=[A-Z0-9=]*\d)[A-Z0-9=]{12,}")  # Base32 keys: O53XOLLEMF2GCCQ
ARTICLES = frozenset(("a", "an", "the"))
SHELL_KEYWORDS = frozenset("for while until if then else elif fi do done case esac select function in".split())
# Commands whose first argument is a file or a string, never a subcommand.
PLAIN_COMMANDS = frozenset(
    "cd echo ls cat rm cp mv find type ssh scp ln mkdir rmdir touch grep egrep man less more chmod chown which kill "
    "tar source vi vim nano emacs python python3 perl ruby bash sh zsh sudo printf test file head tail sort wc cut "
    "sed awk ping curl wget nc ncat nmap dir copy del move ren set cls start strings xxd hexdump diff make gcc".split())
ADVERB_EXCEPTIONS = frozenset("anomaly assembly family supply reply apply multiply ally only early".split())

# Token flags.
STOPF, NUMF, CAPF, UPF, MIXF, BOLDF, ITALF, MONOF, STARTF, WEAKF, CONNF = (1 << bit for bit in range(11))
# Evidence. Each bit records one reason to believe an occurrence names a subject.
(E_HEAD, E_TITLE, E_PAGE, E_BOLD, E_ITALIC, E_DEFINED, E_ITEM, E_NAME, E_ACRONYM, E_CODE, E_COMMAND,
 E_EXACT, E_USER, E_AI, E_PARTIAL, E_IDENT) = (1 << bit for bit in range(16))  # E_PARTIAL: a slice of a longer name.
STRONG = E_TITLE | E_BOLD | E_ITALIC | E_DEFINED | E_EXACT | E_USER | E_AI | E_IDENT

LEVELS = {
    # phrase/word: occurrences needed with no other evidence. cap: pages cited for a frequent term.
    # marked: uses needed by a term the author set in bold or italics.
    # ident: uses needed by a name built from several joined words, such as DisableRestrictedAdmin.
    # dwell: uses per page that mentions it, for a phrase with nothing but repetition in its favour.
    "compact": dict(phrase=5, word=8, name=3, acronym=3, code=3, ident=2, cap=6, marked=2, item=3, dwell=1.5),
    "standard": dict(phrase=3, word=5, name=2, acronym=2, code=2, ident=1, cap=10, marked=2, item=2, dwell=1.25),
    "full": dict(phrase=2, word=3, name=1, acronym=1, code=1, ident=1, cap=16, marked=1, item=1, dwell=1),
}


TIERS = ("compact", "standard", "full")  # From the strongest evidence to the weakest.


@dataclass
class Text:
    """One unit of a page, tokenised."""
    surfaces: list
    lowers: list
    flags: list
    breaks: list  # True where punctuation separates a token from the one before.
    starts: list
    ends: list
    text: str
    heading: int = 0
    code: bool = False
    item: bool = False
    plain_case: bool = True  # False for Title Case and ALL CAPS lines, where capitals say nothing.
    shouted: bool = False
    core: tuple = (0, -1)  # First and last token of the unit once labels such as "Chapter 5" are trimmed.
    keys: list = field(default_factory=list)
    singular: list = field(default_factory=list)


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


WORD_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]+|[a-z0-9]+")
VOWEL = re.compile(r"[AEIOUYaeiouy]")


def is_identifier(surface):
    """True for a name made of three or more joined words, like DisableRestrictedAdmin or getUserName.

    Nobody writes such a name by accident, so even one use is something a reader may look up. Every part must
    look like a word (three letters with a vowel, or a short acronym such as TLS), which keeps out the random
    strings of keys and tokens, whose parts are one or two letters long.
    """
    if not (8 <= len(surface) <= 40 and surface.isascii() and surface.isalnum() and surface[0].isalpha()
            and re.search(r"[a-z][A-Z]|[A-Z]{2,}[a-z]", surface)):
        return False
    parts = WORD_PARTS.findall(surface)
    words = [part for part in parts if len(part) >= 3 and (VOWEL.search(part) or part.isupper() and len(part) <= 4)]
    return (len(words) >= 3 and sum(map(len, words)) >= .7 * len(surface)
            and sum(character.isdigit() for character in surface) <= 3)


CMDLET_TOKEN = re.compile(r"([A-Z][a-z]+(?:From|To)?)-([A-Z][A-Za-z0-9]{2,})")


def is_cmdlet(surface):
    """A PowerShell cmdlet: an approved verb, a hyphen and a noun, such as Set-DomainObject."""
    match = CMDLET_TOKEN.fullmatch(surface)
    return bool(match) and match[1] in CMDLET_VERBS and len(match[2]) >= 3


def is_code_name(surface):
    """A name of two joined words in a line of code, such as CreateInstance or LockoutThreshold."""
    if not (8 <= len(surface) <= 30 and surface.isascii() and surface.isalnum() and surface[0].isalpha()
            and re.search(r"[a-z][A-Z]", surface) and sum(character.isdigit() for character in surface) <= 2):
        return False
    words = [part for part in WORD_PARTS.findall(surface) if len(part) >= 3 and VOWEL.search(part)]
    return len(words) >= 2 and sum(map(len, words)) >= .8 * len(surface)


def tokenize(unit, intern):
    """Split a layout unit into tokens with their typography and sentence position."""
    text = URL.sub(lambda match: " . " + " " * (len(match[0]) - 3) if len(match[0]) >= 3 else match[0], unit.text)
    styles = unit.styles
    surfaces, lowers, flags, breaks, starts, ends = [], [], [], [], [], []
    previous_end = 0
    emphasised = sum(1 for value in styles if value & (B | I)) > .6 * max(len(text.strip()), 1)
    for match in TOKEN.finditer(text):
        surface = match[0]
        start, end = match.span()
        for suffix in ("'s", "’s", "'", "’"):
            if surface.endswith(suffix) and len(surface) > len(suffix):
                surface = surface[:-len(suffix)]
                end -= len(suffix)
                break
        if re.fullmatch(r"[A-Z][A-Z0-9]+s", surface):
            surface = surface[:-1]  # APIs, VLANs
            end -= 1
        lower = surface.casefold().replace("’", "'")
        gap = text[previous_end:start]
        broken = bool(gap.strip())
        flag = 0
        style = styles[start] & styles[end - 1] if end <= len(styles) and end > start else 0
        if not any(character.isalpha() for character in surface) or NUMBERING.fullmatch(surface):
            flag |= NUMF
        elif style & M:
            pass  # In code, "for", "time" and "open" are names, not prose.
        elif lower in STOP:
            flag |= STOPF
            if lower in CONNECTORS:
                flag |= CONNF
        elif lower in WEAK or (lower.endswith("ly") and len(lower) > 4 and lower not in ADVERB_EXCEPTIONS):
            flag |= WEAKF
        letters = [character for character in surface if character.isalpha()]
        if surface[:1].isupper():
            flag |= CAPF
        if len(letters) >= 2 and all(character.isupper() for character in letters) and len(surface) <= 12:
            flag |= UPF
        elif re.search(r"[a-z][A-Z]|[A-Z]{2,}[a-z]", surface):
            flag |= MIXF
        if not surfaces or SENTENCE_END.search(gap):
            flag |= STARTF
        if style & M:
            flag |= MONOF
        elif not emphasised:
            flag |= (BOLDF if style & B else 0) | (ITALF if style & I else 0)
        surfaces.append(intern.setdefault(surface, surface))
        lowers.append(intern.setdefault(lower, lower))
        flags.append(flag)
        breaks.append(broken)
        starts.append(start)
        ends.append(end)
        previous_end = end
    words = [index for index, flag in enumerate(flags) if not flag & (STOPF | NUMF) and len(surfaces[index]) > 1]
    capitals = sum(bool(flags[index] & CAPF) for index in words)
    shouted = len(words) >= 2 and sum(bool(flags[index] & UPF) for index in words) >= .7 * len(words)
    plain = not shouted and not (len(words) >= 2 and capitals >= .7 * len(words) and (unit.heading or unit.item))
    if shouted:
        flags = [flag & ~UPF for flag in flags]
    result = Text(surfaces, lowers, flags, breaks, starts, ends, text, unit.heading, unit.code, unit.item, plain, shouted)
    result.core = core_span(result)
    return result


def core_span(text):
    """Token range of a heading or list item without its numbering and part label."""
    first, last = 0, len(text.surfaces) - 1
    while first <= last:
        flag, lower = text.flags[first], text.lowers[first]
        if flag & NUMF or lower in PART_LABELS or (flag & STOPF and lower in {"a", "an", "the"}) \
                or (len(lower) == 1 and first + 1 <= last and text.breaks[first + 1]):
            first += 1
        else:
            break
    while last >= first and text.flags[last] & (NUMF | STOPF):
        last -= 1
    return first, last


def singular(lower, vocabulary):
    """Fold a regular plural onto its singular when the book uses both."""
    if len(lower) < 4 or not lower.endswith("s") or lower.endswith(("ss", "us", "is")) or not lower.isalpha():
        return lower
    if lower.endswith("ies"):
        base = lower[:-3] + "y"
    elif lower.endswith(("ches", "shes", "xes", "zes", "sses")):
        base = lower[:-2]
    else:
        base = lower[:-1]
    return base if base in vocabulary else lower


def fold(lower):
    """Spell 'command-line' like 'command line'. 'built-in' and '--force' stay whole."""
    if "-" not in lower or lower.startswith("-"):
        return lower
    parts = lower.split("-")
    return lower if any(part in STOP for part in parts) else " ".join(parts)


def prepare_keys(texts, vocabulary, names):
    """Give every token the spelling used to merge variants of one term."""
    cache = {}
    for text in texts:
        keys, singulars = [], []
        for lower, flag in zip(text.lowers, text.flags):
            key = fold(lower)
            keys.append(key)
            if flag & (UPF | MIXF | NUMF | MONOF) or lower in names:
                singulars.append(key)
            else:
                if lower not in cache:
                    cache[lower] = fold(singular(lower, vocabulary))
                singulars.append(cache[lower])
        text.keys, text.singular = keys, singulars


GLUE = re.compile(r"\s+|\s*[:/\\+]{1,3}\s*|->|\]::\[?")  # Between two tokens of one term: a space, or sekurlsa::pth


def listed_occurrences(text, wanted):
    """Terms the reader asked for by name: anywhere in a line of code, and across symbols such as sekurlsa::pth.

    The candidates above never reach these, because code lines yield only their command and a phrase may not
    cross punctuation. Prose phrases without symbols are found by the normal path, so they are left out here.
    """
    count = len(text.keys)
    for i in range(count):
        for j in range(i, min(i + 6, count)):
            if j > i and not GLUE.fullmatch(text.text[text.ends[j - 1]:text.starts[j]]):
                break
            key = wanted.get(text.singular[i] if j == i else " ".join(text.keys[i:j]) + " " + text.singular[j])
            if key is None:
                continue
            glued = any(text.breaks[k] for k in range(i + 1, j + 1))
            if not (text.code or glued):
                continue
            if text.code and j == i and is_identifier(text.surfaces[i]):
                continue  # Already a candidate of its own.
            yield key, E_CODE if text.code else 0, i, j


def occurrences(text, wanted=frozenset()):
    """Yield (key, evidence, first token, last token) for every candidate term in a unit.

    wanted maps the spellings of the terms the reader listed to their keys: they are also looked for where
    candidates are not.
    """
    if text.code:
        yield from command_occurrences(text)
        for i, surface in enumerate(text.surfaces):
            if is_identifier(surface) or is_cmdlet(surface) or is_code_name(surface):
                # An argument, a registry value, an API or a cmdlet name inside a command line.
                yield text.singular[i], E_CODE | E_IDENT, i, i
        if wanted:
            yield from listed_occurrences(text, wanted)
        return
    flags, breaks, keys, singulars, lowers = text.flags, text.breaks, text.keys, text.singular, text.lowers
    count = len(flags)
    first_core, last_core = text.core
    raw = text.text
    for i in range(count):
        flag = flags[i]
        if flag & (STOPF | NUMF) or len(keys[i]) < 2:
            continue
        run_start = i == 0 or breaks[i]
        if not run_start:
            # Preceded only by an article since the last break?
            back = i - 1
            while back >= 0 and lowers[back] in ARTICLES and not breaks[back + 1]:
                if back == 0 or breaks[back]:
                    run_start = True
                    break
                back -= 1
        content = connectors = 0
        simple = True  # No joining word inside except "of".
        all_bold = all_italic = all_mono = named = True
        for j in range(i, min(i + 8, count)):
            if j > i and breaks[j]:
                break
            other = flags[j]
            if other & STOPF:
                if not other & CONNF:
                    break
                connectors += 1
                if connectors > 2:
                    break
                if lowers[j] != "of" and not (lowers[j] in ARTICLES and lowers[j - 1] == "of"):
                    simple = False
                continue
            if other & NUMF:
                # "Windows 10" and "Layer 2" are terms; "in 2019" is not.
                if connectors or not flags[j - 1] & (CAPF | UPF):
                    break
            connectors = 0
            content += 1
            if content > 4:
                break
            all_bold = all_bold and bool(other & BOLDF)
            all_italic = all_italic and bool(other & ITALF)
            all_mono = all_mono and bool(other & MONOF)
            named = named and bool(other & (CAPF | UPF | MIXF | NUMF))

            bits = 0
            last = j == count - 1 or breaks[j + 1]
            if text.heading:
                bits |= E_HEAD
                if i == first_core and j == last_core:
                    bits |= E_TITLE | (E_PAGE if text.heading == 3 else 0)
            else:
                joined_before = i > 0 and not breaks[i]
                joined_after = not last
                if all_bold and not (joined_before and flags[i - 1] & BOLDF) \
                        and not (joined_after and flags[j + 1] & BOLDF):
                    bits |= E_BOLD
                if all_italic and not (joined_before and flags[i - 1] & ITALF) \
                        and not (joined_after and flags[j + 1] & ITALF):
                    bits |= E_ITALIC
                if text.item and i == first_core and j == last_core:
                    bits |= E_ITEM
                if simple and content <= 4:
                    if run_start and AFTER_DEFINITION.match(raw, text.ends[j]):
                        bits |= E_DEFINED
                    elif i == first_core and i == 0 and len(raw) - text.ends[j] > 15 \
                            and AFTER_GLOSS.match(raw, text.ends[j]):
                        bits |= E_DEFINED
                    elif (last or flags[j + 1] & STOPF) and BEFORE_DEFINITION.search(
                            raw, max(0, text.starts[i] - 30), text.starts[i]):
                        bits |= E_DEFINED
            if all_mono:
                bits |= E_CODE
            if text.plain_case:
                if j == i:
                    if flag & (UPF | MIXF):
                        bits |= E_ACRONYM
                    elif flag & CAPF and not flag & STARTF:
                        bits |= E_NAME
                elif named and any(flags[k] & (CAPF | UPF | MIXF) and not flags[k] & STARTF for k in range(i, j + 1)):
                    bits |= E_NAME
                    before = i > 0 and not breaks[i] and flags[i - 1] & CAPF and not flags[i - 1] & (STOPF | STARTF)
                    after, k = False, j + 1
                    while k < count and not breaks[k] and flags[k] & CONNF:
                        k += 1  # "Association of Computer" + "Investigative Specialists"
                    if k < count and not breaks[k] and flags[k] & CAPF and not flags[k] & STOPF:
                        after = True
                    if before or after:
                        bits |= E_PARTIAL
            if j == i and (is_identifier(text.surfaces[i]) or is_cmdlet(text.surfaces[i])):
                bits |= E_IDENT
            key = singulars[i] if j == i else " ".join(keys[i:j]) + " " + singulars[j]
            yield key, bits, i, j
    if wanted:
        yield from listed_occurrences(text, wanted)


def command_occurrences(text):
    """The command typed after a shell prompt, and its subcommand when it has one."""
    prompt = PROMPT.match(text.text)
    if not prompt or prompt[0].strip() == ">>>":
        return
    rest = text.text[prompt.end():]
    words = rest.split()
    while words and words[0] in {"sudo", "doas", "time", "nohup"}:
        words = words[1:]
    if not words:
        return
    command = COMMAND.fullmatch(words[0])
    if not command or len(command[1]) < 2 or words[0].endswith(":") or words[0] in SHELL_KEYWORDS:
        return
    name = command[1]
    if prompt[0].strip() in {"#", ">", "%"}:
        # A bare "#" also starts a comment. Believe it only when what follows looks typed at a shell.
        arguments = rest[rest.index(words[0]) + len(words[0]):]
        if name.casefold() in STOP or name.casefold() in WEAK:
            return
        if arguments.strip() and not CLI_SHAPE.search(arguments):
            return
    yield name.casefold(), E_COMMAND | E_CODE, name, None
    if len(words) > 1 and re.fullmatch(r"[a-z][a-z-]{2,20}", words[1]) and "." not in name:
        yield f"{name.casefold()} {words[1]}", E_COMMAND | E_CODE, f"{name} {words[1]}", None


def is_noise(heading):
    """True for text nobody looks up: an address, or a key or token made of random characters.

    Camel-case names (CommonsCollections5) change case rarely; a random string changes case every few letters.
    """
    if EMAIL.search(heading):
        return True
    if MIXED_TOKEN.fullmatch(heading):
        changes = sum(a.isupper() != b.isupper() or a.isdigit() != b.isdigit() for a, b in zip(heading, heading[1:]))
        return changes >= .35 * len(heading)
    return bool(SHOUTED_TOKEN.fullmatch(heading))


def long_form(short, words):
    """The words before '(SF)' that SF abbreviates, after Schwartz and Hearst."""
    letters = [character for character in short.casefold() if character.isalnum()]
    if len(letters) < 2:
        return None
    words = words[-min(len(letters) + 5, len(letters) * 2):]
    text = " ".join(words)
    position = len(text) - 1
    for index in range(len(letters) - 1, -1, -1):
        letter = letters[index]
        while position >= 0 and (text[position].casefold() != letter
                                 or (index == 0 and position > 0 and text[position - 1].isalnum())):
            position -= 1
        if position < 0:
            return None
        position -= 1
    start = text.rfind(" ", 0, position + 2) + 1
    found = text[start:]
    parts = found.split()
    initials = sum(part[0].casefold() in letters for part in parts)
    if (len(found) <= len(short) + 2 or not 1 <= len(parts) <= len(letters) + 2 or parts[0].casefold() in STOP
            or parts[-1].casefold() in STOP or initials < min(len(parts), 2)
            or (len(parts) == 1 and not re.search(r"[a-z][A-Z]|-", found))):
        return None
    return found


def expansions_in(text):
    """Yield (short form, long form) for every abbreviation a unit introduces."""
    raw = text.text
    for match in SHORT_FORM.finditer(raw):
        short = match[1]
        if not any(character.isupper() for character in short) or short.casefold() in STOP:
            continue
        before = raw[max(0, match.start() - 110):match.start()]
        # Stay inside the sentence that introduces the abbreviation.
        before = re.split(r"[.;:!?()\n]\s", before)[-1]
        found = long_form(short, [token[0] for token in TOKEN.finditer(before)])
        if found:
            yield short, found
    for match in SHORT_FIRST.finditer(raw):
        short, inside = match[1], match[2]
        if not any(character.isupper() for character in short[1:]) and not short.isupper():
            continue
        words = [token[0] for token in TOKEN.finditer(inside)]
        found = long_form(short, words)
        if found and len(found.split()) >= len(words) - 1:
            yield short, found


def phrase_words(phrase):
    words = []
    for match in TOKEN.finditer(phrase):
        surface = match[0]
        for suffix in ("'s", "’s"):
            if surface.endswith(suffix):
                surface = surface[:-2]
        words.append(surface.casefold().replace("’", "'"))
    return words


def phrase_key(phrase, vocabulary=frozenset()):
    """The merge key for a phrase supplied from outside the book: a word list or a model."""
    words = phrase_words(phrase)
    if words and words[-1].isalpha():
        words[-1] = singular(words[-1], vocabulary)
    return " ".join(fold(word) for word in words)


def literal_key(phrase):
    """The key of a phrase as written, with its last word not reduced to the singular."""
    return " ".join(fold(word) for word in phrase_words(phrase))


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
                                    E_PARTIAL):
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
            if reason in {"command", "subcommand", "code"}:
                term.kind = "code" if term.kind == "term" else term.kind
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
            return self._keep_word(key, count, bits, gathered, pages, total_pages)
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