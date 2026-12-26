"""Test: NiCo Terminal, Panel – Home Manager wie im Web (Sektion HOME):
die HM-Dateien der Config (form.js loadHmFileList), „Neue HM-Datei
erstellen“ (_hmCreateFile: Benutzername, /api/hm/create, Datei öffnet
sich) und die Optionen des home-manager-Moduls.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402

print("6r. Panel: Kapitel Home Manager echt")


async def open_hm(app, p):
    tree = app.query_one("#chapters")
    node = next(n for n in tree.root.children if str(n.label) == "Home Manager")
    node.expand(); await p.pause(0.2)
    tree.select_node(node.children[0]); await p.pause(0.5)


async def hm():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        await open_hm(app, p)
        lines = [str(w.render()) for w in app.query("#list-hm_files Static")]
        check("noch keine HM-Datei", lines == [], lines)

        app.query_one("#hm-create-btn").press(); await p.pause(0.4)
        await p.press(*"Anna"); await p.press("enter"); await p.pause(0.8)
        check("ungültiger Name: Fehler, keine Datei", not (CFG / "home").exists()
              or not list((CFG / "home").glob("*.nix")))

        await p.press("escape"); await p.pause(0.3)
        await open_hm(app, p)
        app.query_one("#hm-create-btn").press(); await p.pause(0.4)
        await p.press(*"anna"); await p.press("enter"); await p.pause(1.0)
        check("home/anna.nix angelegt", (CFG / "home" / "anna.nix").is_file())
        check("und geöffnet", app.current_file == "home/anna.nix", app.current_file)

        app._open_file("configuration.nix"); await p.pause(0.3)
        await open_hm(app, p)
        lines = [str(w.render()) for w in app.query("#list-hm_files Static")]
        check("Liste zeigt anna.nix", lines == ["anna.nix"], lines)
        app.query_one("#hm-create-btn").press(); await p.pause(0.4)
        await p.press(*"anna"); await p.press("enter"); await p.pause(0.8)
        check("zweimal: bleibt bei der Konfiguration", app.current_file == "configuration.nix",
              app.current_file)

        app.query_one("#f-hm_use_global_pkgs").value = True
        app.query_one("#f-hm_plasma_manager").value = True
        app.query_one("#f-hm_shared_modules_extra").text = "inputs.foo.homeModules.bar"
        await p.pause(0.4)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.8)
        fresh = client.parse_form("configuration.nix")
        check("geschrieben und frisch gelesen",
              fresh.get("hm_use_global_pkgs") is True and fresh.get("hm_plasma_manager") is True
              and "inputs.foo.homeModules.bar" in (fresh.get("hm_shared_modules_extra") or ""),
              {k: fresh.get(k) for k in ("hm_use_global_pkgs", "hm_plasma_manager",
                                         "hm_shared_modules_extra")})
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())

        # As the web's selectFile: a changed form is saved before the new
        # file opens (_autoSave), not kept back.
        await p.press("escape"); await p.pause(0.3)
        await open_hm(app, p)
        app.query_one("#f-hm_use_user_packages").value = True; await p.pause(0.4)
        app.query_one("#hm-create-btn").press(); await p.pause(0.4)
        await p.press(*"carl"); await p.press("enter"); await p.pause(1.0)
        check("geändertes Formular erst gespeichert, dann carl.nix offen",
              client.parse_form("configuration.nix").get("hm_use_user_packages") is True
              and app.current_file == "home/carl.nix", app.current_file)

asyncio.run(hm())
finish()
