#!/usr/bin/env python3
"""Start ohne Browser: NiCo Terminal im selben Fenster (Martin 2026-12-25,
manifest „Ohne Browser“, Schritt 7 von NiCo Terminal).

Geprüft wird:
  1. browser.possible: ohne grafische Sitzung nein (Textkonsole,
     SSH ohne Anzeige); mit DISPLAY/WAYLAND_DISPLAY und gefundenem Browser
     ja, ohne gefundenen nein; $BROWSER gesetzt gilt als ja.
     xdg-open allein ist kein Browser: ohne Programm für Webadressen
     öffnete KDE stattdessen Kate (Martin, 2026-12-30)
  2. main(): kein Browser und in einem Terminal → NiCo Terminal statt
     Server (mit Hinweis in der gewählten Sprache, der stehen bleibt, bis
     eine Taste gedrückt ist)
  3. kein Browser, aber nicht im Terminal (Startmenü) → NiCo Terminal in
     einem Terminalfenster, kein Server; ohne grafische Sitzung (Dienst)
     und mit Browser → wie bisher
  4. open_terminal: erstes vorhandenes Terminalprogramm, die Umgebung reist
     mit; keins da → Desktop-Meldung. open_url nimmt denselben Weg
Gestartet wird nichts – Terminal und Server sind ersetzt.

Lauf: nix-shell shell.nix --run "python testing/routes/test_main_nobrowser.py"
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(json.dumps({"language": "de"}))

from nico import main as M  # noqa: E402
from nico import browser as B, instance  # noqa: E402

fails = []


def check(label, ok, got=None):
    print(f"  {'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"  (war: {got!r})"))
    if not ok:
        fails.append(label)


print("1. Ist ein Browser möglich?")
orig_get, orig_handler, orig_known = webbrowser.get, B._handler, B._known
B._handler = lambda: True
webbrowser.get = lambda *a: object()
check("Textkonsole / SSH ohne Anzeige → nein", B.possible({}) is False)
check("X11 mit Browser → ja", B.possible({"DISPLAY": ":0"}) is True)
check("Wayland mit Browser → ja", B.possible({"WAYLAND_DISPLAY": "wayland-0"}) is True)
check("$BROWSER gesetzt → ja, auch ohne Anzeige", B.possible({"BROWSER": "w3m"}) is True)

B._handler, B._known = lambda: False, lambda: None
check("xdg-open da, aber kein Programm für Webadressen → nein", B.possible({"DISPLAY": ":0"}) is False)
B._known = lambda: "/bin/firefox"
check("… aber ein bekannter Browser installiert → ja", B.possible({"DISPLAY": ":0"}) is True)
B._handler, B._known = lambda: None, lambda: None
check("nicht feststellbar (kein xdg-mime) → ja wie bisher", B.possible({"DISPLAY": ":0"}) is True)


def none(*a):
    raise webbrowser.Error("none")


webbrowser.get = none
check("grafisch, aber kein Browser gefunden → nein", B.possible({"DISPLAY": ":0"}) is False)
webbrowser.get, B._handler, B._known = orig_get, orig_handler, orig_known


class Started(Exception):
    pass


def run_main(browser: bool, tty: bool, graphical: bool = True) -> tuple[str, str]:
    """main() up to the decision: 'terminal' or 'server' (the normal start
    reached its port choice)."""
    B.possible = lambda env=None: browser
    B.graphical = lambda env=None: graphical
    B.open_terminal = lambda: windows.append(1) or True
    M._in_terminal = lambda: tty
    M._restart_port = lambda: None
    M._wait_key = lambda: waited.append(1)
    instance.read = lambda: None
    import nico.terminal.__main__ as term

    def fake_term():
        raise Started("terminal")
    term.main = fake_term

    def fake_port(_p):
        raise Started("server")
    M._is_port_free = fake_port
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            M.main()
    except Started as e:
        return str(e), out.getvalue()
    return "nichts", out.getvalue()


windows: list = []
waited: list = []
print("\n2./3. Entscheidung beim Start")
real = (B.possible, B.graphical, B.open_terminal, M._in_terminal, M._restart_port, M._is_port_free, instance.read)
de = json.loads((ROOT / "nico/static/lang/de.json").read_text(encoding="utf-8"))
what, out = run_main(browser=False, tty=True)
check("kein Browser, im Terminal → NiCo Terminal", what == "terminal", what)
check("mit Hinweis in der gewählten Sprache", de["term.mainNoBrowser"] in out, out)
check("wartet auf eine Taste, bevor das Terminal übernimmt",
      waited == [1] and de["term.mainPressKey"] in out, (waited, out))
what, _ = run_main(browser=False, tty=False)
check("kein Browser, aus dem Startmenü → Terminalfenster statt Server",
      what == "nichts" and windows == [1], (what, windows))
what, _ = run_main(browser=False, tty=False, graphical=False)
check("weder Browser noch grafische Sitzung → wie bisher", what == "server" and windows == [1], what)
what, _ = run_main(browser=True, tty=True)
check("Browser möglich → wie bisher", what == "server", what)
B.possible, B.graphical, B.open_terminal, M._in_terminal, M._restart_port, M._is_port_free, instance.read = real

print("\n4. Terminalfenster")
import shlex  # noqa: E402
started, notes = [], []
B.subprocess = type("S", (), {"Popen": staticmethod(lambda cmd, **k: started.append(cmd)), "DEVNULL": -3})
B._message = notes.append
found = {"gnome-terminal", "xfce4-terminal"}
B.shutil = type("W", (), {"which": staticmethod(lambda n: f"/bin/{n}" if n in found else None)})
os.environ["NICO_MKPASSWD"] = "/nix/store/x y/mkpasswd"
check("erstes vorhandenes Programm", B.open_terminal() and started[0][:3] == ["gnome-terminal", "--", "env"], started)
check("Umgebung reist mit, startet nico.terminal", "NICO_MKPASSWD=/nix/store/x y/mkpasswd" in started[0]
      and started[0][-3:] == [sys.executable, "-m", "nico.terminal"], started)
found.discard("gnome-terminal")
B.open_terminal()
check("xfce4-terminal: ein Text, richtig maskiert", started[1][:2] == ["xfce4-terminal", "-e"]
      and shlex.split(started[1][2])[-2:] == ["-m", "nico.terminal"]
      and "NICO_MKPASSWD=/nix/store/x y/mkpasswd" in shlex.split(started[1][2]), started[1:])
found.clear()
check("kein Terminalprogramm: Meldung", B.open_terminal() is False and notes == ["start.noBrowserNoTerminal"], notes)
opened = []
webbrowser.open = lambda u: opened.append(u) or True
os.environ.pop("BROWSER", None)
os.environ["DISPLAY"] = ":0"
B.possible = lambda env=None: False
B.open_terminal = lambda: windows.append(2) or True
B.open_url("http://127.0.0.1:1/")
check("open_url ohne Browser: Terminal, xdg-open bleibt außen vor", opened == [] and windows[-1] == 2, opened)
B.possible, B._handler = (lambda env=None: True), (lambda: True)
B.open_url("http://127.0.0.1:1/")
check("open_url mit Browser: wie bisher", opened == ["http://127.0.0.1:1/"], opened)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
