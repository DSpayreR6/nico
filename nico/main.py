"""
Entry point for the `nico` CLI command.
Starts the local Flask server and opens the browser automatically.
Analogous to Duplicati: no persistent daemon, runs on demand.

Port strategy:
  1. If preferred port is free → use it.
  2. If preferred port is busy and NiCo is already running there → just open browser.
  3. If preferred port is busy with something else → find the next free port.
"""

import os
import socket
import threading
import time
import urllib.request
import urllib.error
import webbrowser
from pathlib import Path
import html
import json

from nico import config_manager
from nico.server import create_app
from nico.version import get_revision, get_version

PREFERRED_PORT = 8421
HOST = "127.0.0.1"


def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((HOST, port)) != 0


def _nico_already_running(port: int) -> bool:
    """Check if a NiCo instance is already listening on this port."""
    try:
        with urllib.request.urlopen(
            f"http://{HOST}:{port}/api/status", timeout=1
        ) as resp:
            return resp.status == 200
    except Exception:
        return False


def _find_free_port(start: int) -> int:
    port = start
    while not _is_port_free(port):
        port += 1
    return port


def _open_browser(port: int):
    time.sleep(0.9)
    webbrowser.open(f"http://{HOST}:{port}")


def _get_csrf_token(port: int) -> str | None:
    """Fetch the CSRF token from the running NiCo instance's HTML page."""
    import re as _re
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/", timeout=2) as resp:
            html = resp.read().decode("utf-8")
        m = _re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
        return m.group(1) if m else None
    except Exception:
        return None


def _shutdown_running_instance(port: int) -> bool:
    """Send shutdown request to a running NiCo instance. Returns True if successful."""
    token = _get_csrf_token(port)
    if not token:
        return False
    try:
        req = urllib.request.Request(
            f"http://{HOST}:{port}/api/shutdown",
            data=b"",
            method="POST",
            headers={"X-CSRF-Token": token},
        )
        with urllib.request.urlopen(req, timeout=2):
            pass
        return True
    except Exception:
        return False


def _load_theme_css() -> str:
    import tomllib
    from pathlib import Path
    from nico import config_manager
    themes_dir = Path(__file__).parent / "static" / "themes"
    default = "catppuccin-mocha"
    theme = config_manager.get_app_settings().get("theme", default)
    toml_path = themes_dir / theme / "theme.toml"
    if not toml_path.exists():
        toml_path = themes_dir / default / "theme.toml"
    try:
        with open(toml_path, "rb") as f:  # outside-config
            data = tomllib.load(f)
        css_vars = "\n".join(f"  --{k}: {v};" for k, v in data.get("vars", {}).items())
        return f":root {{\n{css_vars}\n}}"
    except Exception:
        return ""


def _instance_label(version: str, revision: str) -> str:
    return f"{version or '?'} ({revision or '?'})"


def _version_note(running: tuple, started: tuple, lang: str) -> str:
    """Warning for the page below when the running NiCo is not the started one.

    A second start ends on this page, so whoever just fetched a new version
    keeps working with the old one and nothing says so. Empty when both match
    or when this copy cannot say what it is. The trailing + only marks a
    changed working tree.
    """
    run_v, run_r = running
    own_v, own_r = started
    if not own_v or (run_v, (run_r or "").rstrip("+")) == (own_v, (own_r or "").rstrip("+")):
        return ""
    lang_dir = Path(__file__).resolve().parent / "static" / "lang"
    for name in (lang, "en"):
        try:
            text = json.loads((lang_dir / f"{name}.json").read_text(encoding="utf-8"))[  # outside-config
                "running.versionDiffers"]
            break
        except (OSError, ValueError, KeyError):
            text = ""
    if not text:
        return ""
    text = text.replace("{0}", _instance_label(run_v, run_r)).replace(
        "{1}", _instance_label(own_v, own_r))
    return f'<p id="version-note">{html.escape(text)}</p>'


def _running_identity(port: int) -> tuple:
    """(version, revision) of the instance on `port`; empty strings if unknown."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/status", timeout=1) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return "", ""
    return str(data.get("version") or ""), str(data.get("revision") or "")


# The page a second start ends on. Its texts were German sentences in the
# source and appeared like that in every language (revision 2026-11-10, B48);
# they now come from the language files, like the version note above.
_RUNNING_KEYS = {
    "T_INTRO":      "running.intro",
    "T_OPEN":       "running.open",
    "T_RESTART":    "running.restart",
    "T_RESTARTING": "running.restarting",
    "T_STOPPING":   "running.stopping",
    "T_WAITING":    "running.waiting",
    "T_TIMEOUT":    "running.timeout",
}
# Placeholders that sit in the script and need a JavaScript string literal.
_RUNNING_JS = ("T_RESTARTING", "T_STOPPING", "T_WAITING", "T_TIMEOUT")

_RUNNING_HTML = """<!DOCTYPE html>
<html lang="T_LANG">
<head>
  <meta charset="utf-8">
  <title>NiCo</title>
  <style>
THEME_CSS
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: var(--sans, sans-serif);
      background: var(--bg);
      color: var(--text);
      display: flex;
      justify-content: center;
      align-items: center;
      height: 100vh;
    }
    .card {
      background: var(--bg-card, var(--surface0));
      border: 1px solid var(--border, var(--surface1));
      border-radius: 10px;
      padding: 2rem 2.5rem;
      text-align: center;
      max-width: 420px;
      width: 90%;
    }
    .logo { font-size: 2rem; font-weight: 700; color: var(--accent); margin-bottom: 0.25rem; }
    h2 { font-size: 1rem; font-weight: 400; color: var(--text2, var(--subtext1)); margin-bottom: 1.25rem; }
    p { color: var(--text2, var(--subtext1)); line-height: 1.6; margin-bottom: 1.75rem; }
    .buttons { display: flex; gap: 0.75rem; justify-content: center; flex-wrap: wrap; }
    button {
      padding: 0.55rem 1.5rem;
      background: var(--accent);
      border: none;
      border-radius: 5px;
      color: var(--bg);
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
      transition: opacity .15s;
    }
    /* Opening the running instance is the harmless default, restarting kills it */
    #btn-open    { background: var(--green); }
    #btn-restart { background: var(--red); }
    button:hover { opacity: 0.85; }
    button:disabled { opacity: 0.45; cursor: default; }
    #version-note { color: var(--yellow); font-weight: 600; }
    #msg { margin-top: 1rem; font-size: 0.82rem; color: var(--text-muted, var(--overlay0)); min-height: 1.2em; }
  </style>
</head>
<body>
  <div class="card">
    <div class="logo">NiCo</div>
    <h2>NixOS Configurator</h2>
    <p>T_INTRO</p>
    VERSION_NOTE
    <div class="buttons">
      <button id="btn-open" onclick="openRunning()">T_OPEN</button>
      <button id="btn-restart" onclick="doRestart()">T_RESTART</button>
    </div>
    <div id="msg"></div>
  </div>
  <script>
    function openRunning() {
      window.location.href = 'http://127.0.0.1:PREF_PORT/';
    }
    async function doRestart() {
      const btn = document.getElementById('btn-restart');
      const msg = document.getElementById('msg');
      document.getElementById('btn-open').disabled = true;
      btn.disabled = true;
      btn.textContent = T_RESTARTING;
      msg.textContent = T_STOPPING;
      try { await fetch('http://127.0.0.1:MINI_PORT/restart', {method:'POST', headers:{'X-Restart-Token':'RESTART_TOKEN'}}); } catch {}
      msg.textContent = T_WAITING;
      for (let i = 0; i < 60; i++) {
        await new Promise(r => setTimeout(r, 300));
        try {
          const r = await fetch('http://127.0.0.1:MINI_PORT/status', {cache:'no-store'});
          const j = await r.json();
          if (j.running) { window.location.href = 'http://127.0.0.1:PREF_PORT/'; return; }
        } catch {}
      }
      msg.textContent = T_TIMEOUT;
    }
  </script>
</body>
</html>"""


def _running_texts(lang: str) -> dict:
    """The texts of the already-running page in `lang`, English as fallback."""
    lang_dir = Path(__file__).resolve().parent / "static" / "lang"
    texts: dict = {}
    for name in ("en", lang):                       # later wins
        try:
            data = json.loads((lang_dir / f"{name}.json").read_text(encoding="utf-8"))  # outside-config
        except (OSError, ValueError):
            continue
        for key in _RUNNING_KEYS.values():
            if isinstance(data.get(key), str) and data[key] and data[key] != "__TODO__":
                texts[key] = data[key]
    return texts


def _running_page(lang: str, *, theme_css: str, note: str, mini_port: int,
                  preferred_port: int, restart_token: str) -> str:
    texts = _running_texts(lang)
    page = _RUNNING_HTML.replace("T_LANG", html.escape(lang if lang.isalpha() else "en"))
    # Longest placeholder first: T_RESTART is a prefix of T_RESTARTING.
    for placeholder in sorted(_RUNNING_KEYS, key=len, reverse=True):
        text = texts.get(_RUNNING_KEYS[placeholder], "")
        page = page.replace(placeholder,
                            json.dumps(text) if placeholder in _RUNNING_JS
                            else html.escape(text).replace("\n", "<br>"))
    return (page
            .replace("THEME_CSS", theme_css)
            .replace("VERSION_NOTE", note)
            .replace("MINI_PORT", str(mini_port))
            .replace("PREF_PORT", str(preferred_port))
            .replace("RESTART_TOKEN", restart_token))


def _serve_already_running_page(preferred_port: int) -> None:
    """Open a browser page offering restart when NiCo is already running."""
    import http.server
    import secrets

    mini_port = _find_free_port(preferred_port + 1)
    theme_css = _load_theme_css()
    # Restart requires this token; it is embedded in the page, which is only
    # served to requests with a local Host header (DNS-rebinding guard).
    restart_token = secrets.token_hex(16)

    lang = str(config_manager.get_app_settings().get("language") or "en")
    note = _version_note(_running_identity(preferred_port), (get_version(), get_revision()), lang)
    page = _running_page(lang, theme_css=theme_css, note=note, mini_port=mini_port,
                         preferred_port=preferred_port, restart_token=restart_token)

    class _Handler(http.server.BaseHTTPRequestHandler):
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("127.0.0.1", "localhost")

        def do_GET(self):
            if not self._host_ok():
                self._reply(403, "application/json", b'{"error":"forbidden"}')
                return
            if self.path == "/status":
                running = False
                try:
                    with urllib.request.urlopen(
                        f"http://{HOST}:{preferred_port}/api/status", timeout=1
                    ) as r:
                        running = r.status == 200
                except Exception:
                    pass
                body = f'{{"running":{str(running).lower()}}}'.encode()
                self._reply(200, "application/json", body)
            else:
                self._reply(200, "text/html; charset=utf-8", page.encode())

        def do_POST(self):
            if not self._host_ok():
                self._reply(403, "application/json", b'{"error":"forbidden"}')
                return
            if self.path == "/restart":
                if self.headers.get("X-Restart-Token", "") != restart_token:
                    self._reply(403, "application/json", b'{"error":"forbidden"}')
                    return
                _shutdown_running_instance(preferred_port)
                for _ in range(50):
                    time.sleep(0.1)
                    if _is_port_free(preferred_port):
                        break

                def _start_flask():
                    print(f"Server running at http://{HOST}:{preferred_port}")
                    print("Beenden mit Ctrl+C.")
                    create_app().run(host=HOST, port=preferred_port, debug=False)

                threading.Thread(target=_start_flask, daemon=False).start()
                self._reply(200, "application/json", b'{"ok":true}')

        def _reply(self, code, ctype, body):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer((HOST, mini_port), _Handler)
    threading.Thread(
        target=lambda: (time.sleep(30), srv.shutdown()), daemon=True
    ).start()
    webbrowser.open(f"http://{HOST}:{mini_port}/")
    srv.serve_forever()


def _restart_port() -> int | None:
    """Started by a restart from the interface (nico/restart.py): the port of
    the NiCo that is exiting, once it is free – up to 10 s. None for a normal
    start, or when the old one did not let go of the port in time; the normal
    start then picks a port and opens a browser as always."""
    from nico.restart import ENV_PORT
    raw = os.environ.pop(ENV_PORT, "")
    if not raw.isdigit():
        return None
    port = int(raw)
    for _ in range(100):
        if _is_port_free(port):
            return port
        time.sleep(0.1)
    return None


def _announce(port: int) -> None:
    """Tell NiCo Tray (the tray satellite) where this NiCo runs
    (nico/instance.py). Removed on a normal end; quit and restart end with
    os._exit and remove it themselves (server.py)."""
    import atexit
    from nico import instance
    instance.write(port, get_version())
    atexit.register(instance.remove)


def _browser_possible(env=None) -> bool:
    """Can a browser window open here? Not without a graphical session (a
    text console, SSH without a display) - then webbrowser.open would at
    best start a text browser in this window. $BROWSER set by the user is
    taken as a yes: it is their choice."""
    env = os.environ if env is None else env
    if env.get("BROWSER"):
        return True
    if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return False
    try:
        webbrowser.get()
    except webbrowser.Error:
        return False
    return True


def _in_terminal() -> bool:
    """Started in a terminal window or console (not from the start menu):
    NiCo Terminal can take over this window."""
    import sys
    return sys.stdin.isatty() and sys.stdout.isatty()


def _start_terminal() -> None:
    """No browser, but a terminal (Martin, 2026-12-25, manifest „Ohne
    Browser“): NiCo Terminal in the same window instead of an address
    nobody can open. From the start menu without a browser NiCo stays as
    before (a desktop message is for later, 80/20)."""
    from nico.terminal import __main__ as term, lang
    texts = lang.load(lang.choose())
    print(texts["term.mainNoBrowser"])
    # Stays until a key is pressed (Martin 2026-12-26): the screen switches
    # to NiCo Terminal at once, the line would otherwise flash by unread.
    print(texts["term.mainPressKey"], end="", flush=True)
    _wait_key()
    print()
    raise SystemExit(term.main())


def _wait_key() -> None:
    """One key, any key - without Enter where the terminal allows it."""
    import sys
    try:
        import termios
        import tty
    except ImportError:
        termios = None
    try:
        if termios is None:
            raise OSError
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except (OSError, ValueError) + ((termios.error,) if termios else ()):
        try:
            input()
        except EOFError:
            pass


def main():
    print("NiCo – NixOS Configurator")

    port = _restart_port()
    if port is not None:
        # The open tab reloads itself; no second browser tab.
        print(f"Server running at http://{HOST}:{port}")
        print("Beenden mit Ctrl+C.")
        _announce(port)
        create_app().run(host=HOST, port=port, debug=False)
        return

    # Browser or NiCo Terminal, never both (Martin, 2026-12-25): while NiCo
    # Terminal runs, no browser NiCo starts - it may use any port, so the
    # announcement says it, not 8421.
    from nico import instance
    running = instance.read()
    if running and running.get("ui") == "terminal":
        print("NiCo Terminal läuft bereits (Port %d). Browser und Terminal "
              "gleichzeitig gibt es nicht – NiCo Terminal mit F10 beenden "
              "und NiCo dann neu starten." % running["port"])
        return

    if not _browser_possible() and _in_terminal():
        _start_terminal()

    if _is_port_free(PREFERRED_PORT):
        port = PREFERRED_PORT
    elif _nico_already_running(PREFERRED_PORT):
        _serve_already_running_page(PREFERRED_PORT)
        return
    else:
        port = _find_free_port(PREFERRED_PORT + 1)
        print(f"Port {PREFERRED_PORT} belegt, verwende Port {port}.")

    # A fresh start opens the own config, not the one used last (Martin,
    # 2026-12-25). Not for a restart (above) and not while another NiCo
    # runs (it would change the config under that instance).
    from . import config_manager
    if config_manager.open_own_at_start():
        print("Eigene Config geöffnet.")

    print(f"Server running at http://{HOST}:{port}")
    print("Beenden mit Ctrl+C.")

    t = threading.Thread(target=_open_browser, args=(port,), daemon=True)
    t.start()

    app = create_app()
    _announce(port)
    app.run(host=HOST, port=port, debug=False)


if __name__ == "__main__":
    main()
