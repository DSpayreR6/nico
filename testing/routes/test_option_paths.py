"""Test: NiCos Optionspfade gegen den echten NixOS-Optionssatz.

Hintergrund (Martin, 2026-11-05; manifest.md): NiCo bildet NixOS-Optionspfade von
Hand ab. Benennt NixOS eine um oder entfernt sie, merkt das sonst erst ein
Nutzer. Am 2026-11-08 ist genau das aufgefallen: `boot.initrd.systemd.enable`
schrieb NiCo weiter, nixpkgs lehnte die Option längst ab.

Die Pfade werden aus `importer.py` und `generator.py` gelesen, nicht von Hand
gelistet, sonst veraltet die Liste wie die Abbildung selbst. Zusammengesetzte
Pfade (`users.users.{name}`) und Optionen innerhalb eines Blocks sieht der Test
nicht.

Quelle ist das nixpkgs des laufenden Systems. Ohne dessen lokale Kopie wird der
Test übersprungen.

    python testing/routes/test_option_paths.py            prüfen
    python testing/routes/test_option_paths.py --update   Referenz neu schreiben
    python testing/routes/test_option_paths.py --nixpkgs nixos-unstable
    python testing/routes/test_option_paths.py --nixpkgs nixos-26.11

Läuft ohne Server und Browser, etwa zehn Sekunden.

Vor jedem Release (vorgaben.txt, „Release / Versionierung“, Entscheidung
2026-12-12) läuft er zusätzlich mit `--nixpkgs <ref>` gegen `nixos-unstable`
und die aktuelle Stable. Dann holt Nix diesen Stand aus dem Netz – auf dem
Entwicklerrechner, nie in NiCo. Geprüft wird dasselbe; ein geänderter Typ ist
nur ein Hinweis, denn die Referenz gehört zum nixpkgs des Systems. Dazu wertet
er Configs aus, die der Generator mit allen Panel-Feldern schreibt, und meldet
jede NixOS-Warnung (umbenannte, entfernte, veraltete Option) und jede
verletzte Zusicherung als Fehler. Damit kein Feld fehlt, vergleicht der Test
seine Liste bei jedem Lauf mit den Feldern, die der Generator liest.
"""
import json, pathlib, re, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from nico import validator
from nico.nix_parser import KNOWN_PREFIXES

BASELINE = pathlib.Path(__file__).with_name("option_paths.json")

NIXPKGS_REF = None
if "--nixpkgs" in sys.argv:
    i = sys.argv.index("--nixpkgs")
    NIXPKGS_REF = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
    if not re.fullmatch(r"[\w.-]+", NIXPKGS_REF):
        sys.exit("--nixpkgs braucht einen Branch oder Commit, z. B. nixos-unstable")
    if "--update" in sys.argv:
        # The reference belongs to the system's nixpkgs; another one would
        # make every later run against the system report type changes.
        sys.exit("--update geht nur ohne --nixpkgs")

_PATH = r"[a-zA-Z_][\w-]*(?:\.[a-zA-Z_][\w-]*)+"
_PREFIXES = KNOWN_PREFIXES - {"imports"}

# Names NiCo only reads, so that older configs still import. They may be gone
# from nixpkgs; what they must not do is come back into the generator.
LEGACY_READ_ONLY = {
    "boot.cleanTmpDir",
    "boot.initrd.systemd.enable",
    "boot.tmpOnTmpfs",
    "boot.tmpOnTmpfsSize",
    "hardware.opengl.driSupport32Bit",
    "hardware.opengl.enable",
    "services.xserver.desktopManager.gnome.enable",
    # plasma5 stood here until revision 2026-11-10 (B35): read, consumed and
    # never written – the desktop was gone after the import. It is no longer
    # read and stays a Nix-Brick (test_rev1110_import_values.py).
    # Parent path only to look up `enable` in block form (revision
    # 2026-11-18, finding 15: an explicit false keeps auto-login off).
    "services.xserver.displayManager.autoLogin",
    "services.xserver.displayManager.autoLogin.enable",
    "services.xserver.displayManager.autoLogin.user",
    "services.xserver.displayManager.gdm.enable",
}

# Renamed in nixos-unstable but not yet in the current stable: the new name
# would not build there, so NiCo writes the old one and unstable warns
# (Martin, 2026-12-15). Each entry with the release that ends it – then the
# generator switches to the new name and the old one goes to
# LEGACY_READ_ONLY. Valid only while the stable lacks the new name.
RENAMED_PENDING = {
    "services.xserver.desktopManager.cinnamon.enable": (
        "services.desktopManager.cinnamon.enable", "27.05"),
}

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


def relevant(path: str) -> bool:
    # nixpkgs.url is a flake input, not an option.
    return (path.split(".")[0] in _PREFIXES and not path.startswith("users.users.")
            and path != "nixpkgs.url")


def collect() -> tuple:
    """(read by the importer, written by the generator)."""
    imp = (ROOT / "nico" / "importer.py").read_text(encoding="utf-8")
    gen = (ROOT / "nico" / "generator.py").read_text(encoding="utf-8")
    read = {p for p in re.findall(rf"'({_PATH})'", imp) if relevant(p)}
    written = {p for p in re.findall(rf"""(?:["']|^)\s{{2,}}({_PATH})\s*=""", gen, re.M) if relevant(p)}
    return read, written


def nixpkgs_flake() -> "str | None":
    """Flake reference: the ref from --nixpkgs, else the system's revision."""
    if NIXPKGS_REF:
        return f"github:NixOS/nixpkgs/{NIXPKGS_REF}"
    try:
        info = json.loads(subprocess.run(["nixos-version", "--json"], capture_output=True,
                                         text=True, timeout=10).stdout)
        return f"github:NixOS/nixpkgs/{info['nixpkgsRevision']}"
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None


def run_nix_eval(expr: str, timeout: int = 180) -> "dict | None":
    # Offline unless a ref was asked for: the system's revision is in the
    # store, a branch name has to be resolved and fetched.
    cmd = ["nix", "--extra-experimental-features", "nix-command flakes",
           "eval", "--json", "--impure", "--expr", expr]
    if not NIXPKGS_REF:
        cmd.insert(1, "--offline")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        print(r.stderr[-1500:])
        return None
    return json.loads(r.stdout)


def nix_eval(paths: list) -> "dict | None":
    flake = nixpkgs_flake()
    if flake is None:
        return None
    wanted = json.dumps(json.dumps(paths)).replace("$", "\\$")
    expr = f'''
      let
        f = builtins.getFlake "{flake}";
        lib = f.lib;
        options = (lib.nixosSystem {{
          system = "x86_64-linux";
          modules = [ {{ boot.loader.grub.enable = false;
                        fileSystems."/" = {{ device = "/dev/null"; fsType = "ext4"; }};
                        system.stateVersion = "26.05"; }} ];
        }}).options;
        safe = v: d: let r = builtins.tryEval v; in if r.success then r.value else d;
        describe = p:
          # A path may run on below an option: nix.settings is one option
          # whose type holds the rest. Nothing further is knowable from here.
          let o = builtins.foldl'
                (cur: seg:
                  if cur == null || cur._nicoInside or false then cur
                  else if lib.isOption cur then {{ _nicoInside = true; visible = safe (cur.visible or true) true; }}
                  else cur.${{seg}} or null)
                options (lib.splitString "." p);
          in
          if o == null then {{ kind = "missing"; }}
          else if o._nicoInside or false then {{ kind = "inside"; inherit (o) visible; }}
          else if lib.isOption o then {{
            kind = "option";
            type = safe (o.type.description or "") "";
            visible = safe (o.visible or true) true;
          }}
          else {{ kind = "namespace"; }};
      in {{
        source = f.outPath;
        rev = f.rev or "?";
        release = lib.version;
        paths = lib.genAttrs (builtins.fromJSON {wanted}) describe;
      }}'''
    return run_nix_eval(expr)


# ── Every panel field, for the warnings run (--nixpkgs) ──────────────────────
# Written by hand: a list derived from the defaults would build combinations
# no user can click together. FIELDS_NOT_HERE names what is left out and why;
# the coverage check below fails as soon as the generator reads a field that
# is in neither, so a new field cannot slip past.

FULL_BASE = {
    "hardware_config": True,
    "hostname": "nico-test", "state_version": "25.05",
    "boot_loader": "systemd-boot", "boot_efi_can_touch": True,
    "boot_efi_mount_point": "/boot/efi",
    "boot_config_limit_enabled": True, "boot_config_limit": 5,
    "boot_kernel": "latest", "boot_kernel_manual": "",
    "boot_kernel_params": "quiet splash",
    "plymouth_enabled": True, "plymouth_theme": "bgrt",
    "timezone": "Europe/Berlin", "locale": "en_US.UTF-8", "extra_locale": "de_DE.UTF-8",
    "keyboard_layout": "de", "keyboard_variant": "nodeadkeys", "keyboard_console": "de",
    "networkmanager": True, "ssh": True, "firewall_disable": False,
    "firewall_tcp_enable": True, "firewall_tcp_ports": "22 80",
    "firewall_udp_enable": True, "firewall_udp_ports": "5353",
    "printing": True, "avahi": True, "bluetooth": True, "blueman": True,
    "libinput": True, "fprintd": True, "pcscd": True, "sunshine": True,
    "desktop_environment": "gnome", "autologin_user": "nico",
    "pipewire": True, "pipewire_32bit": True,
    "username": "nico", "user_description": "NiCo Test", "user_initial_password": "x",
    "user_initial_hashed_password": "$y$j9T$abcdefghijklmnop$qrstuvwxyz0123456789ABCDEF",
    "user_uid": "1000", "user_groups": ["wheel", "networkmanager"],
    "user_groups_extra": "audio", "user_shell": "zsh", "user_extra_nix": "linger = true;",
    "guest_user": True,
    "extra_users": [{"username": "anna", "description": "Anna", "uid": "1001",
                     "initial_password": "x", "groups": ["audio"], "shell": "bash",
                     "extra_nix": ""}],
    "allowUnfree": True, "steam": True,
    "appimage": True, "appimage_libs": "libepoxy",
    "firefox": True, "firefox_lang_packs": "de, en-US",
    "firefox_prefs": '"browser.tabs.warnOnClose" = false;',
    "flatpak_enable": True,
    "flatpak_remotes": [{"name": "flathub",
                         "url": "https://dl.flathub.org/repo/flathub.flatpakrepo"}],
    "packages": [{"attr": "git"}], "fonts": ["noto-fonts"], "fonts_extra": "fira-code",
    "flakes": True, "nix_optimize_store": True,
    "nix_gc": True, "nix_gc_frequency": "weekly", "nix_gc_age": "30d",
    "auto_upgrade": True, "auto_upgrade_operation": "boot", "auto_upgrade_nopass": True,
    "enable_all_firmware": True, "cpu_microcode": "intel",
    "opengl": True, "opengl_32bit": True, "zram_swap": True,
    "openrgb": True, "ledger": True, "ratbagd": True,
    "docker": True, "docker_rootless": True,
    "podman": False, "podman_docker_compat": False,
    "virtualbox_host": True, "virtualbox_guest": False, "virtualbox_guest_drag_drop": False,
    "libvirtd": True, "virt_manager": True,
    "smartd": True, "tmp_use_tmpfs": True, "tmp_tmpfs_size": "50%", "tmp_clean_on_boot": True,
    "btrfs_scrub": True, "btrfs_balance": True, "btrfs_balance_frequency": "weekly",
    "btrfs_balance_dusage": 20, "btrfs_balance_musage": 30,
    "snapper_enable": True, "snapper_configs": [{"name": "root", "mountpoint": "/"}],
}

# What excludes the other side gets its own run: one boot loader, one CPU,
# docker or podman with docker compatibility (NixOS refuses both), VirtualBox
# host or guest, and every desktop once.
FULL_RUNS = {
    "gnome": {},
    "kde": {"desktop_environment": "kde", "boot_loader": "grub", "cpu_microcode": "amd",
            "boot_kernel": "manual", "boot_kernel_manual": "linuxPackages_zen",
            "user_shell": "fish", "docker": False, "docker_rootless": False,
            "podman": True, "podman_docker_compat": True,
            "virtualbox_host": False, "virtualbox_guest": True,
            "virtualbox_guest_drag_drop": True},
    "xfce": {"desktop_environment": "xfce", "user_shell": "nushell", "boot_kernel": "lts"},
    # i3 brings no XDG portals and NixOS refuses Flatpak without them. NiCo
    # does not add them (Martin, 2026-12-12); the Validator reports it as an
    # error (flatpak_no_portal, test_flatpak_portal.py).
    "i3": {"desktop_environment": "i3", "firewall_disable": True,
           "flatpak_enable": False, "flatpak_remotes": []},
    "sway": {"desktop_environment": "sway"},
    "hyprland": {"desktop_environment": "hyprland"},
    "cinnamon": {"desktop_environment": "cinnamon"},
    "cosmic": {"desktop_environment": "cosmic"},
    # Several desktops (2026-12-15). GNOME + KDE needs the askPassword
    # choice; "none" with X11 switches LightDM off explicitly.
    "gnome+kde": {"desktop_environment": "multi", "desktop_environments": ["gnome", "kde"],
                  "display_manager": "sddm", "ssh_askpass": "kde"},
    "gnome+kde-gdm": {"desktop_environment": "multi", "desktop_environments": ["gnome", "kde"],
                      "display_manager": "gdm", "ssh_askpass": "gnome"},
    "xfce+cinnamon+i3": {"desktop_environment": "multi",
                         "desktop_environments": ["xfce", "cinnamon", "i3"],
                         "display_manager": "lightdm"},
    "gnome+cosmic+hyprland": {"desktop_environment": "multi",
                              "desktop_environments": ["gnome", "cosmic", "hyprland"],
                              "display_manager": "cosmic"},
    "i3+sway-none": {"desktop_environment": "multi", "desktop_environments": ["i3", "sway"],
                     "display_manager": "", "flatpak_enable": False, "flatpak_remotes": []},
}

FIELDS_NOT_HERE = {
    # flake.nix, not configuration.nix
    "_flake_mode": "flake.nix", "flake_arch": "flake.nix",
    "flake_brick_blocks": "flake.nix", "flake_description": "flake.nix",
    "flake_hm_follows": "flake.nix", "flake_hm_input": "flake.nix",
    "flake_hm_module": "flake.nix", "flake_hosts": "flake.nix",
    "flake_nixos_hardware": "flake.nix", "flake_nixpkgs_channel": "flake.nix",
    "flake_plasma_manager": "flake.nix",
    # need the home-manager module, which plain nixpkgs does not have
    "hm_plasma_manager": "Home Manager", "hm_shared_modules_extra": "Home Manager",
    "hm_use_global_pkgs": "Home Manager", "hm_use_user_packages": "Home Manager",
    # the user's own Nix, not NiCo's
    "brick_blocks": "Nix-Brick",
    # the file's argument list, no option
    "nix_args": "Kopfzeile",
}

# btrfs: the panel's btrfs group (scrub, balance, snapper) only makes sense
# there, and NixOS asserts a btrfs file system for autoScrub.
HARDWARE_STUB = """{ lib, ... }: {
  fileSystems."/" = { device = "/dev/null"; fsType = "btrfs"; };
  boot.loader.grub.devices = lib.mkDefault [ "nodev" ];
  nixpkgs.hostPlatform = "x86_64-linux";
}
"""


def generator_fields() -> set:
    gen = (ROOT / "nico" / "generator.py").read_text(encoding="utf-8")
    return set(re.findall(r"""\bdata(?:\.get\(|\[)["']([A-Za-z0-9_]+)["']""", gen))


def desktop_pairs() -> dict:
    """{"a+b": (builds, reason)} for every pair of generator.DE_ORDER, the
    whole system evaluated (system.build.toplevel.drvPath, nothing built).

    Warnings and assertions alone missed it (2026-12-22, Martin's VM): GNOME
    and Cinnamon only collide when the session variables are merged. SDDM for
    every pair: on Wayland alone it needs sddm.wayland.enable, which the
    generator adds – that is checked here as well."""
    import itertools, concurrent.futures as cf
    from nico import generator as gen, config_manager as cm
    flake = nixpkgs_flake()
    out: dict = {}
    with tempfile.TemporaryDirectory(prefix="nico-depairs-") as tmp:
        def one(pair):
            name = "+".join(pair)
            d = pathlib.Path(tmp) / name
            d.mkdir()
            data = {**cm.get_defaults(), "desktop_environment": "multi",
                    "desktop_environments": list(pair), "display_manager": "sddm",
                    "username": "nico", "hostname": "t", "hardware_config": True,
                    "state_version": "26.05"}
            if "gnome" in pair and "kde" in pair:
                data["ssh_askpass"] = "kde"
            (d / "configuration.nix").write_text(gen.generate_configuration_nix(data),
                                                 encoding="utf-8")
            (d / "hardware-configuration.nix").write_text(HARDWARE_STUB, encoding="utf-8")
            expr = (f'((builtins.getFlake "{flake}").lib.nixosSystem {{ modules = '
                    f'[ {d}/configuration.nix ]; }}).config.system.build.toplevel.drvPath')
            cmd = ["nix", "--extra-experimental-features", "nix-command flakes",
                   "eval", "--impure", "--raw", "--expr", expr]
            if not NIXPKGS_REF:
                cmd.insert(1, "--offline")
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
            except (OSError, subprocess.TimeoutExpired) as e:
                return name, (False, str(e))
            why = [l.strip() for l in r.stderr.splitlines()
                   if l.strip().startswith(("error: The option", "- "))]
            return name, (r.returncode == 0, " ".join(why)[:200])
        with cf.ThreadPoolExecutor(4) as ex:
            out = dict(ex.map(one, itertools.combinations(gen.DE_ORDER, 2)))
    return out


def full_warnings() -> "dict | None":
    """{run: {"warnings": [...], "failed": [...]}} for every FULL_RUNS entry."""
    from nico import generator as gen
    flake = nixpkgs_flake()
    with tempfile.TemporaryDirectory(prefix="nico-optpaths-") as tmp:
        for name, over in FULL_RUNS.items():
            d = pathlib.Path(tmp) / name
            d.mkdir()
            (d / "configuration.nix").write_text(
                gen.generate_configuration_nix({**FULL_BASE, **over}), encoding="utf-8")
            (d / "hardware-configuration.nix").write_text(HARDWARE_STUB, encoding="utf-8")
        names = json.dumps(json.dumps(sorted(FULL_RUNS)))
        expr = f'''
          let
            f = builtins.getFlake "{flake}";
            lib = f.lib;
            one = n:
              let c = (lib.nixosSystem {{
                    modules = [ (/. + "{tmp}/${{n}}/configuration.nix") ];
                  }}).config;
              in {{
                warnings = c.warnings;
                failed = map (a: a.message) (builtins.filter (a: !a.assertion) c.assertions);
              }};
          in lib.genAttrs (builtins.fromJSON {names}) one'''
        return run_nix_eval(expr, timeout=900)


read, written = collect()
print(f"{len(read)} gelesene, {len(written)} geschriebene Pfade")
check("Einsammeln findet Pfade", len(read) > 50 and len(written) > 30, (len(read), len(written)))
check("bekannter Pfad gefunden", "boot.plymouth.enable" in written)

print("Neue und alte Namen beim Einlesen")
from nico import config_manager, generator, importer

data = dict(config_manager.DEFAULT_NIXOS_CONFIG)
data.update(desktop_environment="gnome", opengl=True, opengl_32bit=True)
out = generator.generate_configuration_nix(data)
for name in ("services.desktopManager.gnome.enable", "services.displayManager.gdm.enable",
             "hardware.graphics.enable", "hardware.graphics.enable32Bit"):
    check(f"Generator schreibt {name}", f"{name} = true;" in out, out)
back = importer.parse_config(out)
check("Roundtrip: GNOME erkannt", back.get("desktop_environment") == "gnome", back.get("desktop_environment"))
check("Roundtrip: Grafik erkannt", back.get("opengl") is True and back.get("opengl_32bit") is True)
check("Roundtrip: nichts bleibt als Rest", "gdm" not in importer.build_rest_brix(out, {})
      and "hardware.graphics" not in importer.build_rest_brix(out, {}))

OLD = """{ config, pkgs, ... }:
{
  services.xserver.enable = true;
  services.xserver.displayManager.gdm.enable = true;
  services.xserver.desktopManager.gnome.enable = true;
  hardware.opengl.enable = true;
  hardware.opengl.driSupport32Bit = true;
}
"""
back = importer.parse_config(OLD)
check("alte Config: GNOME erkannt", back.get("desktop_environment") == "gnome", back.get("desktop_environment"))
check("alte Config: Grafik erkannt", back.get("opengl") is True and back.get("opengl_32bit") is True)
rest = importer.build_rest_brix(OLD, {})
check("alte Config: nichts bleibt als Rest", "gdm" not in rest and "opengl" not in rest, rest)

print("Feldliste für den Warnungslauf vollständig")
fields = generator_fields()
covered = set(FULL_BASE).union(*FULL_RUNS.values())
check("Feldliste: Generator-Felder gefunden", len(fields) > 80, len(fields))
for k in sorted(fields - covered - set(FIELDS_NOT_HERE)):
    check(f"Feld {k} steht in FULL_BASE oder FIELDS_NOT_HERE", False)
for k in sorted((covered | set(FIELDS_NOT_HERE)) - fields):
    check(f"Feld {k} liest der Generator noch", False)
check("kein Feld doppelt eingeordnet", not covered & set(FIELDS_NOT_HERE),
      sorted(covered & set(FIELDS_NOT_HERE)))

result = nix_eval(sorted(read | written))
if result is None:
    if NIXPKGS_REF:
        check(f"nixpkgs {NIXPKGS_REF} auswertbar", False)
    else:
        print("ÜBERSPRUNGEN: nixpkgs des laufenden Systems nicht auswertbar.")
    print(f"{len(fails)} FEHLER" if fails else "")
    sys.exit(1 if fails else 0)
print(f"nixpkgs {result.get('release')} ({result.get('rev', '?')[:12]})"
      + (f" – {NIXPKGS_REF}" if NIXPKGS_REF else " – laufendes System"))

info = result["paths"]
removed = validator._removed_options(pathlib.Path(result["source"]))


def gone(path: str) -> bool:
    segments = tuple(path.split("."))
    return any(segments[:n] in removed for n in range(1, len(segments) + 1))


current = {p: i["type"] for p, i in sorted(info.items())
           if i["kind"] == "option" and not gone(p) and i.get("visible") is not False}

if "--update" in sys.argv:
    BASELINE.write_text(json.dumps(current, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Referenz geschrieben: {len(current)} Pfade")

print("Geschrieben von NiCo")
for p in sorted(written):
    i = info[p]
    check(f"{p} existiert", i["kind"] != "missing")
    check(f"{p} nicht entfernt", not gone(p))
    if p in RENAMED_PENDING:
        new, until = RENAMED_PENDING[p]
        print(f"  AUSNAHME {p}: auf unstable umbenannt in {new}, Stable kennt nur den "
              f"alten Namen – umstellen mit NixOS {until}")
        check(f"{new} wird schon gelesen", new in read)
        continue
    check(f"{p} nicht veraltet", i.get("visible") is not False)

print("Gelesen von NiCo")
for p in sorted(read - written):
    if p in LEGACY_READ_ONLY:
        continue
    if p in {new for new, _ in RENAMED_PENDING.values()} and info[p]["kind"] == "missing":
        print(f"  AUSNAHME {p}: kommt erst mit der nächsten Stable")
        continue
    i = info[p]
    check(f"{p} gibt es noch", i["kind"] != "missing" and not gone(p)
          and i.get("visible") is not False, i)

print("Altnamen")
for p in sorted(LEGACY_READ_ONLY):
    check(f"{p} wird nicht geschrieben", p not in written)
    check(f"{p} wird noch gelesen", p in read)

print("Typen gegen die Referenz")
baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
check("Referenz vorhanden", bool(baseline))
if NIXPKGS_REF:
    changed = [(p, baseline.get(p), t) for p, t in sorted(current.items()) if baseline.get(p) != t]
    for p, old, new in changed:
        print(f"  HINWEIS {p}: Typ {old!r} → {new!r}")
    if not changed:
        print("  keine Abweichung")
else:
    for p, t in sorted(current.items()):
        check(f"{p}: Typ unverändert", baseline.get(p) == t, (baseline.get(p), t))

if NIXPKGS_REF:
    print(f"Warnungen einer Config mit allen Feldern ({len(FULL_RUNS)} Läufe)")
    runs = full_warnings()
    check("Configs auswertbar", runs is not None)
    for name, r in sorted((runs or {}).items()):
        pending = [w for w in r["warnings"]
                   if any(f"`{old.rsplit('.', 1)[0]}'" in w and "renamed" in w
                          for old in RENAMED_PENDING)]
        for w in pending:
            print(f"  AUSNAHME [{name}] {' '.join(w.split())[:120]}")
        r["warnings"] = [w for w in r["warnings"] if w not in pending]
        for w in r["warnings"]:
            check(f"[{name}] NixOS-Warnung: {' '.join(w.split())[:200]}", False)
        for m in r["failed"]:
            check(f"[{name}] Zusicherung verletzt: {' '.join(m.split())[:200]}", False)
        if not r["warnings"] and not r["failed"]:
            check(f"[{name}] keine Warnung, keine verletzte Zusicherung", True)

    pairs = desktop_pairs()
    print(f"Desktops paarweise, ganzes System ausgewertet ({len(pairs)} Paare, SDDM)")
    conflicts = {frozenset(p) for p in validator.DESKTOP_CONFLICTS}
    for name, (ok, why) in sorted(pairs.items()):
        if frozenset(name.split("+")) in conflicts:
            check(f"[{name}] wird von NixOS weiter abgelehnt (Sperre im Panel nötig)", not ok,
                  "baut jetzt – Sperre in validator.DESKTOP_CONFLICTS und form.js prüfen")
        else:
            check(f"[{name}] baut", ok, why)

print()
if fails:
    print(f"{len(fails)} FEHLER:", *fails, sep="\n  ")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
