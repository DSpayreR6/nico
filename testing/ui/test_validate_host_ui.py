"""Browser-Test: Der Validator wählt diesen Rechner vor (Martin, 2026-12-28).

Fund: Bei einer Flake mit mehreren Hosts stand in der Host-Auswahl des
Validators immer der erste Host der Liste, nicht dieser Rechner. Vor dem
Rebuild war er längst vorgewählt (/api/rebuild/default-host).

Geprüft (Profil state-version: nix-desktop, nix-laptop, nix-vm):
  1. Dieser Rechner heißt nix-laptop (zweiter in der Liste) → nix-laptop
     vorgewählt.
  2. Kein Host passt, kein gespeicherter → der erste Host.

Start wie die anderen Browser-Tests (testing/ui/README.md), Profil state-version.
"""
import os, pathlib, socket, sys, threading
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8884))  # run_all.py gives each test its own
machine = {"name": "nix-laptop"}
socket.gethostname = lambda: machine["name"]       # the route asks this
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

def picked():
    """Start the Validator, read the preselected host, cancel."""
    d.execute_script("window._vr = runValidation();")
    for _ in range(50):
        if d.execute_script("return !!document.getElementById('_host-picker-sel');"):
            break
        uiwait.after(d, 0.2)
    value = d.execute_script("return document.getElementById('_host-picker-sel')?.value ?? null;")
    d.execute_script("document.getElementById('_host-picker-cancel')?.click();")
    uiwait.after(d, 0.5)
    return value

try:
    d.get(f"http://127.0.0.1:{PORT}/"); uiwait.settle(d, 4)

    print("1. Dieser Rechner ist nix-laptop")
    got = picked()
    check("nix-laptop vorgewählt", got == "nix-laptop", got)

    print("2. Kein Host passt")
    machine["name"] = "fremd"
    got = picked()
    check("der erste Host", got == "nix-desktop", got)
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
