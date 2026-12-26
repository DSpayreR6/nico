"""Test: NiCo Terminal, Texteditor wie im Web (sidebar.js _showRawView,
_saveRawFile): eine Datei ohne Panel ist im Terminal bearbeitbar; die
NiCo-Kopfzeile steht darüber und bleibt; F2 schreibt mit dem Stand, aus
dem gelesen wurde; von außen geändert → Abbrechen / Verwerfen /
Überschreiben; Dateiwechsel speichert vorher; hardware-configuration.nix
fragt; ein Syntaxfehler behoben gibt das Formular zurück.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402
from textual.widgets import TextArea  # noqa: E402

print("6t. Texteditor")
(CFG / "modules").mkdir(exist_ok=True)
MOD = CFG / "modules" / "extra.nix"
MOD.write_text("{ ... }: {\n  # nur ein Modul\n}\n", encoding="utf-8")
HW = CFG / "hardware-configuration.nix"
HW.write_text("{ ... }: {\n  # hw\n}\n", encoding="utf-8")


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        app._load_files()
        app._open_file("modules/extra.nix"); await p.pause(0.3)
        ed = app.query_one("#raw-editor", TextArea)
        check("Editor statt Code-Ansicht", app.query_one("#rawbox").display
              and not app.query_one("#codebox").display)
        stamped = MOD.read_text(encoding="utf-8")
        hdr = app.raw["header"]
        # The header is split off when the file has one (as _splitNicoHeader);
        # this plain module has none.
        check("Text vollständig, keine NiCo-Kopfzeile im Editor",
              "nico-version" not in ed.text and "# nur ein Modul" in ed.text
              and ("# nico-version:" in hdr) == ("# nico-version:" in stamped), hdr)
        ed.load_text(ed.text.replace("nur ein Modul", "geändert")); await p.pause(0.2)
        check("geänderter Text: ungespeichert", "ungespeichert" in str(app.query_one("#title").render()))
        await p.press("f2"); await p.pause(0.5)
        text = MOD.read_text(encoding="utf-8")
        check("F2 schreibt, Kopfzeile bleibt", "# geändert" in text and text.startswith(hdr), text[:80])
        check("danach gespeichert", not app._raw_dirty())

        # changed outside: cancel keeps both
        MOD.write_text(text.replace("geändert", "von außen"), encoding="utf-8")
        ed.load_text(ed.text.replace("geändert", "von mir")); await p.pause(0.2)
        await p.press("f2"); await p.pause(0.5)
        check("von außen geändert: Frage", type(app.screen).__name__ == "OutsideText",
              type(app.screen).__name__)
        await p.click("#cancel"); await p.pause(0.3)
        check("Abbrechen: Datei und Text bleiben", "von außen" in MOD.read_text(encoding="utf-8")
              and "von mir" in ed.text)
        await p.press("f2"); await p.pause(0.5)
        await p.click("#overwrite"); await p.pause(0.6)
        check("Überschreiben: mein Text steht", "von mir" in MOD.read_text(encoding="utf-8"))

        MOD.write_text(MOD.read_text(encoding="utf-8").replace("von mir", "wieder außen"),
                       encoding="utf-8")
        ed.load_text(ed.text.replace("von mir", "nochmal ich")); await p.pause(0.2)
        await p.press("f2"); await p.pause(0.5)
        await p.click("#discard"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        check("Verwerfen: Stand der Platte im Editor", "wieder außen" in
              app.query_one("#raw-editor", TextArea).text and not app._raw_dirty())

        # switch saves first (sidebar.js selectFile)
        ed = app.query_one("#raw-editor", TextArea)
        ed.load_text(ed.text.replace("wieder außen", "vor dem Wechsel")); await p.pause(0.2)
        app.run_worker(app._switch_file("hardware-configuration.nix")); await p.pause(0.8)
        check("Wechsel speichert den Text", "vor dem Wechsel" in MOD.read_text(encoding="utf-8"))

        # hardware file asks
        check("… und öffnet die andere Datei", app.current_file == "hardware-configuration.nix")
        ed = app.query_one("#raw-editor", TextArea)
        ed.load_text(ed.text.replace("# hw", "# hw neu")); await p.pause(0.2)
        await p.press("f2"); await p.pause(0.4)
        check("hardware-configuration.nix: Rückfrage", "destabilisieren" in
              " ".join(str(w.render()) for w in app.screen.query("Static")))
        await p.click("#cancel"); await p.pause(0.3)
        check("abgelehnt: nichts geschrieben", "hw neu" not in HW.read_text(encoding="utf-8"))
        await p.press("f2"); await p.pause(0.4)
        await p.click("#ok"); await p.pause(0.6)
        check("bestätigt: geschrieben", "hw neu" in HW.read_text(encoding="utf-8"))

        # configuration.nix in text mode: header above, kept on save
        good = CO.read_text(encoding="utf-8")
        CO.write_text(good.replace("#p#", "#r#", 1), encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.3)
        ed = app.query_one("#raw-editor", TextArea)
        check("Textmodus: Kopfzeile getrennt", "# nico-version:" in app.raw["header"]
              and "nico-version" not in ed.text)
        ed.load_text(ed.text.replace("{\n", "{\n  # Notiz\n", 1)); await p.pause(0.2)
        await p.press("f2"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("Textmodus: gespeichert mit Kopfzeile", "# Notiz" in text and "#r#" in text)
        CO.write_text(good, encoding="utf-8")

        # a syntax error in configuration.nix, fixed in the editor
        good = CO.read_text(encoding="utf-8")
        CO.write_text(good.replace("{\n", "{\n  broken = ;\n", 1), encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.3)
        ed = app.query_one("#raw-editor", TextArea)
        check("Syntaxfehler: Editor, kein Formular", app.form is None and app.raw is not None)
        ed.load_text(ed.text.replace("  broken = ;\n", "", 1)); await p.pause(0.2)
        await p.press("f2"); await p.pause(0.8)
        # sidebar.js _recheckMappable: it stays in text mode, marked #r
        check("behoben und gespeichert: bleibt im Textmodus, #r gesetzt", app.raw is not None
              and "#r#" in CO.read_text(encoding="utf-8").splitlines()[1]
              and "#r#" in app.raw["header"], CO.read_text(encoding="utf-8").splitlines()[1])
        check("… Schalter Panel/Text sichtbar, auf Text", app.query_one("#panel-row").display
              and not app.query_one("#panel-toggle").value)

asyncio.run(run())
finish()
