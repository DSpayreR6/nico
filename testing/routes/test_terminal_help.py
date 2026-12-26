"""Test: NiCo Terminal, Hilfe-Menü (ui.js help-dropdown).

  1. Einträge in der Reihenfolge des Webs; E-Mail, Fehler melden und
     Discussions fehlen bewusst (Martin 2026-12-26: reduzierte Fassung für
     die Konsole); „NiCo aktualisieren“ nur bei installiertem NiCo
  2. Hilfe im Terminal aus derselben Datei wie im Web (help/<lang>.html):
     Kapitelliste = Inhaltsverzeichnis, alle Unterkapitel als Abschnitt,
     ein Kapitel anwählen springt dorthin; in allen sieben Sprachen lesbar
  3. Hilfe-Verweise in Dialogen öffnen die Hilfe an der Stelle (#k5-5)
  4. Über NiCo: Version vom Server, Drittanbieter eingeklappt
  5. Nach dem Update: Ergebnis mit Versionen und „NiCo neu starten“;
     schon aktuell → kein Neustart-Angebot

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import re  # noqa: E401
from terminal_env import check, client, finish  # noqa: F401
import nico.terminal.app as appmod  # noqa: E402
from textual.widgets import Button, Collapsible, Static, Tree  # noqa: E402

print("7m. Hilfe-Menü")


def name(app):
    return type(app.screen).__name__


print("\n2. Hilfe-Datei gelesen, in allen Sprachen")
for code in ("de", "en", "es", "fr", "ja", "ru", "zh"):
    html = (appmod.ROOT / "nico/templates/help" / f"{code}.html").read_text(encoding="utf-8")
    p = appmod._HelpParser(); p.feed(html)
    want = re.findall(r'<a href="#((?:kapitel|k)[\w-]+)"', html.split("</nav>")[0])
    anchors = {a for a, _m in p.pieces()}
    ok = [a for a, _t, _l in p.toc] == want and set(want) <= anchors
    text = "\n".join(m for _a, m in p.pieces())
    check(f"{code}: {len(want)} Einträge, alle mit Abschnitt", ok and len(want) > 20,
          (len(want), sorted(set(want) - anchors)[:3]))
    check(f"{code}: beginnt mit der Überschrift, kein Inhaltsverzeichnis davor",
          p.pieces()[0][1].startswith("[b $primary]NiCo"), p.pieces()[0][1][:40])
    from textual.content import Content
    try:
        for _a, m in p.pieces():
            Content.from_markup(m)
        good = True
    except Exception as e:  # noqa: BLE001
        good = e
    check(f"{code}: Markup lesbar", good is True, good)


async def run():
    app = appmod.NicoTerminal(client)
    async with app.run_test(size=(150, 42)) as p:
        await p.pause(1.0)
        app._installed = False
        ids = [i for i, _l in app._help_items()]
        check("1. Reihenfolge wie im Web, ohne Mail/Issue/Discussions/Update",
              ids == ["docs", "keys", "about", "lang"], ids)
        app._installed = True
        ids = [i for i, _l in app._help_items()]
        check("   installiert: NiCo aktualisieren vor Über NiCo",
              ids == ["docs", "keys", "selfupdate", "about", "lang"], ids)

        app._menu_choice("docs"); await p.pause(0.6)
        check("2. Hilfe im Terminal", name(app) == "HelpScreen", name(app))
        tree = app.screen.query_one("#help-toc", Tree)
        top = [str(n.label) for n in tree.root.children]
        check("   Kapitel wie im Inhaltsverzeichnis", len(top) == 7 and top[0].startswith("1."), top)
        body = app.screen.query_one("#help-body")
        target = app.screen.query_one("#h-k5-5")
        node = next(n for n in appmod._walk(tree.root) if n.data == "k5-5")
        tree.select_node(node); await p.pause(0.4)
        check("   Kapitel 5.5 angewählt → dorthin gesprungen",
              body.scroll_y > 0 and abs(target.virtual_region.y - body.scroll_y) <= 1,
              (body.scroll_y, target.virtual_region.y))
        await p.press("escape"); await p.pause(0.3)
        check("   Esc schließt", name(app) == "Screen", name(app))

        app.push_screen(appmod.RemoteSetup("", False)); await p.pause(0.5)
        link = app.screen.query_one(".help-links Button", Button)
        check("3. Hilfe-Verweis im Dialog", str(link.label) == appmod.T["git.sshHelpLink"], link.label)
        link.press(); await p.pause(0.8)
        body = app.screen.query_one("#help-body")
        target = app.screen.query_one("#h-k5-5")
        check("   öffnet die Hilfe bei 5.5", name(app) == "HelpScreen" and body.scroll_y > 0
              and abs(target.virtual_region.y - body.scroll_y) <= 1,
              (name(app), body.scroll_y, target.virtual_region.y))
        await p.press("escape"); await p.pause(0.3)
        check("   zurück im Dialog", name(app) == "RemoteSetup", name(app))
        app.screen.dismiss(None); await p.pause(0.3)

        app._menu_choice("about"); await p.pause(0.5)
        st = client.get("/api/status")
        text = str(app.screen.query_one(".dialog-body", Static).render())
        check("4. Über NiCo: Version vom Server", name(app) == "About" and st["version"] in text,
              (name(app), st.get("version"), text[:60]))
        check("   Drittanbieter eingeklappt", app.screen.query_one(Collapsible).collapsed)
        await p.press("escape"); await p.pause(0.3)

        done = {"type": "done", "success": True, "kind": "selfupdate",
                "old_version": "0.34.0", "new_version": "0.35.0"}
        app.push_screen(appmod.RebuildResult(app, done)); await p.pause(0.5)
        line = str(app.screen.query_one("#rs-line", Static).render())
        check("5. Update: Ergebnis mit Versionen", appmod.tr("selfupdate.versions", "0.34.0", "0.35.0")
              in line, line)
        check("   „NiCo neu starten“ vorgewählt",
              app.screen.focused is not None and app.screen.focused.id == "restart", app.screen.focused)
        check("   Schließen heißt Später", str(app.screen.query_one("#close", Button).label)
              == appmod.T["rebuild.later"])
        app.screen.dismiss(None); await p.pause(0.3)
        same = dict(done, same=True, old_version="0.35.0")
        app.push_screen(appmod.RebuildResult(app, same)); await p.pause(0.5)
        line = str(app.screen.query_one("#rs-line", Static).render())
        check("   schon aktuell: kein Neustart", not app.screen.query("#restart")
              and appmod.tr("selfupdate.upToDate", "0.35.0") in line, line)
        app.screen.dismiss(None); await p.pause(0.3)


import asyncio  # noqa: E402
asyncio.run(run())
finish()
