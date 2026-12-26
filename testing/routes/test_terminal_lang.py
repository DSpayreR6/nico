"""Test: NiCo Terminal, Sprache (lang.py, core.js startLang / chooseLang).

  1. Wahl wie im Web: settings.json, sonst Systemsprache, sonst Englisch;
     fehlender Schlüssel → Englisch, dann der Schlüssel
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
env = {k: os.environ.pop(k, None) for k in ("LC_ALL", "LC_MESSAGES", "LANG")}
os.environ["LANG"] = "fr_FR.UTF-8"
check("Systemsprache fr", lang.system_lang(langs) == "fr")
os.environ["LANG"] = "nl_NL.UTF-8"
check("unbekannte Systemsprache → en", lang.system_lang(langs) == "en")
os.environ["LC_ALL"] = "C"; os.environ["LANG"] = "ja_JP.UTF-8"
check("LC_ALL=C zählt nicht", lang.system_lang(langs) == "ja")
for k, v in env.items():
    os.environ.pop(k, None)
    if v is not None:
        os.environ[k] = v
check("settings.json entscheidet", lang.choose() == "de")
s = stored(SETTINGS); s["language"] = ""; SETTINGS.write_text(json.dumps(s), encoding="utf-8")
check("leer → Systemsprache", lang.choose() == lang.system_lang(langs))
s["language"] = "de"; SETTINGS.write_text(json.dumps(s), encoding="utf-8")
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


import asyncio  # noqa: E402
asyncio.run(run())
finish()
