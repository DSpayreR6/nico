"""Start of NiCo Terminal: `nico-terminal` (python -m nico.terminal).

Browser or NiCo Terminal, never both (Martin, 2026-12-25). A browser NiCo
that runs already is ended after asking; then NiCo Terminal starts its own
NiCo server (runtime.Server) and ends it on quit. German only for now, like
the interface (all seven languages when NiCo Terminal is finished).
"""
from __future__ import annotations

import sys

from . import runtime

_WHY = {
    "ERR_TRAY_UNSAVED": "Im Browser gibt es ungespeicherte Änderungen – dort speichern "
                        "oder verwerfen, dann NiCo Terminal noch einmal starten.",
    "ERR_STILL_RUNNING": "Der Browser-NiCo hat sich nicht beendet. Bitte dort mit dem "
                         "Ein/Aus-Knopf beenden.",
    "ERR_NO_TOKEN": "Der laufende NiCo antwortet nicht. Bitte dort beenden.",
    "ERR_SHUTDOWN": "Der laufende NiCo antwortet nicht. Bitte dort beenden.",
}


def _ask(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        return input(question + " [j/N] ").strip().lower() in ("j", "ja", "y", "yes")
    except EOFError:
        return False


def main() -> int:
    info = runtime.running()
    if info and info["ui"] == "terminal":
        print("NiCo Terminal läuft bereits (Port %d)." % info["port"])
        return 1
    if info:
        print("NiCo läuft gerade im Browser (Port %d). Browser und Terminal "
              "gleichzeitig gibt es nicht." % info["port"])
        if not _ask("Den laufenden NiCo beenden und hier weitermachen?"):
            return 1
        err = runtime.take_over(info)
        if err:
            print(_WHY.get(err, "Im Browser-NiCo läuft gerade ein Vorgang (etwa ein "
                                "Rebuild) – warten, dann noch einmal. (%s)" % err))
            return 1
    import importlib
    from . import app
    from .client import Client
    server = runtime.Server().start()
    try:
        client, resume = Client(server.port, server.token), None
        while True:
            result = app.NicoTerminal(client, resume=resume).run()
            if not (isinstance(result, tuple) and result[0] == "relang"):
                break
            # Another language: the texts are read at import (app.T, the
            # chapters, the menus) - the module is read anew, the server
            # and its state stay.
            resume = result[1]
            app = importlib.reload(app)
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
