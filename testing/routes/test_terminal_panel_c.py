"""Test: NiCo Terminal, Panel – Nix & System und die Schalter-Kapitel.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, difflib, subprocess, sys  # noqa: F401
from terminal_env import *  # noqa: F401,F403
from terminal_env import CO, cfg, check, client, config_manager, finish  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402
from nico.terminal.client import ApiError  # noqa: F401

print("\n6i. Panel: Kapitel Nix & System echt")

async def nixs():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 45)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Nix & System")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        row = lambda k: app.query_one(f"#row-{k}").display
        hint = lambda i: " ".join(str(w.render()) for w in app.query(i) if w.display)
        check("keine flake.nix: Hinweis wie im Web", "keine flake.nix" in hint("#flake-create-hint"),
              hint("#flake-create-hint"))
        check("GC- und Update-Optionen erst mit ihrem Schalter",
              not row("nix_gc_age") and not row("auto_upgrade_operation"))
        app.query_one("#f-nix_gc").value = True; await p.pause(0.3)
        app.query_one("#f-nix_gc_age").value = "14d"
        app.query_one("#f-nix_gc_frequency").value = "monthly"
        app.query_one("#f-nix_optimize_store").value = True; await p.pause(0.3)
        check("GC an: Optionen da", row("nix_gc_age") and row("nix_gc_frequency"))
        app.query_one("#f-auto_upgrade").value = True; await p.pause(0.5)
        check("Update an: Optionen und „was fehlt“ (/etc/nixos)",
              row("auto_upgrade_operation") and "/etc/nixos" in hint("#auto-upgrade-missing"),
              hint("#auto-upgrade-missing"))
        app.query_one("#f-auto_upgrade").value = False; await p.pause(0.3)
        check("Update aus: Hinweis weg", not hint("#auto-upgrade-missing"))
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("geschrieben: GC monthly 14d, Store optimieren",
              'dates = "monthly";' in text and "--delete-older-than 14d" in text
              and "auto-optimise-store = true;" in text,
              [l for l in text.splitlines() if "gc" in l or "optimise" in l or "dates" in l])
        fresh = client.parse_form("configuration.nix")
        check("frisch gelesen = Terminal",
              all(fresh.get(k) == app.values[k] for k in ("nix_gc", "nix_gc_age",
                  "nix_gc_frequency", "nix_optimize_store", "auto_upgrade")),
              {k: (fresh.get(k), app.values[k]) for k in ("nix_gc_age", "nix_gc_frequency")})
asyncio.run(nixs())

print("\n6j. Panel: Schalter-Kapitel (Services, Audio, Hardware, Virtualisierung)")
from nico.terminal.app import PLAIN, PLAIN_PARENT, SECTIONS  # noqa: E402

async def plain():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        check("Kapitel in der Reihenfolge des Webs", [str(n.label) for n in tree.root.children]
              == list(SECTIONS), [str(n.label) for n in tree.root.children])
        want = {}
        for chapter in ("Services", "Audio", "Hardware", "Virtualisierung"):
            await p.press("escape"); await p.pause(0.2)
            node = next(n for n in tree.root.children if str(n.label) == chapter)
            node.expand(); await p.pause(0.2)
            tree.select_node(node.children[0]); await p.pause(0.4)
            rows = [r for r in PLAIN if r[0] == chapter]
            for _ch, key, *_rest in rows:       # before anything is changed
                parent = PLAIN_PARENT.get(key)
                if parent:
                    check(f"{key}: sichtbar genau mit {parent} (wie im Web)",
                          app.query_one(f"#row-{key}").display == bool(app.values[parent]))
            for _ch, key, _lk, kind, *_rest in rows:
                parent = PLAIN_PARENT.get(key)
                value = "amd" if kind == "select" else not app.values[key]
                if parent and not app.values[parent]:
                    value = True       # its parent is switched on just above
                app.query_one(f"#f-{key}").value = value; await p.pause(0.15)
                want[key] = value
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.8)
        fresh = client.parse_form("configuration.nix")
        bad = {k: (fresh.get(k), w) for k, w in want.items() if fresh.get(k) != w}
        check(f"alle {len(want)} Felder geschrieben und frisch gelesen gleich", not bad, bad)
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())
asyncio.run(plain())

print("\n6p. Panel: Kapitel Schriftarten echt")
from nico.terminal.app import FONTS  # noqa: E402

async def fonts():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Schriftarten")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        check("alle Häkchen des Webs als Schalter",
              [w.id for w in app.query("#fields Switch")] == [f"f-font_{v}" for v, _l in FONTS])
        app.query_one("#f-font_fira-code").value = True
        app.query_one("#f-font_noto-fonts").value = True
        app.query_one("#f-fonts_extra").text = "cascadia-code"; await p.pause(0.4)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.8)
        text = CO.read_text(encoding="utf-8")
        check("geschrieben: Noto, Fira Code, cascadia-code",
              all(f in text for f in ("noto-fonts", "fira-code", "cascadia-code")))
        # Read again (after F2): the font without a switch is under "Weitere",
        # as in the web (populateFormFromData, fixed 2026-12-26).
        check("frisch gelesen: cascadia-code unter „Weitere“",
              app.values["fonts_extra"] == "cascadia-code" and app.values["font_fira-code"],
              app.values["fonts_extra"])
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())
        app.query_one("#f-font_hack-font").value = True; await p.pause(0.4)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.8)
        check("zweites Speichern behält cascadia-code",
              "cascadia-code" in CO.read_text(encoding="utf-8"))
asyncio.run(fonts())

finish()
