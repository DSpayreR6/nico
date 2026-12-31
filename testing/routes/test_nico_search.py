"""Test: „In NiCo suchen“ (Martin, 2026-12-31) – die Zusatzliste
static/data/search_words.json, die gemerkte Suche und die Suche in NiCo
Terminal (Tools-Menü) samt Sprung zu Feld, Einstellung und Menüpunkt.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, json, re

from terminal_env import CO, ROOT, cfg, check, client, finish  # noqa: F401
from nico.terminal.app import (FIELDS, MenuScreen, NicoTerminal, SearchWindow, SettingsScreen, T,
                               nico_matches, static_data)

print("1. Zusatzliste")
words = static_data("search_words")
html = (ROOT / "nico/templates/index.html").read_text(encoding="utf-8")
side = (ROOT / "nico/static/js/sidebar.js").read_text(encoding="utf-8")
de = json.loads((ROOT / "nico/static/lang/de.json").read_text(encoding="utf-8"))
rows = list(words["fields"].items())
check("Felder gibt es im Terminal", all(k in FIELDS for k, _w in rows), rows)
check("Elemente gibt es im Web", all(f'id="{w["el"]}"' in html for _k, w in rows)
      and all(f'id="{w["el"]}"' in side for w in words["hm"]))
keys = [k for w in [w for _k, w in rows] + words["hm"]
        for k in [w["label"], *w["words"], *([w["section"]] if "section" in w else [])]]
check("Sprachschlüssel gibt es", [k for k in keys if k not in de] == [], [k for k in keys if k not in de])

for f in sorted((ROOT / "nico/static/lang").glob("*.json")):
    d = json.loads(f.read_text(encoding="utf-8"))
    word = re.split(r"[ ：]", d["nsearch.placeholder"].rstrip("）"))[-1].lower()
    check(f"{f.stem}: das Beispiel im Suchfeld ({word}) findet Druckdienst und Avahi",
          word in (d["field.printing"] + d["term.info.printing"]).lower() and word in d["term.info.avahi"].lower())

print("2. Letzte Suche")
check("anfangs leer", client.get("/api/search/last?of=nico") == {"q": ""})
client.get("/api/search/last?of=nico&q=drucker")
check("gemerkt", client.get("/api/search/last?of=nico") == {"q": "drucker"})
check("getrennt von der Config-Suche", client.get("/api/search/last")["q"] == "")

print("3. NiCo Terminal")
real = client.request
client.request = lambda m, path, body=None, timeout=60: (
    {"status": "none"} if path.startswith("/api/symlink/status") else real(m, path, body, timeout))


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(170, 50)) as p:
        async def until(cond, secs=6.0):
            for _ in range(int(secs / 0.05)):
                if cond():
                    return True
                await p.pause(0.05)
            return False
        await p.pause(1.0)
        check("im Tools-Menü", any(o == "nicosearch" for o, _l in app._tools_items()))
        entries = app._nico_entries()
        bad = [e["label"] for e in entries if not e["label"] or "{0}" in e["label"] + e["group"]]
        check("kein Eintrag ohne Namen oder mit Platzhalter", bad == [], bad)

        def hits(q):
            return [(g["title"], r["text"]) for g in nico_matches(entries, q) for r in g["rows"]]
        check("Drucker findet Druckdienst und Avahi", {T["field.printing"], T["field.avahi"]}
              <= {n for _g, n in hits("drucker")}, hits("drucker"))
        check("NixOS-Name", T["field.printing"] in [n for _g, n in hits("services.printing")], hits("services.printing"))
        check("Sprache: NiCo getrennt vom System", len({g for g, _n in hits("sprache")}) > 1, hits("sprache"))

        async def jump(q, group, name):
            app._menu_choice("nicosearch")
            await until(lambda: isinstance(app.screen, SearchWindow))
            w = app.screen
            w.query_one("#sw-q").value = q
            w._search()
            await p.pause(0.2)
            i = next(i for i, e in enumerate(w.picks) if e and
                     str(w.query_one("#sw-hits").get_option_at_index(i).prompt).strip().startswith(name)
                     and group in [str(w.query_one("#sw-hits").get_option_at_index(j).prompt)
                                   for j in range(i) if w.picks[j] is None][-1])
            w.query_one("#sw-hits").highlighted = i
            w.query_one("#sw-hits").focus()
            await p.press("enter")
            await until(lambda: not isinstance(app.screen, SearchWindow))
            await p.pause(0.8)

        await jump("podman", T["sec.virtualization"], T["field.podman"])
        check("Feld: Cursor darin", app.focused is not None and app.focused.id == "f-podman", app.focused)
        await jump("rootless", T["sec.virtualization"], T["field.dockerRootless"])
        check("abhängiges Feld: der Schalter davor", app.focused.id == "f-docker", app.focused)
        app.sec_cfg = {"filter": "non-empty", "hidden": []}
        app._apply_section_filter()
        await p.pause(0.3)
        await jump("libvirtd", T["sec.virtualization"], T["field.libvirtd"])
        check("ausgeblendetes Kapitel: Feld trotzdem offen", app.focused.id == "f-libvirtd", app.focused)

        label = T["admin.sections.rowLabel"]
        await jump(label, T["admin.settings.rubrikAppearance"], label)
        check("Einstellung: Cursor in der Zeile", isinstance(app.screen, SettingsScreen)
              and app.focused is not None and app.focused.id == "a-sections", app.focused)
        await p.press("escape")
        await p.pause(0.3)

        await jump(T["header.nixosDryRun"], "NixOS", T["header.nixosDryRun"])
        m = app.screen
        check("Menü offen, Eintrag markiert, nicht ausgeführt", isinstance(m, MenuScreen)
              and m.items[m.query_one("#menu").highlighted][0] == "dryrun", m)
        await p.press("escape")

        app._menu_choice("nicosearch")
        await until(lambda: isinstance(app.screen, SearchWindow))
        check("Begriff ist noch da", app.screen.query_one("#sw-q").value == T["header.nixosDryRun"])


asyncio.run(run())
finish()
