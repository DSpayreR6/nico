"""Heading and text of a desktop notification.

The desktop writes the program's name above every message. NiCo Tray sent the
same name as the heading too, so "NiCo Tray" stood there twice (Martin,
2026-12-31). The heading is the message itself: whole when it is short,
otherwise its first part, with the rest below - a desktop cuts long headings.
"""
from __future__ import annotations

import re

LIMIT = 70
_BREAK = re.compile(r"[.;] | [–—] | ?: |[。：]")


def split(text: str) -> tuple[str, str]:
    """(heading, text below it - may be empty). Nothing is left out."""
    text = text.strip()
    if len(text) <= LIMIT and "\n" not in text:
        return text, ""
    m = _BREAK.search(text)
    if not m or m.start() > LIMIT or "\n" in text[:m.start()]:
        return "NiCo", text
    rest = text[m.end():].strip()
    return text[:m.start()], rest[:1].upper() + rest[1:]
