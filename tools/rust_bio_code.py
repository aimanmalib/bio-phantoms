"""Find BIO programs in Rust sources: invocations of `bio_code!`-style macros.

    programs(text, macros) -> list[Program]

A program is one invocation `name!(fn, START, END, "item", "item", ...)`. Its
items are the string literals the macro hands to `global_asm!`; `concat!` of
literals is joined. Any other item (an identifier, another macro) cannot be
read without compiling the crate, so the program records it in `unsupported`.
Comments, char literals and raw strings are skipped as the Rust lexer would.
"""
from __future__ import annotations

from dataclasses import dataclass, field

ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "'": "'"}


@dataclass
class Item:
    line: int          # 1-based line of the literal in the file
    text: str          # the assembly text after Rust unescaping


@dataclass
class Program:
    macro: str
    line: int          # line of the macro name
    name: str          # first argument (the function name)
    items: list[Item] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


@dataclass
class Tok:
    kind: str          # "id", "str", "punct"
    value: str
    line: int


def _unescape(body: str) -> str:
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        n = body[i + 1]
        if n in ESCAPES:
            out.append(ESCAPES[n])
            i += 2
        elif n == "x":
            out.append(chr(int(body[i + 2:i + 4], 16)))
            i += 4
        elif n == "u":
            end = body.index("}", i)
            out.append(chr(int(body[i + 3:end], 16)))
            i = end + 1
        elif n == "\n":           # line continuation: skip the newline and indentation
            i += 2
            while i < len(body) and body[i] in " \t\r\n":
                i += 1
        else:
            raise ValueError(f"unknown escape \\{n}")
    return "".join(out)


def tokens(text: str) -> list[Tok]:
    """Identifiers, string literals and punctuation; comments and chars dropped."""
    out: list[Tok] = []
    i, line, n = 0, 1, len(text)
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif c.isspace():
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    line += text[i] == "\n"
                    i += 1
        elif c == '"' or (c in "br" and _raw_or_byte_string(text, i)):
            start = i
            value, i = _string(text, i)
            out.append(Tok("str", value, line))
            line += text.count("\n", start, i)
        elif c == "'":
            i = _char_or_lifetime(text, i)
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            out.append(Tok("id", text[i:j], line))
            i = j
        else:
            out.append(Tok("punct", c, line))
            i += 1
    return out


def _raw_or_byte_string(text: str, i: int) -> bool:
    j = i
    if text[j] == "b":
        j += 1
    if j < len(text) and text[j] == "r":
        j += 1
        while j < len(text) and text[j] == "#":
            j += 1
    if j == i or j >= len(text) or text[j] != '"':
        return False
    # Not the tail of an identifier such as `attr"`.
    return i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")


def _string(text: str, i: int) -> tuple[str, int]:
    """Literal starting at i (plain, byte or raw); returns (value, end index)."""
    if text[i] == "b":
        i += 1
    if text[i] == "r":
        hashes = 0
        i += 1
        while text[i] == "#":
            hashes += 1
            i += 1
        close = '"' + "#" * hashes
        end = text.index(close, i + 1)
        return text[i + 1:end], end + len(close)
    j = i + 1
    while text[j] != '"':
        j += 2 if text[j] == "\\" else 1
    return _unescape(text[i + 1:j]), j + 1


def _char_or_lifetime(text: str, i: int) -> int:
    """Skip a char literal ('a', '\\n', '\\u{..}') or a lifetime ('a)."""
    if text[i + 1] == "\\":
        return text.index("'", i + 3) + 1
    if i + 2 < len(text) and text[i + 2] == "'":
        return i + 3
    return i + 1   # lifetime or label: the identifier follows as a token


def _split_args(toks: list[Tok], start: int) -> tuple[list[list[Tok]], int]:
    """Top-level comma-separated arguments of the group opened at toks[start]."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack, args, cur = [pairs[toks[start].value]], [], []
    i = start + 1
    while stack:
        t = toks[i]
        if t.kind == "punct" and t.value in pairs:
            stack.append(pairs[t.value])
        elif t.kind == "punct" and t.value == stack[-1]:
            stack.pop()
            if not stack:
                break
        if t.kind == "punct" and t.value == "," and len(stack) == 1:
            args.append(cur)
            cur = []
        else:
            cur.append(t)
        i += 1
    if cur:
        args.append(cur)
    return args, i + 1


def _item(arg: list[Tok]) -> Item | None:
    """String literal, or concat! of string literals; None otherwise."""
    if len(arg) == 1 and arg[0].kind == "str":
        return Item(arg[0].line, arg[0].value)
    if (len(arg) >= 4 and arg[0].kind == "id" and arg[0].value == "concat"
            and arg[1].value == "!" and arg[2].value in "(["):
        inner, _ = _split_args(arg, 2)
        parts = [a[0].value for a in inner if len(a) == 1 and a[0].kind == "str"]
        if len(parts) == len(inner):
            return Item(arg[0].line, "".join(parts))
    return None


def programs(text: str, macros: list[str]) -> list[Program]:
    toks = tokens(text)
    found = []
    i = 0
    while i < len(toks) - 2:
        t = toks[i]
        if (t.kind == "id" and t.value in macros and toks[i + 1].value == "!"
                and toks[i + 2].kind == "punct" and toks[i + 2].value in "(["):
            args, end = _split_args(toks, i + 2)
            name = args[0][0].value if args and args[0] else "?"
            prog = Program(t.value, t.line, name)
            for arg in args[3:]:
                item = _item(arg)
                if item is None:
                    prog.unsupported.append(" ".join(x.value for x in arg))
                else:
                    prog.items.append(item)
            found.append(prog)
            i = end
        else:
            i += 1
    return found
