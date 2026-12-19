#!/usr/bin/env python3
"""The help in seven languages: same structure everywhere, right file per language.

Since 2026-12-19 the help is one frame (nico/templates/help.html) plus one
content file per language (nico/templates/help/<lang>.html). The files are
translations of each other: a chapter, anchor or list item added in one
language only would make the languages drift apart without anyone noticing,
because Martin reads the help in German.

Checks:
  1. all seven files exist
  2. every file has the same markup as de – same tags, same attributes, same
     order; only the text differs
  3. /help picks the language: ?lang= first, then the app settings, then de;
     an unknown code is ignored; the switcher offers all seven

Lauf: nix-shell shell.nix --run "python testing/routes/test_help_structure.py"
"""
import json, os, re, sys, tempfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
LANGS = ("de", "en", "es", "fr", "ja", "ru", "zh")
HELP_DIR = ROOT / "nico" / "templates" / "help"

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


class Skeleton(HTMLParser):
    """Tags with their attributes, text left out."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append("<" + tag + "".join(f" {k}={v}" for k, v in sorted(attrs)) + ">")

    def handle_endtag(self, tag):
        self.tags.append(f"</{tag}>")


def skeleton(lang):
    p = Skeleton()
    p.feed((HELP_DIR / f"{lang}.html").read_text(encoding="utf-8"))
    return p.tags


print("1. Dateien")
for lang in LANGS:
    check(f"{lang}.html vorhanden", (HELP_DIR / f"{lang}.html").is_file())
extra = sorted(p.name for p in HELP_DIR.glob("*.html") if p.stem not in LANGS)
check("keine weiteren Dateien", not extra, extra)

print("\n2. Gleicher Aufbau wie de")
base = skeleton("de")
check("de hat Anker", sum(' id=' in t for t in base) >= 20, sum(' id=' in t for t in base))
for lang in LANGS[1:]:
    if not (HELP_DIR / f"{lang}.html").is_file():
        continue
    tags = skeleton(lang)
    first = next((i for i, (a, b) in enumerate(zip(base, tags)) if a != b), None)
    if first is None and len(base) != len(tags):
        first = min(len(base), len(tags))
    check(f"{lang}: Aufbau gleich", first is None,
          None if first is None else f"ab Element {first}: de {base[first:first + 2]} / "
                                     f"{lang} {tags[first:first + 2]}")

print("\n3. Sprachwahl der Route")
xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
(xdg / "nico").mkdir(parents=True)
settings = xdg / "nico" / "settings.json"
settings.write_text(json.dumps({"language": "fr"}), encoding="utf-8")

from nico.server import create_app  # noqa: E402
c = create_app().test_client()


def lang_of(url):
    r = c.get(url)
    m = re.search(r'<html lang="([^"]+)"', r.get_data(as_text=True))
    return r.status_code, m.group(1) if m else None


for lang in LANGS:
    check(f"?lang={lang}", lang_of(f"/help?lang={lang}") == (200, lang), lang_of(f"/help?lang={lang}"))
check("ohne lang: Sprache der Einstellungen", lang_of("/help") == (200, "fr"), lang_of("/help"))
check("unbekannter Code: Sprache der Einstellungen", lang_of("/help?lang=xx") == (200, "fr"),
      lang_of("/help?lang=xx"))
settings.write_text(json.dumps({"language": ""}), encoding="utf-8")
check("nichts gewählt: de", lang_of("/help") == (200, "de"), lang_of("/help"))
page = c.get("/help?lang=ja").get_data(as_text=True)
offered = re.findall(r'hreflang="([^"]+)"', page)
check("Umschalter bietet alle sieben", tuple(offered) == LANGS, offered)
check("ja-Inhalt eingebunden", 'id="k4-flake-panel"' in page and "目次" in page)

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
