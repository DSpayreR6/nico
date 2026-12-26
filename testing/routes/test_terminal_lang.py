"""Test: NiCo Terminal, Sprache (lang.py, core.js startLang / chooseLang).

  1. Eine bewusst gewählte Sprache (settings.json) gilt, sonst Englisch –
     auch bei deutscher Systemsprache (Martin 2026-12-26: Erststart, neues
     Image); fehlender Schlüssel → Englisch, dann der Schlüssel
  2. F1 → Sprache: neue Sprache gespeichert, die App baut sich neu auf
     (Ergebnis "relang" mit der offenen Datei)
  3. Neu eingelesen in der neuen Sprache, dieselbe Datei offen, ohne die
     Start-Prüfungen
  4. Startassistent: Flaggenzeile wie #setup-lang-flags

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import importlib, json, os  # noqa: E401
from terminal_env import SETTINGS, check, client, finish, stored  # noqa: F401
from nico.terminal import lang  # noqa: E402
import nico.terminal.app as appmod  # noqa: E402

print("7k. Sprache")
langs = lang.available()
check("sieben Sprachen, Englisch vorn", langs[0] == "en" and len(langs) == 7, langs)
check("settings.json entscheidet", lang.choose() == "de")
env = {k: os.environ.get(k) for k in ("LC_ALL", "LANG")}
os.environ["LC_ALL"] = os.environ["LANG"] = "de_DE.UTF-8"
s = stored(SETTINGS); s["language"] = ""; SETTINGS.write_text(json.dumps(s), encoding="utf-8")
check("nichts gewählt, System deutsch → Englisch", lang.choose() == "en")
s.pop("language"); SETTINGS.write_text(json.dumps(s), encoding="utf-8")
check("Schlüssel fehlt ganz → Englisch", lang.choose() == "en")
s["language"] = "xx"; SETTINGS.write_text(json.dumps(s), encoding="utf-8")
check("unbekannte Sprache → Englisch", lang.choose() == "en")
SETTINGS.unlink()
check("noch keine settings.json (Erststart) → Englisch", lang.choose() == "en")
s["language"] = "de"; SETTINGS.write_text(json.dumps(s), encoding="utf-8")
for k, v in env.items():
    os.environ.pop(k, None)
    if v is not None:
        os.environ[k] = v
L = lang.Lang({"a": "A"}, {"a": "x", "b": "B"})
check("Rückfall Englisch, dann Schlüssel", (L["a"], L["b"], L["c"], L.get("b"), L.get("c", 1))
      == ("A", "B", "c", "B", 1))


def name(app):
    return type(app.screen).__name__


async def run():
    app = appmod.NicoTerminal(client)
    async with app.run_test(size=(140, 40)) as p:
        await p.pause(1.0)
        check("im Hilfe-Menü", any(o == "lang" for o, _l in appmod.MENUS["help"]))
        app._menu_choice("lang"); await p.pause(0.5)
        check("Auswahl", name(app) == "PickList", name(app))
        opts = [str(o.prompt) for o in app.screen.query_one("#pick").options]
        check("aktuelle markiert", opts[langs.index("de")].startswith("●"), opts)
        app.screen.dismiss("en"); await p.pause(0.8)
    check("App neu aufgebaut", app.return_value == ("relang", "configuration.nix"), app.return_value)
    check("gespeichert", stored(SETTINGS).get("language") == "en")

    mod = importlib.reload(appmod)
    check("neu eingelesen: Englisch", mod.LANG == "en" and mod.T["field.hostname"] == "Hostname"
          and mod.T["header.nixosSave"] != json.loads(
              (mod.ROOT / "nico/static/lang/de.json").read_text())["header.nixosSave"])
    app = mod.NicoTerminal(client, resume="configuration.nix")
    async with app.run_test(size=(140, 40)) as p:
        await p.pause(1.2)
        check("dieselbe Datei", app.current_file == "configuration.nix")
        check("kein Start-Dialog davor", name(app) == "Screen", name(app))
        app.push_screen(mod.Setup()); await p.pause(0.5)
        flags = [b.id for b in app.screen.query("#su-flags Button")]
        check("Flaggenzeile im Startassistenten", flags == [f"lang-{c}" for c in langs], flags)
        check("aktuelle hervorgehoben",
              app.screen.query_one("#lang-en").variant == "primary")


print("\n5. Kein fest eingetragener deutscher Text im Terminal")
# Every text the terminal shows comes from the language files (step 6b,
# 2026-12-26). Comments and docstrings may stay German-free English, test
# words here are the giveaways of a German UI text.
import ast, re  # noqa: E401,E402
GERMAN = re.compile(r"[äöüÄÖÜß]|\b(und|oder|nicht|wählen|Datei|Dateien|zurück|Fehler|bitte|"
                    r"läuft|gespeichert|Speichern|Beenden|Abbrechen|Schließen|Einstellungen|"
                    r"Hilfe|Kapitel|Felder|Entwurf|Beispiel|Zeile)\b")
# The web writes these literally too (ui.js, sidebar.js): the same text here,
# until the web has keys for them.
SAME_AS_WEB = {"Zeile "}
hits = []
for f in sorted((appmod.ROOT / "nico" / "terminal").glob("*.py")):
    tree = ast.parse(f.read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs \
                and n.value not in SAME_AS_WEB and GERMAN.search(n.value):
            hits.append(f"{f.name}:{n.lineno} {n.value[:40]!r}")
check("keine deutschen Texte im Code", not hits, hits[:5])


async def run_ja():
    s = stored(SETTINGS); s["language"] = "ja"; SETTINGS.write_text(json.dumps(s), encoding="utf-8")
    mod = importlib.reload(appmod)
    ja = json.loads((mod.ROOT / "nico/static/lang/ja.json").read_text(encoding="utf-8"))
    app = mod.NicoTerminal(client, resume="configuration.nix")
    async with app.run_test(size=(140, 40)) as p:
        await p.pause(1.2)
        chapters = [str(n.label) for n in app.m("#chapters").root.children]
        check("Kapitel auf Japanisch", chapters[:2] == [ja["sec.system"], ja["sec.boot"]], chapters[:3])
        check("Tastenleiste auf Japanisch", mod.KEYS[1][1] == ja["btn.save"], mod.KEYS[1])
        check("Auswahlliste aus dem Web-Template übersetzt",
              mod.template_options("boot_kernel")[0][0] == ja["field.kernelLts"],
              mod.template_options("boot_kernel")[:1])
    s["language"] = "de"; SETTINGS.write_text(json.dumps(s), encoding="utf-8")


import asyncio  # noqa: E402
asyncio.run(run())
asyncio.run(run_ja())
finish()
