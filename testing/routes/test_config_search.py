"""Test: „Config durchsuchen“ (Martin, 2026-12-31) – configsearch.py, die
Routen /api/search*, das Suchfenster in NiCo Terminal (F5) und dort die
Suche in der geöffneten Datei (Strg+F, auch in den Textfenstern).

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio

from terminal_env import CO, ApiError, cfg, check, client, finish, tmp  # noqa: F401
from nico import configsearch
from nico.terminal.app import FindBar, NicoTerminal, SearchWindow, T, TextViewer

# ── Testdateien ──────────────────────────────────────────────────────────
(cfg / "modules").mkdir()
(cfg / "scripts").mkdir()
HEAD = "# nico-version: nd#00000000#r\n\n"
AUDIO = cfg / "modules" / "audio.nix"
AUDIO.write_text("{ ... }:\n{\n  services.pipewire.enable = true;\n  services.PipeWire.alsa.enable = true;\n"
                 + "\n" * 60 + "  # x\n  services.pipewire.jack.enable = true;\n}\n", encoding="utf-8")
(cfg / "modules" / "pipe-extra.nix").write_text("{ ... }: { }\n", encoding="utf-8")
(cfg / "modules" / "kopf.nix").write_text(HEAD + "{ ... }: { x = [ \"nico-version\" ]; }\n", encoding="utf-8")
(cfg / "flake.lock").write_text('{ "pipewire": 1 }\n', encoding="utf-8")
(cfg / "scripts" / "sound.sh").write_text("#!/bin/sh\necho eins\npipewire --version\n", encoding="utf-8")
(cfg / "pipe.bin").write_bytes(b"\0\1pipewire")
(cfg / ".versteckt.nix").write_text("pipewire", encoding="utf-8")
(cfg / ".git" / "pipewire.nix").write_text("pipewire", encoding="utf-8")
out = tmp / "aussen.nix"
out.write_text("pipewire", encoding="utf-8")
(cfg / "link.nix").symlink_to(out)

print("1. Suche im Backend")
d = configsearch.search(str(cfg), " PIPE ")
check("Dateiname gefunden", [f["path"] for f in d["names"]] == ["modules/pipe-extra.nix"], d["names"])
check("nur .nix, nichts Verstecktes, kein Link nach außen",
      [f["path"] for f in d["files"]] == ["modules/audio.nix"], d["files"])
rows = d["files"][0]["lines"]
check("Zeilen wie in der Datei", [r["line"] for r in rows] == [3, 4, 66], rows)
check("Treffer durchgezählt", [r["n"] for r in rows] == [0, 1, 2] and d["total"] == 3, rows)
d = configsearch.search(str(cfg), "nico-version")
k = next(f for f in d["files"] if f["path"] == "modules/kopf.nix")
check("Kopfzeile von NiCo zählt mit, wird aber nicht durchsucht",
      [(r["line"], r["n"]) for r in k["lines"]] == [(3, 0)], k)
d = configsearch.search(str(cfg), "pipewire", lock=True)
check("flake.lock nur mit Haken", [f["path"] for f in d["files"]] == ["flake.lock", "modules/audio.nix"], d["files"])
d = configsearch.search(str(cfg), "pipewire", other=True)
check("sonstige Dateien nur mit Haken, zum Lesen", [(f["path"], f["view"]) for f in d["files"]]
      == [("modules/audio.nix", "editor"), ("scripts/sound.sh", "viewer")], d["files"])
check("Binärdatei wird genannt", d["skipped"] == ["pipe.bin"], d["skipped"])
big = cfg / "modules" / "viele.nix"
big.write_text("viele viele\n" * 700, encoding="utf-8")
d = configsearch.search(str(cfg), "viele")
check("Liste endet bei 500, die Summe nicht", d["truncated"] and d["total"] == 1400
      and len(d["files"][0]["lines"]) == 500, (d["truncated"], d["total"]))
big.write_text("a" * 900 + "nadel" + "b" * 900, encoding="utf-8")
row = configsearch.search(str(cfg), "nadel")["files"][0]["lines"][0]
check("lange Zeile gekürzt, Treffer drin", len(row["text"]) <= 200 and "nadel" in row["text"], row)
big.unlink()

print("2. Routen")
check("noch keine Suche", client.get("/api/search/last") == {"q": "", "lock": False, "other": False})
check("leerer Begriff", client.request("GET", "/api/search?q=%20").get("error") == "ERR_NO_QUERY")
client.search("pipewire", {"lock": False, "other": True})
check("letzte Suche gemerkt", client.get("/api/search/last") == {"q": "pipewire", "lock": False, "other": True})
get = lambda p: client.request("GET", "/api/search/file?path=" + p)  # noqa: E731
check("Skript lesen", get("scripts/sound.sh").get("content", "").startswith("#!/bin/sh"))
for bad in ("../aussen.nix", "link.nix", ".git/config", "pipe.bin", ""):
    check(f"nicht lesbar: {bad or '(leer)'}", get(bad).get("error") == "ERR_FILE_NOT_FOUND", get(bad))

print("3. NiCo Terminal")
real = client.request
client.request = lambda m, path, body=None, timeout=60: (
    {"status": "none"} if path.startswith("/api/symlink/status") else real(m, path, body, timeout))


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(170, 50)) as p:
        async def until(cond, secs=5.0):
            for _ in range(int(secs / 0.05)):
                if cond():
                    return True
                await p.pause(0.05)
            return False
        await p.pause(1.0)
        bar = app.m("FindBar", FindBar)
        check("Suchleiste anfangs zu", not bar.display)
        check("im Tools-Menü", any(o == "search" for o, _l in app._tools_items()))

        # Strg+F in der Vorschau des Formulars
        await p.press("ctrl+f"); await p.pause(0.3)
        check("Strg+F öffnet, Cursor im Feld", bar.display and app.focused is bar.query_one("Input"))
        await p.press(*"nico"); await p.pause(0.4)
        n = len(bar.spans)
        check("Treffer in der Vorschau", n > 1 and bar.idx == 0, (n, bar.idx))
        await p.press("enter"); await p.pause(0.1)
        check("Enter: nächster", bar.idx == 1, bar.idx)
        await p.press("up", "up"); await p.pause(0.1)
        check("↑ über den Anfang: letzter", bar.idx == n - 1, bar.idx)
        await p.press("escape"); await p.pause(0.2)
        check("Esc schließt nur die Leiste", not bar.display and app.pane == "right")

        # Suchfenster: gemerkte Suche, Treffer öffnen
        app._menu_choice("search"); await until(lambda: isinstance(app.screen, SearchWindow))
        scr = app.screen
        await until(lambda: scr.picks)
        check("letzte Suche steht noch da", scr.query_one("#sw-q").value == "pipewire"
              and scr.query_one("#sw-on-other").value)
        hits = scr.query_one("#sw-hits")
        text = [str(hits.get_option_at_index(i).prompt) for i in range(hits.option_count)]
        check("Zeilennummer in der Liste", any("66" in t and "jack" in t for t in text), text)
        i = next(i for i, t in enumerate(text) if "jack" in t)
        hits.highlighted = i
        await p.press("enter")
        check("Datei geht auf", await until(lambda: app.current_file == "modules/audio.nix" and bar.display))
        await until(lambda: bar.idx == 2)
        check("Begriff übergeben, richtiger Treffer", (bar.q, bar.idx, len(bar.spans)) == ("pipewire", 2, 3),
              (bar.q, bar.idx, len(bar.spans)))
        ed = app.m("#raw-editor") if app.raw is not None else None
        if ed is not None:
            check("im Text markiert", ed.selected_text.lower() == "pipewire", ed.selected_text)
            await p.pause(0.3)
            top, row = ed.scroll_offset.y, ed.selection.start[0]
            check("Treffer ist zu sehen", top <= row < top + ed.scrollable_content_region.height,
                  (top, row, ed.scrollable_content_region.height))
        check("nichts geändert", not app._raw_dirty())
        while not app._on_main():             # Dateityp-Frage der untypisierten Datei
            app.screen.dismiss(None); await p.pause(0.2)

        # Wieder öffnen: dieselbe Zeile; sonstige Datei nur zum Lesen
        app._menu_choice("search"); await until(lambda: isinstance(app.screen, SearchWindow) and app.screen.picks)
        scr = app.screen
        hits = scr.query_one("#sw-hits")
        check("steht wieder auf dem letzten Treffer", hits.highlighted == i, hits.highlighted)
        hits.highlighted = hits.option_count - 1
        await p.press("enter")
        check("Skript im Lesefenster", await until(lambda: isinstance(app.screen, TextViewer)))
        await until(lambda: app.screen.query_one(FindBar).spans)
        tv = app.screen.query_one("#tv-text")
        check("am Treffer", tv.selected_text == "pipewire" and tv.selection.start[0] == 2, tv.selection)
        await p.press("escape"); await p.pause(0.2)
        check("Esc schließt erst die Suche", isinstance(app.screen, TextViewer))
        await p.press("ctrl+f"); await p.pause(0.2)
        check("Strg+F auch im Lesefenster", app.screen.query_one(FindBar).display)
        await p.press("escape", "escape"); await p.pause(0.3)
        check("dann das Fenster, die Liste ist noch da", app.screen is scr)
        await p.press("escape"); await p.pause(0.2)

        # Text ändern bei offener Suche: der Cursor bleibt beim Tippen
        if app.raw is not None:
            await p.press("ctrl+f"); await p.pause(0.2)
            ed.focus(); ed.move_cursor((0, 0)); await p.pause(0.1)
            await p.press("x"); await p.pause(0.2)
            check("Tippen lässt den Cursor in Ruhe", ed.cursor_location == (0, 1), ed.cursor_location)
            ed.load_text(app.raw["orig"])

        # Zeilennummern wie in der Datei (Martin, 2026-12-31); Leerzeile
        # hinter dem Kopf bleibt; „Öffnen“ nach einem Rebuild-Fehler trifft.
        NR = cfg / "modules" / "nummern.nix"
        NR.write_text(HEAD + "{ ... }: {\n" + "  # x\n" * 70 + "  ziel = 1;\n}\n", encoding="utf-8")
        zeile = NR.read_text(encoding="utf-8").split("\n").index("  ziel = 1;") + 1
        await app._reveal("modules/nummern.nix", zeile); await p.pause(0.4)
        ed = app.m("#raw-editor")
        row = ed.cursor_location[0]
        check("Öffnen an einer Zeile: genau die Zeile", ed.document.get_line(row) == "  ziel = 1;",
              ed.document.get_line(row))
        check("Zeilennummer wie in der Datei", row + ed.line_number_start == zeile,
              (row, ed.line_number_start, zeile))
        check("und zu sehen", ed.scroll_offset.y <= row < ed.scroll_offset.y + ed.scrollable_content_region.height)
        check("Kopfzeile mit Nummer 1", str(app.m("#raw-header").render()).lstrip().startswith("1  # nico-version"),
              str(app.m("#raw-header").render())[:40])
        ed.load_text(ed.text.replace("ziel = 1", "ziel = 2")); await p.pause(0.1)
        await p.press("f2"); await p.pause(0.6)
        neu = NR.read_text(encoding="utf-8").split("\n")
        check("Speichern lässt die Leerzeile stehen", neu[1] == "" and neu[zeile - 1] == "  ziel = 2;", neu[:3])

    # Schmal wie eine Textkonsole
    app = NicoTerminal(client)
    async with app.run_test(size=(80, 25)) as p:
        await p.pause(1.0)
        app._menu_choice("search"); await p.pause(0.8)
        scr = app.screen
        check("80×25: Liste und Schließen sichtbar", scr.query_one("#sw-hits").size.height >= 3
              and scr.query_one("#sw-close").region.bottom <= 25
              and scr.query_one("#sw-go").region.right <= 80,
              (scr.query_one("#sw-hits").size, scr.query_one("#sw-close").region))
        await p.press("escape"); await p.press("ctrl+f"); await p.pause(0.3)
        check("80×25: Strg+F wechselt zur Code-Spalte", app.pane == "right" and app.m("FindBar").display)


asyncio.run(run())
finish()
