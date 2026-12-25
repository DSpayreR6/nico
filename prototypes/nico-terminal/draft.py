"""NiCo Terminal – draft of the console interface (step 1, 2026-12-25).

Only a look and feel test: sample data, no access to NiCo, nothing is
written. Layout after Martin's description (Norton Commander style):
  - top: buttons, each bound to an F key
  - left: chapters only, cursor up/down, Enter/Space expands
  - Tab moves to the right side: the fields of the chosen subcategory,
    or (F3) the file tree with the Nix code
  - one fixed colour scheme (Catppuccin Mocha, as in the web interface)

Start:
  nix-shell prototypes/nico-terminal/shell.nix --run "python prototypes/nico-terminal/draft.py"
"""
from __future__ import annotations

import pathlib
import tomllib

from rich.syntax import Syntax
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import (
    Button, Input, Label, OptionList, RichLog, Select,
    Static, Switch, Tree,
)

# ── Colours: read from NiCo's own theme file, as the web interface does ─────
THEME_FILE = (pathlib.Path(__file__).resolve().parents[2]
              / "nico/static/themes/adwaita-dark/theme.toml")


def nico_theme() -> Theme:
    v = tomllib.loads(THEME_FILE.read_text(encoding="utf-8"))["vars"]
    return Theme(
        name="nico-adwaita", dark=True,
        primary=v["accent"], secondary=v["lavender"], accent=v["sky"],
        foreground=v["text"], background=v["base"], surface=v["surface0"],
        panel=v["mantle"], boost=v["surface1"],
        success=v["green"], warning=v["yellow"], error=v["red"],
        variables={"accent-dim": v["accent-dim"], "muted": v["text-muted"]},
    )


# ── Sample data ──────────────────────────────────────────────────────────────
# (key, label, kind, default, info, options)
SECTIONS: dict[str, dict[str, list[tuple]]] = {
    "System": {
        "Grundeinstellungen": [
            ("hostname", "Rechnername", "text", "nix-desktop",
             "Name des Rechners im Netzwerk (networking.hostName).", None),
            ("state_version", "stateVersion", "select", "25.11",
             "Version, mit der das System installiert wurde. Nicht ändern, "
             "wenn man nicht weiß, warum (system.stateVersion).",
             ["24.11", "25.05", "25.11", "26.05", "26.11"]),
        ],
        "Sprache & Tastatur": [
            ("timezone", "Zeitzone", "select", "Europe/Berlin",
             "Zeitzone des Systems (time.timeZone).",
             ["Europe/Berlin", "Europe/Vienna", "Europe/Zurich", "UTC"]),
            ("locale", "Systemsprache", "select", "de_DE.UTF-8",
             "Sprache des NixOS-Systems – nicht die Sprache von NiCo "
             "(i18n.defaultLocale).",
             ["de_DE.UTF-8", "en_US.UTF-8", "fr_FR.UTF-8"]),
            ("keyboard", "Tastatur", "text", "de",
             "Tastaturbelegung der grafischen Oberfläche "
             "(services.xserver.xkb.layout).", None),
        ],
    },
    "Boot": {
        "Bootloader": [
            ("boot_loader", "Bootloader", "select", "systemd-boot",
             "Programm, das beim Einschalten das System startet.",
             ["systemd-boot", "GRUB"]),
            ("boot_limit", "Einträge im Bootmenü", "text", "5",
             "Wie viele generations im Bootmenü stehen.", None),
        ],
        "Kernel": [
            ("kernel", "Kernel", "select", "Standard",
             "Standard ist der Kernel des Channels; Neuester kann mit "
             "NVIDIA, VirtualBox oder ZFS Probleme machen.",
             ["Standard", "Neuester", "LTS 6.12"]),
        ],
    },
    "Desktop": {
        "Oberfläche": [
            ("desktop", "Desktop", "select", "KDE Plasma",
             "Die grafische Oberfläche.",
             ["KDE Plasma", "GNOME", "Cinnamon", "XFCE", "keiner"]),
            ("autologin", "Automatisch anmelden", "switch", False,
             "Ohne Passwortabfrage beim Start anmelden.", None),
        ],
    },
    "Netzwerk": {
        "Firewall": [
            ("firewall", "Firewall an", "switch", True,
             "Blockiert eingehende Verbindungen "
             "(networking.firewall.enable).", None),
            ("tcp_ports", "Offene TCP-Ports", "text", "22",
             "Durch Leerzeichen getrennt "
             "(networking.firewall.allowedTCPPorts).", None),
        ],
    },
    "Wartung & Snapshots": {
        "Aufräumen": [
            ("gc", "Alte generations löschen", "switch", True,
             "Löscht regelmäßig alte generations (nix.gc.automatic).", None),
            ("gc_age", "Älter als", "text", "30d",
             "Zum Beispiel 30d für 30 Tage (nix.gc.options).", None),
        ],
    },
}
FIELDS = {f[0]: f for sub in SECTIONS.values() for fields in sub.values() for f in fields}

FILES = ["configuration.nix", "flake.nix", "hosts/nix-desktop/default.nix",
         "hosts/nix-desktop/hardware-configuration.nix"]

KEYS = [  # (key, label, action, short label for narrow windows)
    ("f1", "Hilfe", "help", "Hilfe"),
    ("f2", "Speichern", "save", "Speich."),
    ("f3", "Dateien", "toggle_view", "Dateien"),
    ("f4", "Prüfen", "validate", "Prüfen"),
    ("f5", "Rebuild", "rebuild", "Rebuild"),
    ("f6", "Zeitmaschine", "timemachine", "Zeitm."),
    ("f7", "Verwerfen", "discard", "Verw."),
    ("f10", "Beenden", "quit_app", "Ende"),
]


KERNELS = {"Standard": None, "Neuester": "pkgs.linuxPackages_latest",
           "LTS 6.12": "pkgs.linuxPackages_6_12"}
DESKTOPS = {"KDE Plasma": "services.desktopManager.plasma6.enable = true;",
            "GNOME": "services.desktopManager.gnome.enable = true;",
            "Cinnamon": "services.xserver.desktopManager.cinnamon.enable = true;",
            "XFCE": "services.xserver.desktopManager.xfce.enable = true;",
            "keiner": "# no desktop"}
# Text that marks a field's line in the code, for the highlight.
FIELD_CODE = {
    "hostname": "networking.hostName", "timezone": "time.timeZone",
    "locale": "i18n.defaultLocale", "keyboard": "xkb.layout",
    "boot_loader": ".enable = true; # loader", "boot_limit": "configurationLimit",
    "kernel": "kernelPackages", "desktop": "# desktop",
    "autologin": "autoLogin.enable", "firewall": "firewall.enable",
    "tcp_ports": "allowedTCPPorts", "gc": "nix.gc.automatic",
    "gc_age": "nix.gc.options", "state_version": "system.stateVersion",
}


def nix_code(v: dict) -> str:
    """configuration.nix from the sample values – only to show the code."""
    ports = " ".join(p for p in str(v["tcp_ports"]).split() if p.isdigit())
    loader = ("boot.loader.systemd-boot.enable = true; # loader"
              if v["boot_loader"] == "systemd-boot"
              else "boot.loader.grub.enable = true; # loader")
    kernel = KERNELS[v["kernel"]]
    kernel = (f"boot.kernelPackages = {kernel};" if kernel
              else "# boot.kernelPackages: channel default")
    return f"""{{ config, pkgs, lib, ... }}:
# nico-version: co#00000000#p#f4
{{
  # ─── HOST ───────────────────────────────────────────────
  networking.hostName = "{v['hostname']}";
  time.timeZone = "{v['timezone']}";
  i18n.defaultLocale = "{v['locale']}";
  services.xserver.xkb.layout = "{v['keyboard']}";

  # ─── BOOT ───────────────────────────────────────────────
  {loader}
  boot.loader.systemd-boot.configurationLimit = {v['boot_limit']};
  {kernel}

  # ─── DESKTOP ────────────────────────────────────────────
  {DESKTOPS[v['desktop']]} # desktop
  services.displayManager.autoLogin.enable = {str(v['autologin']).lower()};

  # ─── NETWORK ────────────────────────────────────────────
  networking.firewall.enable = {str(v['firewall']).lower()};
  networking.firewall.allowedTCPPorts = [ {ports} ];

  # ─── MAINTENANCE ────────────────────────────────────────
  nix.gc.automatic = {str(v['gc']).lower()};
  nix.gc.options = "--delete-older-than {v['gc_age']}";

  system.stateVersion = "{v['state_version']}";
}}
"""


# ── Dialogs ──────────────────────────────────────────────────────────────────
class Dialog(ModalScreen[bool]):
    """A question with buttons. Closed only by a button or Esc (= cancel)."""
    BINDINGS = [Binding("escape", "cancel", "Abbrechen")]

    def __init__(self, title: str, body: str, ok: str | None = "OK",
                 cancel: str | None = "Abbrechen") -> None:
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


class RebuildDialog(ModalScreen[None]):
    """Fake rebuild monitor: lines arrive one by one, Close only at the end."""
    LINES = [
        "$ sudo nixos-rebuild switch --flake .#nix-desktop",
        "building the system configuration...",
        "these 3 derivations will be built:",
        "  /nix/store/…-nixos-system-nix-desktop-26.11.drv",
        "copying path '/nix/store/…-firefox-146.0' from 'https://cache.nixos.org'...",
        "building '/nix/store/…-etc.drv'...",
        "activating the configuration...",
        "setting up /etc...",
        "reloading user units for martin...",
        "Done. The new configuration is /nix/store/…-nixos-system-nix-desktop",
    ]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label("Rebuild läuft …", id="rb-title", classes="dialog-title")
            yield RichLog(id="rb-log", wrap=True, markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Schließen", id="close", disabled=True)

    def on_mount(self) -> None:
        self._i = 0
        self._timer = self.set_interval(0.5, self._next)

    def _next(self) -> None:
        if self._i < len(self.LINES):
            self.query_one("#rb-log", RichLog).write(self.LINES[self._i])
            self._i += 1
            return
        self._timer.stop()
        self.query_one("#rb-title", Label).update("Rebuild erfolgreich")
        btn = self.query_one("#close", Button)
        btn.disabled = False
        btn.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class TimeMachine(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "Schließen")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label("Zeitmaschine – Sicherungspunkte", classes="dialog-title")
            yield OptionList(
                "24.12. 15:52  NiCo: rebuild succeeded",
                "24.12. 15:11  NiCo: local changes",
                "23.12. 23:06  NiCo: rebuild succeeded",
                "22.12. 12:26  NiCo: local changes",
                "21.12. 17:35  NiCo: configuration written",
                id="tm-list")
            yield Static("Enter: diesen Stand ansehen (im Entwurf ohne Wirkung)",
                         classes="dialog-body")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Schließen", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class FieldBox(VerticalScroll):
    """Fields column: Tab goes straight to the first field, not to the box."""
    can_focus = False


class KeyButton(Button):
    """F-key button in the top bar: clickable, but Tab skips it."""
    can_focus = False


NARROW = 110   # below this many columns only one column is shown at a time
PANES = ("chapters", "fields", "right")


# ── App ──────────────────────────────────────────────────────────────────────
class NicoTerminal(App):
    TITLE = "NiCo Terminal"
    CSS = """
    #topbar { height: 3; background: $panel; align-horizontal: center; }
    KeyButton { min-width: 0; width: auto; height: 3; margin: 0;
                padding: 0; border: none; }  /* line-pad 1 is built in */
    KeyButton.spaced { margin: 0 1 0 0; }
    KeyButton:hover { background: $primary 40%; }
    #title { height: 1; background: $primary 25%; padding: 0 1; }
    #body { height: 1fr; }
    #chapters, #fields, #right { border: round $secondary; }
    #chapters:focus-within, #fields:focus-within, #right:focus-within {
        border: round $accent; }
    #chapters { width: 30; }
    #fields { width: 50; display: none; }
    #right { width: 1fr; }
    .field-row { height: 3; }
    .field-label { width: 18; padding: 1 1 0 0; }
    .field-row Input, .field-row Select { width: 1fr; }
    .sub-title { color: $accent; text-style: bold; padding: 0 0 1 0; }
    #file-tree { height: 6; border-bottom: solid $secondary; }
    #code-box { height: 1fr; }
    #code { padding: 0 1; width: auto; }
    #info { height: 2; background: $panel; padding: 0 1; color: $text-muted; }
    .dialog { width: 60; height: auto; max-height: 80%; background: $surface;
              border: thick $accent; padding: 1 2; }
    .dialog.wide { width: 90; }
    .dialog-title { text-style: bold; color: $accent; padding: 0 0 1 0; }
    .dialog-body { padding: 0 0 1 0; }
    .dialog-buttons { height: 3; align-horizontal: right; }
    .dialog-buttons Button { margin: 0 0 0 1; }
    #rb-log { height: 14; border: round $secondary; }
    #tm-list { height: 8; }
    ModalScreen { align: center middle; }
    """
    BINDINGS = [Binding(k, a, l, priority=True) for k, l, a, _s in KEYS] + [
        Binding("escape", "back", "Zurück"),
        # Not priority: inside a text field Ctrl+←/→ keeps jumping by word.
        Binding("ctrl+left", "pane(-1)", "Spalte links"),
        Binding("ctrl+right", "pane(1)", "Spalte rechts"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.saved = {k: f[3] for k, f in FIELDS.items()}
        self.values = dict(self.saved)
        self.editing = False         # fields column open
        self.pane = "chapters"       # column that has the cursor
        self.current_file = "configuration.nix"
        self.current_key: str | None = None   # field with the cursor

    # ── Layout
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            for key, label, action, _short in KEYS:
                yield KeyButton(f"{key.upper()} {label}", id=f"key-{action}")
        yield Static(id="title")
        with Horizontal(id="body"):
            tree: Tree[str] = Tree("Panel", id="chapters")
            tree.show_root = False
            tree.border_title = "Kapitel"
            for chapter, subs in SECTIONS.items():
                node = tree.root.add(chapter, data=None)
                for sub in subs:
                    node.add_leaf(sub, data=f"{chapter}/{sub}")
            yield tree
            box = FieldBox(id="fields")
            box.border_title = "Felder"
            yield box
            with Vertical(id="right") as right:
                right.border_title = "Dateien · Nix-Code"
                ftree: Tree[str] = Tree("Config", id="file-tree")
                ftree.show_root = False
                for f in FILES:
                    ftree.root.add_leaf(f, data=f)
                yield ftree
                with ScrollableContainer(id="code-box"):
                    yield Static(id="code", expand=False)
        yield Static("ⓘ", id="info")

    def on_mount(self) -> None:
        self.register_theme(nico_theme())
        self.theme = "nico-adwaita"
        # A Tree starts with no cursor: the first Enter did nothing.
        for tid in ("#chapters", "#file-tree"):
            self.query_one(tid, Tree).cursor_line = 0
        self.query_one("#chapters", Tree).focus()
        self._refresh_title()
        self._refresh_code()
        self._layout()

    def on_resize(self, event) -> None:
        self._layout()
        self._refresh_title()

    def _narrow(self) -> bool:
        return self.size.width < NARROW

    def _layout(self) -> None:
        """Wide: all open columns side by side. Narrow: only the column with
        the cursor, the others are reached with Enter/Esc/F3 or Ctrl+←/→."""
        narrow = self._narrow()
        show = {
            "chapters": not narrow or self.pane == "chapters",
            "fields": self.editing and (not narrow or self.pane == "fields"),
            "right": not narrow or self.pane == "right",
        }
        for key, label, action, short in KEYS:
            btn = self.query_one(f"#key-{action}", KeyButton)
            btn.label = f"{key.upper()} {short if narrow else label}"
            btn.set_class(not narrow, "spaced")
            btn.refresh(layout=True)
        for name in PANES:
            w = self.query_one(f"#{name}")
            w.display = show[name]
            if narrow:
                w.styles.width = "1fr"
            else:
                w.styles.width = {"chapters": 30, "fields": 50, "right": "1fr"}[name]

    def _refresh_title(self) -> None:
        dirty = self.values != self.saved
        mark = "   [b $warning]● ungespeichert[/]" if dirty else ""
        if self._narrow():
            self.query_one("#title", Static).update(
                f"[b $accent]▌NiCo[/] [b]NixOS Configurator[/]   nix-desktop{mark}")
            return
        self.query_one("#title", Static).update(
            "[b $accent]▌NiCo[/] [b]NixOS Configurator[/] [$text-muted]· Terminal · Entwurf[/]"
            f"   [$foreground]~/.nixos-config · Host nix-desktop[/]{mark}")

    def _refresh_code(self) -> None:
        if self.current_file != "configuration.nix":
            code = f"# {self.current_file}\n# (im Entwurf nur configuration.nix mit Inhalt)\n"
            lines: set[int] = set()
        else:
            code = nix_code(self.values)
            mark = FIELD_CODE.get(self.current_key or "")
            lines = {n for n, line in enumerate(code.splitlines(), 1)
                     if mark and mark in line}
        self.query_one("#code", Static).update(
            Syntax(code, "nix", theme="ansi_dark", line_numbers=True,
                   word_wrap=False, highlight_lines=lines))
        self.query_one("#right").border_title = f"Dateien · {self.current_file}"

    # ── Moving between columns
    def _go(self, pane: str) -> None:
        self.pane = pane
        self._layout()
        self._refresh_title()
        if pane == "chapters":
            self.query_one("#chapters", Tree).focus()
        elif pane == "fields":
            first = self.query("#fields Input, #fields Select, #fields Switch").first()
            first.focus()
        else:
            self.query_one("#file-tree", Tree).focus()

    def action_pane(self, step: int) -> None:
        order = [p for p in PANES if p != "fields" or self.editing]
        i = order.index(self.pane) if self.pane in order else 0
        self._go(order[(i + step) % len(order)])

    def action_back(self) -> None:
        if self.pane == "fields":
            self._close_fields()
        elif self.pane == "right":
            self._go("chapters")

    def _close_fields(self) -> None:
        self.editing = False
        self.current_key = None
        self._refresh_code()
        self._go("chapters")

    # ── Chapters → fields
    async def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if event.control.id == "file-tree":
            self.current_file = event.node.data
            self._refresh_code()
            return
        if not event.node.data:
            return            # a chapter: Enter only expands it
        chapter, sub = event.node.data.split("/", 1)
        box = self.query_one("#fields", FieldBox)
        await box.remove_children()
        widgets = [Label(f"{chapter} › {sub}", classes="sub-title")]
        for key, label, kind, _default, _info, options in SECTIONS[chapter][sub]:
            val = self.values[key]
            if kind == "text":
                w = Input(value=str(val), id=f"f-{key}")
            elif kind == "select":
                w = Select([(o, o) for o in options], value=val,
                           allow_blank=False, id=f"f-{key}")
            else:
                w = Switch(value=bool(val), id=f"f-{key}")
            widgets.append(Horizontal(Label(label, classes="field-label"), w,
                                      classes="field-row"))
        await box.mount_all(widgets)
        self.current_file = "configuration.nix"
        self.editing = True
        self._go("fields")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter in a text field: next field; in the last one, close."""
        fields = list(self.query("#fields Input, #fields Select, #fields Switch"))
        i = fields.index(event.input)
        if i + 1 < len(fields):
            fields[i + 1].focus()
        else:
            self._close_fields()

    # ── Field changes, code and the info line
    def _changed(self, widget_id: str | None, value) -> None:
        if not widget_id or not widget_id.startswith("f-"):
            return
        key = widget_id[2:]
        if self.values.get(key) != value:
            self.values[key] = value
            self._refresh_title()
            self._refresh_code()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._changed(event.input.id, event.value)

    def on_select_changed(self, event: Select.Changed) -> None:
        self._changed(event.select.id, event.value)

    def on_switch_changed(self, event: Switch.Changed) -> None:
        self._changed(event.switch.id, event.value)

    def on_descendant_focus(self, event) -> None:
        node, pane = event.widget, None
        while node is not None and pane is None:
            if getattr(node, "id", None) in PANES:
                pane = node.id
            node = node.parent
        if pane and pane != self.pane:
            self.pane = pane
            self._layout()
        wid = getattr(event.widget, "id", None) or ""
        info = self.query_one("#info", Static)
        if wid.startswith("f-") and wid[2:] in FIELDS:
            self.current_key = wid[2:]
            self._refresh_code()
            info.update("ⓘ " + FIELDS[wid[2:]][4] + "   · Enter: weiter · Esc: fertig")
        elif wid == "chapters":
            info.update("ⓘ ↑/↓ wählen · Enter/Leertaste aufklappen · Enter auf "
                        "Unterpunkt: bearbeiten · F3: Dateien")
        elif wid == "file-tree":
            info.update("ⓘ Enter zeigt den Nix-Code der Datei · Esc: zurück zu den Kapiteln")

    # ── Top bar buttons = the same actions as the F keys
    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id and event.button.id.startswith("key-"):
            self.run_action(event.button.id[4:])

    # ── Actions
    def action_help(self) -> None:
        rows = "\n".join(f"{k.upper():>4}  {l}" for k, l, _a, _s in KEYS)
        self.push_screen(Dialog("Tasten", rows +
                                "\n\n Enter      aufklappen / bearbeiten / nächstes Feld"
                                "\n Esc        Felder schließen, zurück zu den Kapiteln"
                                "\n Tab        nächstes Element"
                                "\n Strg+←/→   Spalte wechseln (nicht im Textfeld)",
                                ok="OK", cancel=None))

    def action_toggle_view(self) -> None:
        self._go("right")

    def _changes(self) -> str:
        return "\n".join(f"  {FIELDS[k][1]}: {self.saved[k]} → {v}"
                         for k, v in self.values.items() if v != self.saved[k])

    def action_save(self) -> None:
        changes = self._changes()
        if not changes:
            self.notify("Nichts zu speichern.")
            return

        def done(ok: bool) -> None:
            if ok:
                self.saved = dict(self.values)
                self._refresh_title()
                self.notify("Gespeichert (Entwurf: nichts geschrieben).")
        self.push_screen(Dialog("Speichern?", "Diese Änderungen werden geschrieben:\n"
                                + changes, ok="Speichern"), done)

    def action_discard(self) -> None:
        changes = self._changes()
        if not changes:
            self.notify("Keine ungespeicherten Änderungen.")
            return

        def done(ok: bool) -> None:
            if ok:
                self.values = dict(self.saved)
                self.query_one("#fields", FieldBox).remove_children()
                self._close_fields()
                self._refresh_title()
                self.notify("Verworfen – gespeicherter Stand geladen.")
        self.push_screen(Dialog("Änderungen verwerfen?", changes, ok="Verwerfen"), done)

    def action_validate(self) -> None:
        msg = "✓ 14 Regeln geprüft, keine Fehler.\n\n" \
              "Hinweis: generations älter als 90 Tage, aber kein automatisches Aufräumen."
        if not self.values["gc"]:
            msg += "\n⚠ Aufräumen ist aus."
        self.push_screen(Dialog("Prüfen (Validator)", msg, ok="OK", cancel=None))

    def action_rebuild(self) -> None:
        if self.values != self.saved:
            self.push_screen(Dialog("Rebuild", "Erst speichern – der Rebuild baut, "
                                    "was auf der Platte steht.", ok="OK", cancel=None))
            return
        self.push_screen(RebuildDialog())

    def action_timemachine(self) -> None:
        self.push_screen(TimeMachine())

    def action_quit_app(self) -> None:
        if self.values == self.saved:
            self.exit()
            return
        self.push_screen(Dialog("Beenden?", "Es gibt ungespeicherte Änderungen:\n"
                                + self._changes(), ok="Ohne Speichern beenden"),
                         lambda ok: self.exit() if ok else None)


if __name__ == "__main__":
    NicoTerminal().run()
