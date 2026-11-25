"""Extract single-line local file and shell inspection commands."""

from dataclasses import replace
import re

from .native import line_evidence


TOOLS = {
    "basename", "cat", "dirname", "get-childitem", "get-content", "get-filehash",
    "get-item", "get-location", "head", "ls", "pwd", "sha256sum", "stat", "tail", "wc",
}
NO_ARGUMENTS = {"get-childitem", "get-location", "ls", "pwd"}
PROMPT = re.compile(r"^(?:PS [^>\n]*>|\$)\s*")
SHELL_SYNTAX = re.compile(r"[;&|<>`$(){}%\x00-\x1f]|\\$")
ARGUMENT_CUE = re.compile(r"""(?:^|\s)(?:-|["']|\.{1,2}[/\\]|[/\\]|[A-Za-z]:\\)|\.[\w-]+$""")


def join_ocr_argument(line, following):
    if line.source == "native" or following is None or following.source != line.source:
        return line
    left, top, right, bottom = line.box
    x0, y0, x1, y1 = following.box
    vertical_overlap = min(bottom, y1) - max(top, y0)
    if (0 <= x0 - right <= 2 * (bottom - top)
            and vertical_overlap >= 0.7 * min(bottom - top, y1 - y0)
            and ARGUMENT_CUE.search(following.text)):
        return replace(line, text=f"{line.text} {following.text}",
                       box=(left, min(top, y0), x1, max(bottom, y1)),
                       confidence=min(line.confidence, following.confidence), review=True)
    return line


def command_rows(path, alias, fingerprint, page, lines):
    commands = {}
    for index, line in enumerate(lines):
        original = line.text.strip()
        prompt = PROMPT.match(original)
        command = original[prompt.end():] if prompt else original
        parts = command.split(maxsplit=1)
        if not parts or SHELL_SYNTAX.search(command):
            continue
        tool = parts[0].casefold()
        if tool not in TOOLS:
            continue
        if len(parts) == 1 and index + 1 < len(lines):
            joined = join_ocr_argument(line, lines[index + 1])
            if joined is not line:
                command = joined.text.strip()[prompt.end() if prompt else 0:]
                if SHELL_SYNTAX.search(command):
                    continue
                parts = command.split(maxsplit=1)
                line = joined
        if len(parts) == 1 and tool not in NO_ARGUMENTS:
            continue
        if len(parts) == 2 and not (prompt or ARGUMENT_CUE.search(parts[1])):
            continue
        previous = commands.get(command)
        if previous is None or (line.review, line.source != "native") < (
            previous.review, previous.source != "native"
        ):
            commands[command] = line
    for command, line in commands.items():
        yield dict(line_evidence(path, alias, fingerprint, page, line), term=command,
                   role="command", methods="command extraction")
