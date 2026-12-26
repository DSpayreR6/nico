"""Test: NiCo Terminal, Panel – Programme (Listen, Paketsuche) und der
GNOME-Tray-Hinweis mit Knopf, wie im Web (preview.js, form.js).

Die Paketsuche (nix search) ist hier durch eine feste Antwort ersetzt.
Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish  # noqa: F401
from nico.terminal.app import NicoTerminal, GNOME_INDICATOR_PKG  # noqa: E402

print("6k. Panel: Kapitel Programme echt")

HITS = {"results": [
    {"attr": "htop", "pname": "htop", "version": "3.4", "description": "Prozessanzeige",
     "url": "https://search.nixos.org"},
    {"attr": "btop", "pname": "btop", "version": "1.4", "description": "Monitor",
     "url": "https://search.nixos.org"}], "channel": "nixos-26.11"}
client.search_packages = lambda q: HITS


async def wait(p, cond, tries=30):
    for _ in range(tries):
        if cond():
            return True
        await p.pause(0.1)
    return cond()


async def prog():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Programme")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        row = lambda k: app.query_one(f"#row-{k}").display
        check("Details erst mit ihrem Schalter (AppImage, Firefox, Flatpak)",
              not row("appimage_libs") and not row("firefox_prefs") and not row("flatpak_remotes"))
        before = {q["attr"] for q in app.values["packages"]}

        # Search dialog: a hit and a name typed in directly
        await p.click("#pkg-add"); await p.pause(0.4)
        dlg = app.screen
        dlg.query_one("#ps-q").value = "top"
        check("Suche zeigt Treffer", await wait(p, lambda: dlg.query_one("#ps-hits").option_count == 2))
        dlg.query_one("#ps-hits").highlighted = 0
        dlg.query_one("#ps-hits").focus(); await p.press("enter"); await p.pause(0.4)
        check("Treffer per Enter hinzugefügt",
              any(q["attr"] == "htop" for q in app.values["packages"]))
        check("…und als „bereits drin“ markiert",
              "bereits drin" in str(dlg.query_one("#ps-hits").get_option_at_index(0).prompt))
        dlg.query_one("#ps-manual").value = "hello"
        await p.click("#ps-manual-add"); await p.pause(0.4)
        check("direkt eingetragen: hello", any(q["attr"] == "hello" for q in app.values["packages"]))
        await p.click("#ps-close"); await p.pause(0.4)
        check("Liste zeigt die neuen Pakete", len(app.query("#list-packages .list-row"))
              == len(before) + 2)

        # Switch one off, remove another
        attrs = [q["attr"] for q in sorted(app.values["packages"], key=lambda q: q["attr"])]
        i_hello, i_htop = attrs.index("hello"), attrs.index("htop")
        app.query_one(f"#pkg-on-{i_hello}").value = False; await p.pause(0.4)
        check("hello aus, bleibt in der Liste",
              any(q["attr"] == "hello" and q["enabled"] is False for q in app.values["packages"]))
        await p.click(f"#pkg-del-{i_htop}"); await p.pause(0.4)
        check("htop entfernt", not any(q["attr"] == "htop" for q in app.values["packages"]))

        # Flatpak, Firefox
        app.query_one("#f-flatpak_enable").value = True; await p.pause(0.3)
        check("Flatpak an: Remotes da", row("flatpak_remotes"))
        await p.click("#fp-flathub"); await p.pause(0.3)
        await p.click("#fp-flathub"); await p.pause(0.3)
        check("Flathub nur einmal", [r["name"] for r in app.values["flatpak_remotes"]] == ["flathub"])
        await p.click("#fp-add"); await p.pause(0.3)
        app.query_one("#fp-name-1").value = "eigen"
        app.query_one("#fp-url-1").value = " https://example.org/repo.flatpakrepo "
        await p.pause(0.4)
        check("eigenes Remote, Adresse getrimmt", app.values["flatpak_remotes"][1]
              == {"name": "eigen", "url": "https://example.org/repo.flatpakrepo"},
              app.values["flatpak_remotes"])
        app.query_one("#f-firefox").value = True; await p.pause(0.3)
        app.query_one("#f-firefox_prefs").text = '"intl.locale.requested" = "de-DE";'
        await p.pause(0.4)

        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.8)
        fresh = client.parse_form("configuration.nix")
        pk = {q["attr"]: q.get("enabled", True) for q in fresh.get("packages") or []}
        check("geschrieben: hello aus, htop weg",
              pk.get("hello") is False and "htop" not in pk, pk)
        check("geschrieben: Flatpak-Remotes",
              [r["name"] for r in fresh.get("flatpak_remotes") or []] == ["flathub", "eigen"],
              fresh.get("flatpak_remotes"))
        check("geschrieben: Firefox-Einstellung",
              "intl.locale.requested" in (fresh.get("firefox_prefs") or ""), fresh.get("firefox_prefs"))
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())


async def gnome():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        app.values["auto_upgrade"] = True          # in the chapter Nix & System
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Desktop")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        box = app.query_one("#gnome-ind")
        app.query_one("#f-desktop_environment").value = "kde"; await p.pause(0.3)
        check("KDE: kein AppIndicator-Hinweis", not box.display)
        app.query_one("#f-desktop_environment").value = "gnome"; await p.pause(0.4)
        check("GNOME + Updates: Hinweis mit Knopf", box.display
              and app.query_one("#gnome-ind-btn").display)
        app.query_one("#gnome-ind-btn").press(); await p.pause(0.5)   # may sit below the fold
        check("Knopf trägt das Paket ein",
              any(q["attr"] == GNOME_INDICATOR_PKG for q in app.values["packages"]))
        text = str(app.query_one("#gnome-ind-text").render())
        check("danach „Hinzugefügt …“, Knopf weg", "Hinzugefügt" in text
              and not app.query_one("#gnome-ind-btn").display, text)

print()
asyncio.run(prog())
print("\n6l. Desktop: GNOME-Tray-Hinweis")
asyncio.run(gnome())
finish()
