"""Test: Sprachdateien und die Platzhalter im Code passen zusammen.

Fängt die Fehler ab, die sonst erst in der Oberfläche auffallen – und das meist
erst, wenn ein fremdsprachiger Nutzer sie sieht:

  * ein Schlüssel fehlt in einer Sprache (t() zeigt dann den Schlüsselnamen)
  * ein `__TODO__` ist stehengeblieben (t() zeigt es wörtlich an)
  * ein Schlüssel steht doppelt in derselben Datei (der letzte gewinnt still)
  * ein Text erwartet {3}, der Code liefert aber nur zwei Werte – dann steht
    "{3}" wörtlich in der Meldung

Läuft ohne Server und ohne Browser.
"""
import ast, collections, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
LANG = ROOT / "nico" / "static" / "lang"

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  ({got})"))
    if not cond:
        fails.append(label)

def placeholders(text: str) -> set:
    return set(re.findall(r"\{\d+\}", text or ""))

print("1. Sprachdateien")
data, raw = {}, {}
for p in sorted(LANG.glob("*.json")):
    raw[p.stem] = p.read_text(encoding="utf-8")
    try:
        data[p.stem] = json.loads(raw[p.stem])
    except json.JSONDecodeError as exc:
        check(f"{p.stem}: gültiges JSON", False, exc)
if "de" not in data:
    print("ABBRUCH: de.json fehlt oder ist kaputt")
    sys.exit(2)

de = data["de"]
for code, d in sorted(data.items()):
    keys = re.findall(r'^\s*"([^"]+)"\s*:', raw[code], re.M)
    dupes = [k for k, n in collections.Counter(keys).items() if n > 1]
    missing = sorted(set(de) - set(d))
    extra = sorted(set(d) - set(de))
    todo = sorted(k for k, v in d.items() if v == "__TODO__")
    ph = sorted(k for k in de if placeholders(de[k]) != placeholders(d.get(k, "")))
    check(f"{code}: {len(d)} Schlüssel, keine Dubletten", not dupes, dupes[:3])
    check(f"{code}: keine fehlenden Schlüssel", not missing, missing[:3])
    check(f"{code}: keine überzähligen Schlüssel", not extra, extra[:3])
    check(f"{code}: keine __TODO__-Reste", not todo, todo[:3])
    check(f"{code}: Platzhalter wie in de", not ph, ph[:3])

print("\n1b. Schlüssel aus JS und Templates gibt es in de.json")
# t() returns the key itself when it is missing, so a `t('x') || 'Text'`
# fallback never fires and the interface shows "x". Found by the revision
# 2026-11-18 (findings 10 and 27): five keys, two of them in index.html.
# Only literal keys: `t('a.' + b)` and template literals are built at run
# time and cannot be checked here.
used = {}
for f in sorted((ROOT / "nico" / "static" / "js").glob("*.js")):
    for m in re.finditer(r"""\b(?:t|tOr)\(\s*['"]([A-Za-z0-9_.\-]+)['"]\s*[,)]""",
                         f.read_text(encoding="utf-8")):
        used.setdefault(m.group(1), f.name)
for f in sorted((ROOT / "nico" / "templates").glob("*.html")):
    for m in re.finditer(r'data-i18n(?:-html|-placeholder|-title|-label)?="([^"{}$]+)"',
                         f.read_text(encoding="utf-8")):
        used.setdefault(m.group(1), f.name)
unknown = sorted(f"{k} ({used[k]})" for k in used if k not in de)
check(f"{len(used)} verwendete Schlüssel stehen in de.json", not unknown, unknown[:5])

print("\n1c. Schlüssel aus NiCo Terminal gibt es in de.json")
# The terminal reads the same files (lang.py); a missing key reads as
# English, then as the key itself - the same trap as 1b.
term = {}
for f in sorted((ROOT / "nico" / "terminal").glob("*.py")):
    for m in re.finditer(r"""\b(?:T|tr|t_or)[\[(]\s*['"]([A-Za-z0-9_.\-]+)['"]\s*[\],)]""",
                         f.read_text(encoding="utf-8")):
        term.setdefault(m.group(1), f.name)
unknown = sorted(f"{k} ({term[k]})" for k in term if k not in de)
check(f"{len(term)} Schlüssel des Terminals stehen in de.json", len(term) > 500 and not unknown,
      unknown[:5] or len(term))

print("\n1d. Kein fest eingetragener Text in title und placeholder")
# A title or placeholder without data-i18n-title / -placeholder stays in
# the language it was written in (2026-12-26: "Zeile n", "Max Mustermann",
# "Schließen" … appeared German in every language). Allowed are only
# values that are the same in every language: examples of what to type.
SAME_EVERYWHERE = {
    "Sprache / Language", "nixos", "YY.MM", "config, pkgs, lib", "/boot",
    "6.12 / linuxPackages_6_12 / linuxPackages_zen", "libgpg-error, libepoxy", "de, en-US",
    '"intl.locale.requested" = "de-DE,de";', "inputs.foo.homeModules.bar",
    "NixOS configuration for hostname", "nixos-config", "git@github.com:user/nixos-config.git",
    "https://...", "ripgrep&#10;bat&#10;fastfetch", "1000", "wheel networkmanager"}
import html.parser  # noqa: E402
fixed = []
class _Attrs(html.parser.HTMLParser):
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for at in ("title", "placeholder"):
            v = a.get(at)
            if v and not a.get(f"data-i18n-{at}") and v not in SAME_EVERYWHERE and "{{" not in v:
                fixed.append(f"index.html:{self.getpos()[0]} {at}={v!r}")
_Attrs().feed((ROOT / "nico" / "templates" / "index.html").read_text(encoding="utf-8"))
for f in sorted((ROOT / "nico" / "static" / "js").glob("*.js")):
    for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        for m in re.finditer(r'(?<![\w-])(title|placeholder)="([^"$]+)"', line):
            if m.group(2) not in SAME_EVERYWHERE:
                fixed.append(f"{f.name}:{n} {m.group(1)}={m.group(2)!r}")
check("title/placeholder übersetzt oder in jeder Sprache gleich", not fixed, fixed[:5])

print("\n2. Platzhalter gegen die Parameter im Validator")
tree = ast.parse((ROOT / "nico" / "validator.py").read_text(encoding="utf-8"))
sites = 0
for node in ast.walk(tree):
    if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Finding"):
        continue
    kw = {k.arg: k.value for k in node.keywords}
    for key_arg, params_arg in (("message_key", "params"), ("detail_key", "detail_params")):
        key_node = kw.get(key_arg)
        if not isinstance(key_node, ast.Constant) or not key_node.value:
            continue
        sites += 1
        key = key_node.value
        params = kw.get(params_arg)
        have = len(params.elts) if isinstance(params, ast.List) else 0
        want = len(placeholders(de.get(key, "")))
        if key not in de:
            check(f"Zeile {node.lineno}: {key} existiert", False, "fehlt in de.json")
        elif want != have:
            check(f"Zeile {node.lineno}: {key} – Text {want}, Code {have}", False)
print(f"  {sites} Schlüssel-Verwendungen geprüft")

print("\n3. Jeder im Validator genannte Schlüssel existiert")
# Fängt auch zusammengesetzte Schlüssel (f"...{case}"), die Abschnitt 2 nicht
# als Konstante sieht – dort fiele ein Tippfehler erst in der Oberfläche auf.
src = (ROOT / "nico" / "validator.py").read_text(encoding="utf-8")
prefixes = set(re.findall(r'f"(validator\.[fdr]\.[A-Za-z0-9_.]+)\{', src))
plain = set(re.findall(r'"(validator\.[fdr]\.[A-Za-z0-9_.]+)"', src)) - prefixes
for key in sorted(plain):
    check(f"{key} existiert", key in de, "fehlt in de.json")
for prefix in sorted(prefixes):
    matches = [k for k in de if k.startswith(prefix)]
    check(f"{prefix}* hat Varianten in de.json", bool(matches), "keine gefunden")

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
