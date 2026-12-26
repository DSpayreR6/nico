"""Start of NiCo Terminal: `nico-terminal` (python -m nico.terminal).

Browser or NiCo Terminal, never both (Martin, 2026-12-25). A browser NiCo
that runs already is ended after asking; then NiCo Terminal starts its own
NiCo server (runtime.Server) and ends it on quit. The messages here come
before the interface, in its language (lang.py).
"""
from __future__ import annotations

import sys

from . import lang, runtime

T = lang.load(lang.choose())
_WHY = {"ERR_TRAY_UNSAVED": "term.mainUnsaved", "ERR_STILL_RUNNING": "term.mainStillRunning",
        "ERR_NO_TOKEN": "term.mainNoAnswer", "ERR_SHUTDOWN": "term.mainNoAnswer"}
# A yes in any of the seven languages (the hint shows the one of this one)
_YES = ("j", "ja", "y", "yes", "s", "si", "sí", "o", "oui", "д", "да", "はい", "是")


def _ask(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        return input(f"{question} {T['term.mainYesNo']} ").strip().lower() in _YES
    except EOFError:
        return False


def main() -> int:
    info = runtime.running()
    if info and info["ui"] == "terminal":
        print(T["term.mainRunning"].replace("{0}", str(info["port"])))
        return 1
    if info:
        print(T["term.mainInBrowser"].replace("{0}", str(info["port"])))
        if not _ask(T["term.mainTakeOver"]):
            return 1
        err = runtime.take_over(info)
        if err:
            print(T[_WHY[err]] if err in _WHY else T["term.mainBusy"].replace("{0}", err))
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
