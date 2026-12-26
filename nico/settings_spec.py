"""Settings described once, as data (NiCo Terminal, stage A, step 2).

Every interface - the web page, NiCo Terminal - builds its rows from this
list; the backend stores the values as before. One entry, one stored
value, one set of texts (the language files), whatever shows it.

Fields of an entry:
  key       name in settings.json / config.json
  kind      "switch", "select" or "text"
  store     "machine" (settings.json, stays on this computer) or
            "config" (config.json, travels with the config)
  group     "nico" or "config" - the sub tab of the settings
  rubric    language key of the rubric the entry sits in
  label     language key of the name
  info      language key of the ⓘ text, or None
  default   value while nothing is saved; must equal the defaults in
            config_manager.py (checked by a test)
  ui        where it shows: "both", "web" or "terminal". Rule (Martin,
            2026-12-25): what changes what NiCo does shows in both; what
            only changes how one interface looks shows only there.
  options   for "select": where the choices come from, by name - each
            interface knows how to fetch them ("themes" = /api/themes)
  before_on name of a check that runs before a switch goes on, or None
            ("check_write" = may NiCo push? /api/git/check-write)
  before    name of a step before any change is saved, or None
            ("save_open" = save the open file first; refused, the value
            goes back)
  after     name of what follows a change, or None ("reload" = reload
            the page, "reload_tree" = the file tree, "reload_editor" =
            show the open file again, "git_mode" = the interface follows
            the new sync choice)
  show_if   name of a condition the row shows under, or None
            ("git_sync_off" = sync with the remote is off, "has_remote" =
            the config has a remote)

A "select" names its choices in options: a source name (fetched by each
interface), or a fixed list of [value, language key of the label].

Behaviour that is more than "store the value" is named here, never
written out: each interface implements a name once, for every entry that
uses it.

Stage A started with three entries as a probe (Martin, 2026-12-25);
step 4a (2026-12-26) added every setting that stores just one value.
Still outside: NiCo Tray, update mode, default host, directories, remote,
config path and symlink - each has a window or more than one value of its
own behind it (step 4b, with the panel).
"""
from __future__ import annotations

KINDS = ("switch", "select", "text")
STORES = ("machine", "config")
UIS = ("both", "web", "terminal")
OPTION_SOURCES = ("themes",)
BEFORE_ON = ("check_write",)
BEFORE = ("save_open",)
AFTER = ("reload", "reload_tree", "reload_editor", "git_mode")
SHOW_IF = ("git_sync_off", "has_remote")


def _e(key, kind, store, rubric, label, info, default, ui="both",
       options=None, before_on=None, before=None, after=None, show_if=None):
    return {
        "key": key, "kind": kind, "store": store,
        "group": "nico" if store == "machine" else "config",
        "rubric": rubric, "label": label, "info": info, "default": default,
        "ui": ui, "options": options, "before_on": before_on,
        "before": before, "after": after, "show_if": show_if,
    }


_S = "admin.settings."

SETTINGS: list[dict] = [
    # ── NiCo (this machine) ─────────────────────────────────────────────
    _e("git_sync", "switch", "machine", _S + "rubrikGeneral",
       _S + "gitSync", _S + "gitSyncInfo", True, after="git_mode"),
    _e("git_status_only", "switch", "machine", _S + "rubrikGeneral",
       _S + "gitStatusOnly", _S + "gitStatusOnlyInfo", False,
       after="git_mode", show_if="git_sync_off"),
    _e("theme", "select", "machine", _S + "rubrikAppearance",
       _S + "theme", None, "auto", ui="web", options="themes", after="reload"),
    _e("code_view_plain", "switch", "machine", _S + "rubrikAppearance",
       _S + "codeViewPlain", _S + "codeViewPlainInfo", False),
    _e("show_flake_lock", "switch", "machine", _S + "rubrikAppearance",
       _S + "showFlakeLock", _S + "showFlakeLockInfo", False, after="reload_tree"),
    # A terminal window of its own is a matter of the web page only.
    _e("rebuild_terminal", "switch", "machine", _S + "rubrikRebuild",
       _S + "rebuildTerminal", _S + "rebuildTerminalInfo", False, ui="web"),
    _e("prefetch_dry_run", "switch", "machine", _S + "rubrikRebuild",
       _S + "prefetchDryRun", _S + "prefetchDryRunHint", True),
    _e("rebuild_summary", "switch", "machine", _S + "rubrikRebuild",
       _S + "rebuildSummary", _S + "rebuildSummaryHint", True),
    _e("read_net_channels", "switch", "machine", _S + "rubrikNet",
       _S + "readNetChannels", _S + "readNetChannelsHint", False),
    _e("read_host_validator", "switch", "machine", _S + "rubrikHostRead",
       _S + "readValidator", _S + "readValidatorHint", False),
    _e("read_host_hardware", "switch", "machine", _S + "rubrikHostRead",
       _S + "readHardware", _S + "readHardwareHint", False),
    _e("read_host_generations", "switch", "machine", _S + "rubrikHostRead",
       _S + "readGenerations", _S + "readGenerationsHint", False),
    _e("read_host_profile", "switch", "machine", _S + "rubrikHostRead",
       _S + "readProfile", _S + "readProfileHint", False),
    _e("read_host_options", "switch", "machine", _S + "rubrikHostRead",
       _S + "readOptions", _S + "readOptionsHint", False),
    # ── Config (travels with it) ────────────────────────────────────────
    _e("flake_update_on_rebuild", "switch", "config", _S + "rubrikRebuild",
       "admin.flakeUpdate", "admin.flakeUpdateInfo", False),
    _e("push_after_save", "switch", "config", _S + "rubrikGit",
       _S + "pushAfterSave", _S + "pushAfterSaveInfo", False,
       before_on="check_write", show_if="has_remote"),
    _e("push_after_rebuild", "switch", "config", _S + "rubrikGit",
       _S + "pushAfterRebuild", _S + "pushAfterRebuildInfo", False,
       before_on="check_write", show_if="has_remote"),
    _e("git_foreign_guard", "switch", "config", _S + "rubrikGit",
       "git.foreign.toggleLabel", "git.foreign.sectionHint", True),
    _e("panel_default", "select", "config", _S + "rubrikEditor",
       _S + "panelDefault", _S + "panelDefaultInfo", "p",
       options=[["p", _S + "panelDefaultP"], ["r", _S + "panelDefaultR"],
                ["x", _S + "panelDefaultX"]],
       before="save_open", after="reload_editor"),
]

BY_KEY = {e["key"]: e for e in SETTINGS}


def shown_in(ui: str) -> list[dict]:
    """The entries one interface shows ("web" or "terminal")."""
    return [e for e in SETTINGS if e["ui"] in ("both", ui)]
