"""The language of NiCo Terminal - the web's language files, the web's choice.

core.js startLang: the app settings decide (settings.json "language");
empty there means nothing was chosen, then the browser language applies -
here the system language ($LC_ALL, $LC_MESSAGES, $LANG) - and English
otherwise. A key missing in a file falls back to English, then to the key
itself, as core.js t() shows the key.
"""
from __future__ import annotations

import json
import os
import pathlib

LANG_DIR = pathlib.Path(__file__).resolve().parents[1] / "static" / "lang"
# core.js LANG_FLAGS
FLAGS = {"de": "🇩🇪", "en": "🇬🇧", "es": "🇪🇸", "fr": "🇫🇷", "ja": "🇯🇵", "ru": "🇷🇺", "zh": "🇨🇳"}


def available() -> list[str]:
    """The shipped languages, English first, then by code (core.js
    initLangSwitcher)."""
    codes = sorted(p.stem for p in LANG_DIR.glob("*.json"))
    return (["en"] if "en" in codes else []) + [c for c in codes if c != "en"]


def system_lang(langs: list[str]) -> str:
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        code = (os.environ.get(var) or "").split("_")[0].split(".")[0].lower()
        if code in langs:
            return code
        if code and code not in ("c", "posix"):
            break                      # set, but not one of ours
    return "en"


def choose() -> str:
    from .. import config_manager
    langs = available()
    saved = config_manager.get_app_settings().get("language") or ""
    return saved if saved in langs else system_lang(langs)


class Lang(dict):
    """A language file; a missing key reads as English, then as the key."""

    def __init__(self, data: dict, fallback: dict | None = None) -> None:
        super().__init__(data)
        self.fallback = fallback or {}

    def __missing__(self, key):
        return self.fallback.get(key, key)

    def get(self, key, default=None):
        return super().get(key, self.fallback.get(key, default))


def _read(code: str) -> dict:
    return json.loads((LANG_DIR / f"{code}.json").read_text(encoding="utf-8"))  # outside-config


def load(code: str) -> Lang:
    en = _read("en")
    return Lang(en if code == "en" else _read(code), en)
