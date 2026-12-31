"""Test: `<user-input>` als Platzhalter für fehlende Werte (Martin, 2026-12-31).

Geprüft: Zeile zu einer Option (userinput.option_line), von Nix gelesen;
Stellen außerhalb von Kommentaren; Regel user_input mit Datei, Zeile und
Sperre; NiCo Terminal: rote Markierung, Gate ohne „trotzdem“.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, shutil, subprocess

from terminal_env import CO, cfg, check, client, finish
from nico import userinput as u
from nico.terminal.app import NicoTerminal, NixText, T, ValidationResults, missing_style

print("1. Zeile zu einer Option")
def line(name, kind, example=None, **kw):
    return u.option_line({"name": name, "type": kind, "example": example, **kw})
WANT = [
    (("services.printing.enable", "boolean", "true"), "services.printing.enable = true;"),
    (("a.b", "null or boolean"), "a.b = true;"),
    (("time.timeZone", "null or string without spaces", '"America/New_York"'),
     'time.timeZone = "<user-input>"; # e.g. "America/New_York"'),
    (("a.drivers", "list of absolute path", "with pkgs; [ hplip ]"), "a.drivers = [ <user-input> ]; # e.g. with pkgs; [ hplip ]"),
    (("a.ports", "list of 16 bit unsigned integer", "[\n  22\n  80\n]"), "a.ports = [ <user-input> ]; # e.g. [ 22 80 ]"),
    (("a.groups", "null or (list of string)"), 'a.groups = [ "<user-input>" ];'),
    (("a.settings", "open submodule of (JSON value)"), 'a.settings = { "<user-input>" = <user-input>; };'),
    (("a.mode", 'null or one of "x", "y"'), 'a.mode = "<user-input>"; # one of "x", "y"'),
    (("users.users.<name>.uid", "null or signed integer"), 'users.users."<user-input>".uid = <user-input>;'),
    (("swapDevices.*.device", "string"), 'swapDevices = [ { device = "<user-input>"; } ];'),
    (('boot.sysctl."net.core.x"', "signed integer"), 'boot.sysctl."net.core.x" = <user-input>;'),
    (("a.text", "string", "''\n  zwei\n  Zeilen\n''"), 'a.text = "<user-input>";'),
]
for args, want in WANT:
    check(want, line(*args) == want, line(*args))
check("nur lesbar: keine Zeile", line("a.b", "string", readOnly=True) == "")
if shutil.which("nix-instantiate"):
    text = "[" + "\n".join("{ %s\n}" % w for _a, w in WANT) + "]"
    r = subprocess.run(["nix-instantiate", "--parse", "-E", text], capture_output=True, text=True)
    check("Nix kann alle lesen", r.returncode == 0, r.stderr)

print("2. Stellen")
TEXT = """{
  a = <user-input>; # <user-input>
  b = "# <user-input>";
  /* <user-input>
     <user-input> */
  # c = <user-input>;
  d = [ <user-input> <user-input> ];
}
"""
check("ohne Kommentare, jede Zeile einmal", u.lines(TEXT) == [2, 3, 7], u.lines(TEXT))
check("vier Stellen", len(u.spans(TEXT)) == 4 and all(TEXT[a:b] == u.MARK for a, b in u.spans(TEXT)))

print("3. Regel")
good = CO.read_text(encoding="utf-8")
def found(host=None):
    return [f for f in client.request("POST", "/api/validate", {"host": host})["findings"] if f["rule_id"] == "user_input"]
check("saubere Config: nichts", found() == [], found())
CO.write_text(good.rstrip().rstrip("}") + "  time.timeZone = \"<user-input>\";\n}\n", encoding="utf-8")
no = CO.read_text(encoding="utf-8").split("<user-input>")[0].count("\n") + 1
f = found()
check("rot, gesperrt, mit Datei und Zeile", len(f) == 1 and f[0]["severity"] == "error" and f[0]["blocks"] is True
      and f[0]["params"] == ["configuration.nix", str(no)], f)
others = [x for x in client.request("POST", "/api/validate", {})["findings"] if x["rule_id"] != "user_input"]
check("andere Funde sperren nicht", not any(x["blocks"] for x in others), others)
for h in ("eins", "zwei"):
    (cfg / "hosts" / h).mkdir(parents=True)
    (cfg / "hosts" / h / "default.nix").write_text("{ }\n", encoding="utf-8")
(cfg / "hosts" / "zwei" / "default.nix").write_text("{ a = <user-input>; }\n", encoding="utf-8")
check("anderer Host zählt nicht", [x["params"][0] for x in found("eins")] == ["configuration.nix"], found("eins"))
check("eigener Host zählt", len(found("zwei")) == 2, found("zwei"))
shutil.rmtree(cfg / "hosts")

print("4. NiCo Terminal")
real = client.request
client.request = lambda m, path, body=None, timeout=60: (
    {"status": "none"} if path.startswith("/api/symlink/status") else real(m, path, body, timeout))


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 45)) as p:
        await p.pause(1.0)
        ed = app.query_one("#raw-editor", NixText)
        ed.load_text(TEXT)
        def marked(i):
            return [(s.start, s.end) for s in ed.get_line(i).spans if s.style == missing_style()]
        check("Editor: rot, Kommentar nicht", marked(1) == [(6, 18)] and marked(5) == [] and len(marked(6)) == 2,
              [marked(i) for i in range(8)])
        ed.load_text("ä = " + u.MARK)
        check("nach Änderung neu, Umlaut davor", marked(0) == [(4, 16)], marked(0))

        async def gate(mode):
            out = []
            async def flow():
                out.append(await app._validation_gate([], mode))
            app.run_worker(flow())
            for _ in range(100):
                await p.pause(0.05)
                if isinstance(app.screen, ValidationResults):
                    break
            return out
        for mode in ("switch", "dryrun"):
            out = await gate(mode)
            text = " ".join(str(w.render()) for w in app.screen.query("Static"))
            check(f"{mode}: Fund und Grund", "configuration.nix" in text and u.MARK in text, text)
            check(f"{mode}: kein „trotzdem“", isinstance(app.screen, ValidationResults) and not app.screen.query("#force"))
            app.screen.query_one("#cancel").press()
            await p.pause(0.3)
            check(f"{mode}: Bau startet nicht", out == [False], out)
        CO.write_text("{ a = ; }\n", encoding="utf-8")
        await gate("switch")
        check("anderer Fehler: „trotzdem“ bleibt", bool(app.screen.query("#force")))
        await p.press("escape")


asyncio.run(run())
finish()
