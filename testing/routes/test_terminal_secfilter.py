"""Test: NiCo Terminal, Sektionsfilter (preview.js updateSectionVisibility,
ui.js sec-filter): F5 → „Sektionen filtern …“ mit Alle / Genutzte /
Laut Einstellungen; die Kapitelliste folgt, gespeichert in settings.json;
„Sichtbare Sektionen“ unter F6 wirkt mit „Laut Einstellungen“.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
from terminal_env import SETTINGS, check, client, finish, stored  # noqa: F401
from nico.terminal.app import NicoTerminal, DE, SECTIONS  # noqa: E402

print("7j. Sektionsfilter")
real = client.request
client.request = lambda m, path, body=None, timeout=60: (
    {"status": "none"} if path.startswith("/api/symlink/status") else real(m, path, body, timeout))


def name(app):
    return type(app.screen).__name__


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(160, 50)) as p:
        await p.pause(1.0)
        tree = app.m("#chapters")
        chapters = lambda: [str(n.label) for n in tree.root.children]  # noqa: E731
        check("anfangs alle Kapitel", chapters() == list(SECTIONS), chapters())
        check("im Tools-Menü", any(o == "secfilter" for o, _l in app._tools_items()))
        used = [c for c in SECTIONS if app._chapter_used(c)]
        check("leere Kapitel gibt es (Testconfig)", 1 < len(used) < len(SECTIONS), used)

        app._menu_choice("secfilter"); await p.pause(0.5)
        check("Auswahl mit drei Stufen", name(app) == "PickList", name(app))
        app.screen.dismiss("non-empty"); await p.pause(0.6)
        check("Genutzte: nur Kapitel mit Werten", chapters() == used, chapters())
        check("System bleibt immer", "System" in chapters())
        check("gespeichert", stored(SETTINGS).get("section_filter") == "non-empty")

        empty = next(c for c in SECTIONS if c not in used)
        from nico.terminal.app import CHAPTER_CODES
        app._menu_choice("secfilter"); await p.pause(0.5)
        app.screen.dismiss("settings"); await p.pause(0.6)
        check("Laut Einstellungen, nichts ausgeblendet: alle", chapters() == list(SECTIONS), chapters())
        await p.press("f6"); await p.pause(0.6)
        scr = app.screen
        await scr._open_rubric(DE["admin.settings.subtabNico"], DE["admin.settings.rubrikAppearance"])
        await p.pause(0.5)
        await p.click("#a-sections"); await p.pause(0.5)
        app.screen.query_one(f"#ss-{CHAPTER_CODES[empty]}").value = False
        app.screen.query_one("#ss-BOOT").value = False
        await p.click("#ok"); await p.pause(0.6)
        await p.press("escape"); await p.pause(0.5)
        check(f"ausgeblendet und leer: {empty} fehlt", empty not in chapters(), chapters())
        check("ausgeblendet, aber mit Inhalt: bleibt", ("Boot" in chapters()) == ("Boot" in used), chapters())

        app._menu_choice("secfilter"); await p.pause(0.5)
        app.screen.dismiss("all"); await p.pause(0.6)
        check("Alle: wieder alle", chapters() == list(SECTIONS))


import asyncio  # noqa: E402
asyncio.run(run())
finish()
