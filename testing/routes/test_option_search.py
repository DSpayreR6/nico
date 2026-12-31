"""Test: „Optionen durchsuchen“ (Martin, 2026-12-31) – Suche in der Liste der
Optionsinfo (optionlist.OptionList.search), Route, gemerkte Suche und das
Fenster in NiCo Terminal. `nix eval` ist nachgebildet, ohne Nix-Store.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, json, subprocess

from terminal_env import CO, check, client, finish
from nico import hostread, optionlist
from nico.terminal.app import (Choice, NicoTerminal, OptionView, SearchWindow, T, mark_terms)

NIXOS = [
    {"name": "services.openssh.enable", "type": "boolean", "default": {"_type": "literalExpression", "text": "false"},
     "example": True, "description": "Whether to enable the {option}`OpenSSH` secure shell daemon."},
    {"name": "services.openssh.ports", "type": "list of 16 bit unsigned integer", "default": [22], "example": None,
     "description": "Specifies on which ports the SSH daemon listens."},
    {"name": "services.openssh.banner", "type": "null or string", "default": None, "example": None,
     "description": "Message to display to the remote user."},
    {"name": "programs.ssh.package", "type": "package", "default": None, "example": None, "description": "The package [b]used[/b]."},
    {"name": "services.fail2ban.jails", "type": "attribute set", "default": {}, "example": None,
     "description": "Jails, for example for openssh."},
    {"name": "users.users.<name>.uid", "type": "null or signed integer", "default": None, "example": None,
     "description": "The account UID."},
] + [{"name": f"many.item{i:03}", "type": "string", "default": "", "example": None, "description": "x"} for i in range(130)]
HM = [{"name": "programs.ssh.enable", "type": "boolean", "default": False, "example": None, "description": "SSH client."}]
_real_run = subprocess.run
nix = {"calls": 0, "hm": True}
def fake_run(cmd, *a, **kw):
    if not cmd or cmd[0] != "nix":
        return _real_run(cmd, *a, **kw)
    nix["calls"] += 1
    hm = "home-manager.users" in cmd[-1]
    if hm and not nix["hm"]:
        return subprocess.CompletedProcess(cmd, 1, "", "error: attribute 'home-manager' missing")
    return subprocess.CompletedProcess(cmd, 0, json.dumps(HM if hm else NIXOS), "")
optionlist.subprocess.run = fake_run

def post(url, body):
    return client.request("POST", url, body)

def find(q, kind="nixos"):
    return [r["name"] for r in post("/api/options/search", {"q": q, "kind": kind}).get("rows", [])]

config = CO.read_text(encoding="utf-8")

print("1. Freigabe und Liste")
check("ohne Freigabe: abgelehnt, nix nicht aufgerufen",
      post("/api/options/search", {"q": "ssh"}).get("error") == hostread.ERR_OFF and nix["calls"] == 0)
post("/api/options/answer", {"yes": True})
check("Liste fehlt: stale", post("/api/options/search", {"q": "ssh"}).get("stale") is True)
post("/api/options/prepare", {"kind": "nixos"})

print("2. Suchen")
r = find("openssh")
check("enable zuerst, Namen vor Beschreibung", r == ["services.openssh.enable", "services.openssh.banner",
      "services.openssh.ports", "services.fail2ban.jails"], r)
check("mehrere Wörter: alle", find("ssh port") == ["services.openssh.ports"], find("ssh port"))
check("ein Wort im Namen, eins in der Beschreibung", find("openssh daemon")
      == ["services.openssh.enable", "services.openssh.ports"], find("openssh daemon"))
check("Wortanfang vor Wortmitte", find("ssh")[0] == "programs.ssh.package", find("ssh"))
check("ganzer Namensteil vor Anfang vor Mitte", [r["name"] for r in optionlist.OptionList(
    [{"name": n} for n in ("services.dockerRegistry.enable", "a.mydocker", "virtualisation.docker.enable")]).search("docker")["rows"]]
    == ["virtualisation.docker.enable", "services.dockerRegistry.enable", "a.mydocker"])
check("groß/klein egal", find("OpenSSH") == r)
check("Pfad wie in der Config", find("users.users.anna.uid") == ["users.users.<name>.uid"], find("users.users.anna.uid"))
check("Rollen-Zeichen zählen nicht als Text", find("{option}") == [], find("{option}"))
check("leer und Unsinn: nichts", find("  ") == [] and find("qqxxyy") == [])
d = post("/api/options/search", {"q": "many"})
check("höchstens 100, Gesamtzahl stimmt", len(d["rows"]) == 100 and d["total"] == 130, (len(d["rows"]), d["total"]))

print("3. Letzte Suche")
check("anfangs beide Bereiche an", client.get("/api/search/last?of=options") == {"q": "", "nixos": True, "hm": True})
client.get("/api/search/last?of=options&q=ssh&nixos=1&hm=0")
check("gemerkt, samt Schaltern", client.get("/api/search/last?of=options") == {"q": "ssh", "nixos": True, "hm": False})
check("getrennt von „In NiCo suchen“", client.get("/api/search/last?of=nico") == {"q": ""})
client.get("/api/search/last?of=options&q=&nixos=1&hm=1")

check("Markieren: Sonderzeichen sind Text", mark_terms("a.b (c", ["(c", "."]) == [(1, 2), (4, 6)])

print("4. NiCo Terminal")
post("/api/options/answer", {"yes": False})
optionlist.clear()
nix.update(calls=0, hm=False)
real = client.request
client.request = lambda m, path, body=None, timeout=60: (
    {"status": "none"} if path.startswith("/api/symlink/status") else real(m, path, body, timeout))


async def run():
    app = NicoTerminal(client)
    copied = []
    app.copy_to_clipboard = copied.append
    async with app.run_test(size=(150, 45)) as p:
        async def until(cond, secs=10.0):
            for _ in range(int(secs / 0.05)):
                if cond():
                    return True
                await p.pause(0.05)
            return False
        await p.pause(1.0)
        app._menu_choice("optsearch")
        check("ohne Freigabe: Frage", await until(lambda: isinstance(app.screen, Choice)), app.screen)
        await p.click("#ch-no")
        await p.pause(0.4)
        check("Nein: kein Fenster", not isinstance(app.screen, SearchWindow)
              and client.request("GET", "/api/options/state")["allowed"] is False, app.screen)
        app._menu_choice("optsearch")
        await until(lambda: isinstance(app.screen, Choice))
        await p.click("#ch-yes")
        check("Ja: Fenster", await until(lambda: isinstance(app.screen, SearchWindow)), app.screen)
        w = app.screen

        def rows():
            o = w.query_one("#sw-hits")
            return [str(o.get_option_at_index(i).prompt) for i in range(o.option_count)]

        async def search(q):
            w.query_one("#sw-q").value = q
            w._search()
            await until(lambda: app.screen is w and str(w.query_one("#sw-status").render()))
            await p.pause(0.2)
        await search("printing openssh")
        await search("openssh")
        r = rows()
        check("Treffer mit Beschreibung ohne Rollen-Zeichen", any("services.openssh.enable" in x
              and "`OpenSSH` secure" in x for x in r), r)
        check("ohne Home Manager: Grund statt Fehler", any(T["errors.ERR_OPT_NO_HM"][:30] in x for x in r), r)
        n = nix["calls"]
        await search("ssh")
        check("nix nicht bei jeder Suche neu", nix["calls"] == n, (n, nix["calls"]))
        await search("openssh")
        o = w.query_one("#sw-hits")
        o.focus()
        await p.press("enter")
        check("Treffer öffnet die Option", await until(lambda: isinstance(app.screen, OptionView)), app.screen)
        text = str(app.screen._text())
        check("Typ, Standard, Beschreibung", all(x in text for x in ("services.openssh.enable", "boolean", "false", "daemon")), text)
        await p.click("#ov-copy")
        await p.pause(0.2)
        check("Name kopiert", copied == ["services.openssh.enable"], copied)
        await p.click("#ov-line")
        await p.pause(0.2)
        check("Zeile kopiert", copied[1:] == ["services.openssh.enable = true;"] and copied[1] in text, copied)
        await p.click("#ov-panel")
        check("zum Panel-Feld", await until(lambda: app.focused is not None
              and str(app.focused.id).startswith("f-") and "openssh" in app.focused.id.lower()
              or app.focused is not None and app.focused.id == "f-ssh"), app.focused)
        check("Fenster zu", not isinstance(app.screen, (SearchWindow, OptionView)), app.screen)

        app._menu_choice("optsearch")
        await until(lambda: isinstance(app.screen, SearchWindow))
        w = app.screen
        check("Begriff ist noch da", w.query_one("#sw-q").value == "openssh")
        await p.pause(0.5)
        await search("programs.ssh")
        w.query_one("#sw-hits").focus()
        await p.press("enter")
        await until(lambda: isinstance(app.screen, OptionView))
        check("ohne Feld kein Knopf", not app.screen.query("#ov-panel"))
        check("Klammern bleiben Text", "[b]used[/b]" in str(app.screen._text()))
        await p.press("escape")
        await p.pause(0.2)
        check("Esc: zurück zur Liste", app.screen is w, app.screen)
        for k in ("nixos", "hm"):
            w.query_one(f"#sw-on-{k}").value = False
        check("kein Bereich: Hinweis", await until(lambda: T["osearch.noArea"] in str(w.query_one("#sw-status").render())))


asyncio.run(run())
check("Config unverändert", CO.read_text(encoding="utf-8") == config)
finish()
