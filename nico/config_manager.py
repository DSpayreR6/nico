"""
Config management for NiCo.  Three layers:

  1. App settings  (~/.config/nico/settings.json, XDG)
     Program-level preferences that stay on the machine:
       - nixos_config_dir: path to the config directory
       - language: UI language (de, en, ...)
       - theme: UI theme (future)

  2. Config settings  ({nixos_dir}/config.json)
     Configuration-specific settings that travel with the config:
       - hosts_dir: directory name for host configs (default: "hosts")
       - modules_dir: directory name for modules (default: "modules")
       - hm_dir: directory name for home-manager files (default: "home")
       - flake_update_on_rebuild: whether to run flake update before rebuild

  3. NixOS config data lives EXCLUSIVELY in the .nix files:
       - configuration.nix       → main system config (read/written by load/save_config)
       - {hm_dir}/<username>.nix → home-manager files (managed via hm endpoints)
       - hosts/*/default.nix     → per-host config (read/written by load/save_host_config)
"""

import os
import re
from pathlib import Path, PurePosixPath

from . import configfiles
from . import atomic


def _park_unreadable(path: Path) -> Path | None:
    """Move a settings file that cannot be parsed aside, keeping its content.

    Falling back to the defaults is the only way to keep running, but the next
    write then persists those defaults and everything stored is gone. Measured
    on a config.json carrying `hosts_dir: maschinen` and `hm_dir: benutzer`:
    after one unrelated settings change both stood at the defaults, and NiCo
    looked for the hosts in a directory that holds nothing - while the file
    itself was still there and repairable.

    Both settings files travel differently, but neither is immune: config.json
    is tracked and moves with the config, so a `git pull` can leave conflict
    markers in it, and anything that writes a config directory from outside NiCo
    can truncate either one.

    Parking it rather than deleting it keeps two ways out: the content can be
    read by hand, and in the config directory the parked file shows up as an
    untracked foreign file, which the foreign-file dialog asks about by itself.
    Returns the new path, or None when even the rename failed.
    """
    from datetime import datetime
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    parked = path.with_name(f"{path.name}.kaputt-{stamp}")
    try:
        if parked.exists():            # same second, second attempt
            return parked
        path.rename(parked)
        return parked
    except OSError:
        return None


def _xdg_config_home() -> Path:
    env = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return Path(env) if env else Path.home() / ".config"


def _xdg_cache_home() -> Path:
    env = os.environ.get("XDG_CACHE_HOME", "").strip()
    return Path(env) if env else Path.home() / ".cache"


# App settings live in the XDG config dir: the package dir is read-only when
# NiCo is installed from the Nix store (decision 2026-07-02, see vorgaben.txt).
APP_SETTINGS_FILE = _xdg_config_home() / "nico" / "settings.json"

# The rebuild log is a NiCo artefact, not part of the NixOS config, so it lives
# in the cache dir (decision 2026-09-12). It used to be written next to the
# .nix files, where it kept ending up in git: one failed rebuild produced a
# 2.1 GB log that was committed and blocked every further push.
REBUILD_LOG_FILE = _xdg_cache_home() / "nico" / "nixos-rebuild.log"

# This machine's hardware configs, parked across an import. An import replaces
# every .nix in the config directory, the machine's own hardware config
# included, and /etc/nixos is no substitute for it: NiCo's own symlink feature
# points /etc/nixos *at* the config directory, so afterwards the "local" file is
# the imported foreign one. Documented exception to the file-access rule in
# vorgaben.txt (decision 2026-10-30) – NiCo writes outside project and config
# directory here, next to the app settings.
HW_STASH_DIR = _xdg_config_home() / "nico" / "hw-stash"

# Pre-XDG location next to the package – migrated once, then never written again.
_LEGACY_APP_SETTINGS_FILE = Path(__file__).parent.parent / "nico-settings.json"


def _migrate_legacy_app_settings() -> None:
    """One-time move of a pre-XDG nico-settings.json into APP_SETTINGS_FILE."""
    import json
    if APP_SETTINGS_FILE.exists() or not _LEGACY_APP_SETTINGS_FILE.exists():
        return
    try:
        content = _LEGACY_APP_SETTINGS_FILE.read_text(encoding="utf-8")  # outside-config
        json.loads(content)  # migrate only valid JSON
        APP_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_text(APP_SETTINGS_FILE, content)
        _LEGACY_APP_SETTINGS_FILE.rename(
            _LEGACY_APP_SETTINGS_FILE.with_name("nico-settings.json.bak")
        )
    except Exception:
        pass  # unreadable legacy file: start fresh with defaults

# Default app settings (program-level, stay on the machine)
DEFAULT_APP_SETTINGS = {
    "nixos_config_dir": "",
    "language": "",  # empty = nothing chosen, the browser language applies
    "theme": "auto",
    "code_view_plain": False,
    "section_filter": "all",
    "git_sync": True,
    "git_status_only": False,
    # Read with these defaults since they came; named here once they stood
    # in settings_spec.py (step 4a, 2026-12-26).
    "show_flake_lock": False,
    "rebuild_terminal": False,
    "prefetch_dry_run": True,
    # Off unless switched on (VM test 2026-11-21, was on since 2026-11-13).
    # Its suggestion reads the free memory of this machine, and NiCo reads
    # outside the config directory only once the user chooses it; switching
    # the safe rebuild on is that choice. A saved choice stays as it is. The
    # build forecast still offers it when packages are compiled here.
    "rebuild_safe": False,
    # Off unless switched on (2026-11-15): the detail messages of nix, one
    # line per evaluated file and store link. Off they are dropped before
    # monitor and log; the switch sits in the rebuild dialog and the monitor.
    "rebuild_verbose": False,
    # "Weitere Optionen" in the rebuild dialog open (2026-12-06): closed the
    # first time; while closed, the defaults apply to what is inside.
    "rebuild_more_open": False,
    # The window "what changed" after a successful rebuild (2026-12-06): on
    # unless switched off - in the window, the monitor or the admin area.
    "rebuild_summary": True,
    # Reading this machine outside the config directory (Martin, 2026-11-21:
    # "lesen außerhalb ist nicht zulässig" – only with the user's consent).
    # All off until switched on, see hostread.py.
    "read_host_validator":   False,
    "read_host_hardware":    False,
    "read_host_generations": False,
    "read_host_profile":     False,
    # The channel list from the network (2026-12-15), see hostread.py.
    "read_net_channels":     False,
    # The option list for the info window (2026-12-18), see hostread.py;
    # options_asked: the one question (yes/no) was answered.
    "read_host_options":     False,
    "options_asked":         False,
}

# Default config settings (travel with the config)
DEFAULT_CONFIG_SETTINGS = {
    "hosts_dir": "hosts",
    "modules_dir": "modules",
    "hm_dir": "home",
    "flake_update_on_rebuild": False,
    "push_after_save":    False,
    "push_after_rebuild": False,
    "panel_default":      "p",
    # Foreign-file guard: ask before committing non-config files
    "git_foreign_guard": True,
    # Tracked foreign files the user chose to keep (cleanup dialog "behalten")
    "git_keep_files":    [],
    # Validation rules: all enabled by default; keys match validator.ALL_RULES ids
    "validation_rules": {
        "user_in_config":    True,
        "flake_host_exists": True,
        "hardware_imported": True,
        "hardware_matches":  True,
        "duplicate_attrs":   True,
        "imports_exist":     True,
        "brix_redundant":    True,
    },
}

# Per-machine state once kept in config.json (Martin 2026-12-21). config.json
# is versioned and shared: a value only one machine needs made every machine
# that wrote it upload, and every other one fetch - after each change on the
# other machine (laptop test 2026-12-21). Dropped on the next write:
#   host_checks       - record of the machine-dependent Validator rules for
#                       the rule host_checks_pending, removed with it; every
#                       machine checks itself before each build anyway.
#   auto_update_mode  - now in the app settings (autoupgrade.mode).
OBSOLETE_CONFIG_KEYS = ("host_checks", "auto_update_mode")

# What the panel form holds for a setting the file does not have: the value
# of every form field after clearCoForm() (form.js), as getFormData() sends
# it (2026-12-26). /api/parse/co returns only what it found; the form
# clears itself first and then sends every field. Anyone else sending the
# parse result back got the generator's defaults for what was missing -
# NetworkManager on in a config without it (probe for NiCo Terminal). So
# parse/co fills in these values and its answer is a complete form:
# parse, send back unchanged, same file. Kept equal to the form by
# testing/ui/test_empty_form_ui.py.
EMPTY_FORM = {
    "allowUnfree": False,
    "appimage": False,
    "appimage_libs": '',
    "auto_upgrade": False,
    "auto_upgrade_nopass": True,
    "auto_upgrade_operation": 'boot',
    "autologin_user": '',
    "avahi": False,
    "blueman": False,
    "bluetooth": False,
    "boot_config_limit": 5,
    "boot_config_limit_enabled": True,
    "boot_efi_can_touch": False,
    "boot_efi_mount_point": '/boot',
    "boot_kernel": 'lts',
    "boot_kernel_manual": '',
    "boot_kernel_params": '',
    "boot_loader": 'none',
    "btrfs_balance": False,
    "btrfs_balance_dusage": '20',
    "btrfs_balance_frequency": 'weekly',
    "btrfs_balance_musage": '30',
    "btrfs_scrub": False,
    "cpu_microcode": 'none',
    "desktop_environment": 'none',
    "desktop_environments": [],
    "display_manager": '',
    "docker": False,
    "docker_rootless": False,
    "enable_all_firmware": False,
    "extra_locale": '',
    "extra_users": [],
    "firefox": False,
    "firefox_lang_packs": '',
    "firefox_prefs": '',
    "firewall_disable": False,
    "firewall_tcp_enable": False,
    "firewall_tcp_ports": '',
    "firewall_udp_enable": False,
    "firewall_udp_ports": '',
    "flakes": False,
    "flatpak_enable": False,
    "flatpak_remotes": [],
    "fonts": [],
    "fonts_extra": '',
    "fprintd": False,
    "guest_user": False,
    "hm_plasma_manager": False,
    "hm_shared_modules_extra": '',
    "hm_use_global_pkgs": False,
    "hm_use_user_packages": False,
    "hostname": '',
    "keyboard_console": '',
    "keyboard_layout": '',
    "keyboard_variant": '',
    "ledger": False,
    "libinput": False,
    "libvirtd": False,
    "locale": '',
    "networkmanager": False,
    "nix_args": 'config, pkgs, lib',
    "nix_gc": False,
    "nix_gc_age": '30d',
    "nix_gc_frequency": 'weekly',
    "nix_optimize_store": False,
    "opengl": False,
    "opengl_32bit": False,
    "openrgb": False,
    "packages": [],
    "pcscd": False,
    "pipewire": False,
    "pipewire_32bit": False,
    "plymouth_enabled": False,
    "plymouth_theme": '',
    "podman": False,
    "podman_docker_compat": False,
    "printing": False,
    "ratbagd": False,
    "smartd": False,
    "snapper_configs": [],
    "snapper_enable": False,
    "ssh": False,
    "ssh_askpass": '',
    "state_version": '',
    "steam": False,
    "sunshine": False,
    "timezone": '',
    "tmp_clean_on_boot": False,
    "tmp_tmpfs_size": '50%',
    "tmp_use_tmpfs": False,
    "user_description": '',
    "user_extra_nix": '',
    "user_groups": ['networkmanager'],
    "user_groups_extra": '',
    "user_initial_password": '',
    "user_initial_hashed_password": '',
    "user_shell": 'bash',
    "user_uid": '',
    "username": '',
    "virt_manager": False,
    "virtualbox_guest": False,
    "virtualbox_guest_drag_drop": False,
    "virtualbox_host": False,
    "zram_swap": False,
}

# In-memory defaults – never persisted to JSON
DEFAULT_NIXOS_CONFIG = {
    # ── System
    "hostname":     "",
    "state_version": "",
    "nix_args":     "config, pkgs, lib",

    # ── Lokalisierung
    "timezone":          "",
    "locale":            "",
    "keyboard_layout":   "",
    "keyboard_variant":  "",
    "keyboard_console":  "",

    # ── Netzwerk
    "networkmanager":    True,
    "ssh":               False,
    "firewall_disable":  False,
    "firewall_tcp_enable": False,
    "firewall_tcp_ports": "",
    "firewall_udp_enable": False,
    "firewall_udp_ports": "",

    # ── Services
    "printing":  False,
    "avahi":     False,
    "bluetooth": False,
    "blueman":   False,

    # ── Desktop
    "desktop_environment": "none",
    # Only with desktop_environment "multi" (2026-12-15): the chosen
    # environments, the login screen ("" = none) and, for GNOME + KDE,
    # whose SSH password prompt wins.
    "desktop_environments": [],
    "display_manager":      "",
    "ssh_askpass":          "",
    "autologin_user":      "",

    # ── Audio
    "pipewire": False,

    # ── Benutzer
    "username":              "",
    "user_description":      "",
    "user_initial_password": "",
    "user_initial_hashed_password": "",
    "user_uid":              "",
    # wheel is never preset – it has to be chosen (revision 2026-11-18,
    # finding 14); the Validator reports a config without any admin.
    "user_groups":           ["networkmanager"],
    "user_groups_extra":     "",
    "user_shell":            "bash",
    "user_extra_nix":        "",
    "guest_user":            False,

    # ── Programme
    "packages":    [],
    "allowUnfree": False,

    # ── Nix & System
    "flakes":             False,
    "nix_optimize_store": False,
    "nix_gc":             False,
    "nix_gc_frequency":   "weekly",
    "nix_gc_age":         "30d",
    "auto_upgrade":           False,
    "auto_upgrade_operation": "boot",
    "auto_upgrade_nopass":    True,

    # ── Schriftarten
    "fonts":       [],
    "fonts_extra": "",

    # True when hardware-configuration.nix is present
    "hardware_config": False,

    # ── Hardware
    "enable_all_firmware": False,
    "cpu_microcode":       "none",
    "opengl":              False,
    "opengl_32bit":        False,
    "zram_swap":           False,

    # ── Virtualisierung
    "docker":               False,
    "docker_rootless":      False,
    "podman":               False,
    "podman_docker_compat": False,
    "virtualbox_host":      False,
    "libvirtd":             False,
    "virt_manager":         False,

    # ── Dateisystem & Backup: gilt für alle Dateisysteme
    "smartd":            False,
    "tmp_use_tmpfs":     False,
    "tmp_tmpfs_size":    "50%",
    "tmp_clean_on_boot": False,

    # ── Dateisystem & Backup: btrfs
    "btrfs_scrub":      False,
    "btrfs_balance":           False,
    "btrfs_balance_frequency": "weekly",
    "btrfs_balance_dusage":    20,
    "btrfs_balance_musage":    30,
    "snapper_enable":   False,
    "snapper_configs":  [],

    # Weitere Benutzer
    "extra_users": [],

    # Brick blocks: {name: {"section": str, "order": int, "text": str}}
    "brick_blocks": {},

}


# ── App-level settings (APP_SETTINGS_FILE, XDG) ──────────────────────────────
# Program preferences that stay on this machine: config path, language, theme.

def _migrate_section_names(settings: dict) -> dict:
    """
    Rewrite stored section names to section codes.

    ``hidden_sections`` holds section names the user hid. They were German
    before the codes existed, so without this the selection would silently
    stop matching and every section would reappear.
    """
    from .brix import normalize_section

    hidden = settings.get("hidden_sections")
    if isinstance(hidden, list):
        settings["hidden_sections"] = [normalize_section(s) for s in hidden]
    return settings


def get_app_settings() -> dict:
    import json
    import copy
    import time
    _migrate_legacy_app_settings()
    defaults = copy.deepcopy(DEFAULT_APP_SETTINGS)
    if not APP_SETTINGS_FILE.exists():
        return defaults
    for attempt in range(3):
        try:
            with open(APP_SETTINGS_FILE, encoding="utf-8") as f:  # outside-config
                stored = json.load(f)
            if not isinstance(stored, dict):
                raise ValueError("settings.json does not hold an object")
            # A wrong type here took the start page down (`theme: 5`).
            for key in ("theme", "language"):
                if key in stored and not isinstance(stored[key], str):
                    del stored[key]
            defaults.update(stored)
            return _migrate_section_names(defaults)
        except OSError:
            # A write may be in flight – the retries exist for exactly that.
            if attempt == 2:
                return defaults
            time.sleep(0.02)
        except Exception:
            # Same reasoning as config.json (see _park_unreadable): without
            # this, save_app_settings writes the defaults over it and
            # nixos_config_dir is gone, which drops NiCo back into setup.
            if attempt == 2:
                _park_unreadable(APP_SETTINGS_FILE)
                return defaults
            time.sleep(0.02)
    return defaults


def save_app_settings(settings: dict) -> None:
    """Merge `settings` into the stored ones. Read, merge and write under the
    file's lock: two requests at once each read the old file, and the second
    write dropped the first one's key - a permission withdrawn in one tab came
    back with a language switch in the other (revision 2026-12-19, finding 04)."""
    import json
    from . import outside
    with outside.path_lock(APP_SETTINGS_FILE):
        existing = get_app_settings()
        existing.update(settings)
        APP_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_text(APP_SETTINGS_FILE, json.dumps(existing, indent=2))


def get_nixos_config_dir() -> str | None:
    val = get_app_settings().get("nixos_config_dir")
    return val if val else None


# ── Several configs on one machine (Martin, 2026-12-23) ──────────────────────
# "configs" lists the config directories this machine knows, "own_config" is
# the one this machine is built from. Both are per machine and stay in the app
# settings (three levels: a path of this machine never goes into config.json).
# nixos_config_dir stays the *open* one, so every route works as before; what
# concerns this machine - rebuild, /etc/nixos, NiCo Tray, updates from the
# remote, the machine-reading Validator rules - asks own_config.
#
# An installation from before has neither key: its one config is the own one,
# a list of one entry (_configs_state fills it in on first read).

def _norm(path: str) -> str:
    try:
        return str(Path(path).expanduser().resolve())
    except (OSError, RuntimeError):
        return str(path)


def _configs_state(settings: dict | None = None) -> tuple[list[str], str]:
    s = settings if settings is not None else get_app_settings()
    raw = s.get("configs")
    configs = [p for p in raw if isinstance(p, str) and p] if isinstance(raw, list) else []
    own = s.get("own_config") if isinstance(s.get("own_config"), str) else ""
    active = s.get("nixos_config_dir") or ""
    if "own_config" not in s and active:
        own = active                      # installed before: its config is the own one
    if active and _norm(active) not in {_norm(p) for p in configs}:
        configs.insert(0, active)
    if own and _norm(own) not in {_norm(p) for p in configs}:
        configs.insert(0, own)
    return configs, own


def list_configs() -> dict:
    """{active, own, configs: [{path, name, own, active, exists}]} - own first."""
    configs, own = _configs_state()
    active = get_nixos_config_dir() or ""
    out = []
    for p in configs:
        out.append({"path": p, "name": Path(p).name or p,
                    "own": bool(own) and _norm(p) == _norm(own),
                    "active": bool(active) and _norm(p) == _norm(active),
                    "exists": Path(p).is_dir()})
    out.sort(key=lambda e: not e["own"])
    return {"active": active, "own": own, "configs": out}


def own_config_dir() -> str:
    """The config this machine is built from, "" when there is none yet."""
    return _configs_state()[1]


def is_own(path: str) -> bool:
    """True when `path` is this machine's own config, or there is none yet."""
    own = own_config_dir()
    return not own or _norm(path) == _norm(own)


def active_is_own() -> bool:
    """True when the open config is this machine's own. With no own config
    yet (fresh setup) the open one counts as own."""
    active = get_nixos_config_dir()
    own = own_config_dir()
    if not active:
        return True
    return not own or _norm(active) == _norm(own)


def open_own_at_start() -> bool:
    """A fresh start opens this machine's own config (Martin, 2026-12-25).

    Until now NiCo opened the config used last: after an evening on another
    config (the Raspi's, say) the next start showed and synced that one,
    though most starts mean the own. Another config is opened on purpose,
    for this session; a restart within the session (update, config moved)
    keeps it - main.py calls this only for a fresh start. Nothing changes
    when there is no own config or its directory is gone. True if switched."""
    configs, own = _configs_state()
    active = get_nixos_config_dir() or ""
    if not own or not Path(own).is_dir() or (active and _norm(active) == _norm(own)):
        return False
    save_app_settings({"nixos_config_dir": own})
    return True


def register_config(path: str, *, own: bool) -> None:
    """Put `path` on the list (once) and open it; own=True also makes it the
    machine's own config."""
    configs, cur_own = _configs_state()
    if _norm(path) not in {_norm(p) for p in configs}:
        configs.append(path)
    save_app_settings({"configs": configs, "nixos_config_dir": path,
                       "own_config": path if own or not cur_own else cur_own})


def replace_config_path(old: str, new: str) -> None:
    """A config moved (Config verschieben): its entry and, if it was the own
    one, own_config follow it."""
    configs, own = _configs_state()
    configs = [new if _norm(p) == _norm(old) else p for p in configs]
    upd = {"configs": configs}
    if own and _norm(own) == _norm(old):
        upd["own_config"] = new
    save_app_settings(upd)


def forget_config(path: str) -> None:
    """Take `path` off the list - no file is touched. The own config loses
    its role, the open one is left for the caller to change."""
    configs, own = _configs_state()
    configs = [p for p in configs if _norm(p) != _norm(path)]
    upd = {"configs": configs}
    if own and _norm(own) == _norm(path):
        upd["own_config"] = ""
    save_app_settings(upd)


# ── Config-level settings ({nixos_dir}/config.json) ───────────────────────────
# Configuration-specific settings that travel with the config directory.

def _config_json(nixos_dir: str) -> Path:
    return Path(nixos_dir) / "config.json"


# config.json travels with a cloned config, so its directory names are
# someone else's input: `../x` or an absolute path led every host write out
# of the config directory, and a number made `.strip()` raise everywhere
# (revision 2026-11-10, S12). Relative, no `..`, no hidden segment.
_DIR_NAME_RE = re.compile(r'[A-Za-z0-9_][\w.-]*(?:/[A-Za-z0-9_][\w.-]*)*')
DIR_SETTING_KEYS = ("hosts_dir", "modules_dir", "hm_dir")


def below(rel, dir_name: str) -> "tuple[str, ...] | None":
    """The parts of `rel` below the configured directory `dir_name`, or None.

    `dir_name` may have several parts (`users/home`, allowed by
    valid_dir_name). Every place compared only the first part of the path
    with the whole setting, so a file under `users/home` was never taken
    for a Home Manager file and a host under `machines/x86` never for a
    host (revision 2026-12-19, finding 14). All parts are compared, so a
    neighbour like `users/home-alt` does not belong to it. The directory
    itself is not below itself: None.
    """
    rp = PurePosixPath(str(rel).replace("\\", "/")).parts
    dp = PurePosixPath(str(dir_name or "").strip().strip("/")).parts
    if not dp or len(rp) <= len(dp) or rp[:len(dp)] != dp:
        return None
    return rp[len(dp):]


def valid_dir_name(value) -> bool:
    """True for a relative directory name NiCo may write below the config."""
    return isinstance(value, str) and bool(_DIR_NAME_RE.fullmatch(value))


def load_config_settings(nixos_dir: str) -> dict:
    """Load config.json from the nixos config directory."""
    import json
    import copy
    defaults = copy.deepcopy(DEFAULT_CONFIG_SETTINGS)
    f = _config_json(nixos_dir)
    if not f.exists():
        return defaults
    try:
        # Linked in from outside: not read, the defaults carry (finding 06).
        stored = json.loads(configfiles.read_text(f, nixos_dir))
        if not isinstance(stored, dict):
            raise ValueError("config.json does not hold an object")
        for key in DIR_SETTING_KEYS:
            if key in stored and not valid_dir_name(stored[key]):
                del stored[key]            # the default takes its place
        defaults.update(stored)
        return defaults
    except OSError:
        # Unreadable for now (permissions, a vanishing mount) – not damaged, so
        # the file stays where it is and the defaults carry this one call.
        return defaults
    except Exception:
        _park_unreadable(f)
        return defaults


def save_config_settings(nixos_dir: str, settings: dict) -> None:
    """Save config.json to the nixos config directory (atomic, like app settings)."""
    import json
    from . import outside
    # Read, merge and write as one step (finding 04, see save_app_settings).
    with outside.path_lock(_config_json(nixos_dir)):
        existing = load_config_settings(nixos_dir)
        existing.update(settings)
        legacy_mode = existing.get("auto_update_mode")
        if isinstance(legacy_mode, dict) and legacy_mode:
            from . import autoupgrade
            autoupgrade.adopt_legacy(legacy_mode)
        for key in OBSOLETE_CONFIG_KEYS:
            existing.pop(key, None)
        atomic.write_text(
            _config_json(nixos_dir),
            json.dumps(existing, indent=2, ensure_ascii=False),
        )


# ── Legacy: nico.json migration ───────────────────────────────────────────────
# Migrate old nico.json to new config.json if present.

def _nico_json(nixos_dir: str) -> Path:
    return Path(nixos_dir) / "nico.json"


def migrate_nico_json(nixos_dir: str) -> None:
    """Migrate old nico.json to config.json if it exists."""
    import json
    old_file = _nico_json(nixos_dir)
    if not old_file.exists():
        return
    try:
        old_data = json.loads(configfiles.read_text(old_file, nixos_dir))
        # Migrate known keys to config.json
        migrate_keys = {"hm_dir", "flake_update_on_rebuild"}
        to_migrate = {k: v for k, v in old_data.items() if k in migrate_keys}
        if to_migrate:
            save_config_settings(nixos_dir, to_migrate)
        # Remove old file after successful migration
        old_file.unlink()
    except Exception:
        pass  # Silently ignore migration errors


# ── NixOS config (read/write .nix files) ─────────────────────────────────────

def get_defaults() -> dict:
    """In-memory defaults – never written to disk."""
    import copy
    return copy.deepcopy(DEFAULT_NIXOS_CONFIG)


def init_nico_dir(nixos_config_dir: str) -> None:
    """No-op: NiCo no longer stores config data in JSON files."""
    pass


def flake_mode(nixos_config_dir: str) -> bool:
    """True when this config is built as a flake: a flake.nix exists.

    The one criterion since revision 2026-11-10 (B34). Before, the form field
    `flakes` decided – and that field is set by the importer whenever
    `nix.settings.experimental-features` mentions flakes, which every config
    of someone running `nix run github:…` does. Such a classic config got a
    flake.nix pointing at directories that do not exist, and a foreign flake
    config without the line was built the classic way. The field now only
    stands for that one line.
    """
    return (Path(nixos_config_dir) / "flake.nix").is_file()


def load_config(nixos_config_dir: str) -> dict:
    """Parse configuration.nix into a config dict.
    Always returns a dict with defaults for any fields not found in the files."""
    import copy
    from . import importer as _imp
    from .brix import (strip_brick_blocks, extract_brick_blocks,
                       merge_inactive_packages)

    data = copy.deepcopy(DEFAULT_NIXOS_CONFIG)
    data["hardware_config"] = (
        Path(nixos_config_dir) / "hardware-configuration.nix"
    ).is_file()
    # Not a field of the config: tells the generator which of the two build
    # paths it writes for (see flake_mode). Set by whoever knows the directory.
    data["_flake_mode"] = flake_mode(nixos_config_dir)

    nix_file = Path(nixos_config_dir) / "configuration.nix"
    if nix_file.exists():
        # A switch the file does not mention is off. The form's presets are
        # for a new config; read into an existing one they switched
        # NetworkManager back on with every /api/write and package change
        # after the user had turned it off (revision 2026-11-18, finding 18;
        # NiCo creates nothing the user did not write, 2026-11-19).
        for key, value in DEFAULT_NIXOS_CONFIG.items():
            if value is True:
                data[key] = False
        try:
            content = _read_own(nix_file)
            parsed  = _imp.parse_config(strip_brick_blocks(content))
            data.update(parsed)
            data["brick_blocks"] = extract_brick_blocks(content)
            merge_inactive_packages(data)
        except OSError:
            pass

    # Migrate old flat snapper fields to new list format
    _sn_old_hourly  = data.pop("snapper_timeline_hourly",  5)
    _sn_old_daily   = data.pop("snapper_timeline_daily",   7)
    _sn_old_weekly  = data.pop("snapper_timeline_weekly",  0)
    _sn_old_monthly = data.pop("snapper_timeline_monthly", 1)
    _sn_old_yearly  = data.pop("snapper_timeline_yearly",  0)
    _sn_root = data.pop("snapper_root", False)
    _sn_home = data.pop("snapper_home", False)
    if _sn_root or _sn_home:
        data["snapper_enable"] = True
        migrated: list = []
        if _sn_root:
            migrated.append({"name": "root", "mountpoint": "/",
                              "hourly": _sn_old_hourly, "daily": _sn_old_daily,
                              "weekly": _sn_old_weekly, "monthly": _sn_old_monthly,
                              "yearly": _sn_old_yearly})
        if _sn_home:
            migrated.append({"name": "home", "mountpoint": "/home",
                              "hourly": _sn_old_hourly, "daily": _sn_old_daily,
                              "weekly": _sn_old_weekly, "monthly": _sn_old_monthly,
                              "yearly": _sn_old_yearly})
        if not data.get("snapper_configs"):
            data["snapper_configs"] = migrated

    return data


class NotMappableError(Exception):
    """The file on disk has a form NiCo cannot write back; it stays as it is.

    Raised by the two functions that regenerate a module file from the form
    model. The server turns it into ERR_NOT_MAPPABLE, so no route has to
    remember the check on its own – the one that forgot would be the one
    that overwrites a `let … in` config with defaults.
    """

    def __init__(self, rel_path: str):
        super().__init__(rel_path)
        self.rel_path = rel_path


def _refuse_unmappable(nix_file: Path, rel_path: str) -> None:
    from . import importer as _imp
    # A read error propagates: going on as if the file were mappable (or
    # empty) replaced it, bricks and all (revision 2026-11-18, finding 31).
    if nix_file.is_file() and _imp.config_unmappable(_read_own(nix_file)):
        raise NotMappableError(rel_path)


def _read_disk(nix_file: Path) -> str:
    """The file as it is, '' only when it does not exist. A read error is
    raised, never read as '' – that wrote the file anew without its bricks
    and everything outside them (revision 2026-11-18, finding 31)."""
    if not nix_file.exists():
        return ""
    return _read_own(nix_file)


def _read_own(nix_file: Path) -> str:
    """Read a file of the config, never one linked in from outside
    (configfiles.refuse_link_out, finding 06)."""
    return configfiles.read_text(nix_file)


def save_config(nixos_config_dir: str, data: dict) -> None:
    """Generate configuration.nix and write it to nixos_config_dir.

    Raises NotMappableError instead of replacing a file NiCo cannot represent.
    """
    import copy
    from . import generator as _gen
    from .brix import extract_brick_blocks

    data = copy.copy(data)
    data["_flake_mode"] = flake_mode(nixos_config_dir)
    nix_file  = Path(nixos_config_dir) / "configuration.nix"
    _refuse_unmappable(nix_file, "configuration.nix")

    from .core import keep_unmodelled, file_in_raw_mode
    if file_in_raw_mode(nix_file):
        return
    disk = _read_disk(nix_file)
    # Preserve brick_blocks from the existing file when not supplied
    if not data.get("brick_blocks") and disk:
        data["brick_blocks"] = extract_brick_blocks(disk)
    # … and what stands outside any brick that the form cannot hold
    # (raw-mode edits, edits from outside; core.keep_unmodelled).
    data["brick_blocks"] = keep_unmodelled(
        disk, data.get("brick_blocks"),
        render=lambda b: _gen.generate_configuration_nix({**data, "brick_blocks": b}))

    # Same check as save_host_config: a form value next to a brick setting
    # the same attribute gave a file Nix refuses, reported as success
    # (revision 2026-11-18, finding 30).
    from . import validator as _validator
    content = _gen.generate_configuration_nix(data)
    duplicates = _validator.duplicate_attrs_in(content)
    if duplicates:
        raise DuplicateAttrError(duplicates)
    atomic.write_text(nix_file, content)


# ── Multi-Host Support ────────────────────────────────────────────────────────

def scan_hosts(nixos_dir: str) -> list[str]:
    """Sorted list of host names found in {hosts_dir}/*/default.nix."""
    cfg = load_config_settings(nixos_dir)
    hosts_dir_name = cfg.get("hosts_dir", "hosts") or "hosts"
    hosts_dir = Path(nixos_dir) / hosts_dir_name
    if not hosts_dir.is_dir():
        return []
    return sorted(p.parent.name for p in hosts_dir.glob("*/default.nix"))


def load_host_config(nixos_dir: str, host_name: str) -> dict | None:
    """Parse {hosts_dir}/<host_name>/default.nix; returns None if the file doesn't exist."""
    from . import importer as _imp
    from .brix import (strip_brick_blocks, extract_brick_blocks,
                       merge_inactive_packages)

    cfg = load_config_settings(nixos_dir)
    hosts_dir_name = cfg.get("hosts_dir", "hosts") or "hosts"
    nix_file = Path(nixos_dir) / hosts_dir_name / host_name / "default.nix"
    if not nix_file.exists():
        return None

    try:
        content = _read_own(nix_file)
        data    = _imp.parse_config(strip_brick_blocks(content))
        data["brick_blocks"] = extract_brick_blocks(content)
        merge_inactive_packages(data)
        data["_hw_config"] = (
            Path(nixos_dir) / hosts_dir_name / host_name / "hardware-configuration.nix"
        ).is_file()
        return data
    except OSError:
        return None


class DuplicateAttrError(Exception):
    """The generated file defines an attribute twice; Nix would refuse it."""

    def __init__(self, names: list):
        super().__init__(", ".join(names))
        self.names = names


def save_host_config(nixos_dir: str, host_name: str, data: dict) -> None:
    """Generate and write {hosts_dir}/<host_name>/default.nix.

    Raises DuplicateAttrError instead of writing a file Nix would refuse, and
    NotMappableError instead of replacing a file NiCo cannot represent.
    """
    import copy
    from . import generator as _gen, validator as _validator
    from .brix import extract_brick_blocks

    cfg = load_config_settings(nixos_dir)
    hosts_dir_name = cfg.get("hosts_dir", "hosts") or "hosts"
    host_dir = Path(nixos_dir) / hosts_dir_name / host_name
    nix_file = host_dir / "default.nix"
    data     = copy.copy(data)
    _refuse_unmappable(nix_file, f"{hosts_dir_name}/{host_name}/default.nix")

    from .core import keep_unmodelled, file_in_raw_mode
    if file_in_raw_mode(nix_file):
        return
    disk = _read_disk(nix_file)
    if not data.get("brick_blocks") and disk:
        data["brick_blocks"] = extract_brick_blocks(disk)
    # Host files had no rescue at all: a statement outside any brick was
    # dropped on every panel save, also after an edit from outside.
    hw_config = data.get("_hw_config") or (
        host_dir / "hardware-configuration.nix"
    ).is_file()
    data["brick_blocks"] = keep_unmodelled(
        disk, data.get("brick_blocks"),
        render=lambda b: _gen.generate_host_nix({**data, "brick_blocks": b},
                                                host_name, hw_config))

    content = _gen.generate_host_nix(data, host_name, hw_config)
    duplicates = _validator.duplicate_attrs_in(content)
    if duplicates:
        raise DuplicateAttrError(duplicates)
    host_dir.mkdir(parents=True, exist_ok=True)
    atomic.write_text(nix_file, content)
