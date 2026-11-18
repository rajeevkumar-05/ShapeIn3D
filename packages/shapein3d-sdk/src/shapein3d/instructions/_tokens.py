"""Tokenizer and statement splitter of the instruction parser. Internal.

One left-to-right pass over the text, linear in its length, with no regular expressions that could
backtrack. Words are ASCII letters, digits, ``_`` and inner ``-``, lowercased. Numbers are ASCII
decimal (``12``, ``12.5``, ``.5``): no sign (``-`` is its own symbol), no exponent and no thousands separators.
Any other character is a symbol; the parser rejects symbols it does not use.

Statements end at ``.``, ``;``, ``!``, ``?`` and line breaks (a ``.`` inside a number is part of the
number), at ``then``, and before an action verb that follows ``and``, ``then`` or a comma, so that
"create a cube ... and move it up 5 mm" is two statements.
"""

from dataclasses import dataclass

WORD = "word"
NUMBER = "number"
SYMBOL = "symbol"

SEPARATORS = frozenset(".;!?\n")
SYMBOLS = frozenset(",()=:+-x°\"'%/*")
DIGITS = frozenset("0123456789")
"""ASCII digits only: ``str.isdigit`` also accepts superscripts and other scripts' digits, which
``float`` either rejects (``"5²"`` would raise) or silently reads as a number (``"٣"`` as 3)."""

ACTION_VERBS = frozenset(
    {
        "create", "make", "add", "build", "generate", "draw", "model", "place", "insert",
        "move", "translate", "shift",
        "rotate", "turn",
        "scale", "resize",
        "subtract", "cut", "remove",
        "union", "combine", "join", "unite", "fuse",
        "intersect",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int
    end: int
    value: float | None = None


@dataclass(frozen=True)
class Statement:
    index: int
    tokens: tuple[Token, ...]
    start: int
    end: int


def tokenize(text: str) -> list[list[Token]]:
    """Split ``text`` into groups of tokens, one group per separator-delimited sentence."""
    groups: list[list[Token]] = [[]]
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\f\v":
            i += 1
            continue
        starts_number = c in DIGITS or (c == "." and i + 1 < n and text[i + 1] in DIGITS)
        if starts_number:
            j = i
            while j < n and text[j] in DIGITS:
                j += 1
            if j < n and text[j] == "." and j + 1 < n and text[j + 1] in DIGITS:
                j += 1
                while j < n and text[j] in DIGITS:
                    j += 1
            raw = text[i:j]
            groups[-1].append(Token(NUMBER, raw, i, j, float("0" + raw if raw.startswith(".") else raw)))
            i = j
            continue
        if c in SEPARATORS:
            groups.append([])
            i += 1
            continue
        if c.isascii() and c.isalpha():
            # "100x50" and "100x.5": the x is a dimension separator. "about x." ends a sentence: the x is a word.
            if c in "xX" and i + 1 < n and (text[i + 1] in DIGITS or (text[i + 1] == "." and i + 2 < n and text[i + 2] in DIGITS)):
                groups[-1].append(Token(SYMBOL, "x", i, i + 1))  # "100x50": the x is a dimension separator
                i += 1
                continue
            j = i + 1
            while j < n and ((text[j].isascii() and text[j].isalnum()) or text[j] == "_" or (
                text[j] == "-" and j + 1 < n and text[j + 1].isascii() and text[j + 1].isalnum()
            )):
                j += 1
            groups[-1].append(Token(WORD, text[i:j].lower(), i, j))
            i = j
            continue
        groups[-1].append(Token(SYMBOL, "x" if c == "\u00d7" else c, i, i + 1))
        i += 1
    return [group for group in groups if group]


def split_statements(groups: list[list[Token]]) -> list[Statement]:
    """Split each sentence at ``then`` and before an action verb that follows ``and``, ``then`` or a comma."""
    pieces: list[list[Token]] = []
    for group in groups:
        current: list[Token] = []
        for token in group:
            if token.kind == WORD and token.text == "then":
                while current and _is_connector(current[-1]):
                    current.pop()
                pieces.append(current)
                current = []
                continue
            if token.kind == WORD and token.text in ACTION_VERBS and current and _is_connector(current[-1]):
                while current and _is_connector(current[-1]):
                    current.pop()
                pieces.append(current)
                current = []
            current.append(token)
        pieces.append(current)
    statements: list[Statement] = []
    for piece in pieces:
        if piece:
            statements.append(Statement(len(statements), tuple(piece), piece[0].start, piece[-1].end))
    return statements


def _is_connector(token: Token) -> bool:
    return (token.kind == WORD and token.text in ("and", "then")) or (token.kind == SYMBOL and token.text == ",")
