"""Test: Anfangspasswort als Hash, Klartext-Hinweis, entfernte Benutzer
(Martin, 2026-12-28).

1. mkpasswd liefert einen yescrypt-Hash, der sich mit demselben Salz
   nachrechnen lässt (Passwort über stdin, auch mit Leerzeichen).
2. initialHashedPassword: Import ins Formularfeld, Schreiben, mehrfaches
   Speichern unverändert; kein zweites Mal im Freitext.
3. Klartext bleibt Klartext (NiCo ändert nichts von sich aus); beide in
   einer Datei bleiben beide.
4. Ein Hash, der kein einfacher Text ist (Variable), bleibt im Freitext.
5. Validator user_plain_password: Klartext gemeldet, leeres Gastkonto,
   Hash und Kommentar nicht; versioniert mit Hinweis auf die Historie.
6. Validator user_removed: entfernt wird, wer in declarative-users steht
   und in der Config fehlt; bei mutableUsers = false auch ein von Hand
   angelegter; Systembenutzer und die Build-Konten nixbld* (ab 30001, von
   NixOS selbst angelegt) nie; alle in einer Meldung, mehr als fünf Namen
   als Liste (Martin, 2026-12-28: 34 Einzelmeldungen); `${username}` macht
   die Regel still.
7. /api/users/hash: Hash zurück, leeres Passwort abgelehnt, CSRF nötig.

Läuft ohne Browser.
"""
import pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from nico import generator, importer, userpass
from nico import validator as v

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


print("1. mkpasswd")
h = userpass.hash_password("geheim 1")
check("yescrypt-Hash", h.startswith("$y$") and userpass.is_hash(h), h)
salt = h.rsplit("$", 1)[0]
again = subprocess.run([userpass._tool(), "-m", "yescrypt", "-S", salt, "geheim 1"],
                       capture_output=True, text=True).stdout.strip()
check("mit demselben Salz nachgerechnet gleich", again == h, again)
check("zweimal gehasht verschieden (Salz)", userpass.hash_password("geheim 1") != h)
for bad in ("", "a\nb"):
    try:
        userpass.hash_password(bad); check(f"abgelehnt: {bad!r}", False)
    except userpass.PasswordHashError:
        check(f"abgelehnt: {bad!r}", True)
check("Klartext ist kein Hash", not userpass.is_hash("geheim"))

H = "$y$j9T$WCHAtcDfhYwYDlut29gnj.$S0/nOWvtira8k91uUOUq7OSfRDHSKy.kHczKp.kzTQ9"
BASE = '''{ config, pkgs, ... }:
{
  networking.hostName = "nixos";

  users.users.martin = {
    isNormalUser = true;
    PW
    extraGroups = [ "wheel" ];
  };

  users.users.anna = {
    isNormalUser = true;
    PW2
  };

  system.stateVersion = "25.11";
}
'''

def conf(pw, pw2='initialPassword = "x";'):
    return BASE.replace("PW2", pw2).replace("PW", pw)


def martin(data):
    """martin as the form holds him - the importer may take anna first."""
    if data.get("username") == "martin":
        return {"initial_password": data.get("user_initial_password"),
                "hashed_password": data.get("user_initial_hashed_password"),
                "extra_nix": data.get("user_extra_nix") or ""}
    eu = next(u for u in data.get("extra_users") or [] if u.get("username") == "martin")
    return {**eu, "extra_nix": eu.get("extra_nix") or ""}

print("\n2. initialHashedPassword")
data = importer.parse_config(conf(f'initialHashedPassword = "{H}";', f'initialHashedPassword = "{H}";'))
check("Hauptnutzer: Hash im Feld", data.get("user_initial_hashed_password") == H, data.get("user_initial_hashed_password"))
check("kein Klartext", not data.get("user_initial_password"))
check("nicht im Freitext", "initialHashedPassword" not in (data.get("user_extra_nix") or ""), data.get("user_extra_nix"))
eu = (data.get("extra_users") or [{}])[0]
check("weiterer Nutzer: Hash im Feld", eu.get("hashed_password") == H, eu)
check("weiterer Nutzer: nicht im Freitext", "initialHashedPassword" not in (eu.get("extra_nix") or ""))
out = generator.generate_configuration_nix(data)
check("Hash wieder in der Datei, zweimal", out.count(f'initialHashedPassword = "{H}";') == 2, out)
check("kein initialPassword", "initialPassword" not in out)
prev = out
for runde in (2, 3):
    nxt = generator.generate_configuration_nix(importer.parse_config(prev))
    check(f"Runde {runde} identisch", nxt == prev)
    prev = nxt

print("\n3. Klartext bleibt Klartext, beide bleiben beide")
data = importer.parse_config(conf('initialPassword = "geheim";'))
check("Klartext im Feld", martin(data)["initial_password"] == "geheim", martin(data))
check("kein Hash erfunden", not martin(data).get("hashed_password"))
out = generator.generate_configuration_nix(data)
check("Klartext unverändert geschrieben", 'initialPassword = "geheim";' in out and "initialHashedPassword" not in out)
data = importer.parse_config(conf(f'initialPassword = "geheim";\n    initialHashedPassword = "{H}";'))
out = generator.generate_configuration_nix(data)
check("beide geschrieben", 'initialPassword = "geheim";' in out and f'initialHashedPassword = "{H}";' in out, out)

print("\n4. Hash als Ausdruck bleibt im Freitext")
data = importer.parse_config(conf('initialHashedPassword = builtins.readFile ./pw;'))
check("nicht im Feld", not martin(data).get("hashed_password"))
check("im Freitext erhalten", "builtins.readFile ./pw" in martin(data)["extra_nix"], martin(data))
out = generator.generate_configuration_nix(data)
check("in der Datei erhalten", "initialHashedPassword = builtins.readFile ./pw;" in out, out)

print("\n5. Validator user_plain_password")
with tempfile.TemporaryDirectory() as d:
    p = pathlib.Path(d)
    (p / "configuration.nix").write_text(BASE.replace("PW2", f'initialHashedPassword = "{H}";')
        .replace("PW", 'initialPassword = "geheim";')
        .replace("  system.stateVersion",
                 '  users.users.gast = { isNormalUser = true; initialPassword = ""; };\n'
                 '  # users.users.alt.initialPassword = "kommentar";\n'
                 '  users.users.bob.password = "auch";\n  system.stateVersion'))
    f = v._rule_user_plain_password(d, {}, False)
    names = sorted(x.params[0] for x in f)
    check("martin und bob gemeldet, sonst niemand", names == ["bob", "martin"], names)
    check("als Hinweis", all(x.severity == "info" for x in f))
    check("ohne Versionierung: einfacher Hinweis",
          {x.detail_key for x in f} == {"validator.d.user_plain_password"})
    (p / ".git").mkdir()
    f = v._rule_user_plain_password(d, {}, False)
    check("versioniert: mit Historie", {x.detail_key for x in f} == {"validator.d.user_plain_password_git"})

print("\n6. Validator user_removed")
real = (v.running_host, v._system_uids, v._declarative_users_here, v._mutable_users_off)
try:
    v.running_host = lambda: ""
    nixbld = {f"nixbld{i}": 30000 + i for i in range(1, 33)}
    v._system_uids = lambda: {"martin": 1000, "anna": 1001, "otto": 1002, "hand": 1003,
                              "avahi": 991, "root": 0, "nobody": 65534, **nixbld}
    v._declarative_users_here = lambda: {"martin", "anna", "otto", "avahi", *nixbld}
    v._mutable_users_off = lambda d: False
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / "configuration.nix").write_text(conf('initialPassword = "x";'))
        f = v._rule_user_removed(d, {}, False)
        check("nur otto gemeldet, keine nixbld-Konten", len(f) == 1 and f[0].items == ["otto"],
              [x.items for x in f])
        check("als Warnung", all(x.severity == "warning" for x in f))
        check("Anzahl und Namen in der Meldung", f and f[0].params == [1, "otto"], f and f[0].params)
        v._mutable_users_off = lambda d: True
        f = v._rule_user_removed(d, {}, False)
        check("mutableUsers = false: auch von Hand angelegt, eine Meldung",
              len(f) == 1 and f[0].items == ["hand", "otto"], [x.items for x in f])
        check("… mit eigenem Hinweis", f and f[0].detail_key == "validator.d.user_removed_immutable")
        v._mutable_users_off = lambda d: False
        many = {f"u{i}": 1100 + i for i in range(7)}
        v._system_uids = lambda: {"martin": 1000, "anna": 1001, **many, **nixbld}
        v._declarative_users_here = lambda: {"martin", "anna", *many, *nixbld}
        f = v._rule_user_removed(d, {}, False)
        check("sieben Benutzer: eine Meldung mit allen in der Liste",
              len(f) == 1 and len(f[0].items) == 7, [x.items for x in f])
        check("… die Meldung nennt fünf und „…“",
              f and f[0].params == [7, "u0, u1, u2, u3, u4, …"], f and f[0].params)
        from nico import config_manager, hostread
        own, allowed = config_manager.is_own, hostread.allowed
        config_manager.is_own = lambda _d: True      # this machine's config, released
        hostread.allowed = lambda _k: True
        try:
            rows = v.run_validation(d, {r.id: r.id == "user_removed" for r in v.ALL_RULES}, {})
        finally:
            config_manager.is_own, hostread.allowed = own, allowed
        check("… die Liste geht mit an die Oberfläche",
              [r.get("items") for r in rows if r["rule_id"] == "user_removed"]
              == [sorted(many)], rows)
        v._mutable_users_off = lambda d: False
        (pathlib.Path(d) / "configuration.nix").write_text(
            conf('initialPassword = "x";').replace("users.users.anna", "users.users.${username}"))
        check("${username}: still", v._rule_user_removed(d, {}, False) == [])
    v.running_host = lambda: "nix-laptop"
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / "configuration.nix").write_text(conf('initialPassword = "x";'))
        f = v._rule_user_removed(d, {}, False, host="nix-desktop")
        check("anderer Host: kann hier nicht geprüft werden",
              [x.message_key for x in f] == ["validator.f.host_other"], [x.message_key for x in f])
finally:
    v.running_host, v._system_uids, v._declarative_users_here, v._mutable_users_off = real

print("\n7. /api/users/hash")
from nico.server import create_app
app = create_app()
c = app.test_client()
tok = app.config["NICO_CSRF"]
r = c.post("/api/users/hash", json={"password": "geheim"}, headers={"X-CSRF-Token": tok})
check("Hash zurück", r.status_code == 200 and userpass.is_hash(r.get_json().get("hash", "")), r.get_json())
r = c.post("/api/users/hash", json={"password": ""}, headers={"X-CSRF-Token": tok})
check("leer abgelehnt", r.status_code == 400 and r.get_json().get("error") == userpass.ERR_HASH, r.get_json())
r = c.post("/api/users/hash", json={"password": "geheim"})
check("ohne CSRF abgelehnt", r.status_code in (400, 403), r.status_code)

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
