"""
`<user-input>`: the place in a .nix file where the user still has to write
something (Martin, 2026-12-31).

"Copy as line" in the search of the options (Tools) writes it where a value
is missing; every editor and preview marks it like an error, the Validator
rule user_input names file and line, and nothing is built while one is left.

Why this spelling: to Nix it is a path to look up, so it is valid as a value,
in a list and inside a string - brackets and semicolons around it stay
checkable, and a build without NiCo stops at a bare one ("file 'user-input'
was not found"). `#user-input#` would have turned the rest of its line into a
comment. Only as part of a name it needs quotes.
"""
from __future__ import annotations

import re

MARK = "<user-input>"
QUOTED = f'"{MARK}"'

EXAMPLE_MAX = 80            # characters of an example behind the line


def spans(text: str) -> list[tuple[int, int]]:
    """Where the mark stands outside comments, as (start, end)."""
    if MARK not in text:
        return []
    from .importer import _blank_comments
    return [m.span() for m in re.finditer(re.escape(MARK), _blank_comments(text))]


def lines(text: str) -> list[int]:
    """The line numbers of spans(), each once, counted as in the file."""
    return sorted({text.count("\n", 0, a) + 1 for a, _b in spans(text)})


# ── One option as a line of Nix ──────────────────────────────────────────────

_RE_PART = re.compile(r'"((?:[^"\\]|\\.)*)"|(<[^>]*>|\*)|([^.]+)')
_RE_IDENT = re.compile(r"[A-Za-z_][\w'-]*\Z")
_KEYWORDS = {"assert", "else", "if", "in", "inherit", "let", "or", "rec", "then", "with"}
_RE_STRING = re.compile(r"(?:non-empty |\(optionally newline-terminated\) |single-line )*string\b"
                        r"|strings concatenated")


def _value(kind: str) -> str:
    """What stands behind the `=` for an option of this type."""
    kind = re.sub(r"^null or ", "", kind.strip())
    while kind.startswith("(") and kind.endswith(")"):
        kind = kind[1:-1]
    if kind == "boolean":
        return "true"
    if m := re.match(r"(?:non-empty )?(?:\(?list of |list of )(.*)", kind):
        inner = _value(m[1])
        return f"[ {MARK if inner == 'true' else inner} ]"
    if re.match(r"(?:lazy )?attribute set|(?:open )?submodule|(?:JSON|TOML|YAML 1\.1) value|systemd option", kind):
        return f"{{ {QUOTED} = {MARK}; }}"
    if _RE_STRING.match(kind) or kind.startswith('one of "'):
        return QUOTED
    return MARK


def _note(opt: dict) -> str:
    """The example as a comment, when it fits on the line; for a choice
    without one the choices."""
    text = opt.get("example") or ""
    # Line breaks matter in a '' string and behind a comment only.
    if "\n" in text and "''" not in text and "#" not in text:
        text = " ".join(text.split())
    if text and text != "<n/a>" and "\n" not in text.strip() and len(text) <= EXAMPLE_MAX:
        return f" # e.g. {text.strip()}"
    kind = re.sub(r"^null or ", "", opt.get("type") or "")
    if kind.startswith("one of ") and len(kind) <= EXAMPLE_MAX:
        return f" # {kind}"
    return ""


def option_line(opt: dict) -> str:
    """`services.printing.enable = true;` - the option as it can be pasted at
    the top level of a file. "" for one that cannot be set."""
    if opt.get("readOnly"):
        return ""
    value = _value(opt.get("type") or "")
    note = "" if value == "true" else _note(opt)
    levels: list[list[str]] = [[]]          # a list of sets (`*`) opens a new one
    for quoted, wild, plain in _RE_PART.findall(opt["name"]):
        if wild == "*":
            levels.append([])
        elif wild == "<function body>":     # nothing to write there
            return ""
        elif wild:                          # <name>, <path>, …
            levels[-1].append(QUOTED)
        elif plain and _RE_IDENT.match(plain) and plain not in _KEYWORDS:
            levels[-1].append(plain)
        else:
            levels[-1].append(f'"{plain or quoted}"')
    if not levels[0]:
        return ""
    out = value
    for depth, names in reversed(list(enumerate(levels))):
        if names:
            out = f"{'.'.join(names)} = {out};"
        if depth:
            out = f"[ {{ {out} }} ]" if names else f"[ {out} ]"
    return out + note
