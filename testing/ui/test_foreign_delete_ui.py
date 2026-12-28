"""Browser-Test: „Löschen“ im Fremddatei-Dialog (T19, Martin 2026-12-06).

Der Dialog fragt vor dem Sicherungspunkt nach Dateien, die nicht zur Config
gehören: Aufnehmen, Ausnehmen – und neu Löschen, rot. Vor dem Ausführen
kommt eine Sammelfrage mit rotem Knopf; „Abbrechen“ dort löscht nichts und
lässt den Dialog offen.

Legt in der Wegwerf-Config ein git-Repository an. Port 8851.
"""
import json, os, pathlib, subprocess, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8851))  # run_all.py gives each test its own
settings = json.loads((pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "nico" / "settings.json")
                      .read_text(encoding="utf-8"))
cfg = pathlib.Path(settings["nixos_config_dir"])
for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "start"]):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cfg,
                   check=True, capture_output=True)
(cfg / "foto.jpg").write_text("x", encoding="utf-8")
(cfg / "notiz.txt").write_text("x", encoding="utf-8")

app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1200"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def js(code, *args):
    return d.execute_script(code, *args)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    # Dialogs that may come up at start (hardware, hygiene) are not the subject.
    js("document.querySelectorAll('.overlay').forEach(o => o.remove());")

    print("1. Dialog mit drei Antworten")
    js("window._ffResult = undefined;"
       "showForeignFilesDialog(['foto.jpg', 'notiz.txt'], 'pending').then(r => { window._ffResult = r; });")
    time.sleep(1)
    radios = js("return [...document.querySelectorAll('input[name=\"ff-0\"]')].map(r => r.value);")
    check("Aufnehmen, Ausnehmen, Löschen", radios == ["in", "out", "del"], radios)
    color = js("return getComputedStyle(document.querySelector('input[name=\"ff-0\"][value=\"del\"]')"
               ".closest('label')).color;")
    red = js("return getComputedStyle(document.documentElement).getPropertyValue('--red').trim();")
    check("Löschen ist rot", bool(color) and color != "rgb(0, 0, 0)", (color, red))
    label = js("return document.querySelector('input[name=\"ff-0\"][value=\"del\"]').closest('label').textContent.trim();")
    check("Beschriftung übersetzt", label and not label.startswith("git."), label)

    print("2. Sammelfrage – Abbrechen löscht nichts")
    js("document.querySelector('input[name=\"ff-0\"][value=\"del\"]').click();")
    js("document.getElementById('ff-ok').click();")
    time.sleep(0.8)
    q = js("const b = document.querySelector('[data-nd=\"ok\"]');"
           "return b ? {cls: b.className, text: b.closest('.dialog').textContent} : null;")
    check("Sammelfrage erscheint", q is not None, q)
    check("mit rotem Knopf", bool(q) and "btn-red" in q["cls"], q)
    check("nennt die Datei", bool(q) and "foto.jpg" in q["text"] and "{" not in q["text"], q)
    js("document.querySelector('[data-nd=\"cancel\"]').click();")
    time.sleep(0.8)
    check("nichts gelöscht", (cfg / "foto.jpg").exists())
    check("Dialog bleibt offen", bool(js("return !!document.getElementById('ff-ok');")))

    print("3. Bestätigt: gelöscht, der Rest wie gewählt")
    js("document.getElementById('ff-ok').click();")
    time.sleep(0.8)
    js("document.querySelector('[data-nd=\"ok\"]').click();")
    uiwait.after(d, 1.5)
    check("foto.jpg gelöscht", not (cfg / "foto.jpg").exists())
    check("notiz.txt bleibt (Ausnehmen)", (cfg / "notiz.txt").exists())
    check("notiz.txt in .gitignore", "notiz.txt" in (cfg / ".gitignore").read_text(encoding="utf-8"))
    check("Dialog meldet weiter", js("return window._ffResult;") is True, js("return window._ffResult;"))
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
os._exit(1 if fails else 0)
