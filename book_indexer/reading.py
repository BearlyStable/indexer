"""Read the text of a page: its tokens, the terms that occur in it and the evidence each use carries.

A use carries evidence when the author set it apart: in a heading, in bold, in a definition, as an
abbreviation, a name, a command or an exact identifier. terms.py weighs that evidence to choose headings.
"""

from dataclasses import dataclass, field
import re

from .layout import B, I, M, PROMPT
from .words import CMDLET_VERBS, CONNECTORS, PART_LABELS, STOP, WEAK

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
# What an author calls a name when introducing it: "the function getattr", "the bisect module", "the else keyword".
INTRODUCERS = frozenset("function method module keyword statement operator".split())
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
 E_EXACT, E_USER, E_AI, E_PARTIAL, E_IDENT, E_INTRO) = (1 << bit for bit in range(17))  # E_PARTIAL: a slice of a longer name.
# E_INTRO: a name set in monospace next to a word that says what it is ("the built-in function getattr").
STRONG = E_TITLE | E_BOLD | E_ITALIC | E_DEFINED | E_EXACT | E_USER | E_AI | E_IDENT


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


def introduced(text, i):
    """True when the name at token i is introduced by a word that says what it is, on either side of it.

    Covers "the built-in function getattr", "a module called shelve" and "the bisect module". The word that
    says what it is must be prose; two names in monospace side by side are code, not an introduction.
    """
    lowers, flags, breaks = text.lowers, text.flags, text.breaks
    if i > 0 and not breaks[i]:
        before = i - 1
        if lowers[before] in INTRODUCERS and not flags[before] & MONOF:
            return True
        if lowers[before] in ("called", "named") and before > 0 and not breaks[before] \
                and lowers[before - 1] in INTRODUCERS and not flags[before - 1] & MONOF:
            return True
    after = i + 1
    return after < len(lowers) and not breaks[after] and lowers[after] in INTRODUCERS \
        and not flags[after] & MONOF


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
                if j == i and introduced(text, i):
                    bits |= E_INTRO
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
