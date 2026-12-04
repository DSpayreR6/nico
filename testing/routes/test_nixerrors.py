#!/usr/bin/env python3
"""Nix-Fehlermeldungen in Klartext (nico/nixerrors.py), 2026-12-03.

Martin: „Fehler Datei x, Zeile XY --> …“ statt der rohen Nix-Ausgabe. Geprüft
wird, dass jedes Muster erkannt wird, Store-Pfade auf die eigenen Dateien
zurückgeführt werden (und nixpkgs-Pfade nicht), die Folgefehler
(`1 dependency failed`) verschwinden, ein gescheiterter Bau die letzten Zeilen
seiner Bauausgabe mitbringt und alles Unbekannte im Auffangtatbestand landet.

Der Gittyup-Fall ist echt: Martins Rebuild vom 2026-12-03, Meldungen wörtlich
aus dem Log übernommen.

Lauf: nix-shell shell.nix --run "python testing/routes/test_nixerrors.py"
"""
import pathlib, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from nico import nixerrors as ne
from nico.routes import rebuild as rb

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


H = "abcdefghijklmnopqrstuvwxyz012345"          # 32 Zeichen wie ein Store-Hash
SRC = f"/nix/store/{H}-source"

tmp = tempfile.TemporaryDirectory()
cfg = pathlib.Path(tmp.name)
(cfg / "hosts" / "a").mkdir(parents=True)
for rel in ("configuration.nix", "hosts/a/default.nix", "flake.nix"):
    (cfg / rel).write_text("{ }\n")


def one(text, **kw):
    got = ne.explain_text(text, cfg, **kw)
    return got[0] if got else {}


# ── Gittyup, echt ───────────────────────────────────────────────────────────
print("Gittyup (Rebuild 2026-12-03)")
GITTY = "/nix/store/bdzm7jgfw61vs53s3hj645nv8b666fvb-gittyup-2.0.0.drv"
msgs = [
    "\x1b[31;1merror:\x1b[0m Cannot build '\x1b[35;1m" + GITTY + "\x1b[0m'.\n"
    "       Reason: \x1b[31;1mbuilder failed with exit code 1\x1b[0m.\n"
    "       Output paths:\n"
    "         \x1b[35;1m/nix/store/ld6r4991az2afhj95vaglvbdg4h61fgh-gittyup-2.0.0\x1b[0m",
    "error: Cannot build '/nix/store/g44pq5l783vr075yc43p3n4plpi56zmh-system-path.drv'.\n"
    "       Reason: 1 dependency failed.\n"
    "       Output paths:\n"
    "         /nix/store/dv3vqsx0fvg66bl6zh6wzh9zllwixiga-system-path",
    "error: Cannot build '/nix/store/v0r96r38xrx9985py0c7qpcc6fl9zzk9-nixos-system-nix-desktop-27.05.20261201.c555305.drv'.\n"
    "       Reason: 1 dependency failed.\n"
    "       Output paths:\n"
    "         /nix/store/bddv511sx1i4f8afx361l4r9w0q1i9rl-nixos-system-nix-desktop-27.05.20261201.c555305",
]
tail = ["--   Found libssh2, version 1.11.1",
        "\x1b[31mCMake Error at cmake/FindPkgLibraries.cmake:17 (message):",
        "  could not resolve",
        "  /nix/store/1nlgh3gk1lyn59d1zcw71ksp0x2a15ih-libssh2-1.11.1/lib/libssh2.so",
        "-- Configuring incomplete, errors occurred!"]
got = ne.explain(msgs, cfg, {GITTY: tail})
check("genau ein Befund (Folgefehler weg)", len(got) == 1, got)
g = got[0] if got else {}
check("Code build_failed", g.get("code") == "build_failed", g.get("code"))
check("Paketname ohne Hash", g.get("data", {}).get("drv") == "gittyup-2.0.0", g.get("data"))
check("Bauausgabe hängt an", any("CMake Error" in x for x in g.get("tail", [])), g.get("tail"))
check("Farbcodes entfernt", not any("\x1b" in x for x in g.get("tail", [])), g.get("tail"))
check("keine Datei (liegt nicht in der Config)", "file" not in g, g)

print("CMake-Zeile zählt jetzt als Fehlerzeile")
e = rb._ErrorLines()
check("CMake Error", e.consider_build("\x1b[31mCMake Error at cmake/X.cmake:17 (message):", "gittyup-2"))
check("make: ***", e.consider_build("make[2]: *** [Makefile:12: all] Error 2", "x"))
check("ninja", e.consider_build("ninja: build stopped: subcommand failed.", "x"))
check("normale CMake-Zeile nicht", not e.consider_build("-- Configuring done", "x"))
check("Builder-Zeilen nicht in messages", e.messages == [], e.messages)
e.consider_msg(0, "error: undefined variable 'foo'")
check("nix-Meldung in messages", e.messages == ["error: undefined variable 'foo'"], e.messages)
e.consider_raw("debug: … stderr=\"error: file 'nixos-system' was not found\"")
check("debug-Zeile nicht in messages", len(e.messages) == 1, e.messages)


# ── Muster ──────────────────────────────────────────────────────────────────
print("Muster")
CASES = [
    ("syntax",
     f"error: syntax error, unexpected '}}', expecting ';'\n       at {SRC}/hosts/a/default.nix:12:3:\n"
     "           11|   foo = 1\n           12| }\n             |   ^",
     {"detail": "unexpected '}', expecting ';'"}, ("hosts/a/default.nix", 12, 3)),
    ("option_missing",
     f"error: The option `services.foo.enable' does not exist. Definition values:\n"
     f"       - In `{SRC}/configuration.nix': true",
     {"option": "services.foo.enable"}, ("configuration.nix", 0, 0)),
    ("option_type",
     f"error: A definition for option `networking.firewall.enable' is not of type `boolean'. Definition values:\n"
     f"       - In `{SRC}/configuration.nix': \"yes\"",
     {"option": "networking.firewall.enable", "type": "boolean"}, ("configuration.nix", 0, 0)),
    ("option_conflict",
     f"error: The option `time.timeZone' has conflicting definition values:\n"
     f"       - In `{SRC}/hosts/a/default.nix': \"Europe/Berlin\"\n"
     f"       - In `{SRC}/configuration.nix': \"UTC\"",
     {"option": "time.timeZone"}, ("hosts/a/default.nix", 0, 0)),
    ("option_undefined",
     "error: The option `users.users.x.isNormalUser' was accessed but has no value defined. Try setting the option.",
     {"option": "users.users.x.isNormalUser"}, None),
    ("renamed",
     "error: 'neovim-qt' has been renamed to/replaced by 'neovim-qt-unwrapped'",
     {"old": "neovim-qt", "new": "neovim-qt-unwrapped"}, None),
    ("removed",
     "error: 'gitAndTools' has been removed, use 'git' directly",
     {"name": "gitAndTools"}, None),
    ("undefined_variable",
     f"error: undefined variable 'pkg'\n       at {SRC}/configuration.nix:30:5:",
     {"name": "pkg"}, ("configuration.nix", 30, 5)),
    ("attr_missing",
     f"error: attribute 'gittyupp' missing\n       at {SRC}/configuration.nix:40:7:\n"
     "       Did you mean gittyup?",
     {"name": "gittyupp", "suggest": "gittyup"}, ("configuration.nix", 40, 7)),
    ("pkg_unfree",
     "error: Package ‘vscode-1.95.0’ in /nix/store/" + H + "-source/pkgs/applications/editors/vscode/vscode.nix:250"
     " has an unfree license (‘unfree’), refusing to evaluate.",
     {"pkg": "vscode-1.95.0"}, None),
    ("pkg_insecure",
     "error: Package ‘olm-3.2.16’ in /nix/store/x/default.nix:44 is marked as insecure, refusing to evaluate.",
     {"pkg": "olm-3.2.16"}, None),
    ("pkg_broken",
     "error: Package ‘foo-1.0’ in /nix/store/x/default.nix:9 is marked as broken, refusing to evaluate.",
     {"pkg": "foo-1.0"}, None),
    ("pkg_platform",
     "error: Package ‘bar-2’ in /nix/store/x/default.nix:9 is not available on the requested hostPlatform:",
     {"pkg": "bar-2"}, None),
    ("assertion",
     "error:\n       Failed assertions:\n       - The ‘fileSystems’ option does not specify your root file system.",
     {}, None),
    ("path_missing",
     f"error: path '{SRC}/hosts/b/default.nix' does not exist",
     {"path": "hosts/b/default.nix"}, None),
    ("not_in_git",
     f"error: getting status of '{SRC}/hosts/a/default.nix': No such file or directory",
     {"path": "hosts/a/default.nix"}, None),
    ("hash_mismatch",
     f"error: hash mismatch in fixed-output derivation '/nix/store/{H}-foo-src.drv':\n"
     "         specified: sha256-AAAA\n            got:    sha256-BBBB",
     {"drv": "foo-src", "specified": "sha256-AAAA", "got": "sha256-BBBB"}, None),
    ("download",
     "error: unable to download 'https://example.org/x.tar.gz': HTTP error 404",
     {"url": "https://example.org/x.tar.gz"}, None),
    ("disk_full",
     "error: writing to file: No space left on device", {}, None),
    ("recursion",
     f"error: infinite recursion encountered\n       at {SRC}/configuration.nix:5:3:", {}, ("configuration.nix", 5, 3)),
    ("channel_missing",
     "error: file 'nixpkgs/nixos' was not found in the Nix search path (add it using $NIX_PATH or -I)",
     {"name": "nixpkgs/nixos"}, None),
]
for code, text, data, loc in CASES:
    f = one(text)
    check(f"{code}: erkannt", f.get("code") == code, f.get("code"))
    for k, v in data.items():
        check(f"{code}: {k}", f.get("data", {}).get(k) == v, f.get("data"))
    if loc:
        check(f"{code}: Ort", (f.get("file"), f.get("line"), f.get("col")) == loc,
              (f.get("file"), f.get("line"), f.get("col")))

print("Orte")
f = one(f"error: undefined variable 'x'\n       at {SRC}/lib/attrsets.nix:12:3:")
check("nixpkgs-Pfad ist keine eigene Datei", "file" not in f, f)
f = one(f"error: undefined variable 'x'\n       at {cfg}/hosts/a/default.nix:7:9:")
check("absoluter Config-Pfad (ohne Flake)", (f.get("file"), f.get("line")) == ("hosts/a/default.nix", 7), f)
trace = (f"error:\n       … while evaluating the attribute 'x'\n         at {SRC}/configuration.nix:3:5:\n"
         f"       … while calling 'head'\n         at {SRC}/lib/lists.nix:100:1:\n\n"
         "       error: attribute 'y' missing")
f = one(trace)
check("Trace: innerster eigener Rahmen", (f.get("file"), f.get("line")) == ("configuration.nix", 3), f)
check("Trace: Meldung ist die letzte error:-Zeile", f.get("msg") == "attribute 'y' missing", f.get("msg"))
f = one(f"error: undefined variable 'x'\n       at {SRC}/../etc/passwd.nix:1:1:")
check("„..“ im Pfad wird nicht übernommen", "file" not in f, f)

print("Auffangtatbestand")
f = one("error: something nobody has seen before\n       with a second line")
check("unknown", f.get("code") == "unknown", f.get("code"))
check("unknown: Meldung bereinigt", f.get("msg") == "something nobody has seen before", f.get("msg"))
got = ne.explain_text("error: totally new\nerror: undefined variable 'q'", cfg)
check("bekannter Befund verdrängt unknown", [x["code"] for x in got] == ["undefined_variable"], got)
check("leere Ausgabe: nichts", ne.explain_text("", cfg) == [])
check("Text ohne error: wird trotzdem eingeordnet", one("kaputt")["code"] == "unknown")
check("ohne Config-Verzeichnis kein Absturz", ne.explain_text("error: undefined variable 'q'")[0]["code"]
      == "undefined_variable")
got = ne.explain(["error: undefined variable 'q'"] * 3, cfg)
check("Doppelte zusammengefasst", len(got) == 1, got)
got = ne.explain([f"error: undefined variable 'v{i}'" for i in range(9)], cfg)
check(f"höchstens {ne.MAX_FINDINGS} Befunde", len(got) == ne.MAX_FINDINGS, len(got))

print()
print("ALLES GRÜN" if not fails else f"{len(fails)} FEHLER")
sys.exit(1 if fails else 0)
