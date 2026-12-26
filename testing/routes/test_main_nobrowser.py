#!/usr/bin/env python3
"""Start ohne Browser: NiCo Terminal im selben Fenster (Martin 2026-12-25,
manifest „Ohne Browser“, Schritt 7 von NiCo Terminal).

Geprüft wird:
  1. main._browser_possible: ohne grafische Sitzung nein (Textkonsole,
     SSH ohne Anzeige); mit DISPLAY/WAYLAND_DISPLAY und gefundenem Browser
     ja, ohne gefundenen nein; $BROWSER gesetzt gilt als ja
  2. main(): kein Browser und in einem Terminal → NiCo Terminal statt
     Server (mit Hinweis in der gewählten Sprache, der stehen bleibt, bis
     eine Taste gedrückt ist)
  3. kein Browser, aber nicht im Terminal (Startmenü) → wie bisher;
     Browser möglich → wie bisher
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
from nico import instance  # noqa: E402

fails = []


def check(label, ok, got=None):
    print(f"  {'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"  (war: {got!r})"))
    if not ok:
        fails.append(label)


print("1. Ist ein Browser möglich?")
orig_get = webbrowser.get
webbrowser.get = lambda *a: object()
check("Textkonsole / SSH ohne Anzeige → nein", M._browser_possible({}) is False)
check("X11 mit Browser → ja", M._browser_possible({"DISPLAY": ":0"}) is True)
check("Wayland mit Browser → ja", M._browser_possible({"WAYLAND_DISPLAY": "wayland-0"}) is True)
check("$BROWSER gesetzt → ja, auch ohne Anzeige", M._browser_possible({"BROWSER": "w3m"}) is True)


def none(*a):
    raise webbrowser.Error("none")


webbrowser.get = none
check("grafisch, aber kein Browser gefunden → nein", M._browser_possible({"DISPLAY": ":0"}) is False)
webbrowser.get = orig_get


class Started(Exception):
    pass


def run_main(browser: bool, tty: bool) -> tuple[str, str]:
    """main() up to the decision: 'terminal' or 'server' (the normal start
    reached its port choice)."""
    M._browser_possible = lambda env=None: browser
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


waited: list = []
print("\n2./3. Entscheidung beim Start")
real = (M._browser_possible, M._in_terminal, M._restart_port, M._is_port_free, instance.read)
de = json.loads((ROOT / "nico/static/lang/de.json").read_text(encoding="utf-8"))
what, out = run_main(browser=False, tty=True)
check("kein Browser, im Terminal → NiCo Terminal", what == "terminal", what)
check("mit Hinweis in der gewählten Sprache", de["term.mainNoBrowser"] in out, out)
check("wartet auf eine Taste, bevor das Terminal übernimmt",
      waited == [1] and de["term.mainPressKey"] in out, (waited, out))
what, _ = run_main(browser=False, tty=False)
check("kein Browser, aus dem Startmenü → wie bisher", what == "server", what)
what, _ = run_main(browser=True, tty=True)
check("Browser möglich → wie bisher", what == "server", what)
M._browser_possible, M._in_terminal, M._restart_port, M._is_port_free, instance.read = real

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
