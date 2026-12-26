"""Test: NiCo Terminal am echten Backend (Stufe A, Schritt 1, 2026-12-25).

NiCo Terminal startet einen eigenen NiCo-Server im eigenen Prozess und geht
über dieselben Routen wie der Browser. Browser oder Terminal, nie beides
(Martin, 2026-12-25). Geprüft:
  1. eigener Server: meldet sich als „terminal“ an, der Browser bekommt nur
     die Hinweisseite (kein CSRF-Zeichen darin)
  2. Einstellungen lesen und speichern über die Routen, beide Speicherorte
  3. die Prüfung check_write läuft über die Route (ohne Remote: abgelehnt)
  4. `nico` startet nicht, solange NiCo Terminal läuft
  5. Übernahme eines Browser-NiCo: mit ungespeicherter Seite abgelehnt,
     sonst beendet er sich
  6. die Oberfläche: ◆-Schalter speichert echt; Prüfung abgelehnt →
     Schalter springt zurück, nichts gespeichert
  7. Beenden meldet den Server ab

Läuft ohne Browser; Server-Prozesse nur auf freien Ports, Laufzeit- und
Einstellungsverzeichnis in einem Wegwerf-Ordner.
"""
import asyncio, io, json, os, pathlib, subprocess, sys, tempfile, textwrap, time
import contextlib, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

tmp = pathlib.Path(tempfile.mkdtemp())
for k, v in {"XDG_CONFIG_HOME": tmp / "xdg", "XDG_CACHE_HOME": tmp / "cache",
             "XDG_RUNTIME_DIR": tmp / "run"}.items():
    v.mkdir(parents=True, exist_ok=True)
    os.environ[k] = str(v)
(tmp / "xdg" / "nico").mkdir()
SETTINGS = tmp / "xdg" / "nico" / "settings.json"
cfg = tmp / "config"
cfg.mkdir()
SETTINGS.write_text(json.dumps({"nixos_config_dir": str(cfg), "own_config": str(cfg),
                                "configs": [str(cfg)], "language": "de",
                                "options_asked": True, "git_sync": False}), encoding="utf-8")
CONFIG = cfg / "config.json"
CONFIG.write_text("{}", encoding="utf-8")

from nico import config_manager, generator, instance  # noqa: E402
config_manager.APP_SETTINGS_FILE = SETTINGS
(cfg / "configuration.nix").write_text(
    generator.generate_configuration_nix({"hostname": "t", "username": "nico"}), encoding="utf-8")
for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
             ["config", "user.name", "t"], ["add", "-A"], ["commit", "-q", "-m", "init"],
             # A remote nobody can reach: the push rows show (show_if
             # has_remote) and check_write fails.
             ["remote", "add", "origin", str(tmp / "nowhere.git")]):
    subprocess.run(["git"] + args, cwd=cfg, capture_output=True)

from nico.terminal import runtime  # noqa: E402
from nico.terminal.client import ApiError, Client  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def stored(p):
    return json.loads(p.read_text(encoding="utf-8"))

print("1. Eigener Server")
server = runtime.Server().start()
inst = instance.read()
check("angemeldet als terminal", inst and inst["ui"] == "terminal" and inst["port"] == server.port, inst)
page = urllib.request.urlopen(f"http://127.0.0.1:{server.port}/", timeout=5).read().decode()
check("Browser bekommt die Hinweisseite", "NiCo Terminal ist geöffnet" in page, page[:120])
check("…ohne CSRF-Zeichen", "csrf-token" not in page)
client = Client(server.port, server.token)

print("\n2. Einstellungen über die Routen")
check("liest settings.json", client.settings("machine").get("code_view_plain") is False)
client.save_setting("machine", "code_view_plain", True)
check("speichert in settings.json", stored(SETTINGS).get("code_view_plain") is True,
      stored(SETTINGS).get("code_view_plain"))
client.save_setting("config", "push_after_save", True)
check("speichert in config.json", stored(CONFIG).get("push_after_save") is True, stored(CONFIG))
try:
    Client(server.port, "falsch").save_setting("machine", "code_view_plain", False)
    check("falsches Zeichen abgelehnt", False)
except ApiError as e:
    check("falsches Zeichen abgelehnt", e.code == "ERR_CSRF", e.code)

print("\n3. Prüfung check_write")
ok, code = client.check("check_write")
check("ohne Remote abgelehnt", ok is False and bool(code), (ok, code))

print("\n4. `nico` startet nicht neben NiCo Terminal")
from nico import main as nico_main  # noqa: E402
out = io.StringIO()
opened = []
nico_main._open_browser = lambda port: opened.append(port)
with contextlib.redirect_stdout(out):
    t0 = time.monotonic()
    nico_main.main()
check("main() kehrt sofort zurück", time.monotonic() - t0 < 5)
check("meldet NiCo Terminal", "NiCo Terminal läuft bereits" in out.getvalue(), out.getvalue())
check("öffnet keinen Browser", not opened)

print("\n6. Oberfläche")
from nico import settings_spec  # noqa: E402
from nico.terminal.app import NicoTerminal, SETTINGS as T_SETTINGS  # noqa: E402
real = {e["key"] for _g, _r, e in T_SETTINGS if e.get("shared")}
check("jede Einstellung der Beschreibung steht im Terminal (◆)",
      real == set(settings_spec.BY_KEY), sorted(real ^ set(settings_spec.BY_KEY)))
client.save_setting("machine", "code_view_plain", False)

async def ui():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 40)) as p:
        await p.press("f6"); await p.pause(0.4)
        await p.press("down", "enter"); await p.pause(0.6)          # Darstellung
        check("Fokus auf ◆ Vorschau ohne Markierungen", app.focused.id == "s-code_view_plain",
              app.focused.id)
        await p.press("space")
        for _ in range(25):
            await p.pause(0.2)
            if stored(SETTINGS).get("code_view_plain") is True:
                break
        check("Schalter speichert echt in settings.json",
              stored(SETTINGS).get("code_view_plain") is True)
        tree = app.screen.query_one("#set-tree")
        await p.press("shift+tab"); await p.pause(0.2)
        while str(tree.cursor_node.label) != "Versionierung":
            await p.press("down"); await p.pause(0.05)
        await p.press("enter"); await p.pause(0.6)
        await p.press("tab"); await p.pause(0.3)
        check("Fokus auf ◆ Nach dem Rebuild hochladen", app.focused.id == "s-push_after_rebuild",
              app.focused.id)
        await p.press("space")
        for _ in range(40):
            await p.pause(0.2)
            if "nicht gespeichert" in str(app.screen.query_one("#info").render()):
                break
        check("Prüfung abgelehnt: Schalter wieder aus", app.focused.value is False)
        check("Prüfung abgelehnt: in config.json nicht eingeschaltet",
              stored(CONFIG).get("push_after_rebuild") is not True,
              stored(CONFIG).get("push_after_rebuild"))
        check("ⓘ-Zeile nennt es", "nicht gespeichert" in str(app.screen.query_one("#info").render()))

        async def rubric(name, group="NiCo (dieser Rechner)"):
            def walk(n):
                yield n
                for c in n.children:
                    yield from walk(c)
            node = next(n for n in walk(tree.root)
                        if n.data and n.data[1] == name and n.data[0] == group)
            tree.select_node(node); await p.pause(0.6)
        fields = lambda: [w.id for w in app.screen.query("#set-fields Switch, #set-fields Select")]

        await rubric("Allgemein")
        check("Abgleich aus: „trotzdem prüfen“ da (show_if)", "s-git_status_only" in fields(), fields())
        app.screen.query_one("#s-git_sync").value = True
        for _ in range(25):
            await p.pause(0.2)
            if "s-git_status_only" not in fields():
                break
        check("Abgleich an: in settings.json", stored(SETTINGS).get("git_sync") is True)
        check("Abgleich an: „trotzdem prüfen“ verschwindet", "s-git_status_only" not in fields(), fields())

        await rubric("Editor", "Config (wandert mit)")
        sel = app.screen.query_one("#s-panel_default")
        check("Bearbeitungsmodus: feste Auswahl mit Text aus der Sprachdatei",
              [v for _l, v in sel._options] == ["p", "r", "x"], sel._options)
        sel.value = "r"
        for _ in range(25):
            await p.pause(0.2)
            if stored(CONFIG).get("panel_default") == "r":
                break
        check("Bearbeitungsmodus speichert echt in config.json",
              stored(CONFIG).get("panel_default") == "r", stored(CONFIG).get("panel_default"))

        await rubric("Rebuild")
        check("Rebuild im Terminalfenster nur im Web", "s-rebuild_terminal" not in fields()
              and "s-prefetch_dry_run" in fields(), fields())
asyncio.run(ui())

print("\n6b. Panel: Kapitel System echt (Schritt 5)")
CO = cfg / "configuration.nix"
subprocess.run(["git", "commit", "-qam", "vor Panel-Test", "--allow-empty"], cwd=cfg,
               capture_output=True)

async def panel():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 40)) as p:
        await p.pause(0.5)
        check("Formular gelesen, Hostname aus der Datei", app.values.get("hostname") == "t",
              app.values.get("hostname"))
        check("Code-Spalte zeigt die echte Datei",
              'networking.hostName = "t"' in app.code_text, app.code_text[:200])
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "System").children[0]
        tree.select_node(node); await p.pause(0.5)
        check("Fokus auf ◆ Hostname", app.focused.id == "f-hostname", app.focused.id)
        before = CO.read_text(encoding="utf-8")
        app.focused.value = "nicotest"; await p.pause(0.3)
        check("Vorschau folgt vor dem Speichern",
              'networking.hostName = "nicotest"' in app.code_text)
        check("Datei noch unverändert", CO.read_text(encoding="utf-8") == before)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        after = CO.read_text(encoding="utf-8")
        import difflib
        diff = [l for l in difflib.unified_diff(before.splitlines(), after.splitlines(),
                                                lineterm="", n=0)
                if l[:1] in "+-" and not l.startswith(("+++", "---"))]
        changed = [l for l in diff if "nico-version" not in l]
        check("F2 schreibt genau die Hostname-Zeile",
              changed == ['-  networking.hostName = "t";', '+  networking.hostName = "nicotest";'],
              changed)
        check("danach nichts mehr ungespeichert", app.values == app.saved)

        # Changed outside (Kate), then a change in the terminal
        CO.write_text(CO.read_text(encoding="utf-8") + "# von außen\n", encoding="utf-8")
        outside = CO.read_text(encoding="utf-8")
        nargs = app.query_one("#f-nix_args")
        nargs.value = "config, pkgs, lib, inputs"; await p.pause(0.3)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        check("von außen geändert: Rückfrage", "Von außen" in str(app.screen.query_one(".dialog-title").render()))
        await p.click("#cancel"); await p.pause(0.4)
        check("Abbrechen: Datei bleibt wie von außen", CO.read_text(encoding="utf-8") == outside)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        await p.click("#ok"); await p.pause(0.8)        # Überschreiben
        text = CO.read_text(encoding="utf-8")
        check("Überschreiben: geschrieben", "{ config, pkgs, lib, inputs, ... }" in text, text[:120])
        log = subprocess.run(["git", "log", "--format=%s", "-5"], cwd=cfg,
                             capture_output=True, text=True).stdout
        check("Stand von außen vorher im Sicherungspunkt", "backup before overwriting" in log, log)
asyncio.run(panel())

print("\n6c. Panel: Host-Dateien und andere Dateien (F3)")
config_manager.save_host_config(str(cfg), "t2", {"hostname": "t2", "state_version": "26.05"})
(cfg / "modules").mkdir(exist_ok=True)
(cfg / "modules" / "extra.nix").write_text("{ ... }: {\n  # nur ein Modul\n}\n", encoding="utf-8")
subprocess.run(["git", "add", "-A"], cwd=cfg, capture_output=True)
subprocess.run(["git", "commit", "-qm", "Host t2"], cwd=cfg, capture_output=True)
HOST = cfg / "hosts" / "t2" / "default.nix"

async def hosts():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 40)) as p:
        await p.pause(0.5)
        picker = app.query_one("#file-picker")
        def leaf(path):
            def walk(n):
                for c in n.children:
                    if c.data == path:
                        return c
                    hit = walk(c)
                    if hit:
                        return hit
            return walk(picker.root)
        check("Dateiliste vom Server: Host-Datei da", leaf("hosts/t2/default.nix") is not None)
        check("Kopfzeile nennt die geöffnete Datei", "configuration.nix" in str(app.query_one("#title").render()))
        co_before, host_before = CO.read_text(encoding="utf-8"), HOST.read_text(encoding="utf-8")
        app.open_picker(); await p.pause(0.2)
        picker.select_node(leaf("hosts/t2/default.nix")); await p.pause(0.6)
        check("Host-Datei geöffnet", app.current_file == "hosts/t2/default.nix", app.current_file)
        check("Hostname aus der Host-Datei", app.values.get("hostname") == "t2", app.values.get("hostname"))
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "System").children[0]
        tree.select_node(node); await p.pause(0.5)
        app.query_one("#f-hostname").value = "t2neu"; await p.pause(0.3)
        check("Vorschau der Host-Datei", 'networking.hostName = "t2neu"' in app.code_text)
        app.open_picker(); await p.pause(0.2)
        picker.select_node(leaf("configuration.nix")); await p.pause(0.4)
        check("ungespeichert: kein Dateiwechsel", app.current_file == "hosts/t2/default.nix",
              app.current_file)
        app.close_picker(); await p.pause(0.1)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        import difflib
        diff = [l for l in difflib.unified_diff(host_before.splitlines(),
                HOST.read_text(encoding="utf-8").splitlines(), lineterm="", n=0)
                if l[:1] in "+-" and not l.startswith(("+++", "---")) and "nico-version" not in l]
        check("F2 schreibt genau die Hostname-Zeile der Host-Datei",
              diff == ['-  networking.hostName = "t2";', '+  networking.hostName = "t2neu";'], diff)
        check("configuration.nix unberührt", CO.read_text(encoding="utf-8") == co_before)
        app.open_picker(); await p.pause(0.2)
        picker.select_node(leaf("modules/extra.nix")); await p.pause(0.5)
        check("andere Datei: Inhalt in der Code-Spalte", "# nur ein Modul" in app.code_text)
        tree.select_node(node); await p.pause(0.4)
        txt = " ".join(str(w.render()) for w in app.query("#fields Static"))
        check("andere Datei: keine Felder, Hinweis", "keine Panel-Felder" in txt
              and not list(app.query("#fields Input")), txt[:80])

        # stateVersion hint as in the web (form.js): a flake with two hosts
        # or more - answered here by a stand-in for the route.
        real_svh = client.state_version_hosts
        client.state_version_hosts = lambda: {"per_host": True, "base": "", "hosts": [
            {"host": "t2", "value": "26.05", "file": "hosts/t2/default.nix"},
            {"host": "t3", "value": "", "file": ""}]}
        try:
            hint = lambda: " ".join(str(w.render()) for w in app.query("#state-version-hint"))
            app.open_picker(); await p.pause(0.2)
            picker.select_node(leaf("configuration.nix")); await p.pause(0.5)
            tree.select_node(node); await p.pause(0.4)
            check("Basis-Config: Hinweis „gehört in die Host-Dateien“ mit beiden Gruppen",
                  "Host-Dateien" in hint() and "t2 26.05" in hint() and "t3" in hint(), hint())
            app.open_picker(); await p.pause(0.2)
            picker.select_node(leaf("hosts/t2/default.nix")); await p.pause(0.5)
            tree.select_node(node); await p.pause(0.4)
            check("Host-Datei: „Gilt nur für den Host t2.“", "Gilt nur für den Host t2." in hint(), hint())
            client.state_version_hosts = lambda: {"per_host": False, "hosts": []}
            tree.select_node(node); await p.pause(0.4)
            check("ein Host oder kein Flake: kein Hinweis", not hint(), hint())
        finally:
            client.state_version_hosts = real_svh
asyncio.run(hosts())

print("\n6d. Panel: Kapitel Lokalisierung echt")
from nico.terminal.app import template_options  # noqa: E402

async def i18n():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 40)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Lokalisierung").children[0]
        tree.select_node(node); await p.pause(0.5)
        tz = app.query_one("#f-timezone")
        check("Zeitzonen = Liste der Weboberfläche",
              [v for _l, v in tz._options] == [v for _l, v in template_options("timezone")]
              and len(tz._options) > 20, len(tz._options))
        before = CO.read_text(encoding="utf-8")
        old_tz = tz.value
        new_tz = next(v for _l, v in tz._options if v and v != old_tz)
        tz.value = new_tz; await p.pause(0.3)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        import difflib
        diff = [l for l in difflib.unified_diff(before.splitlines(),
                CO.read_text(encoding="utf-8").splitlines(), lineterm="", n=0)
                if l[:1] in "+-" and not l.startswith(("+++", "---")) and "nico-version" not in l]
        # The test config has no time zone yet: the first one brings its
        # section header along (and a blank line around it).
        other = [l for l in diff if "timeZone" not in l
                 and not (l.startswith("+") and (l[1:].strip() == "" or "I18N" in l))]
        check("F2 ändert nur die Zeitzone (samt Abschnittskopf beim ersten Wert)",
              not other and any(f'"{new_tz}"' in l for l in diff), diff)
        ex = app.query_one("#f-extra_locale")
        check("erweiterte Locale: aus = erster Eintrag", ex.value == "" and ex._options[0][1] == "")
        ex.value = "de_DE.UTF-8"; await p.pause(0.3)
        check("Vorschau: extraLocaleSettings erscheint", "extraLocaleSettings" in app.code_text)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        check("geschrieben: extraLocaleSettings in der Datei",
              "extraLocaleSettings" in CO.read_text(encoding="utf-8"))
asyncio.run(i18n())

print("\n6e. Panel: Kapitel Netzwerk echt")

async def netw():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 40)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Netzwerk").children[0]
        tree.select_node(node); await p.pause(0.5)
        ids = [w.id for w in app.query("#fields Switch, #fields Input")]
        check("alle sieben Felder der Web-Sektion", ids == [
            "f-networkmanager", "f-ssh", "f-firewall_disable", "f-firewall_tcp_enable",
            "f-firewall_tcp_ports", "f-firewall_udp_enable", "f-firewall_udp_ports"], ids)
        before = CO.read_text(encoding="utf-8")
        app.query_one("#f-ssh").value = not app.values["ssh"]
        app.query_one("#f-firewall_tcp_enable").value = True
        app.query_one("#f-firewall_tcp_ports").value = "22 8080"
        app.query_one("#f-firewall_udp_enable").value = False
        await p.pause(0.3)
        check("Ports nur mit ihrem Schalter (wie im Web)",
              app.query_one("#row-firewall_tcp_ports").display
              and not app.query_one("#row-firewall_udp_ports").display)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("SSH umgeschaltet in der Datei",
              ("services.openssh.enable = true" in text) != ("services.openssh.enable = true" in before),
              [l for l in text.splitlines() if "openssh" in l])
        check("Ports in der Datei", "22 8080" in text or ("22" in text and "8080" in text),
              [l for l in text.splitlines() if "TCPPorts" in l])
        # Back: the form read fresh equals what the terminal shows
        fresh = client.parse_form("configuration.nix")
        check("frisch eingelesen = Werte im Terminal",
              all(fresh[k] == app.values[k] for k in ("ssh", "firewall_tcp_enable",
                                                      "firewall_tcp_ports")),
              {k: (fresh[k], app.values[k]) for k in ("ssh", "firewall_tcp_ports")})
asyncio.run(netw())

print("\n6f. Panel: Kapitel Boot echt")

async def boot():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 40)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        boot_node = next(n for n in tree.root.children if str(n.label) == "Boot")
        tree.select_node(boot_node.children[0]); await p.pause(0.5)
        # The test config has no boot loader (none): a limit needs one.
        row = lambda k: app.query_one(f"#row-{k}").display
        check("kein Bootloader: EFI- und Begrenzungszeilen verborgen (wie im Web)",
              not row("boot_efi_can_touch") and not row("boot_config_limit_enabled")
              and not row("boot_config_limit"))
        app.query_one("#f-boot_loader").value = "systemd-boot"; await p.pause(0.3)
        app.query_one("#f-boot_config_limit_enabled").value = True; await p.pause(0.3)
        check("mit Bootloader und Begrenzung: Zeilen da",
              row("boot_efi_mount_point") and row("boot_config_limit"))
        lim = app.query_one("#f-boot_config_limit")
        lim.value = "7"; await p.pause(0.3)
        check("Zahl bleibt Zahl", app.values["boot_config_limit"] == 7, app.values["boot_config_limit"])
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("configurationLimit = 7 in der Datei", "configurationLimit = 7;" in text,
              [l for l in text.splitlines() if "configurationLimit" in l])
        # Back to the chapters first, as a user does (Esc): leaving the
        # fields empties them, after which the next rubric opens.
        await p.press("escape"); await p.pause(0.3)
        boot_node.expand(); await p.pause(0.2)     # a hidden node cannot be selected
        tree.select_node(boot_node.children[1]); await p.pause(0.5)
        err = app.query_one("#kernel-manual-error")
        check("Kernel-Fehlerhinweis anfangs verborgen", not err.display)
        check("Kernel von Hand und Theme erst bei Bedarf",
              not app.query_one("#row-boot_kernel_manual").display
              and not app.query_one("#row-plymouth_theme").display)
        app.query_one("#f-boot_kernel").value = "manual"; await p.pause(0.2)
        check("Manuell: Zeile Kernel von Hand da", app.query_one("#row-boot_kernel_manual").display)
        app.query_one("#f-boot_kernel_manual").value = "zen kernel"; await p.pause(0.3)
        check("unbekannte Schreibweise: Hinweis wie im Web", err.display)
        app.query_one("#f-boot_kernel_manual").value = "linuxPackages_zen"; await p.pause(0.3)
        check("bekannte Schreibweise: kein Hinweis", not err.display)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("Kernel von Hand in der Datei", "linuxPackages_zen" in text,
              [l for l in text.splitlines() if "kernelPackages" in l])
        fresh = client.parse_form("configuration.nix")
        check("frisch eingelesen: Kernel manuell, zen",
              fresh.get("boot_kernel") == "manual" and "zen" in fresh.get("boot_kernel_manual", ""),
              (fresh.get("boot_kernel"), fresh.get("boot_kernel_manual")))
        # A brick sets the kernel: the choice is locked, as in the web.
        app.form["boot_kernel_in_brick"] = True
        await p.press("escape"); await p.pause(0.3)
        boot_node.expand(); await p.pause(0.2)
        tree.select_node(boot_node.children[0]); await p.pause(0.3)
        await p.press("escape"); await p.pause(0.3)
        tree.select_node(boot_node.children[1]); await p.pause(0.5)
        txt = " ".join(str(w.render()) for w in app.query("#fields .field-hint"))
        check("Kernel im Brick: gesperrt mit Hinweis",
              app.query_one("#f-boot_kernel").disabled and "Nix-Brick" in txt, txt[:80])
asyncio.run(boot())

print("\n6g. Panel: Kapitel Desktop echt")

async def desk():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Desktop")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        row = lambda k: app.query_one(f"#row-{k}").display
        check("eine Oberfläche: keine Schalter, kein Anmeldebildschirm",
              not row("de_gnome") and not row("display_manager"))
        app.query_one("#f-desktop_environment").value = "kde"; await p.pause(0.3)
        app.query_one("#f-desktop_environment").value = "multi"; await p.pause(0.4)
        check("„Mehrere“: Schalter da, bisherige Oberfläche (KDE) angehakt",
              row("de_gnome") and app.values["de_kde"] and not app.values["de_gnome"])
        check("Anmeldebildschirm vorbelegt: SDDM",
              app.values["display_manager"] == "sddm"
              and app.query_one("#f-display_manager").value == "sddm", app.values["display_manager"])
        check("Passwortabfrage erst bei GNOME und KDE", not row("ssh_askpass"))
        app.query_one("#f-de_gnome").value = True; await p.pause(0.4)
        check("GNOME dazu: Passwortabfrage erscheint", row("ssh_askpass"))
        # The first ticked one in list order, as form.js: GNOME before KDE.
        check("Vorbelegung folgt: GDM", app.values["display_manager"] == "gdm",
              app.values["display_manager"])
        app.query_one("#f-de_cinnamon").value = True; await p.pause(0.3)
        check("GNOME + Cinnamon: Konflikthinweis", app.query_one("#desktop-conflict").display)
        app.query_one("#f-de_cinnamon").value = False; await p.pause(0.3)
        check("Cinnamon weg: Hinweis weg", not app.query_one("#desktop-conflict").display)
        app.query_one("#f-ssh_askpass").value = "kde"; await p.pause(0.3)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        fresh = client.parse_form("configuration.nix")
        check("geschrieben und frisch gelesen: mehrere, KDE+GNOME, GDM, KDE-Abfrage",
              fresh.get("desktop_environment") == "multi"
              and sorted(fresh.get("desktop_environments") or []) == ["gnome", "kde"]
              and fresh.get("display_manager") == "gdm" and fresh.get("ssh_askpass") == "kde",
              {k: fresh.get(k) for k in ("desktop_environment", "desktop_environments",
                                         "display_manager", "ssh_askpass")})
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())
        app.query_one("#f-display_manager").value = "lightdm"; await p.pause(0.3)
        app.query_one("#f-de_cosmic").value = True; await p.pause(0.3)
        check("selbst gewählter Anmeldebildschirm bleibt", app.values["display_manager"] == "lightdm")
        app.query_one("#f-desktop_environment").value = "xfce"; await p.pause(0.3)
        app.query_one("#f-autologin_user").value = "nico"; await p.pause(0.3)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        fresh = client.parse_form("configuration.nix")
        check("zurück auf eine: XFCE, Liste leer, Auto-Login nico",
              fresh.get("desktop_environment") == "xfce" and not fresh.get("desktop_environments")
              and fresh.get("autologin_user") == "nico",
              {k: fresh.get(k) for k in ("desktop_environment", "desktop_environments",
                                         "autologin_user")})
asyncio.run(desk())

print("\n6h. Panel: Kapitel Wartung & Snapshots echt")

async def fsys():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 40)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Wartung & Snapshots")
        node.expand(); await p.pause(0.2)
        check("Rubriken wie im Web", [str(c.label) for c in node.children]
              == ["Alle Dateisysteme", "Btrfs"])
        tree.select_node(node.children[0]); await p.pause(0.5)
        row = lambda k: app.query_one(f"#row-{k}").display
        check("Größe erst mit /tmp im Arbeitsspeicher", not row("tmp_tmpfs_size"))
        app.query_one("#f-tmp_use_tmpfs").value = True; await p.pause(0.3)
        check("tmpfs an: Größe da, Leeren gesperrt mit Hinweis",
              row("tmp_tmpfs_size") and app.query_one("#f-tmp_clean_on_boot").disabled
              and app.query_one("#tmp-clean-hint").display)
        app.query_one("#f-smartd").value = True
        app.query_one("#f-tmp_tmpfs_size").value = "25%"; await p.pause(0.3)
        await p.press("escape"); await p.pause(0.3)
        tree.select_node(node.children[1]); await p.pause(0.5)
        check("Balance-Optionen erst mit Balance", not row("btrfs_balance_dusage"))
        app.query_one("#f-btrfs_balance").value = True; await p.pause(0.3)
        app.query_one("#f-btrfs_balance_dusage").value = "15"; await p.pause(0.3)
        check("Balance an: Optionen da, Zahl bleibt Zahl",
              row("btrfs_balance_dusage") and app.values["btrfs_balance_dusage"] == 15)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("geschrieben: smartd, tmpfs 25%, Balance mit dusage=15",
              "services.smartd.enable = true;" in text and "useTmpfs = true;" in text
              and "25%" in text and "-dusage=15" in text,
              [l for l in text.splitlines() if any(x in l for x in ("smartd", "tmp", "dusage"))])
        fresh = client.parse_form("configuration.nix")
        check("frisch gelesen = Terminal",
              all(fresh.get(k) == app.values[k] for k in ("smartd", "tmp_use_tmpfs",
                  "tmp_tmpfs_size", "btrfs_balance", "btrfs_balance_dusage")),
              {k: (fresh.get(k), app.values[k]) for k in ("tmp_tmpfs_size", "btrfs_balance_dusage")})
        # The btrfs hint speaks for the running machine (stand-in answer).
        real = client.status
        client.status = lambda: {"root_fstype": "ext4", "running_host": "t"}
        try:
            await p.press("escape"); await p.pause(0.3)
            tree.select_node(node.children[1]); await p.pause(0.5)
            hint = " ".join(str(w.render()) for w in app.query("#fs-nonbtrfs-hint"))
            check("kein btrfs auf diesem Rechner: Hinweis wie im Web", "ext4" in hint, hint)
        finally:
            client.status = real
asyncio.run(fsys())

print("\n6i. Panel: Kapitel Nix & System echt")

async def nixs():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 45)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Nix & System")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        row = lambda k: app.query_one(f"#row-{k}").display
        hint = lambda i: " ".join(str(w.render()) for w in app.query(i) if w.display)
        check("keine flake.nix: Hinweis wie im Web", "keine flake.nix" in hint("#flake-create-hint"),
              hint("#flake-create-hint"))
        check("GC- und Update-Optionen erst mit ihrem Schalter",
              not row("nix_gc_age") and not row("auto_upgrade_operation"))
        app.query_one("#f-nix_gc").value = True; await p.pause(0.3)
        app.query_one("#f-nix_gc_age").value = "14d"
        app.query_one("#f-nix_gc_frequency").value = "monthly"
        app.query_one("#f-nix_optimize_store").value = True; await p.pause(0.3)
        check("GC an: Optionen da", row("nix_gc_age") and row("nix_gc_frequency"))
        app.query_one("#f-auto_upgrade").value = True; await p.pause(0.5)
        check("Update an: Optionen und „was fehlt“ (/etc/nixos)",
              row("auto_upgrade_operation") and "/etc/nixos" in hint("#auto-upgrade-missing"),
              hint("#auto-upgrade-missing"))
        app.query_one("#f-auto_upgrade").value = False; await p.pause(0.3)
        check("Update aus: Hinweis weg", not hint("#auto-upgrade-missing"))
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("geschrieben: GC monthly 14d, Store optimieren",
              'dates = "monthly";' in text and "--delete-older-than 14d" in text
              and "auto-optimise-store = true;" in text,
              [l for l in text.splitlines() if "gc" in l or "optimise" in l or "dates" in l])
        fresh = client.parse_form("configuration.nix")
        check("frisch gelesen = Terminal",
              all(fresh.get(k) == app.values[k] for k in ("nix_gc", "nix_gc_age",
                  "nix_gc_frequency", "nix_optimize_store", "auto_upgrade")),
              {k: (fresh.get(k), app.values[k]) for k in ("nix_gc_age", "nix_gc_frequency")})
asyncio.run(nixs())

print("\n6j. Panel: Schalter-Kapitel (Services, Audio, Hardware, Virtualisierung)")
from nico.terminal.app import PLAIN, PLAIN_PARENT, SECTIONS  # noqa: E402

async def plain():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        check("Kapitel in der Reihenfolge des Webs", [str(n.label) for n in tree.root.children]
              == list(SECTIONS), [str(n.label) for n in tree.root.children])
        want = {}
        for chapter in ("Services", "Audio", "Hardware", "Virtualisierung"):
            await p.press("escape"); await p.pause(0.2)
            node = next(n for n in tree.root.children if str(n.label) == chapter)
            node.expand(); await p.pause(0.2)
            tree.select_node(node.children[0]); await p.pause(0.4)
            rows = [r for r in PLAIN if r[0] == chapter]
            for _ch, key, *_rest in rows:       # before anything is changed
                parent = PLAIN_PARENT.get(key)
                if parent:
                    check(f"{key}: sichtbar genau mit {parent} (wie im Web)",
                          app.query_one(f"#row-{key}").display == bool(app.values[parent]))
            for _ch, key, _lk, kind, *_rest in rows:
                parent = PLAIN_PARENT.get(key)
                value = "amd" if kind == "select" else not app.values[key]
                if parent and not app.values[parent]:
                    value = True       # its parent is switched on just above
                app.query_one(f"#f-{key}").value = value; await p.pause(0.15)
                want[key] = value
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.8)
        fresh = client.parse_form("configuration.nix")
        bad = {k: (fresh.get(k), w) for k, w in want.items() if fresh.get(k) != w}
        check(f"alle {len(want)} Felder geschrieben und frisch gelesen gleich", not bad, bad)
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())
asyncio.run(plain())

print("\n7. Beenden")
server.stop()
check("abgemeldet", instance.read() is None, instance.read())

print("\n5. Übernahme eines Browser-NiCo")
WEB = textwrap.dedent(f"""
    import sys, json
    sys.path.insert(0, {str(ROOT)!r})
    from nico import config_manager, instance
    config_manager.APP_SETTINGS_FILE = __import__("pathlib").Path({str(SETTINGS)!r})
    from nico.server import create_app
    from nico.terminal.runtime import _free_port
    from werkzeug.serving import make_server
    port = _free_port()
    app = create_app()
    srv = make_server("127.0.0.1", port, app, threaded=True)
    instance.write(port, "test", ui="web")
    print(port, app.config["NICO_CSRF"], flush=True)
    srv.serve_forever()
""")

def web_nico():
    p = subprocess.Popen([sys.executable, "-c", WEB], stdout=subprocess.PIPE, text=True,
                         env=os.environ.copy())
    port, token = p.stdout.readline().split()
    return p, int(port), token

proc, port, token = web_nico()
req = urllib.request.Request(f"http://127.0.0.1:{port}/api/page/state", method="POST",
                             data=json.dumps({"dirty": True}).encode(),
                             headers={"X-CSRF-Token": token, "X-NiCo-Tab": "t1",
                                      "Content-Type": "application/json"})
urllib.request.urlopen(req, timeout=5).close()
info = runtime.running()
check("Browser-NiCo gefunden", info and info["ui"] == "web", info)
err = runtime.take_over(info, wait=3)
check("mit ungespeicherter Seite abgelehnt", err == "ERR_TRAY_UNSAVED", err)
check("…und läuft weiter", proc.poll() is None)
req = urllib.request.Request(f"http://127.0.0.1:{port}/api/page/state", method="POST",
                             data=json.dumps({"closed": True}).encode(),
                             headers={"X-CSRF-Token": token, "X-NiCo-Tab": "t1",
                                      "Content-Type": "application/json"})
urllib.request.urlopen(req, timeout=5).close()
err = runtime.take_over(runtime.running(), wait=10)
check("sonst beendet er sich", err == "", err)
try:
    proc.wait(timeout=5)
except subprocess.TimeoutExpired:
    proc.kill()
check("Prozess ist weg", proc.poll() is not None)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
