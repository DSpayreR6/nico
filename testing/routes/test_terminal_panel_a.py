"""Test: NiCo Terminal, Panel – System, Host-Dateien (F3), Lokalisierung, Netzwerk.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, difflib, subprocess, sys  # noqa: F401
from terminal_env import *  # noqa: F401,F403
from terminal_env import CO, cfg, check, client, config_manager, finish  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402
from nico.terminal.client import ApiError  # noqa: F401

print("\n6b. Panel: Kapitel System echt (Schritt 5)")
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
        check("von außen geändert: Rückfrage des Webs", type(app.screen).__name__ == "OutsideText"
              and "geändert" in str(app.screen.query_one(".dialog-title").render()))
        await p.click("#diff"); await p.pause(0.4)
        check("Unterschiede: die Zeile von außen", "von außen" in
              str(app.screen.query_one("#os-diff-text").render()))
        await p.click("#reload"); await p.pause(0.6)
        check("Neu laden: Datei bleibt wie von außen, Formular vom Stand der Platte",
              CO.read_text(encoding="utf-8") == outside and not app._real_changes())
        tree = app.query_one("#chapters")
        tree.select_node(next(n for n in tree.root.children
                              if str(n.label) == "System").children[0]); await p.pause(0.5)
        app.query_one("#f-nix_args").value = "config, pkgs, lib, inputs"; await p.pause(0.3)
        CO.write_text(CO.read_text(encoding="utf-8") + "# nochmal von außen\n", encoding="utf-8")
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.6)
        await p.click("#overwrite"); await p.pause(0.8)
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
        # As the web's selectFile (_autoSave): the changed form is saved,
        # then the other file opens.
        app.open_picker(); await p.pause(0.2)
        picker.select_node(leaf("configuration.nix")); await p.pause(0.6)
        check("Wechsel speichert erst, dann configuration.nix offen",
              app.current_file == "configuration.nix", app.current_file)
        import difflib
        diff = [l for l in difflib.unified_diff(host_before.splitlines(),
                HOST.read_text(encoding="utf-8").splitlines(), lineterm="", n=0)
                if l[:1] in "+-" and not l.startswith(("+++", "---")) and "nico-version" not in l]
        check("geschrieben: genau die Hostname-Zeile der Host-Datei",
              diff == ['-  networking.hostName = "t2";', '+  networking.hostName = "t2neu";'], diff)
        check("configuration.nix unberührt", CO.read_text(encoding="utf-8") == co_before)
        check("danach ohne ungespeicherte Änderungen", not app._real_changes(), app._real_changes())
        app.open_picker(); await p.pause(0.2)
        picker.select_node(leaf("modules/extra.nix")); await p.pause(0.5)
        check("andere Datei: Inhalt in der Code-Spalte", "# nur ein Modul" in app.code_text)
        tree.select_node(node); await p.pause(0.4)
        txt = " ".join(str(w.render()) for w in app.query("#fields Static"))
        check("andere Datei: keine Felder, Hinweis des Webs", "rechts direkt bearbeiten" in txt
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

finish()
