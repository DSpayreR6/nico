"""Test: „Host … kann hier nicht geprüft werden" nur einmal pro Lauf.

Hintergrund (2026-12-25, README-Bilder): Jede Regel, die den laufenden
Rechner liest, meldet bei einem anderen Host für sich, dass sie ihn hier
nicht prüfen kann. Mit vier solchen Regeln stand derselbe Satz viermal im
Validator-Ergebnis. run_validation fasst sie jetzt zu einem Hinweis
zusammen; die übersprungenen Prüfungen stehen im Detail.

Läuft ohne Server und ohne Browser.
"""
import pathlib, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from nico import validator, hostread, config_manager  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


def other(rule_id, key):
    def fn(nixos_dir, config, is_flake, host):
        return [validator.Finding(rule_id=rule_id, severity="info", message="x",
                                  message_key=key, params=[host, "nix-desktop"])]
    return fn


def plain(nixos_dir, config, is_flake, host):
    return [validator.Finding(rule_id="hm_allowunfree", severity="warning",
                              message="y", message_key="validator.f.something")]


FAKES = {
    "user_uid_system": other("user_uid_system", "validator.f.host_other"),
    "group_gid_system": other("group_gid_system", "validator.f.host_other"),
    "btrfs_without_btrfs": other("btrfs_without_btrfs",
                                 "validator.f.btrfs_without_btrfs.other_host"),
    "swap_in_snapshot": other("swap_in_snapshot",
                              "validator.f.swap_in_snapshot.other_host"),
    "hm_allowunfree": plain,
}


def run(fakes):
    tmp = tempfile.mkdtemp(prefix="nico-ho-")
    orig = (validator._RULE_FNS, hostread.allowed, config_manager.is_own)
    validator._RULE_FNS = fakes
    hostread.allowed = lambda kind: True
    config_manager.is_own = lambda d: True
    try:
        enabled = {r.id: (r.id in fakes) for r in validator.ALL_RULES}
        return validator.run_validation(tmp, enabled, {}, host="nix-vm")
    finally:
        validator._RULE_FNS, hostread.allowed, config_manager.is_own = orig


print("Vier Regeln, anderer Host")
res = run(FAKES)
ho = [f for f in res if "other_host" in f["message_key"] or f["message_key"] == "validator.f.host_other"]
check("genau ein „kann hier nicht geprüft werden“", len(ho) == 1, len(ho))
check("Text mit Host und diesem Rechner",
      ho and ho[0]["params"] == ["nix-vm", "nix-desktop"], ho and ho[0]["params"])
check("Detail nennt die übersprungenen Prüfungen",
      ho and all(validator.RULE_MAP[r].label in ho[0]["detail"]
                 for r in ("user_uid_system", "btrfs_without_btrfs", "swap_in_snapshot")),
      ho and ho[0]["detail"])
check("übersetzbarer Detail-Schlüssel", ho and ho[0]["detail_key"] == "validator.d.host_other")
check("anderer Befund bleibt", any(f["message_key"] == "validator.f.something" for f in res))
check("Reihenfolge: Hinweis an Stelle des ersten",
      [f["message_key"] for f in res][:2].count("validator.f.host_other") == 1)

print("Eine Regel, anderer Host")
res = run({"user_uid_system": FAKES["user_uid_system"]})
check("einzelner Hinweis bleibt unverändert",
      len(res) == 1 and res[0]["rule_id"] == "user_uid_system", res)

if fails:
    print(f"\n{len(fails)} FEHLER")
    sys.exit(1)
print("\nAlle Prüfungen bestanden.")
