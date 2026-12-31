"""NiCo Terminal – the console interface (stage A, step 1, 2026-12-25).

Layout after Martin's description (Norton Commander style):
  - bottom: F keys in the order of the web interface's header menus
  - left: chapters only, cursor up/down, Enter/Space expands
  - three columns: chapters · fields · file box + Nix code
  - F6: the whole screen for the settings, described as data
  - one fixed colour scheme, read from NiCo's theme.toml (Adwaita Dark);
    plain ANSI colours on the Linux text console

Real so far: the settings marked ◆ (nico/settings_spec.py), read and saved
through the NiCo server (client.py, runtime.py). Chapters, fields, code,
menus and the other settings are still samples. German only until NiCo
Terminal is finished; then all seven languages at once (Martin, 2026-12-25).

Start: nico-terminal (python -m nico.terminal)
"""
from __future__ import annotations

import copy
from rich.markup import escape as escape_markup
import urllib.parse
import json
import os
import html.parser
import pathlib
import re
import threading
import time
import tomllib

from rich.syntax import Syntax
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import (
    Button, Input, Label, OptionList, RichLog, Select, SelectionList,
    Collapsible, Static, Switch, TextArea, Tree,
)
from textual.widgets.text_area import Selection
from textual.widgets._collapsible import CollapsibleTitle
from textual.widgets.option_list import Option

from . import lang as _lang

# The interface language (lang.py: settings.json, the system language,
# English), read once at import - a new choice builds the app anew (__main__).
LANG = _lang.choose()
T = _lang.load(LANG)
LANG_TITLE = "Sprache / Language"     # index.html lang-current-btn, in two languages there too


# ── Colours: read from NiCo's own theme file, as the web interface does ─────
THEME_FILE = (pathlib.Path(__file__).resolve().parents[2]
              / "nico/static/themes/adwaita-dark/theme.toml")


# The Linux text console (TERM=linux, Ctrl+Alt+F3) has 8 background colours
# and a font without rounded corners. NICO_CONSOLE=1 forces it (for testing
# in a normal terminal).
CONSOLE = os.environ.get("TERM") == "linux" or os.environ.get("NICO_CONSOLE") == "1"


def _theme_vars() -> dict:
    return tomllib.loads(THEME_FILE.read_text(encoding="utf-8"))["vars"]  # outside-config


def role_colours() -> dict[str, str]:
    """One meaning per colour, in the console and in a terminal window
    (Martin, 2026-12-30: blue and turquoise, inverted or not, said nothing):

      here    blue: the cursor; also the line chosen in a list or tree
              while the keys act in the next column
      field   grey: here something can be entered or opened
      do      grey: a button (filled, it has no frame in the console)
      frame   grey; the active column turquoise (frame-here)

    Before, a button was blue while it was NOT active and an input field
    while it was. Same idea as lxdialog: blue is only the active item."""
    if CONSOLE:
        # ansi_red comes out of Textual as a shade the console shows as
        # magenta: plain RGB.
        return {"here": "ansi_blue", "here-text": "ansi_bright_white", "here-hint": "ansi_white",
                "field": "ansi_black", "field-text": "ansi_bright_white", "field-hint": "ansi_white",
                "do": "ansi_white", "do-text": "ansi_black", "do-key": "#0000aa",
                "do-error": "#bb0000", "do-success": "ansi_white", "do-warning": "ansi_white",
                "frame": "ansi_white", "frame-here": "ansi_bright_cyan"}
    v = _theme_vars()
    return {"here": "#1f6fd0", "here-text": v["text"], "here-hint": "#c4d8f0",
            "field": "#48484e", "field-text": v["text"], "field-hint": "#a8a8ae",
            "do": "#56565c", "do-text": v["text"], "do-key": v["yellow"],
            "do-error": "#8a1f24", "do-success": "#1f6b41", "do-warning": "#7a5a0c",
            "frame": "#6a6a70", "frame-here": "#33c7de"}


def nico_theme() -> Theme:
    v = _theme_vars()
    c = role_colours()
    return Theme(
        name="nico-adwaita", dark=True,
        primary=v["accent"], secondary=v["lavender"],
        accent=v["text"],      # headings: bright, no colour of their own
        foreground=v["text"], background=v["base"], surface=v["surface0"],
        panel=v["mantle"], boost=v["surface1"],
        success=v["green"], warning=v["yellow"], error=v["red"],
        variables={
            "accent-dim": v["accent-dim"], "muted": v["text-muted"], **c,
            "block-cursor-background": c["here"], "block-cursor-foreground": c["here-text"],
            "block-cursor-text-style": "bold", "block-cursor-blurred-text-style": "bold",
            "border": c["frame-here"], "scrollbar": "#505056",
            "scrollbar-hover": "#707076", "scrollbar-active": "#909096",
            "button-focus-text-style": "bold",      # Textual: reversed once more
        },
    )


# ── Sample data ──────────────────────────────────────────────────────────────
# (key, label, kind, default, info, options)
SECTIONS: dict[str, dict[str, list[tuple]]] = {
    # Real since step 5 (2026-12-26): the fields of the web panel's section
    # SYST, read and written through the server (REAL_FIELDS). The labels
    # are the web's (de.json); the others are still samples.
    T["sec.system"]: {
        T["term.sub.basic"]: [
            ("hostname", T["field.hostname"], "text", "nix-desktop",
             T["term.info.hostname"], None),
            ("state_version", T["field.stateVersion"], "text", "25.11",
             T["term.info.state_version"], None),
            ("nix_args", T["field.nixArgs"], "text", "config, pkgs, lib",
             T["term.info.nix_args"], None),
        ],
    },
    # Real (2026-12-26): the web section I18N. The choices are the web's,
    # read from its template (template_options) - one list, not two.
    T["sec.localization"]: {
        T["term.sub.langKeyboard"]: [
            ("timezone", T["field.timezone"], "select", "Europe/Berlin",
             T["term.info.timezone"], "tpl:timezone"),
            ("locale", T["field.locale"], "select", "de_DE.UTF-8",
             T["term.info.locale"], "tpl:locale"),
            ("keyboard_layout", T["field.keyboardLayout"], "select", "de",
             T["term.info.keyboard_layout"], "tpl:keyboard_layout"),
            ("keyboard_console", T["field.keyboardConsole"], "select", "de",
             T["term.info.keyboard_console"], "tpl:keyboard_console"),
            ("extra_locale", T["field.extraLocale"], "select", "",
             T["term.info.extra_locale"], "tpl:extra_locale"),
        ],
    },
    # Real (2026-12-26): the web section BOOT. EFI and limit rows only with
    # a boot loader, the manual kernel only with "Manuell", the theme only
    # with Plymouth - as the web unfolds them (_sync_rows).
    T["sec.boot"]: {
        T["field.bootLoader"]: [
            ("boot_loader", T["field.bootLoader"], "select", "systemd-boot",
             T["term.info.boot_loader"], "tpl:boot_loader"),
            ("boot_efi_can_touch", T["field.bootCanTouch"], "switch", True,
             T["term.info.boot_efi_can_touch"], None),
            ("boot_efi_mount_point", T["field.bootEfiMount"], "text", "/boot",
             T["term.info.boot_efi_mount_point"], None),
            ("boot_config_limit_enabled", T["term.label.boot_config_limit_enabled"], "switch", True,
             T["term.info.boot_config_limit_enabled"], None),
            ("boot_config_limit", T["field.bootConfigLimit"], "number", 5,
             T["term.info.boot_config_limit"], None),
        ],
        T["field.kernel"]: [
            ("boot_kernel", T["field.kernel"], "select", "lts",
             T["term.info.boot_kernel"], "tpl:boot_kernel"),
            ("boot_kernel_manual", T["term.label.boot_kernel_manual"], "text", "",
             T["term.info.boot_kernel_manual"], None),
            ("boot_kernel_params", T["field.kernelParams"], "text", "",
             T["term.info.boot_kernel_params"], None),
            ("plymouth_enabled", T["field.plymouth"], "switch", False,
             T["term.info.plymouth_enabled"], None),
            ("plymouth_theme", T["field.plymouthTheme"], "text", "",
             T["term.info.plymouth_theme"], None),
        ],
    },
    # Real (2026-12-26): the web section DESK. "Mehrere …" shows a switch
    # per desktop, the login screen and - GNOME and KDE together - the SSH
    # password prompt, as the web unfolds them (form.js syncDesktopChoice).
    # Left out for now: the GNOME tray hint, its button adds a package.
    T["sec.desktop"]: {
        T["term.sub.desktopUi"]: [
            ("desktop_environment", T["field.desktopEnv"], "select", "kde",
             T["term.info.desktop_environment"],
             "tpl:desktop_environment"),
        ] + [(f"de_{d}", label, "switch", False,
              T["term.info.de_multi"], None)
             for d, label in (("gnome", "GNOME"), ("kde", "KDE Plasma 6"),
                              ("xfce", "XFCE"), ("cinnamon", "Cinnamon"),
                              ("cosmic", "COSMIC"), ("i3", "i3 (X11)"),
                              ("sway", "Sway (Wayland)"), ("hyprland", "Hyprland (Wayland)"))] + [
            ("display_manager", T["field.displayManager"], "select", "",
             T["term.info.display_manager"], "tpl:display_manager"),
            ("ssh_askpass", T["field.sshAskpass"], "select", "",
             T["term.info.ssh_askpass"], "tpl:ssh_askpass"),
            ("autologin_user", T["field.autologin"], "text", "",
             T["term.info.autologin_user"], None),
        ],
    },
    # Real (2026-12-26): the web section NETW. The port fields only with
    # their switch on, as in the web (_sync_rows).
    T["sec.network"]: {
        T["term.sub.netFirewall"]: [
            ("networkmanager", T["field.networkmanager"], "switch", True,
             T["term.info.networkmanager"], None),
            ("ssh", T["field.ssh"], "switch", False,
             T["term.info.ssh"], None),
            ("firewall_disable", T["field.firewallDisable"], "switch", False,
             T["term.info.firewall_disable"], None),
            ("firewall_tcp_enable", T["field.firewallTcpEnable"], "switch", True,
             T["term.info.firewall_tcp_enable"], None),
            ("firewall_tcp_ports", T["term.label.firewall_tcp_ports"], "text", "22",
             T["term.info.firewall_tcp_ports"], None),
            ("firewall_udp_enable", T["field.firewallUdpEnable"], "switch", False,
             T["term.info.firewall_udp_enable"], None),
            ("firewall_udp_ports", T["term.label.firewall_udp_ports"], "text", "",
             T["term.info.firewall_udp_ports"], None),
        ],
    },
    # Real (2026-12-26): the web section NIXS. Left out for now: the
    # button "flake.nix anlegen" (its hint shows), it asks a host name and
    # turns the config into a flake.
    # Real (2026-12-26): the web section USER - one card per user (users.js),
    # the first one is the form's primary user, the others extra_users.
    T["sec.user"]: {
        T["sec.user"]: [
            ("users", T["sec.user"], "users", [],
             T["term.info.users"], None),
            ("guest_user", T["field.guestUser"], "switch", False,
             T["term.info.guest_user"], None),
        ],
    },
    # Real (2026-12-26): the web section HOME - the HM files of hm_dir
    # (form.js loadHmFileList) and the home-manager module options.
    T["sec.homeManager"]: {
        T["sec.homeManager"]: [
            ("hm_files", T["term.label.hm_files"], "hmfiles", [],
             T["term.info.hm_files"], None),
            ("hm_use_global_pkgs", T["hm.useGlobalPkgs"], "switch", False,
             "home-manager.useGlobalPkgs", None),
            ("hm_use_user_packages", T["hm.useUserPackages"], "switch", False,
             "home-manager.useUserPackages", None),
            ("hm_plasma_manager", "plasma-manager", "switch", False,
             "home-manager.sharedModules: plasma-manager", None),
            ("hm_shared_modules_extra", T["hm.sharedModulesExtra"], "textarea", "",
             T["term.info.hm_shared_modules_extra"], None),
        ],
    },
    # Real (2026-12-26): the web section PROG - switches, AppImage and
    # Firefox details, Flatpak remotes and the package list with search.
    T["sec.packages"]: {
        T["sec.packages"]: [
            ("allowUnfree", T["field.allowUnfree"], "switch", False,
             T["term.info.allowUnfree"], None),
            ("steam", T["field.steam"], "switch", False, "programs.steam.enable", None),
            ("appimage", T["field.appimage"], "switch", False,
             T["term.info.appimage"], None),
            ("appimage_libs", T["field.appimageLibs"], "text", "",
             T["term.info.appimage_libs"], None),
            ("firefox", T["field.firefox"], "switch", False, "programs.firefox.enable", None),
            ("firefox_lang_packs", T["field.firefoxLangPacks"], "text", "",
             T["term.info.firefox_lang_packs"], None),
            ("firefox_prefs", T["field.firefoxPrefs"], "textarea", "",
             T["term.info.firefox_prefs"], None),
            ("flatpak_enable", T["field.flatpak"], "switch", False, "services.flatpak.enable", None),
            ("flatpak_remotes", T["field.flatpakRemotes"], "remotes", [],
             T["term.info.flatpak_remotes"], None),
            ("packages", T["hm.packages"], "packages", [],
             T["term.info.packages"], None),
        ],
    },
    T["sec.nixSystem"]: {
        T["sec.nixSystem"]: [
            ("flakes", T["field.flakes"], "switch", False,
             T["term.info.flakes"], None),
            ("nix_optimize_store", T["field.optimizeStore"], "switch", False,
             T["term.info.nix_optimize_store"], None),
            ("nix_gc", T["field.gc"], "switch", False,
             T["term.info.nix_gc"], None),
            ("nix_gc_frequency", T["field.gcFrequency"], "select", "weekly",
             T["term.info.nix_gc_frequency"], "tpl:nix_gc_frequency"),
            ("nix_gc_age", T["field.gcAge"], "select", "30d",
             "nix.gc.options = --delete-older-than …", "tpl:nix_gc_age"),
            ("auto_upgrade", T["field.autoUpgrade"], "switch", False,
             T["term.info.auto_upgrade"], None),
            ("auto_upgrade_operation", T["field.autoUpgradeOp"], "select", "boot",
             T["term.info.auto_upgrade_operation"], "tpl:auto_upgrade_operation"),
            ("auto_upgrade_nopass", T["field.autoUpgradeNopass"], "switch", True,
             T["term.info.auto_upgrade_nopass"], None),
        ],
    },
    # Real (2026-12-26): the web section FSYS. Old generations (nix.gc)
    # belong to "Nix & System" in the web and come there.
    T["sec.filesystem"]: {
        T["term.sub.allFs"]: [
            ("smartd", T["field.smartd"], "switch", False,
             T["term.info.smartd"], None),
            ("tmp_use_tmpfs", T["field.tmpUseTmpfs"], "switch", False,
             T["term.info.tmp_use_tmpfs"], None),
            ("tmp_tmpfs_size", T["field.tmpTmpfsSize"], "text", "50%",
             T["term.info.tmp_tmpfs_size"], None),
            ("tmp_clean_on_boot", T["field.tmpCleanOnBoot"], "switch", False,
             T["term.info.tmp_clean_on_boot"], None),
        ],
        T["sec.fsBtrfs"]: [
            ("btrfs_scrub", T["field.btrfsScrub"], "switch", False,
             T["term.info.btrfs_scrub"], None),
            ("btrfs_balance", T["field.btrfsBalance"], "switch", False,
             T["term.info.btrfs_balance"], None),
            ("btrfs_balance_frequency", T["field.gcFrequency"], "select", "weekly",
             T["term.info.btrfs_balance_frequency"], "tpl:btrfs_balance_frequency"),
            ("btrfs_balance_dusage", T["field.btrfsBalanceDusage"], "number", 20,
             T["term.info.btrfs_balance_dusage"], None),
            ("btrfs_balance_musage", T["field.btrfsBalanceMusage"], "number", 30,
             T["term.info.btrfs_balance_musage"], None),
            ("snapper_enable", T["field.snapperEnable"], "switch", False,
             T["term.info.snapper_enable"], None),
            ("snapper_configs", T["term.label.snapper_configs"], "snapper", [],
             T["term.info.snapper_configs"], None),
        ],
    },
}
# Web sections made of plain switches (2026-12-26): one row each here -
# chapter, key, label key in de.json, kind, default, info, choices, and the
# switch that unfolds it in the web (form.js toggle…Options), or None.
PLAIN = [
    (T["sec.services"], "printing", "field.printing", "switch", False,
     T["term.info.printing"], None, None),
    (T["sec.services"], "avahi", "field.avahi", "switch", False,
     T["term.info.avahi"], None, None),
    (T["sec.services"], "bluetooth", "field.bluetooth", "switch", False,
     "hardware.bluetooth.enable", None, None),
    (T["sec.services"], "blueman", "field.blueman", "switch", False,
     T["term.info.blueman"], None, None),
    (T["sec.services"], "libinput", "field.libinput", "switch", False,
     "services.libinput.enable", None, None),
    (T["sec.services"], "fprintd", "field.fprintd", "switch", False,
     "services.fprintd.enable", None, None),
    (T["sec.services"], "pcscd", "field.pcscd", "switch", False,
     "services.pcscd.enable", None, None),
    (T["sec.services"], "sunshine", "field.sunshine", "switch", False,
     "services.sunshine.enable", None, None),
    (T["sec.audio"], "pipewire", "field.pipewire", "switch", False,
     "services.pipewire.enable", None, None),
    (T["sec.audio"], "pipewire_32bit", "field.pipewire32bit", "switch", False,
     "services.pipewire.alsa.support32Bit", None, "pipewire"),
    (T["sec.hardware"], "enable_all_firmware", "field.enableAllFirmware", "switch", False,
     "hardware.enableAllFirmware", None, None),
    (T["sec.hardware"], "cpu_microcode", "field.cpuMicrocode", "select", "none",
     "hardware.cpu.<intel|amd>.updateMicrocode", "tpl:cpu_microcode", None),
    (T["sec.hardware"], "opengl", "field.opengl", "switch", False,
     "hardware.graphics.enable", None, None),
    (T["sec.hardware"], "opengl_32bit", "field.opengl32bit", "switch", False,
     "hardware.graphics.enable32Bit", None, "opengl"),
    (T["sec.hardware"], "zram_swap", "field.zramSwap", "switch", False,
     "zramSwap.enable", None, None),
    (T["sec.hardware"], "openrgb", "field.openrgb", "switch", False,
     "services.hardware.openrgb.enable", None, None),
    (T["sec.hardware"], "ledger", "field.ledger", "switch", False,
     "hardware.ledger.enable", None, None),
    (T["sec.hardware"], "ratbagd", "field.ratbagd", "switch", False,
     T["term.info.ratbagd"], None, None),
    (T["sec.virtualization"], "docker", "field.docker", "switch", False,
     "virtualisation.docker.enable", None, None),
    (T["sec.virtualization"], "docker_rootless", "field.dockerRootless", "switch", False,
     "virtualisation.docker.rootless", None, "docker"),
    (T["sec.virtualization"], "podman", "field.podman", "switch", False,
     "virtualisation.podman.enable", None, None),
    (T["sec.virtualization"], "podman_docker_compat", "field.podmanDockerCompat", "switch", False,
     "virtualisation.podman.dockerCompat", None, "podman"),
    (T["sec.virtualization"], "virtualbox_host", "field.virtualboxHost", "switch", False,
     "virtualisation.virtualbox.host.enable", None, None),
    (T["sec.virtualization"], "virtualbox_guest", "field.virtualboxGuest", "switch", False,
     "virtualisation.virtualbox.guest.enable", None, None),
    (T["sec.virtualization"], "virtualbox_guest_drag_drop", "field.virtualboxGuestDnd", "switch", False,
     "virtualisation.virtualbox.guest.dragAndDrop", None, "virtualbox_guest"),
    (T["sec.virtualization"], "libvirtd", "field.libvirtd", "switch", False,
     "virtualisation.libvirtd.enable", None, None),
    (T["sec.virtualization"], "virt_manager", "field.virtManager", "switch", False,
     "programs.virt-manager.enable", None, "libvirtd"),
]
for _ch, _key, _lk, _kind, _default, _info, _opts, _parent in PLAIN:
    SECTIONS.setdefault(_ch, {}).setdefault(_ch, []).append(
        (_key, T[_lk], _kind, _default, _info, _opts))
# Real (2026-12-26): the web section FONT - its checkboxes, read from the
# template (value and label), one switch each; the list "fonts" in the form.
FONTS = re.findall(r'class="font-check" value="([^"]+)">\s*<span>([^<]+)</span>',
                   (pathlib.Path(__file__).resolve().parents[2]
                    / "nico/templates/index.html").read_text(encoding="utf-8"))  # outside-config
SECTIONS[T["sec.fonts"]] = {T["sec.fonts"]: [
    (f"font_{value}", label, "switch", False, f"fonts.packages: pkgs.{value}", None)
    for value, label in FONTS] + [
    ("fonts_extra", T["field.fontsExtra"], "textarea", "",
     T["term.info.fonts_extra"], None)]}
PLAIN_PARENT = {row[1]: row[7] for row in PLAIN if row[7]}
PLAIN_PARENT.update(appimage_libs="appimage", firefox_lang_packs="firefox",
                    firefox_prefs="firefox", flatpak_remotes="flatpak_enable",
                    snapper_configs="snapper_enable")
# form.js SN_DEFAULTS and SNAPPPER_NAME_RE
SN_DEFAULTS = {"name": "", "mountpoint": "", "hourly": 5, "daily": 7, "weekly": 0,
               "monthly": 1, "yearly": 0}
SN_TIMELINE = ("hourly", "daily", "weekly", "monthly", "yearly")
SN_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
# users.js: wheel is never preset; shells of the select
DEFAULT_USER_GROUPS = ["networkmanager"]
USER_SHELLS = ("bash", "zsh", "fish", "nushell")
NEW_USER = {"username": "", "description": "", "initial_password": "", "uid": "",
            "groups": list(DEFAULT_USER_GROUPS), "shell": "bash", "extra_nix": "",
            "_has_pw": False, "hashed_password": "", "_hash": True, "_both": False}
FLATHUB = {"name": "flathub", "url": "https://flathub.org/repo/flathub.flatpakrepo"}
GNOME_INDICATOR_PKG = "gnomeExtensions.appindicator"   # form.js
# Chapters in the order of the web form (index.html).
SECTIONS = {k: SECTIONS[k] for k in (
    T["sec.system"], T["sec.boot"], T["sec.localization"], T["sec.network"], T["sec.services"], T["sec.desktop"], T["sec.audio"],
    T["sec.user"], T["sec.packages"], T["sec.fonts"], T["sec.nixSystem"], T["sec.homeManager"], T["sec.hardware"], T["sec.virtualization"], T["sec.filesystem"])}

# The panel of a Home Manager file (sidebar.js _populateHmPanel, 2026-12-26):
# its own chapters, read from the file by the same patterns as the web, and
# saved by /api/hm/patch 0.8 s after the last change - as the web does.
def hm_sections(shell: str | None) -> dict:
    out = {
        T["hm.argsSection"]: {T["hm.argsSection"]: [
            ("hmf_args", T["hm.argsSection"], "hmargs", [],
             T["term.info.hmf_args"],
             None)]},
        T["hm.userSection"]: {T["hm.userSection"]: [
            ("hmf_username", T["hm.username"], "text", "", "home.username", None),
            ("hmf_home_dir", T["hm.homeDir"], "text", "", "home.homeDirectory", None),
            ("hmf_state_version", T["hm.stateVersion"], "text", "", "home.stateVersion", None),
            ("hmf_enable", T["hm.hmEnable"], "switch", False,
             "programs.home-manager.enable", None)]},
    }
    if shell:
        title = f"{T['hm.shell']} ({shell})"
        out[title] = {title: [
            ("hmf_init_extra", T["hm.shellInitExtra"], "textarea", "",
             T["hm.shellInitExtraHint"], None)]}
    out[T["hm.packages"]] = {T["hm.packages"]: [
        ("hmf_packages", T["hm.packages"], "textarea", "",
         "home.packages " + T["hm.packagesHint"], None)]}
    return out


# The flake.nix panel (sidebar.js _populateFlakeFormFromFile, flake-form in
# index.html): values from /api/parse/flake, saved on F2 or a file switch by
# /api/config/flake - as the web does (no autosave here).
FL_DEFAULTS = {"flf_description": "", "flf_arch": "x86_64-linux",
               "flf_channel": "nixos-unstable", "flf_hm_input": False,
               "flf_hm_follows": True, "flf_hm_module": True,
               "flf_nixos_hardware": False, "flf_plasma_manager": False}
FL_KEYS = {"flf_description": "flake_description", "flf_arch": "flake_arch",
           "flf_channel": "flake_nixpkgs_channel", "flf_hm_input": "flake_hm_input",
           "flf_hm_follows": "flake_hm_follows", "flf_hm_module": "flake_hm_module",
           "flf_nixos_hardware": "flake_nixos_hardware",
           "flf_plasma_manager": "flake_plasma_manager"}
FL_ARCHS = ["x86_64-linux", "aarch64-linux"]


def fl_sections() -> dict:
    hint = lambda k: f" [$text-muted]{T[k]}[/]"
    return {
        T["fl.sec.general"]: {T["fl.sec.general"]: [
            ("flf_description", T["fl.field.description"], "text", "", "description", None),
            ("flf_arch", T["fl.field.arch"], "select", "x86_64-linux",
             T["fl.hint.arch"], "dyn:arch")]},
        T["fl.sec.inputs"]: {T["fl.sec.inputs"]: [
            ("flf_channel", T["fl.field.channel"], "select", "nixos-unstable",
             T["fl.hint.channel"], "dyn:channel"),
            ("flf_hm_input", T["fl.field.hmInput"], "switch", False, T["fl.hint.hmInput"], None),
            ("flf_hm_follows", T["fl.field.hmFollows"], "switch", True,
             "inputs.nixpkgs.follows", None),
            ("flf_nixos_hardware", T["fl.field.nixosHardware"], "switch", False,
             T["fl.hint.nixosHardware"], None),
            ("flf_plasma_manager", T["fl.field.plasmaManager"], "switch", False,
             T["fl.hint.plasmaManager"], None)]},
        T["fl.sec.outputs"]: {T["fl.sec.outputs"]: [
            ("flf_hm_module", T["fl.field.hmModule"], "switch", True,
             "nixosModules.home-manager", None)]},
        T["fl.sec.hosts"]: {T["fl.sec.hosts"]: [
            ("flf_hosts", T["fl.sec.hosts"], "flhosts", [], "nixosConfigurations", None)]},
    }


def _nix_get_str(content: str, key: str):
    m = re.search(re.escape(key) + r'\s*=\s*"([^"]*)"', content, re.M)
    return m.group(1) if m else None


def _nix_get_bool(content: str, key: str):
    m = re.search(re.escape(key) + r"\s*=\s*(true|false)", content, re.M)
    return (m.group(1) == "true") if m else None


def hm_read(content: str) -> dict:
    """sidebar.js _nixGetHmArgs, _nixGetStr, _hmGetShell, _hmGetInitExtra,
    _hmGetPackages: the HM panel's values from the file text."""
    m = re.search(r"^\s*\{([^}]*)\}\s*:", content, re.M)
    args = [a.strip() for a in m.group(1).split(",")] if m else []
    shell = next((sh for sh in ("bash", "zsh", "fish")
                  if re.search(rf"programs\.{sh}\s*=\s*\{{", content)), None)
    init = ""
    if shell:
        mi = re.search(r"(?:initExtra|shellInit)\s*=\s*''([\s\S]*?)''", content, re.M)
        raw = re.sub(r"^\n", "", mi.group(1)).rstrip() if mi else ""
        if raw:
            lines = raw.split("\n")
            ind = min(len(l) - len(l.lstrip()) for l in lines if l.strip())
            init = "\n".join(l[ind:] for l in lines).rstrip()
    pkgs: list[str] = []
    mp = re.search(r"home\.packages\s*=(?:\s*with\s+pkgs\s*;)?\s*\[([\s\S]*?)\]", content, re.M)
    if mp:
        pkgs = re.findall(r"pkgs\.([\w_-]+)", mp.group(1)) or [
            x for x in mp.group(1).split() if not x.startswith("#") and re.fullmatch(r"[\w_-]+", x)]
    return {"hmf_args": [a for a in args if a and a != "..."],
            "hmf_username": _nix_get_str(content, "home.username") or "",
            "hmf_home_dir": _nix_get_str(content, "home.homeDirectory") or "",
            "hmf_state_version": _nix_get_str(content, "home.stateVersion") or "",
            "hmf_enable": bool(_nix_get_bool(content, "programs.home-manager.enable")),
            "hmf_init_extra": init, "hmf_packages": "\n".join(pkgs), "_shell": shell}


def nested_text(nested, mode: str) -> str:
    """ui.js _showNestedBricksModal: body, one row per nesting, the fix."""
    from rich.markup import escape
    rows = []
    for n in nested or []:
        where = f"{n.get('file')}:{n.get('line')}" if n.get("file") else tr("brix.nested.line", n.get("line"))
        rows.append(T["brix.nested.row"].replace("{0}", where)
                    .replace("{1}", str(n.get("outer"))).replace("{2}", str(n.get("inner"))))
    return escape(T[f"brix.nested.body.{mode}"] + "\n\n" + "\n".join(rows)
                  + "\n\n" + T["brix.nested.fix"])


def system_clipboard(text: str) -> bool:
    """Hand text to the desktop's clipboard. Textual copies with OSC 52,
    which Konsole and many other terminals ignore (Martin 2026-12-26: the
    rebuild log could not be copied). Tries the usual tools, then KDE's
    Klipper over D-Bus; on the text console there is no clipboard."""
    import shutil
    import subprocess
    cmds = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        cmds.append(["wl-copy"])
    if os.environ.get("DISPLAY"):
        if shutil.which("xclip"):
            cmds.append(["xclip", "-selection", "clipboard"])
        if shutil.which("xsel"):
            cmds.append(["xsel", "--clipboard", "--input"])
    for cmd in cmds:
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), timeout=5, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except (OSError, subprocess.SubprocessError):
            continue
    qdbus = shutil.which("qdbus") or shutil.which("qdbus6")
    if qdbus and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        try:
            subprocess.run([qdbus, "org.kde.klipper", "/klipper",
                            "org.kde.klipper.klipper.setClipboardContents", text],
                           timeout=5, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False


RESERVED_BRICK = "nico-inactive-packages"      # preview.js


def bracket_details(details) -> str:
    """brix.js _bracketDetails."""
    out = []
    for d in details or []:
        if isinstance(d, str):
            out.append(d)
            continue
        key = "brix.bracketExtra" if d.get("kind") == "extra" else "brix.bracketUnclosed"
        out.append(T[key].replace("{0}", str(d.get("n"))).replace("{1}", str(d.get("char"))))
    return ", ".join(out)


def brick_err_text(data: dict) -> str:
    """brix.js _brickErrText: Nix's own first line for a brick that would
    break the file."""
    msg = t_err(data.get("error"))
    if data.get("error") == "ERR_BRICK_BREAKS_FILE" and data.get("detail"):
        detail = str(data["detail"])
        first = re.sub(r"^error:\s*", "", detail.split("\n")[0]).strip()
        pos = re.search(r"\bat\s*\S*?:(\d+):(\d+)", detail)
        msg += " " + first + (f" ({pos.group(1)}:{pos.group(2)})" if pos else "")
    return msg


def split_nico_header(content: str) -> tuple[str, str]:
    """sidebar.js _splitNicoHeader: the lines up to # nico-version (within
    the first six), and the rest exactly as it is in the file."""
    lines = content.split("\n")
    end = next((i for i in range(min(len(lines), 6))
                if lines[i].startswith("# nico-version:")), -1)
    if end == -1:
        return "", content
    return "\n".join(lines[:end + 1]), "\n".join(lines[end + 1:])


def header_lines(header: str) -> int:
    """How many lines of the file stand above the text editor. Shown is
    always the file's number: these plus the editor's own line."""
    return header.count("\n") + 1 if header else 0


def panel_mode(content: str, default: str) -> str:
    """sidebar.js _effectivePanelMode: 'r' (text) or 'p' (panel)."""
    if default == "x":
        return "r"
    m = re.search(r"^# nico-version: (?:[a-z]+#)?[0-9a-f]{8}#([pr])", content, re.M)
    return m.group(1) if m else ("p" if default == "p" else "r")


FIELDS = {f[0]: f for sub in SECTIONS.values() for fields in sub.values() for f in fields}
# The web's section codes of the chapters (index.html data-section).
CHAPTER_CODES = {T["sec.system"]: "SYST", T["sec.boot"]: "BOOT", T["sec.localization"]: "I18N", T["sec.network"]: "NETW",
                 T["sec.services"]: "SERV", T["sec.desktop"]: "DESK", T["sec.audio"]: "AUDI", T["sec.user"]: "USER",
                 T["sec.packages"]: "PROG", T["sec.fonts"]: "FONT", T["sec.nixSystem"]: "NIXS",
                 T["sec.homeManager"]: "HOME", T["sec.hardware"]: "HDWR", T["sec.virtualization"]: "VIRT",
                 T["sec.filesystem"]: "FSYS"}
class _SelectOptions(html.parser.HTMLParser):
    """(label, value) of every <select id=...> in the web template."""

    def __init__(self) -> None:
        super().__init__()
        self.found: dict[str, list[tuple[str, str]]] = {}
        self._select: str | None = None
        self._value: str | None = None
        self._text = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "select" and a.get("id"):
            self._select = a["id"]
            self.found[self._select] = []
        elif tag == "option" and self._select:
            self._value, self._text = a.get("value", ""), ""
            self._key = a.get("data-i18n")   # applyTranslations: the text in this language

    def handle_data(self, data):
        if self._value is not None:
            self._text += data

    def handle_endtag(self, tag):
        if tag == "option" and self._select and self._value is not None:
            label = T[self._key] if self._key else " ".join(self._text.split())
            self.found[self._select].append((label, self._value))
            self._value = None
        elif tag == "select":
            self._select = None


_TEMPLATE_OPTIONS: dict | None = None


def template_options(select_id: str) -> list[tuple[str, str]]:
    """The choices of a select in the web form (templates/index.html), so
    both interfaces offer the same list."""
    global _TEMPLATE_OPTIONS
    if _TEMPLATE_OPTIONS is None:
        parser = _SelectOptions()
        parser.feed((ROOT / "nico/templates/index.html").read_text(encoding="utf-8"))  # outside-config
        _TEMPLATE_OPTIONS = parser.found
    opts = list(_TEMPLATE_OPTIONS.get(select_id, []))
    if select_id == "extra_locale":
        # The web: a switch shows the select, off sends "" (form.js).
        opts = [(T["term.optOff"], "")] + opts
    return opts


def field_options(spec, value) -> list[tuple[str, str]]:
    """Choices of a select field; a value from the file that is not among
    them is kept and offered first, not replaced."""
    if isinstance(spec, str) and spec.startswith("tpl:"):
        opts = template_options(spec[4:])
    else:
        opts = [(o, o) for o in spec or []]
    if value not in [v for _l, v in opts]:
        opts = [(tr("term.fromFile", value), value)] + opts
    return opts


# Fields read and written for real (step 5): the file's form comes from the
# server (/api/parse/co, a complete form since 2026-12-26), changes go back
# with it as a whole (/api/config) - the web form's way, its guards included.
REAL_FIELDS = ("hostname", "state_version", "nix_args",
               "timezone", "locale", "keyboard_layout", "keyboard_console", "extra_locale",
               "networkmanager", "ssh", "firewall_disable", "firewall_tcp_enable",
               "firewall_tcp_ports", "firewall_udp_enable", "firewall_udp_ports",
               "boot_loader", "boot_efi_can_touch", "boot_efi_mount_point",
               "boot_config_limit_enabled", "boot_config_limit", "boot_kernel",
               "boot_kernel_manual", "boot_kernel_params", "plymouth_enabled",
               "plymouth_theme",
               "desktop_environment", "display_manager", "ssh_askpass", "autologin_user",
               "smartd", "tmp_use_tmpfs", "tmp_tmpfs_size", "tmp_clean_on_boot",
               "btrfs_scrub", "btrfs_balance", "btrfs_balance_frequency",
               "btrfs_balance_dusage", "btrfs_balance_musage", "snapper_enable",
               "flakes", "nix_optimize_store", "nix_gc", "nix_gc_frequency", "nix_gc_age",
               "auto_upgrade", "auto_upgrade_operation", "auto_upgrade_nopass",
               "allowUnfree", "steam", "appimage", "appimage_libs", "firefox",
               "firefox_lang_packs", "firefox_prefs", "flatpak_enable", "flatpak_remotes",
               "packages", "snapper_configs", "fonts_extra", "users", "guest_user",
               "hm_use_global_pkgs", "hm_use_user_packages", "hm_plasma_manager",
               "hm_shared_modules_extra")
# "Mehrere …": one switch per desktop, de_<name> here, the list
# desktop_environments in the form (form.js chosenDesktops).
DE_KEYS = ("gnome", "kde", "xfce", "cinnamon", "cosmic", "i3", "sway", "hyprland")
REAL_FIELDS += tuple(f"de_{d}" for d in DE_KEYS)
REAL_FIELDS += tuple(row[1] for row in PLAIN)
REAL_FIELDS += tuple(f"font_{value}" for value, _label in FONTS)
# form.js DE_DEFAULT_DM and DE_CONFLICTS (validator.DESKTOP_CONFLICTS).
DE_DEFAULT_DM = {"gnome": "gdm", "kde": "sddm", "xfce": "lightdm",
                 "cinnamon": "lightdm", "cosmic": "cosmic"}
DE_CONFLICTS = (("gnome", "cinnamon"),)
# The spelling check of form.js KERNEL_MANUAL_RE (brix.kernel_attr): what
# does not match is not written - the web says so under the field.
KERNEL_MANUAL_RE = re.compile(r"^(?:pkgs\.)?(?:\d+\.\d+|linuxPackages(?:_[A-Za-z0-9]+)+)$")
# Labels of the real fields as the web shows them (de.json).
REAL_LABELS = {**{row[1]: row[2] for row in PLAIN},"hostname": "field.hostname", "nix_args": "field.nixArgs",
               "timezone": "field.timezone", "locale": "field.locale",
               "keyboard_layout": "field.keyboardLayout",
               "keyboard_console": "field.keyboardConsole",
               "extra_locale": "field.extraLocale",
               "networkmanager": "field.networkmanager", "ssh": "field.ssh",
               "firewall_disable": "field.firewallDisable",
               "firewall_tcp_enable": "field.firewallTcpEnable",
               "firewall_udp_enable": "field.firewallUdpEnable",
               "boot_loader": "field.bootLoader", "boot_efi_can_touch": "field.bootCanTouch",
               "boot_efi_mount_point": "field.bootEfiMount",
               "boot_config_limit": "field.bootConfigLimit", "boot_kernel": "field.kernel",
               "boot_kernel_params": "field.kernelParams", "plymouth_enabled": "field.plymouth",
               "plymouth_theme": "field.plymouthTheme",
               "desktop_environment": "field.desktopEnv",
               "display_manager": "field.displayManager", "ssh_askpass": "field.sshAskpass",
               "autologin_user": "field.autologin", "smartd": "field.smartd",
               "tmp_use_tmpfs": "field.tmpUseTmpfs", "tmp_tmpfs_size": "field.tmpTmpfsSize",
               "tmp_clean_on_boot": "field.tmpCleanOnBoot", "btrfs_scrub": "field.btrfsScrub",
               "btrfs_balance": "field.btrfsBalance",
               "btrfs_balance_frequency": "field.btrfsBalanceFrequency",
               "btrfs_balance_dusage": "field.btrfsBalanceDusage",
               "btrfs_balance_musage": "field.btrfsBalanceMusage",
               "snapper_enable": "field.snapperEnable", "flakes": "field.flakes",
               "fonts_extra": "field.fontsExtra", "guest_user": "field.guestUser",
               "hm_use_global_pkgs": "hm.useGlobalPkgs",
               "hm_use_user_packages": "hm.useUserPackages",
               "hm_shared_modules_extra": "hm.sharedModulesExtra",
               "nix_optimize_store": "field.optimizeStore", "nix_gc": "field.gc",
               "nix_gc_frequency": "field.gcFrequency", "nix_gc_age": "field.gcAge",
               "auto_upgrade": "field.autoUpgrade",
               "auto_upgrade_operation": "field.autoUpgradeOp",
               "auto_upgrade_nopass": "field.autoUpgradeNopass",
               "allowUnfree": "field.allowUnfree", "steam": "field.steam",
               "appimage": "field.appimage", "appimage_libs": "field.appimageLibs",
               "firefox": "field.firefox", "firefox_lang_packs": "field.firefoxLangPacks",
               "flatpak_enable": "field.flatpak", "flatpak_remotes": "field.flatpakRemotes"}
REAL_FILE = "configuration.nix"     # opened first
NO_FORM = T["term.noForm"]

FILES = [  # a config of realistic size, to see how the picker copes
    "configuration.nix", "flake.nix", "flake.lock",
    "hosts/nix-desktop/default.nix", "hosts/nix-desktop/hardware-configuration.nix",
    "hosts/nix-laptop/default.nix", "hosts/nix-laptop/hardware-configuration.nix",
    "hosts/nix-vm/default.nix", "hosts/nix-vm/hardware-configuration.nix",
    "home/martin.nix", "home/guenther.nix",
    "modules/efi-backup.nix", "modules/printing.nix", "modules/syncthing.nix",
]

# (key, label, action, short label for narrow windows). Order as the
# header menus of the web interface (Martin 2026-12-25); F1 help and F10
# quit as in mc and most console programs.
KEYS = [
    ("f1", T["header.helpDocs"], "help", T["header.helpDocs"]),
    ("f2", T["btn.save"], "save", T["term.keySaveShort"]),
    ("f3", T["sidebar.title"], "toggle_view", T["term.keyFilesShort"]),
    ("f4", "NixOS", "nixos", "NixOS"),
    ("f5", T["header.miscTitle"], "tools", T["term.keyToolsShort"]),
    ("f6", T["admin.tab.einstellungen"], "settings", T["term.keySettingsShort"]),
    ("f7", T["term.keyDiscard"], "discard", T["term.keyDiscardShort"]),
    ("f10", T["quit.quit"], "quit_app", T["term.keyQuitShort"]),
]


DESKTOPS = {"kde": "services.desktopManager.plasma6.enable = true;",
            "gnome": "services.desktopManager.gnome.enable = true;",
            "cinnamon": "services.xserver.desktopManager.cinnamon.enable = true;",
            "xfce": "services.xserver.desktopManager.xfce.enable = true;"}
# Text that marks a field's line in the code, for the highlight.
FIELD_CODE = {
    "hostname": "networking.hostName", "timezone": "time.timeZone",
    "locale": "i18n.defaultLocale", "keyboard_layout": "xkb.layout",
    "keyboard_console": "console.keyMap", "extra_locale": "extraLocaleSettings",
    "boot_loader": "boot.loader.", "boot_config_limit": "configurationLimit",
    "boot_config_limit_enabled": "configurationLimit",
    "boot_efi_can_touch": "canTouchEfiVariables", "boot_efi_mount_point": "efiSysMountPoint",
    "boot_kernel": "kernelPackages", "boot_kernel_manual": "kernelPackages",
    "boot_kernel_params": "kernelParams", "plymouth_enabled": "plymouth.enable",
    "plymouth_theme": "plymouth.theme", "desktop_environment": "DESK",
    **{f"de_{d}": "DESK" for d in DE_KEYS}, "display_manager": "displayManager",
    "ssh_askpass": "askPassword", "autologin_user": "autoLogin",
    "smartd": "smartd", "tmp_use_tmpfs": "useTmpfs", "tmp_tmpfs_size": "tmpfsSize",
    "tmp_clean_on_boot": "cleanOnBoot", "btrfs_scrub": "autoScrub",
    "btrfs_balance": "btrfs-balance", "btrfs_balance_frequency": "OnCalendar",
    "btrfs_balance_dusage": "dusage", "btrfs_balance_musage": "musage",
    "snapper_enable": "snapper", "firewall_disable": "firewall.enable",
    "flakes": "experimental-features", "nix_optimize_store": "auto-optimise-store",
    "nix_gc": "nix.gc", "nix_gc_frequency": "dates", "nix_gc_age": "delete-older-than",
    "auto_upgrade": "autoUpgrade", "auto_upgrade_operation": "operation",
    "auto_upgrade_nopass": "nixos-upgrade", "allowUnfree": "allowUnfree",
    "steam": "programs.steam", "appimage": "appimage", "appimage_libs": "appimage",
    "firefox": "programs.firefox", "firefox_lang_packs": "languagePacks",
    "firefox_prefs": "preferences", "flatpak_enable": "flatpak",
    "flatpak_remotes": "flatpak", "packages": "systemPackages",
    "snapper_configs": "snapper.configs", "fonts_extra": "fonts.packages",
    "users": "users.users", "guest_user": "gast",
    "hm_use_global_pkgs": "home-manager", "hm_use_user_packages": "home-manager",
    "hm_plasma_manager": "home-manager", "hm_shared_modules_extra": "home-manager",
    **{f"font_{value}": value for value, _label in FONTS},
    "firewall_tcp_enable": "allowedTCPPorts", "firewall_tcp_ports": "allowedTCPPorts",
    "firewall_udp_enable": "allowedUDPPorts", "firewall_udp_ports": "allowedUDPPorts",
    "networkmanager": "networkmanager.enable", "ssh": "openssh.enable",
    "state_version": "system.stateVersion",
    "nix_args": "{ config",
}


class Dialog(ModalScreen[bool]):
    """A question with buttons. Closed only by a button or Esc (= cancel)."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, title: str, body: str, ok: str | None = T["dialog.ok"],
                 cancel: str | None = T["dialog.cancel"]) -> None:
        super().__init__()
        self.t, self.body, self.ok, self.cancel_label = title, body, ok, cancel

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.t, classes="dialog-title")
            yield Static(self.body, classes="dialog-body")
            with Horizontal(classes="dialog-buttons"):
                if self.cancel_label:
                    yield Button(self.cancel_label, id="cancel")
                if self.ok:
                    yield Button(self.ok, id="ok", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok")

    def action_cancel(self) -> None:
        self.dismiss(False)


def t_or(key, fallback, *args) -> str:
    """core.js tOr: the text of `key` with {0}.. filled in, else the fallback."""
    raw = T.get(key) if key else None
    if not raw or raw == "__TODO__":
        return fallback or ""
    for i, a in enumerate(args):
        raw = raw.replace("{" + str(i) + "}", str(a))
    return raw


class HostPicker(ModalScreen[str | None]):
    """rebuild.js _showHostPicker."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, hosts: list[str], title: str = "", allow_all: bool = False,
                 default: str | None = None) -> None:
        super().__init__()
        self.hosts, self.t, self.allow_all, self.default = hosts, title, allow_all, default

    def compose(self) -> ComposeResult:
        opts = ([(T["flake.allHosts"], "__all__")] if self.allow_all else []) + \
            [(h, h) for h in self.hosts]
        values = [v for _l, v in opts]
        with Vertical(classes="dialog"):
            yield Label(self.t or T["flake.pickHost"], classes="dialog-title")
            yield Static(T["flake.pickHostInfo"], classes="dialog-body")
            yield Select(opts, allow_blank=False, id="hp-sel",
                         value=self.default if self.default in values else values[0])
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["unsaved.cancel"], id="cancel")
                yield Button(T["flake.pickHostOk"], id="ok", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.query_one("#hp-sel", Select).value if event.button.id == "ok"
                     else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


def fit_scroll(screen, sel: str, low: int = 3) -> None:
    """The scrolling part of a dialog gets what is left of the dialog's
    80 % once its other rows are counted, so the buttons always show
    (Martin 2026-12-26: the summary's Schließen was cut in half). Measured
    after layout, again on every resize."""
    def fit() -> None:
        try:
            body = screen.query_one(sel)
        except Exception:
            return
        dlg = body.parent
        other = sum(c.outer_size.height for c in dlg.children if c is not body)
        other += dlg.styles.gutter.height
        body.styles.max_height = max(low, int(screen.size.height * 0.8) - other)
    screen.call_after_refresh(fit)


class ValidationResults(ModalScreen[bool]):
    """admin.js _showValidationResults / showValidationGate: one card per
    finding ("Hinweis N von M"); as a gate red first, the notice on top and
    the force button below everything. True only for the force button."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]
    ICON = {"error": ("✖", "$error"), "warning": ("⚠", "$warning"), "info": ("ⓘ", "$accent")}

    def __init__(self, findings: list[dict], sec_params, client, gate: bool = False,
                 mode: str = "switch", open_settings=None) -> None:
        super().__init__()
        if gate:
            rank = {"error": 0, "warning": 1, "info": 2}
            findings = sorted(findings, key=lambda f: rank.get(f.get("severity"), 3))
        self.findings, self.sec_params, self.client = findings, sec_params, client
        self.gate, self.mode, self.open_settings = gate, mode, open_settings
        # <user-input> is still in the config: nothing to force (rule user_input)
        self.locked = any(f.get("blocks") for f in findings)

    def compose(self) -> ComposeResult:
        n = len(self.findings)
        with Vertical(classes="dialog wide validation"):
            yield Label(T["admin.validation.resultsTitle"], classes="dialog-title")
            with VerticalScroll(id="vr-body"):
                if self.gate:
                    errors = sum(1 for f in self.findings if f.get("severity") == "error")
                    key = "validator.gate.noticeDryRun" if self.mode == "dryrun" \
                        else "validator.gate.noticeBuild"
                    text = tr("validator.gate.noticeLocked", errors, userinput.MARK) if self.locked \
                        else T[key].replace("{0}", str(errors))
                    yield Static(escape_markup(text), classes="vr-notice")
                if not n:
                    yield Static(f"[$success]{escape_markup(T['admin.validation.noFindings'])}[/]")
                for i, f in enumerate(self.findings):
                    icon, color = self.ICON.get(f.get("severity"), ("ⓘ", "$text"))
                    counter = t_or("admin.validation.findingCounter", f"Hinweis {i + 1} von {n}",
                                   i + 1, n)
                    msg = t_or(f.get("message_key"), f.get("message"),
                               *self.sec_params(f.get("params")))
                    detail = t_or(f.get("detail_key"), f.get("detail"),
                                  *self.sec_params(f.get("detail_params")))
                    with Vertical(classes="vr-card"):
                        yield Static(f"[{color}]{icon}[/] [b]{escape_markup(counter)}[/b]\n"
                                     f"{escape_markup(msg)}"
                                     + (f"\n[$text-muted]{escape_markup(detail)}[/]"
                                        if detail else ""))
                        items = f.get("items") or []
                        if len(items) > 5:      # admin.js: more than five unfold
                            with Collapsible(title=T["admin.validation.showAll"]
                                             .replace("{0}", str(len(items))),
                                             collapsed=True, id=f"vr-items-{i}"):
                                yield Static(escape_markup("\n".join(items)))
                        kind = self._read_kind(f)
                        if kind:
                            with Horizontal(classes="vr-actions", id=f"vr-read-{i}"):
                                yield Button(T["hostRead.once"], id=f"once-{i}",
                                             classes="small")
                                yield Button(T["hostRead.release"], id=f"always-{i}",
                                             classes="small")
                        elif f.get("rule_id") == "git_missing_gitignore" and self.open_settings:
                            with Horizontal(classes="vr-actions"):
                                yield Button(T["admin.gitignore.goToSettings"],
                                             id="go-settings", classes="small")
                if self.gate:
                    force = T["validator.gate.forceDryRun" if self.mode == "dryrun"
                               else "validator.gate.forceBuild"]
                    with Horizontal(classes="dialog-buttons"):
                        yield Button(T["validator.gate.cancel"], id="cancel")
                        if not self.locked:
                            yield Button(force, id="force", variant="error")
            if not self.gate:
                with Horizontal(classes="dialog-buttons"):
                    yield Button(T["brix.closeBtn"], id="cancel", variant="primary")

    def on_mount(self) -> None:
        self._fit()

    def on_resize(self) -> None:
        self._fit()

    def _fit(self) -> None:
        # The list scrolls, the buttons stay visible in any window size
        # (dialogs on small screens): .dialog is at most 80 %, and frame,
        # title and buttons take about 11 rows.
        fit_scroll(self, "#vr-body")

    @staticmethod
    def _read_kind(f: dict) -> str | None:
        if f.get("rule_id") != "host_read_off":
            return None
        return {"validator.f.host_read_off_hardware": "read_host_hardware",
                "validator.f.host_read_off_generations": "read_host_generations"}.get(
            f.get("message_key"), "read_host_validator")

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid in ("cancel", "force"):
            self.dismiss(bid == "force")
            return
        if bid == "go-settings":
            self.dismiss(False)
            self.open_settings()
            return
        once = bid.startswith("once-")
        i = int(bid.split("-")[1])
        kind = self._read_kind(self.findings[i])
        if once:
            self.client.read_once.add(kind)
        else:
            try:
                self.client.save_setting("machine", kind, True)
            except ApiError:
                self.app.notify(T["toast.error"], severity="error")
                return
        row = self.query_one(f"#vr-read-{i}")
        await row.remove_children()
        await row.mount(Static(T["hostRead.releasedOnce" if once else "hostRead.released"],
                               classes="hint"))

    def action_cancel(self) -> None:
        self.dismiss(False)


ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def log_line_class(line: str) -> str:
    """rebuild.js _logLineClass: 'error', 'warning' or ''."""
    plain = ANSI_RE.sub("", str(line))
    if re.match(r"^\s*debug:", plain):
        return ""
    if re.search(r"(?:^|\s)error:", plain, re.I):
        return "error"
    if re.search(r"warning:", plain, re.I):
        return "warning"
    return ""


def fmt_elapsed(sec: float) -> str:
    """core.js fmtElapsed."""
    s = max(0, int(sec))
    return f"{s // 60}:{s % 60:02d}"


def fmt_bytes(n: int) -> str:
    """rebuild.js _fmtBytes of the monitor."""
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.1f} KB"
    if n < 1024 ** 3:
        return f"{n / 1024 ** 2:.1f} MB"
    return f"{n / 1024 ** 3:.2f} GB"


def fmt_mb(n) -> str:
    """rebuild.js _fmtBytes of the summary."""
    if not n:
        return "0 MB"
    mb = n / (1024 * 1024)
    return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{max(1, round(mb))} MB"


NIXERR_ARGS = {                                  # rebuild.js _NIXERR_ARGS
    "syntax": [], "option_missing": ["option"], "option_type": ["option", "type"],
    "option_conflict": ["option"], "option_undefined": ["option"],
    "renamed": ["old", "new"], "removed": ["name"],
    "undefined_variable": ["name"], "attr_missing": ["name"],
    "pkg_unfree": ["pkg"], "pkg_insecure": ["pkg"], "pkg_broken": ["pkg"],
    "pkg_platform": ["pkg"], "assertion": [], "path_missing": ["path"],
    "not_in_git": ["path"], "build_failed": ["drv"], "hash_mismatch": ["drv"],
    "download": [], "disk_full": [], "recursion": [], "channel_missing": ["name"],
    "unknown": [],
}


def tr(key: str, *args) -> str:
    """core.js t(): the text with {0}.. filled in."""
    return t_or(key, key, *args)


class Preparing(ModalScreen[None]):
    """rebuild.js _rebuildPreparing: the current step with its seconds."""
    SELF_CLOSING = True     # closed by the flow, not by a button (T-Busy)

    def __init__(self, key: str = "rebuild.preparing.check") -> None:
        super().__init__()
        self.key, self.started = key, time.monotonic()

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("", id="pr-status")

    def on_mount(self) -> None:
        self._tick()
        self.set_interval(1, self._tick)

    def step(self, key: str) -> None:
        self.key, self.started = key, time.monotonic()
        self._tick()

    def _tick(self) -> None:
        # Hidden again before its mount came round: nothing to show.
        for w in self.query("#pr-status"):
            w.update(tr(self.key, round(time.monotonic() - self.started)))


class ForeignFiles(ModalScreen[bool]):
    """git.js showForeignFilesDialog ('pending'): per file Aufnehmen /
    Ausnehmen (preset) / Löschen; deleting asks once for all."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, files: list[str], client, mode: str = "pending") -> None:
        super().__init__()
        self.files, self.client = files, client
        self.cleanup = mode == "cleanup"     # tracked files: keep / untrack

    def compose(self) -> ComposeResult:
        cl = self.cleanup
        with Vertical(classes="dialog wide"):
            yield Label(T["git.foreign.cleanupTitle" if cl else "git.foreign.title"],
                        classes="dialog-title")
            yield Static(T["git.foreign.cleanupBody" if cl else "git.foreign.body"],
                         classes="dialog-body")
            with VerticalScroll(id="ff-list"):
                for i, f in enumerate(self.files):
                    with Horizontal(classes="ff-row"):
                        yield Static(f, classes="ff-name")
                        yield Select([(T["git.foreign.keep" if cl else "git.foreign.include"], "in"),
                                      (T["git.foreign.untrack" if cl else "git.foreign.exclude"], "out"),
                                      (T["git.foreign.delete"], "del")],
                                     value="out", allow_blank=False, id=f"ff-{i}")
            yield Static("", id="ff-err")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["git.foreign.cancel"], id="cancel")
                yield Button(T["git.upkeep.apply" if cl else "git.foreign.apply"], id="ok",
                             variant="primary")

    def on_mount(self) -> None:
        self.query_one("#ff-err").display = False

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "ok":
            self.dismiss(False)
            return
        ins, outs, dels = [], [], []
        for i, f in enumerate(self.files):
            v = self.query_one(f"#ff-{i}", Select).value
            (ins if v == "in" else dels if v == "del" else outs).append(f)
        if dels:
            text = T["git.foreign.deleteConfirmTracked" if self.cleanup
                      else "git.foreign.deleteConfirm"].replace("{0}", str(len(dels))) \
                .replace("{1}", ", ".join(dels))
            self.app.push_screen(Dialog(T["git.foreign.title"], text,
                                        ok=T["git.foreign.delete"]),
                                 lambda ok: self._send(ins, outs, dels) if ok else None)
            return
        self._send(ins, outs, dels)

    def _send(self, ins, outs, dels) -> None:
        if self.cleanup:
            d = self.client.request("POST", "/api/git/foreign-cleanup",
                                    {"keep": ins, "untrack": outs, "delete": dels})
        else:
            d = self.client.request("POST", "/api/git/foreign-decide",
                                    {"include": ins, "exclude": outs, "delete": dels})
        if d.get("success"):
            self.dismiss(True)
            return
        w = self.query_one("#ff-err", Static)
        w.update(f"[$error]{escape_markup(t_err(d.get('error')) or T['toast.error'])}[/]")
        w.display = True

    def action_cancel(self) -> None:
        self.dismiss(False)


class RebuildOptions(ModalScreen[dict | None]):
    """rebuild.js _showRebuildOptions: the same switches, the same
    remembered values, the same command line."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]
    MODE_HINTS = {"switch": "rebuild.modeSwitchHint", "boot": "rebuild.modeBootHint",
                  "test": "rebuild.modeTestHint"}

    def __init__(self, client, host_info: dict, hostname: str | None, mode: str) -> None:
        super().__init__()
        self.client, self.hostname = client, hostname
        self.is_flake = bool(host_info.get("flake_mode"))
        self.mode = mode if mode in ("switch", "boot", "test") else "switch"
        self.safe_hint = {"jobs": 1, "cores": 4, "cpus": 4, "measured": False}
        self.inputs, self.modified = [], {}
        try:
            cfg = client.settings("config")
            app = client.settings("machine")
        except ApiError:
            cfg, app = {}, {}
        if self.is_flake:
            inp = client.request("GET", "/api/rebuild/flake-inputs")
            self.inputs = [n for n in inp.get("inputs") or [] if isinstance(n, str)]
            self.modified = inp.get("modified") if isinstance(inp.get("modified"), dict) else {}
        self.more_open = bool(app.get("rebuild_more_open"))
        self.more_seen = self.more_open
        self.d_safe = bool(app.get("rebuild_safe"))
        if self.d_safe:
            self._fetch_hint()
        self.stored_jobs = app.get("rebuild_safe_jobs") if isinstance(app.get("rebuild_safe_jobs"), int) else None
        self.stored_cores = app.get("rebuild_safe_cores") if isinstance(app.get("rebuild_safe_cores"), int) else None
        self.d_flake = bool(cfg.get("flake_update_on_rebuild")) and self.is_flake
        self.d_terminal = bool(app.get("rebuild_terminal")) and self.more_open
        self.d_verbose = bool(app.get("rebuild_verbose")) and self.more_open
        self.config_dir = (app.get("nixos_config_dir") or "").strip()

    def _fetch_hint(self) -> None:
        h = self.client.request("GET", "/api/rebuild/safe-suggest")
        if isinstance(h.get("jobs"), int) and isinstance(h.get("cores"), int):
            self.safe_hint = h
        self.safe_hint["fetched"] = True
        # rebuild.js: no release to read this machine - fallback and a button.
        self.safe_hint["read_off"] = h.get("error") == "ERR_HOST_READ_OFF"

    def _hint_text(self) -> str:
        h = self.safe_hint
        if h.get("measured"):
            return tr("rebuild.safeHint", h["jobs"], h["cores"], round(h.get("available", 0) / 1024 ** 3))
        return tr("rebuild.safeHintOff" if h.get("read_off") else "rebuild.safeHintFallback",
                  h["jobs"], h["cores"])

    def _apply_hint(self) -> None:
        self._fetch_hint()
        self.query_one("#rbo-jobs", Input).placeholder = str(self.safe_hint["jobs"])
        self.query_one("#rbo-cores", Input).placeholder = str(self.safe_hint["cores"])
        self.query_one("#rbo-safe-hint", Static).update(self._hint_text())
        self.query_one("#rbo-measure", Button).display = bool(self.safe_hint.get("read_off"))
        self._sync()

    def _age(self, name: str) -> str:
        ts = self.modified.get(name)
        if not isinstance(ts, int):
            return ""
        days = max(0, int((time.time() - ts) // 86400))
        if days == 0:
            return T["rebuild.ageToday"]
        if days == 1:
            return T["rebuild.ageDay"]
        if days < 14:
            return tr("rebuild.ageDays", days)
        if days < 60:
            return tr("rebuild.ageWeeks", days // 7)
        return tr("rebuild.ageMonths", days // 30)

    def _row(self, label: str, sid: str, value: bool, disabled: bool = False):
        row = Horizontal(Switch(value=value, id=sid, disabled=disabled),
                         Static(label, classes="rbo-label"), classes="rbo-row")
        return row

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide rbo"):
            yield Label(T["rebuild.optionsTitle"], classes="dialog-title")
            with VerticalScroll(id="rbo-body"):
                yield self._row(T["rebuild.optFlakeUpdate"], "rbo-flake", self.d_flake,
                                disabled=not self.is_flake)
                if not self.is_flake:
                    yield Static(T["rebuild.optFlakeUpdateNoFlake"], classes="hint")
                yield self._row(T["rebuild.optSafeMode"], "rbo-safe", self.d_safe)
                yield Static("", id="rbo-safe-line", classes="hint")
                with Collapsible(title=T["rebuild.moreOptions"], collapsed=not self.more_open,
                                 id="rbo-more"):
                    yield Label(T["rebuild.optMode"])
                    yield Select([(T["rebuild.modeSwitch"], "switch"),
                                  (T["rebuild.modeBoot"], "boot"),
                                  (T["rebuild.modeTest"], "test")],
                                 value=self.mode, allow_blank=False, id="rbo-mode")
                    yield Static("", id="rbo-mode-hint", classes="hint")
                    with Vertical(id="rbo-inputs", classes="rbo-sub"):
                        yield Static(T["rebuild.optInputs"])
                        for i, n in enumerate(self.inputs):
                            age = self._age(n)
                            yield self._row(n + (f" · {age}" if age else ""), f"rbo-in-{i}", True)
                        yield Static("", id="rbo-inputs-hint", classes="hint")
                    with Vertical(id="rbo-safe-opts", classes="rbo-sub"):
                        with Horizontal(classes="rbo-num"):
                            yield Static(T["rebuild.safeJobs"], classes="rbo-label")
                            yield Input(str(self.stored_jobs) if self.stored_jobs else "",
                                        placeholder=str(self.safe_hint["jobs"]), id="rbo-jobs",
                                        type="integer")
                        with Horizontal(classes="rbo-num"):
                            yield Static(T["rebuild.safeCores"], classes="rbo-label")
                            yield Input(str(self.stored_cores) if self.stored_cores else "",
                                        placeholder=str(self.safe_hint["cores"]), id="rbo-cores",
                                        type="integer")
                        yield Static(self._hint_text(), id="rbo-safe-hint", classes="hint")
                        measure = Button(T["rebuild.safeMeasure"], id="rbo-measure", classes="small")
                        measure.display = bool(self.safe_hint.get("read_off"))
                        yield measure
                    yield self._row(T["rebuild.optVerbose"], "rbo-verbose", self.d_verbose)
                    yield self._row(T["rebuild.optTerminal"], "rbo-terminal", self.d_terminal)
                    with Vertical(id="rbo-term-opts", classes="rbo-sub"):
                        yield self._row(T["rebuild.optShutdown"], "rbo-shutdown", False)
                        yield self._row(T["rebuild.optPushShutdown"], "rbo-pushshut", False)
                    yield Static(T["rebuild.cmdLabel"], classes="hint")
                    with Horizontal(classes="rbo-cmdrow"):
                        yield Static("", id="rbo-cmd")
                        yield Button("⎘", id="rbo-copy", classes="small")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["unsaved.cancel"], id="cancel")
                yield Button(T["rebuild.optStart"], id="ok", variant="primary")

    def on_resize(self) -> None:
        fit_scroll(self, "#rbo-body")

    def on_mount(self) -> None:
        self._sync()
        fit_scroll(self, "#rbo-body")

    def _val(self, sid: str) -> bool:
        return self.query_one(f"#{sid}", Switch).value

    def _safe_value(self, sid: str) -> int | None:
        raw = self.query_one(f"#{sid}", Input).value.strip()
        if not raw:
            return None
        try:
            n = round(float(raw))
        except ValueError:
            return None
        return min(max(n, 1), self.safe_hint.get("cpus", 4))

    def _picked(self) -> list[str]:
        on = [n for i, n in enumerate(self.inputs) if self._val(f"rbo-in-{i}")]
        return [] if len(on) == len(self.inputs) else on

    def _none_picked(self) -> bool:
        return self._val("rbo-flake") and bool(self.inputs) and not any(
            self._val(f"rbo-in-{i}") for i in range(len(self.inputs)))

    def _cmd(self) -> str:
        """_buildCmd: what NiCo itself runs (routes/rebuild.py)."""
        jobs = self._safe_value("rbo-jobs") or self.safe_hint["jobs"]
        cores = self._safe_value("rbo-cores") or self.safe_hint["cores"]
        safe = f" --max-jobs {jobs} --cores {cores}" if self._val("rbo-safe") else ""
        d = self.config_dir or "."
        if not self.is_flake:
            conf = f"{self.config_dir}/configuration.nix" if self.config_dir else "configuration.nix"
            return f"sudo nixos-rebuild {self.mode} -I nixos-config={conf}{safe}"
        base = f"sudo nixos-rebuild {self.mode} --flake {d}#{self.hostname or 'hostname'}{safe}"
        only = "".join(" " + n for n in self._picked())
        return f"nix flake update --flake {d}{only} && {base}" if self._val("rbo-flake") else base

    def _sync(self) -> None:
        safe = self._val("rbo-safe")
        jobs = self._safe_value("rbo-jobs") or self.safe_hint["jobs"]
        cores = self._safe_value("rbo-cores") or self.safe_hint["cores"]
        line = self.query_one("#rbo-safe-line", Static)
        line.update(tr("rebuild.safeLine", jobs, cores))
        line.display = safe
        self.query_one("#rbo-safe-opts").display = safe
        self.query_one("#rbo-mode-hint", Static).update(T[self.MODE_HINTS[self.mode]])
        self.query_one("#rbo-inputs").display = self._val("rbo-flake") and bool(self.inputs)
        none = self._none_picked()
        hint = T["rebuild.inputsNone"] if none else \
            T["rebuild.inputsSome"] if self._picked() else T["rebuild.inputsAll"]
        self.query_one("#rbo-inputs-hint", Static).update(
            f"[$error]{escape_markup(hint)}[/]" if none else escape_markup(hint))
        self.query_one("#ok", Button).disabled = none
        self.query_one("#rbo-term-opts").display = self._val("rbo-terminal")
        self.query_one("#rbo-cmd", Static).update(escape_markup(self._cmd()))

    def on_switch_changed(self, event: Switch.Changed) -> None:
        sid = event.switch.id
        if sid == "rbo-safe" and event.value and not self.safe_hint.get("fetched"):
            self._apply_hint()
        if sid == "rbo-terminal" and not event.value:
            for x in ("rbo-shutdown", "rbo-pushshut"):
                self.query_one(f"#{x}", Switch).value = False
        if sid == "rbo-shutdown" and event.value:
            self.query_one("#rbo-pushshut", Switch).value = False
        if sid == "rbo-pushshut" and event.value:
            self.query_one("#rbo-shutdown", Switch).value = False
        self._sync()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "rbo-mode":
            self.mode = event.value
            self._sync()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._sync()

    def on_collapsible_toggled(self, event) -> None:
        # Remembered at once, also when the dialog is cancelled.
        is_open = not event.collapsible.collapsed
        if is_open:
            self.more_seen = True
        try:
            self.client.save_setting("machine", "rebuild_more_open", is_open)
        except ApiError:
            pass

    on_collapsible_expanded = on_collapsible_toggled
    on_collapsible_collapsed = on_collapsible_toggled

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "rbo-copy":
            self.app.copy_to_clipboard(self._cmd())
            self.app.notify(T["rebuild.cmdCopied"])
            return
        if bid == "rbo-measure":
            ask_host_read(self.app, self.client, "read_host_hardware",
                          T["rebuild.safeAskRead"], self._apply_hint)
            return
        if bid != "ok":
            self.dismiss(None)
            return
        if self._none_picked():
            return
        flake = self._val("rbo-flake")
        body = {"rebuild_safe": self._val("rbo-safe"),
                "rebuild_safe_jobs": self._safe_value("rbo-jobs"),
                "rebuild_safe_cores": self._safe_value("rbo-cores")}
        if self.more_seen:
            body["rebuild_verbose"] = self._val("rbo-verbose")
        self.client.request("PATCH", "/api/app/settings", body)
        self.dismiss({
            "mode": self.mode, "updateFlake": flake,
            "updateInputs": self._picked() if flake else [],
            "safeMode": self._val("rbo-safe"),
            "safeJobs": self._safe_value("rbo-jobs") or self.safe_hint["jobs"],
            "safeCores": self._safe_value("rbo-cores") or self.safe_hint["cores"],
            "verbose": self._val("rbo-verbose"), "useTerminal": self._val("rbo-terminal"),
            "shutdownAfter": self._val("rbo-shutdown"),
            "pushShutdownAfter": self._val("rbo-pushshut")})

    def action_cancel(self) -> None:
        self.dismiss(None)


class PrecheckWait(ModalScreen[None]):
    """rebuild.js _rebuildPrecheck, the waiting part: seconds and Skip."""
    SELF_CLOSING = True     # closes when the forecast is there (Codex 2026-12-27)

    def __init__(self, on_skip) -> None:
        super().__init__()
        self.on_skip, self.started = on_skip, time.monotonic()

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("", id="pc-status")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["rebuild.precheck.skip"], id="skip")

    def on_mount(self) -> None:
        self._tick()
        self.set_interval(1, self._tick)

    def _tick(self) -> None:
        self.query_one("#pc-status", Static).update(
            tr("rebuild.precheck.running", round(time.monotonic() - self.started)))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.button.disabled = True
        self.on_skip()


class HeavyPackages(ModalScreen[str | None]):
    """rebuild.js _rebuildPrecheck, the question: 'safe', 'go' or None."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, heavy: list[dict], opts: dict) -> None:
        super().__init__()
        self.heavy, self.opts = heavy, opts

    def compose(self) -> ComposeResult:
        safe = self.opts.get("safeMode")
        with Vertical(classes="dialog wide"):
            yield Label(T["rebuild.precheck.heavyTitle"], classes="dialog-title")
            yield Static(T["rebuild.precheck.heavyBody"], classes="dialog-body")
            with VerticalScroll(id="hv-list"):
                yield Static("\n".join(f"• {h.get('name', '')} {h.get('version') or ''}"
                                       for h in self.heavy))
            yield Static(tr("rebuild.precheck.heavySafeOn", self.opts.get("safeJobs", "?"),
                            self.opts.get("safeCores", "?")) if safe
                         else T["rebuild.precheck.heavyHint"], classes="hint")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["unsaved.cancel"], id="cancel")
                yield Button(T["rebuild.precheck.btnContinue" if safe
                                else "rebuild.precheck.btnAnyway"], id="go",
                             variant="primary" if safe else "default")
                if not safe:
                    yield Button(T["rebuild.precheck.btnSafe"], id="safe", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None if event.button.id == "cancel" else event.button.id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SudoPrompt(ModalScreen[str | None]):
    """sudo-overlay: the password, Enter = OK, Esc = cancel."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(T["sudo.title"], classes="dialog-title")
            yield Static(T["sudo.hint"], classes="dialog-body")
            yield Input(password=True, id="sudo-pw")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["sudo.cancel"], id="cancel")
                yield Button(T["sudo.ok"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#sudo-pw", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.query_one("#sudo-pw", Input).value if event.button.id == "ok"
                     else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


def ask_host_read(app, client, kind: str, text: str, then) -> None:
    """core.js askHostRead from a window: Cancel / Allow once / Always allow.
    Calls `then()` once NiCo may read."""
    def answer(v) -> None:
        if v == "once":
            client.read_once.add(kind)
        elif v == "always":
            if client.request("PATCH", "/api/app/settings", {kind: True}).get("error"):
                app.notify(T["toast.error"], severity="error")
                return
        else:
            return
        then()
    app.push_screen(Choice(T["hostRead.askTitle"], escape_markup(text),
                           [("cancel", T["dialog.cancel"]), ("once", T["hostRead.once"]),
                            ("always", T["hostRead.release"])]), answer)


LOAD_KINDS = ("cpu", "ram", "swap")
PW_PENDING = "nico-password-pending"     # as in preview.js


def load_level(kind: str, v) -> str:
    """rebuild.js _rebuildLoad: only memory turns yellow/red - a CPU at
    100 % is normal while building."""
    if kind == "cpu" or not isinstance(v, int):
        return ""
    return "$error" if v >= 95 else "$warning" if v >= 80 else ""


def load_bar(v, width: int = 4) -> str:
    """A small bar of block characters for a value 0..100."""
    filled = round((v or 0) / 100 * width)
    return "▇" * filled + "░" * (width - filled)


def load_line(vals: dict | None, peaks: dict, zram: bool, done: bool = False) -> str:
    """The web's three bars as one line: value now and the highest value of
    this rebuild; at the end only the highest."""
    parts = []
    for k in LOAD_KINDS:
        label = T["rebuild.loadZram" if (k == "swap" and zram) else
                  {"cpu": "rebuild.loadCpu", "ram": "rebuild.loadRam",
                   "swap": "rebuild.loadSwap"}[k]]
        p = peaks.get(k)
        if done:
            text = tr("rebuild.loadMax", p) if p is not None else "–"
            bar = load_bar(p)
            lvl = load_level(k, p)
        else:
            v = (vals or {}).get(k)
            text = tr("rebuild.loadPct", v) if isinstance(v, int) else "–"
            if p is not None and isinstance(v, int):
                text += " (" + tr("rebuild.loadMax", p) + ")"
            bar = load_bar(v if isinstance(v, int) else 0)
            lvl = load_level(k, v)
        seg = f"{escape_markup(label)} {bar} {escape_markup(text)}"
        parts.append(f"[{lvl}]{seg}[/]" if lvl else seg)
    return "  ".join(parts)


class BuildProgress:
    """The counters of the web monitor (rebuild.js _setBuildProgress,
    _setDlProgress) as one line, like the one nix keeps at the bottom of a
    console: built, copied into the store, loaded, still to load. Totals
    never shrink."""

    def __init__(self) -> None:
        self.built = self.copied = (0, 0)
        self.loaded = self.expected = self.prefetch = 0
        self.pending = self.overall = False

    def feed(self, ev: dict) -> bool:
        """Take in one event; False when it carries no counters."""
        kind = ev.get("type")
        n = lambda k: ev.get(k) or 0
        if kind == "prefetch_pending":
            self.pending = True
        elif kind == "prefetch_total":
            self.pending, self.prefetch = False, int(n("mib") * 1024 * 1024)
        elif kind == "global_progress":
            self.overall = True
            self._set(built=(n("built_done"), n("built_total")))
            self._set(copied=(n("copied_done"), n("copied_total")),
                      loaded=n("dl_done"), expected=n("dl_expected"))
        elif kind == "progress":
            if not self.overall:
                self._set(built=(n("done"), n("total")))
        elif kind == "dl_progress":
            if not self.overall:
                self._set(copied=(n("copied_done"), n("copied_total")),
                          loaded=n("done"), expected=n("expected"))
        else:
            return False
        return True

    def _set(self, built=None, copied=None, loaded=None, expected=None) -> None:
        if built:
            self.built = (built[0], max(built[1], self.built[1]))
        if copied:
            self.copied = (copied[0], max(copied[1], self.copied[1]))
        if loaded is not None:
            self.loaded = loaded
        self.expected = max(self.expected, expected or 0)

    def line(self) -> str:
        parts = []
        if self.built[1]:
            parts.append(tr("rebuild.progBuilt", *self.built))
        if self.copied[1]:
            parts.append(tr("rebuild.progCopied", *self.copied))
        total = max(self.expected, self.prefetch)
        if total:
            parts.append(tr("rebuild.progLoaded", fmt_bytes(self.loaded)))
            parts.append(tr("rebuild.progRemain", fmt_bytes(max(0, total - self.loaded))))
        elif self.pending:
            parts.append(T["rebuild.dlSizePending"])
        return " · ".join(parts)


class RebuildRunning(ModalScreen[dict]):
    """The build in the terminal (decision Martin 2026-12-26, a deliberate
    difference to the web monitor): everything locked, at the bottom a
    separator "Ausgabe NixOS-Rebuild" with the time and the monitor's
    switches, the load, the counters (BuildProgress) and the line nix is
    printing right now. Ends with the
    'done' event (or a stand-in for error/eof), which the result window
    shows."""
    SELF_CLOSING = True     # closes itself when the build ends (T-Busy)
    SPIN = ["|", "/", "-", "\\"]
    BINDINGS = [Binding("m", "verbose", show=False), Binding("z", "summary", show=False),
                Binding("h", "poweroff", show=False), Binding("l", "load", show=False)]

    def __init__(self, client, from_index: int = 0) -> None:
        super().__init__()
        self.client, self.from_index = client, from_index
        self.start = time.time()
        self.frame = 0
        self.verbose = self.summary = self.poweroff = False
        self.can_poweroff = False
        self.result: dict = {}
        self.first_error = ""
        self.extra: list[dict] = []          # poweroff notes before 'done'
        # Load of this machine (rebuild.js _rebuildLoad): None = not asked
        # yet, False = no release (key L asks), True = shown.
        self.load_on: bool | None = None
        self.load_vals: dict = {}
        self.peaks: dict = {}
        self.zram = False
        self.no_load = False
        self.progress = BuildProgress()

    def compose(self) -> ComposeResult:
        with Vertical(id="rr-box"):
            yield Static("", id="rr-sep")
            yield Static("", id="rr-keys")
            yield Static("", id="rr-load")
            yield Static("", id="rr-progress")
            yield Static("", id="rr-line")

    def on_mount(self) -> None:
        try:
            a = self.client.settings("machine")
            self.verbose = bool(a.get("rebuild_verbose"))
            self.summary = a.get("rebuild_summary") is not False
        except ApiError:
            pass
        st = self.client.request("GET", "/api/rebuild/status").get("job") or {}
        if st.get("running") and st.get("started"):
            self.start = st["started"]
        self.can_poweroff = bool(st.get("running") and st.get("can_poweroff"))
        self.poweroff = bool(st.get("poweroff_after"))
        self._draw()
        self.set_interval(0.12, self._spin)
        self.run_worker(self._follow, thread=True)
        # Not for the NiCo update (web: the whole phase area is hidden there).
        self.no_load = st.get("mode") == "selfupdate"
        self._load_poll()
        self.set_timer(0.6, self._load_poll)     # the CPU share needs two readings
        self.set_interval(2, self._load_poll)

    def _load_poll(self) -> None:
        if self.load_on is not False and not self.no_load:
            self.run_worker(self._load_tick, thread=True, group="load", exclusive=True)

    def _load_tick(self) -> None:
        d = self.client.request("GET", "/api/rebuild/load")
        if d.get("error") == "ERR_HOST_READ_OFF":
            self.load_on = False
        elif not d.get("error"):
            self.load_on = True
            self.load_vals, self.zram = d, bool(d.get("zram"))
            for k in LOAD_KINDS:
                if isinstance(d.get(k), int):
                    self.peaks[k] = max(self.peaks.get(k, 0), d[k])
        self.app.call_from_thread(self._draw_load)

    def _draw_load(self) -> None:
        if not self.is_attached:                # the build ended meanwhile
            return
        el = self.query_one("#rr-load", Static)
        if self.load_on is False:
            el.update(f"[$text-muted][b]L[/b] {escape_markup(T['rebuild.loadShow'])}[/]")
        elif self.load_on:
            el.update(load_line(self.load_vals, self.peaks, self.zram))

    def action_load(self) -> None:
        if self.load_on is False and not self.no_load:
            def then() -> None:
                self.load_on = None
                self._load_poll()
            ask_host_read(self.app, self.client, "read_host_hardware",
                          T["rebuild.loadAskRead"], then)

    def _spin(self) -> None:
        self.frame += 1
        self._draw_sep()

    def _draw_sep(self) -> None:
        w = max(20, self.size.width)
        head = f" {T['term.rebuildLog']} · {self.SPIN[self.frame % 4]} {fmt_elapsed(time.time() - self.start)} "
        self.query_one("#rr-sep", Static).update("──" + head + "─" * max(0, w - len(head) - 2))

    def _draw(self) -> None:
        self._draw_sep()
        on, off = T["term.on"], T["term.off"]
        keys = (f"[b]M[/b] {escape_markup(T['rebuild.optVerbose'])}: {on if self.verbose else off}"
                f"  ·  [b]Z[/b] {escape_markup(T['rebuild.optSummary'])}: "
                f"{on if self.summary else off}")
        if self.can_poweroff:
            keys += (f"  ·  [b]H[/b] {escape_markup(T['poweroff.after'])}: "
                     f"{on if self.poweroff else off}")
        self.query_one("#rr-keys", Static).update(f"[$text-muted]{keys}[/]")

    def _line(self, line: str) -> None:
        plain = ANSI_RE.sub("", line).rstrip()
        cls = log_line_class(line)
        if cls == "error" and not self.first_error:
            self.first_error = plain.strip()
        color = {"error": "$error", "warning": "$warning"}.get(cls)
        text = escape_markup(plain[: max(10, self.size.width - 1)])
        self.query_one("#rr-line", Static).update(f"[{color}]{text}[/]" if color else text)

    def _draw_progress(self) -> None:
        if not self.is_attached:
            return
        self.query_one("#rr-progress", Static).update(
            f"[b]{escape_markup(self.progress.line())}[/b]")

    def _follow(self) -> None:
        for ev in self.client.events(self.from_index):
            kind = ev.get("type")
            if kind == "output":
                self.app.call_from_thread(self._line, ev.get("line", ""))
            elif self.progress.feed(ev):
                self.app.call_from_thread(self._draw_progress)
            elif kind == "poweroff":
                self.extra.append(ev)
            elif kind == "done":
                ev["first_error"] = self.first_error
                ev["extra"] = self.extra
                self.result = ev
            elif kind == "error":
                self.result = {"type": "error", "message": ev.get("message"),
                               "extra": self.extra}
                break
            elif kind == "eof":
                break
        if not self.result:
            self.result = {"type": "eof", "extra": self.extra}
        # The highest values stay for the result window (web: the peak lines).
        if self.load_on:
            self.result["load"] = {"peaks": dict(self.peaks), "zram": self.zram}
        self.app.call_from_thread(self.dismiss, self.result)

    def _toggle(self, path: str, body: dict, attr: str) -> None:
        on = not getattr(self, attr)
        d = self.client.request("POST" if path.startswith("/api/rebuild") else "PATCH", path,
                                {k: on for k in body})
        if d.get("error"):
            self.app.notify(T["toast.error"], severity="error")
            return
        setattr(self, attr, on)
        self._draw()

    def action_verbose(self) -> None:
        self._toggle("/api/rebuild/verbose", {"on": 1}, "verbose")

    def action_summary(self) -> None:
        self._toggle("/api/app/settings", {"rebuild_summary": 1}, "summary")

    def action_poweroff(self) -> None:
        if self.can_poweroff:
            self._toggle("/api/rebuild/poweroff-after", {"on": 1}, "poweroff")


PUSH_ERR_MSGS = {                                # ui.js _PUSH_ERR_MSGS
    c: f"git.pushErr.{c}" for c in ("NO_KEY", "NO_WRITE", "NOT_FOUND", "BAD_REPO_NAME",
                                     "NO_NETWORK", "NOT_FAST_FORWARD", "REMOTE_CHANGED",
                                     "AUTH_FAILED", "FILE_TOO_LARGE", "TIMEOUT", "UNKNOWN")}
PUSH_ERR_MSGS.update({c: f"errors.{c}" for c in ("ERR_NO_GIT_REPO", "ERR_NO_REMOTE",
                                                  "ERR_GIT_NOT_FOUND")})


class TransferInfo(ModalScreen[None]):
    """ui.js _showTransferModal: what an upload or a fetch moved."""
    BINDINGS = [Binding("escape", "close", T["dialog.ok"])]

    def __init__(self, kind: str, info: dict) -> None:
        super().__init__()
        self.kind, self.info = kind, info

    def compose(self) -> ComposeResult:
        info, push = self.info, self.kind == "push"
        commits = info.get("commits") or []
        rows = "\n".join(f"[b]{escape_markup(c.get('hash', ''))}[/b] {escape_markup(c.get('message', ''))}\n"
                         f"  [$text-muted]{escape_markup(c.get('date', ''))} · {escape_markup(c.get('author', ''))}[/]"
                         for c in commits)
        with Vertical(classes="dialog wide"):
            yield Label(T["git.transfer.pushTitle" if push else "git.transfer.pullTitle"],
                        classes="dialog-title")
            yield Static(tr("git.transfer.pushBody" if push else "git.transfer.pullBody",
                            len(commits), info.get("remote") or "?"), classes="dialog-body")
            if info.get("url"):
                yield Static(f"[$text-muted]{escape_markup(info['url'])}[/]")
            with VerticalScroll(id="tr-body"):
                yield Static(rows)
                if info.get("files"):
                    yield Static(tr("git.transfer.files", len(info["files"])) + "\n"
                                 + escape_markup("\n".join(info["files"])), classes="hint")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.ok"], id="ok", variant="success")

    def on_mount(self) -> None:
        fit_scroll(self, "#tr-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#tr-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class PushError(ModalScreen[str | None]):
    """ui.js _showGitPushErrorModal: the readable reason, git's output
    folded, and for a rejected upload "Zusammenführen und hochladen".
    Returns 'merged' with .info set after a successful merge-upload."""
    BINDINGS = [Binding("escape", "close", T["dialog.ok"])]

    def __init__(self, client, msg: str, code: str | None = None) -> None:
        super().__init__()
        self.client, self.msg, self.code = client, msg, code or ""
        self.info: dict = {}

    def compose(self) -> ComposeResult:
        friendly = T.get(PUSH_ERR_MSGS.get(self.code, ""), "")
        with Vertical(classes="dialog wide"):
            yield Label(T["git.pushFailedTitle"], classes="dialog-title")
            if friendly:
                yield Static(friendly, classes="dialog-body")
            with Collapsible(title=T["git.pushErrDetail"], collapsed=True):
                yield Static(f"[$error]{escape_markup(t_err(self.msg) if self.msg else '')}[/]")
            with Horizontal(classes="dialog-buttons"):
                if self.code == "NOT_FAST_FORWARD":
                    yield Button(T["git.pushMergeBtn"], id="merge", variant="success")
                yield Button(T["dialog.ok"], id="ok", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "merge":
            self.dismiss(None)
            return
        event.button.disabled = True
        event.button.label = "…"
        d = self.client.request("POST", "/api/git/merge-remote", {"push": True}, timeout=300)
        if not d.get("success"):
            self.dismiss(None)
            self.app.push_screen(PushError(self.client, d.get("message") or T["toast.error"],
                                           d.get("error_code")))
            return
        self.info = d.get("info") or {}
        self.dismiss("merged")

    def action_close(self) -> None:
        self.dismiss(None)


def explain_widgets(findings):
    """rebuild.js nixExplainBox: plain words for nix's message; a file
    button per finding with id open-<index>."""
    if not isinstance(findings, list) or not findings:
        return
    # Built as one widget, not with a compose context: the dry-run window
    # mounts it after the result came.
    kids = []
    kids.append(Static(f"[$error][b]{escape_markup(T['nixerr.title'])}[/b][/]"))
    for i, f in enumerate(findings):
        code = f.get("code") if f.get("code") in NIXERR_ARGS else "unknown"
        d = f.get("data") or {}
        parts = [f"[b]{escape_markup(tr('nixerr.' + code, *[d.get(k) or '?' for k in NIXERR_ARGS[code]]))}[/b]"]
        kids.append(Static("\n".join(parts)))
        if f.get("file"):
            label = tr("nixerr.location", f["file"], f["line"]) if f.get("line") \
                else tr("nixerr.locationFile", f["file"])
            kids.append(Button(label, id=f"open-{i}", classes="small link"))
        more = [f"[$text-muted]{escape_markup(T.get('nixerr.' + code + '.hint', ''))}[/]"]
        if code == "attr_missing" and d.get("suggest"):
            more.append(escape_markup(tr("nixerr.didYouMean", d["suggest"])))
        if code == "hash_mismatch" and d.get("got"):
            more.append(escape_markup(tr("nixerr.hashGot", d["got"])))
        if f.get("msg"):
            more.append(f"[$text-muted]{escape_markup(T['nixerr.nixSays'])}[/]\n"
                        f"{escape_markup(f['msg'])}")
        if f.get("tail"):
            more.append(f"[$text-muted]{escape_markup(T['nixerr.buildTail'])}[/]\n"
                        f"{escape_markup(chr(10).join(f['tail']))}")
        kids.append(Static("\n".join(more)))
    yield Vertical(*kids, classes="rs-box")


class RebuildResult(ModalScreen[str | None]):
    """The lower part of the web monitor after 'done' (attachRebuildMonitor):
    result line, the boxes in the web's order, Log öffnen, the checkpoint
    button. Returns 'validate' or ('open', file, line) wishes via .wish."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, app_, msg: dict) -> None:
        super().__init__()
        self.a, self.msg, self.wish = app_, msg, None
        self.git = None

    def compose(self) -> ComposeResult:
        m = self.msg
        kind = m.get("type")
        with Vertical(classes="dialog wide rr-result"):
            yield Label(T["rebuild.title"], classes="dialog-title")
            with VerticalScroll(id="rs-body"):
                if kind == "error":
                    text = t_err(m.get("message")) if m.get("message") else T["rebuild.error"]
                    yield Static(f"[$error]✖ {escape_markup(text)}[/]", id="rs-line")
                elif kind == "eof":
                    yield Static(f"[$error]{escape_markup(T['rebuild.connectionError'])}[/]",
                                 id="rs-line")
                else:
                    yield from self._done_parts()
                if isinstance(m.get("load"), dict) and m["load"].get("peaks"):
                    yield Static(load_line(None, m["load"]["peaks"], bool(m["load"].get("zram")),
                                           done=True), id="rs-load")
                for ev in m.get("extra") or []:
                    color = "$success" if ev.get("ok") else "$warning"
                    yield Static(f"[{color}]{escape_markup(tr(ev.get('message_key', ''), *(ev.get('params') or [])))}[/]",
                                 classes="rs-box")
                if self._failed():
                    with Horizontal(classes="rs-actions"):
                        yield Static(T["rebuild.validateHint"], classes="hint")
                        yield Button(T["rebuild.validateBtn"], id="validate", classes="small")
                yield Static("", id="rs-push-info", classes="hint")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["rebuild.openLog"], id="log")
                yield Button(T["rebuild.commitPush"], id="push")
                # Updated NiCo: the restart right here (Martin, 2026-11-25).
                if self._restart_offer():
                    yield Button(T["restart.button"], id="restart", variant="success")
                    yield Button(T["rebuild.later"], id="close")
                else:
                    yield Button(T["rebuild.close"], id="close", variant="success")

    def _restart_offer(self) -> bool:
        m = self.msg
        return m.get("type") == "done" and bool(m.get("success")) \
            and m.get("kind") == "selfupdate" and m.get("same") is not True

    def _failed(self) -> bool:
        m = self.msg
        return m.get("type") != "done" or (not m.get("success")
                                            and not m.get("activated_with_warnings"))

    def _done_parts(self):
        m = self.msg
        warn = not m.get("success") and bool(m.get("activated_with_warnings"))
        if m.get("success") and m.get("kind") == "selfupdate":
            if m.get("same") is True:
                text = tr("selfupdate.upToDate", m.get("new_version") or "")
            else:
                text = T["selfupdate.done"]
                if m.get("old_version") and m.get("new_version"):
                    text += "\n" + tr("selfupdate.versions", m["old_version"], m["new_version"])
            yield Static(f"[$success]✔ {escape_markup(text)}[/]", id="rs-line")
        elif m.get("success"):
            yield Static(f"[$success]✔ {escape_markup(T['rebuild.success'])}[/]", id="rs-line")
        elif warn:
            yield Static(f"[$warning]⚠ {escape_markup(T['rebuild.activatedWarn'])}[/]",
                         id="rs-line")
        else:
            first = m.get("first_error") or ""
            yield Static(f"[$error]✖ {escape_markup(T['rebuild.failed'])}"
                         + (f": {escape_markup(first[:80])}" if first else "") + "[/]",
                         id="rs-line")
        yield Static(T["rebuild.restartHint"], classes="hint")
        # The web inserts every box right after the result line, the later
        # on top; here in that resulting order, top to bottom.
        if m.get("changed_during"):
            yield Static(T["rebuild.changedDuring"], id="rs-changed", classes="rs-box")
        if warn:
            units = m.get("unrestarted_units") or []
            rows = "\n".join(f"[b]{escape_markup(u)}[/b]" for u in units) or \
                escape_markup(T["rebuild.unrestartedNone"])
            yield Static(f"[$warning]{escape_markup(tr('rebuild.unrestartedUnits', len(units)))}[/]\n"
                         f"{rows}\n[$text-muted]{escape_markup(T['rebuild.unrestartedHint'])}[/]",
                         classes="rs-box")
        units_named = warn and bool(m.get("unrestarted_units"))
        if not m.get("success") and not units_named:
            yield from self._explain(m.get("explain"))
        lines = m.get("error_lines") or []
        if lines and not (m.get("success") or units_named):
            more = (f"\n[$text-muted]{escape_markup(tr('rebuild.errorLinesDropped', m['error_lines_dropped']))}[/]"
                    if m.get("error_lines_dropped") else "")
            yield Static(f"[$error]{escape_markup(tr('rebuild.errorLines', len(lines)))}[/]\n"
                         f"{escape_markup(chr(10).join(lines))}{more}\n"
                         f"[$text-muted]{escape_markup(T['rebuild.errorLinesHint'])}[/]",
                         classes="rs-box")
        fu = m.get("failed_units") or []
        if fu:
            rows = []
            for u in fu:
                desc = f" – {escape_markup(u['description'])}" if u.get("description") else ""
                rows.append(f"[b]{escape_markup(u.get('unit', ''))}[/b]{desc}"
                            + (f"\n  {escape_markup(u['journal'].strip())}" if (u.get("journal") or "").strip() else ""))
            yield Static(f"[$error]{escape_markup(tr('rebuild.failedUnits', len(fu)))}[/]\n"
                         + "\n".join(rows)
                         + f"\n[$text-muted]{escape_markup(T['rebuild.failedUnitsHint'])}[/]",
                         classes="rs-box")
        if m.get("lock_restorable") and m.get("kind") not in ("generation", "selfupdate"):
            with Vertical(id="rs-lock", classes="rs-box"):
                yield Static(f"[$warning]{escape_markup(T['rebuild.lockRestore.text'])}[/]")
                with Horizontal(classes="rs-actions"):
                    yield Button(T["rebuild.lockRestore.keep"], id="lock-keep", classes="small")
                    yield Button(T["rebuild.lockRestore.restore"], id="lock-restore",
                                 classes="small", variant="warning")

    def _explain(self, findings):
        yield from explain_widgets(findings)

    def on_resize(self) -> None:
        fit_scroll(self, "#rs-body")

    def on_mount(self) -> None:
        m = self.msg
        self.query_one("#log").display = bool(m.get("log_written"))
        self.query_one("#push").display = False
        self.query_one("#rs-push-info").display = False
        fit_scroll(self, "#rs-body")
        self.query_one("#restart" if self._restart_offer() else "#close", Button).focus()
        ok = m.get("type") == "done" and (m.get("success") or m.get("activated_with_warnings")) \
            and m.get("kind") not in ("generation", "selfupdate")
        if ok:
            self._checkpoint_offer()

    def _info(self, text: str) -> None:
        w = self.query_one("#rs-push-info", Static)
        w.update(text)
        w.display = True

    def _checkpoint_offer(self) -> None:
        """The checkpoint after a good build: automatic upload or the
        button, as git can do it here (_gitCapabilities)."""
        c = self.a.client
        try:
            cfg = c.settings("config")
            appst = c.settings("machine")
        except ApiError:
            return
        rs = c.request("GET", "/api/git/remote-status")
        self.git = {"commit": bool(rs.get("has_git")),
                    "push": bool(rs.get("has_git") and rs.get("has_remote"))}
        changed = bool(self.msg.get("changed_during"))
        self.label = ("NiCo: rebuilt, with changes saved during the build" if changed
                      else "NiCo: rebuild succeeded")
        auto = appst.get("git_sync", True) is not False and cfg.get("push_after_rebuild") \
            and self.git["push"]
        if auto and changed:
            note = self.query("#rs-changed")
            if note:
                note.first().update(T["rebuild.changedDuring"] + " "
                                    + T["rebuild.changedDuringNoPush"])
        btn = self.query_one("#push", Button)
        if auto and not changed:
            d = c.request("POST", "/api/git/commit-push", {"label": self.label, "auto": True},
                          timeout=180)
            if d.get("success"):
                self._info(T["rebuild.pushDone"])
                self.a.notify(T["rebuild.pushDone"])
                self.dismiss(None)
                return
            if d.get("error_code") == "ERR_CHECKPOINT_INCOMPLETE":
                self._info(t_err(d.get("message")))
            else:
                self._push_error(d)
            btn.label = T["rebuild.commitPush"]
            btn.display = True
        elif self.git["commit"]:
            btn.label = T["rebuild.commitPush"] if self.git["push"] else T["rebuild.commitOnly"]
            btn.display = True

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        c = self.a.client
        if bid == "close":
            self.dismiss(None)
        elif bid == "restart":
            self.wish = ("restart",)
            self.dismiss(None)
        elif bid == "validate":
            self.wish = ("validate",)
            self.dismiss(None)
        elif bid.startswith("open-"):
            f = self.msg["explain"][int(bid[5:])]
            self.wish = ("open", f.get("file"), f.get("line") or 0)
            self.dismiss(None)
        elif bid == "log":
            name = self.msg.get("log_name") or ""
            code, text = c.text("/api/rebuild/log" + (f"?name={urllib.parse.quote(name)}" if name else ""))
            if code != 200:
                try:
                    err = json.loads(text).get("error")
                except ValueError:
                    err = None
                self.a.notify(t_err(err) or T["toast.error"], severity="error")
                return
            self.a.push_screen(TextViewer(T["rebuild.openLog"], text))
        elif bid == "lock-keep":
            await self.query_one("#rs-lock").remove()
        elif bid == "lock-restore":
            event.button.disabled = True
            d = c.request("POST", "/api/rebuild/restore-lock")
            if not d.get("success"):
                event.button.disabled = False
                self.a.notify(t_err(d.get("message") or d.get("error")) or T["toast.error"],
                              severity="error")
                return
            box = self.query_one("#rs-lock")
            await box.remove_children()
            await box.mount(Static(f"[$success]{escape_markup(T['rebuild.lockRestore.done'])}[/]"))
        elif bid == "push":
            btn = event.button
            orig = str(btn.label)
            btn.disabled, btn.label = True, "…"
            path = "/api/git/commit-push" if self.git["push"] else "/api/git/commit"
            d = c.request("POST", path, {"label": self.label}, timeout=180)
            btn.disabled, btn.label = False, orig
            if d.get("success"):
                btn.display = False
                self._info(T["rebuild.pushDone" if self.git["push"] else "rebuild.commitDone"])
                if self.git["push"]:
                    self.a.notify(T["rebuild.pushDone"])
                    self.dismiss(None)
            else:
                self._push_error(d)

    def _push_error(self, d: dict) -> None:
        """The push error window; after "Zusammenführen und hochladen" the
        checkpoint is up, so the monitor's work is done (_finishAfterPush)
        and what came in is shown, then the open file is read again."""
        def done(res) -> None:
            if res != "merged":
                return
            self.a.notify(T["rebuild.pushDone"])
            self.wish = ("pulled", err.info)
            self.dismiss(None)
        err = PushError(self.a.client, d.get("message") or T["toast.error"], d.get("error_code"))
        self.a.push_screen(err, done)

    def action_close(self) -> None:
        self.dismiss(None)


def html_text(raw: str) -> str:
    """A language text with <strong>/<br> as terminal markup."""
    out = re.sub(r"&lt;br\s*/?&gt;|<br\s*/?>", "\n", raw)
    out = re.sub(r"</?(strong|b)>", "\x00", out)
    out = re.sub(r"<[^>]+>", "", out)
    parts = out.split("\x00")
    return "".join(escape_markup(p) if i % 2 == 0 else f"[b]{escape_markup(p)}[/b]"
                   for i, p in enumerate(parts))


def output_markup(text: str) -> str:
    """rebuild.js _colorizedOutput: error lines red, warnings yellow."""
    lines = []
    for line in ANSI_RE.sub("", str(text)).split("\n"):
        cls = log_line_class(line)
        e = escape_markup(line)
        lines.append(f"[$error]{e}[/]" if cls == "error" else
                     f"[$warning]{e}[/]" if cls == "warning" else e)
    return "\n".join(lines)


class DryRunWindow(ModalScreen[None]):
    """rebuild.js dry-run window: the elapsed time while it runs, then
    Erfolgreich / Fehler gefunden, nix's message in plain words, the output
    and the note when the config changed meanwhile. The result is waited
    for by the app, not the window: closed early, the run goes on and its
    result stays until seen, as in the web (restoreDryRun)."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]
    SPIN = ["|", "/", "-", "\\"]

    def __init__(self, header: str = "", started: float | None = None) -> None:
        super().__init__()
        self.header, self.start = header, started or time.time()
        self.frame = 0
        self.data: dict | None = None
        self.done = False
        self.wish = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide", id="dr-dlg"):
            yield Label(T["dryrun.title"], classes="dialog-title", id="dr-title")
            yield Static("", id="dr-status")
            with VerticalScroll(id="dr-body"):
                yield Vertical(id="dr-explain")
                yield Static("", id="dr-output")
                yield Static("", id="dr-note", classes="hint")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["rebuild.validateBtn"], id="validate")
                yield Button(T["dryrun.close"], id="close", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#validate").display = False
        self.query_one("#dr-status").display = False
        self.query_one("#dr-note").display = False
        self.timer = self.set_interval(0.15, self._tick)
        self._tick()
        fit_scroll(self, "#dr-body")
        self.query_one("#close", Button).focus()

    def on_resize(self) -> None:
        fit_scroll(self, "#dr-body")

    def _tick(self) -> None:
        if self.done:
            return
        self.frame += 1
        self.query_one("#dr-output", Static).update(
            f"{self.SPIN[self.frame % 4]} {fmt_elapsed(time.time() - self.start)}")

    async def show(self, data: dict | None) -> None:
        """_showDryRunResult."""
        self.done = True
        self.timer.stop()
        self.data = data
        out = self.query_one("#dr-output", Static)
        if not data:
            out.update(escape_markup(T["dryrun.networkError"]))
            return
        out.update(output_markup(self.header + (t_err(data["output"]) if data.get("output")
                                                else "")))
        ok = bool(data.get("ok"))
        if not ok:
            box = self.query_one("#dr-explain")
            await box.mount_all(list(explain_widgets(data.get("explain"))))
        if data.get("changed_during"):
            note = self.query_one("#dr-note", Static)
            note.update(escape_markup(T["dryrun.changedDuring"]))
            note.display = True
        st = self.query_one("#dr-status", Static)
        st.update(f"[$success][b]✓ {escape_markup(T['dryrun.success'])}[/b][/]" if ok else
                  f"[$error][b]✗ {escape_markup(T['dryrun.failed'])}[/b][/]\n"
                  f"[$text-muted]{escape_markup(T['rebuild.validateHint'])}[/]")
        st.display = True
        self.query_one("#validate").display = not ok
        fit_scroll(self, "#dr-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "validate":
            self.wish = ("validate",)
        elif bid.startswith("open-") and self.data:
            f = self.data["explain"][int(bid[5:])]
            self.wish = ("open", f.get("file"), f.get("line") or 0)
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


def log_size(n: int) -> str:
    """rebuild.js _logSize."""
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{round(n / 1024)} KB"
    return f"{n / 1024 / 1024:.1f} MB"


class RebuildLogs(ModalScreen[None]):
    """rebuild.js openRebuildLogs: the kept logs as rows, each opens in the
    viewer."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, client, data: dict) -> None:
        super().__init__()
        self.client, self.logs, self.keep = client, data.get("logs") or [], data.get("keep") or 10

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["logs.title"], classes="dialog-title")
            with VerticalScroll(id="lg-body"):
                if not self.logs:
                    yield Static(escape_markup(T["logs.empty"]), classes="hint")
                else:
                    yield Static(escape_markup(tr("logs.intro", self.keep)), classes="hint")
                for i, l in enumerate(self.logs):
                    ok, legacy = l.get("result") == "ok", l.get("result") == "legacy"
                    if legacy:
                        what, mark = T["logs.legacy"], "–"
                    else:
                        mode = T["tray.jobUpgrade"] if l.get("mode") == "upgrade" else l.get("mode")
                        what = " · ".join(x for x in (mode, l.get("host")) if x) + " · " + \
                            T["logs.ok" if ok else "logs.failed"]
                        mark = "[$success]✓[/]" if ok else "[$error]✗[/]"
                    with Horizontal(classes="lg-row"):
                        yield Static(f"{mark} {escape_markup(what)}\n[$text-muted]"
                                     f"{escape_markup(str(l.get('date', '')))} · "
                                     f"{log_size(int(l.get('size') or 0))}[/]", classes="lg-what")
                        yield Button(T["logs.show"], id=f"log-{i}", classes="small")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.close"], id="close", variant="primary")

    def on_mount(self) -> None:
        fit_scroll(self, "#lg-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#lg-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if not bid.startswith("log-"):
            self.dismiss(None)
            return
        l = self.logs[int(bid[4:])]
        code, text = self.client.text("/api/rebuild/log?name=" + urllib.parse.quote(l["name"]))
        if code != 200:
            try:
                err = json.loads(text).get("error")
            except ValueError:
                err = None
            self.app.notify(t_err(err) or T["toast.error"], severity="error")
            return
        self.app.push_screen(TextViewer(f"{T['logs.title']} – {l.get('date', '')}", text))

    def action_close(self) -> None:
        self.dismiss(None)


class MarkupViewer(ModalScreen[None]):
    """openViewer with coloured content (the diff)."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, title: str, markup: str) -> None:
        super().__init__()
        self.t, self.markup = title, markup

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(self.t, classes="dialog-title")
            with VerticalScroll(id="mv-body"):
                yield Static(self.markup)
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.close"], id="close", variant="primary")

    def on_mount(self) -> None:
        fit_scroll(self, "#mv-body")
        self.query_one("#mv-body").focus()

    def on_resize(self) -> None:
        fit_scroll(self, "#mv-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class WriteConfirm(ModalScreen[None]):
    """save.js openWriteConfirm: label, "Vorher Dry-Run ausführen", and with
    a remote, the remote switch on and no automatic upload also
    "Sicherungspunkt anlegen & hochladen". The app runs the steps
    (_write_run); a failed dry run shows here and the window stays."""
    BINDINGS = [Binding("escape", "close", T["dialog.cancel"])]
    SPIN = ["|", "/", "-", "\\"]

    def __init__(self, can_push: bool) -> None:
        super().__init__()
        self.can_push = can_push
        self.running = False
        self.start = 0.0
        self.frame = 0
        self.timer = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["write.title"], classes="dialog-title")
            with VerticalScroll(id="wc-body"):
                yield Static(html_text(T["write.info"]), classes="dialog-body")
                yield Static(html_text(T["write.regenNote"]), classes="dialog-body")
            # Below the text, never scrolled away: in a small window only
            # the explanation scrolls.
            yield Static(f"{escape_markup(T['write.labelLabel'])} "
                         f"[$text-muted]{escape_markup(T['write.labelHint'])}[/]")
            yield Input(placeholder=T["write.labelPlaceholder"], max_length=80, id="wc-label")
            with Horizontal(classes="rbo-row"):
                yield Switch(value=True, id="wc-dry")
                yield Static(escape_markup(T["write.dryrunLabel"]), classes="rbo-label")
            yield Static("", id="wc-result")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["write.cancel"], id="cancel")
                if self.can_push:
                    yield Button(T["rebuild.commitPush"], id="push", variant="warning")
                yield Button(T["write.btn"], id="ok", variant="error")

    def on_mount(self) -> None:
        self.query_one("#wc-result").display = False
        fit_scroll(self, "#wc-body", 1)
        self.query_one("#wc-label", Input).focus()

    def on_resize(self) -> None:
        fit_scroll(self, "#wc-body", 1)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._go(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.action_close()
        else:
            self._go(event.button.id == "push")

    def _go(self, push: bool) -> None:
        # While it runs, buttons and Enter do nothing (_writeRunning).
        if self.running:
            return
        self.running = True
        for b in self.query(Button):
            b.disabled = True
        self.app.run_worker(self.app._write_run(self, push))

    def ready(self) -> None:
        self.running = False
        for b in self.query(Button):
            b.disabled = False

    def dry_running(self) -> None:
        res = self.query_one("#wc-result", Static)
        res.display = True
        fit_scroll(self, "#wc-body", 1)
        self.start = time.time()
        self.timer = self.set_interval(0.15, self._tick)
        self._tick()

    def _tick(self) -> None:
        self.frame += 1
        self.query_one("#wc-result", Static).update(
            f"{self.SPIN[self.frame % 4]} {fmt_elapsed(time.time() - self.start)}")

    def dry_result(self, text: str, ok: bool) -> None:
        if self.timer is not None:
            self.timer.stop()
            self.timer = None
        self.query_one("#wc-result", Static).update(
            f"[{'$success' if ok else '$error'}]{escape_markup(text)}[/]")
        fit_scroll(self, "#wc-body", 1)

    def action_close(self) -> None:
        if not self.running:
            self.dismiss(None)


def gsi_commit(c: dict) -> str:
    """git.js _gsiCommitRow."""
    return (f"[b]{escape_markup(c.get('hash') or '')}[/b] [$text-muted]"
            f"{escape_markup(c.get('date') or '')} · {escape_markup(c.get('author') or '')}[/] "
            f"{escape_markup(c.get('message') or '')}")


class GitStartGuard(ModalScreen[str]):
    """git.js showGitStartGuard: the state of both sides, then the cards.
    Answers 'reload' (a card changed the repository: the web reloads),
    'retry' (look again), 'open' (open as it is) or 'aborted'."""

    def __init__(self, client, check: dict, config_dir: str) -> None:
        super().__init__()
        self.client, self.check, self.dir = client, check, config_dir

    def _message(self) -> tuple[str, str, str]:
        """_gitGuardMessage."""
        c = self.check
        st = c.get("state")
        if st == "behind":
            return (T["git.startGuardBehindTitle"], tr("git.startGuardBehindBody", c.get("behind")),
                    T["git.startGuardSyncRecommendation"])
        if st == "diverged":
            return (T["git.startGuardDivergedTitle"],
                    tr("git.startGuardDivergedBody", c.get("ahead"), c.get("behind")),
                    T["git.startGuardDivergedRecommendation"])
        if st == "dirty":
            return (T["git.startGuardDirtyTitle"], T["git.startGuardDirtyBody"],
                    T["git.startGuardDirtyRecommendation"])
        if st == "remote_no_upstream":
            return (T["git.startGuardNoUpstreamTitle"],
                    tr("git.startGuardNoUpstreamBody", c.get("local_branch") or "?"), "")
        return (T["git.startGuardErrorTitle"],
                tr("git.startGuardErrorBody", t_err(c["detail"]) if c.get("detail") else "git fetch"),
                T["git.startGuardErrorRecommendation"])

    def _cards(self) -> list[tuple[str, str, str, str, bool]]:
        """(id, title, description, button, warn); id '' = a card without button."""
        c = self.check
        st = c.get("state")
        if st in ("behind", "dirty", "diverged"):
            ahead = (c.get("ahead") or 0) > 0
            out = []
            if st == "diverged":
                if c.get("can_merge"):
                    out.append(("merge", T["git.guard.s2.mergeTitle"], T["git.guard.s2.mergeDesc"],
                                T["git.guard.s2.mergeBtn"], False))
                else:
                    out.append(("", T["git.guard.s2.mergeTitle"],
                                tr("git.guard.s2.mergeBlocked", ", ".join(c.get("merge_overlap") or [])),
                                "", True))
            if st == "dirty":
                if c.get("dirty_tracked") is not False:
                    out.append(("discard", T["git.guard.s2.discardTitle"],
                                T["git.guard.s2.discardDesc"], T["git.guard.s2.discardBtn"], False))
                out.append(("commit", T["git.guard.s2.commitTitle"], T["git.guard.s2.commitDesc"],
                            T["git.guard.s2.commitBtn"], False))
            else:
                desc = T["git.guard.s2.fetchDesc"] + (
                    " " + tr("git.guard.s2.fetchWarnAhead", c.get("ahead")) if ahead else "")
                out.append(("fetch", T["git.guard.s2.fetchTitle"], desc,
                            T["git.guard.s2.fetchBtn"], ahead))
            out.append(("send", T["git.guard.s2.sendTitle"], T["git.guard.s2.sendDesc"],
                        T["git.guard.s2.sendBtn"], True))
            return out
        if st == "remote_no_upstream":
            return [("fetch-connect", T["git.guard.noUpstream.fetchTitle"],
                     T["git.guard.noUpstream.fetchDesc"], T["git.guard.noUpstream.fetchBtn"], False)]
        return []

    def _status(self) -> list[str]:
        c = self.check
        parts = []
        ll, lr = c.get("last_local"), c.get("last_remote")
        if ll or lr:
            def last(label, branch, info):
                body = gsi_commit(info) if info and info.get("hash") else \
                    f"[$text-muted]{escape_markup(T['git.guard.status.noCommit'])}[/]"
                return f"{escape_markup(label)} [$accent]{escape_markup(branch)}[/] {body}"
            if ll and lr and ll.get("hash") == lr.get("hash"):
                parts.append(last(T["git.guard.status.bothSame"], c.get("local_branch") or "?", ll))
            else:
                parts.append(last(T["git.guard.status.remote"], c.get("remote_branch") or "?", lr) + "\n"
                             + last(T["git.guard.status.local"], c.get("local_branch") or "?", ll))
        if c.get("behind_commits"):
            parts.append(f"[$warning][b]{escape_markup(tr('git.guard.status.remoteNew', c.get('behind')))}[/b][/]\n"
                         + "\n".join(gsi_commit(x) for x in c["behind_commits"]))
        if c.get("ahead_commits"):
            parts.append(f"[b]{escape_markup(tr('git.guard.status.localNew', c.get('ahead')))}[/b]\n"
                         + "\n".join(gsi_commit(x) for x in c["ahead_commits"]))
        if c.get("dirty_files"):
            def label(st):
                if st == "D":
                    return "$error", T["git.guard.file.deleted"]
                if st in ("A", "??"):
                    return "$success", T["git.guard.file.new"]
                if st.startswith("R"):
                    return "$accent", T["git.guard.file.renamed"]
                return "$warning", T["git.guard.file.modified"]
            rows = []
            for f in c["dirty_files"]:
                col, lab = label(f.get("status") or "")
                rows.append(f"[{col}]{escape_markup(lab)}[/] {escape_markup(f.get('path') or '')}")
            parts.append(f"[b]{escape_markup(T['git.guard.status.uncommitted'])}[/b]\n" + "\n".join(rows))
        return parts

    def compose(self) -> ComposeResult:
        title, body, rec = self._message()
        st = self.check.get("state")
        s2 = st in ("behind", "dirty", "diverged")
        with Vertical(classes="dialog wide"):
            yield Label(title, classes="dialog-title")
            if self.dir:
                yield Static(f"[$text-muted]{escape_markup(self.dir)}[/]")
            with VerticalScroll(id="gg-body"):
                for part in self._status():
                    yield Static(part, classes="vr-card")
                if not s2:
                    yield Static(escape_markup(body), classes="dialog-body")
                if st not in ("behind", "dirty", "diverged", "remote_no_upstream"):
                    yield Static(f"[$error]{escape_markup(rec)}[/]", classes="dialog-body")
                for cid, ctitle, desc, btn, warn in self._cards():
                    with Vertical(classes="vr-card" + (" gg-warn" if warn else "")):
                        yield Static(f"[b]{escape_markup(ctitle)}[/b]\n{escape_markup(desc)}")
                        if cid:
                            yield Button(btn, id=f"card-{cid}", classes="small",
                                         variant="error" if warn else "success")
            yield Static("", id="gg-err")
            with Horizontal(classes="dialog-buttons"):
                if s2:
                    yield Button(T["git.guard.s2.abort"], id="abort")
                else:
                    yield Button(T["git.startGuardCancel"], id="abort")
                    if st == "remote_no_upstream":
                        yield Button(T["git.guard.noUpstream.keepLocal"], id="open")
                    else:
                        yield Button(T["git.startGuardProceed"], id="open")

    def on_mount(self) -> None:
        self.query_one("#gg-err").display = False
        fit_scroll(self, "#gg-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#gg-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "abort":
            self.dismiss("aborted")
        elif bid == "open":
            self.dismiss("open")
        elif bid.startswith("card-"):
            self.run_worker(self._card(bid[5:], event.button))

    def _fail(self, btn: Button, text: str, label) -> None:
        w = self.query_one("#gg-err", Static)
        w.update(f"[$error]{escape_markup(text)}[/]")
        w.display = True
        btn.disabled = False
        btn.label = label
        fit_scroll(self, "#gg-body")

    async def _card(self, cid: str, btn: Button) -> None:
        label = btn.label
        btn.disabled = True
        btn.label = "…"
        self.query_one("#gg-err").display = False
        err_keys = {"merge": "git.guard.s2.mergeError", "fetch": "git.guard.s2.fetchError",
                    "send": "git.guard.s2.sendError", "discard": "git.guard.s2.discardError",
                    "commit": "git.guard.s2.commitError"}
        c = self.client
        if cid == "merge":
            d = c.request("POST", "/api/git/merge-remote", {"commit": True}, timeout=300)
            if not d.get("success"):
                self._fail(btn, tr(err_keys["merge"], t_err(d.get("message"))), label)
                return
            self.dismiss("reload")
            return
        if cid in ("commit", "discard"):
            d = c.request("POST", "/api/git/commit" if cid == "commit" else "/api/git/discard-local")
            if not d.get("success"):
                self._fail(btn, t_err(d.get("message")) if d.get("message") else T["toast.error"], label)
                return
            self.dismiss("reload")
            return
        if cid == "fetch":
            d = c.request("POST", "/api/git/reset-hard", timeout=300)
            if not d.get("success"):
                self._fail(btn, t_err(d.get("message")) if d.get("message") else T["toast.error"], label)
                return
            c.request("POST", "/api/git/pull", timeout=300)
            self.dismiss("reload")
            return
        if cid == "fetch-connect":
            d = c.request("POST", "/api/git/fetch-remote", timeout=300)
            if not d.get("success"):
                self._fail(btn, t_err(d.get("message")) if d.get("message") else T["toast.error"], label)
                return
            b = c.request("GET", "/api/git/remote-branches")
            if not b.get("success"):
                self._fail(btn, t_err(b.get("message")) if b.get("message") else T["toast.error"], label)
                return
            branches = b.get("branches") or []
            if not branches:
                self._fail(btn, T["git.guard.noUpstream.noBranches"], label)
                return
            if len(branches) == 1:
                target = branches[0]
            else:
                target = await self.app.push_screen_wait(BranchPicker(
                    branches, self.check.get("local_branch") or ""))
            if not target:
                btn.disabled = False
                btn.label = label
                return
            local = self.check.get("local_branch") or ""
            remote = target[target.find("/") + 1:]
            rename = bool(local) and remote != local and bool(await self.app.push_screen_wait(
                Dialog(T["git.branchRenameTitle"], escape_markup(tr("git.branchRenameAsk", local, remote)),
                       ok=T["git.branchRenameYes"])))
            d = c.request("POST", "/api/git/set-upstream", {"branch": target, "rename": rename})
            if not d.get("success"):
                self._fail(btn, t_err(d.get("message")) if d.get("message") else T["toast.error"], label)
                return
            self.dismiss("retry")
            return
        # send: the local state forced to the remote
        d = c.request("POST", "/api/git/commit-push-force", timeout=300)
        if d.get("success"):
            self.dismiss("reload")
        elif d.get("error_code") == "REMOTE_CHANGED":
            self.app.notify(T["git.pushErr.REMOTE_CHANGED"], severity="warning")
            self.dismiss("retry")
        else:
            self._fail(btn, tr(err_keys["send"], t_err(d["message"]) if d.get("message") else ""), label)


class BranchPicker(ModalScreen[str | None]):
    """git.js showRemoteBranchPicker."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, branches: list[str], local: str) -> None:
        super().__init__()
        self.branches, self.local = branches, local

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(T["git.branchPickTitle"], classes="dialog-title")
            yield Static(escape_markup(tr("git.branchPickBody", self.local or "?")), classes="dialog-body")
            yield Select([(b[b.find("/") + 1:], b) for b in self.branches], allow_blank=False,
                         value=self.branches[0], id="bp-sel")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["unsaved.cancel"], id="cancel")
                yield Button(T["git.branchPickConfirm"], id="ok", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.query_one("#bp-sel", Select).value if event.button.id == "ok" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class Aborted(Screen):
    """git.js showAbortedState: NiCo without a config - only the text,
    the Tools menu (config management) and Beenden stay."""
    BINDINGS = [Binding("f5", "tools", show=False), Binding("f10", "quit_app", show=False),
                Binding("ctrl+q", "quit_app", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(id="ab-box"):
            yield Static(escape_markup(T["git.aborted.info"]), id="ab-text")
            with Horizontal(classes="dialog-buttons"):
                yield Button("F5 " + T["header.cfgMgr"], id="tools")
                yield Button(f"F10 {T['quit.quit']}", id="quit", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "quit":
            self.app.exit()
        else:
            self.action_tools()

    def action_tools(self) -> None:
        self.app.run_worker(self.app._config_manager())

    def action_quit_app(self) -> None:
        self.app.exit()


def hygiene_line(item: dict) -> str:
    """git.js _hygieneLine."""
    i = item.get("id")
    if i == "gitignore":
        return tr("git.hygiene.gitignoreIncomplete", len(item.get("missing") or [])) \
            if item.get("exists") else T["git.hygiene.gitignoreMissing"]
    if i == "old_log":
        return tr("git.hygiene.oldLogTracked" if item.get("tracked") else "git.hygiene.oldLog",
                  item.get("size_mb"))
    if i == "foreign":
        return tr("git.hygiene.foreign", len(item.get("files") or []))
    if i == "large":
        return tr("git.hygiene.largePublished", item.get("published")) if item.get("published") \
            else tr("git.hygiene.large", (item.get("worktree") or 0) + (item.get("local") or 0))
    return ""


class Hygiene(ModalScreen[bool]):
    """git.js checkGitHygiene: Später / Jetzt beheben. The automatic fixes
    here; large and foreign files then get their own windows (the app)."""

    def __init__(self, client, items: list) -> None:
        super().__init__()
        self.client, self.items = client, items

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["git.hygiene.title"], classes="dialog-title")
            with VerticalScroll(id="hy-body"):
                yield Static(escape_markup(T["git.hygiene.body"]), classes="dialog-body")
                yield Static("\n".join("• " + escape_markup(hygiene_line(i)) for i in self.items),
                             classes="vr-card")
            yield Static("", id="hy-err")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["git.hygiene.later"], id="later")
                yield Button(T["git.hygiene.fix"], id="fix", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#hy-err").display = False
        fit_scroll(self, "#hy-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#hy-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "later":
            self.dismiss(False)
            return
        auto = [i["id"] for i in self.items if i.get("id") in ("gitignore", "old_log")]
        if auto:
            d = self.client.request("POST", "/api/git/hygiene/fix", {"actions": auto})
            if not d.get("success"):
                w = self.query_one("#hy-err", Static)
                w.update(f"[$error]{escape_markup(t_err(', '.join(d.get('failed') or [])) or T['toast.error'])}[/]")
                w.display = True
                return
        self.dismiss(True)


class LargeFiles(ModalScreen[dict | None]):
    """git.js openLargeFileCleanup: per file a box (on disk / in local
    checkpoints), "auch von der Festplatte löschen", the published ones
    only listed. Returns the cleanup's answer."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, client, rep: dict) -> None:
        super().__init__()
        self.client, self.rep = client, rep
        self.fixable = [{"path": p, "size": z, "where": "worktree"} for p, z in rep.get("worktree") or []] + \
            [{"path": p, "size": z, "where": "local"} for p, z in rep.get("local") or []]

    def compose(self) -> ComposeResult:
        mb = lambda b: f"{b / (1024 * 1024):.0f}"     # noqa: E731
        with Vertical(classes="dialog wide"):
            yield Label(T["git.large.title"], classes="dialog-title")
            with VerticalScroll(id="lf-body"):
                yield Static(escape_markup(tr("git.large.body", self.rep.get("limit_mb"))), classes="dialog-body")
                for i, f in enumerate(self.fixable):
                    with Horizontal(classes="rbo-row"):
                        yield Switch(value=True, id=f"lf-{i}")
                        yield Static(f"{escape_markup(f['path'])} [$text-muted]· {mb(f['size'])} MB · "
                                     f"{escape_markup(T['git.large.whereDisk' if f['where'] == 'worktree' else 'git.large.whereLocal'])}[/]",
                                     classes="rbo-label")
                if self.fixable:
                    with Horizontal(classes="rbo-row"):
                        yield Switch(value=False, id="lf-delete")
                        yield Static(escape_markup(T["git.large.deleteFromDisk"]), classes="rbo-label")
                if self.rep.get("published"):
                    yield Static(escape_markup(T["git.large.publishedNote"]), classes="dialog-body")
                    yield Static("\n".join(f"[$text-muted]{escape_markup(p)} · {mb(z)} MB · "
                                           f"{escape_markup(T['git.large.wherePublished'])}[/]"
                                           for p, z in self.rep["published"]), classes="vr-card")
            yield Static("", id="lf-err")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["git.large.cancel"], id="cancel")
                if self.fixable:
                    yield Button(T["git.upkeep.apply"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#lf-err").display = False
        fit_scroll(self, "#lf-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#lf-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "ok":
            self.dismiss(None)
            return
        paths = [f["path"] for i, f in enumerate(self.fixable) if self.query_one(f"#lf-{i}", Switch).value]
        if not paths:
            self.dismiss(None)
            return
        event.button.disabled = True
        d = self.client.request("POST", "/api/git/large-files/clean",
                                {"paths": paths, "delete": self.query_one("#lf-delete", Switch).value},
                                timeout=300)
        if not d.get("success"):
            w = self.query_one("#lf-err", Static)
            w.update(f"[$error]{escape_markup(t_err(d.get('message')) or T['toast.error'])}[/]")
            w.display = True
            event.button.disabled = False
            return
        self.dismiss(d)

    def action_cancel(self) -> None:
        self.dismiss(None)


class CleanupResult(ModalScreen[None]):
    """git.js _showCleanupResult: what was done, and the backup branch to
    keep or drop."""

    def __init__(self, client, data: dict) -> None:
        super().__init__()
        self.client, self.data = client, data

    def compose(self) -> ComposeResult:
        d = self.data
        lines = []
        if d.get("removed"):
            lines.append(tr("git.large.resultRemoved", ", ".join(d["removed"])))
        if d.get("deleted"):
            lines.append(tr("git.large.resultDeleted", ", ".join(d["deleted"])))
        if d.get("commit"):
            lines.append(tr("git.large.resultCommit", d["commit"]))
        if d.get("backup_branch"):
            lines.append("\n" + tr("git.large.backupNote", d["backup_branch"]))
        with Vertical(classes="dialog wide"):
            yield Label(T["git.large.resultTitle"], classes="dialog-title")
            yield Static(escape_markup("\n".join(lines)), classes="dialog-body")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["git.large.keepBackup"] if d.get("backup_branch") else T["dialog.ok"], id="keep")
                if d.get("backup_branch"):
                    yield Button(T["git.large.dropBackup"], id="drop", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "drop":
            r = self.client.request("POST", "/api/git/backup-branch/drop",
                                    {"branch": self.data["backup_branch"]})
            if r.get("success"):
                self.app.notify(T["git.large.dropped"])
            else:
                self.app.notify(t_err(r.get("message")) or T["toast.error"], severity="error")
        self.dismiss(None)


HW_KEEP, HW_NEW = "__keep__", "__new__"
HOST_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")


class HardwareCheck(ModalScreen[dict | None]):
    """hardware.js _showHardwareDialog: which host this machine is and
    which file belongs there; nothing preselected. Returns the apply
    answer (its `hardware` may ask again), None after the dead end."""

    def __init__(self, client, data: dict) -> None:
        super().__init__()
        self.client, self.data = client, data
        self.targets = data.get("targets") or []
        self.added: set = set()

    def _groups(self) -> str:
        out = []
        for verdict, key, col in (("match", "hw.gMatch", "$success"), ("mismatch", "hw.gMismatch", "$error"),
                                  ("unknown", "hw.gUnknown", "$text-muted")):
            hits = [f for f in self.data.get("files") or [] if f.get("verdict") == verdict]
            out.append(f"[{col}][b]{escape_markup(T[key])}[/b][/]\n" +
                       ("\n".join("  " + escape_markup(f.get("path") or "") for f in hits) if hits else "  –"))
        return "\n".join(out)

    def _details(self) -> str:
        lines = []
        for f in self.data.get("files") or []:
            if f.get("verdict") == "mismatch":
                miss = f.get("missing") or []
                more = len(miss) - 3
                lst = ", ".join(miss[:3]) + (f" (+{more})" if more > 0 else "")
                lines.append(tr("hw.line.mismatch", f.get("path"), lst))
            elif f.get("verdict") == "unknown":
                lines.append(tr("hw.line.unknown", f.get("path"), ", ".join((f.get("unresolved") or [])[:3]) or "–"))
            else:
                lines.append(tr("hw.line.match", f.get("path")))
        return "\n".join("• " + escape_markup(x) for x in lines)

    def compose(self) -> ComposeResult:
        d = self.data
        if d.get("action") == "pick_host":
            intro = tr("hw.intro.pick", d.get("this_host"))
        elif d.get("action") == "add":
            intro = tr("hw.intro.add", d.get("this_host"))
        else:
            intro = tr("hw.intro.replace", d.get("this_host"), (d.get("target") or {}).get("path", ""))
        any_source = any(s.get("usable") for s in d.get("sources") or [])
        any_file = any(e.get("exists") for e in self.targets)
        self.dead = not any_source and not any_file
        can_add = bool(d.get("can_add_host"))
        known = {e.get("host") for e in self.targets if e.get("host")}
        suggest = d.get("this_host") if d.get("this_host") and d.get("this_host") not in known else ""
        with Vertical(classes="dialog wide"):
            yield Label(T["hw.title"], classes="dialog-title")
            with VerticalScroll(id="hw-body"):
                yield Static(escape_markup(intro), classes="dialog-body")
                yield Static(self._groups(), classes="vr-card")
                details = self._details()
                if details:
                    with Collapsible(title=T["hw.details"], collapsed=True):
                        yield Static(details)
                yield Static(f"[b]{escape_markup(T['hw.warning'])}[/b]", classes="dialog-body")
                if self.dead:
                    yield Static(f"[$error]{escape_markup(T['hw.noSource'])}[/]", classes="dialog-body")
                else:
                    if len(self.targets) > 1 or can_add:
                        opts = []
                        for i, e in enumerate(self.targets):
                            bits = []
                            if e.get("is_this_host"):
                                bits.append(T["hw.thisHost"])
                            if not e.get("exists"):
                                bits.append(T["hw.targetNew"])
                            opts.append((e.get("path", "") + (f"  —  {', '.join(bits)}" if bits else ""), f"t{i}"))
                        if can_add:
                            opts.append((T["hw.newHost"], HW_NEW))
                        yield Static(escape_markup(T["hw.pickLabel"]))
                        yield Select(opts, prompt=T["hw.choose"], id="hw-host")
                        with Vertical(id="hw-new-row"):
                            yield Input(value=suggest, max_length=40,
                                        placeholder=T["fl.hosts.addPlaceholder"], id="hw-new-name")
                            yield Static(f"[$text-muted]{escape_markup(T['hw.newHostHint'])}[/]")
                    src = [(T["hw.keepFile"], HW_KEEP)]
                    self.disabled_src = set()
                    for s_ in d.get("sources") or []:
                        bits = [{"match": T["hw.vMatch"], "mismatch": T["hw.vMismatch"],
                                 "unknown": T["hw.vUnknown"]}.get(s_.get("verdict"), "")]
                        if s_.get("kind") == "stash":
                            bits.insert(0, T["hw.srcStash"])
                        if s_.get("host"):
                            bits.insert(0, s_["host"])
                        lab = f"{s_.get('label')}  —  {', '.join(b for b in bits if b)}"
                        if not s_.get("usable"):
                            self.disabled_src.add(s_.get("id"))
                        src.append((lab, s_.get("id")))
                    yield Static(escape_markup(T["hw.sourceLabel"]))
                    yield Select(src, prompt=T["hw.choose"], id="hw-source")
            yield Static("", id="hw-err")
            with Horizontal(classes="dialog-buttons"):
                if self.dead:
                    yield Button(T["hw.close"], id="close", variant="primary")
                else:
                    yield Button(T["hw.useLocal"], id="apply", variant="primary", disabled=True)

    def on_mount(self) -> None:
        self.query_one("#hw-err").display = False
        if self.query("#hw-new-row"):
            self.query_one("#hw-new-row").display = False
        fit_scroll(self, "#hw-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#hw-body")

    def _target(self) -> dict | None:
        if not self.query("#hw-host"):
            return self.targets[0] if self.targets else None
        v = self.query_one("#hw-host", Select).value
        if v == HW_NEW:
            name = self.query_one("#hw-new-name", Input).value.strip()
            return {"host": name, "exists": False, "isNew": True} if HOST_NAME_RE.match(name) else None
        if isinstance(v, str) and v.startswith("t"):
            return self.targets[int(v[1:])]
        return None

    def _sync(self) -> None:
        if self.dead:
            return
        if self.query("#hw-host"):
            self.query_one("#hw-new-row").display = self.query_one("#hw-host", Select).value == HW_NEW
        tgt = self._target()
        src = self.query_one("#hw-source", Select).value
        ok_src = isinstance(src, str) and src not in self.disabled_src and \
            not (src == HW_KEEP and not (tgt and tgt.get("exists")))
        self.query_one("#apply", Button).disabled = not (tgt and ok_src)

    def on_select_changed(self, event) -> None:
        self._sync()

    def on_input_changed(self, event) -> None:
        self._sync()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close":
            self.dismiss(None)
            return
        if event.button.id != "apply":
            return
        tgt = self._target()
        src = self.query_one("#hw-source", Select).value
        keep = src == HW_KEEP
        err = None
        if tgt and tgt.get("isNew") and tgt["host"] not in self.added:
            r = self.client.request("POST", "/api/flake/host/add", {"name": tgt["host"]})
            if r.get("error") == "ERR_HOST_EXISTS":
                err = T["fl.hosts.errExists"]
            elif r.get("error"):
                err = t_err(r["error"])
            else:
                self.added.add(tgt["host"])
        if err is None:
            out = self.client.request("POST", "/api/hardware/apply", {
                "action": "confirm" if keep else "replace",
                "host": (tgt or {}).get("host") or None, "source": None if keep else src})
            if out.get("error"):
                err = t_err(out["error"])
            else:
                self.dismiss(out)
                return
        w = self.query_one("#hw-err", Static)
        w.update(f"[$error]{escape_markup(err)}[/]")
        w.display = True


class Banner(Horizontal):
    """The web's banners under the header (git warning, remote is ahead):
    a line with an optional button and ✕."""


class ConfigManager(ModalScreen[tuple | None]):
    """configs.js openConfigManager: the own config on top, set apart, the
    others below; per row Öffnen / Als eigene festlegen / Entfernen.
    Answers (action, entry), ('add', None) or None."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, configs: list) -> None:
        super().__init__()
        self.configs = configs

    def _rows(self, entries):
        for e in entries:
            i = self.configs.index(e)
            label = f"[b]{escape_markup(e.get('name') or '')}[/b]"
            if e.get("active"):
                label += f" [b]({escape_markup(T['cfgmgr.isOpen'])})[/]"
            label += f"\n[$text-muted]{escape_markup(e.get('path') or '')}[/]"
            if not e.get("exists"):
                label += f"\n[$error]{escape_markup(T['cfgmgr.missing'])}[/]"
            with Horizontal(classes="lg-row" + (" cm-active" if e.get("active") else "")):
                yield Static(label, classes="lg-what")
                if not e.get("active") and e.get("exists"):
                    yield Button(T["cfgmgr.open"], id=f"open-{i}", classes="small", variant="primary")
                if e.get("active") and not e.get("own") and e.get("exists"):
                    yield Button(T["cfgmgr.makeOwn"], id=f"own-{i}", classes="small")
                if not e.get("active") and not e.get("own"):
                    yield Button(T["cfgmgr.remove"], id=f"remove-{i}", classes="small", variant="error")

    def compose(self) -> ComposeResult:
        own = [e for e in self.configs if e.get("own")]
        others = [e for e in self.configs if not e.get("own")]
        with Vertical(classes="dialog wide"):
            yield Label(T["cfgmgr.title"], classes="dialog-title")
            with VerticalScroll(id="cm-body"):
                yield Static(f"[b $accent]{escape_markup(T['cfgmgr.ownHead'])}[/]\n"
                             f"[$text-muted]ⓘ {escape_markup(T['cfgmgr.ownInfo'])}[/]")
                with Vertical(classes="vr-card cm-own"):
                    if own:
                        yield from self._rows(own)
                    else:
                        yield Static(escape_markup(T["cfgmgr.noOwn"]), classes="hint")
                yield Static(f"[b $accent]{escape_markup(T['cfgmgr.otherHead'])}[/]\n"
                             f"[$text-muted]ⓘ {escape_markup(T['cfgmgr.otherInfo'])}[/]")
                if others:
                    yield from self._rows(others)
                else:
                    yield Static(escape_markup(T["cfgmgr.noOther"]), classes="hint")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.close"], id="close")
                yield Button(T["cfgmgr.add"], id="add", variant="primary")

    def on_mount(self) -> None:
        fit_scroll(self, "#cm-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#cm-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "close":
            self.dismiss(None)
        elif bid == "add":
            self.dismiss(("add", None))
        else:
            act, i = bid.rsplit("-", 1)
            self.dismiss((act, self.configs[int(i)]))

    def action_close(self) -> None:
        self.dismiss(None)


LEFT_KINDS = ("link_out", "link_breaks", "nix_path", "path_breaks", "hardlink")


def left_out_text(left: list) -> str:
    """core.js leftOutNode: the intro, then one block per kind."""
    out = [escape_markup(T["leftOut.intro"])]
    for kind in LEFT_KINDS:
        rows = [x for x in left if x.get("kind") == kind]
        if not rows:
            continue
        out.append("\n" + escape_markup(T[f"leftOut.kind.{kind}"]))
        for x in rows:
            line = escape_markup(x.get("file") or "")
            if x.get("line"):
                line += f" [$text-muted]· {escape_markup(tr('leftOut.line', x['line']))}[/]"
            if x.get("target"):
                line += f" [$text-muted]→ {escape_markup(x['target'])}[/]"
            out.append("  " + line)
    return "\n".join(out)


class DirBrowser(ModalScreen[str | None]):
    """setup.js openDirBrowser: the folders of a directory, .. upwards,
    Auswählen takes the one shown."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, client, start: str, new_hint: bool = False, title: str = "",
                 ok: str = "") -> None:
        super().__init__()
        self.client, self.start, self.new_hint = client, start, new_hint
        self.t, self.ok = title or T["dirbrowser.title"], ok or T["dirbrowser.select"]
        self.path = ""

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(self.t, classes="dialog-title")
            yield Static("", id="db-path")
            yield OptionList(id="db-list")
            if self.new_hint:
                yield Static(f"[$text-muted]{escape_markup(T['dirbrowser.newHint'])}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dirbrowser.cancel"], id="cancel")
                yield Button(self.ok, id="ok", variant="primary")

    def on_mount(self) -> None:
        self._load(self.start)
        self.query_one("#db-list").focus()

    def _load(self, path: str) -> None:
        d = self.client.request("GET", "/api/fs/ls?path=" + urllib.parse.quote(path))
        if d.get("error"):
            return
        self.path = d["path"]
        self.query_one("#db-path", Static).update(f"[b]{escape_markup(self.path)}[/b]")
        ol = self.query_one("#db-list", OptionList)
        ol.clear_options()
        opts = ([Option("..", id="..")] if d.get("parent") else []) + \
            [Option(n + "/", id="d:" + n) for n in d.get("dirs") or []]
        self.parent_path = d.get("parent")
        ol.add_options(opts)
        if opts:
            ol.highlighted = 0

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        oid = event.option.id or ""
        if oid == "..":
            self._load(self.parent_path)
        else:
            self._load(self.path.rstrip("/") + "/" + oid[2:])

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.path if event.button.id == "ok" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class Setup(Screen):
    """The setup overlay (index.html #setup-overlay, setup.js
    handleSetup): where the config lives; created when missing (asked).
    For "Neue Config einrichten" with the hint and Abbrechen. The app runs
    the steps after Einrichten (_setup_run)."""
    BINDINGS = [Binding("ctrl+q", "quit_app", show=False)]

    def __init__(self, add_other: bool = False, as_own: bool = False) -> None:
        super().__init__()
        self.add_other, self.as_own = add_other, as_own
        self.running = False

    def compose(self) -> ComposeResult:
        with Vertical(id="su-box"):
            if not self.add_other:
                # index.html #setup-lang-flags (core.js initLangSwitcher)
                with Horizontal(id="su-flags"):
                    for code in _lang.available():
                        yield Button(f"{_lang.FLAGS.get(code, '')} {code.upper()}", id=f"lang-{code}",
                                     classes="small", variant="primary" if code == LANG else "default")
            yield Static(f"[b {LOGO}]NiCo[/]", id="su-logo")
            yield Label(T["setup.title"], classes="dialog-title")
            yield Static(html_text(T["setup.intro"]), classes="dialog-body")
            yield Static(escape_markup(T["setup.dirLabel"]))
            with Horizontal(id="su-row"):
                yield Input(value="" if self.add_other else str(pathlib.Path.home() / "nixos-config"),
                            id="su-dir")
                yield Button("…", id="browse", classes="small")
            yield Static(f"[$text-muted]{escape_markup(T['setup.dirHint'])}[/]")
            if self.add_other:
                yield Static(f"[$accent]{escape_markup(T['cfgmgr.addHintOwn' if self.as_own else 'cfgmgr.addHint'])}[/]")
            yield Static("", id="su-err")
            with Horizontal(classes="dialog-buttons"):
                if self.add_other:
                    yield Button(T["dialog.cancel"], id="cancel")
                else:
                    yield Button(f"F10 {T['quit.quit']}", id="quit")
                yield Button(T["setup.btn"], id="go", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#su-err").display = False
        self.query_one("#su-dir", Input).focus()

    def error(self, text: str) -> None:
        w = self.query_one("#su-err", Static)
        w.update(f"[$error]{escape_markup(text)}[/]")
        w.display = True

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._go()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid.startswith("lang-"):
            self.app.run_worker(self.app._set_lang(bid[5:]))
        elif bid == "browse":
            cur = self.query_one("#su-dir", Input).value.strip()

            def took(path):
                if path:
                    self.query_one("#su-dir", Input).value = path
            self.app.push_screen(DirBrowser(self.app.client, cur or "~", new_hint=True), took)
        elif bid == "go":
            self._go()
        elif bid == "cancel":
            # Nothing changed on the server until Einrichten (configs.js).
            self.app.run_worker(self.app._reload_session())
        elif bid == "quit":
            self.app.exit()

    def _go(self) -> None:
        if self.running:
            return
        self.running = True
        self.query_one("#su-err").display = False
        self.app.run_worker(self.app._setup_run(self))

    def action_quit_app(self) -> None:
        self.app.exit()


class ImportMode(ModalScreen[str | None]):
    """save.js askImportEditMode: three answers one below the other, text
    mode / panel optional preselected."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["importMode.title"], classes="dialog-title")
            with VerticalScroll(id="im-body"):
                yield Static(escape_markup(T["importMode.info"]), classes="dialog-body")
            with Vertical(id="im-buttons"):
                yield Button(T["importMode.panel"], id="m-p")
                yield Button(T["importMode.raw"], id="m-r", variant="primary")
                yield Button(T["importMode.pro"], id="m-x")
                yield Button(T["unsaved.cancel"], id="m-")

    def on_mount(self) -> None:
        fit_scroll(self, "#im-body")
        self.query_one("#m-r", Button).focus()

    def on_resize(self) -> None:
        fit_scroll(self, "#im-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id[2:] or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class OptionView(ModalScreen[None]):
    """optionsearch.js show: one option to read, its name to copy, and the
    way to the panel field that writes it, when there is one."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, opt: dict, kind: str, to_panel=None) -> None:
        super().__init__()
        self.opt, self.kind, self.to_panel = opt, kind, to_panel

    def _text(self) -> Content:
        """optioninfo.js optHtml."""
        o = self.opt
        out = Content(o["name"]).stylize("bold")
        if o.get("readOnly"):
            out = out + Content(f"  ({T['optInfo.readOnly']})")
        for key in ("type", "default", "example"):
            if o.get(key):
                sep = "\n" if "\n" in o[key] else " "
                out = out + Content(f"\n\n{T[f'optInfo.{key}']}:{sep}{o[key]}")
        if o.get("description"):
            out = out + Content("\n\n" + plain_description(o["description"]).strip())
        if o.get("line"):
            line = Content(o["line"])
            for a, b in userinput.spans(o["line"]):
                line = line.stylize(missing_style(), a, b)
            out = out + Content(f"\n\n{T['osearch.line']}:\n") + line
        return out

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["osearch.oneHm" if self.kind == "hm" else "osearch.one"], classes="dialog-title")
            with VerticalScroll(id="ov-body"):
                yield Static(self._text())
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["osearch.copy"], id="ov-copy")
                if self.opt.get("line"):        # not for a read-only option
                    yield Button(T["osearch.copyLine"], id="ov-line")
                if self.to_panel:
                    yield Button(T["osearch.toPanel"], id="ov-panel")
                yield Button(T["dialog.close"], id="close", variant="primary")

    def on_mount(self) -> None:
        fit_scroll(self, "#ov-body")
        self.query_one("#ov-body").focus()

    def on_resize(self) -> None:
        fit_scroll(self, "#ov-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ov-copy":
            self.app.copy_to_clipboard(self.opt["name"])
            self.app.notify(T["osearch.copied"])
        elif event.button.id == "ov-line":
            self.app.copy_to_clipboard(self.opt["line"])
            self.app.notify(T["osearch.copiedLine"])
        elif event.button.id == "ov-panel":
            self.to_panel()
        else:
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class Busy(ModalScreen[None]):
    """core.js flow.busy: the window says what runs; no buttons."""
    SELF_CLOSING = True     # closes itself: no warning may stand on it (T-Busy)

    def __init__(self, title: str, text: str) -> None:
        super().__init__()
        self.t, self.text = title, text

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(self.t, classes="dialog-title")
            yield Static(escape_markup(self.text), classes="dialog-body")


class ZipPicker(DirBrowser):
    """The browser's file picker for a ZIP: folders and .zip files; Enter
    on a file takes it."""

    def __init__(self, client, start: str, title: str, kind: str = "zip") -> None:
        self.kind = kind            # zip or json: which files show
        super().__init__(client, start, title=title, ok=T["dirbrowser.select"])
        self.file = ""

    def _load(self, path: str) -> None:
        d = self.client.request("GET", f"/api/fs/ls?files={self.kind}&path=" + urllib.parse.quote(path))
        if d.get("error"):
            return
        self.path, self.file = d["path"], ""
        self.query_one("#db-path", Static).update(f"[b]{escape_markup(self.path)}[/b]")
        ol = self.query_one("#db-list", OptionList)
        ol.clear_options()
        opts = ([Option("..", id="..")] if d.get("parent") else []) + \
            [Option(n + "/", id="d:" + n) for n in d.get("dirs") or []] + \
            [Option(n, id="f:" + n) for n in d.get("files") or []]
        self.parent_path = d.get("parent")
        ol.add_options(opts)
        if opts:
            ol.highlighted = 0

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        oid = event.option.id or ""
        self.file = oid[2:] if oid.startswith("f:") else ""

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        oid = event.option.id or ""
        if oid.startswith("f:"):
            self.dismiss(self.path.rstrip("/") + "/" + oid[2:])
        else:
            super().on_option_list_option_selected(event)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok" and self.file:
            self.dismiss(self.path.rstrip("/") + "/" + self.file)
        elif event.button.id != "ok":
            self.dismiss(None)


REPO_HOSTS = {"github": "github.com", "gitlab": "gitlab.com", "codeberg": "codeberg.org"}


def normalize_repo_url(url: str) -> str:
    """admin.js normalizeRepoUrl."""
    u = (url or "").strip()
    if re.search(r"\.git/?$", u):
        return u.rstrip("/")
    m = re.match(r"^https?://(github\.com|gitlab\.com|codeberg\.org)/([^/\s?#]+)/([^/\s?#]+)", u)
    return f"git@{m[1]}:{m[2]}/{m[3]}.git" if m else u


class RepoAddress(Vertical):
    """admin.js repoAddressForm: platform, user and repository, or an own
    address, with the address it builds shown below."""

    def __init__(self, url: str = "", **kw) -> None:
        super().__init__(**kw)
        self.url = url

    def compose(self) -> ComposeResult:
        plat, user, repo, own = "github", "", "", ""
        m = (re.match(r"^git@(github\.com|gitlab\.com|codeberg\.org):([^/]+)/(.+?)(?:\.git)?$", self.url)
             or re.match(r"^https?://(github\.com|gitlab\.com|codeberg\.org)/([^/]+)/(.+?)(?:\.git)?$", self.url))
        if m:
            plat = next(k for k, v in REPO_HOSTS.items() if v == m[1])
            user, repo = m[2], m[3]
        elif self.url:
            plat, own = "custom", self.url
        yield Select([("GitHub", "github"), ("GitLab", "gitlab"), ("Codeberg", "codeberg"),
                      (T["git.setRemoteCustomOption"], "custom")], value=plat,
                     allow_blank=False, id="ra-platform")
        with Horizontal(id="ra-fields"):
            yield Input(user, placeholder=T["git.setRemoteUserPlaceholder"], id="ra-user")
            yield Static(" / ", classes="ra-slash")
            yield Input(repo, placeholder="nixos-config", id="ra-repo")
        yield Input(own, placeholder="git@github.com:user/nixos-config.git", id="ra-url")
        yield Static("", id="ra-preview")

    def on_mount(self) -> None:
        self.refresh_form()

    def build(self) -> str:
        plat = self.query_one("#ra-platform", Select).value
        if plat == "custom":
            return normalize_repo_url(self.query_one("#ra-url", Input).value)
        user = self.query_one("#ra-user", Input).value.strip()
        repo = self.query_one("#ra-repo", Input).value.strip()
        return f"git@{REPO_HOSTS[plat]}:{user}/{repo}.git" if user and repo else ""

    def user_has_at(self) -> bool:
        return (self.query_one("#ra-platform", Select).value != "custom"
                and "@" in self.query_one("#ra-user", Input).value)

    def refresh_form(self) -> None:
        custom = self.query_one("#ra-platform", Select).value == "custom"
        self.query_one("#ra-fields").display = not custom
        self.query_one("#ra-url").display = custom
        self.query_one("#ra-preview", Static).update(f"[$text-muted]{escape_markup(self.build())}[/]")

    def on_input_changed(self, event: Input.Changed) -> None:
        self.refresh_form()

    def on_select_changed(self, event: Select.Changed) -> None:
        self.refresh_form()


class GitImportAddress(ModalScreen[str | None]):
    """save.js gitImportFlow, step 1: the address; the app checks it and
    comes back with the error."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, url: str = "", error: str = "", failed: bool = False) -> None:
        super().__init__()
        self.url, self.error, self.failed = url, error, failed

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["import.gitTitle"], classes="dialog-title")
            yield Static(escape_markup(T["import.gitHint"]), classes="dialog-body")
            with Horizontal(classes="help-links"):
                yield HelpLink(T["git.sshHelpLink"], "k5-5")
                yield HelpLink(T["info.helpLink"], "k5-6")
            yield RepoAddress(self.url, id="gi-addr")
            if self.error:
                yield Static(f"[$error]{escape_markup(self.error)}[/]", id="gi-err")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["admin.zipCancel"], id="cancel")
                yield Button(T["git.setRemoteRetry" if self.failed else "import.gitCheckBtn"],
                             id="ok", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "ok":
            self.dismiss(None)
            return
        a = self.query_one(RepoAddress)
        self.dismiss("@" if a.user_has_at() else a.build())

    def action_cancel(self) -> None:
        self.dismiss(None)


class ImportSources(ModalScreen[str | None]):
    """The import overlay (setup.js showImportOverlay): where the config
    comes from, one row per way. /etc/nixos is read only after the click
    on „In /etc/nixos nachsehen“. Answers etc / dir / zip / git / skip."""

    def __init__(self, client, own: bool, git_ok: bool) -> None:
        super().__init__()
        self.client, self.own, self.git_ok = client, own, git_ok

    def compose(self) -> ComposeResult:
        rows = []
        if self.own:
            rows.append(("etc", "import.srcEtc", "import.srcEtcInfo", "import.lookEtc"))
        rows += [("dir", "import.srcDir", "import.srcDirInfo", "import.manualBtn"),
                 ("zip", "import.srcZip", "import.srcZipInfo", "admin.zipImport"),
                 ("git", "import.srcGit", "import.srcGitInfo", "import.gitBtn")]
        with Vertical(classes="dialog wide"):
            yield Label(T["import.title"], classes="dialog-title")
            with VerticalScroll(id="is-body"):
                yield Static(escape_markup(T["import.introAsk"]), id="is-intro", classes="dialog-body")
                yield Static("", id="is-details", classes="vr-card")
                for rid, lab, info, btn in rows:
                    with Horizontal(classes="lg-row"):
                        yield Static(f"[b]{escape_markup(T[lab])}[/b]\n[$text-muted]ⓘ {escape_markup(T[info])}[/]",
                                     classes="lg-what")
                        if rid == "etc":
                            yield Button(T["import.apply"], id="src-etc-apply", classes="small",
                                         variant="primary")
                        yield Button(T[btn], id=f"src-{rid}", classes="small",
                                     variant="primary" if rid == "etc" else "default",
                                     disabled=rid == "git" and not self.git_ok)
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["import.skip"], id="skip")

    def on_mount(self) -> None:
        self.query_one("#is-details").display = False
        if self.query("#src-etc-apply"):
            self.query_one("#src-etc-apply").display = False
        if not self.git_ok:
            self.query_one("#src-git").tooltip = t_err("ERR_GIT_NOT_FOUND")
        fit_scroll(self, "#is-body")

    def on_resize(self) -> None:
        fit_scroll(self, "#is-body")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "skip":
            self.dismiss("skip")
        elif bid == "src-etc":
            self._look()
        elif bid == "src-etc-apply":
            self.dismiss("etc")
        elif bid.startswith("src-"):
            self.dismiss(bid[4:])

    def _look(self) -> None:
        """setup.js _lookIntoEtcNixos."""
        c = self.client
        chk = c.request("GET", "/api/import/check")
        avail = bool(chk.get("available"))
        self.query_one("#src-etc").display = False
        apply = self.query_one("#src-etc-apply")
        apply.display = avail
        intro = self.query_one("#is-intro", Static)
        if avail:
            pv = c.request("POST", "/api/import/preview")
            parts = []
            if not pv.get("error"):
                rec = pv.get("recognized") or {}
                if rec:
                    parts.append(f"[b]{len(rec)}[/b] {escape_markup(T['import.recognizedCount'])}")
                if pv.get("has_hardware"):
                    parts.append(html_text(T["import.hwInfo"]))
            if chk.get("config_path"):
                intro.update(escape_markup(tr("import.introWithPath", chk["config_path"])))
            d = c.request("GET", "/api/import/source-left?path=" + urllib.parse.quote("/etc/nixos"))
            left = d.get("left") if isinstance(d.get("left"), list) else None
            if left is None:
                parts.append(f"[$error]{escape_markup(T['leftOut.fetchFailed'])}[/]")
                apply.display = False
            elif left:
                parts.append(left_out_text(left))
            if parts:
                det = self.query_one("#is-details", Static)
                det.update("\n".join(parts))
                det.display = True
        elif chk.get("status") == "unreadable":
            intro.update(escape_markup(tr("import.etcUnreadable", chk.get("target") or "/etc/nixos")))
        else:
            intro.update(escape_markup(T["import.introNoSource"]))
        fit_scroll(self, "#is-body")


def find_spans(text: str, q: str) -> list[tuple[int, int]]:
    """search.js _find: every place of `q`, upper and lower case alike."""
    return [m.span() for m in re.finditer(re.escape(q), text, re.I)] if q else []


def select_span(ta: TextArea, spans: list, idx: int, scroll: bool = True) -> None:
    """The current hit in a text field: selected and scrolled to."""
    if idx < 0:
        return
    at = ta.document.get_location_from_index
    ta.selection = Selection(at(spans[idx][0]), at(spans[idx][1]))
    if scroll:
        ta.scroll_cursor_visible(center=True)


class FindBar(Horizontal):
    """The web's search bar (search.js): one search for whatever text is
    shown - `text()` gives it, `paint(spans, idx, scroll)` shows the hits."""
    BINDINGS = [Binding("escape", "close", show=False),
                Binding("down", "step(1)", show=False), Binding("up", "step(-1)", show=False)]

    def __init__(self, text, paint, leave) -> None:
        super().__init__(classes="findbar")
        self.text, self.paint, self.leave = text, paint, leave
        self.q, self.spans, self.idx = "", [], -1
        self.display = False

    def compose(self) -> ComposeResult:
        yield Input(placeholder=T["search.placeholder"], classes="find-q")
        yield Static("", classes="find-count")
        yield Button("↑", classes="small find-prev")
        yield Button("↓", classes="small find-next")
        yield Button("✕", classes="small find-close")

    def show_bar(self) -> None:
        self.display = True
        self.query_one(Input).focus()
        self.rerun()

    def open_at(self, q: str, hit: dict | None = None) -> None:
        """search.js openAt: the term handed over, at the hit chosen there.
        The line's text decides, its number in the file only between equal
        lines: a form's preview may be laid out differently."""
        self.display = True
        field = self.query_one(Input)
        with field.prevent(Input.Changed):
            field.value = q
        self.q = q
        field.focus()
        self.rerun(paint=False)
        if hit and self.spans:
            text = self.text()

            def line(at: int) -> str:
                end = text.find("\n", at)
                return text[text.rfind("\n", 0, at) + 1:end if end != -1 else None]
            every = range(len(self.spans))
            pool = [i for i in every if hit["text"] in line(self.spans[i][0])] or every
            self.idx = min(pool, key=lambda i: abs(i - hit["n"]))
        self._show()

    def rerun(self, keep: bool = False, paint: bool = True) -> None:
        """Search again in what is shown now. keep: the text changed under
        the search (another file, typing) - the position stays, no jump."""
        if not self.display:
            return
        self.spans = find_spans(self.text(), self.q)
        self.idx = -1 if not self.spans else \
            min(max(self.idx, 0), len(self.spans) - 1) if keep else 0
        if paint:
            self._show(scroll=not keep)

    def _show(self, scroll: bool = True) -> None:
        self.query_one(".find-count", Static).update(
            "" if not self.q else f"{self.idx + 1}/{len(self.spans)}" if self.spans
            else T["search.noResults"])
        if scroll:
            # Once the bar has its place: opening it makes the text lower,
            # and the hit ended up one line below the edge.
            self.call_after_refresh(lambda: self.paint(self.spans, self.idx, True))
        else:
            self.paint(self.spans, self.idx, False)

    def action_step(self, step: int) -> None:
        self.spans = find_spans(self.text(), self.q)     # typed on meanwhile
        self.idx = (min(self.idx, len(self.spans) - 1) + step) % len(self.spans) \
            if self.spans else -1
        self._show()

    def action_close(self) -> None:
        self.display = False
        self.spans, self.idx = [], -1
        self.paint([], -1, False)
        self.leave()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self.q = event.value.strip()
        self.rerun()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_step(1)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.has_class("find-close"):
            self.action_close()
        else:
            self.action_step(1 if event.button.has_class("find-next") else -1)


class SearchWindow(ModalScreen[None]):
    """searchwin.js SearchWin: field, switches, status, result list. What is
    searched comes from outside (the app's _config_search, _nico_search,
    _option_search). `run(q, on)` gives {status, groups: [{title, note, why,
    rows: [{label, text, detail, pick}]}]} or {error}, or a coroutine of it
    when it has to wait; `memory` is kept by the app until NiCo ends: the row
    chosen last. words: each word of the term is marked. quiet: the note is
    no warning."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, title: str, placeholder: str, options: list, note: str,
                 last: dict, run, memory: dict, words: bool = False, quiet: bool = False) -> None:
        super().__init__()
        self.words, self.quiet, self.seq = words, quiet, 0
        self.t, self.placeholder, self.options, self.note = title, placeholder, options, note
        self.last, self.run, self.memory = last, run, memory
        self.picks: list = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide searchwin"):
            yield Label(self.t, classes="dialog-title")
            with Horizontal(classes="sw-row"):
                yield Input(self.last.get("q", ""), placeholder=self.placeholder, id="sw-q")
                yield Button(T["csearch.go"], id="sw-go")
            if self.options:
                with Horizontal(classes="sw-row"):
                    for key, label in self.options:
                        yield Switch(bool(self.last.get(key)), id=f"sw-on-{key}")
                        yield Label(label, classes="sw-label")
            if self.note:
                colour = "$field-hint" if self.quiet else "$warning"
                yield Static(f"[{colour}]{escape_markup(self.note)}[/]", id="sw-note")
            yield Static("", id="sw-status")
            yield OptionList(id="sw-hits")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.close"], id="sw-close", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#sw-q", Input).focus()
        if self.last.get("q"):
            self._search()

    def _line(self, text: str, q: str, indent: str = "") -> Content:
        """Plain text (code is full of brackets), the term marked."""
        out = Content(indent + text)
        for a, b in mark_terms(text, q.split()) if self.words else find_spans(text, q):
            out = out.stylize("bold underline", a + len(indent), b + len(indent))
        return out

    def _search(self) -> None:
        q = self.query_one("#sw-q", Input).value.strip()
        hits, status = self.query_one("#sw-hits", OptionList), self.query_one("#sw-status", Static)
        hits.clear_options()
        self.picks = []
        status.update("")
        self.seq += 1               # an earlier search still waiting is dropped
        if not q:
            return
        on = {k: self.query_one(f"#sw-on-{k}", Switch).value for k, _l in self.options}
        res = self.run(q, on)
        if not hasattr(res, "__await__"):
            self._fill(q, on, res)
            return
        mine = self.seq

        async def wait() -> None:
            got = await res
            if self.is_attached and mine == self.seq:
                self._fill(q, on, got)
        self.run_worker(wait())

    def _fill(self, q: str, on: dict, res: dict) -> None:
        hits, status = self.query_one("#sw-hits", OptionList), self.query_one("#sw-status", Static)
        status.update(escape_markup(res.get("error") or res.get("status", "")))
        for g in res.get("groups") or []:
            hits.add_option(Option(Content(g["title"] + (f"   {g['note']}" if g["note"] else "")),
                                   disabled=True))
            self.picks.append(None)
            if g.get("why"):
                hits.add_option(Option(Content("  " + g["why"]), disabled=True))
                self.picks.append(None)
            for r in g["rows"]:
                line = self._line(r["text"], q, f"  {r['label']}  " if r["label"] else "  ")
                if r.get("detail"):          # a name and a line below it
                    line = line + Content("\n") + self._line(r["detail"], q, "    ").stylize("dim")
                hits.add_option(Option(line, disabled=r["pick"] is None))
                self.picks.append(r["pick"])
        first = next((i for i, p in enumerate(self.picks) if p), None)
        if first is None:
            return
        sig = (q, tuple(sorted(on.items())))
        if self.memory.get("sig") != sig:
            self.memory.update(sig=sig, row=first)
        row = self.memory["row"]
        hits.highlighted = row if row < len(self.picks) and self.picks[row] else first
        hits.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.memory["row"] = event.option_index
        self.picks[event.option_index]()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._search()

    def on_switch_changed(self, event: Switch.Changed) -> None:
        """A switch changes what the list means: search again at once."""
        event.stop()
        if self.query_one("#sw-q", Input).value.strip():
            self._search()
            event.switch.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "sw-go":
            self._search()
        elif event.button.id == "sw-close":
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


# ── In NiCo suchen (nicosearch.js, Martin 2026-12-31) ────────────────────────
def static_data(name: str) -> dict:
    """A table the web interface reads too (nico/static/data)."""
    return json.loads((pathlib.Path(__file__).resolve().parents[1] / "static" / "data"
                       / f"{name}.json").read_text(encoding="utf-8"))  # outside-config


def flat_texts(v) -> list[str]:
    """Every string below a value of field_options.json."""
    if isinstance(v, str):
        return [v]
    vals = v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()
    return [s for x in vals for s in flat_texts(x)]


def mark_terms(text: str, terms: list[str]) -> list[tuple[int, int]]:
    """searchwin.js _mark: where the terms stand, the longest first."""
    pat = "|".join(re.escape(w) for w in sorted(filter(None, terms), key=len, reverse=True))
    return [m.span() for m in re.finditer(pat, text, re.I)] if pat else []


def clip_text(text: str, word: str, width: int = 110) -> str:
    """nicosearch.js _clip: the part of a long text around the word."""
    flat = " ".join(text.split())
    if len(flat) <= width:
        return flat
    at = max(0, min(flat.lower().find(word) - width // 3, len(flat) - width))
    return ("… " if at else "") + flat[at:at + width].strip() + (" …" if at + width < len(flat) else "")


def nico_matches(entries: list[dict], q: str, width: int = 110) -> list[dict]:
    """nicosearch.js _match: every word of the query anywhere in the entry,
    names first; the detail says why an entry is there."""
    words = q.lower().split()
    groups: dict[str, list] = {}
    for e in entries:
        name = e["label"].lower()
        if not all(any(w in x for x in [name] + [t.lower() for t in e["texts"]]) for w in words):
            continue
        miss = next((w for w in words if w not in name), "")
        why = next((t for t in e["texts"] if miss in t.lower()), "")
        groups.setdefault(e["group"], []).append(
            {"rank": bool(miss), "label": "", "text": e["label"],
             "detail": clip_text(why, miss, width), "pick": e["pick"]})
    return [{"title": g, "note": "", "rows": sorted(rows, key=lambda r: r["rank"])}
            for g, rows in groups.items()]


# <user-input>, a value still missing: the red of errors (preview.js).
def missing_style() -> str:
    return "bold bright_white on red" if CONSOLE else f"bold white on {role_colours()['do-error']}"


class NixText(TextArea):
    """The editors for Nix: <user-input> stands out at once, outside comments."""
    _marks: tuple = (None, [])

    def get_line(self, line_index: int):
        line = super().get_line(line_index)
        if userinput.MARK in line.plain:
            text = self.document.text
            if self._marks[0] != text:
                self._marks = (text, userinput.spans(text))
            start = self.document.get_index_from_location((line_index, 0))
            for a, b in self._marks[1]:
                if start <= a < start + len(line.plain):
                    line.stylize(missing_style(), a - start, b - start)
        return line


class ViewerText(TextArea):
    """Read-only text where Ctrl+A selects everything (TextArea's own
    Ctrl+A goes to the line start, F7 is taken by the app)."""
    BINDINGS = [Binding("ctrl+a", "select_all", show=False)]


class TextViewer(ModalScreen[None]):
    """openViewer: a text to read, Schließen. Ctrl+A selects all of it,
    Ctrl+C copies the selection (as a browser page allows)."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, title: str, text: str, find: tuple | None = None,
                 numbers: bool = False) -> None:
        super().__init__()
        self.t, self.text = title, text
        self.find, self.numbers = find, numbers    # (term, hit) to open at

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide viewer"):
            yield Label(self.t, classes="dialog-title")
            yield FindBar(lambda: self.text, self._paint,
                          lambda: self.query_one("#tv-text", TextArea).focus())
            yield ViewerText(self.text, read_only=True, id="tv-text", soft_wrap=True,
                             show_line_numbers=self.numbers)
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.close"], id="close", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#tv-text", TextArea).focus()
        if self.find:
            # Once laid out: before, there is no height to scroll in.
            self.call_after_refresh(self.query_one(FindBar).open_at, *self.find)

    def _paint(self, spans: list, idx: int, scroll: bool) -> None:
        select_span(self.query_one("#tv-text", TextArea), spans, idx, scroll)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class RebuildSummary(ModalScreen[None]):
    """rebuild.js openRebuildSummary."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, client, s: dict) -> None:
        super().__init__()
        self.client, self.s = client, s

    @staticmethod
    def _table(entries) -> str:
        w = max([len(T["summary.colName"])] + [len(e.get("name", "")) for e in entries]) + 2
        v = max([len(T["summary.colBefore"])] + [len(e.get("before") or "–") for e in entries]) + 2
        rows = [f"[$text-muted]{T['summary.colName']:<{w}}{T['summary.colBefore']:<{v}}{T['summary.colAfter']}[/]"]
        rows += [f"[b]{escape_markup(e.get('name', '')):<{w}}[/b]{escape_markup(e.get('before') or '–'):<{v}}"
                 f"{escape_markup(e.get('after') or '–')}" for e in entries]
        return "\n".join(rows)

    def _versions(self, s: dict):
        if s.get("versions"):
            v = s["versions"]
            if not v.get("mine") and not v.get("system") and not v.get("rest"):
                yield Static(T["summary.noVersionChange"])
                return
            if v.get("system"):
                yield Static(f"[b]{escape_markup(T['summary.system'])}[/b]", classes="rubrik")
                yield Static(self._table(v["system"]))
                if s.get("mode") != "boot" and any(
                        e.get("name") == "linux" and e.get("after") and e.get("before") != e.get("after")
                        for e in v["system"]):
                    yield Static(T["summary.kernelReboot"], classes="hint")
            if v.get("mine"):
                yield Static(f"[b]{escape_markup(T['summary.mine'])}[/b]", classes="rubrik")
                yield Static(self._table(v["mine"]))
            if v.get("rest"):
                with Collapsible(title=tr("summary.rest", len(v["rest"])), collapsed=True):
                    yield Static(self._table(v["rest"]))
            return
        if not s.get("allowed"):
            yield Static(T["summary.needsRelease" if s.get("mode") == "test"
                            else "summary.needsReleaseNow"], classes="hint")
            with Horizontal(classes="rs-actions", id="sum-read"):
                yield Button(T["hostRead.once"], id="once", classes="small")
                yield Button(T["hostRead.release"], id="always", classes="small")

    def compose(self) -> ComposeResult:
        s = self.s
        dur = s.get("duration") or 0
        dtext = tr("summary.durS", dur) if dur < 60 else \
            tr("summary.durMS", dur // 60, dur % 60) if dur < 3600 else \
            tr("summary.durHM", dur // 3600, (dur % 3600) // 60)
        built = s.get("built") or []
        with Vertical(classes="dialog wide rr-result"):
            yield Label(T["summary.title"], classes="dialog-title")
            if s.get("mode") == "boot":
                yield Static(T["summary.boot"], classes="hint")
            with VerticalScroll(id="sum-body"):
                yield Static("\n".join([
                    tr("summary.duration", dtext),
                    tr("summary.downloaded", fmt_mb(s.get("downloaded"))),
                    tr("summary.built", len(built), ", ".join(built)) if built
                    else T["summary.builtNone"]]))
                with Vertical(id="sum-versions"):
                    yield from self._versions(s)
                if s.get("flatpak"):
                    yield Static(T["summary.flatpak"], classes="hint")
            yield Horizontal(Switch(value=False, id="sum-off"),
                             Static(T["summary.dontShow"], classes="rbo-label"), classes="rbo-row")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.close"], id="close", variant="primary")

    def on_resize(self) -> None:
        fit_scroll(self, "#sum-body")

    def on_mount(self) -> None:
        fit_scroll(self, "#sum-body")

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid in ("once", "always"):
            if bid == "once":
                self.client.read_once.add("read_host_generations")
            else:
                try:
                    self.client.save_setting("machine", "read_host_generations", True)
                except ApiError:
                    self.app.notify(T["toast.error"], severity="error")
                    return
            again = self.client.request(
                "GET", f"/api/rebuild/summary?job={urllib.parse.quote(str(self.s.get('job_id')))}")
            box = self.query_one("#sum-versions")
            await box.remove_children()
            if again.get("available"):
                await box.mount_all(list(self._versions(again)))
            else:
                await box.mount(Static(T["hostRead.releasedOnce" if bid == "once"
                                          else "hostRead.released"], classes="hint"))
            return
        self._close()

    def _close(self) -> None:
        if self.query_one("#sum-off", Switch).value:
            try:
                self.client.save_setting("machine", "rebuild_summary", False)
            except ApiError:
                pass
        self.dismiss(None)

    def action_close(self) -> None:
        self._close()

class PackageSearch(ModalScreen[None]):
    """The web's package search (preview.js openPkgModal): type to search
    nixpkgs, Enter on a hit adds it; below, add an attr name directly."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, client, existing, add) -> None:
        super().__init__()
        self.client, self.existing, self.add = client, set(existing), add
        self.hits: list[dict] = []
        self._timer = None
        self._seq = 0

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["pkg.modalTitle"], classes="dialog-title")
            yield Input(placeholder=T["pkg.searchPlaceholder"], id="ps-q")
            yield Static("", id="ps-status")
            yield OptionList(id="ps-hits")
            yield Label(T["pkg.manualLabel"])
            with Horizontal(classes="dialog-buttons"):
                yield Input(placeholder=T["pkg.manualPlaceholder"], id="ps-manual")
                yield Button(T["pkg.manualAdd"], id="ps-manual-add")
                yield Button(T["dialog.close"], id="ps-close", variant="primary")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "ps-q":
            return
        if self._timer:
            self._timer.stop()
        self._timer = self.set_timer(0.4, lambda: self._search(event.value.strip()))

    def _search(self, query: str) -> None:
        hits = self.query_one("#ps-hits", OptionList)
        status = self.query_one("#ps-status", Static)
        self._seq += 1
        seq = self._seq
        if len(query) < 2:
            hits.clear_options()
            status.update("")
            return
        status.update(T["pkg.searching"].replace("{0}", query))
        hits.clear_options()

        def work() -> None:
            try:
                data = self.client.search_packages(query)
            except ApiError as err:
                data = {"error": err.code}
            self.app.call_from_thread(self._show, seq, data)
        self.run_worker(work, thread=True, exclusive=True)

    def _show(self, seq: int, data: dict) -> None:
        if seq != self._seq:
            return                     # a newer search owns the list
        hits = self.query_one("#ps-hits", OptionList)
        status = self.query_one("#ps-status", Static)
        if data.get("error"):
            status.update(T["pkg.error"].replace("{0}", t_err(data["error"])))
            return
        self.hits = data.get("results") or []
        if not self.hits:
            status.update(T["pkg.noResults"])
            return
        status.update(T["pkg.results"].replace("{0}", str(len(self.hits))) + " · "
                      + T["pkg.versionLocal"].replace("{0}", data.get("channel") or "unstable"))
        self._fill()

    def _fill(self) -> None:
        hits = self.query_one("#ps-hits", OptionList)
        hits.clear_options()
        for pkg in self.hits:
            mark = T["pkg.alreadyAdded"] if pkg["attr"] in self.existing else T["pkg.add"]
            hits.add_option(Option(f"{pkg.get('pname') or pkg['attr']} {pkg.get('version', '')}"
                                   f" – {pkg.get('description') or '–'}   [{mark}]"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        pkg = self.hits[event.option_index]
        if pkg["attr"] in self.existing:
            return
        if self.add(pkg):
            self.existing.add(pkg["attr"])
            self._fill()

    def _manual(self) -> None:
        field = self.query_one("#ps-manual", Input)
        attr = field.value.strip()
        if attr and self.add({"attr": attr, "pname": attr, "description": ""}):
            self.existing.add(attr)
            field.value = ""
            self.app.notify(tr("term.pkgAdded", attr))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "ps-manual":
            self._manual()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ps-manual-add":
            self._manual()
        elif event.button.id == "ps-close":
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class FlakeCreate(ModalScreen[str | None]):
    """save.js _confirmFlakeCreate: the host name, the steps that follow
    it, Anlegen only with a valid name. Closed by a button or Esc."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]
    HOST_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")      # /api/flake/create

    def __init__(self, start: str, hosts_dir: str) -> None:
        super().__init__()
        self.start, self.hosts_dir = start, hosts_dir

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["flake.createTitle"], classes="dialog-title")
            yield Label(T["flake.createHostLabel"])
            yield Input(self.start, id="fc-host")
            yield Static(T["flake.createHostHint"], classes="dialog-body")
            yield Static(t_err("ERR_INVALID_NAME"), id="fc-error")
            yield Static("", id="fc-body", classes="dialog-body")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["unsaved.cancel"], id="cancel")
                yield Button(T["flake.createOk"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self._sync(self.start)

    def _sync(self, value: str) -> None:
        host = value.strip()
        valid = bool(self.HOST_RE.match(host))
        self.query_one("#fc-body", Static).update(T["flake.createBody"].replace(
            "{0}", f"{self.hosts_dir}/{host or '…'}").replace("{1}", host or "…"))
        self.query_one("#fc-error").display = bool(host) and not valid
        self.query_one("#ok", Button).disabled = not valid

    def on_input_changed(self, event: Input.Changed) -> None:
        self._sync(event.value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.dismiss(self.query_one("#fc-host", Input).value.strip())
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class Restructure(ModalScreen[str]):
    """save.js _askRestructure: Umbauen / Unterschiede ansehen / Im
    Textmodus öffnen. No cancel: until there is an answer the panel must
    not write the file."""

    def __init__(self, path: str, client, switching: bool = False,
                 outside: bool = True) -> None:
        super().__init__()
        self.path, self.client, self.switching, self.outside = path, client, switching, outside

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["restructure.title"], classes="dialog-title")
            yield Static(self.path, classes="dialog-body")
            if self.outside:
                yield Static(f"[b]{T['restructure.outsideNote']}[/]", classes="dialog-body")
            yield Static(T["restructure.info"], classes="dialog-body")
            with VerticalScroll(id="rs-diff") as v:
                v.display = False
                yield Static("", id="rs-diff-text")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["restructure.okBtn"], id="ok", variant="primary")
                yield Button(T["outside.diffBtn"], id="diff")
                yield Button(T["restructure.rawStayBtn" if self.switching
                                else "restructure.rawBtn"], id="raw")

    def on_mount(self) -> None:
        self.query_one("#ok", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "diff":
            box = self.query_one("#rs-diff")
            if box.display:
                box.display = False
                return
            try:
                data = self.client.restructure_diff(self.path)
                text = diff_text(data, T["diff.restructureNone"]) if not data.get("error") \
                    else t_err(data["error"])
            except ApiError as err:
                text = t_err(err.code)
            self.query_one("#rs-diff-text", Static).update(text)
            box.display = True
            return
        self.dismiss("restructure" if bid == "ok" else "raw")


def diff_text(data: dict, empty: str) -> str:
    """ui.js _renderDiff as terminal text: per file its name, then the added
    and removed lines."""
    from rich.markup import escape
    out = []
    for f in data.get("files") or []:
        if f.get("lock_updated"):
            out += [f"[b]~ {escape(f.get('filename', ''))}[/]", T["diff.lockUpdated"]]
            continue
        rel = [h for h in f.get("hunks") or [] if h.get("type") in ("added", "removed")]
        if not rel:
            continue
        icon = {"added": "+", "deleted": "−"}.get(f.get("status"), "~")
        out.append(f"[b]{icon} {escape(f.get('filename', ''))}[/]")
        for h in rel:
            col, pre = ("green", "+") if h["type"] == "added" else ("red", "−")
            out.append(f"[{col}]{pre} {escape(h.get('content', ''))}[/]")
    if not data.get("files"):
        return empty
    return "\n".join(out) if out else T["diff.noChanges"]


class OutsideText(ModalScreen[str | None]):
    """save.js askChangedOutside. Form: Neu laden / Unterschiede ansehen /
    Überschreiben. Text mode: Abbrechen / Meine Fassung verwerfen (asked
    again) / Unterschiede ansehen / Überschreiben. Buttons only."""

    def __init__(self, path: str, client=None, base=None, text_mode: bool = True) -> None:
        super().__init__()
        self.path, self.client, self.base, self.text_mode = path, client, base, text_mode

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["outside.title"], classes="dialog-title")
            yield Static(self.path, classes="dialog-body")
            yield Static(T["outside.infoText" if self.text_mode else "outside.info"],
                         classes="dialog-body")
            with VerticalScroll(id="os-diff") as v:
                v.display = False
                yield Static("", id="os-diff-text")
            with Horizontal(classes="dialog-buttons"):
                if self.text_mode:
                    yield Button(T["dialog.cancel"], id="cancel")
                    yield Button(T["outside.discardBtn"], id="discard")
                else:
                    yield Button(T["outside.reloadBtn"], id="reload")
                yield Button(T["outside.diffBtn"], id="diff")
                yield Button(T["outside.overwriteBtn"], id="overwrite", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#cancel" if self.text_mode else "#reload", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "diff":
            box = self.query_one("#os-diff")
            if box.display:
                box.display = False
                return
            try:
                data = self.client.outside_diff(self.path, self.base or "")
                text = t_err(data["error"]) if data.get("error") \
                    else diff_text(data, T["diff.outsideNone"])
            except (ApiError, AttributeError) as err:
                text = t_err(getattr(err, "code", None))
            self.query_one("#os-diff-text", Static).update(text)
            box.display = True
            return
        if bid == "discard":
            def sure(ok: bool) -> None:
                if ok:
                    self.dismiss("discard")       # not returned: Textual would await it
            self.app.push_screen(Dialog(T["outside.discardBtn"], T["outside.discardConfirm"],
                                        ok=T["outside.discardBtn"]), sure)
            return
        self.dismiss(bid)


class Choice(ModalScreen[str | None]):
    """core.js openFlowDialog step: a text and several buttons; the last
    one is the primary. Buttons only (Esc = the first, or `escape`)."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, title: str, text: str, buttons: list[tuple[str, str]],
                 escape: str | None = None) -> None:
        super().__init__()
        self.t, self.text, self.buttons = title, text, buttons
        self.escape = escape or buttons[0][0]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(self.t, classes="dialog-title")
            yield Static(self.text, classes="dialog-body")
            with Horizontal(classes="dialog-buttons"):
                for i, (value, label) in enumerate(self.buttons):
                    yield Button(label, id=f"ch-{value}",
                                 variant="primary" if i == len(self.buttons) - 1 else "default")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id[3:])

    def action_cancel(self) -> None:
        self.dismiss(self.escape)


class PickList(ModalScreen[str | None]):
    """A list to choose from (↑/↓, Enter); Esc closes."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, title: str, rows: list[tuple[str, str]]) -> None:
        super().__init__()
        self.t, self.rows = title, rows

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(self.t, classes="dialog-title")
            yield OptionList(*[Option(label, id=oid) for oid, label in self.rows], id="pick")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["brix.cancelBtn"], id="cancel")

    def on_mount(self) -> None:
        self.query_one("#pick", OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class HardwareImport(ModalScreen[str | None]):
    """sidebar.js _pickHardwareConfigForDir: the found files to choose from,
    a path of one's own, and the release when the search is off."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, client, data: dict, label: str) -> None:
        super().__init__()
        self.client, self.label = client, label
        self.off = data.get("allowed") is False
        self.found = self._outside(data)

    @staticmethod
    def _outside(data: dict) -> list[str]:
        return [c["path"] for c in data.get("configs") or [] if not c.get("inside_config")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["sidebar.hwImportTitle"], classes="dialog-title")
            yield Static(escape_markup(T["sidebar.hwImportInfo"].replace("{dir}", self.label)),
                         classes="dialog-body")
            yield Input(placeholder=T["sidebar.hwImportPathPlaceholder"], id="hi-path")
            yield Static("", id="hi-status")
            if self.off:
                with Vertical(id="hi-off"):
                    yield Static(escape_markup(T["hostRead.off.hardwareSearch"]), classes="dialog-body")
                    with Horizontal(classes="vr-actions"):
                        yield Button(T["hostRead.once"], id="once", classes="small")
                        yield Button(T["hostRead.release"], id="always", classes="small")
            yield OptionList(id="hi-list")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["unsaved.cancel"], id="cancel")
                yield Button(T["sidebar.hwImportBrowse"], id="check")
                yield Button(T["sidebar.hwImportAction"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self._status("")
        self._fill()
        self.query_one("#hi-list" if self.found else "#hi-path").focus()

    def on_resize(self) -> None:
        fit_scroll(self, "#hi-list")

    def _status(self, text: str, error: bool = False) -> None:
        w = self.query_one("#hi-status", Static)
        w.update(f"[{'$error' if error else '$text-muted'}]{escape_markup(text)}[/]")
        w.display = bool(text)

    def _fill(self, choose: str | None = None) -> None:
        box = self.query_one("#hi-list", OptionList)
        box.clear_options()
        box.add_options([Option(escape_markup(p)) for p in self.found]
                        or [Option(T["sidebar.hwImportEmptyList"], disabled=True)])
        if self.found:
            box.highlighted = self.found.index(choose) if choose in self.found else 0
        self.query_one("#ok", Button).disabled = not self.found
        fit_scroll(self, "#hi-list")

    def _check(self) -> None:
        raw = self.query_one("#hi-path", Input).value.strip()
        if not raw:
            self._status(t_err("ERR_NO_PATH"), error=True)
            return
        d = self.client.request("POST", "/api/files/hardware-configs/check", {"path": raw})
        c = d.get("config")
        if d.get("error") or not c:
            self._status(t_err(d.get("error")), error=True)
        elif c.get("inside_config"):
            self._status(T["sidebar.hwImportAlreadyListed"], error=True)
        else:
            if c["path"] not in self.found:
                self.found.insert(0, c["path"])
            self._status(T["sidebar.hwImportAdded"])
            self._fill(c["path"])
            self.query_one("#hi-list").focus()

    def _go(self) -> None:
        at = self.query_one("#hi-list", OptionList).highlighted
        if self.found and at is not None:
            self.dismiss(self.found[at])

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._check()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._go()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "ok":
            self._go()
        elif bid == "check":
            self._check()
        elif bid in ("once", "always"):
            if bid == "once":
                self.client.read_once.add("read_host_hardware")
            else:
                try:
                    self.client.save_setting("machine", "read_host_hardware", True)
                except ApiError:
                    self.app.notify(T["toast.error"], severity="error")
                    return
            self.query_one("#hi-off").display = False
            again = self._outside(self.client.request("GET", "/api/files/hardware-configs"))
            self.found += [p for p in again if p not in self.found]
            self._fill()
            self.query_one("#hi-list").focus()
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class BrickInsert(ModalScreen[str | None]):
    """brix-insert-overlay: name, section (TAIL preset), errors stay in the
    dialog."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]
    NAME_RE = re.compile(r"^[\w\-]+$", re.ASCII)      # JS \w: ASCII only

    def __init__(self, sections: list[tuple[str, str]], submit) -> None:
        super().__init__()
        self.sections, self.submit = sections, submit

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["brix.insertTitle"], classes="dialog-title")
            yield Static(re.sub(r"</?strong>", "", T["brix.insertInfo"]), classes="dialog-body")
            yield Label(T["brix.nameLabel"])
            yield Input(placeholder=T["brix.namePlaceholder"], id="bi-name")
            yield Label(T["brix.sectionLabel"])
            yield Select(self.sections, value="TAIL", allow_blank=False, id="bi-section")
            yield Static("", id="bi-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["brix.cancelBtn"], id="cancel")
                yield Button(T["brix.insertBtn"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#bi-error").display = False
        self.query_one("#bi-name", Input).focus()

    def _go(self) -> None:
        name = self.query_one("#bi-name", Input).value.strip()
        err = T["brix.errNoName"] if not name else \
            T["brix.errInvalidName"] if not self.NAME_RE.match(name) else \
            self.submit(name, self.query_one("#bi-section", Select).value)
        if err is None:
            self.dismiss(name)
        elif err == "":
            self.dismiss(None)
        else:
            w = self.query_one("#bi-error", Static)
            w.update(f"[$error]{escape_markup(err)}[/]")
            w.display = True

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._go()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._go()
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class BrickName(ModalScreen[bool]):
    """Rename (brix-rename-overlay) and split (brix-split-overlay): one
    input, errors in the dialog."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, title: str, info: str, label: str, value: str, ok: str, submit,
                 check_name: bool = True) -> None:
        super().__init__()
        self.args = (title, info, label, value, ok)
        self.submit, self.check_name = submit, check_name

    def compose(self) -> ComposeResult:
        title, info, label, value, ok = self.args
        with Vertical(classes="dialog wide"):
            yield Label(title, classes="dialog-title")
            yield Static(info, classes="dialog-body")
            yield Label(label)
            yield Input(value, id="bn-value")
            yield Static("", id="bn-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["brix.cancelBtn"], id="cancel")
                yield Button(ok, id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#bn-error").display = False
        self.query_one("#bn-value", Input).focus()

    def _go(self) -> None:
        v = self.query_one("#bn-value", Input).value.strip()
        err = None
        if self.check_name:
            err = T["brix.errNoName"] if not v else \
                T["brix.errInvalidName"] if not BrickInsert.NAME_RE.match(v) else None
        if err is None:
            err = self.submit(v)
        if err is None:
            self.dismiss(True)
        elif err == "":
            self.dismiss(False)
        else:
            w = self.query_one("#bn-error", Static)
            w.update(f"[$error]{escape_markup(err)}[/]")
            w.display = True

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._go()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._go()
        else:
            self.dismiss(False)

    def action_cancel(self) -> None:
        self.dismiss(False)


class BrickMove(ModalScreen[bool]):
    """brix-move-overlay: the brick, target section and position."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, source: str, sections, section: str, order: str, submit) -> None:
        super().__init__()
        self.source, self.sections, self.section, self.order = source, sections, section, order
        self.submit = submit

    def compose(self) -> ComposeResult:
        codes = [c for _l, c in self.sections]
        with Vertical(classes="dialog wide"):
            yield Label(T["brix.moveTitle"], classes="dialog-title")
            yield Static(T["brix.moveInfo"], classes="dialog-body")
            yield Label(T["brix.moveSourceLabel"])
            yield Static(self.source, classes="dialog-body")
            yield Label(T["brix.moveSectionLabel"])
            yield Select(self.sections, allow_blank=False, id="bm-section",
                         value=self.section if self.section in codes else codes[-1])
            yield Label(T["brix.moveOrderLabel"])
            yield Input(self.order, placeholder=T["brix.moveOrderPlaceholder"], id="bm-order")
            yield Static("", id="bm-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["brix.cancelBtn"], id="cancel")
                yield Button(T["brix.moveBtn"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#bm-error").display = False

    def _go(self) -> None:
        err = self.submit(self.query_one("#bm-section", Select).value,
                          self.query_one("#bm-order", Input).value)
        if err is None:
            self.dismiss(True)
        elif err == "":
            self.dismiss(False)
        else:
            w = self.query_one("#bm-error", Static)
            w.update(f"[$error]{escape_markup(err)}[/]")
            w.display = True

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._go()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._go()
        else:
            self.dismiss(False)

    def action_cancel(self) -> None:
        self.dismiss(False)


class BrickEdit(ModalScreen[bool]):
    """brix.js openBrixInlineEdit: the brick's inner lines; Speichern keeps
    the editor open when the server refuses."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, name: str, content: str, save, first: int = 1) -> None:
        super().__init__()
        self.name_, self.content, self.save = name, content, save
        self.first = first             # the file's number of the first line

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide brick-edit"):
            yield Label(f"Nix-Brick: {self.name_}", classes="dialog-title")
            ta = NixText(self.content, id="be-text", show_line_numbers=True, soft_wrap=False,
                          line_number_start=self.first)
            ta.placeholder = T["brix.placeholder"]
            yield ta
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["brix.editCancel"], id="cancel")
                yield Button(T["brix.editSave"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#be-text", TextArea).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            if self.save(self.query_one("#be-text", TextArea).text):
                self.dismiss(True)
        else:
            self.dismiss(False)

    def action_cancel(self) -> None:
        self.dismiss(False)


class SetType(ModalScreen[str | None]):
    """set-type-overlay: the six NiCo file types."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]
    TYPES = ["co", "nd", "fl", "mo", "hm", "hw"]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["setType.title"], classes="dialog-title")
            yield Static(T["setType.hint"], classes="dialog-body")
            yield OptionList(*[Option(f"{c}  {T['setType.' + c]}", id=c) for c in self.TYPES],
                             id="st-list")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["setType.cancel"], id="cancel")

    def on_mount(self) -> None:
        self.query_one("#st-list", OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class Prompt(ModalScreen[str | None]):
    """core.js nicoPrompt: a text, one input, OK and Abbrechen."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, text: str, value: str = "") -> None:
        super().__init__()
        self.text, self.value = text, value

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.text)
            yield Input(self.value, id="pr-input")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.cancel"], id="cancel")
                yield Button(T["dialog.ok"], id="ok", variant="primary")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.query_one("#pr-input", Input).value.strip()
                     if event.button.id == "ok" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class PathChange(ModalScreen[str | None]):
    """admin.js _configPathSteps: the new path with its hint and an error."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, path: str, error: str = "") -> None:
        super().__init__()
        self.path, self.error = path, error

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["admin.settingsChangeTitle"], classes="dialog-title")
            yield Input(self.path, placeholder=T["admin.settingsNewPathPlaceholder"], id="pc-path")
            yield Static(f"[$text-muted]{escape_markup(T['admin.settingsPathHint'])}[/]")
            if self.error:
                yield Static(f"[$error]{escape_markup(self.error)}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["admin.settingsCancelBtn"], id="cancel")
                yield Button(T["admin.settingsApplyBtn"], id="ok", variant="error")

    def on_mount(self) -> None:
        self.query_one("#pc-path", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.query_one("#pc-path", Input).value.strip()
                     if event.button.id == "ok" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


DIR_FIELDS = (("hosts_dir", "admin.settings.hostsDir", "hosts"),
              ("modules_dir", "admin.settings.modulesDir", "modules"),
              ("hm_dir", "admin.settings.hmDir", "home"))


class DirsChange(ModalScreen[dict | None]):
    """admin.js _dirsFlow: the three names, each with a browser that
    starts in the config directory; a choice outside it is refused."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, client, base: str, values: dict, error: str = "") -> None:
        super().__init__()
        self.client, self.base, self.values, self.error = client, base.rstrip("/"), values, error

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["admin.settings.dirsTitle"], classes="dialog-title")
            for key, label, default in DIR_FIELDS:
                yield Static(escape_markup(T[label]))
                with Horizontal(classes="dc-row"):
                    yield Input(self.values.get(key) or default, placeholder=default, id=f"dc-{key}")
                    yield Button("…", id=f"dcb-{key}", classes="small")
            yield Static("", id="dc-msg")
            if self.error:
                yield Static(f"[$error]{escape_markup(self.error)}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["admin.settingsCancelBtn"], id="cancel")
                yield Button(T["admin.settings.save"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#dc-msg").display = False

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("dcb-"):
            key = bid[4:]
            inp = self.query_one(f"#dc-{key}", Input)
            default = dict((k, d) for k, _l, d in DIR_FIELDS)[key]

            def took(picked):
                if not picked:
                    return
                p = str(picked).rstrip("/")
                msg = self.query_one("#dc-msg", Static)
                if self.base and p.startswith(self.base + "/"):
                    inp.value = p[len(self.base) + 1:]
                    msg.display = False
                else:
                    msg.update(f"[$error]{escape_markup(T['admin.settings.dirOutside'])}[/]")
                    msg.display = True
            self.app.push_screen(DirBrowser(self.client, f"{self.base}/{inp.value.strip() or default}"), took)
        elif bid == "ok":
            self.dismiss({k: self.query_one(f"#dc-{k}", Input).value.strip() or d
                          for k, _l, d in DIR_FIELDS})
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SectionsSettings(ModalScreen[list | None]):
    """admin.js openSectionsSettings: one switch per section; answers the
    hidden ones."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]
    ALL = ("BOOT", "I18N", "NETW", "SERV", "DESK", "AUDI", "USER", "PROG", "FONT",
           "NIXS", "HOME", "HDWR", "VIRT", "FSYS")

    def __init__(self, hidden: list, label) -> None:
        super().__init__()
        self.hidden, self.label = hidden, label

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["admin.sections.settingsTitle"], classes="dialog-title")
            yield Static(escape_markup(T["admin.sections.settingsHint"]))
            with VerticalScroll(id="ss-list"):
                for code in self.ALL:
                    yield Horizontal(Label(f"{code} – {escape_markup(self.label(code))}", classes="set-label"),
                                     Switch(value=code not in self.hidden, id=f"ss-{code}"),
                                     classes="field-row")
            yield Static(f"[$text-muted]{escape_markup(T['admin.sections.alwaysShown'])}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.cancel"], id="cancel")
                yield Button(T["admin.sections.save"], id="ok", variant="primary")

    def on_mount(self) -> None:
        fit_scroll(self, "#ss-list")

    def on_resize(self) -> None:
        fit_scroll(self, "#ss-list")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.dismiss([c for c in self.ALL if not self.query_one(f"#ss-{c}", Switch).value])
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


# ── Help (help.html + help/<lang>.html): the same text as the web, here
#    as text with its chapter list - no second help to keep in step.
class _HelpParser(html.parser.HTMLParser):
    """The table of contents and the content of a help file, as Rich
    markup in pieces: [(anchor or None, markup)]. Anchors are the web's
    (#kapitel-5, #k5-5) - the same in all seven files (test_help_structure)."""
    BLOCKS = {"p", "li", "h1", "h2", "h3", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.toc: list[tuple[str, str, int]] = []      # (anchor, text, level)
        self.parts: list[list] = [[None, []]]          # [anchor, lines]
        self.buf = ""
        self.stack: list[tuple[str, dict]] = []
        self.in_toc = self.toc_a = False
        self.raw = 0                                   # inside pre / div.flow

    def _cls(self, attrs) -> str:
        return dict(attrs).get("class") or ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.stack.append((tag, a))
        if tag == "nav":
            self.in_toc = True
        if self.in_toc:
            if tag == "a" and a.get("href", "").startswith("#"):
                self.toc_a, self.buf = a["href"][1:], ""
            return
        cls = a.get("class") or ""
        if tag in ("section", "div") and a.get("id"):
            self._flush()
            self.parts.append([a["id"], []])
        if tag == "div" and "note" in cls:
            self.parts[-1][1].append(("note", None))
        if tag == "pre" or (tag == "div" and "flow" in cls):
            self._flush()
            self.raw += 1
        if tag in self.BLOCKS:
            self._flush()
        if tag == "br":
            self.buf += "\n"
        elif tag in ("strong", "b"):
            self.buf += "[b]"
        elif tag == "em":
            self.buf += "[i]"
        elif tag == "code":
            self.buf += "[$accent]"
        elif tag == "kbd":
            self.buf += "[b]‹"
        elif tag == "span" and ("chapter-num" in cls or "sub-num" in cls):
            pass

    def handle_endtag(self, tag):
        while self.stack:
            t, a = self.stack.pop()
            if t == tag:
                break
        if self.in_toc:
            if tag == "a" and self.toc_a:
                level = 1 if self.toc_a.startswith("kapitel") or not re.match(r"k\d+-\d+", self.toc_a) else 2
                self.toc.append((self.toc_a, " ".join(self.buf.split()), level))
                self.toc_a = False
            if tag == "nav":
                self.in_toc, self.buf = False, ""
            return
        if tag in ("strong", "b", "em"):
            self.buf += "[/]"
        elif tag == "code":
            self.buf += "[/]"
        elif tag == "kbd":
            self.buf += "›[/b]"
        elif tag == "span" and self.buf and not self.buf.endswith(" "):
            self.buf += " "
        if tag == "pre" or (tag == "div" and self.raw and "flow" in (a.get("class") or "")):
            self._flush(raw=True)
            self.raw -= 1
        elif tag in self.BLOCKS:
            self._flush(kind=tag)
        elif tag == "div" and "note" in (a.get("class") or ""):
            self._flush()
            self.parts[-1][1].append(("endnote", None))

    def handle_data(self, data):
        from rich.markup import escape
        if self.in_toc:
            if self.toc_a:
                self.buf += escape(data)
            return
        self.buf += escape(data)

    def _flush(self, kind: str = "p", raw: bool = False) -> None:
        text = self.buf
        self.buf = ""
        if not raw:
            text = " ".join(text.split())
        if text.strip():
            self.parts[-1][1].append((kind if not raw else "raw", text))

    def pieces(self) -> list[tuple[str | None, str]]:
        out = []
        for anchor, lines in self.parts:
            rows, note = [], False
            for kind, text in lines:
                if kind == "note":
                    note = True
                    continue
                if kind == "endnote":
                    note = False
                    continue
                if kind == "h1":
                    rows.append(f"[b u]{text}[/]")
                elif kind == "h2":
                    rows.append(f"[b u]{text.strip()}[/]")
                elif kind == "h3":
                    rows.append(f"[b $accent]{text.strip()}[/]")
                elif kind == "li":
                    rows.append(f"  • {text}")
                elif kind == "raw":
                    rows.append("\n".join("    " + ln for ln in text.strip("\n").splitlines()))
                else:
                    rows.append(f"[$warning]▌[/] {text}" if note else text)
                rows.append("")
            if rows:
                out.append((anchor, "\n".join(rows).rstrip()))
        return out


def help_file(lang: str) -> str:
    """help.html: the language's file, else English (server.py help_page)."""
    path = ROOT / "nico/templates/help" / f"{lang}.html"
    if not path.is_file():
        path = ROOT / "nico/templates/help/en.html"
    return path.read_text(encoding="utf-8")  # outside-config


class HelpScreen(Screen):
    """ui.js help-docs-btn opens /help in a tab; here the same text in the
    terminal (Martin 2026-12-26: the console case has no browser). The
    chapters on the left, Enter jumps there; Esc closes."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, anchor: str | None = None) -> None:
        super().__init__()
        self.anchor = anchor
        parser = _HelpParser()
        parser.feed(help_file(LANG))
        self.toc, self.pieces = parser.toc, parser.pieces()

    def compose(self) -> ComposeResult:
        yield Static(f"[b {LOGO}]▌NiCo[/] [b]{escape_markup(T['header.helpDocs'])}[/]   "
                     f"[$text-muted]Esc: {escape_markup(T['dialog.close'])}[/]", id="title")
        with Horizontal(id="body"):
            tree: Tree[str] = Tree("", id="help-toc")
            tree.show_root = False
            tree.border_title = T["term.chapters"]
            node = tree.root
            for anchor, text, level in self.toc:
                if level == 1:
                    node = tree.root.add(text, data=anchor, expand=True)
                else:
                    node.add_leaf(text, data=anchor)
            yield tree
            with VerticalScroll(id="help-body") as body:
                body.border_title = T["header.helpDocs"]
                for i, (anchor, markup) in enumerate(self.pieces):
                    yield Static(markup, id=f"h-{anchor}" if anchor else f"h-top{i}", classes="help-part")

    def on_mount(self) -> None:
        tree = self.query_one("#help-toc", Tree)
        tree.focus()
        if self.anchor:
            self.call_after_refresh(self.jump, self.anchor)
            line = next((n.line for n in _walk(tree.root) if n.data == self.anchor), 0)
            tree.cursor_line = max(0, line)
        else:
            # A tree starts with no line marked; the introduction stays.
            with tree.prevent(Tree.NodeHighlighted):
                tree.cursor_line = 0

    def jump(self, anchor: str) -> None:
        for w in self.query(f"#h-{anchor}"):
            self.query_one("#help-body").scroll_to_widget(w, top=True, animate=False)

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if event.node.data:
            self.jump(event.node.data)

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        if event.node.data:
            self.jump(event.node.data)

    def action_close(self) -> None:
        self.app.pop_screen()


def _walk(node):
    for child in node.children:
        yield child
        yield from _walk(child)


class HelpLink(Button):
    """The web's help links (href="/help#k5-5", target _blank): opens the
    help at that place, above the dialog it sits in."""

    def __init__(self, label: str, anchor: str) -> None:
        super().__init__(label, classes="small link")
        self.anchor = anchor

    def press(self):
        self.app.push_screen(HelpScreen(self.anchor))
        return self



class About(ModalScreen[None]):
    """index.html about-overlay: version, author, licence, source; the
    third-party list folded, as in the web. Closes by its button or Esc."""
    BINDINGS = [Binding("escape", "close", T["about.close"])]
    THIRD = [("Prism.js", "https://prismjs.com", "about.tpPrism", "MIT"),
             ("Lucide", "https://lucide.dev", "about.tpLucide", "ISC"),
             ("Catppuccin", "https://github.com/catppuccin/catppuccin", "about.tpCatppuccin", "MIT")]

    def __init__(self, client) -> None:
        super().__init__()
        self.client = client

    def compose(self) -> ComposeResult:
        try:
            st = self.client.get("/api/status")
        except ApiError:
            st = {}
        ver = st.get("version") or ""
        if st.get("revision"):
            ver = f"{ver} ({st['revision']})"
        rows = [(T["about.version"], ver), (T["about.author"], T["about.authorVal"]),
                (T["about.license"], T["about.licenseVal"]),
                (T["about.github"], "https://github.com/DSpayreR6/nico")]
        width = max(len(k) for k, _v in rows) + 2
        with Vertical(classes="dialog wide"):
            yield Label(f"[b {LOGO}]NiCo[/]  {escape_markup(T['about.title'])}", classes="dialog-title")
            yield Static("\n".join(f"{escape_markup(k):<{width}}{escape_markup(v)}" for k, v in rows),
                         classes="dialog-body")
            with Collapsible(title=T["about.thirdParty"], collapsed=True):
                third = [f"{n} – {escape_markup(T[k])} · {lic}\n  [$text-muted]{u}[/]"
                         for n, u, k, lic in self.THIRD]
                third.append(f"{escape_markup(T['about.tpFull'])}\n  [$text-muted]"
                             "https://github.com/DSpayreR6/nico/blob/main/THIRD_PARTY_LICENSES.md[/]")
                yield Static("\n".join(third))
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["about.close"], id="close", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#close", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class RemoteSetup(ModalScreen[str | None]):
    """admin.js _remoteFlow: the address, after a failed check also
    „Trotzdem speichern“. Answers "ok:<url>", "force:<url>", "@" or None."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, url: str, has_url: bool, error: str = "", failed: bool = False) -> None:
        super().__init__()
        self.url, self.has_url, self.error, self.failed = url, has_url, error, failed

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["git.setRemoteTitle"], classes="dialog-title")
            text = "" if self.has_url else escape_markup(T["git.setRemoteHint"]) + "\n"
            text += escape_markup(T["git.setRemoteSshFirst"])
            yield Static(text, classes="dialog-body")
            with Horizontal(classes="help-links"):
                yield HelpLink(T["git.sshHelpLink"], "k5-5")
            yield RepoAddress(self.url, id="gi-addr")
            yield Static(f"[$text-muted]{escape_markup(T['git.setRemoteRestartHint'])}[/]")
            if self.error:
                yield Static(f"[$error]{escape_markup(self.error)}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["admin.settingsCancelBtn"], id="cancel")
                if self.failed:
                    yield Button(T["git.setRemoteSaveAnyway"], id="force")
                yield Button(T["git.setRemoteRetry" if self.failed else "git.setRemoteSave"],
                             id="ok", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id not in ("ok", "force"):
            self.dismiss(None)
            return
        a = self.query_one(RepoAddress)
        self.dismiss("@" if a.user_has_at() else f"{event.button.id}:{a.build()}")

    def action_cancel(self) -> None:
        self.dismiss(None)


class GitignoreEdit(ModalScreen[tuple | None]):
    """git.js _gitignoreFlow: the file in a text box; answers (action,
    text) with action add or save."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, content: str, error: str = "") -> None:
        super().__init__()
        self.content, self.error = content, error

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["admin.gitignore.title"], classes="dialog-title")
            yield TextArea(self.content, id="gx-text")
            if self.error:
                yield Static(f"[$error]{escape_markup(self.error)}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.cancel"], id="cancel")
                yield Button(T["admin.gitignore.addBtn"], id="add")
                yield Button(T["admin.gitignore.saveBtn"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#gx-text").focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
        else:
            self.dismiss(("add" if event.button.id == "add" else "save",
                          self.query_one("#gx-text", TextArea).text))

    def action_cancel(self) -> None:
        self.dismiss(None)


VRULE_SEVERITIES = ("error", "warning", "info")
VRULE_DOT = {"error": "$error", "warning": "$warning", "info": "$primary"}


class ValidationRules(ModalScreen[dict | None]):
    """admin.js openValidationSettings: the rules by severity, each group
    folding (closed), with a switch for the whole group and „n von m aus“;
    flake rules only for a flake config; legend below. Answers the rules."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, rules: list, enabled: dict, flake: bool) -> None:
        super().__init__()
        self.rules = [r for r in rules if not (r.get("flake_only") and not flake)]
        self.all_rules, self.enabled, self.flake = rules, enabled, flake

    def _label(self, r: dict) -> str:
        return t_or(f"validator.rule.{r['id']}.label", r.get("label") or r["id"])

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["admin.validation.settingsTitle"], classes="dialog-title")
            yield Static(escape_markup(T["admin.validation.settingsHint"]))
            with VerticalScroll(id="vr-list"):
                for sev in VRULE_SEVERITIES:
                    rows = [r for r in self.rules if (r.get("severity") if r.get("severity") in
                                                      VRULE_SEVERITIES else "info") == sev]
                    if not rows:
                        continue
                    with Collapsible(title=T[f"admin.validation.group.{sev}"], collapsed=True,
                                     id=f"vr-g-{sev}"):
                        yield Horizontal(Label(f"[i]{escape_markup(T['admin.validation.groupSwitch'])}[/i]",
                                               classes="set-label"),
                                         Switch(id=f"vrg-{sev}"), classes="field-row")
                        for r in rows:
                            badge = "  [b](Flake)[/b]" if r.get("flake_only") else ""
                            yield Horizontal(Label(f"[{VRULE_DOT[sev]}]●[/] {escape_markup(self._label(r))}{badge}",
                                                   classes="set-label"),
                                             Switch(value=self.enabled.get(r["id"]) is not False,
                                                    id=f"vr-{r['id']}", classes=f"vr-{sev}"),
                                             classes="field-row")
            yield Static("", id="vr-desc")
            legend = [f"[$error]●[/] {escape_markup(T['admin.validation.legendError'])}",
                      f"[$warning]●[/] {escape_markup(T['admin.validation.legendWarning'])}",
                      f"[$primary]●[/] {escape_markup(T['admin.validation.legendInfo'])}"]
            if any(r.get("flake_only") for r in self.rules):
                legend.append(f"[b](Flake)[/b] {escape_markup(T['admin.validation.legendFlake'])}")
            legend.append(escape_markup(T["admin.validation.legendOff"]))
            yield Static("[$text-muted]" + "\n".join(legend) + "[/]", id="vr-legend")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.cancel"], id="cancel")
                yield Button(T["admin.validation.save"], id="ok", variant="primary")

    def on_mount(self) -> None:
        for sev in VRULE_SEVERITIES:
            self._refresh(sev)
        fit_scroll(self, "#vr-list")

    def on_resize(self) -> None:
        fit_scroll(self, "#vr-list")

    def _rule_switches(self, sev: str) -> list:
        return list(self.query(f"Switch.vr-{sev}"))

    def _refresh(self, sev: str) -> None:
        """admin.js _vruleGroupRefresh."""
        sws = self._rule_switches(sev)
        if not sws:
            return
        off = sum(1 for w in sws if not w.value)
        g = self.query_one(f"#vr-g-{sev}", Collapsible)
        g.title = T[f"admin.validation.group.{sev}"] + (
            " " + tr("admin.validation.groupOffCount", off, len(sws)) if off else "")
        gs = self.query_one(f"#vrg-{sev}", Switch)
        with gs.prevent(Switch.Changed):
            gs.value = off == 0

    def on_switch_changed(self, event: Switch.Changed) -> None:
        wid = event.switch.id or ""
        if wid.startswith("vrg-"):
            sev = wid[4:]
            if not event.value and sev == "error":
                self.run_worker(self._errors_off(event.switch))
                return
            self._set_group(sev, event.value)
        else:
            for sev in VRULE_SEVERITIES:
                if event.switch.has_class(f"vr-{sev}"):
                    self._refresh(sev)

    def _set_group(self, sev: str, on: bool) -> None:
        for w in self._rule_switches(sev):
            with w.prevent(Switch.Changed):
                w.value = on
        self._refresh(sev)

    async def _errors_off(self, sw) -> None:
        """Switching all errors off asks first (admin.js _vruleGroupSwitched)."""
        ok = await self.app.push_screen_wait(Dialog(
            T["admin.validation.errorsOffTitle"], escape_markup(T["admin.validation.errorsOffConfirm"]),
            ok=T["admin.validation.errorsOffOk"]))
        if ok:
            self._set_group("error", False)
        else:
            self._refresh("error")

    def on_descendant_focus(self, event) -> None:
        wid = getattr(event.widget, "id", "") or ""
        desc = T.get(f"validator.rule.{wid[3:]}.desc", "") if wid.startswith("vr-") else ""
        self.query_one("#vr-desc", Static).update(f"ⓘ {escape_markup(desc)}" if desc else "")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "ok":
            self.dismiss(None)
            return
        out = {}
        for r in self.all_rules:
            w = self.query(f"#vr-{r['id']}").first(None)
            out[r["id"]] = w.value if w is not None else self.enabled.get(r["id"]) is not False
        self.dismiss(out)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ExportExtras(ModalScreen[list | None]):
    """save.js _chooseExportExtras: the files beside the config, none
    ticked, Alle / Keine."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, files: list) -> None:
        super().__init__()
        self.files = files

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["export.extrasTitle"], classes="dialog-title")
            yield Static(escape_markup(T["export.extrasText"]), classes="dialog-body")
            with Horizontal(classes="dialog-buttons ex-pick"):
                yield Button(T["export.extrasAll"], id="all")
                yield Button(T["export.extrasNone"], id="none")
            yield SelectionList(*[(escape_markup(f), f, False) for f in self.files], id="ex-list")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["export.extrasCancel"], id="cancel")
                yield Button(T["export.extrasGo"], id="ok", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        sl = self.query_one("#ex-list", SelectionList)
        if event.button.id == "all":
            sl.select_all()
        elif event.button.id == "none":
            sl.deselect_all()
        elif event.button.id == "ok":
            self.dismiss(list(sl.selected))
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class MoveTarget(ModalScreen[str | None]):
    """admin.js _moveConfigFlow: where the config goes."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, client, current: str, target: str, error: str = "") -> None:
        super().__init__()
        self.client, self.current, self.target, self.error = client, current, target, error

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["admin.adm.moveTitle"], classes="dialog-title")
            yield Static(escape_markup(tr("admin.adm.moveFrom", self.current)), classes="dialog-body")
            with Horizontal(classes="dc-row"):
                yield Input(self.target, id="mv-target")
                yield Button("…", id="browse", classes="small")
            yield Static(f"[$text-muted]{escape_markup(T['admin.adm.moveHint'])}[/]")
            if self.error:
                yield Static(f"[$error]{escape_markup(self.error)}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["dialog.cancel"], id="cancel")
                yield Button(T["admin.adm.moveBtn"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#mv-target", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        inp = self.query_one("#mv-target", Input)
        if event.button.id == "browse":
            def took(p):
                if p:
                    inp.value = p
            self.app.push_screen(DirBrowser(self.client, inp.value.strip() or "~", new_hint=True), took)
        elif event.button.id == "ok":
            self.dismiss(inp.value.strip())
        else:
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def action_cancel(self) -> None:
        self.dismiss(None)


class DirImport(ModalScreen[str | None]):
    """save.js _dirImportFlow: the directory, typed or chosen."""
    BINDINGS = [Binding("escape", "cancel", T["dialog.cancel"])]

    def __init__(self, client, path: str, error: str = "") -> None:
        super().__init__()
        self.client, self.path, self.error = client, path, error

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(T["admin.dirImport"], classes="dialog-title")
            yield Static(escape_markup(T["admin.importHint"]), classes="dialog-body")
            with Horizontal(classes="dc-row"):
                yield Input(self.path, id="di-path")
                yield Button("…", id="browse", classes="small")
            yield Static(f"[$text-muted]{escape_markup(T['admin.importPathHint'])}[/]")
            if self.error:
                yield Static(f"[$error]{escape_markup(self.error)}[/]")
            with Horizontal(classes="dialog-buttons"):
                yield Button(T["admin.zipCancel"], id="cancel")
                yield Button(T["admin.importBtn"], id="ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#di-path", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        inp = self.query_one("#di-path", Input)
        if event.button.id == "browse":
            def took(p):
                if p:
                    inp.value = p
            self.app.push_screen(DirBrowser(self.client, inp.value.strip() or "/etc/nixos"), took)
        elif event.button.id == "ok":
            self.dismiss(inp.value.strip())
        else:
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def action_cancel(self) -> None:
        self.dismiss(None)


class FieldBox(VerticalScroll):
    """Fields column: Tab goes straight to the first field, not to the box."""
    can_focus = False


class KeyButton(Static):
    """F-key in the bottom bar: clickable, Tab skips it. A Static, not a
    Button - Button keeps one column of padding on each side (line-pad),
    which the bar cannot afford in a narrow window."""
    can_focus = False

    def __init__(self, action: str) -> None:
        super().__init__(id=f"key-{action}")
        self.action = action

    async def on_click(self) -> None:
        # run_action is a coroutine: without await the click did nothing
        # (Martin, 2026-12-25: F keys not clickable).
        await self.app.run_action(self.action)


class FileLine(Static):
    """The chosen file as one line; Enter or Space opens the picker."""
    can_focus = True
    BINDINGS = [Binding("enter", "open", T["term.pickFile"]),
                Binding("space", "open", T["term.pickFile"], show=False)]

    def action_open(self) -> None:
        self.app.open_picker()


class FilePicker(Tree):
    """The file tree inside the file box, shown while choosing."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"]),
                Binding("right", "expand", show=False),
                Binding("left", "collapse", show=False),
                Binding("m", "menu", show=False)]

    def action_close(self) -> None:
        self.app.close_picker()

    def action_menu(self) -> None:
        entry = getattr(self.cursor_node, "nico_entry", None)
        if entry is not None:
            self.app.run_worker(self.app._entry_menu(entry))

    async def _on_click(self, event) -> None:
        """The right button opens the entry's menu, as in the web's tree."""
        if event.button != 3:
            return                      # Tree's own handler runs next
        event.prevent_default()
        event.stop()
        line = event.style.meta.get("line")
        if line is not None and line >= 0:
            self.cursor_line = line
            self.action_menu()

    def action_expand(self) -> None:
        node = self.cursor_node
        if node and node.allow_expand:
            node.expand()

    def action_collapse(self) -> None:
        node = self.cursor_node
        if node is None:
            return
        if node.allow_expand and node.is_expanded:
            node.collapse()
        elif node.parent:
            self.move_cursor(node.parent)


# ── Menus behind F1, F4, F5 (as the header menus of the web interface) ───────
MENUS = {
    # The web's order; E-Mail, Fehler melden and Discussions are left out on
    # purpose (Martin 2026-12-26: the terminal is the reduced variant for
    # the console). NiCo aktualisieren only for an installed NiCo (_help_items).
    "help": [("docs", T["header.helpDocs"]), ("keys", T["header.helpKeys"]),
             ("selfupdate", T["header.helpUpdate"]), ("about", T["header.helpAbout"]),
             ("lang", f"{_lang.FLAGS.get(LANG, '')} {LANG.upper()}  {LANG_TITLE}")],
    "nixos": [],                       # filled below, once T is read
    # The web's wrench menu (file tools) and its Tools icon (config
    # management) in one F key; which file tools show depends on the file.
    "tools": [],                       # filled below, once T is read
}


class MenuScreen(ModalScreen[str | None]):
    """A small menu opened above its F key; ↑/↓, Enter, Esc."""
    BINDINGS = [Binding("escape", "close", T["dialog.close"])]

    def __init__(self, name: str, x: int, lift: int, items=None, at: str | None = None) -> None:
        super().__init__()
        self.menu_name, self.x, self.lift, self.at = name, x, lift, at
        self.items = items if items is not None else MENUS[name]

    def compose(self) -> ComposeResult:
        yield OptionList(*[Option(label, id=oid, disabled=oid.startswith("!"))
                           for oid, label in self.items], id="menu")

    def on_mount(self) -> None:
        menu = self.query_one("#menu", OptionList)
        menu.styles.margin = (0, 0, self.lift, max(0, self.x))
        menu.highlighted = next((i for i, (o, _l) in enumerate(self.items) if o == self.at), 0)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    async def on_click(self, event) -> None:
        """A click beside the menu closes it; on an F key it then acts as
        that key (F4 on the open NixOS menu closes it, F5 switches)."""
        if self.query_one("#menu").region.contains(event.screen_x, event.screen_y):
            return
        base = self.app.screen_stack[0]
        try:
            widget, _ = base.get_widget_at(event.screen_x, event.screen_y)
        except Exception:
            widget = None
        if isinstance(widget, KeyButton):
            await self.app.run_action(widget.action)   # toggles or switches
        else:
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


# ── Settings, described as data (stage A starts here) ────────────────────────
# ui: where the entry shows - "both" (default), "web" or "terminal". Rule
# (Martin 2026-12-25): what changes what NiCo does shows in both; what only
# changes how one interface looks shows only there. One stored value.
# store: "machine" (settings.json, stays here) or "config" (config.json).
# Step 3 (2026-12-25): entries that already stand in nico/settings_spec.py
# come from there, with their texts from the language file - the same data
# the web interface builds its rows from. The others are still samples.
# Stage A step 1 (2026-12-25): these entries are real - read and saved
# through the NiCo server (client.py); the others are still samples.
ROOT = pathlib.Path(__file__).resolve().parents[2]
from .. import settings_spec  # noqa: E402
from ..optionlist import plain_description  # noqa: E402
from .. import userinput  # noqa: E402
from .client import ApiError  # noqa: E402

GUARD_STATES = ("dirty", "behind", "diverged", "error", "remote_no_upstream")  # _gitGuardNeedsDialog
MENUS["nixos"] = [("save", T["header.nixosSave"]), ("validate", T["header.nixosValidate"]),
                  ("dryrun", T["header.nixosDryRun"]), ("rebuild", T["header.nixosRebuild"]),
                  ("logs", T["header.nixosLogs"]), ("push", T["header.nixosGitPush"]),
                  ("pull", T["header.nixosGitPull"]),
                  ("!noremote", T["header.nixosGitNoRemote"]),
                  ("diff", T["header.nixosDiff"])]
MENUS["tools"] = [("reload", T["tools.reload"]), ("settype", T["tools.setType"]),
                  ("brixinsert", T["tools.brixInsert"]), ("brix", "Nix-Brix …"),
                  ("secfilter", T["sections.filterTitle"] + " …"),
                  ("configs", T["header.cfgMgr"]), ("search", T["csearch.title"]),
                  ("optsearch", T["osearch.title"]),
                  ("nicosearch", T["nsearch.title"])]
FIELDS.update({f[0]: f for sub in hm_sections("bash").values()
               for fields in sub.values() for f in fields})
FIELDS.update({f[0]: f for sub in fl_sections().values()
               for fields in sub.values() for f in fields})


def t_err(code) -> str:
    """An error code as the web says it (core.js tErr): the text from the
    language file, data behind the unit separator filled into {0}, {1}."""
    from rich.markup import escape
    if not code:
        return T["toast.error"]
    code = str(code)
    if not code.startswith("ERR_"):
        return escape(code)
    name, *params = code.split("\x1f")
    text = T.get(f"errors.{name}", name)
    for i, value in enumerate(params):
        text = text.replace("{%d}" % i, value)
    return escape(text)
GROUPS = {"nico": T["admin.settings.subtabNico"], "config": T["admin.settings.subtabConfig"],
          "tm": T["admin.tab.zeitmaschine"], "adm": T["admin.tab.administration"]}
GROUP_HINT = {GROUPS["nico"]: T["admin.settings.nicoHint"],
              GROUPS["config"]: T["admin.settings.configHint"]}


def spec_options(options) -> list[tuple[str, str]]:
    """The choices of a select in settings_spec.py as (label, value): a
    fixed list with language keys, or a named source as this interface
    fetches it (the web page asks /api/themes for the same list)."""
    if isinstance(options, list):
        return [(T[label], value) for value, label in options]
    if options == "themes":
        return [(n, n) for n in ["auto"] + sorted(
            p.parent.name for p in (ROOT / "nico/static/themes").glob("*/theme.toml"))]
    return []


def from_spec(key: str) -> tuple:
    e = settings_spec.BY_KEY[key]
    entry = dict(key=key, kind=e["kind"], default=e["default"], store=e["store"],
                 ui=e["ui"], label=T[e["label"]],
                 info=T[e["info"]] if e["info"] else "", shared=True,
                 show_if=e["show_if"])
    if e["options"]:
        entry["options"] = spec_options(e["options"])
    return (GROUPS[e["group"]], T[e["rubric"]], entry)


def own_row(key: str, group: str, rubric: str, label: str, info: str | None) -> tuple:
    """A row the settings screen builds itself (_row_<key>): more than one
    stored value, or a window behind it (step 4b)."""
    return (GROUPS[group], T[rubric], dict(key=key, kind="own", label=T[label],
                                            info=T[info] if info else ""))


_R = "admin.settings."
SETTINGS = [
    # group, rubric, entry - in the order of the web's settings tab.
    # from_spec: described in nico/settings_spec.py; own_row: built here.
    own_row("config_path", "nico", _R + "rubrikGeneral", "admin.settingsPathLabel", None),
    own_row("symlink", "nico", _R + "rubrikGeneral", "admin.adm.symlinkLabel", "admin.adm.symlinkInfo"),
    own_row("default_host", "nico", _R + "rubrikGeneral", _R + "defaultHost", _R + "defaultHostInfo"),
    from_spec("git_sync"),
    from_spec("git_status_only"),
    own_row("tray", "nico", _R + "rubrikGeneral", _R + "tray", _R + "trayInfo"),
    from_spec("theme"),
    from_spec("code_view_plain"),
    from_spec("show_flake_lock"),
    own_row("sections", "nico", _R + "rubrikAppearance", "admin.sections.rowLabel", "admin.sections.rowInfo"),
    from_spec("rebuild_terminal"),
    from_spec("prefetch_dry_run"),
    from_spec("rebuild_summary"),
    from_spec("read_net_channels"),
    from_spec("read_host_validator"),
    from_spec("read_host_hardware"),
    from_spec("read_host_generations"),
    from_spec("read_host_profile"),
    from_spec("read_host_options"),
    own_row("dirs", "config", _R + "rubrikDirs", _R + "rubrikDirs", None),
    from_spec("flake_update_on_rebuild"),
    own_row("auto_update", "config", _R + "rubrikRebuild", _R + "autoUpdateMode", _R + "autoUpdateModeInfo"),
    own_row("remote", "config", _R + "rubrikGit", "git.remoteLabel", "git.remoteInfo"),
    from_spec("push_after_save"),
    from_spec("push_after_rebuild"),
    from_spec("git_foreign_guard"),
    own_row("gitignore", "config", _R + "rubrikGit", "admin.gitignore.title", "admin.gitignore.hint"),
    own_row("foreign_cleanup", "config", _R + "rubrikGit", "git.foreign.cleanupLabel", "git.foreign.cleanupInfo"),
    own_row("large_cleanup", "config", _R + "rubrikGit", "git.large.label", "git.large.info"),
    from_spec("panel_default"),
    own_row("vrules", "config", _R + "rubrikEditor", "admin.validation.rowLabel", "admin.validation.hint"),
    own_row("generations", "tm", "tm.sideSystem", "generations.title", "generations.hint"),
    own_row("tmdiff", "tm", "tm.sideConfig", "diff.title", "diff.hint"),
    own_row("checkpoints", "tm", "tm.sideConfig", "admin.gitLogTitle", "admin.gitHint"),
    own_row("zip", "adm", "admin.adm.transferTitle", "admin.adm.zipExportLabel", "admin.adm.zipInfo"),
    own_row("dirimport", "adm", "admin.adm.transferTitle", "admin.adm.dirImportLabel", "admin.importHint"),
    own_row("gitimport", "adm", "admin.adm.transferTitle", "admin.adm.gitImportLabel", "import.srcGitInfo"),
    own_row("move", "adm", "admin.adm.transferTitle", "admin.adm.moveLabel", "admin.adm.moveInfo"),
    own_row("appsettings", "adm", "admin.adm.settingsTitle", "admin.adm.settingsLabel",
            "admin.adm.settingsInfo"),
    own_row("detach", "adm", "admin.detachTitle", "admin.detachBtn", "admin.adm.detachInfo"),
]
# Named behaviour of settings_spec.py here: before_on "check_write" and
# show_if are kept; before "save_open" and after "reload_tree" /
# "reload_editor" have nothing to do yet - NiCo Terminal has no real file
# tree or editor so far (panel, step 5); "reload" is the web page's only.
# Changing one of these keys shows the rubric again (show_if follows).
SHOW_IF_KEYS = {"git_sync"}
UI = "terminal"   # this interface


def shown_here(entry: dict) -> bool:
    return entry.get("ui", "both") in ("both", UI)


class SettingsScreen(Screen):
    """F6: the web's settings area as a whole screen - tree left (tabs and
    rubrics), entries right. Rows of settings_spec.py are built from it;
    the others (own_row) by a _row_<key> method each, with their windows
    in _act_<key>."""
    BINDINGS = [Binding("escape", "back", T["import.manualBack"]),
                Binding("f6", "back", T["import.manualBack"], priority=True)]

    def __init__(self, values: dict, client=None, at: tuple | None = None) -> None:
        super().__init__()
        self.at = at                  # (group, rubric, key) to open at (In NiCo suchen)
        self.values = values          # shared with the app: one stored value
        self.client = client          # None: sample values only (tests, demo)
        self.rubric: tuple | None = None   # (group, rubric) shown right now
        self.remote: bool | None = None    # show_if "has_remote", per rubric
        self.git: dict | None = None       # /api/git/remote-status, per rubric
        self.cache: dict = {}              # answers a row needs again on change

    def compose(self) -> ComposeResult:
        yield Static(f"[b {LOGO}]▌NiCo[/] [b]{escape_markup(T['admin.tab.einstellungen'])}[/]   "
                     f"[$text-muted]{T['term.escBack']}[/]", id="title")
        with Horizontal(id="body"):
            tree: Tree[str] = Tree("", id="set-tree")
            tree.show_root = False
            tree.border_title = T["admin.tab.einstellungen"]
            groups: dict[str, object] = {}
            for group, rubric, entry in SETTINGS:
                if rubric is None:
                    tree.root.add_leaf(group, data=(group, None))
                    continue
                if group not in groups:
                    groups[group] = tree.root.add(group, data=None, expand=True)
                node = groups[group]
                if not any(c.data == (group, rubric) for c in node.children):
                    node.add_leaf(rubric, data=(group, rubric))
            yield tree
            box = FieldBox(Static(T["term.pickRubric"], classes="placeholder"),
                           id="set-fields")
            box.border_title = T["term.rubric"]
            yield box
        yield Static("ⓘ", id="info")

    def on_mount(self) -> None:
        tree = self.query_one("#set-tree", Tree)
        tree.cursor_line = 1
        tree.focus()
        if self.at:
            self.call_after_refresh(self._open_at, *self.at)

    async def _open_at(self, group: str, rubric: str, key: str) -> None:
        tree = self.query_one("#set-tree", Tree)
        node = next(n for g in tree.root.children for n in [g, *g.children]
                    if n.data == (group, rubric))
        tree.move_cursor(node)
        self.rubric = (group, rubric)
        self._load_real(group, rubric)
        await self._show_rubric(group, rubric, at=key)

    async def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if not event.node.data:
            return
        group, rubric = event.node.data
        self.rubric = (group, rubric)
        self._load_real(group, rubric)
        await self._show_rubric(group, rubric)

    def _get(self, path: str) -> dict:
        return self.client.request("GET", path) if self.client is not None else {}

    def _git_state(self) -> dict:
        if self.git is None:
            self.git = self._get("/api/git/remote-status")
        return self.git

    def _visible(self, e: dict) -> bool:
        """show_if of settings_spec.py, named once here."""
        cond = e.get("show_if")
        if cond == "git_sync_off":
            return not self.values.get("git_sync", True)
        if cond == "has_remote":
            if self.remote is None:
                g = self._git_state()
                self.remote = bool(g.get("has_git") and g.get("has_remote"))
            return self.remote
        return True

    def _own(self) -> bool:
        return getattr(self.app, "status", {}).get("own_config") is not False

    async def _show_rubric(self, group: str, rubric: str | None, focus: str | None = None,
                           at: str | None = None) -> None:
        box = self.query_one("#set-fields", FieldBox)
        await box.remove_children()
        box.border_title = rubric or group
        box.border_subtitle = GROUP_HINT.get(group, "")
        self.remote = self.git = None
        entries = [e for g, r, e in SETTINGS if g == group and r == rubric]
        widgets: list = []
        at_row = None                   # where the row of entry `at` begins
        for e in entries:
            if not shown_here(e) or not self._visible(e):
                continue
            if e["key"] == at:
                at_row = len(widgets)
            if e["kind"] == "own":
                if self.client is not None:
                    widgets.extend(getattr(self, f"_row_{e['key']}")(e))
                continue
            if e["kind"] == "action":
                w = Button(e["button"], id=f"s-{e['key']}")
                label = f"{e['label']}" + (f"  [$text-muted]{e['value']}[/]"
                                           if e.get("value") else "")
            elif e["kind"] == "switch":
                w = Switch(value=bool(self.values[e["key"]]), id=f"s-{e['key']}")
                label = e["label"]
            elif e["kind"] == "select":
                opts = e["options"]
                value = self.values[e["key"]]
                if value not in [v for _l, v in opts]:
                    value = opts[0][1]   # like the web page: unknown keeps the first
                w = Select(opts, value=value, allow_blank=False, id=f"s-{e['key']}")
                label = e["label"]
            else:
                w = Input(value=str(self.values[e["key"]]), id=f"s-{e['key']}")
                label = e["label"]
            widgets.append(Horizontal(Label(label, classes="set-label"), w,
                                      classes="field-row"))
        await box.mount_all(widgets)
        target = box.query(f"#{focus}").first(None) if focus else None
        if at_row is not None and at_row < len(widgets):
            row = widgets[at_row]
            target = row if row.focusable else next((w for w in row.query("*") if w.focusable), None)
            row.scroll_visible(animate=False)
        elif at:                        # hidden by the setting before it
            self.app.notify(tr("nsearch.depends", next(e["label"] for e in entries if e["key"] == at)))
        first = target or box.query("Input, Select, Switch, Button, OptionList").first(None)
        if first is not None:
            first.focus()

    async def _again(self, focus: str | None = None) -> None:
        if self.rubric:
            await self._show_rubric(*self.rubric, focus=focus)

    # ── Rows built here (admin.js _loadAdminSettings and friends)
    @staticmethod
    def _line(label: str, value: str = "", *buttons, wid: str | None = None):
        """A row: label and value, or label and buttons with the value on
        a line of its own below (a path does not fit beside two buttons)."""
        if not buttons:
            return Horizontal(Label(label, classes="set-label"), Static(value, classes="set-value"),
                              classes="field-row", id=wid)
        row = Horizontal(Label(label, classes="set-label-flex"), *buttons, classes="field-row", id=wid)
        if not value:
            return row
        return Vertical(row, Static(value, classes="set-note"), classes="set-block")

    def _row_config_path(self, e: dict) -> list:
        d = self._get("/api/settings/dir").get("dir") or ""
        self.cache["dir"] = d
        return [self._line(escape_markup(e["label"]), escape_markup(d),
                           Button(T["admin.settingsChangeBtn"], id="a-config_path"))]

    def _row_symlink(self, e: dict) -> list:
        if not self._own():
            return [self._line(escape_markup(e["label"]),
                               f"[$text-muted]{t_err('ERR_NOT_OWN_CONFIG')}[/]")]
        d = self._get("/api/symlink/status")
        self.cache["symlink"] = d
        st, btns = d.get("status"), []
        if st == "symlink" and d.get("points_to_nico"):
            text = f"[$success]✓[/] {escape_markup(tr('admin.symlinkActive', d.get('target') or ''))}"
        elif st == "symlink":
            text = f"[$warning]⚠[/] {escape_markup(tr('admin.symlinkOther', d.get('target') or ''))}"
            btns.append(Button(T["admin.symlinkRetarget"], id="a-symlink-retarget"))
        elif st == "dir":
            text = escape_markup(T["admin.symlinkIsDir"])
            btns.append(Button(T["admin.symlinkCreate"], id="a-symlink-create"))
        elif st == "missing":
            text = escape_markup(T["admin.symlinkMissing"])
        else:
            text = ""
        if st == "symlink" and d.get("has_backup"):
            btns.append(Button(T["admin.adm.symlinkRemoveBtn"], id="a-symlink-remove", variant="error"))
        return [self._line(escape_markup(e["label"]), text, *btns) if btns else
                self._line(escape_markup(e["label"]), text)]

    def _row_default_host(self, e: dict) -> list:
        hi = self._get("/api/flake/hosts")
        hosts = [h["name"] if isinstance(h, dict) else h for h in hi.get("hosts") or []]
        if not hi.get("flake_mode") or not hosts:
            return []
        saved = self._get("/api/rebuild/default-host").get("default_host") or ""
        opts = [(T["admin.settings.defaultHostNone"], "")] + [(h, h) for h in hosts]
        self.cache["default_host"] = saved
        return [Horizontal(Label(escape_markup(e["label"]), classes="set-label"),
                           Select(opts, value=saved if saved in hosts else "", allow_blank=False,
                                  id="a-default_host"), classes="field-row")]

    def _row_tray(self, e: dict) -> list:
        d = self._get("/api/tray")
        on = bool(d.get("autostart") if d.get("can_autostart") else d.get("running"))
        self.cache["tray"] = on
        out = [Horizontal(Label(escape_markup(e["label"]), classes="set-label"),
                          Switch(value=on, id="a-tray"), classes="field-row")]
        if not d.get("can_autostart"):
            out.append(Static(f"[$text-muted]{escape_markup(T['admin.settings.trayNoAutostart'])}[/]",
                              classes="set-note"))
        return out

    def _row_sections(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.sections.settingsBtn"], id="a-sections"))]

    def _row_dirs(self, e: dict) -> list:
        conf = self._get("/api/config/settings")
        self.cache["dirs"] = {k: conf.get(k) or d for k, _l, d in DIR_FIELDS}
        rows = [self._line(escape_markup(T[label]), escape_markup(self.cache["dirs"][k]),
                           wid=f"row-dir-{k}")
                for k, label, _d in DIR_FIELDS]
        rows.append(self._line("", "", Button(T["admin.settingsChangeBtn"], id="a-dirs")))
        return rows

    def _row_auto_update(self, e: dict) -> list:
        d = self._get("/api/autoupgrade/mode")
        mode = d.get("mode") or "click"
        self.cache["auto_update"] = mode
        sel = Select([(T["admin.settings.autoUpdateClick"], "click"),
                      (T["admin.settings.autoUpdateAsk"], "ask"),
                      (T["admin.settings.autoUpdateAuto"], "auto")],
                     value=mode, allow_blank=False, id="a-auto_update", disabled=not self._own())
        if not self._own():
            sel.tooltip = t_err("ERR_NOT_OWN_CONFIG")
        return [Horizontal(Label(escape_markup(tr("admin.settings.autoUpdateMode", d.get("host") or "?")),
                                 classes="set-label"), sel, classes="field-row")]

    def _row_remote(self, e: dict) -> list:
        g = self._git_state()
        if not g.get("has_git"):
            return [self._line(escape_markup(T["git.settingsNoGit"]), "",
                               Button(T["git.remoteSetupBtn"], id="a-remote-init"))]
        return [self._line(escape_markup(e["label"]),
                           escape_markup(g.get("remote_url") or T["git.remoteNone"]),
                           Button(T["git.remoteSetupBtn"], id="a-remote"))]

    def _row_gitignore(self, e: dict) -> list:
        d = self._get("/api/git/gitignore")
        self.cache["gitignore"] = bool(d.get("exists"))
        return [self._line(escape_markup(e["label"]), "", Button(
            T["admin.gitignore.editBtn" if d.get("exists") else "admin.gitignore.createShortBtn"],
            id="a-gitignore"))]

    def _row_foreign_cleanup(self, e: dict) -> list:
        if not self._git_state().get("has_git"):
            return []
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["git.upkeep.check"], id="a-foreign_cleanup"))]

    def _row_large_cleanup(self, e: dict) -> list:
        if not self._git_state().get("has_git"):
            return []
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["git.upkeep.check"], id="a-large_cleanup"))]

    def _row_vrules(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.sections.settingsBtn"], id="a-vrules"))]

    # ── What the buttons of those rows do
    async def _act_config_path(self, sub: str) -> None:
        """admin.js _changeConfigPathFlow."""
        current = self.cache.get("dir") or ""
        await self._config_path_steps(current, current)

    async def _config_path_steps(self, path: str, unchanged_from: str | None) -> bool:
        """admin.js _configPathSteps: True when saved (the session starts
        again), False on Cancel."""
        app, c = self.app, self.client
        error, start = "", path
        norm = lambda p: str(p or "").strip().rstrip("/")   # noqa: E731
        while True:
            path = await app._ask(PathChange(path, error))
            if path is None:
                return False
            if not path:
                path, error = start, T["setup.errNoDir"]
                continue
            if unchanged_from is not None and norm(path) == norm(unchanged_from):
                return False
            if not await app._may_leave():
                return False
            d = c.request("POST", "/api/setup", {"nixos_config_dir": path})
            if d.get("needs_confirmation"):
                if not await app._ask(Dialog(T["admin.settingsChangeTitle"],
                                             escape_markup(f"{T['setup.confirmPrefix']} {d.get('path')} "
                                                           f"{T['setup.confirmSuffix']}"),
                                             ok=T["dialog.ok"], cancel=T["admin.settingsCancelBtn"])):
                    error = ""
                    continue
                d = c.request("POST", "/api/setup", {"nixos_config_dir": path, "create_if_missing": True})
            if d.get("error"):
                error = t_err(d["error"])
                continue
            app.notify(T["toast.saved"])
            await app._reload_session()
            return True

    async def _act_symlink(self, sub: str) -> None:
        """admin.js doAdminSymlink / retargetSymlink / doAdminSymlinkRemove."""
        app, c, d = self.app, self.client, self.cache.get("symlink") or {}
        title = T["admin.adm.symlinkLabel"]
        if sub == "retarget":
            if not await app._ask(Dialog(title, escape_markup(tr("symlink.retargetConfirm", d.get("target") or "",
                                                                 d.get("nico_dir") or "")),
                                         ok=T["admin.symlinkRetarget"])):
                return
            nonce = await app._sudo_nonce()
            if nonce is None:
                return
            r = c.request("POST", "/api/symlink/retarget", {"sudo_nonce": nonce})
            ok = tr("symlink.retargeted", r.get("target") or d.get("nico_dir") or "")
        elif sub == "create":
            nonce = await app._sudo_nonce()
            if nonce is None:
                return
            r = c.request("POST", "/api/symlink/create", {"copy_files": False, "sudo_nonce": nonce})
            ok = tr("admin.symlinkCreated", "/etc/nixos.bak")
        else:
            if not await app._ask(Dialog(title, escape_markup(T["admin.adm.symlinkRemoveConfirm"]),
                                         ok=T["admin.adm.symlinkRemoveBtn"])):
                return
            nonce = await app._sudo_nonce()
            if nonce is None:
                return
            r = c.request("POST", "/api/symlink/remove", {"sudo_nonce": nonce})
            ok = T["admin.symlinkRemoved"]
        if r.get("error"):
            self._say(f"[$error]✗[/] {t_err(r['error'])}")
        else:
            app.notify(ok)
        await self._again()

    async def _act_sections(self, sub: str) -> None:
        app = self.app
        hidden = self._get("/api/app/settings").get("hidden_sections") or []
        new = await app._ask(SectionsSettings(hidden, app._sec_label))
        if new is None:
            return
        r = self.client.request("PATCH", "/api/app/settings", {"hidden_sections": new})
        if r.get("error"):
            app.notify(t_err(r["error"]), severity="error")
        else:
            app.notify(T["admin.sections.saved"])
            if app.sec_cfg is not None:
                app.sec_cfg["hidden"] = new
            app._apply_section_filter()

    async def _act_dirs(self, sub: str) -> None:
        app, values, error = self.app, dict(self.cache.get("dirs") or {}), ""
        base = self._get("/api/settings/dir").get("dir") or ""
        while True:
            patch = await app._ask(DirsChange(self.client, base, values, error))
            if patch is None:
                return
            values = patch
            r = self.client.request("PATCH", "/api/config/settings", patch)
            if r.get("error"):
                error = t_err(r["error"])
                continue
            app.hosts_dir = patch["hosts_dir"]
            app.notify(T["admin.settings.saved"])
            await self._again("a-dirs")
            return

    async def _act_remote(self, sub: str) -> None:
        """admin.js _remoteFlow; "init": git.js _doGitInit."""
        app, c = self.app, self.client
        if sub == "init":
            d = c.request("POST", "/api/git/init")
            if d.get("success"):
                app.notify(T["git.initSuccess"])
            else:
                app.notify(t_err(d.get("message")) if d.get("message") else T["git.initError"],
                           severity="error")
            await self._again()
            return
        rs = self._git_state()
        url, error, failed = rs.get("remote_url") or "", "", False
        while True:
            v = await app._ask(RemoteSetup(url, bool(rs.get("remote_url")), error, failed))
            if v is None:
                return
            if v == "@":
                error, failed = T["git.setRemoteUserAt"], False
                continue
            how, url = v.split(":", 1)
            if not url:
                error = T["git.remoteMissing"]
                continue
            d = await app._busy(T["git.setRemoteTitle"],
                                T["git.setRemoteSaving" if how == "force" else "git.setRemoteChecking"],
                                c.request, "POST", "/api/git/set-remote",
                                {"url": url, "force": how == "force"}, timeout=120)
            if d.get("check_failed"):
                why = T[PUSH_ERR_MSGS.get(d.get("error_code"), "git.pushErr.UNKNOWN")]
                error, failed = tr("git.setRemoteCheckFailed", why), True
                continue
            if not d.get("success"):
                error = T["git.setRemoteError"]
                continue
            app.notify(T["git.setRemoteSavedRestart"])
            await self._again("a-remote")
            return

    async def _act_gitignore(self, sub: str) -> None:
        """git.js _gitignoreFlow."""
        app, c = self.app, self.client
        post = lambda body=None: c.request("POST", "/api/git/create-gitignore", body)  # noqa: E731
        if not self.cache.get("gitignore"):
            d = post()
            if d.get("success"):
                app.notify(T["admin.gitignore.created"])
            else:
                app.notify(t_err(d.get("message")) if d.get("message") else T["toast.error"],
                           severity="error")
            await self._again("a-gitignore")
            return
        text, error = self._get("/api/git/gitignore").get("content") or "", ""
        while True:
            v = await app._ask(GitignoreEdit(text, error))
            if v is None:
                return
            how, text = v
            error = ""
            d = post({"content": text})
            if how == "add" and d.get("success"):
                d = post()
            if not d.get("success"):
                error = t_err(d.get("message")) if d.get("message") else T["toast.error"]
                continue
            if how == "add":
                text = self._get("/api/git/gitignore").get("content") or text
                app.notify(T["admin.gitignore.added"])
                continue
            app.notify(T["admin.gitignore.saved"])
            return

    async def _act_foreign_cleanup(self, sub: str) -> None:
        await self.app._foreign_cleanup()

    async def _act_large_cleanup(self, sub: str) -> None:
        await self.app._large_files()

    async def _act_vrules(self, sub: str) -> None:
        app = self.app
        rules = self._get("/api/validate/rules")
        rules = rules if isinstance(rules, list) else []
        flake = bool(self._get("/api/flake/hosts").get("flake_mode"))
        enabled = self._get("/api/config/settings").get("validation_rules") or {}
        out = await app._ask(ValidationRules(rules, enabled, flake))
        if out is None:
            return
        r = self.client.request("PATCH", "/api/config/settings", {"validation_rules": out})
        if r.get("error"):
            app.notify(t_err(r["error"]), severity="error")
        else:
            app.notify(T["admin.validation.saved"])

    # ── Time machine (index.html Tab 3, git.js)
    def _row_generations(self, e: dict) -> list:
        """git.js loadGenerations: one row per system state, a box with
        exactly one state at its end."""
        head = Static(f"[b]{escape_markup(e['label'])}[/b]", classes="set-head")
        d = self._get("/api/generations")
        if d.get("error") and "allowed" not in d:
            return [head, Static(escape_markup(T["toast.error"]))]
        if not d.get("allowed"):
            return [head, Static(escape_markup(T["generations.off"]), classes="set-note"),
                    Horizontal(Button(T["hostRead.once"], id="a-generations-once"),
                               Button(T["hostRead.release"], id="a-generations-always"),
                               classes="set-buttons")]
        gens = d.get("generations") or []
        retry = d.get("retry") or None
        self.cache["gens"], self.cache["retry"] = gens, retry
        if not gens:
            return [head, Static(escape_markup(T["generations.empty"]))]
        rows = [head]
        chosen = next((g["number"] for g in gens if g.get("default")), None)
        self.cache["gen_chosen"] = chosen
        for g in gens:
            what = " · ".join(x for x in (g.get("nixos_version") and f"NixOS {g['nixos_version']}",
                                          g.get("kernel") and f"Linux {g['kernel']}") if x)
            n = g["number"]
            if g.get("running") and g.get("default"):
                state = Static(f"[$success]{escape_markup(T['generations.stateRunning'])}[/]", classes="gen-state")
            elif g.get("running"):
                state = Button(T["generations.stateRunning"], id=f"a-generations-back{n}", variant="success")
                state.tooltip = T["generations.backTitle"]
            elif g.get("default") and retry and retry.get("number") == n:
                state = Button(T["generations.retryBtn"], id=f"a-generations-retry{n}", variant="warning")
                state.tooltip = T["generations.retryTitle"]
            elif g.get("default"):
                state = Static(f"[$warning]{escape_markup(T['generations.stateNext'])}[/]", classes="gen-state")
            else:
                state = Button(T["generations.useBtn"], id=f"a-generations-use{n}", variant="error")
            rows.append(Horizontal(Label(f"[b]#{n}[/b]  {escape_markup(what)}  [$text-muted]"
                                         f"{escape_markup(g.get('date') or '')}[/]", classes="set-label-flex"),
                                   state, classes="field-row"))
        return rows

    async def _act_generations(self, sub: str) -> None:
        app, c = self.app, self.client
        if sub in ("once", "always"):
            if sub == "once":
                c.read_once.add("read_host_generations")
            else:
                try:
                    c.save_setting("machine", "read_host_generations", True)
                except ApiError:
                    app.notify(T["toast.error"], severity="error")
                    return
            await self._again()
            return
        m = re.fullmatch(r"(use|back|retry)(\d+)", sub)
        if not m:
            return
        how, n = m[1], int(m[2])
        if how == "back":
            if not await app._ask(Dialog(T["generations.title"], escape_markup(tr(
                    "generations.backConfirm", n, self.cache.get("gen_chosen") or "?")))):
                return
            await self._gen_switch(n, "boot")
        elif how == "retry":
            await self._gen_switch(n, (self.cache.get("retry") or {}).get("mode") or "switch",
                                   activate_only=True)
        else:
            mode = await app._ask(Choice(tr("generations.useTitle", n), escape_markup(T["generations.useInfo"]),
                                         [("", T["unsaved.cancel"]), ("boot", T["generations.modeBoot"]),
                                          ("switch", T["generations.modeSwitch"])]))
            if mode:
                await self._gen_switch(n, mode)

    async def _gen_switch(self, number: int, mode: str, activate_only: bool = False) -> None:
        """git.js _startGenerationSwitch: in the rebuild window; then back to
        this list (closeRebuild, _returnToGenerations)."""
        app, c = self.app, self.client
        nonce = await app._sudo_nonce()
        if nonce is None:
            return
        d = c.request("POST", "/api/generations/switch",
                      {"number": number, "mode": mode, "sudo_nonce": nonce, "activate_only": activate_only})
        if not d.get("success"):
            if await app._handle_busy(d.get("error")):
                return
            app.notify(t_err(d.get("error")) or T["toast.error"], severity="error")
            return
        rubric = self.rubric
        await app._close(self)
        await app._attach_rebuild()
        scr = SettingsScreen(self.values, c)
        app.push_screen(scr)
        app.call_after_refresh(lambda: scr.run_worker(scr._open_rubric(*rubric)))

    async def _open_rubric(self, group: str, rubric: str) -> None:
        tree = self.query_one("#set-tree", Tree)

        def walk(n):
            yield n
            for ch in n.children:
                yield from walk(ch)
        node = next((n for n in walk(tree.root) if n.data == (group, rubric)), None)
        if node is not None:
            tree.select_node(node)
            tree.move_cursor(node)

    def _git_log(self, more: bool = False) -> dict:
        commits = self.cache.get("log") or []
        if more or not commits:
            d = self._get(f"/api/git/log?skip={len(commits) if more else 0}")
            if d.get("error") and not d.get("commits"):
                return {"error": True}
            commits = (commits if more else []) + (d.get("commits") or [])
            self.cache["log"], self.cache["log_more"] = commits, bool(d.get("more"))
        return {"commits": commits, "more": self.cache.get("log_more")}

    @staticmethod
    def _log_date(date: str) -> str:
        """git.js _gitLogDate: "2026-04-03 14:23:11 +0200" → "2026-04-03 14:23"."""
        p = (date or "").split(" ")
        return f"{p[0]} {p[1][:5]}" if len(p) >= 2 else date

    def _row_tmdiff(self, e: dict) -> list:
        self.cache.pop("log", None)
        st = self._get("/api/git/status")
        self.cache["gitst"] = st
        if not (st.get("git_installed") and st.get("has_git")):
            return []
        return self._diff_rows(e, self._git_log().get("commits") or [])

    def _diff_rows(self, e: dict, commits: list) -> list:
        if not commits:
            return []
        opts = [(f"{c['hash'][:7]}  {self._log_date(c.get('date'))}  {c.get('message', '')[:40]}", c["hash"])
                for c in commits]
        return [Static(f"[b]{escape_markup(e['label'])}[/b]", classes="set-head"),
                Horizontal(Label(T["diff.from"], classes="tm-l"),
                           Select(opts, value=opts[1][1] if len(opts) > 1 else opts[0][1], allow_blank=False,
                                  id="tm-from"), classes="field-row"),
                Horizontal(Label(T["diff.to"], classes="tm-l"),
                           Select([("HEAD", "HEAD")] + opts, value="HEAD", allow_blank=False, id="tm-to"),
                           Button(T["diff.show"], id="a-tmdiff"), classes="field-row")]

    async def _act_tmdiff(self, sub: str) -> None:
        """ui.js diff-show-btn → openDiff."""
        f = self.query_one("#tm-from", Select).value
        t = self.query_one("#tm-to", Select).value or "HEAD"
        d = self.client.request("GET", f"/api/git/diff?from={urllib.parse.quote(f)}&to={urllib.parse.quote(t)}")
        if d.get("error"):
            self.app.notify(t_err(d["error"]), severity="error")
            return
        label = f"{f[:7]} → {'HEAD' if t == 'HEAD' else t[:7]}"
        await self.app._ask(MarkupViewer(label, diff_text(d, T["diff.noChanges"])))

    def _row_checkpoints(self, e: dict) -> list:
        """git.js loadAdminGitLog / _updateGitStatusLabel."""
        head = Static(f"[b]{escape_markup(e['label'])}[/b]", classes="set-head")
        st = self.cache.get("gitst") or self._get("/api/git/status")
        if not st.get("git_installed"):
            return [head, Static(escape_markup(T["git.notInstalled"]), classes="set-note")]
        if not st.get("has_git"):
            return [head, self._line(escape_markup(T["git.noRepo"]), "",
                                     Button(T["admin.gitInitBtn"], id="a-checkpoints-init"))]
        d = self._git_log()
        if d.get("error"):
            return [head, Static(escape_markup(T["admin.gitError"]))]
        commits = d.get("commits") or []
        if not commits:
            return [head, Static(escape_markup(T["admin.noCommits"]))]
        rows = [head]
        for i, c in enumerate(commits):
            b = Button(T["admin.rollbackBtn"], id=f"a-checkpoints-r{i}")
            b.tooltip = T["admin.rollbackBtnTitle"]
            rows.append(Horizontal(Label(f"[b]{escape_markup(c['hash'][:7])}[/b]  {escape_markup(c.get('message', ''))}"
                                         f"  [$text-muted]{escape_markup(self._log_date(c.get('date')))}[/]",
                                         classes="set-label-flex"), b, classes="field-row"))
        if d.get("more"):
            rows.append(Horizontal(Button(T["admin.gitLogMore"], id="a-checkpoints-more"), classes="set-buttons"))
        return rows

    async def _act_checkpoints(self, sub: str) -> None:
        app, c = self.app, self.client
        if sub == "init":
            d = c.request("POST", "/api/git/init")
            if d.get("success"):
                app.notify(T["git.initSuccess"])
            else:
                app.notify(t_err(d.get("message")) if d.get("message") else T["git.initError"],
                           severity="error")
            await self._again()
            return
        if sub == "more":
            n = len(self.cache.get("log") or [])
            self._git_log(more=True)
            box = self.query_one("#set-fields", FieldBox)
            await box.remove_children()
            widgets = []
            for _g, _r, e in SETTINGS:
                if (_g, _r) == self.rubric:
                    widgets.extend(getattr(self, f"_row_{e['key']}")(e) if e["key"] != "tmdiff"
                                   else self._tmdiff_keep(e))
            await box.mount_all(widgets)
            target = box.query(f"#a-checkpoints-r{n}").first(None)
            if target is not None:
                target.focus()
            return
        commits = self.cache.get("log") or []
        i = int(sub[1:])
        cm = commits[i]
        date = self._log_date(cm.get("date"))
        if not await app._ask(Dialog(T["git.rollbackConfirm"],
                                     escape_markup(f"{cm['hash'][:7]}  {date}\n{cm.get('message', '')}\n\n"
                                                   + T["git.rollbackDetail"]),
                                     ok=T["admin.rollbackBtn"])):
            return
        d = c.request("POST", "/api/git/rollback", {"hash": cm["hash"]})
        if d.get("success"):
            app.notify(t_err(d["message"]) if d.get("message") else T["git.rollbackSuccess"])
            await app._close(self)
            app._load_config()
            await app._hardware(d.get("hardware"))
        else:
            app.notify(t_err(d["message"]) if d.get("message") else T["git.rollbackError"], severity="error")

    def _tmdiff_keep(self, e: dict) -> list:
        """The diff rows again without reloading the list (Mehr laden adds
        to the selects, like the web)."""
        return self._diff_rows(e, self.cache.get("log") or [])

    # ── Administration (index.html Tab 2, save.js, admin.js)
    def _row_zip(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.adm.exportBtn"], id="a-zip-export"),
                           Button(T["admin.adm.importBtn"], id="a-zip-import", variant="error"))]

    def _row_dirimport(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.adm.importBtn"], id="a-dirimport", variant="error"))]

    def _row_gitimport(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.adm.importBtn"], id="a-gitimport", variant="error"))]

    def _row_move(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.adm.moveBtn"], id="a-move"))]

    def _row_appsettings(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.adm.exportBtn"], id="a-appsettings-export"),
                           Button(T["admin.adm.importBtn"], id="a-appsettings-import", variant="error"))]

    def _row_detach(self, e: dict) -> list:
        return [self._line(escape_markup(e["label"]), "",
                           Button(T["admin.adm.detachAction"], id="a-detach", variant="error"))]

    async def _save_download(self, path: str) -> None:
        """The browser's download: a folder to save in, then the file
        under the name the server gives (never over an existing one)."""
        app = self.app
        start = pathlib.Path.home() / "Downloads"
        folder = await app._ask(DirBrowser(self.client, str(start if start.is_dir() else pathlib.Path.home()),
                                           ok=T["dirbrowser.select"]))
        if not folder:
            return
        status, headers, raw = await app._busy(T["admin.adm.exportBtn"], "…", self.client.download, path)
        if status != 200:
            app.notify(T["toast.error"], severity="error")
            return
        m = re.search(r'filename="?([^";]+)"?', headers.get("Content-Disposition") or "")
        name = pathlib.Path(m[1] if m else "nico-export.zip").name
        target = pathlib.Path(folder) / name
        n = 1
        while target.exists():
            target = pathlib.Path(folder) / f"{pathlib.Path(name).stem} ({n}){pathlib.Path(name).suffix}"
            n += 1
        try:
            # The browser's download, written where the user chose.
            from .. import atomic
            atomic.write_bytes(target, raw)
        except OSError:
            app.notify(T["toast.error"], severity="error")
            return
        app.notify(f"{T['toast.saved']} {target}")
        try:
            skipped = json.loads(headers.get("X-NiCo-Skipped-Links") or "[]")
        except ValueError:
            skipped = []
        if skipped:
            app.notify(tr("export.skippedLinks", ", ".join(skipped)), severity="warning")

    async def _act_zip(self, sub: str) -> None:
        """save.js exportZip / _zipImportFlow."""
        app = self.app
        if sub == "import":
            if await app._import_zip():
                app._after_admin_import()
            return
        if not await app._confirm_left_out("/api/config/left-out?all=1&move=0"):
            return
        ex = self._get("/api/export/extras")
        include: list = []
        if ex.get("extras"):
            include = await app._ask(ExportExtras(ex["extras"]))
            if include is None:
                return
        qs = "&".join("include=" + urllib.parse.quote(x) for x in include)
        await self._save_download("/api/export" + ("?" + qs if qs else ""))

    async def _act_dirimport(self, sub: str) -> None:
        if await self.app._admin_dir_import():
            self.app._after_admin_import()

    async def _act_gitimport(self, sub: str) -> None:
        if await self.app._import_git():
            self.app._after_admin_import()

    async def _act_appsettings(self, sub: str) -> None:
        """save.js exportAppSettings / _settingsImportFlow."""
        app = self.app
        title = T["admin.settingsImport"]
        if sub == "export":
            await self._save_download("/api/settings/app/export")
            return
        path = await app._ask(ZipPicker(self.client, str(pathlib.Path.home()), title, kind="json"))
        if not path:
            return
        try:
            raw = pathlib.Path(path).read_bytes()  # outside-config: user-picked source
            json.loads(raw.decode("utf-8"))
        except (OSError, ValueError):
            await app._flow_failed(title, T["admin.settingsImportErrJson"])
            return
        if not await app._ask(Dialog(title, escape_markup(T["admin.settingsImportConfirm"]),
                                     ok=T["admin.settingsImportYes"], cancel=T["admin.zipCancel"])):
            return
        r = await app._busy(title, "…", self.client.upload, "/api/settings/app/import",
                            pathlib.Path(path).name, raw, None, ctype="application/json")
        if r.get("error"):
            await app._flow_failed(title, t_err(r["error"]))
            return
        app.notify(T["admin.settingsImportSuccess"])
        await app._reload_session()

    async def _act_detach(self, sub: str) -> None:
        """save.js detachConfig."""
        app = self.app
        if not await app._ask(Dialog(T["admin.detachTitle"], escape_markup(T["admin.detachConfirm"]),
                                     ok=T["admin.adm.detachAction"])):
            return
        if not await app._confirm_left_out("/api/config/left-out?all=1&move=0"):
            return
        await app._save_all_open()      # best effort, as the web
        r = await app._busy(T["admin.detachTitle"], "…", self.client.request, "POST",
                            "/api/config/detach", None, timeout=300)
        if r.get("error"):
            app.notify(t_err(r["error"]), severity="error")
            return
        app.notify(tr("admin.detachSuccess", r.get("backup") or ""))
        await app._reload_session()

    async def _act_move(self, sub: str) -> None:
        """admin.js _moveConfigFlow / _afterMove."""
        app, c = self.app, self.client
        current = self._get("/api/app/settings").get("nixos_config_dir") or ""
        target, error = "", ""
        while True:
            target = await app._ask(MoveTarget(self.client, current, target, error))
            if target is None:
                return
            if not target:
                error = T["setup.errNoDir"]
                continue
            error = ""
            if not await app._ask(Dialog(T["admin.adm.moveTitle"],
                                         escape_markup(tr("admin.adm.moveConfirm", current, target)),
                                         ok=T["admin.adm.moveBtn"])):
                continue
            if not await app._confirm_left_out("/api/config/left-out?all=1&move=1"):
                continue
            if not await app._may_leave():
                return
            d = await app._busy(T["admin.adm.moveTitle"], T["admin.adm.moving"], c.request, "POST",
                                "/api/config/move", {"target": target}, timeout=600)
            if d.get("error"):
                error = t_err(d["error"])
                continue
            await self._after_move(d)
            return

    async def _after_move(self, data: dict) -> None:
        app, c = self.app, self.client
        error = "" if data.get("path_saved") else t_err("ERR_PATH_SAVE")
        while True:
            text = escape_markup(tr("admin.adm.moveDone", data.get("target") or ""))
            if data.get("source_left"):
                text += "\n\n" + escape_markup(tr("admin.adm.moveSourceLeft", data.get("old") or ""))
            if error:
                text += f"\n\n[$error]{escape_markup(error)}[/]"
            v = await app._ask(Choice(T["admin.adm.moveTitle"], text,
                                      [("fresh", T["admin.adm.moveFresh"]), ("other", T["admin.adm.moveOther"]),
                                       ("new", T["admin.adm.moveUseNew"])]))
            error = ""
            if v == "new":
                r = c.request("POST", "/api/config/path", {"path": data.get("target")})
                if r.get("error"):
                    error = t_err(r["error"])
                    continue
                if data.get("symlink_old"):
                    if await app._ask(Choice(T["admin.adm.moveTitle"], escape_markup(T["admin.adm.moveSymlink"]),
                                             [("cancel", T["admin.adm.moveLater"]),
                                              ("ok", T["admin.symlinkRetarget"])])) == "ok":
                        nonce = await app._sudo_nonce()
                        if nonce is not None:
                            rr = c.request("POST", "/api/symlink/retarget", {"sudo_nonce": nonce})
                            if rr.get("error"):
                                await app._flow_failed(T["admin.adm.moveTitle"], t_err(rr["error"]))
                app.notify(tr("admin.adm.moved", data.get("target") or ""))
                await app._reload_session()
                return
            if v == "other":
                if await self._config_path_steps(data.get("target") or "", None):
                    return
                continue
            if v == "fresh":
                if await app._ask(Choice(T["admin.adm.moveTitle"],
                                         escape_markup(tr("admin.adm.moveFreshInfo", data.get("target") or "")),
                                         [("back", T["admin.adm.moveBack"]),
                                          ("ok", T["admin.adm.moveFreshStart"])])) != "ok":
                    continue
                r = c.request("POST", "/api/config/path", {"path": ""})
                if r.get("error"):
                    error = t_err(r["error"])
                    continue
                await app._reload_session()
                return

    def _own_changed(self, wid: str, value) -> bool:
        """Switch/select of a row built here: saved through its route."""
        c = self.client
        if wid == "a-tray":
            if value == self.cache.get("tray"):
                return True
            r = c.request("POST", "/api/tray", {"on": value})
            key, path = "tray", None
        elif wid == "a-default_host":
            if value == self.cache.get("default_host"):
                return True
            r = c.request("PATCH", "/api/app/settings", {"default_host": value})
            key = "default_host"
        elif wid == "a-auto_update":
            if value == self.cache.get("auto_update"):
                return True
            r = c.request("POST", "/api/autoupgrade/mode", {"mode": value})
            key = "auto_update"
        else:
            return False
        if r.get("error"):
            w = self.query_one(f"#{wid}")
            with w.prevent(Switch.Changed, Select.Changed):
                w.value = self.cache.get(key)
            self._say(f"[$error]✗ {escape_markup(T['toast.error'])}[/]")
        else:
            self.cache[key] = value
            self._say(f"[$success]✓ {escape_markup(T['admin.settings.saved'])}[/]")
        return True

    def _load_real(self, group: str, rubric: str | None) -> None:
        """Fresh values of the rubric's settings_spec entries from the
        server - the browser may have changed them meanwhile."""
        shared = [e for g, r, e in SETTINGS if g == group and r == rubric and e.get("shared")]
        stores: dict[str, dict] = {}
        try:
            for e in shared:
                if e["store"] not in stores:
                    stores[e["store"]] = self.client.settings(e["store"])
                if e["key"] in stores[e["store"]]:
                    self.values[e["key"]] = stores[e["store"]][e["key"]]
        except ApiError as err:
            self._say(f"[$error]✗ {T['term.valuesNotRead']}[/] {t_err(err.code)}")

    def _say(self, text: str) -> None:
        self.query_one("#info", Static).update("ⓘ " + text)

    def _entry(self, wid: str | None) -> dict | None:
        if not wid:
            return None
        if wid.startswith("a-"):
            key = wid[2:].split("-", 1)[0]
            return next((e for _g, _r, e in SETTINGS if e["key"] == key), None)
        if not wid.startswith("s-"):
            return None
        return next((e for _g, _r, e in SETTINGS if e["key"] == wid[2:]), None)

    def _store(self, wid: str | None, value) -> None:
        e = self._entry(wid)
        if e is None or self.values.get(e["key"]) == value:
            return
        # Through the server, in a thread: check_write asks the remote.
        self._say("…")
        self.run_worker(lambda: self._save_real(e, wid, value), thread=True)

    def _saved(self, e: dict, value) -> None:
        if e["key"] in SHOW_IF_KEYS and self.rubric:
            self.run_worker(self._show_rubric(*self.rubric, focus=f"s-{e['key']}"))
        self._say(f"[$success]✓ {escape_markup(T['admin.settings.saved'])}[/]")

    def _save_real(self, e: dict, wid: str, value) -> None:
        """Worker thread: the named check first (before_on), then the save -
        as the browser does (admin.js _loadSpecSettings). On a refusal or an
        error the widget goes back to the stored value."""
        spec = settings_spec.BY_KEY[e["key"]]
        try:
            if spec["before_on"] and value is True:
                ok, code = self.client.check(spec["before_on"])
                if not ok:
                    self.app.call_from_thread(self._revert, wid, e,
                                              tr("term.checkFailed", t_err(code)))
                    return
            self.client.save_setting(e["store"], e["key"], value)
        except ApiError as err:
            self.app.call_from_thread(self._revert, wid, e, t_err(err.code))
            return
        self.values[e["key"]] = value
        self.app.call_from_thread(self._saved, e, value)

    def _revert(self, wid: str, e: dict, why: str) -> None:
        w = self.query_one(f"#{wid}")
        old = self.values.get(e["key"])
        with w.prevent(Switch.Changed, Select.Changed, Input.Changed):
            w.value = old
        self._say(f"[$error]✗ {T['term.notSaved']}[/] {why}")

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if not self._own_changed(event.switch.id or "", event.value):
            self._store(event.switch.id, event.value)

    def on_select_changed(self, event: Select.Changed) -> None:
        if not self._own_changed(event.select.id or "", event.value):
            self._store(event.select.id, event.value)

    def on_input_changed(self, event: Input.Changed) -> None:
        self._store(event.input.id, event.value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("a-"):
            key, _, sub = bid[2:].partition("-")
            self.run_worker(getattr(self, f"_act_{key}")(sub))
            return

    def on_descendant_focus(self, event) -> None:
        e = self._entry(getattr(event.widget, "id", None))
        info = self.query_one("#info", Static)
        if e and e.get("info"):
            info.update(f"ⓘ {escape_markup(e['info'])}")
        elif e:
            info.update("ⓘ")
        elif getattr(event.widget, "id", None) == "set-tree":
            info.update("ⓘ " + T["term.hintSettingsTree"])

    def action_back(self) -> None:
        self.app.pop_screen()


# ── Console mode (Martin, 2026-12-25, photo of the text console) ────────────
# The text console showed the fine blue shades as black and round corners as
# stray characters. There: square/double frames; the colours come from
# role_colours().
CONSOLE_CSS = """
.-console #chapters, .-console #fields, .-console #filebox, .-console #codebox,
.-console #set-tree, .-console #set-fields, .-console #rb-log, .-console #rawbox,
.-console #help-toc, .-console #help-body, .-console #tm-list, .-console #s-view {
    border: solid $frame; }
.-console #chapters:focus-within, .-console #fields:focus-within,
.-console #filebox:focus-within, .-console #codebox:focus-within,
.-console #set-tree:focus-within, .-console #set-fields:focus-within,
.-console #help-toc:focus-within, .-console #help-body:focus-within,
.-console #rawbox:focus-within, .-console #menu, .-console .dialog {
    border: double $frame-here; }
.-console #menu, .-console .dialog, .-console #title, .-console #info, .-console #keybar,
.-console FilePicker, .-console Tree, .-console OptionList {
    background: ansi_black; }
.-console #title, .-console #info { color: ansi_white; }
/* Input, Select and Switch draw "tall" frames from half blocks (▔ ▁),
   which the console font lacks: square frames there, same height. */
.-console Input, .-console Select > SelectCurrent, .-console Select > SelectOverlay,
.-console Switch, .-console TextArea { border: solid $frame; }
.-console Input:focus, .-console Select:focus > SelectCurrent, .-console Switch:focus,
.-console TextArea:focus { border: solid $frame-here; }
.-console .dialog OptionList { border: solid $frame; }
.-console .dialog OptionList:focus { border: solid $frame-here; }
.-console #raw-editor, .-console #raw-editor:focus, .-console Button { border: none; }
.-console TextArea { background: ansi_black; }
.-console .field-row Button { height: 1; margin: 1 0 0 0; }
"""

LOGO = "ansi_bright_yellow" if CONSOLE else "$warning"

NARROW = 120   # below this many columns only one column is shown at a time
# (120 since the fields column is 60 wide, 2026-12-26: the code keeps 30)
TALL_KEYS = (110, 32)   # from this width and height: three-line F keys
PANES = ("chapters", "fields", "right")
FIELDS_EMPTY = T["term.fieldsEmpty"]


# ── App ──────────────────────────────────────────────────────────────────────
class NicoTerminal(App):
    TITLE = "NiCo Terminal"
    CSS = """
    #title { height: 1; background: $panel; padding: 0 1; }
    #body { height: 1fr; }
    #chapters, #fields, #filebox, #codebox, #set-tree, #set-fields, #help-toc, #help-body {
        border: round $frame; }
    #chapters:focus-within, #fields:focus-within, #filebox:focus-within,
    #codebox:focus-within, #set-tree:focus-within, #set-fields:focus-within,
    #help-toc:focus-within, #help-body:focus-within {
        border: round $frame-here; }
    #chapters, #set-tree { width: 30; }
    #fields { width: 60; }
    #right { width: 1fr; }
    #set-fields { width: 1fr; }
    .placeholder { color: $text-muted; }
    .field-row { height: 3; }
    .field-label { width: 22; padding: 1 1 0 0; }
    .set-label { width: 52; padding: 1 1 0 0; }
    .set-value { width: 1fr; padding: 1 1 0 0; }
    .set-label-flex { width: 1fr; padding: 1 1 0 0; }
    .set-block { height: auto; }
    .set-head { padding: 1 0 0 0; }
    .set-buttons { height: 3; }
    .gen-state { width: auto; padding: 1 1 0 1; }
    .tm-l { width: 8; padding: 1 1 0 0; }
    #tm-from, #tm-to { width: 1fr; }
    .set-note { padding: 0 0 1 0; }
    .field-row Button { margin: 0 0 0 1; }
    .dc-row { height: 3; }
    #ex-list { height: auto; max-height: 14; }
    .dc-row Input { width: 1fr; }
    #ss-list, #vr-list { height: auto; }
    #gx-text { height: 16; }
    .field-row Input, .field-row Select { width: 1fr; }
    .sub-title { color: $accent; text-style: bold; padding: 0 0 1 0; }
    .field-hint { color: $warning; padding: 0 0 1 22; }
    .list-box { height: auto; padding: 0 0 1 0; }
    .list-title { padding: 1 0 0 0; }
    .list-row { height: auto; }
    .list-row Label { width: 1fr; padding: 1 1 0 0; }
    .list-row.off Label { color: $text-muted; }
    .list-row Input { width: 1fr; }
    .list-row Button { min-width: 5; width: 5; }
    #gnome-ind Button { width: auto; min-width: 16; }
    .list-buttons { height: auto; }
    #fields TextArea { height: 6; }
    #ps-hits { height: 12; }
    .findbar { height: auto; }
    .findbar Input { width: 1fr; }
    .findbar Button { min-width: 5; width: 5; }
    .find-count { width: auto; min-width: 8; padding: 1 1 0 1; }
    /* The hit the search stands on: blue as every chosen line. */
    #raw-editor > .text-area--selection, #tv-text > .text-area--selection {
        background: $here; color: $here-text; }
    .dialog.searchwin { height: 90%; max-height: 90%; }
    .sw-row { height: 3; }
    .sw-row Input { width: 1fr; }
    .sw-label { padding: 1 2 0 1; }
    #sw-hits { height: 1fr; }
    #sw-hits > .option-list--option-disabled { color: $field-hint; }
    .sn-grid { height: auto; }
    .sn-cell { width: 1fr; height: auto; }
    .sn-hint { color: $text-muted; }
    #ps-manual { width: 1fr; }
    /* Switch: off = red on the left, on = green on the right (Martin) */
    Switch > .switch--slider { color: $error; background: $field; }
    Switch.-on > .switch--slider { color: $success; background: $field; }
    Switch:focus > .switch--slider { background: $here; }

    /* Roles, see role_colours(): grey = something can be done here … */
    Input, Select > SelectCurrent, Switch, #fields TextArea, FileLine, CollapsibleTitle {
        background: $field; color: $field-text; background-tint: transparent; }
    Button.-style-default { background: $do; color: $do-text; background-tint: transparent; }
    Input > .input--placeholder { color: $field-hint; text-style: italic; }
    Select > SelectCurrent Static#label, Select > SelectCurrent.-has-value Static#label,
    Select > SelectCurrent .arrow { color: $field-text; }
    Input:disabled, Select:disabled > SelectCurrent, Switch:disabled,
    #fields TextArea:disabled, Button.-style-default:disabled {
        background: $panel; color: $text-muted; }
    Button.-style-default.-error { background: $do-error; color: $foreground; }
    Button.-style-default.-success { background: $do-success; }
    Button.-style-default.-warning { background: $do-warning; }
    /* … blue = the keys act here. */
    Input:focus, Select:focus > SelectCurrent, Switch:focus, #fields TextArea:focus,
    FileLine:focus, CollapsibleTitle:focus, Button.-style-default:focus {
        background: $here; color: $here-text; background-tint: transparent; }
    Input:focus > .input--placeholder { color: $here-hint; }
    Input:focus > .input--cursor, Input:focus > .input--selection,
    #fields TextArea:focus > .text-area--cursor, #fields TextArea:focus > .text-area--selection {
        background: $here-text; color: $here; }
    #fields TextArea > .text-area--cursor-line { background: transparent; }
    Select:focus > SelectCurrent Static#label, Select:focus > SelectCurrent.-has-value Static#label,
    Select:focus > SelectCurrent .arrow { color: $here-text; }
    /* The chosen line stays blue while the keys act elsewhere (Martin):
       it says what the next column shows; the frame says where one is. */
    Tree > .tree--cursor, Tree:focus > .tree--cursor,
    OptionList > .option-list--option-highlighted,
    OptionList:focus > .option-list--option-highlighted {
        background: $here; color: $here-text; }
    #filebox { height: auto; }
    FileLine { height: 1; padding: 0 1; }
    FilePicker { height: 14; display: none; background: $surface; }
    #codebox { height: 1fr; }
    #os-diff { height: auto; max-height: 16; border: round $panel-lighten-2; }
    #panel-row { height: 3; }
    #panel-toggle-label { padding: 1 1 0 1; }
    .brick-edit { width: 100; }
    .rbo { width: 100; }
    .rbo-row { height: auto; }
    .rbo-row Switch { margin: 0 1 0 0; }
    .rbo-label { width: 1fr; padding: 1 0 0 0; }
    .rbo-sub { height: auto; border-left: thick $panel; padding: 0 0 0 1; margin: 0 0 1 0; }
    .rbo-num { height: auto; }
    .rbo-num Input { width: 12; }
    .rbo-cmdrow { height: auto; }
    #rbo-cmd { width: 1fr; background: $panel; padding: 0 1; }
    #rbo-body, #rs-body, #sum-body, #dr-body, #lg-body, #mv-body, #wc-body { height: auto; }
    #dr-explain { height: auto; }
    .lg-row { height: auto; margin-bottom: 1; }
    .lg-what { width: 1fr; }
    .banner { height: auto; background: $warning 20%; padding: 0 1; }
    .banner-text { width: 1fr; padding: 1 0 0 0; }
    .banner-x { min-width: 5; width: 5; }
    .gg-warn { border-left: thick $error; }
    #gg-body, #hy-body, #lf-body, #hw-body { height: auto; }
    #hw-new-row { height: auto; }
    Aborted { align: center middle; }
    #cm-body, #is-body, #im-body { height: auto; }
    Setup { align: center middle; }
    #su-box { width: 90; height: auto; border: round $panel-lighten-2; padding: 1 2; }
    #su-logo { text-style: bold; }
    #su-row { height: 3; }
    #su-flags { height: 1; align-horizontal: right; }
    .help-links { height: 1; }
    .help-links Button { margin-right: 2; }
    #help-toc { width: 46; overflow-x: hidden; }
    #help-body { width: 1fr; padding: 0 1; }
    .help-part { margin-bottom: 1; }
    #su-flags Button { margin-left: 1; }
    #su-dir { width: 1fr; }
    #im-buttons { height: auto; }
    #im-buttons Button { width: 100%; margin: 0; }
    #db-list { height: 16; }
    #gi-addr { height: auto; }
    #ra-fields { height: 3; }
    #ra-fields Input { width: 1fr; }
    .ra-slash { width: 3; padding: 1 0; }
    .cm-own { padding: 0 1; }
    .cm-active .lg-what { text-style: bold; }
    #ab-box { width: 80; height: auto; border: round $panel-lighten-2; padding: 1 2; }
    #wc-result { height: auto; max-height: 8; }
    #ff-list { height: auto; max-height: 20; }
    .ff-row { height: auto; }
    .ff-name { width: 1fr; padding: 1 0 0 0; }
    .ff-row Select { width: 22; }
    #hv-list { height: auto; max-height: 12; }
    RebuildRunning { align: center bottom; background: $background 60%; }
    #rr-box { dock: bottom; height: auto; background: $surface; }
    #rr-sep { color: $accent; }
    .rr-result { width: 110; }
    .rs-box { height: auto; border-left: thick $panel; padding: 0 1; margin: 1 0 0 0; }
    .rs-actions { height: auto; }
    .viewer { width: 95%; height: 90%; }
    #tv-text { height: 1fr; }
    .validation { width: 100; }
    #vr-body { height: auto; }
    .vr-card { height: auto; border-left: thick $panel; padding: 0 1; margin-bottom: 1; }
    .vr-notice { color: $error; margin-bottom: 1; }
    .vr-actions { height: auto; }
    #be-text { height: 16; }
    #rs-diff { height: auto; max-height: 16; border: round $panel-lighten-2; }
    #rawbox { height: 1fr; border: round $panel-lighten-2; }
    #rawbox:focus-within { border: round $frame-here; }
    #raw-header { color: $text-muted; padding: 0 1; height: auto; }
    #raw-editor { height: 1fr; border: none; }
    #code { padding: 0 1; width: auto; }
    #info { height: 1; background: $panel; padding: 0 1; color: $text-muted; }
    #keybar { height: auto; background: $panel; align-horizontal: center; }
    /* Filled as every button; the bar itself stays dark. */
    KeyButton { width: auto; height: 1; margin: 0; padding: 0 1;
                background: $do; color: $do-text; }
    KeyButton.tight { padding: 0; }
    KeyButton.spaced { margin: 0 1 0 0; }
    KeyButton.tall { height: 3; padding: 1 2; }
    KeyButton:hover { text-style: underline; }
    .dialog { width: 60; height: auto; max-height: 80%; background: $surface;
              border: thick $accent; padding: 1 2; }
    .dialog.wide { width: 90; }
    .dialog { max-width: 100%; }      /* a text console has 80 columns */
    .dialog-title { text-style: bold; color: $accent; padding: 0 0 1 0; }
    .dialog-body { padding: 0 0 1 0; }
    .dialog-buttons { height: 3; align-horizontal: right; }
    #hi-off { height: auto; }
    .dialog-buttons Button { margin: 0 0 0 1; }
    OptionView .dialog-buttons Button { min-width: 8; }   /* four of them in 80 columns */
    #rb-log { height: 14; border: round $frame; }
    #tm-list { height: 8; }
    #s-view { height: 8; }
    ModalScreen { align: center middle; }
    #menu { width: 30; height: auto; border: round $accent; background: $surface; }
    /* 60 % as the dialogs: with less, the field below still shone as active */
    MenuScreen { align: left bottom; background: $background 60%; }
    Switch { width: 12; }
    """
    BINDINGS = [Binding(k, a, l, priority=True) for k, l, a, _s in KEYS] + [
        Binding("escape", "back", T["import.manualBack"]),
        # Priority: Ctrl+F deletes a word in Textual's text fields.
        Binding("ctrl+f", "find", show=False, priority=True),
        # Not priority: inside a text field Ctrl+←/→ keeps jumping by word.
        Binding("ctrl+left", "pane(-1)", T["term.paneLeft"]),
        Binding("ctrl+right", "pane(1)", T["term.paneRight"]),
    ]

    def __init__(self, client=None, resume: str | None = None) -> None:
        super().__init__()
        self.client = client      # None: samples only (tests of the layout)
        # The server's warnings in the headers of any answer (core.js
        # _noteCheckpointError & co., Codex 2026-12-27 T-02/T-06).
        self._link_named: set[str] = set()   # each outside link once a session
        self._notes_open: set[str] = set()   # one window of a kind at a time
        if client is not None:
            client.on_notice = self._client_notice
        # The file open before a language switch (__main__ builds the app
        # anew): opened again, without the start checks a start runs.
        self.resume = resume
        self.saved = {k: f[3] for k, f in FIELDS.items()}
        self.values = dict(self.saved)
        self.sections = SECTIONS
        self.hm = None                       # the open HM file: {path, shell}
        self.fl = None                       # the open flake.nix: {path, base}
        self.fl_channels: list[str] = []
        self.fl_channel_source = ""
        self.hm_timer = self.hm_pending = None
        self.hm_failed = False
        self.panel_default = "p"
        self.text_reason = None              # why the open file shows only text
        self.raw = None                      # text editor: {path, header, orig, base}
        self.nested_reported: set[str] = set()
        self.unmappable = False
        self.file_type = None
        self.toggle_busy = False
        self.sec_names: dict | None = None
        self.rebuild_flow = False
        self.prep = None
        self.summary_shown: set = set()
        self.sec_host_prefix = "HOST:"
        self.last_brick = ""
        # form.js _lastSingleDe/_dmTouched; _load_form sets them from the file.
        self.last_single = self.values["desktop_environment"]
        self.dm_touched = False
        self.gnome_elsewhere = None
        self.gnome_added = False
        self.settings = {e["key"]: e.get("default") for _g, _r, e in SETTINGS}
        self.editing = False         # fields of a subcategory are shown
        self.pane = "chapters"       # column that has the cursor
        self.current_file = "configuration.nix"
        self.current_key: str | None = None   # field with the cursor
        self.form: dict | None = None   # the file's complete form (client only)
        self.code_text = ""             # what the code column shows (client only)
        self.root = "~/.nixos-config"   # config directory (from the server)
        self.hosts_dir = "hosts"        # config.json hosts_dir (from the server)
        self.status: dict = {}           # /api/status of the start
        self._installed: bool | None = None   # /api/selfupdate/status, asked once
        self.owns_tree = False           # a rebuild owns the working tree
        self.make_own_after: str | None = None   # configs.js _MAKE_OWN_KEY
        self.import_asked = False        # the assistant asked already
        self.last_import_dir = "/etc/nixos"   # save.js _lastImportDir
        self.sec_cfg: dict | None = None      # section_filter, hidden_sections
        self.search_seen: dict = {}           # SearchWindow: the row chosen last

    def get_theme_variable_defaults(self) -> dict[str, str]:
        """The CSS is read before on_mount sets the theme."""
        return role_colours()

    def m(self, selector: str, kind=None):
        """Query the main screen, also while a dialog or menu is on top."""
        base = self.screen_stack[0]
        return base.query_one(selector, kind) if kind else base.query_one(selector)

    # ── Layout
    def compose(self) -> ComposeResult:
        yield Static(id="title")
        for bid in ("git-warning", "git-remote"):
            with Banner(id=f"banner-{bid}", classes="banner") as b:
                b.display = False
                yield Static("", classes="banner-text")
                if bid == "git-warning":
                    yield Button(T["git.initBtn"], id="banner-init", classes="small")
                yield Button("✕", id=f"banner-x-{bid}", classes="small banner-x")
        with Horizontal(id="body"):
            tree: Tree[str] = Tree("Panel", id="chapters")
            tree.show_root = False
            tree.border_title = T["term.chapters"]
            self._fill_chapters(tree, SECTIONS)
            yield tree
            box = FieldBox(Static(FIELDS_EMPTY, classes="placeholder"), id="fields")
            box.border_title = T["term.fields"]
            yield box
            with Vertical(id="right"):
                with Vertical(id="filebox") as fb:
                    fb.border_title = T["term.file"]
                    yield FileLine(id="file-line")
                    # sidebar.js panel toggle: panel or text for this file
                    with Horizontal(id="panel-row") as pr:
                        pr.display = False
                        yield Switch(id="panel-toggle")
                        yield Static(T["panelToggle.panel"], id="panel-toggle-label")
                    yield self._build_picker()
                yield FindBar(self._find_text, self._find_paint, lambda: self._go("right"))
                with ScrollableContainer(id="codebox") as cb:
                    cb.border_title = T["term.nixCode"]
                    yield Static(id="code", expand=False)
                # The web's text editor (sidebar.js _showRawView): the NiCo
                # header above it, read only; below it the rest, editable.
                with Vertical(id="rawbox") as rb:
                    rb.border_title = T["panelToggle.off"]
                    rb.display = False
                    yield Static(id="raw-header")
                    yield NixText(id="raw-editor", show_line_numbers=True, soft_wrap=False)
        yield Static("ⓘ", id="info")
        with Horizontal(id="keybar"):
            for key, label, action, _short in KEYS:
                yield KeyButton(action)

    def _build_picker(self) -> FilePicker:
        picker = FilePicker(T["tm.sideConfig"], id="file-picker")
        picker.show_root = False
        folders: dict[str, object] = {"": picker.root}
        for path in FILES:
            parts = path.split("/")
            for depth in range(1, len(parts)):
                key = "/".join(parts[:depth])
                if key not in folders:
                    parent = folders["/".join(parts[:depth - 1])]
                    folders[key] = parent.add(parts[depth - 1] + "/", data=None)
            folders["/".join(parts[:-1])].add_leaf(parts[-1], data=path)
        return picker

    def on_mount(self) -> None:
        self.register_theme(nico_theme())
        self.theme = "nico-adwaita"
        if CONSOLE:
            self.stylesheet.add_source(CONSOLE_CSS, read_from=("console", ""))
            self.add_class("-console")
            self.refresh_css()
        # A Tree starts with no cursor: the first Enter did nothing.
        self.m("#chapters", Tree).cursor_line = 0
        self.m("#chapters", Tree).focus()
        self._refresh_title()
        self._refresh_code()
        self._layout()
        if self.client is not None:
            self._boot()

    # ── Start (setup.js checkStatus): start guard, the config, git upkeep,
    #    hardware, banners. A config switch runs it again (location.reload).
    def _boot(self) -> None:
        """Without a dialog in the way the config is loaded right away, as
        before; the start guard (a dialog before loading) and the checks
        after loading run in a worker."""
        try:
            st = self.client.request("GET", "/api/status")
        except ApiError:
            st = {}
        self.status = st
        self._refresh_title()
        job = self.client.request("GET", "/api/rebuild/status").get("job") or {}
        self.owns_tree = bool(job) and job.get("mode") != "dryrun" and \
            bool(job.get("running") or not job.get("acked"))
        guard = None
        if st.get("setup_complete") and st.get("git_sync") is not False and not self.owns_tree:
            guard = self._start_check()
            if guard.get("state") not in GUARD_STATES:
                guard = None
        if self.resume is not None and st.get("setup_complete"):
            self._load_files()
            self._open_file(self.resume if self.resume in FILES else REAL_FILE)
            self._restore_rebuild()
            self.run_worker(self._after_load())
            return
        if guard is None and st.get("setup_complete", True) and not st.get("needs_import"):
            self.import_asked = False
            self._load_config()
            self.run_worker(self._after_load())
        else:
            self.run_worker(self._boot_flow(guard))

    def _start_check(self) -> dict:
        d = self.client.request("GET", "/api/git/start-check")
        if not isinstance(d, dict) or not d.get("state"):
            return {"state": "error", "detail": "start-check", "ahead": 0, "behind": 0}
        return d

    def _load_config(self) -> None:
        self._load_files()
        self._open_file(REAL_FILE)
        self._restore_rebuild()

    async def _boot_flow(self, guard: dict | None) -> None:
        st = self.status
        if not st.get("setup_complete", True):
            self.push_screen(Setup())
            return
        while guard is not None:
            res = await self._ask(GitStartGuard(self.client, guard, st.get("nixos_config_dir") or ""))
            if res == "open":
                break
            if res == "aborted":
                self._show_aborted()
                return
            # retry or reload: look again, as the web does after its reload
            guard = self._start_check()
            if guard.get("state") not in GUARD_STATES:
                guard = None
        if st.get("needs_import") and not self.import_asked:
            # Directory there, no configuration.nix / flake.nix yet: the
            # import window over the (empty) config, as in the web.
            await self._import_sources(own=st.get("own_config") is not False)
            self.client.request("POST", "/api/categorize")
        self.import_asked = False
        self._load_config()
        await self._clear_fields()
        await self._after_load()

    def _show_aborted(self) -> None:
        self.push_screen(Aborted())

    async def _after_load(self) -> None:
        """What the web checks once the config is shown."""
        st = self.status
        await self._file_format()
        if not self.owns_tree and self.resume is None:
            await self._hygiene()
            await self._hardware()
        if st.get("own_config") is False:
            sl = self.client.request("GET", "/api/symlink/status")
            if sl.get("status") == "symlink" and sl.get("points_to_nico"):
                await self._ask(Dialog(T["cfgmgr.title"], escape_markup(T["cfgmgr.etcPointsHere"]),
                                       cancel=None))
        if self.make_own_after:
            want, self.make_own_after = self.make_own_after, None
            if st.get("own_config") is False and st.get("nixos_config_dir") == want:
                await self._make_own({"name": st.get("config_name") or want, "path": want})
        sync = st.get("git_sync") is not False
        if sync or st.get("git_status_only"):
            g = self.client.request("GET", "/api/git/status")
            if g.get("git_installed") is False:
                self._banner("git-warning", T["git.notInstalled"], init=False)
            elif g.get("has_git") is False:
                self._banner("git-warning", T["git.noRepo"], init=True)
        if sync:
            r = self.client.request("GET", "/api/git/remote-status")
            if (r.get("behind") or 0) > 0:
                self._banner("git-remote", tr("git.remoteBehind", r["behind"]))

    async def _file_format(self) -> None:
        """core.js checkFileFormat: files of a newer NiCo may get reordered.
        Only after a checkpoint, and only when the user says so - until then
        the server refuses every write."""
        d = self.client.request("GET", "/api/format/check")
        if not d.get("too_new"):
            return
        files = "\n".join(tr("format.fileLine", f["file"], f["format"], d.get("known"))
                          for f in d["too_new"])
        if await self._ask(Choice(T["format.title"], escape_markup(
                f"{T['format.info']}\n\n{files}\n\n{T['format.risk']}"),
                [("proceed", T["format.proceedBtn"]), ("readonly", T["format.readonlyBtn"])],
                escape="readonly")) != "proceed":
            return
        r = self.client.request("POST", "/api/format/safety-commit")
        if not r.get("success") and r.get("message"):
            self.notify(tr("format.commitFailed", t_err(r["message"])), severity="error")
        self.client.request("POST", "/api/format/proceed")
        self.notify(T["format.proceeding"])

    def _banner(self, which: str, text: str, init: bool = False) -> None:
        b = self.m(f"#banner-{which}")
        b.query_one(".banner-text", Static).update(escape_markup(text))
        if which == "git-warning":
            b.query_one("#banner-init").display = init
        b.display = True

    def _banner_button(self, bid: str) -> bool:
        """✕ and „Jetzt anlegen“ of the banners; True when it was one."""
        if bid.startswith("banner-x-"):
            self.m(f"#banner-{bid[9:]}").display = False
        elif bid == "banner-init":
            d = self.client.request("POST", "/api/git/init")
            if d.get("success"):
                self.m("#banner-git-warning").display = False
                self.notify(T["git.initSuccess"])
            else:
                self.notify(t_err(d.get("message")) or T["git.initError"], severity="error")
        else:
            return False
        return True

    async def _hygiene(self) -> None:
        """git.js checkGitHygiene."""
        items = self.client.request("GET", "/api/git/hygiene").get("items") or []
        if not items:
            return
        if not await self._ask(Hygiene(self.client, items)):
            return
        self.notify(T["git.hygiene.done"])
        if any(i.get("id") == "large" for i in items):
            await self._large_files()
        if any(i.get("id") == "foreign" for i in items):
            await self._foreign_cleanup()

    async def _large_files(self) -> None:
        """git.js openLargeFileCleanup."""
        rep = self.client.request("GET", "/api/git/large-files")
        if not (rep.get("worktree") or rep.get("local") or rep.get("published")):
            await self._ask(Dialog(T["git.large.title"], T["git.large.none"], cancel=None))
            return
        done = await self._ask(LargeFiles(self.client, rep))
        if done:
            await self._ask(CleanupResult(self.client, done))

    async def _foreign_cleanup(self) -> None:
        """git.js openForeignCleanup."""
        d = self.client.request("GET", "/api/git/foreign-files")
        if not d.get("tracked"):
            await self._ask(Dialog(T["git.foreign.cleanupTitle"], T["git.foreign.cleanupNone"],
                                   cancel=None))
            return
        if await self._ask(ForeignFiles(d["tracked"], self.client, "cleanup")):
            self.notify(T["git.foreign.cleanupDone"])

    async def _hardware(self, data: dict | None = None) -> None:
        """hardware.js checkHardwareMatch: only what blocks asks."""
        if data is None:
            data = self.client.request("GET", "/api/hardware/check")
        while data and data.get("allowed") is not False and data.get("blocking"):
            out = await self._ask(HardwareCheck(self.client, data))
            data = (out or {}).get("hardware")

    async def _reload_session(self) -> None:
        """location.reload: everything as at a start, for the config that
        is open now (released-once readings end too, as in the web)."""
        self.client.read_once.clear()
        # core.js _linkOutNamed lives as long as the page: another config
        # names its links again (Codex 2026-12-27). Windows popped below
        # end their warning without an answer.
        self._link_named.clear()
        self._notes_open.clear()
        self.sec_cfg = None
        for which in ("git-warning", "git-remote"):
            self.m(f"#banner-{which}").display = False
        while len(self.screen_stack) > 1:
            self.pop_screen()
        self.values = dict(self.saved)
        self._go("chapters")
        self._boot()

    # ── Start assistant (setup.js handleSetup, showImportOverlay)
    async def _setup_run(self, scr: "Setup") -> None:
        try:
            await self._setup_steps(scr)
        finally:
            scr.running = False

    async def _setup_steps(self, scr: "Setup") -> None:
        c = self.client
        d_in = scr.query_one("#su-dir", Input).value.strip()
        if not d_in:
            scr.error(T["setup.errNoDir"])
            return
        body = {"nixos_config_dir": d_in, "create_if_missing": False, "add_other": scr.add_other}
        d = c.request("POST", "/api/setup", body)
        if d.get("needs_confirmation"):
            if not await self._ask(Dialog(T["setup.title"],
                                          f"{escape_markup(T['setup.confirmPrefix'])} [b]"
                                          f"{escape_markup(d.get('path') or '')}[/b] "
                                          f"{escape_markup(T['setup.confirmSuffix'])}",
                                          ok=T["setup.confirmYes"], cancel=T["setup.confirmNo"])):
                return
            body["create_if_missing"] = True
            d = c.request("POST", "/api/setup", body)
        if d.get("error") or not d.get("success"):
            scr.error(t_err(d.get("error")) if d.get("error") else T["setup.errUnknown"])
            return
        if scr.add_other:
            # The import window comes with the start of the new config
            # (_boot_flow), as after the web's reload.
            if scr.as_own:
                self.make_own_after = d.get("nixos_config_dir")
            await self._reload_session()
            return
        is_etc = d_in.rstrip("/") == "/etc/nixos"
        if d.get("dir_created") and not is_etc:
            await self._import_sources(own=True)
            await self._symlink_step(scr)
        else:
            st = c.request("GET", "/api/status")
            if st.get("needs_import"):
                await self._import_sources(own=True)
        self.import_asked = True        # asked here: not again at the start
        c.request("POST", "/api/categorize")
        if d.get("hw_copied"):
            self.notify(T["setup.hwCopied"])
        elif d.get("hw_present"):
            self.notify(T["setup.hwPresent"])
        await self._reload_session()

    async def _symlink_step(self, scr: "Setup") -> None:
        """setup.js showSymlinkStep / doSetupSymlink."""
        c = self.client
        while True:
            v = await self._ask(Choice(T["setup.title"],
                                       html_text(T["setup.symlinkQuestion"]) + "\n\n" +
                                       f"[$text-muted]{escape_markup(T['setup.symlinkHint'])}[/]",
                                       [("no", T["setup.symlinkNo"]), ("yes", T["setup.symlinkYes"])]))
            if v != "yes":
                return
            st = c.request("GET", "/api/symlink/status")
            if st.get("status") == "symlink" and not st.get("points_to_nico"):
                if not await self._ask(Dialog(T["setup.title"], escape_markup(tr(
                        "symlink.retargetConfirm", st.get("target") or "", st.get("nico_dir") or "")),
                        ok=T["admin.symlinkRetarget"])):
                    continue
                nonce = await self._sudo_nonce()
                if nonce is None:
                    continue
                r = c.request("POST", "/api/symlink/retarget", {"sudo_nonce": nonce})
                if r.get("error"):
                    await self._ask(Dialog(T["setup.title"], escape_markup(t_err(r["error"])), cancel=None))
                    continue
                self.notify(tr("symlink.retargeted", r.get("target") or st.get("nico_dir") or ""))
                return
            if not await self._confirm_left_out("/api/config/left-out?all=1&move=0"):
                continue
            nonce = await self._sudo_nonce()
            if nonce is None:
                continue
            r = c.request("POST", "/api/symlink/create", {"copy_files": True, "sudo_nonce": nonce})
            if r.get("error"):
                await self._ask(Dialog(T["setup.title"], escape_markup(t_err(r["error"]) or T["setup.errUnknown"]),
                                       cancel=None))
                continue
            return

    async def _sudo_nonce(self) -> str | None:
        """rebuild.js acquireSudoNonce: None when cancelled."""
        pw = await self._ask(SudoPrompt())
        if pw is None:
            return None
        return self.client.request("POST", "/api/sudo/acquire", {"password": pw}).get("nonce") or ""

    async def _left_list(self, url: str) -> list | None:
        """core.js _leftListOrRetry: the list, or None when given up."""
        while True:
            d = self.client.request("GET", url)
            if isinstance(d.get("left"), list):
                return d["left"]
            if await self._ask(Choice(T["leftOut.title"], escape_markup(T["leftOut.fetchFailed"]),
                                      [("cancel", T["dialog.cancel"]),
                                       ("retry", T["leftOut.retry"])])) != "retry":
                return None

    async def _confirm_left_out(self, url: str) -> bool:
        """core.js confirmLeftOut."""
        left = await self._left_list(url)
        if left is None:
            return False
        if not left:
            return True
        return await self._ask(Choice(T["leftOut.title"], left_out_text(left),
                                      [("cancel", T["dialog.cancel"]),
                                       ("ok", T["leftOut.proceed"])])) == "ok"

    async def _import_sources(self, own: bool) -> None:
        """The import overlay: back to it until a way succeeded or Skip."""
        g = self.client.request("GET", "/api/git/status")
        while True:
            v = await self._ask(ImportSources(self.client, own, g.get("git_installed") is not False))
            if v in (None, "skip"):
                return
            done = False
            if v == "etc":
                done = await self._import_etc()
            elif v == "dir":
                done = await self._import_dir()
            elif v == "zip":
                done = await self._import_zip()
            elif v == "git":
                done = await self._import_git()
            if done:
                return

    async def _import_backup_ok(self, zip_name: str) -> bool:
        """The backup question of an import, with what the ZIP leaves out."""
        left = await self._left_list("/api/config/left-out?all=1&move=0")
        if left is None:
            return False
        text = escape_markup(tr("import.backupConfirm", zip_name))
        if left:
            text += "\n\n" + left_out_text(left)
        return bool(await self._ask(Dialog(T["import.title"], text, ok=T["import.backupYes"],
                                           cancel=T["import.backupCancel"])))

    async def _busy(self, title: str, text: str, fn, *args, **kw):
        """A request in a thread while a window says what runs."""
        import asyncio
        scr = Busy(title, text)
        self.push_screen(scr)
        try:
            return await asyncio.to_thread(fn, *args, **kw)
        finally:
            await self._close(scr)

    async def _flow_failed(self, title: str, msg: str) -> None:
        await self._ask(Dialog(title, f"[$error]{escape_markup(msg or T['toast.error'])}[/]",
                               ok=T["dialog.close"], cancel=None))

    async def _import_zip(self) -> bool:
        """save.js _zipImportFlow, the file chosen in a picker."""
        title = T["admin.zipImport"]
        path = await self._ask(ZipPicker(self.client, str(pathlib.Path.home()), title))
        if not path:
            return False
        try:
            # The file the user picked, read as the browser reads it; the
            # server checks the ZIP.
            raw = pathlib.Path(path).read_bytes()  # outside-config: user-picked source
        except OSError:
            await self._flow_failed(title, T["toast.error"])
            return False
        name = pathlib.Path(path).name
        d = await self._busy(title, T["admin.zipChecking"], self.client.upload,
                             "/api/import/zip/check", name, raw)

        async def invalid(msg: str) -> bool:
            v = await self._ask(Choice(title, f"[$error]{escape_markup(msg)}[/]",
                                       [("cancel", T["admin.zipCancel"]),
                                        ("manual", T["admin.zipFallbackBtn"])]))
            return await self._import_dir() if v == "manual" else False
        if d.get("error"):
            return await invalid(t_err(d["error"]))
        if not d.get("valid"):
            return await invalid(T["admin.zipInvalidHint"])
        if not await self._ask(Dialog(title, escape_markup(tr("admin.zipConfirmText", d.get("found_file") or "")),
                                      ok=T["admin.zipConfirmYes"], cancel=T["admin.zipCancel"])):
            return False
        mode = await self._ask(ImportMode())
        if mode is None:
            return False
        confirmed = False
        while True:
            out = await self._busy(title, T["admin.zipImporting"], self.client.upload,
                                   "/api/import/zip/apply", name, raw,
                                   {"confirmed": "true" if confirmed else "false", "edit_mode": mode})
            if out.get("needs_backup_confirmation") and not confirmed:
                if not await self._import_backup_ok(out.get("zip_name") or ""):
                    return False
                confirmed = True
                continue
            if out.get("error"):
                await self._flow_failed(title, t_err(out["error"]))
                return False
            return await self._import_done(out)

    async def _import_git(self) -> bool:
        """save.js gitImportFlow: address and check, backup question,
        clone - check - swap, then which host this machine is."""
        c, title = self.client, T["import.gitTitle"]
        url, error, failed = "", "", False
        while True:
            v = await self._ask(GitImportAddress(url, error, failed))
            if v is None:
                return False
            if v == "@":
                error, failed = T["git.setRemoteUserAt"], False
                continue
            if not v:
                error = T["git.remoteMissing"]
                continue
            url = v
            check = await self._busy(title, T["git.setRemoteChecking"], c.request,
                                     "POST", "/api/import/git/check", {"url": url}, timeout=120)
            if check.get("ok"):
                break
            failed = True
            error = (tr("import.gitCheckFailed", T[PUSH_ERR_MSGS.get(check["error_code"], "git.pushErr.UNKNOWN")])
                     if check.get("error_code") else t_err(check.get("error")) or T["toast.error"])
        confirmed = False
        if check.get("needs_backup"):
            left = await self._left_list("/api/config/left-out?all=1&move=0")
            if left is None:
                return False
            text = escape_markup(tr("import.gitBackupConfirm", check.get("zip_name") or ""))
            if left:
                text += "\n\n" + left_out_text(left)
            if not await self._ask(Dialog(title, text, ok=T["import.backupYes"], cancel=T["admin.zipCancel"])):
                return False
            confirmed = True
        accept = False
        while True:
            out = await self._busy(title, T["import.gitCloning"], c.request, "POST",
                                   "/api/import/git/apply",
                                   {"url": url, "confirmed": confirmed, "accept_parse": accept}, timeout=600)
            if out.get("needs_parse_confirmation"):
                files = "\n".join(f"[b]{escape_markup(f.get('file') or '')}[/b]\n"
                                  f"[$text-muted]{escape_markup(f.get('detail') or '')}[/]"
                                  for f in out.get("files") or [])
                if not await self._ask(Dialog(title, escape_markup(T["import.gitParseAsk"]) + "\n\n" + files,
                                              ok=T["import.gitParseAnyway"], cancel=T["admin.zipCancel"])):
                    return False
                accept = True
                continue
            break
        if not out.get("success"):
            if out.get("error") == "ERR_CLONE_FAILED":
                msg = tr("import.gitCheckFailed", T[PUSH_ERR_MSGS.get(out.get("error_code"), "git.pushErr.UNKNOWN")])
            elif out.get("error") == "ERR_CLONE_SWAP":
                msg = tr("import.gitSwapFailed", out.get("zip_name") or "")
            else:
                msg = t_err(out.get("error")) or T["toast.error"]
            await self._flow_failed(title, msg)
            return False
        c.request("POST", "/api/categorize")
        hw = out.get("hardware")
        if hw and hw.get("allowed") is False:
            v = await self._ask(Choice(T["hostRead.askTitle"], escape_markup(T["import.gitAskHardware"]),
                                       [("cancel", T["dialog.cancel"]), ("once", T["hostRead.once"]),
                                        ("always", T["hostRead.release"])]))
            ok = False
            if v == "once":
                c.read_once.add("read_host_hardware")
                ok = True
            elif v == "always":
                try:
                    c.save_setting("machine", "read_host_hardware", True)
                    ok = True
                except ApiError:
                    self.notify(T["toast.error"], severity="error")
            if ok:
                hw = c.request("GET", "/api/hardware/check")
        await self._hardware(hw)
        self.notify(tr("import.gitSuccessBackup", out["zip_name"]) if out.get("zip_name")
                    else T["import.gitSuccess"])
        return True

    def _after_admin_import(self) -> None:
        """save.js refreshAfterImport for the imports of the settings: the
        config anew, the settings stay open."""
        self._load_files()
        self._open_file(REAL_FILE)

    async def _admin_dir_import(self) -> bool:
        """save.js _dirImportFlow / _doAdminImport."""
        c, error = self.client, ""
        while True:
            d = await self._ask(DirImport(c, self.last_import_dir, error))
            if d is None:
                return False
            if not d:
                error = T["setup.errNoDir"]
                continue
            self.last_import_dir = d
            path = d.rstrip("/") + "/configuration.nix"
            left = await self._left_list("/api/import/source-left?path=" +
                                         urllib.parse.quote(path.rsplit("/", 1)[0] or "/"))
            if left is None:
                return False
            if left and await self._ask(Choice(T["leftOut.title"], left_out_text(left),
                                               [("cancel", T["dialog.cancel"]),
                                                ("ok", T["leftOut.proceed"])])) != "ok":
                return False
            mode = await self._ask(ImportMode())
            if mode is None:
                return False
            body = {"config_path": path, "edit_mode": mode}
            r = await self._busy(T["admin.dirImport"], T["admin.zipImporting"], c.request,
                                 "POST", "/api/import/run", body, timeout=300)
            if r.get("needs_backup_confirmation"):
                if not await self._import_backup_ok(r.get("zip_name") or ""):
                    return False
                body["confirmed"] = True
                r = await self._busy(T["admin.dirImport"], T["admin.zipImporting"], c.request,
                                     "POST", "/api/import/run", body, timeout=300)
            if r.get("error"):
                error = t_err(r["error"])
                continue
            return await self._import_done(r)

    async def _import_etc(self) -> bool:
        """setup.js applyImport."""
        mode = await self._ask(ImportMode())
        if mode is None:
            return False
        body = {"edit_mode": mode}
        d = self.client.request("POST", "/api/import/apply", body, timeout=300)
        if d.get("needs_backup_confirmation"):
            if not await self._import_backup_ok(d.get("zip_name") or ""):
                return False
            d = self.client.request("POST", "/api/import/apply", {"confirmed": True, "edit_mode": mode},
                                    timeout=300)
        return await self._import_done(d)

    async def _import_dir(self) -> bool:
        """setup.js initImportManual: browse, check, confirm, import."""
        start = "/"
        while True:
            path = await self._ask(DirBrowser(self.client, start, title=T["import.manualTitle"],
                                              ok=T["import.apply"]))
            if path is None:
                return False
            start = path
            ex = self.client.request("GET", "/api/import/exists?path=" + urllib.parse.quote(path))
            if not ex.get("exists"):
                await self._ask(Dialog(T["import.manualTitle"], escape_markup(
                    T["import.notFound"].replace("{dir}", path)), ok=None, cancel=T["import.manualBack"]))
                continue
            left = await self._left_list("/api/import/source-left?path=" + urllib.parse.quote(path))
            text = escape_markup(T["import.foundConfirm"].replace("{path}", ex.get("config_path") or ""))
            if left is None:
                await self._ask(Dialog(T["import.manualTitle"], text + "\n\n[$error]" +
                                       escape_markup(T["leftOut.fetchFailed"]) + "[/]",
                                       ok=None, cancel=T["import.manualBack"]))
                continue
            if left:
                text += "\n\n" + left_out_text(left)
            if not await self._ask(Dialog(T["import.manualTitle"], text, ok=T["import.doImport"],
                                          cancel=T["import.manualBack"])):
                continue
            mode = await self._ask(ImportMode())
            if mode is None:
                continue
            body = {"config_path": ex["config_path"], "edit_mode": mode}
            d = self.client.request("POST", "/api/import/run", body, timeout=300)
            if d.get("needs_backup_confirmation"):
                if not await self._import_backup_ok(d.get("zip_name") or ""):
                    continue
                body["confirmed"] = True
                d = self.client.request("POST", "/api/import/run", body, timeout=300)
            if d.get("error"):
                await self._ask(Dialog(T["import.manualTitle"], escape_markup(t_err(d["error"])),
                                       cancel=None))
                continue
            return await self._import_done(d)

    async def _import_done(self, d: dict) -> bool:
        """save.js refreshAfterImport, then the hardware question, then
        the message."""
        if not d.get("success"):
            self.notify(t_err(d.get("error")) or T["toast.error"], severity="error")
            return False
        self.client.request("POST", "/api/categorize")
        await self._hardware(d.get("hardware"))
        self.notify(T["import.success"])
        return True

    async def _config_manager(self) -> None:
        """configs.js openConfigManager."""
        while True:
            st = self.client.request("GET", "/api/configs")
            if not isinstance(st.get("configs"), list):
                self.notify(T["toast.error"], severity="error")
                return
            pick = await self._ask(ConfigManager(st["configs"]))
            if pick is None:
                return
            act, e = pick
            if act == "add":
                if not await self._may_leave():
                    continue
                kind = await self._ask(Choice(T["cfgmgr.title"], T["cfgmgr.addAsk"], [
                    ("cancel", T["dialog.cancel"]), ("own", T["cfgmgr.addForOwn"]),
                    ("other", T["cfgmgr.addForOther"])]))
                if kind in (None, "cancel"):
                    continue
                # configs.js startAddOtherConfig: the assistant once more.
                self.push_screen(Setup(add_other=True, as_own=kind == "own"))
                return
            if act == "open":
                if await self._switch_config(e["path"], bool(e.get("own"))):
                    return
            elif act == "own":
                if await self._make_own(e):
                    return
            elif act == "remove":
                if await self._ask(Dialog(T["cfgmgr.title"], escape_markup(tr(
                        "cfgmgr.removeAsk", e.get("name"), e.get("path"))), ok=T["cfgmgr.remove"])):
                    r = self.client.request("POST", "/api/configs/remove", {"path": e["path"]})
                    if r.get("error"):
                        self.notify(t_err(r["error"]) or T["toast.error"], severity="error")

    async def _may_leave(self) -> bool:
        """Nothing running that a switch would cut, and what is open saved
        (configs.js: /api/shutdown/check, saveBeforeLeave)."""
        chk = self.client.request("GET", "/api/shutdown/check")
        if chk.get("busy"):
            await self._ask(Dialog(T["cfgmgr.title"], escape_markup(t_err(chk["busy"])), cancel=None))
            return False
        return await self._save_all_open()

    async def _switch_config(self, path: str, to_own: bool) -> bool:
        """configs.js _switchConfig."""
        if not await self._may_leave():
            return False
        self.notify(T["cfgmgr.switching"])
        r = self.client.request("POST", "/api/configs/switch", {"path": path})
        if r.get("error"):
            await self._ask(Dialog(T["cfgmgr.title"], escape_markup(t_err(r["error"]) or T["toast.error"]),
                                   cancel=None))
            return False
        if to_own:
            await self._offer_etc_retarget()
        await self._reload_session()
        return True

    async def _offer_etc_retarget(self) -> None:
        """configs.js _offerEtcRetarget: /etc/nixos points elsewhere."""
        st = self.client.request("GET", "/api/symlink/status")
        if st.get("status") != "symlink" or st.get("points_to_nico"):
            return
        v = await self._ask(Choice(T["cfgmgr.title"], escape_markup(tr("cfgmgr.etcElsewhere",
                                                                          st.get("target") or "")),
                                   [("cancel", T["admin.adm.moveLater"]),
                                    ("ok", T["admin.symlinkRetarget"])]))
        if v != "ok":
            return
        pw = await self._ask(SudoPrompt())
        if pw is None:
            return
        nonce = self.client.request("POST", "/api/sudo/acquire", {"password": pw}).get("nonce")
        if not nonce:
            await self._ask(Dialog(T["cfgmgr.title"], escape_markup(T["toast.error"]), cancel=None))
            return
        r = self.client.request("POST", "/api/symlink/retarget", {"sudo_nonce": nonce})
        if r.get("error"):
            await self._ask(Dialog(T["cfgmgr.title"], escape_markup(t_err(r["error"]) or T["toast.error"]),
                                   cancel=None))

    async def _make_own(self, entry: dict) -> bool:
        """configs.js _makeOwn: only when it fits this machine."""
        if not await self._ask(Dialog(T["cfgmgr.title"], escape_markup(tr("cfgmgr.makeOwnAsk",
                                                                           entry.get("name"))),
                                      ok=T["cfgmgr.makeOwn"])):
            return False
        check = lambda: self.client.request("GET", "/api/hardware/check?as_own=1")   # noqa: E731
        d = check()
        if d.get("allowed") is False:
            v = await self._ask(Choice(T["hostRead.askTitle"], escape_markup(T["cfgmgr.askHardware"]),
                                       [("cancel", T["dialog.cancel"]), ("once", T["hostRead.once"]),
                                        ("always", T["hostRead.release"])]))
            if v == "once":
                self.client.read_once.add("read_host_hardware")
            elif v == "always":
                if self.client.request("PATCH", "/api/app/settings",
                                       {"read_host_hardware": True}).get("error"):
                    self.notify(T["toast.error"], severity="error")
                    return False
            else:
                return False
            d = check()
        if d.get("blocking"):
            await self._ask(HardwareCheck(self.client, d))
            d = check()
        if not d or d.get("allowed") is False or d.get("blocking"):
            await self._ask(Dialog(T["cfgmgr.title"], escape_markup(T["cfgmgr.notFitting"]), cancel=None))
            return False
        r = self.client.request("POST", "/api/configs/make-own")
        if r.get("error"):
            await self._ask(Dialog(T["cfgmgr.title"], escape_markup(t_err(r["error"]) or T["toast.error"]),
                                   cancel=None))
            return False
        await self._offer_etc_retarget()
        await self._ask(Dialog(T["cfgmgr.title"], escape_markup(T["cfgmgr.madeOwn"]), cancel=None))
        await self._reload_session()
        return True

    # ── Real files and forms (step 5)
    def _load_files(self) -> None:
        """The file tree of the config, as the web shows it (/api/files)."""
        try:
            res = self.client.files()
            conf = self.client.settings("config")
            self.hosts_dir = conf.get("hosts_dir") or "hosts"
            self.panel_default = conf.get("panel_default") or "p"
        except ApiError as err:
            self._info(f"[$error]✗ {T['term.filesNotRead']}[/] {t_err(err.code)}")
            return
        home = str(pathlib.Path.home())
        root = res.get("root", "")
        self.root = "~" + root[len(home):] if root.startswith(home) else root
        picker = self.m("#file-picker", FilePicker)
        name = root.rstrip("/").rsplit("/", 1)[-1] or T["sidebar.rootLabel"]
        picker.reset(name + "/")
        picker.show_root = True             # the web's first row: its menu is the config's
        picker.root.nico_entry = {"path": "", "name": name, "type": "dir", "is_root": True}

        def add(node, entries):
            for e in entries:
                if e.get("type") == "dir":
                    child = node.add(e["name"] + "/", data=None)
                    add(child, e.get("children", []))
                else:
                    child = node.add_leaf(e["name"], data=e["path"])
                child.nico_entry = {k: e.get(k) for k in ("path", "name", "type")}
        add(picker.root, res.get("tree", []))
        picker.root.expand()
        self._refresh_title()

    def _host_of(self, path: str) -> str | None:
        """The host whose default.nix this is (the web's host mode), or None."""
        m = re.fullmatch(re.escape(self.hosts_dir.strip("/")) + r"/([^/]+)/default\.nix", path)
        return m.group(1) if m else None

    def _has_form(self, path: str) -> bool:
        return path == REAL_FILE or self._host_of(path) is not None

    def _fill_chapters(self, tree: Tree, sections: dict) -> None:
        self.sections = sections
        tree.clear()
        for chapter, subs in self._filtered(sections).items():
            node = tree.root.add(chapter, data=None)
            for sub in subs:
                node.add_leaf(sub, data=(chapter, sub))

    # ── Section filter (preview.js updateSectionVisibility, ui.js sec-filter)
    def _sec_cfg(self) -> dict:
        if self.sec_cfg is None:
            d = self.client.request("GET", "/api/app/settings") if self.client is not None else {}
            self.sec_cfg = {"filter": d.get("section_filter") if isinstance(d.get("section_filter"), str)
                            else "all",
                            "hidden": d.get("hidden_sections") if isinstance(d.get("hidden_sections"), list)
                            else []}
        return self.sec_cfg

    def _chapter_used(self, chapter: str) -> bool:
        """preview.js isSectionEmpty, inverted: a value in a visible field."""
        if CHAPTER_CODES.get(chapter) == "SYST":
            return True
        shown, v = self._shown_map(), self.values
        for fields in SECTIONS[chapter].values():
            for f in fields:
                key, kind = f[0], f[2]
                if not shown.get(key, True):
                    continue
                val = v.get(key)
                if kind == "switch":
                    used = bool(val)
                elif kind == "select":
                    used = bool(val) and val != "none"
                elif kind in ("text", "textarea", "number"):
                    used = val is not None and str(val).strip() != ""
                else:                       # lists: users, packages, ...
                    used = bool(val)
                if used:
                    return True
        return False

    def _filtered(self, sections: dict) -> dict:
        """The chapters the filter leaves - only the configuration form
        has the filter, as in the web."""
        if sections is not SECTIONS or self.form is None:
            return sections
        cfg = self._sec_cfg()
        if cfg["filter"] == "non-empty":
            return {k: s for k, s in sections.items() if self._chapter_used(k)}
        if cfg["filter"] == "settings":
            return {k: s for k, s in sections.items()
                    if CHAPTER_CODES.get(k) not in cfg["hidden"] or self._chapter_used(k)}
        return sections

    def _apply_section_filter(self) -> None:
        if self.sections is not SECTIONS:
            return
        tree = self.m("#chapters", Tree)
        cur = tree.cursor_node
        label = str(cur.label) if cur is not None else None
        self._fill_chapters(tree, SECTIONS)
        line = next((i for i, n in enumerate(tree.root.children) if str(n.label) == label), 0)
        tree.cursor_line = line

    async def _section_filter_menu(self) -> None:
        """ui.js sec-filter dropdown: three choices, the current one marked."""
        cur = self._sec_cfg()["filter"]
        rows = [(k, ("● " if k == cur else "  ") + T[lbl]) for k, lbl in
                (("all", "sections.filterAll"), ("non-empty", "sections.filterNonEmpty"),
                 ("settings", "sections.filterSettings"))]
        v = await self._ask(PickList(T["sections.filterTitle"], rows))
        if not v:
            return
        self.sec_cfg["filter"] = v
        self.client.request("PATCH", "/api/app/settings", {"section_filter": v})
        self._apply_section_filter()

    def _open_file(self, path: str) -> None:
        """Open a file: with panel fields its form, otherwise its content."""
        self._hm_flush()
        self.current_file = path
        self.form = None
        self.hm = None
        self.fl = None
        sections = SECTIONS
        try:
            data = self.client.file(path)
        except ApiError as err:
            data = {"content": f"# {path}: {err.code}\n"}
        # sidebar.js _renderFileIntoView: a file NiCo cannot represent, or
        # one in text mode (#r, default r, pro mode), shows only its text.
        self.unmappable = bool(data.get("unmappable"))
        self.file_type = data.get("file_type")
        text_only = bool(data.get("unmappable")) or \
            panel_mode(data.get("content", ""), self.panel_default) == "r"
        self.text_reason = (data.get("unmappable_reason") or "unmappable") \
            if data.get("unmappable") else ("text" if text_only else None)
        self.raw = None
        panel_type = data.get("file_type") in ("co", "fl", "hm")
        if data.get("outside") and self.client is not None:
            if not text_only:
                # save.js resolveOutside (Fall A): nothing is shown in a
                # form - and so nothing saved from one - before the answer.
                self.code_text = data.get("content", "")
                self.text_reason = "outside"
                self.push_screen(Restructure(path, self.client),
                                 lambda c: self._restructure_answer(path, c))
                self._refresh_code()
                self._refresh_title()
                self.call_after_refresh(self._show_text_hint)
                return
            # showOutsideNotice: text mode, each time it opens (as the web)
            self.push_screen(Dialog(T["outside.title"],
                                    f"{path}\n\n{T['restructure.rawNotice']}", cancel=None))
        if self._has_form(path) and not text_only:
            self._load_form()
        else:
            self.code_text = data.get("content", "")
            if "error" not in data and data.get("content") is not None and \
                    (text_only or not panel_type):
                header, body = split_nico_header(self.code_text)
                self.raw = {"path": path, "header": header, "orig": body,
                            "base": data.get("_base")}
            if data.get("file_type") == "fl" and not text_only and self._fl_load(path, data):
                sections = fl_sections()
            elif data.get("file_type") == "hm" and not text_only:
                vals = hm_read(self.code_text)
                self.hm = {"path": path, "shell": vals.pop("_shell")}
                self.values.update(vals)
                self.saved.update(vals)
                sections = hm_sections(self.hm["shell"])
        if sections is not self.sections:
            self._fill_chapters(self.m("#chapters", Tree), sections)
            self.m("#chapters", Tree).cursor_line = 0
        else:
            self._apply_section_filter()      # the form's values decide
        self._refresh_code()
        self._refresh_title()
        self._sync_panel_toggle()
        if self.form is None and self.hm is None and self.fl is None:
            self.call_after_refresh(self._show_text_hint)

    def _sync_panel_toggle(self) -> None:
        """sidebar.js _updatePanelToggle: only for co, fl and hm files, not in
        pro mode and not for a file NiCo cannot represent; on = panel."""
        if self.client is None:
            return
        show = self.file_type in ("co", "fl", "hm") and self.panel_default != "x" \
            and not self.unmappable
        self.m("#panel-row").display = show
        on = self.text_reason is None
        sw = self.m("#panel-toggle", Switch)
        with sw.prevent(Switch.Changed):
            sw.value = on
        self.m("#panel-toggle-label", Static).update(
            T["panelToggle.panel" if on else "panelToggle.off"])

    async def _toggle_panel(self, to_panel: bool) -> None:
        """sidebar.js panel-toggle change: panel → text saves the panel first
        (a co file even unchanged); text → panel saves the text, then asks
        whether the panel would rebuild the file (panel-check)."""
        path = self.current_file
        if self.toggle_busy:
            return
        self.toggle_busy = True
        try:
            if not to_panel:
                self._hm_flush()
                ok = not self.hm_failed
                if ok and self._fl_dirty():
                    ok = await self._fl_save()
                if ok and self.form is not None and (self._real_changes()
                                                     or self.file_type == "co"):
                    ok = await self._write_form()
                if not ok:
                    self.notify(T["toast.error"], severity="error")
                    self._sync_panel_toggle()
                    return
            else:
                step = await self._check_before_panel(path)
                if step != "go":
                    if step == "stay":
                        self._sync_panel_toggle()
                    return
            body = {"path": path, "mode": "p" if to_panel else "r"}
            if self.raw is not None and self.raw["path"] == path:
                text = self.m("#raw-editor", TextArea).text
                body["content"] = self.raw["header"] + "\n" + text if self.raw["header"] else text
            try:
                d = self.client.post("/api/file/panel-mode", body)
            except ApiError as err:
                d = {"error": err.code}
            if d.get("error"):
                self.notify(T["panelToggle.brixError"] if d["error"] == "ERR_BRIX_INCOMPLETE"
                            else t_err(d["error"]), severity="error")
                self._sync_panel_toggle()
                return
            self.m("#raw-editor", TextArea)._nico_path = None
            await self._clear_fields()
            self._open_file(path)
        finally:
            self.toggle_busy = False

    async def _check_before_panel(self, path: str) -> str:
        """sidebar.js _checkBeforePanel: 'go', 'done' or 'stay'."""
        if self.raw is not None and self.raw["path"] == path:
            if self._raw_dirty() and not await self._save_raw():
                return "stay"
            if self.unmappable:
                return "stay"
        try:
            check = self.client.get(f"/api/file/panel-check?path={urllib.parse.quote(path)}")
        except ApiError:
            check = {}
        if not check.get("changes"):
            return "go"
        choice = await self._ask(Restructure(path, self.client, switching=True,
                                             outside=bool(check.get("outside"))))
        if choice != "restructure":
            return "stay"
        # save.js _askRestructure, switching: into panel mode first, then rebuild
        try:
            m = self.client.post("/api/file/panel-mode", {"path": path, "mode": "p"})
            if not m.get("ok"):
                raise ApiError(m.get("error") or "ERR_UNKNOWN")
            d = self.client.post("/api/file/restructure", {"path": path})
            if not d.get("success"):
                raise ApiError(d.get("error") or "ERR_UNKNOWN")
        except ApiError as err:
            self.notify(T["panelToggle.brixError"] if err.code == "ERR_BRIX_INCOMPLETE"
                        else t_err(err.code), severity="error")
            return "stay"
        if d.get("backup") == "zip":
            self.notify(T["restructure.doneZip"].replace("{0}", str(d.get("zip"))))
        elif d.get("backup") == "git":
            self.notify(T["restructure.doneGit"])
        self.m("#raw-editor", TextArea)._nico_path = None
        await self._clear_fields()
        self._open_file(path)
        return "done"

    async def _show_text_hint(self) -> None:
        """sidebar.js _showLeftPanel('panel-off'/'raw'): without a panel the
        left side says why at once, not only after a chapter is chosen."""
        if self.form is None and self.hm is None and self.fl is None and not self.editing:
            box = self.m("#fields", FieldBox)
            await box.remove_children()
            await box.mount(Static(self._text_hint(), classes="placeholder"))

    def _restructure_answer(self, path: str, choice: str | None) -> None:
        """save.js _askRestructure after the answer: rebuilt for the panel
        (with checkpoint or ZIP), or kept as it is in text mode."""
        try:
            if choice == "restructure":
                d = self.client.post("/api/file/restructure", {"path": path})
                if not d.get("success"):
                    raise ApiError(d.get("error") or "ERR_UNKNOWN")
                if d.get("backup") == "zip":
                    self.notify(T["restructure.doneZip"].replace("{0}", str(d.get("zip"))))
                elif d.get("backup") == "git":
                    self.notify(T["restructure.doneGit"])
            else:
                d = self.client.post("/api/file/panel-mode", {"path": path, "mode": "r"})
                if not d.get("ok"):
                    raise ApiError(d.get("error") or "ERR_UNKNOWN")
        except ApiError as err:
            self.notify(t_err(err.code), severity="error")
            return
        if self.current_file == path:
            self._open_file(path)

    def _text_hint(self) -> str:
        """sidebar.js _showLeftPanel / _setUnmappableText: why only the text
        is shown, in the web's words."""
        r = self.text_reason
        if r == "outside":
            return T["restructure.outsideNote"]
        if r is None:
            if self.raw is None:
                return NO_FORM
            # sidebar.js: the hardware warning instead of the regular hint
            if self.raw["path"].split("/")[-1] == "hardware-configuration.nix":
                return f"[$warning]{T['sidebar.hwWarnIcon']} {T['sidebar.hwWarnText']}[/]"
            return T["sidebar.rawPanelHint"]
        if r == "text":
            # sidebar.js panel-off-source: where text mode comes from
            src = "panelToggle.sourceFile" if re.search(
                r"^# nico-version: (?:[a-z]+#)?[0-9a-f]{8}#[pr]", self.code_text, re.M) \
                else "panelToggle.sourceSettings"
            return T["sidebar.panelOffHint"] + ("" if self.panel_default == "x"
                                                  else f"\n\n[$text-muted]{T[src]}[/]")
        if isinstance(r, dict) and r.get("kind") == "parse":
            return (T["sidebar.unmappableParseLine"].replace("{0}", str(r["line"]))
                    if r.get("line") else T["sidebar.unmappableParse"]) + \
                (f"\n\n{r['message']}" if r.get("message") else "")
        if isinstance(r, dict) and r.get("kind") == "bricks":
            return T["sidebar.unmappableBricks"].replace("{0}", ", ".join(r.get("names") or []))
        return T["sidebar.unmappableHint"]

    # ── flake.nix panel (sidebar.js _populateFlakeFormFromFile, _flakeSave)
    def _fl_load(self, path: str, data: dict) -> bool:
        try:
            parsed = self.client.post("/api/parse/flake", {"content": data.get("content", "")})
        except ApiError:
            return False
        if parsed.get("error"):
            return False
        vals = dict(FL_DEFAULTS)
        for k, fk in FL_KEYS.items():
            if fk in parsed and parsed[fk] is not None:
                vals[k] = parsed[fk]
        vals["flf_hosts"] = self._fl_hosts()
        self._fl_channels_load()
        self.fl = {"path": path, "base": data.get("_base")}
        self.values.update(vals)
        self.saved.update(copy.deepcopy(vals))
        return True

    def _fl_hosts(self) -> list[str]:
        try:
            d = self.client.flake_hosts()
        except ApiError:
            return []
        if not d.get("flake_mode"):
            return []
        return [h if isinstance(h, str) else h.get("name", "") for h in d.get("hosts") or []
                if (h if isinstance(h, str) else h.get("name"))]

    def _fl_channels_load(self) -> None:
        """sidebar.js _loadNixpkgsChannelOptions: the network list only with
        the user's release; otherwise the built-in one and the button."""
        try:
            d = self.client.get("/api/nixos/channels")
        except ApiError:
            d = {}
        self.fl_channels = list(d.get("channels") or [])
        self.fl_channel_source = d.get("source", "")

    def _fl_options(self, key: str) -> list[tuple[str, str]]:
        cur = str(self.values.get(key) or "")
        opts = list(FL_ARCHS if key == "flf_arch" else self.fl_channels)
        if cur and cur not in opts:
            opts.insert(0 if key == "flf_channel" else len(opts), cur)
        return [(o, o) for o in opts]

    def _fl_form(self) -> dict:
        """sidebar.js _getFlakeFormData."""
        out = {fk: self.values[k] for k, fk in FL_KEYS.items()}
        out["flake_hosts"] = [{"name": n} for n in self.values.get("flf_hosts") or []]
        return out

    def _fl_preview(self) -> None:
        try:
            d = self.client.post("/api/preview/flake", self._fl_form())
        except ApiError:
            return
        if d.get("flake_nix"):
            self.code_text = d["flake_nix"]
            self._refresh_code()

    def _fl_dirty(self) -> bool:
        return self.fl is not None and any(self.values[k] != self.saved[k]
                                           for k in list(FL_KEYS) + ["flf_hosts"])

    async def _fl_save(self, overwrite: bool = False) -> bool:
        """sidebar.js _flakeSave: only when changed; changed outside asks."""
        if not self._fl_dirty():
            return True
        body = {**self._fl_form(), "_base": self.fl["base"]}
        if overwrite:
            body["_overwrite"] = True
        try:
            d = self.client.post("/api/config/flake", body)
        except ApiError as err:
            d = {"error": err.code}
        if d.get("error") == "ERR_CHANGED_OUTSIDE" and not overwrite:
            choice = await self._ask(OutsideText(self.fl["path"], self.client,
                                                 self.fl["base"], False))
            if choice == "overwrite":
                return await self._fl_save(overwrite=True)
            for k in list(FL_KEYS) + ["flf_hosts"]:
                self.values[k] = copy.deepcopy(self.saved[k])
            self._open_file(self.fl["path"])
            await self._clear_fields()
            self.notify(T["outside.reloaded"])
            return False
        if not d.get("success"):
            self.notify(t_err(d.get("error")), severity="error")
            return False
        if d.get("_base"):
            self.fl["base"] = d["_base"]
        for k in list(FL_KEYS) + ["flf_hosts"]:
            self.saved[k] = copy.deepcopy(self.values[k])
        self._refresh_title()
        return True

    async def _fl_host_add(self, name: str) -> None:
        """sidebar.js _bindAddHost doAdd: written at once by the route."""
        name = name.strip()
        if not name:
            return
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", name):
            self.notify(T["fl.hosts.errInvalidName"], severity="error")
            return
        try:
            j = self.client.post("/api/flake/host/add", {"name": name})
        except ApiError as err:
            j = {"error": err.code}
        if j.get("error") == "ERR_HOST_EXISTS":
            self.notify(T["fl.hosts.errExists"], severity="error")
            return
        if j.get("error"):
            self.notify(t_err(j["error"]), severity="error")
            return
        await self._fl_hosts_refresh()

    async def _fl_host_delete(self, name: str) -> None:
        ok = await self._ask(Dialog(T["fl.hosts.deleteTitle"],
                                    T["fl.hosts.deleteConfirm"].replace("{name}", name),
                                    ok=T["dialog.ok"]))
        if not ok:
            return
        try:
            j = self.client.post("/api/flake/host/delete", {"name": name})
        except ApiError as err:
            j = {"error": err.code}
        if j.get("error"):
            self.notify(t_err(j["error"]), severity="error")
            return
        await self._fl_hosts_refresh()

    async def _fl_hosts_refresh(self) -> None:
        hosts = self._fl_hosts()
        self.values["flf_hosts"] = hosts
        self.saved["flf_hosts"] = list(hosts)     # the route wrote them already
        try:
            self.fl["base"] = self.client.file(self.fl["path"]).get("_base") or self.fl["base"]
        except ApiError:
            pass
        for box in self.m("#fields").query("#list-flf_hosts"):
            await box.remove_children()
            await box.mount_all(self._list_rows("flf_hosts"))
        # The web renders the list anew: the add line closed and empty
        for w in self.m("#fields").query("#fh-add-input"):
            w.value = ""
        for w in self.m("#fields").query("#fh-add-inline"):
            w.display = False
        for w in self.m("#fields").query("#fh-add-btn"):
            w.parent.display = True
        self._fl_preview()

    async def _fl_release_channels(self) -> None:
        """core.js askHostRead('read_net_channels'): once or always."""
        v = await self._ask(Choice(T["hostRead.askTitle"], T["hostRead.askChannels"],
                                   [("cancel", T["dialog.cancel"]),
                                    ("once", T["hostRead.once"]),
                                    ("always", T["hostRead.release"])]))
        if v == "once":
            self.client.read_once.add("read_net_channels")
        elif v == "always":
            try:
                self.client.save_setting("machine", "read_net_channels", True)
            except ApiError:
                self.notify(T["toast.error"], severity="error")
                return
        else:
            return
        self._fl_channels_load()
        for w in self.m("#fields").query("#f-flf_channel"):
            w.set_options(self._fl_options("flf_channel"))
            with w.prevent(Select.Changed):
                w.value = self.values["flf_channel"]
        for w in self.m("#fields").query("#fl-channel-net"):
            w.display = self.fl_channel_source == "off"

    # ── Home Manager file panel: autosave as sidebar.js (_doHmSave)
    def _hm_payload(self) -> dict:
        v = self.values
        body = {"path": self.hm["path"],
                "args": [a.strip() for a in v["hmf_args"] if a.strip()],
                "username": v["hmf_username"], "home_dir": v["hmf_home_dir"],
                "state_version": v["hmf_state_version"], "hm_enable": bool(v["hmf_enable"]),
                "packages": v["hmf_packages"].split()}
        if self.hm["shell"]:
            body["shell_init_extra"] = v["hmf_init_extra"]
        return body

    def _hm_changed(self) -> None:
        """A change in the HM panel: save 0.8 s after the last one."""
        if self.hm_timer is not None:
            self.hm_timer.stop()
        self.hm_pending = (self._hm_payload(),
                           {k: copy.deepcopy(v) for k, v in self.values.items()
                            if k.startswith("hmf_")})
        self.hm_timer = self.set_timer(0.8, self._hm_save)
        self._refresh_title()

    def _hm_flush(self) -> None:
        """sidebar.js _hmFlushPendingSave: a pending save of the open file
        runs now, before another file is shown (incident 2026-07-12)."""
        if self.hm_timer is not None:
            self.hm_timer.stop()
            self._hm_save()

    def _hm_save(self) -> None:
        self.hm_timer = None
        pending, self.hm_pending = self.hm_pending, None
        if pending is None:
            return
        body, snap = pending
        try:
            data = self.client.hm_patch(body)
        except ApiError as err:
            data = {"error": err.code}
        if data.get("success"):
            if self.hm is not None and self.hm["path"] == body["path"]:
                self.code_text = data.get("content", self.code_text)
                self._refresh_code()
            self.saved.update(snap)          # what went to disk; later typing stays dirty
            self.hm_failed = False
            self.notify(T["hm.saved"])
        else:
            self.hm_failed = True
            self.hm_pending = pending          # still unsaved: F2 or the next change retries
            self.notify(t_err(data.get("error")), severity="error")
        self._refresh_title()

    def _load_form(self) -> None:
        """Read the open file's form from the server: real fields, base, code."""
        path = self.current_file
        try:
            form = self.client.parse_form(path)
        except ApiError as err:
            self._info(f"[$error]✗ {tr('term.fileNotRead', path)}[/] {t_err(err.code)}")
            return
        if form.get("error"):
            self._info(f"[$error]✗ {path}:[/] {form['error']}")
            return
        self.form = form
        multi = form.get("desktop_environment") == "multi"
        chosen = form.get("desktop_environments") or []
        for key in REAL_FIELDS:
            if key.startswith("de_"):
                value = multi and key[3:] in chosen
            elif key.startswith("font_"):
                value = key[5:] in (form.get("fonts") or [])
            else:
                value = form.get(key, "")
                if isinstance(value, (list, dict)):
                    value = copy.deepcopy(value)
            self.saved[key] = self.values[key] = value
        # As form.js populateFormFromData: the primary user from the flat
        # fields, then extra_users - one card each.
        groups = form.get("user_groups")
        primary = {"username": form.get("username") or "",
                   "description": form.get("user_description") or "",
                   "initial_password": form.get("user_initial_password") or "",
                   "hashed_password": form.get("user_initial_hashed_password") or "",
                   "uid": str(form.get("user_uid") or ""),
                   "groups": list(DEFAULT_USER_GROUPS if groups is None else groups),
                   "shell": form.get("user_shell") or "bash",
                   "extra_nix": form.get("user_extra_nix") or ""}
        users = [primary] + copy.deepcopy(form.get("extra_users") or [])
        for u in users:
            u["uid"] = str(u.get("uid") or "")
            u["groups"] = list(DEFAULT_USER_GROUPS if u.get("groups") is None else u["groups"])
            # users.js _userCard: a password or a hash; store as hash on
            # unless the file has the password as plain text.
            u["hashed_password"] = u.get("hashed_password") or ""
            u["_has_pw"] = bool(u.get("initial_password") or u["hashed_password"])
            u["_hash"] = not u.get("initial_password")
            u["_both"] = bool(u["hashed_password"] and u.get("initial_password"))
        self.saved["users"] = self.values["users"] = users
        self.user_open = set()          # users.js: every card starts closed
        # As form.js populateFormFromData: a font without a switch goes to
        # "Weitere" (otherwise the next save drops it, fixed 2026-12-26).
        known = {value for value, _label in FONTS}
        lines = [l.strip() for l in str(self.values.get("fonts_extra") or "").splitlines()
                 if l.strip()]
        lines += [f for f in form.get("fonts") or [] if f not in known and f not in lines]
        self.saved["fonts_extra"] = self.values["fonts_extra"] = "\n".join(lines)
        # As form.js setDesktopData: a stored login screen counts as chosen.
        self.dm_touched = multi
        self.last_single = "none" if multi else form.get("desktop_environment", "none")
        self.gnome_elsewhere = None     # fetched again for this file
        self.gnome_added = False
        self._preview()
        self._refresh_title()

    def _state_version_hint(self) -> str:
        """The web's hint under stateVersion (form.js updateStateVersionHint):
        in a flake with two hosts or more the value belongs in the host files."""
        try:
            data = self.client.state_version_hosts()
        except ApiError:
            return ""
        if not data.get("per_host"):
            return ""
        host = self._host_of(self.current_file)
        if host:
            return T["field.stateVersionHostOwn"].replace("{0}", host)
        hosts = data.get("hosts") or []
        with_value = ", ".join(f"{h['host']} {h['value']}" for h in hosts if h.get("value")) or "–"
        without = ", ".join(h["host"] for h in hosts if not h.get("value")) or "–"
        return T["field.stateVersionPerHost"].replace("{0}", with_value).replace("{1}", without)

    def _form_out(self) -> dict:
        """The form as the web sends it (form.js getFormData): the open
        file's form with the real fields; the desktop switches as a list."""
        form = {**self.form, **{k: self.values[k] for k in REAL_FIELDS
                                if not k.startswith(("de_", "font_")) and k != "users"}}
        users = [{"username": u.get("username", "").strip(),
                  "description": u.get("description", "").strip(),
                  **self._user_passwords(u),
                  "uid": str(u.get("uid", "")).strip(),
                  "groups": list(u.get("groups") or []),
                  "shell": u.get("shell") or "bash",
                  "extra_nix": u.get("extra_nix", "").strip()}
                 for u in self.values.get("users") or []]
        primary = users[0] if users else {}
        form.update(username=primary.get("username", ""),
                    user_description=primary.get("description", ""),
                    user_initial_password=primary.get("initial_password", ""),
                    user_initial_hashed_password=primary.get("hashed_password", ""),
                    user_uid=primary.get("uid", ""),
                    user_groups=primary.get("groups", list(DEFAULT_USER_GROUPS)),
                    user_groups_extra="", user_shell=primary.get("shell", "bash"),
                    user_extra_nix=primary.get("extra_nix", ""), extra_users=users[1:])
        # form.js: the ticked checkboxes, in their order on the page
        form["fonts"] = [value for value, _label in FONTS if self.values[f"font_{value}"]]
        # form.js getFormData sends these only with their switch on
        if not form.get("appimage"):
            form["appimage_libs"] = ""
        if not form.get("firefox"):
            form.update(firefox_lang_packs="", firefox_prefs="")
        if not form.get("flatpak_enable"):
            form["flatpak_remotes"] = []
        if form.get("desktop_environment") == "multi":
            form["desktop_environments"] = [d for d in DE_KEYS if self.values[f"de_{d}"]]
        else:
            form.update(desktop_environments=[], display_manager="", ssh_askpass="")
        return form

    def _set_value(self, key: str, value) -> None:
        """Set a field from code: the value first, then its widget - the
        change event that follows finds nothing new and does nothing."""
        self.values[key] = value
        for w in self.m("#fields").query(f"#f-{key}"):
            w.value = value

    def _side_effects(self, key: str) -> None:
        """What the web does on a change (form.js onDesktopChange,
        syncDesktopChoice)."""
        v = self.values
        if key == "desktop_environment":
            if v[key] == "multi":
                # "Mehrere" starts from the desktop chosen so far.
                for d in DE_KEYS:
                    self._set_value(f"de_{d}", d == self.last_single)
                self._set_value("ssh_askpass", "")
                self.dm_touched = False
            else:
                self.last_single = v[key]
        if key == "display_manager":
            self.dm_touched = True
        if (key == "desktop_environment" or key.startswith("de_")) \
                and v.get("desktop_environment") == "multi" \
                and not self.dm_touched:
            first = next((d for d in DE_KEYS if v[f"de_{d}"] and d in DE_DEFAULT_DM), None)
            self._set_value("display_manager", DE_DEFAULT_DM[first] if first else "")

    def _sync_rows(self) -> None:
        """Rows and hints that depend on other fields, as the web shows and
        hides them."""
        box = self.m("#fields")
        v = self.values
        multi = v.get("desktop_environment") == "multi"
        chosen = {d for d in DE_KEYS if v.get(f"de_{d}")}
        for key, show in self._shown_map().items():
            for row in box.query(f"#row-{key}"):
                row.display = show
        self._sync_hints(box, multi, chosen)

    def _shown_map(self) -> dict:
        """Which dependent rows show (key → bool), for the rows and for the
        section filter (preview.js isSectionEmpty skips hidden fields)."""
        v = self.values
        multi = v.get("desktop_environment") == "multi"
        chosen = {d for d in DE_KEYS if v.get(f"de_{d}")}
        shown = {f"de_{d}": multi for d in DE_KEYS}
        shown.update(display_manager=multi,
                     ssh_askpass=multi and {"gnome", "kde"} <= chosen,
                     tmp_tmpfs_size=bool(v.get("tmp_use_tmpfs")),
                     firewall_tcp_ports=bool(v.get("firewall_tcp_enable")),
                     firewall_udp_ports=bool(v.get("firewall_udp_enable")),
                     plymouth_theme=bool(v.get("plymouth_enabled")),
                     nix_gc_frequency=bool(v.get("nix_gc")),
                     nix_gc_age=bool(v.get("nix_gc")),
                     auto_upgrade_operation=bool(v.get("auto_upgrade")),
                     auto_upgrade_nopass=bool(v.get("auto_upgrade")),
                     boot_kernel_manual=(v.get("boot_kernel") == "manual"
                                         and not (self.form or {}).get("boot_kernel_in_brick")),
                     boot_config_limit=(v.get("boot_loader", "none") != "none"
                                        and bool(v.get("boot_config_limit_enabled"))),
                     btrfs_balance_frequency=bool(v.get("btrfs_balance")),
                     btrfs_balance_dusage=bool(v.get("btrfs_balance")),
                     btrfs_balance_musage=bool(v.get("btrfs_balance")))
        loader = v.get("boot_loader", "none") != "none"   # form.js toggleBootEfiOptions
        shown.update(boot_efi_can_touch=loader, boot_efi_mount_point=loader,
                     boot_config_limit_enabled=loader)
        shown.update({k: bool(v.get(parent)) for k, parent in PLAIN_PARENT.items()})
        # sidebar.js _updateFlakeHmVisibility
        shown.update(flf_hm_follows=bool(v.get("flf_hm_input")),
                     flf_hm_module=bool(v.get("flf_hm_input")))
        return shown

    def _sync_hints(self, box, multi: bool, chosen: set) -> None:
        v = self.values
        for w in box.query("#desktop-conflict"):
            w.display = multi and any(a in chosen and b in chosen for a, b in DE_CONFLICTS)
        tmpfs = bool(v.get("tmp_use_tmpfs"))
        for w in box.query("#gnome-ind"):
            self._sync_gnome_hint(w)
        for w in box.query("#auto-upgrade-missing"):
            # Asked again only when the switch changed, not on every key.
            if getattr(w, "asked_for", None) != v.get("auto_upgrade"):
                w.asked_for = v.get("auto_upgrade")
                self._auto_upgrade_hint(w)
        for w in box.query("#tmp-clean-hint"):
            w.display = tmpfs
        for w in box.query("#f-tmp_clean_on_boot"):
            w.disabled = tmpfs        # keeps its value, as the web greys it out

    def _sync_gnome_hint(self, box) -> None:
        """form.js syncGnomeIndicatorHint: GNOME and updates from the remote
        need the AppIndicator extension for NiCo Tray's icon. What the
        host's other files say is fetched once per open file."""
        if self.gnome_elsewhere is None:
            self.gnome_elsewhere = {}
            if self.client is not None and self.form is not None:
                try:
                    self.gnome_elsewhere = self.client.gnome_indicator_context(
                        self._host_of(self.current_file) or "", self.current_file)
                except ApiError:
                    pass
        el, v = self.gnome_elsewhere, self.values
        de = v.get("desktop_environment")
        gnome = de == "gnome" or (de == "multi" and v.get("de_gnome")) or el.get("gnome")
        upgrade = v.get("auto_upgrade") or el.get("upgrade")
        listed = any(p["attr"] == GNOME_INDICATOR_PKG for p in v.get("packages") or [])
        if not listed:
            self.gnome_added = False
        show = bool(gnome and upgrade and not (el.get("indicator") and not self.gnome_added)
                    and (not listed or self.gnome_added))
        box.display = show
        if show:
            box.query_one("#gnome-ind-text", Static).update(T[
                "field.gnomeIndicatorAdded" if self.gnome_added else "field.gnomeIndicatorHint"])
            box.query_one("#gnome-ind-btn").display = not self.gnome_added

    def _auto_upgrade_hint(self, w) -> None:
        """form.js under the update switch: what this machine still lacks
        (/etc/nixos, a remote). Asked only while the switch is on."""
        if not self.values.get("auto_upgrade"):
            w.display = False
            return
        try:
            missing = self.client.auto_upgrade_ready().get("missing") or []
        except ApiError:
            w.display = False
            return
        lines = []
        if "etc_nixos" in missing:
            where = " → ".join(T[k] for k in ("admin.title", "admin.settings.rubrikGeneral",
                                                 "admin.adm.symlinkLabel"))
            lines.append(T["autoUpgrade.needLink"].replace("{0}", where))
        if "remote" in missing:
            lines.append(T["autoUpgrade.needRemote"])
        w.update(" ".join(lines))
        w.display = bool(lines)

    def _flake_create_hint(self) -> str:
        """save.js refreshFlakeCreateRow: configuration.nix of a config
        without flake.nix. The web shows a button there too."""
        if self.current_file != "configuration.nix":
            return ""
        try:
            return T["flake.createHint"] if self.client.flake_hosts().get("flake_mode") is False else ""
        except ApiError:
            return ""

    def _fs_hint(self) -> str:
        """form.js updateFsHint: the running machine has no btrfs. Speaks
        only for the machine NiCo runs on."""
        try:
            data = self.client.status()
        except ApiError:
            return ""
        fstype = data.get("root_fstype") or ""
        host = self._host_of(self.current_file)
        if not fstype or fstype == "btrfs" or (host and data.get("running_host")
                                                and host != data["running_host"]):
            return ""
        return T["field.fsNonBtrfsHint"].replace("{0}", fstype)

    def _real_changes(self) -> dict:
        return {k: self.values[k] for k in REAL_FIELDS if self.values[k] != self.saved[k]}

    def _preview(self) -> None:
        """Code column: the file as the form would write it (server)."""
        if self.form is None:
            return
        form = self._form_out()
        # preview.js _pendingHashes: typed, not yet hashed - only here, never
        # in what is saved.
        for i, u in enumerate(self.values.get("users") or []):
            if u.get("_has_pw") and u.get("_hash", True) and u.get("initial_password"):
                if i == 0:
                    form["user_initial_hashed_password"] = PW_PENDING
                else:
                    form["extra_users"][i - 1]["hashed_password"] = PW_PENDING
        try:
            self.code_text = self.client.preview(form, self.current_file).replace(
                f'"{PW_PENDING}";', f'"…";  # {T["field.userPassPending"]}')
        except ApiError as err:
            self._info(f"[$error]✗ {T['term.preview']}[/] {t_err(err.code)}")
            return
        self._refresh_code()

    def on_resize(self, event) -> None:
        self._layout()
        self._refresh_title()

    def _narrow(self) -> bool:
        return self.size.width < NARROW

    def _layout(self) -> None:
        """Wide: three columns side by side. Narrow: only the column with
        the cursor; the others with Enter/Esc/F3 or Ctrl+←/→."""
        narrow = self._narrow()
        tall = self.size.width >= TALL_KEYS[0] and self.size.height >= TALL_KEYS[1]
        texts = [len(k) + 1 + len(sh if narrow else lb) for k, lb, _a, sh in KEYS]
        n = len(KEYS)
        # Give up the inner padding first, the gap between buttons last.
        width, gaps = self.size.width, n - 1
        tight = sum(texts) + 2 * n + gaps > width
        spaced = sum(texts) + (0 if tight else 2 * n) + gaps <= width
        for name in PANES:
            w = self.m(f"#{name}")
            w.display = not narrow or self.pane == name
            w.styles.width = "1fr" if narrow else \
                {"chapters": 30, "fields": 60, "right": "1fr"}[name]
        for key, label, action, short in KEYS:
            btn = self.m(f"#key-{action}", KeyButton)
            text = short if narrow else label
            btn.update(f"[b $do-key]{key.upper()}[/] [b]{text}[/]")
            # Gap between the buttons as long as it fits (blue would merge);
            # below that no inner padding either.
            btn.set_class(spaced, "spaced")
            btn.set_class(tight, "tight")
            btn.set_class(tall, "tall")
            btn.refresh(layout=True)

    def _raw_dirty(self) -> bool:
        return self.raw is not None and self.client is not None and \
            self.m("#raw-editor", TextArea).text != self.raw["orig"]

    def _refresh_title(self) -> None:
        dirty = self.values != self.saved or self._raw_dirty()
        mark = f"   [b $warning]{T['term.unsaved']}[/]" if dirty else ""
        if self._narrow():
            # Signpost: which column is shown, and that there are others.
            names = {"chapters": T["term.chapters"], "fields": T["term.fields"], "right": T["term.code"]}
            path = " · ".join(f"[b $frame-here]► {names[p]}[/]" if p == self.pane
                              else f"[$text-muted]{names[p]}[/]" for p in PANES)
            self.m("#title", Static).update(
                f"[b {LOGO}]▌NiCo[/]   {path}   [$text-muted]{T['term.ctrlArrows']}[/]{mark}")
            return
        self.m("#title", Static).update(
            f"[b {LOGO}]▌NiCo[/] [b]NixOS Configurator[/] [$text-muted]· Terminal[/]"
            f"   [$foreground]{self.root} · {self.current_file}[/]{self._role_badge()}{mark}")

    def _role_badge(self) -> str:
        """configs.js applyConfigRole: the badge beside the directory."""
        if self.status.get("own_config") is False:
            return f" [reverse $warning] {escape_markup(T['cfgmgr.otherBadge'])} [/]"
        return ""

    def _info(self, text: str) -> None:
        self.m("#info", Static).update("ⓘ " + text)

    def _refresh_code(self) -> None:
        code = self.code_text
        mark = FIELD_CODE.get(self.current_key or "") if self.form is not None else None
        lines = {n for n, line in enumerate(code.splitlines(), 1)
                 if mark and mark in line}
        raw = self.raw
        self.m("#codebox").display = raw is None
        self.m("#rawbox").display = raw is not None
        if raw is not None:
            ed = self.m("#raw-editor", TextArea)
            if getattr(ed, "_nico_path", None) != raw["path"] or ed._nico_fill != raw["orig"]:
                ed.load_text(raw["orig"])
                ed._nico_path, ed._nico_fill = raw["path"], raw["orig"]
            hd = self.m("#raw-header", Static)
            above = header_lines(raw["header"])
            ed.line_number_start = above + 1
            width = len(str(above + ed.document.line_count))
            rows = [f"{i:>{width}}  {line}" for i, line in enumerate(raw["header"].split("\n"), 1)]
            hd.update(Content("\n".join(rows + ["─" * 40])) if above else "")
            hd.display = bool(raw["header"])
        self._code_lines = lines
        self._draw_code()
        self.m("FindBar", FindBar).rerun(keep=True)
        self.m("#file-line", FileLine).update(
            f"▸ [b]{self.current_file}[/]   [$text-muted]{T['term.otherFile']}[/]")

    def _draw_code(self, spans: list = (), idx: int = -1) -> None:
        """The code column, with the hits of the search marked."""
        code = self.code_text
        syn = Syntax(code, "nix", theme="ansi_dark", line_numbers=True,
                     word_wrap=False, highlight_lines=self._code_lines)

        def pos(at: int) -> tuple[int, int]:
            return code.count("\n", 0, at) + 1, at - code.rfind("\n", 0, at) - 1
        for a, b in userinput.spans(code):
            syn.stylize_range(missing_style(), pos(a), pos(b))
        here = "bold white on blue" if CONSOLE else "bold {here-text} on {here}".format(
            **role_colours())
        for i, (a, b) in enumerate(spans):
            syn.stylize_range(here if i == idx else "bold underline", pos(a), pos(b))
        self.m("#code", Static).update(syn)

    # ── Ctrl+F: the search in the open file (search.js)
    def _find_text(self) -> str:
        return self.m("#raw-editor", TextArea).text if self.raw is not None else self.code_text

    def _find_paint(self, spans: list, idx: int, scroll: bool) -> None:
        if self.raw is not None:
            if scroll:                 # typing on: the cursor stays the user's
                select_span(self.m("#raw-editor", TextArea), spans, idx)
            return
        self._draw_code(spans, idx)
        if scroll and idx >= 0:
            box, code, at = self.m("#codebox"), self.code_text, spans[idx][0]
            row = code.count("\n", 0, at)
            col = at - code.rfind("\n", 0, at) + 6        # behind the line numbers
            width = box.size.width or 40
            box.scroll_to(x=0 if col < width - 5 else col - width // 2,
                          y=max(0, row - box.size.height // 2), animate=False)

    def action_find(self) -> None:
        if isinstance(self.screen, TextViewer):
            self.screen.query_one(FindBar).show_bar()
        elif self._on_main():
            self._go("right")
            self.m("FindBar", FindBar).show_bar()

    # ── F5 → Config durchsuchen (searchwin.js openConfigSearch)
    async def _config_search(self) -> None:
        def show(f: dict, q: str, hit: dict | None):
            def pick() -> None:
                if f["view"] == "editor":
                    self.screen.dismiss(None)
                    self.run_worker(self._reveal_hit(f["path"], q, hit))
                    return
                d = self.client.request("GET", "/api/search/file?path="
                                        + urllib.parse.quote(f["path"]))
                if "content" not in d:
                    self.notify(t_err(d.get("error")), severity="error")
                    return
                self.push_screen(TextViewer(f"{f['path']} ({T['csearch.readOnly']})", d["content"],
                                            find=(q, hit) if hit else None, numbers=True))
            return pick if f["view"] else None

        def run(q: str, on: dict) -> dict:
            d = self.client.search(q, on)
            if d.get("error"):
                return {"error": t_err(d["error"])}
            groups = []
            if d["names"]:
                groups.append({"title": T["csearch.names"], "note": str(len(d["names"])),
                               "rows": [{"label": "", "text": f["path"], "pick": show(f, q, None)}
                                        for f in d["names"]]})
            for f in d["files"]:
                if f["lines"]:             # beyond the listed lines: none
                    note = [tr("csearch.hits", f["count"])] + \
                        ([T["csearch.readOnly"]] if f["view"] == "viewer" else [])
                    groups.append({"title": f["path"], "note": " · ".join(note),
                                   "rows": [{"label": tr("csearch.line", l["line"]), "text": l["text"],
                                             "pick": show(f, q, l)} for l in f["lines"]]})
            status = [tr("csearch.summary", d["total"], len(d["files"])) if groups
                      else tr("csearch.none", q)]
            if d["truncated"]:
                status.append(T["csearch.truncated"])
            if d["skipped"]:
                status.append(tr("csearch.skipped", len(d["skipped"])))
            return {"status": " · ".join(status), "groups": groups}

        dirty = self.values != self.saved or self._raw_dirty()
        self.push_screen(SearchWindow(
            T["csearch.title"], T["csearch.placeholder"],
            [("lock", T["csearch.optLock"]), ("other", T["csearch.optOther"])],
            T["csearch.unsaved"] if dirty else "",
            self.client.request("GET", "/api/search/last"), run,
            self.search_seen.setdefault("config", {})))

    # ── In NiCo suchen: fields, settings, menu entries (nicosearch.js)
    def _nico_entries(self) -> list[dict]:
        """{group, label, texts, pick} from this interface's own tables: a new
        field, setting or menu entry is found without being entered anywhere."""
        words, names, out = static_data("search_words"), static_data("field_options"), []

        def leave(flow, *args):
            def pick() -> None:
                self.screen.dismiss(None)
                self.call_after_refresh(lambda: self.run_worker(flow(*args)))
            return pick

        def fields(kind: str, path: str, sections: dict, title=lambda c: c) -> None:
            for chapter, subs in sections.items():
                for sub, rows in subs.items():
                    for key, label, fkind, _d, info, options in rows:
                        extra = words["fields"].get(key, {})
                        opts = [o for o, _v in field_options(options, None)[1:]] \
                            if fkind == "select" and not str(options).startswith("dyn:") else []
                        out.append({
                            "group": tr("nsearch.panel", title(chapter)),
                            "label": T[extra["label"]] if extra else label,
                            "options": flat_texts(names.get(key)),
                            "texts": [t for t in [info or ""] if t] + flat_texts(names.get(key))
                            + opts + [T[w] for w in extra.get("words", [])],
                            "pick": leave(self._to_field, kind, path, chapter, sub, key)})

        hm_file, has_flake = None, False

        def walk(entries: list) -> None:
            nonlocal hm_file, has_flake
            for e in entries:
                if e.get("type") == "dir":
                    walk(e.get("children", []))
                else:
                    hm_file = hm_file or (e["path"] if e.get("file_type") == "hm" else None)
                    has_flake = has_flake or e["path"] == "flake.nix"
        walk(self.client.files().get("tree") or [])
        fields("form", REAL_FILE, SECTIONS)
        if has_flake:
            fields("fl", "flake.nix", fl_sections())
        if hm_file:
            fields("hm", hm_file, hm_sections("bash"),
                   lambda c: f"{T['panel.hm.name']} · {T['hm.shell'] if c.startswith(T['hm.shell'] + ' (') else c}")
        for group, rubric, e in SETTINGS:
            if shown_here(e):
                out.append({"group": f"{group} · {rubric}" if rubric else group,
                            "label": re.sub(r"\s*[(（]\{0\}[)）]", "", e["label"]),
                            "texts": [t for t in [e["info"]] if t]
                            + [label for label, _v in e.get("options", [])],
                            "pick": leave(self._to_setting, group, rubric, e["key"])})
        for name, title, items in (("nixos", "NixOS", self._nixos_items()),
                                   ("tools", T["header.miscTitle"], self._tools_items()),
                                   ("help", T["header.helpDocs"], self._help_items())):
            for oid, label in items:
                if oid.startswith("!"):
                    continue
                lang = oid == "lang"
                out.append({"group": tr("nsearch.menu", title),
                            "label": T["nsearch.lang"] if lang else label,
                            "texts": [LANG_TITLE] if lang else [],
                            "pick": leave(self._to_menu, name, oid)})
        return out

    async def _nico_search(self) -> None:
        entries = self._nico_entries()

        def run(q: str, _on: dict) -> dict:
            self.client.request("GET", "/api/search/last?of=nico&q=" + urllib.parse.quote(q))
            # One line below the name, whatever the window is wide.
            groups = nico_matches(entries, q, max(40, min(70, self.size.width - 32)))
            n = sum(len(g["rows"]) for g in groups)
            return {"groups": groups, "status": tr("csearch.hits", n) if n else tr("csearch.none", q)}

        self.push_screen(SearchWindow(T["nsearch.title"], T["nsearch.placeholder"], [], "",
                                      self.client.request("GET", "/api/search/last?of=nico"), run,
                                      self.search_seen.setdefault("nico", {}), words=True))

    # ── Optionen durchsuchen (optionsearch.js)
    async def _option_search(self) -> None:
        import asyncio
        c = self.client
        if not c.request("GET", "/api/options/state").get("allowed"):
            yes = await self._ask(Choice(T["optInfo.askTitle"], escape_markup(T["osearch.askText"]),
                                         [("no", T["optInfo.askNo"]), ("yes", T["optInfo.askYes"])])) == "yes"
            d = c.request("POST", "/api/options/answer", {"yes": yes})
            if d.get("error"):
                self.notify(t_err(d["error"]), severity="error")
            if not d.get("allowed"):
                return
        host = self._host_of(self.current_file or "") or ""
        fields = [] if self.panel_default == "x" else self._nico_entries()
        kinds, no_list = [("nixos", "NixOS"), ("hm", "Home Manager")], {}

        def field_for(name: str) -> dict | None:
            """nicosearch.js fieldFor: the panel field that writes the option."""
            return next((e for e in fields if name in e.get("options", ())), None)

        def show(opt: dict, kind: str):
            field = field_for(opt["name"]) if kind == "nixos" else None

            def to_panel() -> None:
                self.pop_screen()           # the option, then pick() closes the search
                self.call_after_refresh(field["pick"])
            return lambda: self.push_screen(OptionView(opt, kind, to_panel if field else None))

        async def ask(kind: str, q: str) -> dict:
            if kind in no_list:
                return {"error": no_list[kind]}
            body = {"kind": kind, "q": q, "host": host}
            d = await asyncio.to_thread(c.request, "POST", "/api/options/search", body)
            if d.get("stale"):
                p = await self._busy(T["osearch.title"], T["optInfo.building"], c.request, "POST",
                                     "/api/options/prepare", {"kind": kind, "host": host}, timeout=200)
                if p.get("error"):
                    if p["error"] == "ERR_OPT_NO_HM":
                        no_list[kind] = p["error"]
                    return p
                d = await asyncio.to_thread(c.request, "POST", "/api/options/search", body)
            return d

        async def run(q: str, on: dict) -> dict:
            c.request("GET", "/api/search/last?of=options&" + urllib.parse.urlencode(
                {"q": q, **{k: int(v) for k, v in on.items()}}))
            wanted = [k for k in kinds if on[k[0]]]
            if not wanted:
                return {"error": T["osearch.noArea"]}
            words, groups, total, name, cut, failed = q.lower().split(), [], 0, "", False, 0
            width = max(40, min(70, self.size.width - 32))
            for kind, title in wanted:
                d = await ask(kind, q)
                if d.get("error"):
                    failed += 1
                    groups.append({"title": title, "note": "", "why": t_err(d["error"]), "rows": []})
                    continue
                name, total = d["host"], total + d["total"]
                cut = cut or d["total"] > len(d["rows"])
                if d["total"]:
                    groups.append({"title": title, "note": tr("csearch.hits", d["total"]), "rows": [
                        {"label": "", "text": o["name"], "pick": show(o, kind),
                         "detail": clip_text(plain_description(o["description"]),
                                             next((w for w in words if w not in o["name"].lower()), ""), width)}
                        for o in d["rows"]]})
            status = [] if failed == len(wanted) else \
                [tr("csearch.hits", total) if total else tr("csearch.none", q)] \
                + ([f"Host: {name}"] if name else []) + ([T["osearch.truncated"]] if cut else [])
            return {"groups": groups, "status": " · ".join(status)}

        self.push_screen(SearchWindow(T["osearch.title"], T["osearch.placeholder"], kinds, T["osearch.note"],
                                      c.request("GET", "/api/search/last?of=options"), run,
                                      self.search_seen.setdefault("options", {}), words=True, quiet=True))

    async def _to_field(self, kind: str, path: str, chapter: str, sub: str, key: str) -> None:
        """nicosearch.js _toField: in the open file when it has this panel (a
        host's), else in the main one."""
        if getattr(self, kind) is None:
            if path != self.current_file:
                await self._switch_file(path)
            if self.current_file != path:
                return                      # saving failed or was declined
            if getattr(self, kind) is None:
                self.notify(tr("nsearch.noPanel", path))
                return
        label = FIELDS[key][1]
        if chapter not in self.sections:    # the shell's chapter carries its name
            chapter = sub = next((c for c in self.sections
                                  if c.startswith(T["hm.shell"] + " (")), "")
            if not chapter:
                self.notify(tr("nsearch.depends", label))
                return
        tree = self.m("#chapters", Tree)
        for top in tree.root.children:      # not there: left out by the section filter
            for node in top.children:
                if node.data == (chapter, sub):
                    top.expand()
                    self.call_after_refresh(tree.move_cursor, node)
        self.set_focus(None)                # else the field it was in, now removed, hands it on
        await self._show_sub(chapter, sub)
        keys = [f[0] for f in self.sections[chapter][sub]]
        shown = self._shown_map()
        # Hidden because the switch above is off: that switch, and a line.
        at = next((k for k in reversed(keys[:keys.index(key) + 1]) if shown.get(k, True)), keys[0])
        if at != key:
            self.notify(tr("nsearch.depends", label))
        row = self.m(f"#row-{at}")
        target = next((w for w in row.query("*") if w.focusable and w.display), None)
        if target is not None:
            self.call_after_refresh(target.focus)
        self.call_after_refresh(row.scroll_visible, animate=False)

    async def _to_setting(self, group: str, rubric: str, key: str) -> None:
        await self._open_settings((group, rubric, key))

    async def _to_menu(self, name: str, oid: str) -> None:
        """The menu opens with the entry marked; pressing it stays the user's."""
        self._open_menu(name, name, oid)

    async def _reveal_hit(self, path: str, q: str, hit: dict | None) -> None:
        """sidebar.js revealHit: open the file, hand the term to its search."""
        if path != self.current_file:
            await self._switch_file(path)
        if self.current_file != path:
            return                          # saving failed or was declined
        self._go("right")
        # Once laid out: a column just shown has no height to scroll in yet.
        self.call_after_refresh(self.m("FindBar", FindBar).open_at, q, hit)

    # ── File picker: the file box grows while choosing
    def open_picker(self, at: str | None = None) -> None:
        """At the open file, or at the entry `at` (a directory just made)."""
        picker = self.m("#file-picker", FilePicker)
        picker.display = True
        at = self.current_file if at is None else at

        def find(node):
            for child in node.children:
                if (getattr(child, "nico_entry", None) or {}).get("path", child.data) == at:
                    return child
                hit = find(child)
                if hit:
                    return hit
            return None
        hit = find(picker.root)
        if hit:
            parent = hit.parent
            while parent is not None and parent is not picker.root:
                parent.expand()
                parent = parent.parent
            self.call_after_refresh(picker.move_cursor, hit)
        picker.focus()
        self._info(T["term.hintPicker"])

    # ── The entry's menu (sidebar.js _openEntryMenu), key M in the picker
    async def _entry_menu(self, entry: dict) -> None:
        rows = []
        if entry["type"] == "dir":
            rows += [("dir", T["sidebar.newDir"]), ("file", T["sidebar.newFile"]),
                     ("hw", T["sidebar.hwImportMenu"])]
        if not entry.get("is_root"):
            rows += [("rename", T["sidebar.rename"]), ("delete", T["sidebar.delete"])]
        what = await self._ask(PickList(entry["path"] or entry["name"] + "/", rows))
        if what in ("dir", "file"):
            await self._entry_create(entry, what)
        elif what == "hw":
            await self._entry_hardware(entry)
        elif what == "rename":
            await self._entry_rename(entry)
        elif what == "delete":
            await self._entry_delete(entry)

    def _entry_call(self, what: str, body: dict) -> dict | None:
        """One of /api/files/…; None when refused (already said)."""
        d = self.client.request("POST", f"/api/files/{what}", body)
        if not d.get("success"):
            self.notify(t_err(d.get("error")), severity="error")
            return None
        return d

    async def _open_made(self, path: str) -> None:
        """A file just made or fetched: show it, also over the open one."""
        self._load_files()
        self.close_picker()
        if path == self.current_file:       # replaced on disk
            self.m("#raw-editor", TextArea)._nico_path = None
        await self._switch_file(path)

    async def _entry_create(self, entry: dict, kind: str) -> None:
        name = await self._ask(Prompt(T["sidebar.newDirPrompt" if kind == "dir" else "sidebar.newFilePrompt"],
                                      "" if kind == "dir" else "default.nix"))
        if not name:
            return
        d = self._entry_call("create", {"parent_path": entry["path"], "name": name, "type": kind})
        if d is None:
            return
        if kind == "file":
            await self._open_made(d["path"])
        else:
            self._load_files()
            self.open_picker(d["path"])

    def _open_below(self, path: str) -> str | None:
        """The open file seen from this entry: "" the entry itself, "/x.nix"
        inside the directory, None when it lies elsewhere."""
        if self.current_file == path:
            return ""
        return self.current_file[len(path):] if self.current_file.startswith(path + "/") else None

    async def _entry_rename(self, entry: dict) -> None:
        name = await self._ask(Prompt(T["sidebar.renamePrompt"], entry["name"]))
        if not name or name == entry["name"]:
            return
        below = self._open_below(entry["path"])
        # Saved first: a save after the renaming would write the old path anew.
        if below is not None and not await self._save_before_switch():
            return
        d = self._entry_call("rename", {"path": entry["path"], "new_name": name})
        if d is None:
            return
        self._load_files()
        if below is not None:
            self.m("#raw-editor", TextArea)._nico_path = None
            await self._clear_fields()
            self._open_file(d["new_path"] + below)
        self.open_picker(d["new_path"])

    async def _entry_delete(self, entry: dict) -> None:
        if not await self._ask(Dialog(T["sidebar.delete"], escape_markup(
                T["sidebar.deleteConfirm"].replace("{name}", entry["name"])), ok=T["sidebar.delete"])):
            return
        if self._entry_call("delete", {"path": entry["path"]}) is None:
            return
        if self._open_below(entry["path"]) is not None:
            # What was typed belonged to the file that is gone: nothing of
            # it may be written any more, or the save brings the file back.
            if self.hm_timer is not None:
                self.hm_timer.stop()
            self.hm_timer = self.hm_pending = None
            self.hm_failed = False
            self.values = dict(self.saved)
            self.m("#raw-editor", TextArea)._nico_path = None
            await self._clear_fields()
            self._open_file(REAL_FILE)
        self._load_files()
        self.open_picker(entry["path"].rpartition("/")[0] or None)

    async def _entry_hardware(self, entry: dict) -> None:
        d = self.client.request("GET", "/api/files/hardware-configs")
        if d.get("error"):
            self.notify(t_err(d["error"]), severity="error")
            return
        source = await self._ask(HardwareImport(self.client, d, entry["name"]))
        if not source:
            return
        target = (entry["path"] + "/" if entry["path"] else "") + "hardware-configuration.nix"
        if target == self.current_file and not await self._save_before_switch():
            return
        r = self._entry_call("import-hardware", {"target_dir": entry["path"], "source_path": source})
        if r is None:
            return
        self.notify(T["sidebar.hwImportSuccessBackup" if r.get("backup_created")
                      else "sidebar.hwImportSuccess"])
        await self._open_made(r["target_path"])

    def close_picker(self) -> None:
        self.m("#file-picker", FilePicker).display = False
        self.m("#file-line", FileLine).focus()

    # ── Moving between columns
    def _go(self, pane: str) -> None:
        if self.pane == "fields" and pane == "chapters" and self.editing:
            self.run_worker(self._clear_fields())
        self.pane = pane
        self._layout()
        self._refresh_title()
        if pane == "chapters":
            self.m("#chapters", Tree).focus()
        elif pane == "fields":
            first = next((w for w in self._focusables("fields") if isinstance(
                w, (Input, Select, Switch, TextArea, Button, CollapsibleTitle))), None)
            if first is not None:
                first.focus()
            else:
                self.set_focus(None)
        elif self.raw is not None and self.client is not None:
            self.m("#raw-editor", TextArea).focus()
        else:
            self.m("#file-line", FileLine).focus()

    def action_pane(self, step: int) -> None:
        i = PANES.index(self.pane)
        self._go(PANES[(i + step) % len(PANES)])

    def _focusables(self, pane: str) -> list:
        """What can take the cursor. Not what a closed card hides: its fields
        count as displayed themselves, only the card's body is not - the
        cursor stood unseen in the name of the first user and typing renamed
        that user (Martin, 2026-12-30)."""
        box = self.m(f"#{pane}")

        def shown(w) -> bool:
            while w is not box:
                if not w.display:
                    return False
                w = w.parent
            return True
        return [w for w in box.query("*") if w.focusable and shown(w)]

    def _edge_step(self, step: int) -> bool:
        """Narrow window: Tab/Shift+Tab at the edge of a column moves to the
        next column - the hidden ones cannot take the focus by themselves."""
        if not self._narrow() or self.screen is not self.screen_stack[0]:
            return False
        items = self._focusables(self.pane)
        at_edge = (not items or self.focused not in items
                   or (step < 0 and self.focused is items[0])
                   or (step > 0 and self.focused is items[-1]))
        if at_edge:
            self.action_pane(step)
        return at_edge

    def action_focus_next(self) -> None:
        if not self._edge_step(1):
            self.screen.focus_next()

    def action_focus_previous(self) -> None:
        if not self._edge_step(-1):
            self.screen.focus_previous()

    def action_back(self) -> None:
        if self.pane in ("fields", "right"):
            self._go("chapters")

    async def _clear_fields(self) -> None:
        """Back to the chapters: the fields column empties again."""
        self.editing = False
        self.current_key = None
        box = self.m("#fields", FieldBox)
        await box.remove_children()
        await box.mount(Static(FIELDS_EMPTY, classes="placeholder"))
        self._refresh_code()

    # ── Chapters → fields
    async def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if event.control.id == "file-picker":
            if not event.node.data:      # a folder
                return
            if self.client is not None:
                self.run_worker(self._switch_file(event.node.data))
            else:
                self.current_file = event.node.data
                self._refresh_code()
            self.close_picker()
            return
        if event.control.id != "chapters" or not event.node.data:
            return            # a chapter: Enter only expands it
        await self._show_sub(*event.node.data)

    async def _show_sub(self, chapter: str, sub: str) -> None:
        box = self.m("#fields", FieldBox)
        await box.remove_children()
        if self.client is not None and self.form is None and self.hm is None and self.fl is None:
            await box.mount(Static(self._text_hint(), classes="placeholder"))
            return
        widgets = [Label(f"{chapter} › {sub}", classes="sub-title")]
        if chapter == T["sec.filesystem"] and sub == T["sec.fsBtrfs"] and self.form is not None:
            hint = self._fs_hint()
            if hint:
                widgets.append(Static(hint, classes="field-hint", id="fs-nonbtrfs-hint"))
        for key, label, kind, _default, _info, options in self.sections[chapter][sub]:
            val = self.values[key]
            locked = (key in ("boot_kernel", "boot_kernel_manual") and self.form is not None
                      and self.form.get("boot_kernel_in_brick"))
            if kind in ("packages", "remotes", "snapper", "users", "hmfiles", "hmargs",
                        "flhosts"):
                lab = T[REAL_LABELS[key]] if key in REAL_LABELS else label
                box_w = Vertical(Label(f"[$accent]◆[/] {lab}" if self.form is not None else lab,
                                       classes="list-title"),
                                 Vertical(*self._list_rows(key), id=f"list-{key}",
                                          classes="list-box"),
                                 self._list_buttons(key),
                                 classes="list-box", id=f"row-{key}")
                widgets.append(box_w)
                continue
            if kind == "number":
                w = Input(value=str(val), type="integer", id=f"f-{key}")
            elif kind == "textarea":
                w = TextArea(str(val), id=f"f-{key}")
            elif kind == "text":
                w = Input(value=str(val), id=f"f-{key}", disabled=bool(locked))
            elif kind == "select":
                opts = self._fl_options(key) if str(options).startswith("dyn:") \
                    else field_options(options, val)
                w = Select(opts, value=val, allow_blank=False, id=f"f-{key}",
                           disabled=bool(locked))
            else:
                w = Switch(value=bool(val), id=f"f-{key}")
            if key in REAL_FIELDS and self.form is not None:
                label = f"[$accent]◆[/] {T[REAL_LABELS[key]] if key in REAL_LABELS else label}"
            widgets.append(Horizontal(Label(label, classes="field-label"), w,
                                      classes="field-row", id=f"row-{key}"))
            if key == "flf_channel":
                note = Horizontal(Static(T["fl.channelNetOff"], classes="field-hint"),
                                  Button(T["fl.channelNetBtn"], id="fl-channel-net-btn"),
                                  id="fl-channel-net", classes="list-buttons")
                note.display = self.fl_channel_source == "off"
                widgets.append(note)
            if key == "ssh_askpass":
                widgets.append(Horizontal(Static("", id="gnome-ind-text", classes="field-hint"),
                                          Button(T["field.gnomeIndicatorBtn"], id="gnome-ind-btn"),
                                          id="gnome-ind", classes="list-row"))
            if key == "de_hyprland":
                widgets.append(Static(T["field.desktopConflict"], classes="field-hint",
                                      id="desktop-conflict"))
            if key == "flakes" and self.form is not None:
                hint = self._flake_create_hint()
                if hint:
                    widgets.append(Static(hint, classes="field-hint", id="flake-create-hint"))
                    widgets.append(Horizontal(Button(T["flake.create"], id="flake-create-btn"),
                                              classes="list-buttons", id="flake-create-row"))
            if key == "auto_upgrade_nopass":
                widgets.append(Static("", classes="field-hint", id="auto-upgrade-missing"))
            if key == "tmp_clean_on_boot":
                widgets.append(Static(T["field.tmpCleanOnBootTmpfs"], classes="field-hint",
                                      id="tmp-clean-hint"))
            if key == "boot_kernel" and locked:
                widgets.append(Static(T["field.kernelInBrick"], classes="field-hint"))
            if key == "boot_kernel_manual" and self.form is not None:
                widgets.append(Static(T["field.kernelManualError"], classes="field-hint",
                                      id="kernel-manual-error"))
            if key == "state_version" and self.form is not None:
                hint = self._state_version_hint()
                if hint:
                    widgets.append(Static(hint, classes="field-hint", id="state-version-hint"))
        await box.mount_all(widgets)
        self._sync_kernel_hint()
        self._sync_rows()
        self._sync_snapper_errors()
        self._sync_users()
        self.editing = True
        self._go("fields")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter in a text field: next field; in the last one, back."""
        if event.input.id == "fh-add-input":           # sidebar.js: Enter adds
            self.run_worker(self._fl_host_add(event.value))
            return
        if (event.input.id or "").startswith("us-"):
            self.screen.focus_next()
            return
        if not (event.input.id or "").startswith("f-"):
            return
        fields = [w for w in self.screen_stack[0].query(
            "#fields Input, #fields Select, #fields Switch")
            if w.parent.display and not w.disabled]
        i = fields.index(event.input)
        if i + 1 < len(fields):
            fields[i + 1].focus()
        else:
            self._go("chapters")

    # ── Lists: packages and Flatpak remotes (preview.js, form.js)
    def _list_rows(self, key: str) -> list:
        rows = []
        if key == "packages":
            pkgs = sorted(self.values.get("packages") or [], key=lambda p: p["attr"])
            for i, pkg in enumerate(pkgs):
                on = pkg.get("enabled", True) is not False
                rows.append(Horizontal(
                    Label(f"{pkg.get('pname') or pkg['attr']}  [$text-muted]"
                          f"{pkg.get('description') or pkg['attr']}[/]"),
                    Switch(value=on, id=f"pkg-on-{i}", tooltip=T[
                        "pkg.toggleDeactivate" if on else "pkg.toggleActivate"]),
                    Button("✕", id=f"pkg-del-{i}", tooltip=T["pkg.removeTitle"]),
                    classes="list-row" + ("" if on else " off")))
        elif key == "flf_hosts":
            hosts = self.values.get("flf_hosts") or []
            if not hosts:
                rows.append(Static(T["fl.hosts.none"], classes="field-hint"))
            for i, h in enumerate(hosts):
                rows.append(Horizontal(Static(h, classes="list-line"),
                                       Button("✕", id=f"fh-del-{i}", classes="list-del"),
                                       classes="list-row"))
        elif key == "hmf_args":
            for i, a in enumerate(self.values.get("hmf_args") or []):
                rows.append(Horizontal(
                    Input(a, placeholder=T["hm.argPlaceholder"], id=f"ha-{i}"),
                    Button("✕", id=f"ha-del-{i}", classes="list-del"), classes="list-row"))
        elif key == "hm_files":
            # form.js loadHmFileList: one line per file, read at each opening
            try:
                files = self.client.hm_files().get("files") or []
            except ApiError:
                files = []
            for f in files:
                rows.append(Static(f["filename"], classes="list-line"))
        elif key == "users":
            users = self.values.get("users") or []
            for i, u in enumerate(users):
                rows.append(self._user_card(i, u, only=len(users) <= 1,
                                            open_=i in getattr(self, "user_open", set())))
        elif key == "snapper_configs":
            for i, c in enumerate(self.values.get("snapper_configs") or []):
                rows.append(self._snapper_card(i, c, open_=i in getattr(self, "sn_open", ())))
        else:
            for i, r in enumerate(self.values.get("flatpak_remotes") or []):
                rows.append(Horizontal(
                    Input(r.get("name", ""), placeholder=T["field.flatpakRemoteName"],
                          id=f"fp-name-{i}"),
                    Input(r.get("url", ""), placeholder="https://...", id=f"fp-url-{i}"),
                    Button("✕", id=f"fp-del-{i}"),
                    classes="list-row"))
        return rows

    @staticmethod
    def _snapper_title(c: dict) -> str:
        return c.get("name") or c.get("mountpoint") or T["field.snapperNewConfigUnnamed"]

    def _snapper_card(self, i: int, c: dict, open_: bool = False):
        """form.js _snapperCard: name, mountpoint, timeline; ✕ removes."""
        timeline = Horizontal(*[Vertical(
            Label(T["field.snapper" + f.capitalize()]),
            Input(str(c.get(f, SN_DEFAULTS[f])), type="integer", id=f"sn-{f}-{i}"),
            classes="sn-cell") for f in SN_TIMELINE], classes="sn-grid")
        body = [
            Label(T["field.snapperConfigName"]),
            Static(T["field.snapperConfigNameHint"], classes="sn-hint"),
            Input(c.get("name", ""), placeholder=T["field.snapperConfigNamePlaceholder"],
                  id=f"sn-name-{i}"),
            Static(T["field.snapperConfigNameError"], classes="field-hint sn-err",
                   id=f"sn-name-err-{i}"),
            Label(T["field.snapperMountpoint"]),
            Static(T["field.snapperMountpointHint"], classes="sn-hint"),
            Input(c.get("mountpoint", ""), placeholder=T["field.snapperMountpointPlaceholder"],
                  id=f"sn-mountpoint-{i}"),
            Static(T["field.snapperMountpointError"], classes="field-hint sn-err",
                   id=f"sn-mountpoint-err-{i}"),
            Collapsible(timeline, title=T["field.snapperTimeline"], collapsed=False),
            Horizontal(Button("✕ " + T["field.snapperRemove"], id=f"sn-del-{i}"),
                       classes="list-buttons"),
        ]
        return Collapsible(*body, title=self._snapper_title(c), collapsed=not open_,
                           id=f"sn-card-{i}")

    def _sync_snapper_errors(self) -> None:
        """form.js _snapperValidateCard: the name pattern, the mountpoint
        starts with / and has no spaces."""
        box = self.m("#fields")
        for i, c in enumerate(self.values.get("snapper_configs") or []):
            name, mount = c.get("name", ""), c.get("mountpoint", "")
            for w in box.query(f"#sn-name-err-{i}"):
                w.display = bool(name) and not SN_NAME_RE.match(name)
            for w in box.query(f"#sn-mountpoint-err-{i}"):
                w.display = bool(mount) and (not mount.startswith("/") or bool(re.search(r"\s", mount)))
            for w in box.query(f"#sn-card-{i}"):
                w.title = self._snapper_title(c)

    def _user_card(self, i: int, u: dict, only: bool, open_: bool):
        """users.js _userCard: one user; ✕ is locked on the last one."""
        hint = lambda k: Static(T[k], classes="sn-hint")
        shell = u.get("shell") or "bash"
        body = [
            Label(T["field.username"]),
            Input(u.get("username", ""), placeholder=T["users.namePlaceholder"], id=f"us-username-{i}"),
            Label(T["field.userDesc"]), hint("field.userDescHint"),
            Input(u.get("description", ""), placeholder=T["users.descPlaceholder"], id=f"us-description-{i}"),
            Horizontal(Label(T["field.userPass"], classes="field-label"),
                       Switch(value=bool(u.get("_has_pw")), id=f"us-haspw-{i}"), classes="field-row"),
            hint("field.userPassHint"),
            Input("" if u.get("_hash", True) else u.get("initial_password", ""),
                  password=bool(u.get("_hash", True)),
                  placeholder=T["field.userPassSet" if u.get("hashed_password") and u.get("_hash", True)
                                else "field.userPassPlaceholder"],
                  id=f"us-initial_password-{i}"),
            Static(T["field.userPassNoName"], classes="field-hint", id=f"us-noname-{i}"),
            Horizontal(Label(T["field.userPassHash"], classes="field-label"),
                       Switch(value=bool(u.get("_hash", True)), id=f"us-hash-{i}"),
                       classes="field-row", id=f"us-hashrow-{i}"),
            Static(T["field.userPassHashInfo"], classes="sn-hint", id=f"us-hashinfo-{i}"),
            Static(T["field.userPassHashOff"], classes="sn-hint", id=f"us-hashoff-{i}"),
            Label(T["field.uid"]), hint("field.uidHint"),
            Input(str(u.get("uid", "")), placeholder="1000", id=f"us-uid-{i}"),
            Label(T["field.groups"]), hint("field.groupsExtraHint"),
            Input(" ".join(u.get("groups") or []), placeholder="wheel networkmanager",
                  id=f"us-groups-{i}"),
            Label(T["field.shell"]),
            Select([(x, x) for x in USER_SHELLS], value=shell if shell in USER_SHELLS else "bash",
                   allow_blank=False, id=f"us-shell-{i}"),
            Label(T["field.userExtraNix"]),
            TextArea(u.get("extra_nix", ""), id=f"us-extra_nix-{i}"),
            Horizontal(Button("✕ " + T["field.lastUser" if only else "field.removeUser"],
                              id=f"us-del-{i}", disabled=only), classes="list-buttons"),
        ]
        return Collapsible(*body, title=u.get("username") or T["field.newUser"],
                           collapsed=not open_, id=f"us-card-{i}")

    def _sync_users(self) -> None:
        """users.js: the card title follows the name, the password field
        shows with its switch."""
        box = self.m("#fields")
        for i, u in enumerate(self.values.get("users") or []):
            for w in box.query(f"#us-card-{i}"):
                w.title = u.get("username") or T["field.newUser"]
            for sel in ("us-initial_password", "us-hashrow", "us-hashinfo"):
                for w in box.query(f"#{sel}-{i}"):
                    w.display = bool(u.get("_has_pw"))
            for w in box.query(f"#us-noname-{i}"):
                w.display = (bool(u.get("_has_pw")) and not (u.get("username") or "").strip()
                             and bool(u.get("initial_password") or u.get("hashed_password")))
            # users.js: off with a hash and nothing typed - the hash stays
            for w in box.query(f"#us-hashoff-{i}"):
                w.display = (bool(u.get("_has_pw")) and not u.get("_hash", True)
                             and bool(u.get("hashed_password")) and not u.get("initial_password"))

    @staticmethod
    def _user_passwords(u: dict) -> dict:
        """users.js _cardPasswords: never the typed text when it is to be a
        hash; an existing hash stays until a new password replaces it."""
        if not u.get("_has_pw"):
            return {"initial_password": "", "hashed_password": ""}
        typed, hashed = u.get("initial_password", ""), u.get("hashed_password", "")
        if u.get("_hash", True) or not typed:
            return {"initial_password": "", "hashed_password": hashed}
        return {"initial_password": typed, "hashed_password": hashed if u.get("_both") else ""}

    def _hash_field(self, i: int) -> None:
        """users.js _hashCardPassword: on leaving the password field (or with
        the switch turned on) the typed text becomes the hash and the field
        says "set". On failure the text stays and a message says why."""
        cur = [dict(u) for u in self.values.get("users") or []]
        if i >= len(cur):
            return
        u = cur[i]
        if not (u.get("_has_pw") and u.get("_hash", True) and u.get("initial_password")):
            return
        try:
            res = self.client.post("/api/users/hash", {"password": u["initial_password"]})
        except ApiError as err:
            self.notify(t_err(err.code), severity="error")
            return
        u["hashed_password"], u["initial_password"], u["_both"] = res["hash"], "", False
        self._apply_list("users", cur)
        for w in self.m("#fields").query(f"#us-initial_password-{i}"):
            w.value = ""
            w.placeholder = T["field.userPassSet"]
        self._sync_users()

    def on_input_blurred(self, event: Input.Blurred) -> None:
        iid = event.input.id or ""
        if not iid.startswith("us-initial_password-") or not event.input.is_attached:
            return
        i, users = int(iid[20:]), self.values.get("users") or []
        # A card removed meanwhile: the number belongs to another user now
        if i < len(users) and users[i].get("initial_password") == event.value:
            self._hash_field(i)

    def _hash_typed_passwords(self) -> bool:
        """users.js flushPasswordHashes, before writing: what was typed for
        a hash becomes the hash (POST /api/users/hash). False when hashing
        failed - then nothing is written, never the plain text instead."""
        cur = [dict(u) for u in self.values.get("users") or []]
        changed = False
        for u in cur:
            if u.get("_has_pw") and u.get("_hash", True) and u.get("initial_password"):
                try:
                    res = self.client.post("/api/users/hash", {"password": u["initial_password"]})
                except ApiError as err:
                    self.notify(tr("term.notSavedErr", t_err(err.code)), severity="error")
                    return False
                u["hashed_password"], u["initial_password"], u["_both"] = res["hash"], "", False
                changed = True
        if changed:
            self.values["users"] = cur
        return True

    def _user_field(self, i: int, field: str, value) -> None:
        cur = [dict(u) for u in self.values.get("users") or []]
        if i >= len(cur):
            return
        if field == "groups":
            # users.js: an emptied field means no groups, not the preset
            value = value.split() if value.strip() else []
        if cur[i].get(field) != value:
            cur[i][field] = value
            if field in ("initial_password", "_hash"):
                cur[i]["_both"] = False        # users.js: something changed
            self._apply_list("users", cur)
            self._sync_users()

    def _list_buttons(self, key: str):
        if key == "flf_hosts":
            inline = Horizontal(Input(placeholder=T["fl.hosts.addPlaceholder"], max_length=40,
                                      id="fh-add-input"),
                                Button("✓", id="fh-add-confirm"), Button("✕", id="fh-add-cancel"),
                                id="fh-add-inline", classes="list-row")
            inline.display = False
            return Vertical(Horizontal(Button(T["fl.hosts.addTitle"], id="fh-add-btn"),
                                       classes="list-buttons"), inline)
        if key == "hmf_args":
            return Horizontal(Button("+ " + T["hm.addArg"], id="ha-add"), classes="list-buttons")
        if key == "hm_files":
            return Horizontal(Button(T["hm.createFile"], id="hm-create-btn"),
                              classes="list-buttons")
        if key == "users":
            return Horizontal(Button(T["field.addUser"], id="us-add"), classes="list-buttons")
        if key == "snapper_configs":
            return Horizontal(Button(T["field.snapperAddConfig"], id="sn-add"),
                              classes="list-buttons")
        if key == "packages":
            return Horizontal(Button(T["btn.addPackage"], id="pkg-add"), classes="list-buttons")
        return Horizontal(Button(T["btn.flatpakAddFlathub"], id="fp-flathub"),
                          Button(T["btn.flatpakAddRemote"], id="fp-add"), classes="list-buttons")

    def _sorted_packages(self) -> list:
        return sorted(self.values.get("packages") or [], key=lambda p: p["attr"])

    def _apply_list(self, key: str, value: list) -> None:
        """A list field changed: the new list at once (saved keeps the old
        one) - the next key press must see it - and the code follows."""
        self.values[key] = value
        self._side_effects(key)
        self._sync_rows()
        self._refresh_title()
        if self.form is not None:
            self._preview()
        else:
            self._refresh_code()

    async def _set_list(self, key: str, value: list) -> None:
        """_apply_list, then the rows are drawn again."""
        self._apply_list(key, value)
        for box in self.m("#fields").query(f"#list-{key}"):
            # The focused widget may be one of the rows (✕ of a card): gone,
            # Textual would hand the focus to the chapters - and leaving the
            # fields empties them. The list's own button keeps it here.
            if self.focused is not None and box in self.focused.ancestors:
                keep = [b for b in box.parent.query(".list-buttons Button")
                        if box not in b.ancestors]      # not a card's own ✕
                if keep:
                    self.set_focus(keep[0], scroll_visible=False)
            await box.remove_children()
            await box.mount_all(self._list_rows(key))
        self._sync_snapper_errors()
        self._sync_users()

    async def _create_hm(self, username: str) -> None:
        """form.js _hmCreateFile: /api/hm/create with /home/<name> and the
        form's stateVersion; then the list again and the new file opens."""
        sv = str(self.values.get("state_version") or "").strip()
        try:
            data = self.client.hm_create(username, f"/home/{username}", sv)
        except ApiError as err:
            data = {"error": err.code}
        if data.get("error"):
            self.notify(T["hm.errorFileExists" if data["error"] == "ERR_FILE_EXISTS"
                           else "hm.errorCreate"], severity="error")
            return
        self._load_files()
        for box in self.m("#fields").query("#list-hm_files"):
            await box.remove_children()
            await box.mount_all(self._list_rows("hm_files"))
        await self._switch_file(data["path"])       # as the web's selectFile
        self._go("chapters")

    async def _create_flake(self, host: str) -> None:
        """save.js createFlake: the name goes into the hostname field, the
        form is written (the route reads the files), then /api/flake/create;
        afterwards everything is read again."""
        self.values["hostname"] = host
        if self._real_changes():
            if not self._hash_typed_passwords():
                return
            try:
                self.client.save_form(self._form_out(), self.current_file,
                                      host=self._host_of(self.current_file))
            except ApiError as err:
                self.notify(t_err(err.code), severity="error")
                return
            self.saved = dict(self.values)
        try:
            data = self.client.create_flake()
        except ApiError as err:
            self.notify(t_err(err.code), severity="error")
            return
        if not data.get("success"):
            self.notify(t_err(data.get("error")), severity="error")
            return
        self.notify(T["flake.createDone"])
        if data.get("hardware") == "kept":
            self.notify(T["flake.createHwKept"].replace("{0}", data.get("host_dir", "")),
                        severity="warning")
        if data.get("hardware") == "missing":
            self.notify(T["flake.createHwMissing"], severity="warning")
        self._load_files()
        self._open_file(self.current_file)
        await self._clear_fields()
        self._go("chapters")
        self._refresh_title()

    def add_package(self, pkg: dict) -> bool:
        """preview.js addPackage: once per attr, switched on."""
        pkgs = self.values.get("packages") or []
        if any(p["attr"] == pkg["attr"] for p in pkgs):
            return False
        new = pkgs + [{"attr": pkg["attr"], "enabled": True,
                       "pname": pkg.get("pname") or pkg["attr"],
                       "description": pkg.get("description") or pkg["attr"]}]
        self._apply_list("packages", new)
        self.run_worker(self._set_list("packages", new))
        return True

    async def _list_button(self, bid: str) -> None:
        if bid == "pkg-add":
            self.push_screen(PackageSearch(self.client,
                                           [p["attr"] for p in self.values.get("packages") or []],
                                           self.add_package))
        elif bid.startswith("pkg-del-"):
            gone = self._sorted_packages()[int(bid[8:])]["attr"]
            await self._set_list("packages", [p for p in self.values["packages"]
                                              if p["attr"] != gone])
        elif bid == "fp-flathub":
            cur = self.values.get("flatpak_remotes") or []
            if not any(r.get("name") == "flathub" for r in cur):
                await self._set_list("flatpak_remotes", cur + [dict(FLATHUB)])
        elif bid == "fp-add":
            await self._set_list("flatpak_remotes",
                                 (self.values.get("flatpak_remotes") or []) + [{"name": "", "url": ""}])
        elif bid.startswith("fp-del-"):
            cur = list(self.values.get("flatpak_remotes") or [])
            del cur[int(bid[7:])]
            await self._set_list("flatpak_remotes", cur)
        elif bid == "fh-add-btn":
            self.m("#fh-add-btn").parent.display = False
            self.m("#fh-add-inline").display = True
            self.m("#fh-add-input", Input).focus()
        elif bid in ("fh-add-confirm", "fh-add-cancel"):
            name = self.m("#fh-add-input", Input).value
            if bid == "fh-add-confirm":
                self.run_worker(self._fl_host_add(name))
            else:
                self.m("#fh-add-input", Input).value = ""
                self.m("#fh-add-inline").display = False
                self.m("#fh-add-btn").parent.display = True
        elif bid.startswith("fh-del-"):
            hosts = self.values.get("flf_hosts") or []
            self.run_worker(self._fl_host_delete(hosts[int(bid[7:])]))
        elif bid == "fl-channel-net-btn":
            self.run_worker(self._fl_release_channels())
        elif bid == "ha-add":
            n = len(self.values.get("hmf_args") or [])
            await self._set_list("hmf_args", list(self.values.get("hmf_args") or []) + [""])
            for w in self.m("#fields").query(f"#ha-{n}"):
                w.focus()
        elif bid.startswith("ha-del-"):
            cur = list(self.values.get("hmf_args") or [])
            del cur[int(bid[7:])]
            await self._set_list("hmf_args", cur)
            self._hm_changed()
        elif bid == "hm-create-btn":
            self.push_screen(Prompt(T["hm.promptUsername"]),
                             lambda name: self.run_worker(self._create_hm(name)) if name else None)
        elif bid == "us-add":
            cur = self.values.get("users") or []
            self.user_open = {len(cur)}        # the new card opens, as in the web
            await self._set_list("users", cur + [copy.deepcopy(NEW_USER)])
            for w in self.m("#fields").query(f"#us-username-{len(cur)}"):
                w.focus()
        elif bid.startswith("us-del-"):
            cur = list(self.values.get("users") or [])
            if len(cur) > 1:
                del cur[int(bid[7:])]
                self.user_open = set()
                await self._set_list("users", cur)
        elif bid == "sn-add":
            cur = self.values.get("snapper_configs") or []
            self.sn_open = {len(cur)}          # the new card opens, as in the web
            await self._set_list("snapper_configs", cur + [dict(SN_DEFAULTS)])
        elif bid.startswith("sn-del-"):
            cur = list(self.values.get("snapper_configs") or [])
            del cur[int(bid[7:])]
            self.sn_open = set()
            await self._set_list("snapper_configs", cur)
        elif bid == "flake-create-btn":
            start = str(self.values.get("hostname") or "").strip() or "nixos"
            self.push_screen(FlakeCreate(start, self.hosts_dir),
                             lambda host: self.run_worker(self._create_flake(host)) if host else None)
        elif bid == "gnome-ind-btn":
            self.gnome_added = True
            self.add_package({"attr": GNOME_INDICATOR_PKG, "pname": GNOME_INDICATOR_PKG,
                              "description": "AppIndicator/KStatusNotifierItem"})

    # ── Field changes, code and the info line
    def _sync_kernel_hint(self) -> None:
        """Under the manual kernel, as form.js syncKernelChoice: a spelling
        it does not know is said, and not written."""
        found = list(self.m("#fields").query("#kernel-manual-error"))
        if not found:
            return
        hint = found[0]
        val = str(self.values.get("boot_kernel_manual", "")).strip()
        hint.display = (self.values.get("boot_kernel") == "manual" and val != ""
                        and not KERNEL_MANUAL_RE.match(val))

    def _changed(self, widget_id: str | None, value) -> None:
        if not widget_id or not widget_id.startswith("f-"):
            return
        key = widget_id[2:]
        if key in FIELDS and FIELDS[key][2] == "number":
            # As form.js: parseInt(value || '5')
            value = int(value) if str(value).strip().lstrip("-").isdigit() else FIELDS[key][3]
        if self.values.get(key) != value:
            self.values[key] = value
            if key.startswith("hmf_"):
                if self.hm is not None:
                    self._hm_changed()
                return
            if key.startswith("flf_"):
                if self.fl is not None:
                    self._sync_rows()
                    self._refresh_title()
                    self._fl_preview()
                return
            self._side_effects(key)
            self._sync_rows()
            self._refresh_title()
            if key in REAL_FIELDS and self.form is not None:
                self._preview()
            else:
                self._refresh_code()
            if key in ("boot_kernel", "boot_kernel_manual"):
                self._sync_kernel_hint()

    def on_input_changed(self, event: Input.Changed) -> None:
        iid = event.input.id or ""
        if iid.startswith("ha-"):
            cur = list(self.values.get("hmf_args") or [])
            i = int(iid[3:])
            if i < len(cur) and cur[i] != event.value:
                cur[i] = event.value
                self.values["hmf_args"] = cur
                self._hm_changed()
            return
        if iid.startswith("us-"):
            field, i = iid[3:].rsplit("-", 1)
            self._user_field(int(i), field, event.value)
            return
        if iid.startswith("sn-"):
            # form.js getAllSnapperConfigs: text trimmed, numbers as
            # parseInt(value || default)
            field, i = iid[3:].rsplit("-", 1)
            i = int(i)
            cur = [dict(c) for c in self.values.get("snapper_configs") or []]
            if i >= len(cur):
                return
            if field in SN_TIMELINE:
                raw = event.value.strip()
                value = int(raw) if raw.lstrip("-").isdigit() else SN_DEFAULTS[field]
            else:
                value = event.value.strip()
            if cur[i].get(field) != value:
                cur[i][field] = value
                self._apply_list("snapper_configs", cur)
                self._sync_snapper_errors()
            return
        if iid.startswith(("fp-name-", "fp-url-")):
            # form.js getAllFlatpakRemotes: names and addresses trimmed
            part, i = ("name", int(iid[8:])) if iid.startswith("fp-name-") else ("url", int(iid[7:]))
            cur = [dict(r) for r in self.values.get("flatpak_remotes") or []]
            if i < len(cur) and cur[i].get(part) != event.value.strip():
                cur[i][part] = event.value.strip()
                self._apply_list("flatpak_remotes", cur)
            return
        self._changed(event.input.id, event.value)

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        tid = event.text_area.id or ""
        if tid == "raw-editor":
            self._refresh_title()
            self.m("FindBar", FindBar).rerun(keep=True)
            return
        if tid.startswith("us-extra_nix-"):
            self._user_field(int(tid[13:]), "extra_nix", event.text_area.text)
            return
        self._changed(event.text_area.id, event.text_area.text)

    def on_select_changed(self, event: Select.Changed) -> None:
        if (event.select.id or "").startswith("us-shell-"):
            self._user_field(int(event.select.id[9:]), "shell", event.value)
            return
        self._changed(event.select.id, event.value)

    def on_switch_changed(self, event: Switch.Changed) -> None:
        sid = event.switch.id or ""
        if sid == "panel-toggle":
            self.run_worker(self._toggle_panel(event.value))
            return
        if sid.startswith("us-haspw-"):
            self._user_field(int(sid[9:]), "_has_pw", event.value)
            return
        if sid.startswith("us-hash-"):
            i = int(sid[8:])
            for w in self.m("#fields").query(f"#us-initial_password-{i}"):
                w.password = event.value        # users.js: plain text is shown
            self._user_field(i, "_hash", event.value)
            if event.value:
                self._hash_field(i)
            return
        if sid.startswith("pkg-on-"):
            # preview.js togglePackage: off stays in the list, greyed
            attr = self._sorted_packages()[int(sid[7:])]["attr"]
            if any(p["attr"] == attr and (p.get("enabled", True) is not False) != event.value
                   for p in self.values["packages"]):
                new = [{**p, "enabled": event.value} if p["attr"] == attr else p
                       for p in self.values["packages"]]
                event.switch.parent.set_class(not event.value, "off")
                self._apply_list("packages", new)
            return
        self._changed(event.switch.id, event.value)

    def on_descendant_focus(self, event) -> None:
        # A field focused while its rubric is rebuilt may already be gone.
        if not event.widget.is_attached or event.widget.screen is not self.screen_stack[0]:
            return
        node, pane = event.widget, None
        while node is not None and pane is None:
            if getattr(node, "id", None) in PANES:
                pane = node.id
            node = node.parent
        if pane and pane != self.pane:
            left_fields = self.pane == "fields" and pane == "chapters"
            self.pane = pane
            self._layout()
            self._refresh_title()
            # Leaving the fields towards the chapters - Shift+Tab, Esc,
            # Ctrl+← or the last Enter - empties them (Martin, variant B).
            if left_fields and self.editing:
                self.run_worker(self._clear_fields())
        wid = getattr(event.widget, "id", None) or ""
        if wid.startswith("f-") and wid[2:] in FIELDS:
            self.current_key = wid[2:]
            self._refresh_code()
            self._info(FIELDS[wid[2:]][4] + "   · " + T["term.hintField"])
        elif wid.startswith("us-"):
            self._info(T["term.info.users"] + "   · " + T["term.hintField"])
        elif pane == "fields" and isinstance(event.widget, CollapsibleTitle):
            self._info(T["term.hintCard"])
        elif wid == "chapters":
            self._info(T["term.hintChapters"])
        elif wid == "file-line":
            self._info(T["term.hintFileLine"])

    # ── Bottom bar buttons = the same actions as the F keys
    def on_button_pressed(self, event: Button.Pressed) -> None:
        if self._banner_button(event.button.id or ""):
            return
        if event.button.id and event.button.id.startswith("key-"):
            self.run_action(event.button.id[4:])
        elif event.button.id:
            self.run_worker(self._list_button(event.button.id))

    # ── F keys
    def _on_main(self) -> bool:
        """F keys act on the main screen only (not over a dialog/settings)."""
        return self.screen is self.screen_stack[0]

    def _open_menu(self, name: str, action: str, at: str | None = None) -> None:
        # The same F key closes its menu again (Martin): F4 opens, F4 closes.
        # Another menu key switches straight to that menu.
        if isinstance(self.screen, MenuScreen):
            same = self.screen.menu_name == name
            self.screen.dismiss(None)
            if same:
                return
            self.call_after_refresh(self._open_menu, name, action)
            return
        if not self._on_main():
            return
        btn = self.m(f"#key-{action}", KeyButton)
        lift = self.m("#keybar").outer_size.height
        items = self._tools_items() if name == "tools" else \
            self._nixos_items() if name == "nixos" else \
            self._help_items() if name == "help" else None
        self.push_screen(MenuScreen(name, btn.region.x, lift, items, at),
                         lambda choice: self._menu_choice(choice))

    def _menu_choice(self, choice: str | None) -> None:
        if choice is None:
            return
        actions = {"keys": self._show_keys, "validate": self._validate,
                   "docs": lambda: self.push_screen(HelpScreen()),
                   "about": lambda: self.push_screen(About(self.client)),
                   "selfupdate": lambda: self.run_worker(self._selfupdate()),
                   "lang": lambda: self.run_worker(self._choose_lang()),
                   "rebuild": self._rebuild, "reload": self._reload_file,
                   "settype": lambda: self.push_screen(SetType(), self._set_type),
                   "brixinsert": lambda: self.run_worker(self._brick_insert()),
                   "brix": lambda: self.run_worker(self._brick_list()),
                   "configs": lambda: self._f4(self._config_manager),
                   "search": lambda: self._f4(self._config_search),
                   "optsearch": lambda: self._f4(self._option_search),
                   "nicosearch": lambda: self._f4(self._nico_search),
                   "secfilter": lambda: self.run_worker(self._section_filter_menu()),
                   "save": lambda: self._f4(self._commit),
                   "dryrun": lambda: self._f4(self._dry_run),
                   "logs": lambda: self._f4(self._logs),
                   "push": lambda: self._f4(self._git_push),
                   "pull": lambda: self._f4(self._git_pull),
                   "diff": lambda: self._f4(self._diff_last)}
        if choice in actions:
            actions[choice]()
        else:
            label = next(l for items in MENUS.values() for oid, l in items if oid == choice)
            self.notify(tr("term.notYet", label))

    def copy_to_clipboard(self, text: str) -> None:
        """Every copy (Ctrl+C on a selection, the copy buttons) also goes
        to the desktop's clipboard - see system_clipboard."""
        super().copy_to_clipboard(text)
        if text:
            system_clipboard(text)

    def _nixos_items(self) -> list:
        """The NixOS menu as the web shows it (git.js checkGitRemoteStatus,
        setup.js): upload and fetch only with the remote switch on and a
        remote; without a remote the greyed line saying so; the diff from
        two checkpoints on."""
        items = MENUS["nixos"]
        if self.status.get("own_config") is False:
            items = [("!rebuild", l) if o == "rebuild" else (o, l) for o, l in items]
        try:
            sync = self.client.settings("machine").get("git_sync") is not False
        except ApiError:
            sync = False
        st = self.client.request("GET", "/api/git/remote-status") if sync else {}
        has_git, has_remote = bool(st.get("has_git")), bool(st.get("has_remote"))
        drop = set()
        if not (has_git and has_remote):
            drop |= {"push", "pull"}
        if not (has_git and not has_remote):
            drop.add("!noremote")
        commits = (self.client.request("GET", "/api/git/log").get("commits") or []) if sync else []
        if len(commits) < 2:
            drop.add("diff")
        return [(o, l) for o, l in items if o not in drop]

    def _f4(self, flow) -> None:
        self.run_worker(flow())

    # ── F4: checkpoint, dry run, logs, upload, fetch, diff
    async def _commit(self) -> None:
        """save.js openWriteConfirm / _syncWritePushBtn."""
        try:
            sync = self.client.settings("machine").get("git_sync") is not False
        except ApiError:
            sync = False
        st = self.client.request("GET", "/api/git/remote-status")
        cfg = self.client.request("GET", "/api/config/settings")
        can_push = sync and bool(st.get("has_git") and st.get("has_remote")) \
            and not cfg.get("push_after_save")
        await self._ask(WriteConfirm(can_push))

    async def _write_run(self, dlg: WriteConfirm, push: bool) -> None:
        """save.js _writeFilesRun."""
        try:
            label = dlg.query_one("#wc-label", Input).value.strip()
            dry = dlg.query_one("#wc-dry", Switch).value
            if not await self._foreign_gate():
                dlg.ready()
                return
            host = self._host_of(self.current_file)
            if dry:
                if not await self._save_all_open():
                    dlg.ready()
                    return
                dlg.dry_running()
                dd = await self._dry_result({"_host": host})
                if not dd:
                    dlg.dry_result(T["dryrun.networkError"], False)
                    dlg.ready()
                    return
                text = (t_err(dd["output"]) if dd.get("output") else
                        ("✓ OK" if dd.get("ok") else T["dryrun.failed"])) + \
                    ("\n" + T["dryrun.changedDuring"] if dd.get("changed_during") else "")
                dlg.dry_result(ANSI_RE.sub("", text), bool(dd.get("ok")))
                if not dd.get("ok"):
                    dlg.ready()
                    return
            dlg.dismiss(None)
            if not await self._save_all_open():
                return
            url = f"/api/host/{urllib.parse.quote(host)}/write" if host else "/api/write"
            d = self.client.request("POST", url, {"label": label}, timeout=300)
        except Exception:
            if dlg.is_attached:
                dlg.ready()
            raise
        if not d.get("success"):
            self.notify(t_err(d.get("error")) or T["toast.error"], severity="error")
            return
        if d.get("unchanged"):
            u = d["unchanged"]
            await self._ask(Dialog(T["write.title"], escape_markup(tr(
                "write.unchanged", u.get("hash", ""), str(u.get("date") or "")[:16],
                u.get("message") or "")), cancel=None))
            if push:
                await self._git_push()
        elif d.get("pushed"):
            self.notify(T["git.pushAutoSuccess"])
        elif d.get("push_error"):
            self.notify(tr("write.success", ", ".join(d.get("written") or [])))
            await self._push_failed(d["push_error"], d.get("push_error_code"))
        else:
            self.notify(tr("write.success", ", ".join(d.get("written") or [])))
            if push:
                await self._git_push()
        if d.get("nested"):
            self._brick_answer({"nested": d["nested"]})

    async def _dry_result(self, body: dict) -> dict | None:
        """rebuild.js requestDryRun + waitDryRunResult."""
        d = self.client.request("POST", "/api/dry-run", body)
        if d.get("error"):
            return {"ok": False, "output": d["error"]}
        if not d.get("job_id"):
            return None
        return await self._wait_dry(d["job_id"])

    async def _wait_dry(self, job_id: str) -> dict | None:
        import asyncio

        def follow():
            res = None
            for m in self.client.events(0, job=job_id):
                t = m.get("type")
                if t == "done" and m.get("kind") == "dryrun":
                    res = m.get("dry")
                    break
                if t == "gone":
                    res = {"ok": False, "output": "ERR_DRY_GONE"}
                    break
                if t == "error":
                    res = {"ok": False, "output": m.get("message")}
                    break
                if t == "eof":
                    break
            self.client.request("POST", "/api/rebuild/ack", {"job": job_id or ""})
            return res
        return await asyncio.to_thread(follow)

    async def _dry_run(self) -> None:
        """rebuild.js runSaveAndDryRun."""
        info = self._flake_hosts()
        body: dict = {}
        if info.get("flake_mode"):
            if not info["hosts"]:
                self.notify(T["flake.noHosts"], severity="error")
                return
            choice = await self._ask(HostPicker(info["hosts"], T["dryrun.title"], allow_all=True))
            if choice is None:
                return
            body = {"all_hosts": choice == "__all__"}
            if choice != "__all__":
                body["hostname"] = choice
        if not await self._save_all_open():
            return
        gate = (info["hosts"] if body.get("all_hosts") else [body["hostname"]]) \
            if info.get("flake_mode") else []
        if not await self._validation_gate(gate, "dryrun"):
            return
        header = f"Host: {T['flake.allHosts']}\n\n" if body.get("all_hosts") else \
            f"Host: {body['hostname']}\n\n" if body.get("hostname") else ""
        d = self.client.request("POST", "/api/dry-run", body)
        win = DryRunWindow(header)
        self.push_screen(win)
        if d.get("error"):
            data = {"ok": False, "output": d["error"]}
        elif d.get("job_id"):
            data = await self._wait_dry(d["job_id"])
        else:
            data = None
        await self._dry_shown(win, data)

    async def _dry_shown(self, win: DryRunWindow, data) -> None:
        if win.is_attached:
            await win.show(data)
            await self._wait_closed(win)
            wish = win.wish
            if wish and wish[0] == "validate":
                self._validate()
            elif wish and wish[0] == "open":
                await self._reveal(wish[1], wish[2])

    async def _wait_closed(self, screen) -> None:
        import asyncio
        while screen.is_attached:
            await asyncio.sleep(0.1)

    async def _restore_dry(self, job: dict) -> None:
        """rebuild.js restoreDryRun."""
        win = DryRunWindow(started=job.get("started"))
        self.push_screen(win)
        data = await self._wait_dry(job.get("id") or "")
        await self._dry_shown(win, data)

    async def _logs(self) -> None:
        d = self.client.request("GET", "/api/rebuild/logs")
        if not isinstance(d.get("logs"), list):
            self.notify(T["toast.error"], severity="error")
            return
        await self._ask(RebuildLogs(self.client, d))

    async def _push_failed(self, msg: str, code: str | None) -> None:
        """_showGitPushErrorModal; after "Zusammenführen und hochladen" what
        came in, then the files again."""
        err = PushError(self.client, msg or T["toast.error"], code)
        if await self._ask(err) == "merged":
            self.notify(T["rebuild.pushDone"])
            await self._after_pull(err.info)

    async def _git_push(self) -> None:
        """ui.js gitPushManual."""
        d = self.client.request("POST", "/api/git/push", timeout=300)
        if not d.get("success"):
            await self._push_failed(d.get("message"), d.get("error_code"))
            return
        if (d.get("info") or {}).get("commits"):
            await self._ask(TransferInfo("push", d["info"]))
        else:
            self.notify(T["git.pushNothing"])

    async def _git_pull(self) -> None:
        """ui.js gitPullManual."""
        d = self.client.request("POST", "/api/git/pull", timeout=300)
        if not d.get("success"):
            await self._push_failed(d.get("message"), d.get("error_code"))
            return
        if (d.get("info") or {}).get("commits"):
            await self._after_pull(d["info"])
        else:
            self.notify(T["git.pullNothing"])

    async def _diff_last(self) -> None:
        """openDiff('HEAD~1', 'HEAD', diff.lastCommitTitle)."""
        d = self.client.request("GET", "/api/git/diff?from=HEAD~1&to=HEAD")
        if d.get("error"):
            self.notify(t_err(d["error"]), severity="error")
            return
        await self._ask(MarkupViewer(T["diff.lastCommitTitle"], diff_text(d, T["diff.noChanges"])))

    def _tools_items(self) -> list:
        """sidebar.js _setRawModeUI: in text mode of a panel file (and for a
        file NiCo cannot represent) no file type and no Nix-Brick; the
        brick list stands for the ⋮ menus, which only the panel preview has."""
        items = MENUS["tools"]
        panel_text = self.text_reason is not None and (
            self.file_type in ("co", "fl", "hm") or self.unmappable)
        drop = set()
        if panel_text:
            drop |= {"settype", "brixinsert"}
        if self.form is None and self.hm is None and self.fl is None:
            drop.add("brix")
        if self.form is None:               # the filter sits in the form's head
            drop.add("secfilter")
        return [(o, l) for o, l in items if o not in drop]

    def _reload_file(self) -> None:
        """sidebar.js _reloadFile: the file as it is on disk."""
        if self._raw_dirty():
            self.m("#raw-editor", TextArea)._nico_path = None
        if self.form is not None:
            self.values = dict(self.saved)
        self._open_file(self.current_file)
        self.run_worker(self._clear_fields())
        self.notify(T["tools.reloaded"])

    def _set_type(self, code: str | None) -> None:
        """sidebar.js _applyFileType."""
        if not code:
            return
        try:
            d = self.client.post("/api/file/set-type", {"path": self.current_file,
                                                       "file_type": code})
        except ApiError as err:
            d = {"error": err.code}
        if d.get("error"):
            self.notify(t_err(d["error"]), severity="error")
            return
        self.notify(T["setType.saved"])
        self.m("#raw-editor", TextArea)._nico_path = None
        self.run_worker(self._clear_fields())
        self._open_file(self.current_file)

    # ── Nix-Brix (brix.js; the ⋮ menu of preview.js as a list)
    def _brick_file_type(self) -> str:
        return "fl" if self.fl is not None else "hm" if self.hm is not None else "co"

    def _brick_sections(self) -> list[str]:
        """preview.js BRICK_SECTIONS / brix.js HM_BRICK_SECTIONS,
        _getFlakeBrickSections (with HOST:<name> per host)."""
        ft = self._brick_file_type()
        if ft == "fl":
            return ["HEAD", "INPX", "OUTX", "TAIL"] + [
                "HOST:" + h for h in self.values.get("flf_hosts") or []]
        if ft == "hm":
            return ["HEAD", "HOME", "TAIL"]
        return ["HEAD", "BOOT", "SYST", "I18N", "NETW", "SERV", "DESK", "AUDI", "USER",
                "PROG", "FONT", "NIXS", "HDWR", "VIRT", "FSYS", "HOME", "TAIL"]

    def _sec_label(self, code: str) -> str:
        """core.js secLabel: the section's name from /api/sections."""
        if self.sec_names is None:
            try:
                d = self.client.get("/api/sections")
                self.sec_names = {x["code"]: x["i18n"] for x in d.get("sections") or []}
                self.sec_host_prefix = d.get("host_prefix") or "HOST:"
            except ApiError:
                self.sec_names = {}
        if code.startswith(self.sec_host_prefix):
            return T["sec.host"].replace("{0}", code[len(self.sec_host_prefix):])
        key = self.sec_names.get(code)
        return T.get(key, code) if key else code

    def _brick_answer(self, data: dict) -> bool:
        """brix.js _handleNestedResponse + _brickErrText: True when the write
        happened."""
        if data.get("error") == "ERR_BRICK_NESTED":
            self.push_screen(Dialog(T["brix.nested.title.refused"],
                                    nested_text(data.get("nested"), "refused"), cancel=None))
            return False
        if data.get("error"):
            self.notify(brick_err_text(data), severity="error")
            return False
        key = ",".join(f"{n.get('file')}|{n.get('inner')}" for n in data.get("nested") or [])
        if key and key not in self.nested_reported:
            self.nested_reported.add(key)
            self.push_screen(Dialog(T["brix.nested.title.existing"],
                                    nested_text(data["nested"], "existing"), cancel=None))
        return True

    def _brick_refresh(self) -> None:
        """preview.js _refreshPreviewForFile."""
        if self.fl is not None:
            self._fl_preview()
        elif self.hm is not None or self.raw is not None:
            try:
                content = self.client.file(self.current_file).get("content", "")
            except ApiError:
                return
            self.code_text = content
            if self.raw is not None and not self._raw_dirty():
                self.m("#raw-editor", TextArea)._nico_path = None
                self.raw["header"], self.raw["orig"] = split_nico_header(content)
                try:
                    self.raw["base"] = self.client.file(self.current_file).get("_base")
                except ApiError:
                    pass
            self._refresh_code()
        elif self.form is not None:
            self._preview()

    def _blocks(self) -> dict | None:
        try:
            d = self.client.get(f"/api/brix/blocks?file={urllib.parse.quote(self.current_file)}")
        except ApiError as err:
            self.notify(t_err(err.code), severity="error")
            return None
        return d.get("blocks") or {}

    async def _brick_insert(self) -> None:
        """brix.js insertBrix: name and section, errors in the dialog; the
        new brick opens in its editor."""
        secs = [(self._sec_label(c), c) for c in self._brick_sections()]

        def submit(name: str, section: str) -> str | None:
            d = self.client.request("POST", "/api/brick", {"name": name, "section": section,
                                                          "file": self.current_file})
            if d.get("error") == "ERR_BRICK_NESTED":
                self._brick_answer(d)
                return ""
            if d.get("error"):
                return brick_err_text(d)
            self._brick_answer(d)
            self.last_brick = d.get("brick_name") or name
            return None
        name = await self._ask(BrickInsert(secs, submit))
        if not name:
            return
        self.notify(T["brix.inserted"].replace("{0}", self.last_brick))
        self._brick_refresh()
        blocks = self._blocks() or {}
        if self.last_brick in blocks:
            await self._brick_edit(self.last_brick, blocks[self.last_brick])

    async def _brick_list(self) -> None:
        blocks = self._blocks()
        if blocks is None:
            return
        if not blocks:
            self.notify(T["brix.noBlocks"], severity="error")
            return
        rows = []
        for name, b in sorted(blocks.items(), key=lambda kv: (
                self._brick_sections().index(kv[1].get("section"))
                if kv[1].get("section") in self._brick_sections() else 99, kv[1].get("order", 0))):
            tag = (f" · {T['brix.inactiveTag']}" if b.get("inactive") else "") + \
                (f" · {T['brix.reservedTag']}" if name == RESERVED_BRICK else "")
            rows.append((name, f"{self._sec_label(b.get('section', ''))} / #{b.get('order')}"
                               f" · {name}{tag}"))
        name = await self._ask(PickList("Nix-Brix", rows))
        if not name:
            return
        await self._brick_actions(name, blocks[name])

    async def _brick_actions(self, name: str, b: dict) -> None:
        """preview.js menuItems: what the ⋮ menu of this brick offers."""
        if name == RESERVED_BRICK:
            items = [("delete", T["brix.menuDelete"])]
        else:
            # Bearbeiten stands for the web's click on the brick body
            items = [("edit", T["term.edit"]),
                     ("rename", T["brix.menuRename"]), ("move", T["brix.menuMove"]),
                     ("split", T["brix.menuSplit"])]
            if self.form is not None and not b.get("inactive"):
                items.append(("adopt", T["brix.menuAdopt"]))
            items += [("toggle", T["brix.menuActivate" if b.get("inactive")
                                     else "brix.menuDeactivate"]),
                      ("delete", T["brix.menuDelete"])]
        what = await self._ask(PickList(f"{T['brix.menuTitle']}: {name}", items))
        if what == "edit":
            await self._brick_edit(name, b)
        elif what == "rename":
            await self._brick_rename(name)
        elif what == "move":
            await self._brick_move(name, b)
        elif what == "split":
            await self._brick_split(name)
        elif what == "adopt":
            d = self.client.request("POST", "/api/brick/adopt", {"name": name,
                                                                "file": self.current_file})
            if d.get("error"):
                self.notify(brick_err_text(d), severity="error")
                return
            self.notify(T["brix.adopted"].replace("{0}", name))
            self.values = dict(self.saved)
            self._load_form()
            await self._clear_fields()
            self._preview()
        elif what == "toggle":
            inactive = not b.get("inactive")
            d = self.client.request("PATCH", f"/api/brick/{urllib.parse.quote(name)}",
                                    {"file": self.current_file, "inactive": inactive})
            if self._brick_answer(d):
                self.notify(T["brix.deactivated" if inactive else "brix.activated"]
                            .replace("{0}", name))
                self._brick_refresh()
        elif what == "delete":
            if not await self._ask(Dialog(T["brix.deleteTitle"],
                                          T["brix.confirmDelete"].replace("{0}", name),
                                          ok=T["brix.deleteConfirmBtn"])):
                return
            d = self.client.request("DELETE", f"/api/brick/{urllib.parse.quote(name)}"
                                              f"?file={urllib.parse.quote(self.current_file)}")
            if not self._brick_answer(d):
                return
            self.notify(T["brix.deleted"].replace("{0}", name))
            if name == RESERVED_BRICK and self.form is not None:
                # preview.js: deleting it drops the deactivated packages
                keep = [x for x in self.values.get("packages") or []
                        if x.get("enabled", True) is not False]
                await self._set_list("packages", keep)
            self._brick_refresh()

    async def _brick_edit(self, name: str, b: dict) -> None:
        """brix.js openBrixInlineEdit / saveBrixInline: the inner lines."""
        inner = "\n".join(b.get("text", "").rstrip("\n").split("\n")[1:-1])

        def save(content: str) -> bool:
            d = self.client.request("PATCH", f"/api/brick/{urllib.parse.quote(name)}",
                                    {"content": content, "file": self.current_file})
            if d.get("error") and d.get("error") != "ERR_BRICK_NESTED":
                msg = brick_err_text(d)
                if d.get("details"):
                    msg += ": " + bracket_details(d["details"])
                self.notify(msg, severity="error")
                return False
            if not self._brick_answer(d):
                return False
            self.notify(T["brix.editSaved"])
            return True
        # The line below the brick's start marker, numbered as in the file.
        at = next((i for i, l in enumerate(self.code_text.split("\n"), 1) if re.match(
            rf"\s*# <brick: .*#\d+ {re.escape(name)}\b", l)), 0)
        if await self._ask(BrickEdit(name, inner, save, at + 1)):
            self._brick_refresh()

    async def _brick_rename(self, name: str) -> None:
        def submit(new: str) -> str | None:
            d = self.client.request("POST", "/api/brick/rename", {
                "old_name": name, "new_name": new, "file": self.current_file})
            if d.get("error") == "ERR_BRICK_NESTED":
                self._brick_answer(d)
                return ""
            if d.get("error"):
                return brick_err_text(d)
            self._brick_answer(d)
            self.last_brick = d.get("new_name") or new
            return None
        if await self._ask(BrickName(T["brix.renameTitle"], T["brix.renameInfo"],
                                     T["brix.renameLabel"], name, T["brix.renameBtn"],
                                     submit)):
            self.notify(T["brix.renamed"].replace("{0}", self.last_brick))
            self._brick_refresh()

    async def _brick_split(self, name: str) -> None:
        def submit(line: str) -> str | None:
            if not line.strip().isdigit() or int(line) < 1:
                return T["brix.errSplitLine"]
            d = self.client.request("POST", "/api/brick/split", {
                "name": name, "split_line": int(line), "new_name": f"{name}-2",
                "file": self.current_file})
            if d.get("error") == "ERR_BRICK_NESTED":
                self._brick_answer(d)
                return ""
            if d.get("error"):
                return brick_err_text(d)
            self._brick_answer(d)
            self.last_brick = d.get("new_name") or f"{name}-2"
            return None
        if await self._ask(BrickName(T["brix.splitTitle"], T["brix.splitInfo"],
                                     T["brix.splitLineLabel"], "1", T["brix.splitBtn"],
                                     submit, check_name=False)):
            self.notify(T["brix.split"].replace("{0}", self.last_brick))
            self._brick_refresh()

    async def _brick_move(self, name: str, b: dict) -> None:
        secs = [(self._sec_label(c), c) for c in self._brick_sections()]

        def submit(section: str, order: str) -> str | None:
            if not section or not order.strip().isdigit() or int(order) < 1:
                return T["brix.movePosError"]
            d = self.client.request("POST", "/api/brick/move", {
                "name": name, "section": section, "order": int(order),
                "file": self.current_file})
            if d.get("error") == "ERR_BRICK_NESTED":
                self._brick_answer(d)
                return ""
            if d.get("error"):
                self.notify(brick_err_text(d), severity="error")
                return ""
            self._brick_answer(d)
            return None
        src = f"{b.get('section', '?')} #{b.get('order', '?')} · {name}"
        if await self._ask(BrickMove(src, secs, b.get("section") or "TAIL",
                                     str(b.get("order") or 1), submit)):
            self.notify(T["brix.moved"].replace("{0}", name))
            self._brick_refresh()

    def action_help(self) -> None:
        self._open_menu("help", "help")

    def action_nixos(self) -> None:
        self._open_menu("nixos", "nixos")

    def action_tools(self) -> None:
        self._open_menu("tools", "tools")

    def action_settings(self) -> None:
        if self._on_main():
            self.run_worker(self._open_settings())

    def _help_items(self) -> list:
        """ui.js /api/selfupdate/status: the update entry when NiCo runs
        from the Nix store - asked once, it does not change while running."""
        if self._installed is None:
            try:
                self._installed = bool(self.client.get("/api/selfupdate/status").get("installed"))
            except ApiError:
                self._installed = False
        return [i for i in MENUS["help"] if i[0] != "selfupdate" or self._installed]

    async def _selfupdate(self) -> None:
        """ui.js selfupdate-btn: the profile entry (with the release to read
        the installed programs), the question, saved, then the monitor."""
        c = self.client
        entry = c.request("GET", "/api/selfupdate/entry")
        if entry.get("error") == "ERR_HOST_READ_OFF":
            v = await self._ask(Choice(T["hostRead.askTitle"], T["hostRead.askProfile"],
                                       [("cancel", T["dialog.cancel"]),
                                        ("once", T["hostRead.once"]),
                                        ("always", T["hostRead.release"])]))
            if v == "once":
                c.read_once.add("read_host_profile")
            elif v == "always":
                try:
                    c.save_setting("machine", "read_host_profile", True)
                except ApiError:
                    self.notify(T["toast.error"], severity="error")
                    return
            else:
                return
            entry = c.request("GET", "/api/selfupdate/entry")
        if not entry or entry.get("error"):
            self.notify(t_err(entry.get("error")) or T["toast.error"], severity="error")
            return
        if not await self._ask(Dialog(T["header.helpUpdate"],
                                      escape_markup(tr("selfupdate.confirm", entry.get("url", ""))),
                                      ok=T["header.helpUpdate"])):
            return
        if not await self._save_all_open():
            return
        d = c.request("POST", "/api/selfupdate")
        if not d.get("success"):
            if await self._handle_busy(d.get("error")):
                return
            self.notify(t_err(d.get("error")) or T["toast.error"], severity="error")
            return
        await self._attach_rebuild()

    async def _choose_lang(self) -> None:
        """core.js chooseLang: the header's language list, English first.
        The open file is saved first - the terminal builds itself anew in
        the new language (__main__), where the web swaps its texts."""
        rows = [(c, ("● " if c == LANG else "  ") + f"{_lang.FLAGS.get(c, '')} {c.upper()}")
                for c in _lang.available()]
        code = await self._ask(PickList(LANG_TITLE, rows))
        await self._set_lang(code)

    async def _set_lang(self, code: str | None) -> None:
        if not code or code == LANG:
            return
        if not await self._save_all_open():
            return
        if self.client is not None:
            self.client.request("PATCH", "/api/app/settings", {"language": code})
        self.exit(("relang", self.current_file))

    async def _open_settings(self, at: tuple | None = None) -> None:
        """admin.js openAdmin: what is open is saved first."""
        await self._save_all_open()
        self.push_screen(SettingsScreen(self.settings, self.client, at))

    def _show_keys(self) -> None:
        rows = "\n".join(f"{k.upper():>4}  {l}" for k, l, _a, _s in KEYS)
        more = "\n".join(" " + line for line in T["term.keysHelp"].split("\n"))
        self.push_screen(Dialog(T["keys.title"], rows + "\n\n" + more, ok=T["dialog.ok"], cancel=None))

    def action_toggle_view(self) -> None:
        if self._on_main():
            self._go("right")

    def _changes(self) -> str:
        return "\n".join(
            f"  {FIELDS[k][1]}: {self._describe(k, self.saved[k], v)}"
            for k, v in self.values.items() if v != self.saved[k])

    @staticmethod
    def _describe(key: str, old, new) -> str:
        """One change for the save and discard dialogs."""
        if key == "packages":
            before = {p["attr"]: p.get("enabled", True) is not False for p in old or []}
            after = {p["attr"]: p.get("enabled", True) is not False for p in new or []}
            parts = [f"+{a}" for a in after if a not in before]
            parts += [f"−{a}" for a in before if a not in after]
            parts += [f"{a} {T['term.on'] if on else T['term.off']}" for a, on in after.items()
                      if a in before and before[a] != on]
            return ", ".join(parts)
        if key == "users":
            names = lambda us: ", ".join(u.get("username") or "?" for u in us or []) or "–"
            return (f"{names(old)} → {names(new)}" if names(old) != names(new)
                    else f"{names(new)}: {T['term.changed']}")
        if key == "flatpak_remotes":
            names = lambda rs: ", ".join(r.get("name") or "?" for r in rs or []) or "–"
            return f"{names(old)} → {names(new)}"
        if "\n" in str(old) + str(new):
            return T["term.changed"]
        return f"{old} → {new}"

    def action_save(self) -> None:
        if not self._on_main():
            return
        self.run_worker(self._save_active())

    async def _save_active(self) -> bool:
        """sidebar.js saveActive (disk button, Ctrl+S): no question first.
        The text as it is; the HM panel's pending save now; the form when
        changed - a co file always, so the file on disk is the one the
        preview shows (rescued comments, rest bricks)."""
        if self.raw is not None:
            return await self._save_raw()        # says itself "Datei gespeichert."
        if self.form is None and self.hm is None and self.fl is None:
            return True
        ok = True
        if self.fl is not None:
            ok = await self._fl_save()
        elif self.hm is not None:
            if self.hm_timer is not None:
                self._hm_flush()
            elif self.hm_pending is not None:
                self._hm_save()
            ok = not self.hm_failed
        elif self._real_changes() or self.file_type == "co":
            ok = await self._write_form()
        if ok:
            self.notify(T["toast.saved"])
        return ok

    async def _ask(self, screen):
        """A dialog inside a flow: waits for its answer (in a worker)."""
        return await self.push_screen_wait(screen)

    async def _close(self, scr) -> None:
        """Close this window, not the one on top: a warning standing on it
        is answered first (Codex 2026-12-27 - pop_screen() hit the warning,
        or a check `self.screen is scr` left the window up for good)."""
        import asyncio
        while scr in self.screen_stack and self.screen is not scr:
            await asyncio.sleep(0.1)
        if scr in self.screen_stack:
            self.pop_screen()

    def _close_soon(self, scr) -> None:
        """_close from code that cannot wait. Already on top: at once, as
        before; otherwise as soon as what stands on it is gone."""
        if self.screen is scr:
            self.pop_screen()
        elif scr in self.screen_stack:
            self.run_worker(self._close(scr))

    # ── Warnings in the headers of any answer (client.notices; core.js
    #    _noteCheckpointError, _noteCheckpointSkipped, _noteLinkOut,
    #    _noteIndexMarked): said once for every way that wrote or read.
    def _client_notice(self, kind: str, value) -> None:
        """client.on_notice - from the app's thread or a worker thread."""
        if getattr(self, "_loop", None) is None:
            return
        if threading.get_ident() == getattr(self, "_thread_id", None):
            self.call_later(self._note, kind, value)
        else:
            self.call_from_thread(self.call_later, self._note, kind, value)

    def _note(self, kind: str, value) -> None:
        if kind == "link_out":
            if value in self._link_named:
                return
            self._link_named.add(value)
        elif kind in self._notes_open:
            return
        else:
            self._notes_open.add(kind)
        self.run_worker(self._show_note(kind, value))

    async def _show_note(self, kind: str, value) -> None:
        # A window that closes itself (Busy, RebuildRunning) would close the
        # warning instead and stay up without a button (Codex 2026-12-27,
        # T-Busy): the warning waits until it is gone.
        import asyncio
        while any(getattr(sc, "SELF_CLOSING", False) for sc in self.screen_stack):
            await asyncio.sleep(0.1)
        try:
            if kind == "link_out":
                await self._ask(Dialog("NiCo", escape_markup(tr("errors.ERR_LINK_OUT", value)),
                                       ok=T["dialog.close"], cancel=None))
            elif kind == "checkpoint_error":
                await self._ask(Dialog("NiCo", escape_markup(tr("git.checkpointFailed", t_err(value))),
                                       ok=T["dialog.close"], cancel=None))
            elif kind == "checkpoint_skipped":
                files = list(value.get("files") or [])
                if value.get("more"):
                    files.append(tr("git.skippedLarge.more", value["more"]))
                body = T["git.skippedLarge.body"] + "\n\n" + T[
                    "git.skippedLarge.incompletePushed" if value.get("pushed")
                    else "git.skippedLarge.incomplete"]
                if files:
                    body += "\n\n" + "\n".join(files)
                await self._ask(Dialog(T["git.skippedLarge.title"], escape_markup(body),
                                       ok=T["dialog.ok"], cancel=None))
            elif kind == "index_marked":
                if not await self._ask(Dialog("NiCo", escape_markup(T["git.indexMarked"]),
                                              ok=T["git.indexMarkedGo"])):
                    return
                r = self.client.request("POST", "/api/git/index-accept",
                                        {"checkpoint": bool(value)})
                if r.get("error"):
                    self.notify(t_err(r["error"]) or T["toast.error"], severity="error")
                elif not value:
                    self.notify(T["git.indexMarkedAgain"])
        finally:
            self._notes_open.discard(kind)

    async def _write_form(self, overwrite: bool = False) -> bool:
        """The whole form back to the server, as the web form saves
        (save.js _postCoForm). Changed outside meanwhile: askChangedOutside
        - reload takes the disk state and stops, overwrite writes. True
        when it is on disk."""
        if not self._hash_typed_passwords():
            return False
        form = self._form_out()
        path = self.current_file
        try:
            self.client.save_form(form, path, host=self._host_of(path), overwrite=overwrite)
        except ApiError as err:
            if err.code == "ERR_CHANGED_OUTSIDE" and not overwrite:
                choice = await self._ask(OutsideText(path, self.client,
                                                     (self.form or {}).get("_base"), False))
                if choice == "overwrite":
                    return await self._write_form(overwrite=True)
                if choice == "reload":
                    self.values = dict(self.saved)
                    self._load_form()
                    await self._clear_fields()
                    self._go("chapters")
                    self.notify(T["outside.reloaded"])
                return False
            self.notify(tr("term.notSavedErr", t_err(err.code)), severity="error")
            return False
        self.saved = dict(self.values)
        self._load_form()      # fresh form and base: the file as written
        return True

    async def _save_raw(self, overwrite: bool = False, force: bool = False) -> bool:
        """sidebar.js _saveRawFile: header + text back with the base it was
        read from; hardware file, changed outside and nesting are asked.
        True when it is on disk."""
        raw = self.raw
        body = self.m("#raw-editor", TextArea).text
        path = raw["path"]
        if path.split("/")[-1] == "hardware-configuration.nix" and not (overwrite or force):
            if not await self._ask(Dialog("hardware-configuration.nix",
                                          T["sidebar.hwSaveConfirm"], ok=T["dialog.ok"])):
                return False
        content = raw["header"] + "\n" + body if raw["header"] else body
        data = self.client.write_file(path, content, raw["base"], overwrite=overwrite,
                                      force=force)
        err = data.get("error")
        if err == "ERR_CHANGED_OUTSIDE" and not overwrite:
            choice = await self._ask(OutsideText(data.get("file") or path, self.client,
                                                 raw["base"], True))
            if choice == "discard":
                self.m("#raw-editor", TextArea)._nico_path = None
                self._open_file(path)
                self.notify(T["outside.discarded"])
                return False
            if choice != "overwrite":
                return False
            return await self._save_raw(overwrite=True, force=force)
        if err == "ERR_BRICK_NESTED" and not force:
            if not await self._ask(Dialog(T["brix.nested.title.confirm"],
                                          nested_text(data.get("nested"), "confirm"),
                                          ok=T["brix.nested.saveAnyway"],
                                          cancel=T["brix.nested.back"])):
                return False
            return await self._save_raw(overwrite=overwrite, force=True)
        if not data.get("success"):
            self.notify(t_err(err), severity="error")
            return False
        key = ",".join(f"{n.get('file')}|{n.get('inner')}" for n in data.get("nested") or [])
        if key and key not in self.nested_reported:     # ui.js reportNestedBricks: once
            self.nested_reported.add(key)
            self.push_screen(Dialog(T["brix.nested.title.existing"],
                                    nested_text(data["nested"], "existing"), cancel=None))
        raw["base"] = (data.get("bases") or {}).get(path, raw["base"])
        raw["orig"] = body
        self.m("#raw-editor", TextArea)._nico_fill = body
        self.notify(T["git.pushAutoSuccess"] if data.get("pushed") else T["sidebar.rawSaveOk"])
        if data.get("push_error"):
            self.notify(t_err(data.get("push_error_code")) or str(data["push_error"]),
                        severity="error")
        self._recheck_mappable(path)
        self._refresh_title()
        return True

    def _recheck_mappable(self, path: str) -> None:
        """sidebar.js _recheckMappable: after a text save only the left side
        and the switch change, the editor stays. Broken now: the reason.
        Readable again: it stays in text mode, marked #r (not in pro mode)."""
        try:
            fresh = self.client.file(path)
        except ApiError:
            return
        if fresh.get("error") or self.raw is None or self.raw["path"] != path:
            return
        text = self.m("#raw-editor", TextArea).text
        if fresh.get("_base") and text == self.raw["orig"]:
            self.raw["base"] = fresh["_base"]
        if fresh.get("unmappable"):
            self.unmappable = True
            self.text_reason = fresh.get("unmappable_reason") or "unmappable"
        elif self.unmappable:
            self.unmappable = False
            self.text_reason = "text"
            if self.panel_default != "x":
                try:
                    d = self.client.post("/api/file/panel-mode", {"path": path, "mode": "r"})
                    if not d.get("error"):
                        again = self.client.file(path)
                        if again.get("_base") and text == self.raw["orig"]:
                            self.raw["base"] = again["_base"]
                        self.raw["header"] = split_nico_header(again.get("content", ""))[0]
                        self._refresh_code()
                except ApiError:
                    pass
        else:
            return
        self._sync_panel_toggle()
        self.call_after_refresh(self._show_text_hint)

    async def _save_before_switch(self) -> bool:
        """sidebar.js selectFile: the HM panel, a changed form and unsaved
        text are saved before another file opens; if one fails, or a
        question is answered with no, the switch does not happen."""
        self._hm_flush()
        if self.hm_failed:
            return False
        if self.form is not None and self._real_changes():
            return await self._write_form()
        if self._fl_dirty():
            return await self._fl_save()
        if self._raw_dirty():
            return await self._save_raw()
        return True

    async def _switch_file(self, path: str) -> None:
        if path != self.current_file and not await self._save_before_switch():
            return
        await self._clear_fields()
        self._open_file(path)
        # sidebar.js _renderFileIntoView: an untyped file in the editor asks
        if self.raw is not None and self.file_type is None and self.text_reason is None:
            self.push_screen(SetType(), self._set_type)

    def action_discard(self) -> None:
        if not self._on_main():
            return
        if self._raw_dirty():
            def back(ok: bool) -> None:
                if ok:
                    self.m("#raw-editor", TextArea).load_text(self.raw["orig"])
                    self._refresh_title()
                    self.notify(T["term.discarded"])
            self.push_screen(Dialog(T["term.discardTitle"], tr("term.discardText", self.raw["path"]),
                                    ok=T["term.keyDiscard"]), back)
            return
        changes = self._changes()
        if not changes:
            self.notify(T["term.nothingToDiscard"])
            return

        async def done(ok: bool) -> None:
            if ok:
                self.values = dict(self.saved)
                self._load_form()         # the state on disk, also from outside
                await self._clear_fields()
                self._go("chapters")
                self._refresh_title()
                self.notify(T["term.discarded"])
        self.push_screen(Dialog(T["term.discardTitle"], changes, ok=T["term.keyDiscard"]), done)

    def _validate(self) -> None:
        self.run_worker(self._run_validation())

    def _sec_params(self, params) -> list:
        """core.js secParams: section codes in a parameter by name."""
        self._sec_label("HEAD")                       # loads the table once
        out = []
        for p in params or []:
            parts = str(p).split(", ")
            if all(x in self.sec_names or x.startswith(self.sec_host_prefix) for x in parts):
                out.append(", ".join(f'"{self._sec_label(x)}"' for x in parts))
            else:
                out.append(p)
        return out

    def _flake_hosts(self) -> dict:
        """rebuild.js _fetchFlakeHosts."""
        try:
            d = self.client.get("/api/flake/hosts")
        except ApiError:
            return {"flake_mode": False, "hosts": []}
        if d.get("flake_mode") and not d.get("hosts") and d.get("build_hosts"):
            d["hosts"] = d["build_hosts"]
        d["hosts"] = [h["name"] if isinstance(h, dict) else h for h in d.get("hosts") or []]
        return d

    async def _save_all_open(self) -> bool:
        """Everything open on disk first, a refused save stops (admin.js
        runValidation: saveActive, flakeSave, _autoSave, _writeNix - in the
        terminal one file is open, and its save writes the .nix)."""
        if self.raw is not None and not self._raw_dirty():
            return True
        if self.form is None and self.hm is None and self.fl is None and self.raw is None:
            return True
        return await self._save_active_quiet()

    async def _save_active_quiet(self) -> bool:
        if self.raw is not None:
            return await self._save_raw()
        if self.fl is not None:
            return await self._fl_save()
        if self.hm is not None:
            if self.hm_timer is not None:
                self._hm_flush()
            elif self.hm_pending is not None:
                self._hm_save()
            return not self.hm_failed
        if self._real_changes() or self.file_type == "co":
            return await self._write_form()
        return True

    async def _run_validation(self) -> None:
        """admin.js runValidation."""
        if not await self._save_all_open():
            return
        host = None
        info = self._flake_hosts()
        if info.get("flake_mode"):
            if len(info["hosts"]) > 1:
                # admin.js runValidation: this machine first, as the rebuild
                try:
                    dh = self.client.request("GET", "/api/rebuild/default-host").get("default_host")
                except ApiError:
                    dh = None
                host = await self._ask(HostPicker(info["hosts"], default=dh))
                if host is None:
                    return
            elif len(info["hosts"]) == 1:
                host = info["hosts"][0]
        d = self.client.request("POST", "/api/validate", {"host": host})
        if not isinstance(d.get("findings"), list):
            await self._ask(Dialog(T["admin.validation.resultsTitle"],
                                   T["validator.checkFailed"].replace(
                                       "{0}", t_err(d.get("error")) or "HTTP"),
                                   ok="OK", cancel=None))
            return
        self.push_screen(ValidationResults(d["findings"], self._sec_params, self.client,
                                           open_settings=self.action_settings))

    def _rebuild(self) -> None:
        self.run_worker(self._open_rebuild("switch"))

    # ── Rebuild (rebuild.js openRebuild / _rebuildFlow)
    async def _open_rebuild(self, mode: str) -> None:
        try:
            own = self.client.get("/api/status").get("own_config") is not False
        except ApiError:
            own = True
        if not own:
            await self._ask(Dialog(T["rebuild.title"], t_err("ERR_NOT_OWN_CONFIG"), cancel=None))
            return
        if self.rebuild_flow:
            self.notify(T["rebuild.preparing.busy"], severity="error")
            return
        self.rebuild_flow = True
        self.prep = Preparing()
        self.push_screen(self.prep)
        try:
            await self._rebuild_flow(mode)
        finally:
            self._prep_hide()
            self.prep = None
            self.rebuild_flow = False

    def _prep_hide(self) -> None:
        if self.prep is not None:
            self._close_soon(self.prep)

    def _prep_step(self, key: str) -> None:
        # A popped screen loses its widgets: shown again, it is a new one.
        if self.prep is None:
            return
        if self.screen is not self.prep:
            self.prep = Preparing(key)
            self.push_screen(self.prep)
        else:
            self.prep.step(key)

    async def _rebuild_flow(self, mode: str) -> None:
        c = self.client
        job = c.request("GET", "/api/rebuild/status").get("job") or {}
        if job.get("running") and job.get("mode") == "dryrun":
            self.notify(t_err("ERR_BUSY_DRYRUN"), severity="error")
            return
        if job.get("running"):
            self.notify(T["rebuild.alreadyRunning"], severity="error")
            self._prep_hide()
            await self._attach_rebuild()
            return
        if not await self._foreign_gate():
            return
        info = self._flake_hosts()
        hostname = None
        if info.get("flake_mode"):
            if not info["hosts"]:
                self.notify(T["flake.noHosts"], severity="error")
                return
            if len(info["hosts"]) == 1:
                hostname = info["hosts"][0]
            else:
                dh = c.request("GET", "/api/rebuild/default-host").get("default_host")
                self._prep_hide()
                hostname = await self._ask(HostPicker(info["hosts"], T["rebuild.title"],
                                                      default=dh))
                if hostname is None:
                    return
            c.request("PATCH", "/api/app/settings", {"default_host": hostname})
        self._prep_hide()
        opts = await self._ask(RebuildOptions(c, info, hostname, mode))
        if opts is None:
            return
        eff = opts.get("mode") or mode
        self._prep_step("rebuild.preparing.save")
        if not await self._save_all_open():
            return
        self._prep_step("rebuild.preparing.validate")
        if not await self._validation_gate([hostname] if hostname else [], eff):
            return
        self._prep_hide()
        self.prep = None
        pre = await self._precheck(hostname, opts)
        if pre is None:
            return
        opts["safeMode"] = pre["safeMode"]
        if opts.get("useTerminal"):
            d = c.request("POST", "/api/rebuild/open-terminal", {
                "hostname": hostname, "mode": eff, "update_flake": opts["updateFlake"],
                "update_inputs": opts["updateInputs"], "safe_mode": opts["safeMode"],
                "safe_jobs": opts["safeJobs"], "safe_cores": opts["safeCores"],
                "shutdown_after": opts["shutdownAfter"],
                "push_shutdown_after": opts["pushShutdownAfter"]})
            if d.get("error"):
                self.notify(T["rebuild.terminalError"] if d["error"] == "ERR_NO_TERMINAL"
                            else t_err(d["error"]), severity="error")
            else:
                self.notify(T["rebuild.terminalLaunched"])
            return
        pw = await self._ask(SudoPrompt())
        if pw is None:
            return
        nonce = c.request("POST", "/api/sudo/acquire", {"password": pw}).get("nonce") or ""
        body = {"mode": eff, "hostname": hostname, "sudo_nonce": nonce,
                "update_flake": bool(opts["updateFlake"]),
                "update_inputs": opts["updateInputs"], "safe_mode": bool(opts["safeMode"]),
                "safe_jobs": opts["safeJobs"], "safe_cores": opts["safeCores"],
                "verbose": bool(opts["verbose"])}
        if pre.get("fetchMib") is not None:
            body["prefetch_mib"] = pre["fetchMib"]
        d = c.request("POST", "/api/rebuild/start", body)
        if not d.get("success"):
            if await self._handle_busy(d.get("error")):
                return
            self.notify(t_err(d.get("error")) or T["toast.error"], severity="error")
            return
        await self._attach_rebuild()

    async def _handle_busy(self, code: str | None) -> bool:
        """rebuild.js handleBusy."""
        if not code or not (code == "ERR_REBUILD_RUNNING" or code.startswith("ERR_BUSY_")):
            return False
        self.notify(t_err(code), severity="error")
        if code in ("ERR_REBUILD_RUNNING", "ERR_BUSY_GENERATION", "ERR_BUSY_UPDATE"):
            await self._attach_rebuild()
        return True

    async def _foreign_gate(self) -> bool:
        """git.js checkForeignFilesBeforeCommit."""
        d = self.client.request("GET", "/api/git/foreign-files")
        if d.get("error") or not d.get("enabled") or not d.get("pending"):
            return True
        self._prep_hide()
        return bool(await self._ask(ForeignFiles(d["pending"], self.client)))

    async def _index_gate(self) -> bool:
        """core.js indexGate."""
        st = self.client.request("GET", "/api/git/index-check")
        if not st.get("marked"):
            return True
        self._prep_hide()
        if not await self._ask(Dialog(T["rebuild.title"], T["git.indexMarked"],
                                      ok=T["git.indexMarkedGo"])):
            return False
        return not self.client.request("POST", "/api/git/index-accept").get("error")

    async def _validation_gate(self, hosts: list, mode: str) -> bool:
        """rebuild.js _validationGate: silent, only red stops."""
        if not await self._index_gate():
            return False
        targets = hosts or [None]
        seen, findings, failures = set(), [], []
        for host in targets:
            d = self.client.request("POST", "/api/validate",
                                    {"host": host, "build_here": mode != "dryrun"})
            if not isinstance(d.get("findings"), list):
                failures.append((host, t_err(d.get("error")) or "HTTP"))
                continue
            for f in d["findings"]:
                key = "|".join([str(f.get("rule_id")), str(f.get("message_key")),
                                "".join(map(str, f.get("params") or [])), str(f.get("message"))])
                if key in seen:
                    continue
                seen.add(key)
                findings.append(f)
        if failures and not findings and len(targets) == 1:
            self._prep_hide()
            return bool(await self._ask(Dialog(T["rebuild.title"],
                                               tr("validator.gateFailed", failures[0][1]),
                                               ok=T["validator.gateFailedGo"])))
        for host, reason in failures:
            findings.append({"severity": "error", "rule_id": "validator_unavailable",
                             "message": tr("validator.gateHostFailed",
                                           host or "configuration.nix", reason)})
        if not any(f.get("severity") == "error" for f in findings):
            return True
        self._prep_hide()
        return bool(await self._ask(ValidationResults(findings, self._sec_params, self.client,
                                                      gate=True, mode=mode,
                                                      open_settings=self.action_settings)))

    async def _precheck(self, hostname, opts: dict) -> dict | None:
        """rebuild.js _rebuildPrecheck: forecast with Skip, then the
        question about packages compiled here."""
        import asyncio
        skip = asyncio.Event()

        def on_skip() -> None:
            self.client.request("POST", "/api/rebuild/precheck/cancel")
            skip.set()
        wait = PrecheckWait(on_skip)
        self.push_screen(wait)
        fetch = asyncio.ensure_future(asyncio.to_thread(
            self.client.request, "POST", "/api/rebuild/precheck",
            {"hostname": hostname, "update_flake": bool(opts["updateFlake"]),
             "update_inputs": opts["updateInputs"]}, 3600))
        skipper = asyncio.ensure_future(skip.wait())
        await asyncio.wait([fetch, skipper], return_when=asyncio.FIRST_COMPLETED)
        skipper.cancel()
        await self._close(wait)
        plain = {"safeMode": bool(opts["safeMode"]), "fetchMib": None}
        if skip.is_set() or not fetch.done():
            return plain
        data = fetch.result() or {}
        if data.get("skipped") or not data.get("ok"):
            return plain
        mib = data.get("fetch_mib") if isinstance(data.get("fetch_mib"), (int, float)) else None
        heavy = data.get("heavy") if isinstance(data.get("heavy"), list) else []
        if not heavy:
            return {"safeMode": bool(opts["safeMode"]), "fetchMib": mib}
        what = await self._ask(HeavyPackages(heavy, opts))
        if what is None:
            return None
        return {"safeMode": True if what == "safe" else bool(opts["safeMode"]), "fetchMib": mib}

    async def _attach_rebuild(self, from_index: int = 0) -> None:
        """The build locked with its line at the bottom, then the result
        window, the acknowledgement and the summary (closeRebuild)."""
        res = await self._ask(RebuildRunning(self.client, from_index))
        result = RebuildResult(self, res)
        await self._ask(result)
        self.client.request("POST", "/api/rebuild/ack")
        good = res.get("type") == "done" and (res.get("success") or
                                               res.get("activated_with_warnings")) \
            and res.get("kind") not in ("generation", "selfupdate")
        if good:
            await self._rebuild_summary()
        wish = result.wish
        if wish and wish[0] == "validate":
            self._validate()
        elif wish and wish[0] == "open":
            await self._reveal(wish[1], wish[2])
        elif wish and wish[0] == "pulled":
            await self._after_pull(wish[1])
        elif wish and wish[0] == "restart":
            # __main__ ends the server and starts the new NiCo Terminal;
            # the open file is saved, as before the update.
            if await self._save_all_open():
                self.exit(("restart", self.current_file))

    async def _after_pull(self, info: dict) -> None:
        """What came in, then the files again (the web reloads the page)."""
        if not (info or {}).get("commits"):
            return
        await self._ask(TransferInfo("pull", info))
        self._load_files()
        self.values = dict(self.saved)
        await self._clear_fields()
        self._open_file(self.current_file)

    async def _rebuild_summary(self) -> None:
        try:
            if self.client.settings("machine").get("rebuild_summary") is False:
                return
        except ApiError:
            return
        s = self.client.request("GET", "/api/rebuild/summary")
        if not s.get("available") or s.get("job_id") in self.summary_shown:
            return
        self.summary_shown.add(s.get("job_id"))
        await self._ask(RebuildSummary(self.client, s))

    async def _reveal(self, path: str, line: int) -> None:
        """Sidebar.revealLine: the file in its text at that line."""
        if path != self.current_file:
            await self._switch_file(path)
        if self.raw is not None and line:
            ta = self.m("#raw-editor", TextArea)
            # `line` counts over the whole file, the editor from below the header.
            row = line - 1 - header_lines(self.raw["header"])
            ta.cursor_location = (max(0, min(row, ta.document.line_count - 1)), 0)
            self.call_after_refresh(ta.scroll_cursor_visible, center=True)
            ta.focus()

    def _restore_rebuild(self) -> None:
        """restoreRebuildMonitor: a running or unseen rebuild comes back."""
        job = self.client.request("GET", "/api/rebuild/status").get("job") or {}
        if job and job.get("mode") != "dryrun" and (job.get("running") or not job.get("acked")):
            self.run_worker(self._attach_rebuild(0))
        elif job and job.get("mode") == "dryrun" and (job.get("running") or not job.get("acked")):
            self.run_worker(self._restore_dry(job))

    def action_quit_app(self) -> None:
        if not self._on_main():
            return
        self._hm_flush()
        if self._raw_dirty():
            self.push_screen(Dialog(T["term.quitTitle"], tr("term.quitRaw", self.raw["path"]),
                                    ok=T["term.quitNoSave"]),
                             lambda ok: self.exit() if ok else None)
            return
        if self.values == self.saved:
            self.exit()
            return
        self.push_screen(Dialog(T["term.quitTitle"], T["term.quitChanges"] + "\n"
                                + self._changes(), ok=T["term.quitNoSave"]),
                         lambda ok: self.exit() if ok else None)

