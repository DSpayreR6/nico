"""Test: NiCo Terminal, Panel einer Home-Manager-Datei wie im Web
(sidebar.js _populateHmPanel): eigene Kapitel, Werte aus der Datei,
Speichern von selbst 0,8 s nach der letzten Änderung (/api/hm/patch),
ein anstehendes Speichern läuft vor dem Dateiwechsel – in die alte Datei
(Vorfall 2026-07-12) –, Textmodus zeigt den Text.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402

print("6s. Panel: Home-Manager-Datei")
for name in ("anna", "bert"):
    client.hm_create(name, f"/home/{name}", "25.05")
ANNA, BERT = CFG / "home" / "anna.nix", CFG / "home" / "bert.nix"


def chapters(app):
    return [str(n.label) for n in app.query_one("#chapters").root.children]


async def open_sub(app, p, chapter):
    tree = app.query_one("#chapters")
    node = next(n for n in tree.root.children if str(n.label) == chapter)
    node.expand(); await p.pause(0.2)
    tree.select_node(node.children[0]); await p.pause(0.5)


async def hm():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        app._open_file("home/anna.nix"); await p.pause(0.3)
        check("eigene Kapitel wie im Web", chapters(app) == ["Argumente", "Benutzer", "Pakete"],
              chapters(app))
        await open_sub(app, p, "Benutzer")
        check("Werte aus der Datei", app.query_one("#f-hmf_username").value == "anna"
              and app.query_one("#f-hmf_home_dir").value == "/home/anna"
              and app.query_one("#f-hmf_state_version").value == "25.05"
              and app.query_one("#f-hmf_enable").value)
        app.query_one("#f-hmf_state_version").value = "25.11"; await p.pause(0.3)
        check("sofort noch nicht geschrieben", '"25.05"' in ANNA.read_text(encoding="utf-8"))
        await p.pause(1.0)
        text = ANNA.read_text(encoding="utf-8")
        check("nach 0,8 s von selbst geschrieben", 'home.stateVersion = "25.11"' in text, text)
        check("danach ohne ungespeicherte Änderungen", app.values == app.saved)

        await p.press("escape"); await p.pause(0.3)
        await open_sub(app, p, "Argumente")
        check("Argumente aus dem Kopf", app.values["hmf_args"] == ["config", "pkgs", "lib"],
              app.values["hmf_args"])
        app.query_one("#ha-add").press(); await p.pause(0.4)
        await p.press(*"osConfig"); await p.pause(1.2)
        text = ANNA.read_text(encoding="utf-8")
        check("neues Argument im Kopf", text.startswith("{ config, pkgs, lib, osConfig, ... }:"),
              text.splitlines()[0])

        await p.press("escape"); await p.pause(0.3)
        await open_sub(app, p, "Pakete")
        app.query_one("#f-hmf_packages").text = "ripgrep\nbat"; await p.pause(0.2)
        app._open_file("home/bert.nix"); await p.pause(0.5)       # within 0.8 s
        check("Wechsel: das Anstehende ging in anna.nix",
              "ripgrep" in ANNA.read_text(encoding="utf-8"))
        check("… und nicht in bert.nix", "ripgrep" not in BERT.read_text(encoding="utf-8"))
        check("bert: eigene Werte", app.values["hmf_username"] == "bert"
              and app.values["hmf_packages"] == "", app.values["hmf_username"])

        app._open_file("configuration.nix"); await p.pause(0.3)
        check("zurück: Kapitel der Konfiguration", "Home Manager" in chapters(app)
              and "Argumente" not in chapters(app))

        # Text mode (#r): the web shows the text, no panel
        BERT.write_text(BERT.read_text(encoding="utf-8").replace("#p#", "#r#"), encoding="utf-8")
        app._open_file("home/bert.nix"); await p.pause(0.3)
        check("Textmodus: kein HM-Panel", app.hm is None and "Argumente" not in chapters(app))

        # configuration.nix as in the web: text mode and a file the form
        # cannot hold show only the text, with the web's reason.
        good = CO.read_text(encoding="utf-8")
        await p.press("escape"); await p.pause(0.3)
        CO.write_text(good.replace("#p#", "#r#", 1), encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.3)
        await open_sub(app, p, "System")
        txt = " ".join(str(w.render()) for w in app.query("#fields Static"))
        check("configuration.nix im Textmodus: kein Formular, Hinweis des Webs",
              app.form is None and "Textmodus" in txt and not list(app.query("#fields Input")),
              txt[:80])
        await p.press("escape"); await p.pause(0.3)
        CO.write_text(good.replace("{\n", "{\n  broken = ;\n", 1), encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.3)
        await open_sub(app, p, "System")
        txt = " ".join(str(w.render()) for w in app.query("#fields Static"))
        check("Syntaxfehler: kein Formular, Grund mit Zeile", app.form is None
              and "Syntaxfehler" in txt, txt[:120])
        await p.press("escape"); await p.pause(0.3)
        CO.write_text(good, encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.3)
        check("wieder in Ordnung: Formular da", app.form is not None)

asyncio.run(hm())
finish()
