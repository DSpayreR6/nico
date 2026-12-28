"""Browser-Test: Validator-Sperre bei mehreren Hosts (Dry-Run aller Hosts).

Codex-Nachprüfung 2026-12-19, Restbefund 12: Host A mit rotem Fund, Host B
mit HTTP 409, Host C fehlerfrei. Die Schleife endete bei B, nach „Trotzdem
bauen“ ging es los – der Fund von A blieb unsichtbar, C wurde nicht geprüft.
Jetzt: alle drei werden gefragt, Fund und Ausfall stehen im selben Fenster,
Abbrechen heißt kein Dry-Run, Erzwingen heißt weiter.
"""
import os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8797))  # run_all.py gives each test its own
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

STUB = """
window._calls = [];
window.indexGate = async () => true;
window._realCsrfFetch = window._realCsrfFetch || csrfFetch;
window.csrfFetch = async (url, o) => {
  if (url !== '/api/validate') return window._realCsrfFetch(url, o);
  const host = JSON.parse(o.body).host;
  window._calls.push(host);
  const body = host === 'A'
    ? { findings: [{ rule_id: 'user_uid_system', severity: 'error',
                     message: 'Fund von Host A', params: [], detail_params: [] }] }
    : host === 'B' ? { error: 'ERR_BUSY' } : { findings: [] };
  return new Response(JSON.stringify(body),
                      { status: host === 'B' ? 409 : 200,
                        headers: { 'Content-Type': 'application/json' } });
};
window._gate = undefined;
_validationGate(['A', 'B', 'C'], 'dryrun').then(r => { window._gate = r; });
"""

def cards():
    return d.execute_script(
        "return [...document.querySelectorAll('#validation-results-body .git-guard-card')]"
        ".map(c => c.textContent.replace(/\\s+/g, ' '));")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("1. A rot, B 409, C fehlerfrei – Abbrechen")
    d.execute_script(STUB)
    uiwait.after(d, 1.5)
    calls = d.execute_script("return window._calls;")
    check("alle drei Hosts geprüft", calls == ["A", "B", "C"], calls)
    overlay = d.find_element(By.ID, "validation-results-overlay")
    check("Fenster offen", "hidden" not in overlay.get_attribute("class"))
    texts = cards()
    check("Fund von A sichtbar", any("Fund von Host A" in c for c in texts), texts)
    check("Ausfall von B mit Hostnamen", any(c.find("B") >= 0 and "Validator" in c for c in texts), texts)
    check("Gate wartet noch", d.execute_script("return window._gate;") is None)
    d.find_element(By.ID, "validation-gate-cancel").click()
    time.sleep(0.5)
    check("Abbrechen → false (kein Dry-Run)", d.execute_script("return window._gate;") is False,
          d.execute_script("return window._gate;"))

    print("\n2. Dasselbe – Trotzdem")
    d.execute_script(STUB)
    uiwait.after(d, 1.5)
    d.find_element(By.ID, "validation-gate-force").click()
    time.sleep(0.5)
    check("Erzwingen → true", d.execute_script("return window._gate;") is True,
          d.execute_script("return window._gate;"))

    print("\n3. Nur B (ein Host, Ausfall): kurze Frage wie bisher")
    d.execute_script(STUB.replace("['A', 'B', 'C']", "['B']"))
    uiwait.after(d, 1.5)
    txt = d.execute_script("return document.querySelector('.overlay:not(.hidden) .dialog')?.textContent || '';")
    check("Frage nennt den Ausfall", "Validator" in txt, txt[:120])
finally:
    d.quit()

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("Alle Prüfungen bestanden.")
