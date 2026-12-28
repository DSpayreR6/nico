"""Browser-Test: GNOME-Hinweis „AppIndicator hinzufügen“, wenn GNOME und der
Schalter „Updates vom Remote-Repository“ in verschiedenen Dateien stehen
(Martin, VM 2026-12-22: GNOME unter „Mehrere …“ in hosts/nix-vm/default.nix,
der Schalter in der Haupt-Config – der Knopf kam nicht, das Formular sah nur
seine eigene Datei).

  1. Host-Datei mit GNOME offen, Updates nur in der Haupt-Config → Hinweis
     mit Knopf.
  2. Anderer Host ohne GNOME → kein Hinweis.
  3. Haupt-Config offen (Updates an), GNOME nur im Host → Hinweis.
  4. AppIndicator in der Haupt-Config eingetragen → beim Host kein Hinweis.
  5. Validator-Regel sieht denselben Fall (gemeinsame Funktion).

Die Wegwerf-Config legt der Test selbst an. Port 8872.
"""
import json, os, pathlib, sys, tempfile, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

xdg = pathlib.Path(tempfile.mkdtemp(prefix="nico-xdg-"))
cfg = pathlib.Path(tempfile.mkdtemp(prefix="nico-cfg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(json.dumps(
    {"nixos_config_dir": str(cfg), "language": "de", "options_asked": True, "git_sync": False,
     "git_status_only": False}), encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import config_manager, generator, validator
from nico.server import create_app

HOSTS = ["nix-vm", "nix-other"]
data = config_manager.get_defaults()
data.update({"_flake_mode": True, "flakes": True, "hostname": "nix-vm",
             "flake_hosts": [{"name": h} for h in HOSTS], "auto_upgrade": True})
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
(cfg / "flake.nix").write_text(generator.generate_flake_nix(data, nixos_dir=str(cfg)), encoding="utf-8")
for h in HOSTS:
    (cfg / "hosts" / h).mkdir(parents=True)
    host = {"hostname": h}
    if h == "nix-vm":
        host.update({"desktop_environment": "multi", "desktop_environments": ["gnome", "kde"],
                     "display_manager": "sddm"})
    else:
        host.update({"desktop_environment": "kde"})
    (cfg / "hosts" / h / "default.nix").write_text(generator.generate_host_nix(host, h), encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8872))  # run_all.py gives each test its own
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
def check(label, cond, info=""):
    print(("  OK   " if cond else "  FAIL ") + label + (f"  ({info})" if info else ""))
    if not cond:
        fails.append(label)

def hint():
    return d.execute_script("""const b = document.getElementById('gnome-indicator-hint');
      const btn = document.getElementById('gnome-indicator-btn');
      return {shown: !!b && !b.classList.contains('hidden'),
              button: !!btn && !btn.classList.contains('hidden')};""")

def open_file(path, name):
    d.execute_script("Sidebar.selectFile(arguments[0], arguments[1])", path, name)
    uiwait.after(d, 4)

try:
    print("0. Ausgangslage in den Dateien")
    vm = (cfg / "hosts" / "nix-vm" / "default.nix").read_text(encoding="utf-8")
    co = (cfg / "configuration.nix").read_text(encoding="utf-8")
    check("GNOME steht im Host", "gnome.enable = true" in vm)
    check("Updates stehen in der Haupt-Config", "system.autoUpgrade" in co)
    check("Updates stehen nicht im Host", "autoUpgrade" not in vm)

    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)

    print("\n1. Host nix-vm offen (GNOME hier, Updates in der Haupt-Config)")
    open_file("hosts/nix-vm/default.nix", "default.nix")
    h = hint()
    check("Hinweis da", h["shown"], h)
    check("Knopf „AppIndicator hinzufügen“ da", h["button"], h)

    print("\n2. Host nix-other offen (nur KDE)")
    open_file("hosts/nix-other/default.nix", "default.nix")
    check("kein Hinweis", not hint()["shown"])

    print("\n3. Haupt-Config offen (Updates hier, GNOME nur im Host)")
    open_file("configuration.nix", "configuration.nix")
    check("Hinweis da", hint()["shown"])

    print("\n4. AppIndicator in der Haupt-Config")
    data["packages"] = list(data.get("packages") or []) + [
        {"attr": "gnomeExtensions.appindicator", "enabled": True}]
    (cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
    check("Paket steht in der Datei",
          "appindicator" in (cfg / "configuration.nix").read_text(encoding="utf-8"))
    open_file("hosts/nix-other/default.nix", "default.nix")
    open_file("hosts/nix-vm/default.nix", "default.nix")
    check("beim Host kein Hinweis mehr", not hint()["shown"], hint())
finally:
    d.quit()

print("\n5. Validator-Regel")
(cfg / "configuration.nix").write_text(
    generator.generate_configuration_nix({**data, "packages": []}), encoding="utf-8")
found = validator._rule_gnome_tray_appindicator(str(cfg), {}, True, host="nix-vm")
check("nix-vm: Hinweis", len(found) == 1, found)
check("nix-other: nichts", not validator._rule_gnome_tray_appindicator(str(cfg), {}, True, host="nix-other"))

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
