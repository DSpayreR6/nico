"""Test: NiCo Terminal, Panel – Boot, Desktop, Wartung & Snapshots.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, difflib, subprocess, sys  # noqa: F401
from terminal_env import *  # noqa: F401,F403
from terminal_env import CO, cfg, check, client, config_manager, finish  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402
from nico.terminal.client import ApiError  # noqa: F401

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

finish()
