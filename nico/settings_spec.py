"""Settings described once, as data (NiCo Terminal, stage A, step 2).

Every interface - the web page, NiCo Terminal - builds its rows from this
list; the backend stores the values as before. One entry, one stored
value, one set of texts (the language files), whatever shows it.

Fields of an entry:
  key       name in settings.json / config.json
  kind      "switch", "select" or "text"
  store     "machine" (settings.json, stays on this computer) or
            "config" (config.json, travels with the config)
  group     "nico" or "config" - the sub tab of the settings
  rubric    language key of the rubric the entry sits in
  label     language key of the name
  info      language key of the ⓘ text, or None
  default   value while nothing is saved; must equal the defaults in
            config_manager.py (checked by a test)
  ui        where it shows: "both", "web" or "terminal". Rule (Martin,
            2026-12-25): what changes what NiCo does shows in both; what
            only changes how one interface looks shows only there.
  options   for "select": where the choices come from, by name - each
            interface knows how to fetch them ("themes" = /api/themes)
  before_on name of a check that runs before a switch goes on, or None
            ("check_write" = may NiCo push? /api/git/check-write)
  after     name of what follows a change, or None ("reload" = reload
            the page, the web interface only)

Behaviour that is more than "store the value" is named here, never
written out: each interface implements a name once, for every entry that
uses it.

Stage A starts with three entries as a probe; the others follow once
the probe has shown the way (Martin, 2026-12-25).
"""
from __future__ import annotations

KINDS = ("switch", "select", "text")
STORES = ("machine", "config")
UIS = ("both", "web", "terminal")
OPTION_SOURCES = ("themes",)
BEFORE_ON = ("check_write",)
AFTER = ("reload",)

SETTINGS: list[dict] = [
    {
        "key": "theme", "kind": "select", "store": "machine",
        "group": "nico", "rubric": "admin.settings.rubrikAppearance",
        "label": "admin.settings.theme", "info": None,
        "default": "auto", "ui": "web",
        "options": "themes", "before_on": None, "after": "reload",
    },
    {
        "key": "code_view_plain", "kind": "switch", "store": "machine",
        "group": "nico", "rubric": "admin.settings.rubrikAppearance",
        "label": "admin.settings.codeViewPlain",
        "info": "admin.settings.codeViewPlainInfo",
        "default": False, "ui": "both",
        "options": None, "before_on": None, "after": None,
    },
    {
        "key": "push_after_rebuild", "kind": "switch", "store": "config",
        "group": "config", "rubric": "admin.settings.rubrikGit",
        "label": "admin.settings.pushAfterRebuild",
        "info": "admin.settings.pushAfterRebuildInfo",
        "default": False, "ui": "both",
        "options": None, "before_on": "check_write", "after": None,
    },
]

BY_KEY = {e["key"]: e for e in SETTINGS}


def shown_in(ui: str) -> list[dict]:
    """The entries one interface shows ("web" or "terminal")."""
    return [e for e in SETTINGS if e["ui"] in ("both", ui)]
