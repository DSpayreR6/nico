"""Test: NiCo Terminal, eine Bedeutung je Farbe (Martin, 2026-12-30: Blau und
Türkis, mal invers, mal nicht, waren in der Textkonsole nicht zu deuten).

  blau   = der Cursor; dazu bleibt die gewählte Zeile einer Liste blau, wenn
           die Tasten in der nächsten Spalte wirken
  grau   = alles andere, auch Felder und Knöpfe, die gerade nicht dran sind
  türkis = Rahmen der aktiven Spalte

Geprüft wird das fertige Bild, umgerechnet auf die 16 Farben der Konsole:
Blaue Flächen darf es nur dort geben, auch hinter Menüs und Dialogen. Einmal als Textkonsole, einmal als Terminalfenster.
Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, os, subprocess, sys
MODE = sys.argv[1] if len(sys.argv) > 1 else None
if MODE is None:
    codes = []
    for mode in ("console", "window"):
        env = dict(os.environ, NICO_CONSOLE="1" if mode == "console" else "0", TERM="xterm-256color")
        codes.append(subprocess.run([sys.executable, __file__, mode], env=env).returncode)
    sys.exit(1 if any(codes) else 0)

from rich.color import ColorSystem  # noqa: E402
from textual.widgets import Button, Input, Select, Switch, TextArea, Tree  # noqa: E402
from terminal_env import CO, check, client, finish  # noqa: E402
from nico.terminal.app import Dialog, HelpScreen, NicoTerminal  # noqa: E402

BLUE = (4, 12)      # console colours: blue, bright blue


def cells(app):
    """(x, y) -> background as one of the 16 console colours."""
    out = {}
    for y, strip in enumerate(app.screen._compositor.render_strips()):
        x = 0
        for seg in strip:
            bg = seg.style.bgcolor if seg.style else None
            n = bg.downgrade(ColorSystem.STANDARD).number if bg and not bg.is_default else 0
            for _ in range(seg.cell_length):
                out[x, y] = n
                x += 1
    return out


def one_place(app, where):
    blue = [c for c, n in cells(app).items() if n in BLUE]
    here = app.focused.region
    lists = [t.region for t in app.screen.query(Tree)]
    stray = [c for c in blue if not here.contains(*c) and not any(r.contains(*c) for r in lists)]
    check(f"{MODE}: {where}: Cursor blau, sonst nur die gewählte Zeile",
          any(here.contains(*c) for c in blue) and not stray, (app.focused, len(blue), stray[:3]))
    for r in lists:
        rows = {y for x, y in blue if r.contains(x, y)}
        check(f"{MODE}: {where}: je Liste höchstens eine Zeile blau", len(rows) <= 1, rows)


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(140, 45)) as p:
        await p.pause(0.8)
        one_place(app, "Start")
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Benutzer")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.6)
        one_place(app, "Kartenzeile")
        check(f"{MODE}: gewählte Zeile im Baum bleibt blau",
              any(n in BLUE and tree.region.contains(*c) for c, n in cells(app).items()))
        turquoise = app.query_one("#fields").styles.border_top[1]
        check(f"{MODE}: Rahmen der aktiven Spalte anders als die übrigen",
              turquoise != app.query_one("#chapters").styles.border_top[1], turquoise)
        await p.press("enter"); await p.pause(0.4)
        for kind in (Input, Switch, Select, TextArea, Button):
            w = next(x for x in app.query("#fields " + kind.__name__)
                     if not x.disabled and all(a.display for a in x.ancestors_with_self if hasattr(a, "display"))
                     and x.region.height)
            app.query_one("#file-line").focus(); await p.pause(0.2)
            w.scroll_visible(animate=False); await p.pause(0.3)
            mid = lambda: (w.region.x + 1, w.region.y + w.region.height // 2)
            check(f"{MODE}: {kind.__name__} in Ruhe nicht blau", cells(app)[mid()] not in BLUE, w)
            w.focus(); await p.pause(0.4)
            check(f"{MODE}: {kind.__name__} aktiv blau", cells(app)[mid()] in BLUE, (w, cells(app)[mid()]))
            one_place(app, kind.__name__)
        await p.press("f4"); await p.pause(0.4)
        one_place(app, "Menü")
        await p.press("escape"); await p.pause(0.2)
        app.push_screen(Dialog("Titel", "Text", ok="Ja")); await p.pause(0.4)
        one_place(app, "Dialog")
        await p.press("escape"); await p.pause(0.2)
        await p.press("f6"); await p.pause(0.8)
        one_place(app, "Einstellungen")
        app.push_screen(HelpScreen()); await p.pause(0.8)
        one_place(app, "Hilfe")
        check(f"{MODE}: Hilfe beginnt mit der Einleitung", app.screen.query_one("#help-body").scroll_y == 0)


asyncio.run(run())
finish()
