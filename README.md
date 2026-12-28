# NiCo – NixOS Configurator

NiCo (NixOS Configurator) is a local GUI and editor for your NixOS configuration – `configuration.nix`, flakes and Home Manager – in your browser, or right in a terminal when there is no browser at hand. It works directly on your real `.nix` files — no database, no intermediate format, nothing hidden. Whatever NiCo writes stays plain Nix that works without it.

You can edit your configuration in two ways, and switch between them per file — before the panel would rewrite a file, NiCo shows what would change and asks:

- **Text mode** — your file as text in the middle, the file tree on the right, edited the way you know from any editor: syntax colours, search, matching brackets, the faulty spot marked when Nix cannot read a line, and the options of your own config at hand: rest the mouse on an option (or press F1) for its type, default and description, and get suggestions while you type. NiCo changes nothing you did not type. Around the text you get everything a NixOS config needs: the Validator before every build, rebuild and dry run with a live monitor and errors explained in plain words, the time machine for config checkpoints and earlier system states, updating single flake inputs, a safe rebuild for machines with little memory, and a summary of what changed after each rebuild. If you never want the panel, choose *Text mode / no panel*: the form column and the switch disappear and the editor gets the full width.

- **Panel mode** — forms for the options NiCo knows on the left, the resulting file live in the middle. A good way in if you are new to NixOS, but not limited to simple setups: multi-host flakes, Home Manager per user, users and groups, services, boot, file systems and snapshots all have their forms. Whatever the forms do not cover stays in the file as a *Nix-Brick* — hand-written Nix that NiCo never touches. On top of the text-mode features, the panel adds the Validator's suggestions for settings it can take over.

And there is more around both: importing an existing config from `/etc/nixos`, a directory, a ZIP or a repository, with a hardware check against this machine; export and ZIP backups; Git with remote upload and a guard against files that do not belong to the config; several configs side by side – your own and the ones you look after for others; a one-click detach that leaves plain Nix; built-in help and an interface in seven languages.

- **NiCo Terminal** — the same NiCo without a browser: chapters, forms, Nix-Brix, Validator, rebuild, time machine and Git in a terminal window, over SSH or on the bare Linux console. Started where no browser can open, `nico` switches to it by itself, so a machine whose desktop does not come up any more can still be put right with NiCo. See [NiCo Terminal](#nico-terminal) below.

Built by a non-developer with Claude Code and OpenAI Codex. Several of its features — updating single flake inputs, limiting the resources a build may use, the summary after a rebuild — came out of that collaboration.

Feedback and discussion: https://discourse.nixos.org/t/nico-nixos-configurator/77117

![The NiCo editor in text mode: configuration.nix as text in the middle, with two Nix-Brix and NiCo's section headers, the file tree on the right](docs/images/textmode.png)

*Text mode: your file in the middle, the file tree on the right. The marker comments are two Nix-Brix; the lines with `BOOT` and `SYST` are the section headers NiCo writes.*

![The NiCo editor in panel mode: form fields for the recognised options on the left, the resulting configuration.nix in the middle, the file tree on the right](docs/images/panelmode.png)

*Panel mode: form fields on the left, the file they produce in the middle, the file tree on the right.*

<details>
<summary>Three more screenshots: the Validator, a rebuild and its summary</summary>

![The Validator result dialog with two notes: host nix-vm cannot be checked on this machine, and allowUnfree missing in the Home Manager configuration](docs/images/validator.png)

*The Validator runs before every build. Here: the host `nix-vm` cannot be checked on this machine — checks that read the running system only run on the machine itself — and Home Manager lacks `allowUnfree`.*

![The rebuild monitor after a successful rebuild, with its phases, the live output and a button to create a checkpoint](docs/images/rebuild.png)

*`nixos-rebuild` from inside NiCo, with its phases and its live output — and the offer to create a checkpoint afterwards.*

![The summary window after a rebuild: duration, download size, what was built, then kernel and NixOS and the user's own programs with their versions before and after](docs/images/summary.png)

*After every rebuild: how long it took, what was downloaded and built, which versions changed — kernel and NixOS first, then your own programs.*

</details>

![NiCo Terminal: the chapters on the left, the boot loader fields in the middle, the Nix code on the right, and the F4 menu with checkpoint, Validator, dry run, rebuild and rebuild logs](docs/images/terminal.png)

*NiCo Terminal: the same chapters, fields and Nix code, operated by keyboard (F keys) or mouse.*

<details>
<summary>Two more screenshots of NiCo Terminal: a form with a choice open, and the built-in help</summary>

![NiCo Terminal with the desktop choice open: GNOME, KDE Plasma 6, XFCE and the other desktops, the generated configuration.nix beside it](docs/images/terminal-panel.png)

*Choosing the desktop; the file beside it follows at once.*

![The help inside NiCo Terminal: the table of contents on the left, the chapter on save, dry run and rebuild on the right](docs/images/terminal-help.png)

*The full help, in the terminal itself — the same text as in the browser.*

</details>

---

## The core idea: Nix-Brix (panel mode only)

Most GUI config tools only allow what their forms cover. NiCo takes a different approach: anything it doesn't have a form field for, you write as a **Nix-Brick** — a free Nix section wrapped in marker comments that NiCo **never touches**. Form fields and hand-written Nix coexist in the same file. When importing an existing config, unrecognized sections are preserved as Nix-Brix automatically — nothing is ever discarded.

This has one important consequence: every time you save, NiCo regenerates the form-managed file completely from its current state instead of patching the existing text. Nix-Brix are copied over unchanged. Your own comments **outside** of Nix-Brix are collected into one Nix-Brick per file, `imported-notes`, each with a note on where it stood (`before networking.hostName`, `inside services.pipewire`, …); a comment directly above a statement that becomes a Nix-Brick anyway moves into that Nix-Brick with it. Blank lines and manual formatting outside of Nix-Brix are not preserved. Only content inside a Nix-Brick stays exactly as written, so put anything you want to keep verbatim into a Nix-Brick.

## Safety nets

NiCo edits real files. These are the layers that keep them intact – and the way back when a change was not what you wanted.

**For your NixOS configuration**

- **Before every build** – the Validator and the hardware check run on what is on disk; a critical finding stops the build before Nix starts
- **Check before saving** – the new file must say the same as the old one and still be valid Nix; otherwise NiCo does not write it
- **Time machine – back to any earlier state** – the *Config* side restores any checkpoint (made before every import and restructure, when saving in text mode, and whenever you set one; this needs Git – without it there are no checkpoints, and NiCo makes a ZIP backup before an import or a restructure instead); the *System* side switches back to an earlier generation, now or from the next start
- **Before the panel rewrites a file** – when you switch from text mode, or when the file was changed outside NiCo (an editor, Syncthing, `git pull`), NiCo shows what would change and asks: **restructure** (a checkpoint comes first), **show differences**, or **stay in text mode**
- **After a failed flake update** – NiCo offers to put the previous `flake.lock` back, so the next checkpoint does not take the broken one along

**For your files**

- **All or nothing** – every file is written to a temporary file and renamed into place, so a power cut leaves the complete old or new file; when one of several files fails, the others are put back
- **Nothing deleted unasked** – discarding local changes keeps files Git does not know; uploading forcibly stops if another machine uploaded meanwhile
- **Reads only your config directory** – anything else on this machine (users, disks, generations, free memory, the nixpkgs in the Nix store for option info) only after you allow it, under *Settings → NiCo → Read this machine* or with *Allow once* / *Always allow* where it is needed; all off by default
- **Passwords as a hash** – an initial password typed into the panel is written as a yescrypt hash (`initialHashedPassword`), never as plain text; a plain-text password already in a file stays as it is until you change it, and the Validator points it out
- **Links out of the config stay untouched** – a file linked into the config directory from somewhere else (secrets, shared modules, a hardware file kept apart) is never read or written; every action names it instead, and the ZIP export leaves it out

**What no tool can roll back – true for NixOS itself.** A NixOS generation contains the system, not everything around it. Three things stay as they are when you go back to an older generation:

- **User accounts and passwords** live in `/etc/passwd` and `/etc/shadow`; a deleted user or a changed password is not brought back. The Validator warns before the build about the usual causes – a user without a password or SSH key, a user missing from the config, uid collisions.
- **Service data after a migration** – when a build brings a newer PostgreSQL or Paperless, their database migrates with it.
- **The EFI partition**, if you change `boot.loader.*` itself (systemd-boot for GRUB, another `efiSysMountPoint`). Otherwise systemd-boot keeps your older generations as boot entries.

For a change you are unsure about, the rebuild mode `test` activates the new system without touching the boot menu: a restart brings the previous one back.

---

## Features

**NixOS**

- **Validator** – 52 configurable rules, run by itself before every build on the state written to disk. Hints and warnings never interrupt; a critical error brings its findings up instead of starting the build. It catches what Nix only reports halfway through a rebuild, and some things Nix never reports at all: a `system.stateVersion` newer than the installed release, a user the rebuild would create without a password or an SSH key, a user of this machine the rebuild would remove, a password in plain text in the config, uid and gid collisions with accounts that already exist, a host without a boot loader, missing imports, duplicate attributes, btrfs maintenance on a machine without btrfs, a swapfile inside a snapshotted subvolume, Flatpak without XDG portals, old generations piling up without automatic cleanup, GNOME and KDE side by side without a choice of SSH password prompt, GNOME and Cinnamon together
- **Dry run & rebuild** – run `nixos-rebuild dry-build` / `switch` directly from NiCo with live streaming output, and a report of the services that failed afterwards, each with the last lines of its journal. Only services that were healthy before that build are listed, so what a desktop carries around anyway stays out of it
  - **Modes** `switch`, `boot` and `test` – `test` activates the new system without touching the boot menu, so a restart brings the old one back
  - **Update single flake inputs** – under *More options*, pick which inputs `nix flake update` touches, each shown with how old its locked state is: update one tool while nixpkgs stays where it is
  - **Safe rebuild** limits parallel builds (`--max-jobs`, `--cores`) to save memory. Off by default; switched on, NiCo suggests values from this machine's free memory. With *analysis before the rebuild* switched on, NiCo shows the download size from the start and asks before a package is compiled from source, offering the safe rebuild
  - **Plain-language errors** – a failed build or dry run explains what happened (syntax error, unknown option, unfree or broken package, failed package build with its last lines) and links to the file and line; after a failed update NiCo offers to put the previous `flake.lock` back
  - **Summary** – after a successful rebuild a window shows how long it took, what was downloaded and built, and kernel, NixOS and your programs with their version before and after
  - **Rebuild logs** – every rebuild keeps its log, a successful one too; the last ten are listed under *NixOS actions → Rebuild logs* with date, mode, host and result
  - **Shut down after the rebuild** – switch it on in the running rebuild or in the NiCo Tray menu: the machine shuts down only when the build succeeded, through the desktop, so programs with unsaved work ask first.
  - **Show all Nix messages** – off by default: the monitor shows phases, progress, warnings and errors instead of every file and store path Nix reports. The switch sits in the rebuild options and in the monitor itself, where it takes effect on the running build
- **Time machine** – two sides. *Config*: restore any checkpoint – set whenever you like, before every import and restructure, when saving in text mode, and after a successful rebuild with one click (needs Git). *System*: this machine's generations – green runs, yellow comes at the next start; *Use this generation* switches to any of them, now or only from the next start, while your config files stay as they are (needs the permission to read generations)
- **Kernel** – LTS (the NixOS default), the latest series, or one you pin by hand, in the Boot section; the Validator warns when the latest kernel meets NVIDIA, VirtualBox or ZFS
- **Desktops** – GNOME, KDE, XFCE, Cinnamon, COSMIC, i3, Sway or Hyprland, alone or several side by side with one login screen for all of them – GDM, SDDM, LightDM, COSMIC Greeter, or none for a console login
- **Flakes & Home Manager** – multi-host flakes with channel and architecture selection; per-user Home Manager files. A foreign `flake.nix` in a shape NiCo does not write (`let … in`, `@inputs`, flake-parts) stays in text mode; NiCo says which part does not fit, and the help shows the target shape with a ready-made text for an AI
- **Hardware check** – a config that comes from somewhere else describes somebody else's disks, and a build from it looks for devices that do not exist. NiCo compares the `hardware-configuration.nix` against the devices actually present on this machine and asks before anything is built — after an import, after a restore, and at start, because a config brought in with `git clone` passes no dialog at all. On a multi-host config only the file of the host that *is* this machine is ever touched
- **Maintenance & snapshots** – systemd timers for disk health (`smartd`) and `/tmp` cleanup on any machine, plus btrfs auto-scrub and auto-balance where btrfs is actually mounted

**Editing**

- **Text mode** – edit any file as plain Nix with syntax colours, search, matching brackets and unmatched ones marked; after saving, a line Nix cannot read is marked at the exact character. Option info and suggestions come from the options your config really has – NixOS, Home Manager and your own modules – evaluated offline: mouse or F1 for the info window (over a group: its options), typing or Ctrl+Space for the list, Tab to take an entry. Ctrl+S saves in panel and text mode; *Keyboard shortcuts* in the help menu lists every key
- **Panel** – edit the options NiCo knows on the left, see the resulting `.nix` file live in the middle; the ⓘ beside a field shows the NixOS option behind it
- **Save or discard** – one disk button (or Ctrl+S) for panel and text, with a red dot while something is unsaved; the button beside it throws the unsaved changes away after asking and loads the saved state
- **Nix-Brix** – free Nix sections NiCo never modifies: create, rename, move, split them across hosts and modules
- **Import existing configs** – from `/etc/nixos`, a directory, a ZIP or a repository (GitHub, GitLab, Codeberg or your own server: the connection is checked, the repository is fetched and checked in a directory of its own, and only then swapped in, with checkpoints and remote); you choose first: *Text mode / panel optional* (NiCo works like an editor and rewrites nothing, any file can go to the panel later), *Text mode / no panel*, or *Panel mode*, where recognized options become form fields and everything else is preserved as Nix-Brix, with automatic backups
- **Detach anytime** – one click removes all NiCo markers and leaves a plain Nix config (with a ZIP backup)

**Program**

- **Version control** – remote upload and download, a checkpoint and its upload in one step, a size guard that keeps an oversized file out of the history instead of blocking every future upload, and a guard for files that do not belong to the config: decide per file whether Git tracks, ignores or deletes them. Setting up a remote checks the connection first and points to the SSH help; a local branch named differently from the remote one (master/main) can be renamed in one step
- **Config management** – under *Tools*: the own config of this machine on top, the configs you look after for other machines below. Switching runs every start check again; *Set up a new config* starts the assistant once more, for another machine or as the new own config of this one – made the own one only after the hardware check. With another config open, Rebuild and `/etc/nixos` are locked, the Validator leaves out the checks that read this machine, and NiCo Tray stays with the own config. A new start always opens the own config again
- **NiCo Tray** – a small icon in the panel: grey when NiCo is not running, green when it is, yellow blinking while a rebuild or update runs, red when one failed. It opens and quits NiCo and starts with your login if you like (a setting per machine). On GNOME it needs the AppIndicator extension, which NiCo offers to add; the help says what XFCE and COSMIC need
- **Updates from the remote repository** – a machine builds what another one uploaded: NiCo Tray fetches the new state, lets the Validator check it and starts the update service – on click, at login with a question, or automatically. *Switch now* activates a version waiting for the next start; an update cut off by switching off is noticed and offered again
- **Update NiCo** – installed with `nix profile`, *Update NiCo* in the help menu upgrades it, shows the old and the new version and offers a restart right away; the NiCo Tray menu has it too – with NiCo running it hands the update over, with NiCo closed it updates by itself and reports the result; with `nix run` you get the current version anyway, and as an input of your own flake it updates with the flake – on its own if you like, as a single flake input
- **Help** – built-in help in all seven languages, ⓘ tips (some with a link into the help), and wiki links
- **NiCo Terminal** – the console interface, see below
- **Multi-language** – interface in EN, DE, ES, FR, JA, RU, ZH
- **Local only** – binds to `127.0.0.1`, no telemetry. On its own NiCo contacts only your own Git remote (if you set one up, to compare at start – can be switched off) and, once you allow it, the public nixpkgs channel list. Everything else – flake update, rebuild, upload, updating NiCo – happens only when you click

---

## NiCo Terminal

NiCo in a terminal, for when there is no browser – a text console, an SSH
session, a desktop that does not start – and for everyone who simply prefers
the keyboard.

- **Same NiCo, same files** – chapters and forms, text mode, Nix-Brix, the
  Validator, dry run and rebuild, the time machine, Git and the config
  management work on the same config and the same settings as in the browser.
  Settings and checkpoints made in one are there in the other.
- **Starts by itself without a browser** – run `nico` where no browser can open
  (no graphical session, or none found): it says so, waits for a key and
  starts NiCo Terminal in the same window. `nico-terminal` starts it directly,
  also on a desktop.
- **Keyboard first** – F keys for the menus, arrows and Enter everywhere; the
  mouse works too in a terminal window. On the bare Linux console NiCo uses
  plain colours and square frames that the console can draw.
- **Help inside** – the full help, the same text as in the browser, opens in
  the terminal; links in dialogs jump to the right chapter.
- **English unless you chose a language** – the language list sits in the F1
  menu, less visible than the flag in the browser, so NiCo Terminal starts in
  English until a language is chosen on purpose, in either interface.
- **One at a time** – NiCo runs either in the browser or in the terminal, never
  both: NiCo Terminal offers to quit a NiCo running in the browser (after its
  unsaved changes are dealt with), and `nico` asks you to quit NiCo Terminal
  first.

A rebuild in the terminal shows the last line of Nix's output while it runs
and locks the interface until it is done; then the same result window as in
the browser follows – errors in plain words, services that failed, the
`flake.lock` question, the rebuild log and the checkpoint offer. The links for
e-mail, bug reports and discussions are left out of the terminal's help menu.

---

## Requirements

- NixOS on `x86_64-linux` or `aarch64-linux` (in daily use on `x86_64-linux`)
- A browser – or just a terminal, for NiCo Terminal
- Git – recommended: without it there are no checkpoints and the time machine's *Config* side stays empty; before an import or a restructure NiCo makes a ZIP backup instead. A fresh NixOS install has none; add `programs.git.enable = true;` to your config by hand and rebuild

Nothing else — Nix fetches what NiCo needs. Only the from-source route uses
`shell.nix` directly.

---

## Getting Started

Just try it — this installs nothing and leaves nothing behind:

```bash
nix run github:DSpayreR6/nico
```

On a fresh NixOS installation flakes are still disabled. Then use:

```bash
nix --extra-experimental-features 'nix-command flakes' run github:DSpayreR6/nico
```

NiCo picks a free port (default `8421`) and opens your browser automatically.
Without a browser it starts NiCo Terminal instead; to get the terminal
interface on a desktop as well:

```bash
nix run github:DSpayreR6/nico#nico-terminal
```

### Not sure which command is yours?

There is a small menu that offers them all — try, install, update, and the same
two for the development branch, for testers (see *Testing version* below):

```bash
sh <(curl -sL https://raw.githubusercontent.com/DSpayreR6/nico/main/install.sh)
```

It adds the flake flags above by itself when your machine needs them, and it
prints every command in full before running it, so you can see what it does and
type it yourself next time. Read it first if you prefer — it is a single short
shell script:

```bash
curl -sL https://raw.githubusercontent.com/DSpayreR6/nico/main/install.sh | less
```

### Keep it installed

```bash
nix profile install github:DSpayreR6/nico
```

This gives you the commands `nico` and `nico-terminal` and an entry in your
application menu.
Update it later with `nix profile upgrade nico`, or with *Update NiCo* in the
help menu or the NiCo Tray menu.

Nix 2.34 renamed `nix profile install` to `nix profile add`. Both still work —
the old name only prints a deprecation warning — but older Nix versions do not
know `add` yet, which is why the command above uses `install`. The install
menu picks whichever name your Nix has.

Or declare it in your own flake, so it travels with your config to your other
machines:

```nix
{
  inputs.nico.url = "github:DSpayreR6/nico";

  outputs = { self, nixpkgs, nico, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        ./configuration.nix
        { environment.systemPackages = [ nico.packages.x86_64-linux.default ]; }
      ];
    };
  };
}
```

Update it with `nix flake update nico` and a rebuild — NiCo can do that rebuild
for you.

### First steps

On first start NiCo walks you through the setup: choose the directory for your
configuration – an existing one, or a new path NiCo creates –, import an
existing config from `/etc/nixos`, another directory, a ZIP or a repository, or
skip and start fresh; choose text mode or the panel; and let NiCo check the hardware
configuration against this machine. If you like, it also points `/etc/nixos` at
the new directory, so `nixos-rebuild` uses it.

NiCo writes only inside the config directory you point it at. (One exception:
before an import NiCo copies the `hardware-configuration.nix` files of the
config directory to `~/.config/nico/hw-stash/`, so it can offer them back if
the imported config brings a foreign one.) That makes it easy to look around
first, if you like:

- **Import into a new directory** – `~/nico-test`, say; the original in
  `/etc/nixos` or elsewhere is only read.
- **Text mode or panel** – in text mode the imported files stay byte for byte
  as they were and NiCo works like an editor. With the panel NiCo rewrites them
  for the forms: your settings are kept, anything it does not recognise becomes
  a Nix-Brick, comments go to the Nix-Brick `imported-notes`, formatting outside
  Nix-Brix is not kept. A file can go from text mode to the panel later; NiCo
  shows what would change first.
- **Rebuild mode `test`** under *More options* activates the new system without
  touching the boot menu – handy for a first build from NiCo.

### From source

For development, or to read the code before running it:

```bash
git clone https://github.com/DSpayreR6/nico.git
cd nico
./start.sh
```

### Testing version

Every command above gives you the released version from the `main` branch.
Work in progress lives on `dev` and carries a `-dev` version number:

```bash
nix run github:DSpayreR6/nico/dev --refresh
```

Use it to try a fix before it is released, or when a bug report asks you to.
It changes often and has not been through the release checks yet; the
`--refresh` is needed because Nix otherwise serves a cached copy of the branch.

---

## Status

Built for maintaining NixOS configurations in daily use: editing them,
building them, and bringing them back to an earlier, checked state. Every step
that changes files has a way back – a Git checkpoint, a ZIP backup or the
previous file – and every build an earlier generation to return to.

**In practice.** My own multi-host configuration – desktop, laptop and a VM –
has been maintained with nothing but NiCo since spring 2026, including moves
from the unstable to the stable channel and back.

**How it is tested:**

- **Every change** runs through 174 headless test groups (Validator, Git
  layer, import paths, write guards, the rebuild routes, NiCo Terminal) and a
  roundtrip over 18 real-world configurations from public repositories —
  imported through the same paths the app uses, saved back, and checked by an
  independent Nix parser that the files still parse, no setting was lost or
  duplicated and every comment is kept.
- **Every release** additionally runs more than 70 browser tests and is used
  on a second machine: update NiCo, change the config, build, restore an
  earlier checkpoint, build again.
- **Code reviews** by five different AI models, each finding recorded and
  worked through.

**Limits by design:**

- The panel covers the options NiCo knows; everything else lives in Nix-Brix
  or in text mode.
- Formatting and blank lines outside Nix-Brix are not kept in panel mode;
  comments are collected in `imported-notes`.
- A foreign `flake.nix` in a shape NiCo does not write stays in text mode
  (see the help on making it panel-ready).
- NiCo runs on NixOS and edits the config of the machine it runs on and its
  sibling hosts; it does not deploy to remote machines.

Contributions, bug reports, and feedback are welcome.

---

## License

MIT
