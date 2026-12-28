"""Config, settings, validation, preview and write routes.

Split from server.py. Route bodies are unchanged; shared request helpers
from create_app() are passed in via the ctx dict.
"""

import re
from pathlib import Path

from flask import jsonify, request

from .. import configfiles
from .. import atomic, buildlimits, config_manager, generator, git_manager, importer, outside, validator
from ..brix import extract_brick_blocks, brix_content_to_bricks
from ..core import (
    file_in_raw_mode as _file_in_raw_mode,
    flake_is_managed as _flake_is_managed,
    keep_unmodelled as _keep_unmodelled,
    read_config_file as _read_config_file,
    load_and_normalize_config as _load_and_normalize_config,
    checkpoint_after_write as _checkpoint_after_write,
    run_enabled_validation as _run_enabled_validation,
    write_config_files as _write_config_files,
)


# A host name becomes a directory below hosts_dir. `..` is a valid URL
# segment and led the write one level up (revision 2026-11-10, S12).
_HOST_NAME_RE = re.compile(r'[A-Za-z0-9_][\w.-]*')


def _outside_conflict(nixos_dir: str, rel: str, body: dict):
    """409 if the file changed outside NiCo since the form was loaded.

    `_overwrite: true` in the body is the user's answer "overwrite": the
    state from outside goes into a checkpoint first, then the form is
    written. A file in raw mode is never written from the form
    (core.file_in_raw_mode), so there is nothing to ask.
    """
    overwrite = bool(body.pop("_overwrite", False))
    # The base of this form (outside.loaded), not of the whole process:
    # a second tab must not hide the change from the first one (revision
    # 2026-11-18, finding 4).
    base = body.pop("_base", None)
    base = base if isinstance(base, str) and base else None
    target = Path(nixos_dir) / rel
    if _file_in_raw_mode(target) or not outside.changed_outside(target, base):
        return None
    if not overwrite:
        return jsonify({"error": "ERR_CHANGED_OUTSIDE", "file": rel}), 409
    # The state from outside must be in a checkpoint or a ZIP before the
    # form replaces it. The result was ignored before, and without git there
    # was no backup at all (revision 2026-11-18, finding 2).
    try:
        git_manager.backup_before_write(
            nixos_dir, [rel], label=f"NiCo: backup before overwriting {rel}")
    except git_manager.BackupError as exc:
        return jsonify({"error": "ERR_RESTRUCTURE_BACKUP", "detail": str(exc)}), 500
    return None


def _saved(nixos_dir: str, rel: str):
    """Success response carrying the form's new base: the file as the save
    left it. Without it the next diff for this form would also show the
    user's own saved changes as coming from outside."""
    try:
        content = configfiles.read_text(Path(nixos_dir) / rel)
    except OSError:
        return jsonify({"success": True})
    return jsonify({"success": True, "_base": outside.loaded(Path(nixos_dir) / rel, content)})


def register(app, ctx):
    _check_csrf     = ctx["check_csrf"]
    _require_setup  = ctx["require_setup"]
    _nixos_dir      = ctx["nixos_dir"]
    _hosts_dir_name = ctx["hosts_dir_name"]

    @app.route("/api/config", methods=["GET"])
    def get_config():
        # A GET, but it rewrites externally changed .nix files. Any web page can
        # trigger a GET against 127.0.0.1, so this one needs the token.
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        return jsonify(_load_and_normalize_config(nixos_dir))

    @app.route("/api/config", methods=["POST"])
    def save_config():
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        incoming = request.get_json(silent=True) or {}
        if not incoming.get("_co_ready") or incoming.get("_co_path") != "configuration.nix":
            return jsonify({"error": "ERR_STALE_FORM"}), 409
        # Held from the comparison to the new base (revision 2026-12-19,
        # finding 04): two saves with the same base both passed the
        # comparison and both wrote; the text mode did this since 2026-11-26.
        with outside.path_lock(Path(nixos_dir) / "configuration.nix"):
            if conflict := _outside_conflict(nixos_dir, "configuration.nix", incoming):
                return conflict
            existing = config_manager.load_config(nixos_dir) or {}

            # These fields are managed by dedicated endpoints – never overwrite from the form
            # hardware_config is set by the setup/import endpoints, not the form
            incoming["hardware_config"] = existing.get("hardware_config", False)
            # flake_* fields are managed by /api/config/flake
            for key in existing:
                if key.startswith("flake_"):
                    incoming[key] = existing[key]

            incoming.pop("_co_path", None)
            incoming.pop("_co_ready", None)
            try:
                config_manager.save_config(nixos_dir, incoming)
            except config_manager.DuplicateAttrError as exc:
                return jsonify({"error": "ERR_DUPLICATE_ATTR", "duplicates": exc.names}), 409
            return _saved(nixos_dir, "configuration.nix")

    @app.route("/api/state-version/hosts", methods=["GET"])
    def get_state_version_hosts():
        """Where system.stateVersion stands, per host – for the form hint.

        Read-only on purpose, unlike GET /api/config, which regenerates files
        on a hash mismatch (S9). Nothing here writes.
        """
        nixos_dir, err = _require_setup()
        if err:
            return err
        from .. import validator as _validator
        return jsonify(_validator.state_version_overview(nixos_dir))

    @app.route("/api/config/settings", methods=["GET"])
    def get_config_settings():
        """Return current config.json settings."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        return jsonify(config_manager.load_config_settings(nixos_dir))

    @app.route("/api/config/settings", methods=["PATCH"])
    def patch_config_settings():
        """Merge settings into config.json (config-level settings that travel with the config)."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        _CONFIG_KEYS = frozenset({
            "hosts_dir", "modules_dir", "hm_dir",
            "flake_update_on_rebuild", "validation_rules",
            "push_after_save", "push_after_rebuild",
            "panel_default",
            "git_foreign_guard", "git_keep_files",
        })
        incoming = request.get_json(silent=True) or {}
        patch    = {k: v for k, v in incoming.items() if k in _CONFIG_KEYS}
        if not patch:
            return jsonify({"success": True})
        for key in config_manager.DIR_SETTING_KEYS:
            if key in patch and not config_manager.valid_dir_name(patch[key]):
                return jsonify({"error": "ERR_INVALID_NAME"}), 400
        from ..core import PANEL_DEFAULTS
        if "panel_default" in patch and patch["panel_default"] not in PANEL_DEFAULTS:
            return jsonify({"error": "ERR_INVALID_MODE"}), 400

        config_manager.save_config_settings(nixos_dir, patch)
        # A config.json created just now goes into git at once (start guard
        # loop, 2026-12-24); best effort, the next checkpoint takes it anyway.
        from .. import git_manager
        git_manager.commit_nico_files(nixos_dir)
        return jsonify({"success": True})

    @app.route("/api/validate/rules", methods=["GET"])
    def get_validate_rules():
        """Return metadata for all validation rules (label, description, severity, flake_only)."""
        from .. import validator as _val
        return jsonify(_val.rules_as_dicts())

    @app.route("/api/validate", methods=["POST"])
    def run_validate():
        """Run enabled validation rules and return a list of findings."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        config        = config_manager.load_config(nixos_dir)
        body          = request.get_json(silent=True) or {}
        host          = body.get("host") or None
        # Sent by the rebuild gate only: the host is built on this machine.
        build_here    = bool(body.get("build_here", False))
        findings      = _run_enabled_validation(nixos_dir, config, host=host,
                                                build_here=build_here)
        return jsonify({"findings": findings})

    @app.route("/api/gnome-indicator-context", methods=["GET"])
    def gnome_indicator_context():
        """For the GNOME/AppIndicator hint in the panel: what the files of
        this host other than the open one say (validator.gnome_indicator_flags).
        Read only, inside the config."""
        from .. import validator as _val
        nixos_dir, err = _require_setup()
        if err:
            return err
        host = request.args.get("host") or None
        skip = request.args.get("file") or None
        return jsonify(_val.gnome_indicator_flags(nixos_dir, host, skip))

    @app.route("/api/users/hash", methods=["POST"])
    def hash_user_password():
        """The yescrypt hash of a typed initial password (userpass.py). Made
        once when the password is entered; the form keeps only the hash.
        Nothing is stored or logged here."""
        if err := _check_csrf(): return err
        from .. import userpass
        body = request.get_json(silent=True) or {}
        password = body.get("password")
        if not isinstance(password, str) or not password:
            return jsonify({"error": userpass.ERR_HASH}), 400
        try:
            return jsonify({"hash": userpass.hash_password(password)})
        except userpass.PasswordHashError as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/app/settings", methods=["GET"])
    def get_app_settings():
        """Return current app settings (language, theme, config path)."""
        return jsonify(config_manager.get_app_settings())

    @app.route("/api/app/settings", methods=["PATCH"])
    def patch_app_settings():
        """Merge settings into app settings (~/.config/nico/settings.json)."""
        if err := _check_csrf(): return err

        _APP_KEYS = frozenset({"language", "theme", "code_view_plain", "hidden_sections", "section_filter", "show_flake_lock", "default_host", "rebuild_terminal", "rebuild_safe", "rebuild_safe_jobs", "rebuild_safe_cores", "rebuild_verbose", "rebuild_more_open", "rebuild_summary", "prefetch_dry_run", "git_sync", "git_status_only",
                               "read_host_validator", "read_host_hardware", "read_host_generations",
                               "read_host_profile", "read_net_channels",
                               "read_host_options", "options_asked"})
        incoming = request.get_json(silent=True) or {}
        patch    = {k: v for k, v in incoming.items() if k in _APP_KEYS}
        # Limits of the safe rebuild: a whole number within 1..cpus, anything
        # else is stored as null, which means "automatic".
        for key in ("rebuild_safe_jobs", "rebuild_safe_cores"):
            if key in patch:
                patch[key] = buildlimits.clean(patch[key])
        for key in ("rebuild_verbose", "rebuild_more_open", "rebuild_summary", "read_host_validator", "read_host_hardware",
                    "read_host_generations", "read_host_profile", "read_net_channels",
                    "read_host_options", "options_asked"):
            if key in patch and not isinstance(patch[key], bool):
                del patch[key]
        for key in ("theme", "language"):
            if key in patch and not isinstance(patch[key], str):
                del patch[key]
        if not patch:
            return jsonify({"success": True})

        config_manager.save_app_settings(patch)
        return jsonify({"success": True})

    @app.route("/api/config/detach", methods=["POST"])
    def detach_config():
        """Back up the current config and detach it from NiCo management."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        root = Path(nixos_dir)
        try:
            backup_name = importer.backup_to_zip(root)
            # Before the comments: the block is matched as NiCo wrote it.
            upgrade_files = importer.strip_auto_upgrade_in_tree(root)
            cleaned_files = importer.scrub_nico_comments_in_tree(root)
            cleaned_files += [f for f in upgrade_files if f not in cleaned_files]

            removed_json: list[str] = []
            for rel_name in ("config.json", "nico.json"):
                target = root / rel_name
                if target.exists():
                    target.unlink()
                    removed_json.append(rel_name)

            # Off the list too (Config-Verwaltung, 2026-12-23). Another
            # config hands over to the own one; the own one leaves setup.
            was_own = config_manager.active_is_own()
            config_manager.forget_config(nixos_dir)
            own = config_manager.own_config_dir()
            next_dir = own if (not was_own and own and Path(own).is_dir()) else ""
            config_manager.save_app_settings({"nixos_config_dir": next_dir})
        except OSError:
            return jsonify({"error": "ERR_DETACH_FAILED"}), 500

        return jsonify({
            "ok": True,
            "backup": backup_name,
            "cleaned_files": cleaned_files,
            "removed_json": removed_json,
            "restart_setup": not next_dir,
        })

    @app.route("/api/config/flake", methods=["POST"])
    def save_flake_config():
        """Apply incoming flake_* fields and write flake.nix to disk immediately.
        flake.nix is the source of truth for flake_* – never written via /api/write alone."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        incoming    = request.get_json(silent=True) or {}
        nixos_path  = Path(nixos_dir)
        flake_file  = nixos_path / "flake.nix"
        # Compared and written under the file's lock, with the form's base
        # like the other forms (revision 2026-12-19, finding 04): this form
        # had no base at all and overwrote a newer flake.nix in silence.
        with outside.path_lock(flake_file):
            return _save_flake_locked(nixos_dir, nixos_path, flake_file, incoming)

    def _save_flake_locked(nixos_dir, nixos_path, flake_file, incoming):

        # Only touch nico-managed flake.nix files
        _flake_content = config_manager._read_own(flake_file) if flake_file.exists() else None
        if _flake_content is not None and not _flake_is_managed(_flake_content):
            # external flake.nix, or one NiCo cannot represent – never overwrite
            return jsonify({"success": True})
        if _file_in_raw_mode(flake_file):
            return jsonify({"success": True})
        if _flake_content is not None and \
                (conflict := _outside_conflict(nixos_dir, "flake.nix", incoming)):
            return conflict

        # Build data: base from configuration.nix, then overlay flake.nix, then incoming
        data = config_manager.load_config(nixos_dir) or {}
        if _flake_content:
            data.update(importer.parse_flake_nix(_flake_content))
            flake_brix = extract_brick_blocks(_flake_content)
            flake_brix = importer.ensure_flake_host_bricks(_flake_content, flake_brix)
            if flake_brix:
                data["flake_brick_blocks"] = flake_brix
        for key, val in incoming.items():
            if key.startswith("flake_"):
                data[key] = val

        flake_text = generator.generate_flake_nix(data, nixos_dir=str(nixos_path))
        duplicates = validator.duplicate_attrs_in(flake_text)
        if duplicates:
            return jsonify({"error": "ERR_DUPLICATE_ATTR", "duplicates": duplicates}), 409
        try:
            atomic.write_text(flake_file, flake_text)
        except OSError as exc:
            return jsonify({"error": str(exc)}), 500

        return _saved(nixos_dir, "flake.nix")

    @app.route("/api/preview/flake", methods=["POST"])
    def preview_flake():
        """Return generated flake.nix for the posted flake_* fields (nothing written to disk)."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        incoming = request.get_json(silent=True) or {}
        data = config_manager.load_config(nixos_dir) or {}
        # Same data basis as save_flake_config: overlay the existing flake.nix
        # (preserves fields without panel UI, e.g. flake_arch), then incoming.
        flake_nix_path = Path(nixos_dir) / "flake.nix"
        if flake_nix_path.exists():
            try:
                flake_content = configfiles.read_text(flake_nix_path)
                data.update(importer.parse_flake_nix(flake_content))
                flake_brix = extract_brick_blocks(flake_content)
                flake_brix = importer.ensure_flake_host_bricks(flake_content, flake_brix)
                if flake_brix:
                    data["flake_brick_blocks"] = flake_brix
            except OSError:
                pass
        data.update(incoming)
        return jsonify({"flake_nix": generator.generate_flake_nix(data, nixos_dir=nixos_dir)})

    @app.route("/api/preview", methods=["POST"])
    def preview():
        if err := _check_csrf(): return err
        """
        Generate a live preview from the data sent in the request body.
        Nothing is written to disk – purely for display.
        Fields not tracked in the form (packages, brick_blocks) are merged
        from the stored config so the preview is always accurate.
        """
        data = request.get_json(silent=True) or {}

        host_name = data.pop("_host", None)  # optional host context
        rel_path = data.pop("_path", None)
        nixos_dir = _nixos_dir()
        # Never taken from the request: which build path this config has is
        # decided by the files on disk (config_manager.flake_mode).
        data["_flake_mode"] = bool(nixos_dir) and config_manager.flake_mode(nixos_dir)

        # Exact file mode for CO files:
        # use only the current file plus current form state, without merging
        # root/host defaults from other files into the preview.
        if nixos_dir and rel_path:
            nixos_path = Path(nixos_dir).resolve()
            target = (nixos_path / rel_path).resolve()
            try:
                target.relative_to(nixos_path)
            except ValueError:
                return jsonify({"error": "ERR_PATH_OUTSIDE"}), 403

            if target.exists():
                try:
                    nix_content = configfiles.read_text(target)
                    on_disk = extract_brick_blocks(nix_content)
                    # Same as the write paths, or the preview shows a file
                    # without what the next save keeps (core.keep_unmodelled).
                    hm = re.search(rf"(?:^|/){re.escape(_hosts_dir_name(nixos_dir))}"
                                   r"/([^/]+)/default\.nix$", rel_path)
                    if hm:
                        _hw = (target.parent / "hardware-configuration.nix").exists()
                        render = lambda b: generator.generate_host_nix(  # noqa: E731
                            {**data, "brick_blocks": b}, hm.group(1), _hw)
                    else:
                        render = lambda b: generator.generate_configuration_nix(  # noqa: E731
                            {**data, "brick_blocks": b})
                    data["brick_blocks"] = _keep_unmodelled(
                        nix_content, on_disk if on_disk else data.get("brick_blocks"),
                        render=render)
                except OSError:
                    pass

            hosts_dir_name = _hosts_dir_name(nixos_dir)
            host_match = re.search(
                rf"(?:^|/){re.escape(hosts_dir_name)}/([^/]+)/default\.nix$", rel_path
            )
            if rel_path == "configuration.nix":
                if (nixos_path / "hardware-configuration.nix").exists():
                    data["hardware_config"] = True
                return jsonify({
                    "configuration_nix": generator.generate_configuration_nix(data)
                })
            if host_match:
                host_dir = nixos_path / hosts_dir_name / host_match.group(1)
                hw_config = (host_dir / "hardware-configuration.nix").exists()
                return jsonify({
                    "configuration_nix": generator.generate_host_nix(
                        data, host_match.group(1), hw_config
                    )
                })
            return jsonify({
                "configuration_nix": generator.generate_configuration_nix(data)
            })

        if nixos_dir:
            stored = config_manager.load_config(nixos_dir) or {}

            if host_name:
                # Merge defaults + host overrides for preview
                host_stored = config_manager.load_host_config(nixos_dir, host_name) or {}
                merged = dict(stored)
                merged.update(data)  # host form data (non-additive fields)
                # Merge packages additively
                def_pkgs  = stored.get("packages", [])
                host_pkgs = data.get("packages", host_stored.get("packages", []))
                merged["packages"] = def_pkgs + [p for p in host_pkgs if p not in def_pkgs]
                # Merge fonts additively
                def_fonts  = stored.get("fonts", [])
                host_fonts = data.get("fonts", host_stored.get("fonts", []))
                merged["fonts"] = sorted(set(def_fonts + host_fonts))
                data = merged

            # packages and brick_blocks are not part of the form payload
            brick_blocks = stored.get("brick_blocks", {})
            # nico.json kann veraltet sein – Brix immer aus .nix nachladen
            cfg_nix = Path(nixos_dir) / "configuration.nix"
            if cfg_nix.exists():
                try:
                    nix_content = configfiles.read_text(cfg_nix)
                    on_disk = extract_brick_blocks(nix_content)
                    brick_blocks = _keep_unmodelled(
                        nix_content, on_disk if on_disk else brick_blocks,
                        render=lambda b: generator.generate_configuration_nix(
                            {**data, "brick_blocks": b}))
                except OSError:
                    pass
            data["brick_blocks"] = brick_blocks
            data["packages"]    = stored.get("packages", []) if not host_name else data.get("packages", [])
            # Flake-spezifische Felder aus stored config übernehmen (kommen nicht vom Formular)
            for _k, _v in stored.items():
                if _k.startswith("flake_") and _k not in data:
                    data[_k] = _v

        result: dict = {
            "configuration_nix": generator.generate_configuration_nix(data)
        }
        if data["_flake_mode"]:
            flake_content = None
            try:
                flake_content = configfiles.read_text(Path(nixos_dir) / "flake.nix")
            except OSError:
                pass
            if flake_content is not None and not _flake_is_managed(flake_content):
                # A flake.nix NiCo does not regenerate is shown as it is –
                # a generated one would be a file that exists nowhere.
                result["flake_nix"] = flake_content
            else:
                if flake_content is not None:
                    flake_brix = extract_brick_blocks(flake_content)
                    flake_brix = importer.ensure_flake_host_bricks(flake_content, flake_brix)
                    if flake_brix:
                        data["flake_brick_blocks"] = flake_brix
                result["flake_nix"] = generator.generate_flake_nix(data, nixos_dir=nixos_dir)

        return jsonify(result)

    @app.route("/api/write", methods=["POST"])
    def write_files():
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        data = config_manager.load_config(nixos_dir)
        if data is None:
            return jsonify({"error": "ERR_NO_CONFIG"}), 400

        body = request.get_json(silent=True) or {}
        return jsonify(_write_config_files(
            nixos_dir, data,
            commit=body.get("commit", True),
            label=body.get("label", ""),
        ))

    # ── Multi-Host Support ────────────────────────────────────────────────

    @app.route("/api/hosts")
    def list_hosts():
        nixos_dir = _nixos_dir()
        if not nixos_dir:
            return jsonify([])
        return jsonify(config_manager.scan_hosts(nixos_dir))

    @app.route("/api/host/<host_name>/config", methods=["POST"])
    def save_host_config_route(host_name):
        if err := _check_csrf():
            return err
        if not _HOST_NAME_RE.fullmatch(host_name):
            return jsonify({"error": "ERR_INVALID_NAME"}), 400
        nixos_dir, err = _require_setup()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        expected = f"{_hosts_dir_name(nixos_dir)}/{host_name}/default.nix"
        if not data.get("_co_ready") or data.get("_co_path") != expected:
            return jsonify({"error": "ERR_STALE_FORM"}), 409
        # Held from the comparison to the new base (revision 2026-12-19,
        # finding 04): two saves with the same base both passed the
        # comparison and both wrote; the text mode did this since 2026-11-26.
        with outside.path_lock(Path(nixos_dir) / expected):
            if conflict := _outside_conflict(nixos_dir, expected, data):
                return conflict
            data.pop("_co_path", None)
            data.pop("_co_ready", None)
            try:
                config_manager.save_host_config(nixos_dir, host_name, data)
            except config_manager.DuplicateAttrError as exc:
                return jsonify({"error": "ERR_DUPLICATE_ATTR", "duplicates": exc.names}), 409
            return _saved(nixos_dir, expected)


    @app.route("/api/host/<host_name>/write", methods=["POST"])
    def write_host_file(host_name):
        if err := _check_csrf():
            return err
        if not _HOST_NAME_RE.fullmatch(host_name):
            return jsonify({"error": "ERR_INVALID_NAME"}), 400
        nixos_dir, err = _require_setup()
        if err:
            return err

        body = request.get_json(silent=True) or {}
        do_commit = body.get("commit", True)

        host_data = config_manager.load_host_config(nixos_dir, host_name)
        if host_data is None:
            return jsonify({"error": "ERR_NO_CONFIG"}), 400

        hosts_dir_name = _hosts_dir_name(nixos_dir)
        host_dir = Path(nixos_dir) / hosts_dir_name / host_name
        host_nix = host_dir / "default.nix"
        if _file_in_raw_mode(host_nix):
            return jsonify({"success": True, "written": []})

        hw_config = (host_dir / "hardware-configuration.nix").exists()
        # Merge brix from existing file into host_data before the single write below
        if host_nix.exists():
            host_disk    = configfiles.read_text(host_nix)
            # Not only behind the form save that runs first in the page: this
            # route regenerates the file itself, and two bricks of one name
            # would come out as one (revision 2026-12-19, finding 03).
            if importer.config_unmappable(host_disk):
                raise config_manager.NotMappableError(
                    f"{hosts_dir_name}/{host_name}/default.nix")
            on_disk_brix = extract_brick_blocks(host_disk)
            stored_brix  = host_data.get("brick_blocks", {})
            stored_brix.update(on_disk_brix)
            # Statements outside any brick the form cannot hold
            # (core.keep_unmodelled) – lost here before 2026-11-16.
            host_data["brick_blocks"] = _keep_unmodelled(
                host_disk, stored_brix,
                render=lambda b: generator.generate_host_nix(
                    {**host_data, "brick_blocks": b}, host_name, hw_config))

        host_dir.mkdir(parents=True, exist_ok=True)
        host_text = generator.generate_host_nix(host_data, host_name, hw_config)
        duplicates = validator.duplicate_attrs_in(host_text)
        if duplicates:
            return jsonify({"error": "ERR_DUPLICATE_ATTR", "duplicates": duplicates}), 409
        atomic.write_text(host_nix, host_text)

        # Checkpoint, "unchanged", upload (core.checkpoint_after_write); no
        # checkpoint asked for, no upload (revision 2026-12-19, finding 02).
        extra = (_checkpoint_after_write(nixos_dir, label=body.get("label", ""),
                                         report_unchanged=True)
                 if do_commit else {})
        return jsonify({"success": True, "written": [f"{hosts_dir_name}/{host_name}/default.nix"],
                        **extra})

    # ── Datei-Viewer / Roh-Editor ─────────────────────────────────────────────
    # Suffix-Regeln leben in core (_READABLE_SUFFIXES/_WRITABLE_SUFFIXES)

    def _core_file_error(exc: ValueError, *, suffix_code: str, outside_code: str):
        """Map ValueError from core file helpers to an API error response."""
        code = str(exc)
        if code == "ERR_FILE_TYPE":
            return jsonify({"error": suffix_code}), 400
        if code.startswith("ERR_"):
            return jsonify({"error": code}), 400
        return jsonify({"error": outside_code}), 403  # relative_to: path escapes root

    @app.route("/api/file/<path:rel_path>", methods=["GET"])
    def read_file(rel_path):
        nixos_dir, err = _require_setup()
        if err:
            return err
        try:
            result = _read_config_file(nixos_dir, rel_path,
                                       persist_stamp=_check_csrf() is None)
        except ValueError as exc:
            return _core_file_error(exc, suffix_code="ERR_FILE_TYPE",
                                    outside_code="ERR_PATH_OUTSIDE")
        except FileNotFoundError:
            return jsonify({"error": "ERR_NOT_FOUND"}), 404
        except OSError:
            return jsonify({"error": "ERR_FILE_READ"}), 500
        return jsonify(result)

    # POST /api/file/<path> removed 2026-12-06 (revision finding T15): no
    # caller since 2026-11-20, and the one text-mode write path left is
    # POST /api/file (routes/files.py), which now asks about a new nesting
    # and uploads after saving like this route did.

    @app.route("/api/config/left-out")
    def config_left_out():
        """What an action will not cover (configfiles.py, Martin 2026-11-26):
        links out of the config, hard links, paths in the Nix code outside
        it; with move=1 also what points nowhere after a move. Shown before
        every action the user starts. all=1: every file (ZIP, export, move),
        otherwise .nix files only. Reads nothing outside the config."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        from .. import configfiles
        found = configfiles.scan(nixos_dir, nix_only=request.args.get("all") != "1",
                                 move=request.args.get("move") == "1", refs=True)
        return jsonify({"left": found.left_json()})

    # ------------------------------------------------------------------ export

    def _export_split(nixos_dir):
        """(config files, other files, links left out) for the ZIP export.

        Config files always go in. ZIP files never: an old NiCo backup ended
        up inside the export (revision 2026-12-19, finding 10). Everything
        else - logs, notes, files .gitignore keeps out of git - only when the
        user ticks it (decision Martin: a list, nothing ticked at first).
        """
        from .. import configfiles
        found = configfiles.scan(nixos_dir, nix_only=False)
        config, other = [], []
        for rel, f in found.files:
            if f.suffix.lower() == ".zip":
                continue
            (config if git_manager.is_config_file(rel) else other).append((rel, f))
        links = [x.file for x in found.left if x.kind == "link_out"]
        return config, other, links

    @app.route("/api/export/extras")
    def export_extras():
        """The files beside the config the export dialog offers to include."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        _config, other, _links = _export_split(nixos_dir)
        return jsonify({"extras": [rel for rel, _f in other]})

    @app.route("/api/export")
    def export_zip():
        """Download a ZIP containing all visible files from the nixos directory."""
        import io
        import zipfile
        from datetime import date
        from flask import send_file
        from pathlib import Path

        nixos_dir, err = _require_setup()
        if err:
            return err

        import json as _json
        from .. import configfiles
        buf = io.BytesIO()
        # A link out of the config directory is not part of the config;
        # following it packed foreign content (finding 6). The one walk of
        # the config since 2026-11-26 (configfiles.py).
        config, other, skipped = _export_split(nixos_dir)
        # The ticked files beside the config (?include=… per file); a name
        # the scan does not offer is ignored, so nothing outside the list
        # can be asked for.
        wanted = set(request.args.getlist("include"))
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel, f in config + [(r, f) for r, f in other if r in wanted]:
                zf.write(f, rel)
        buf.seek(0)

        filename = f"nico-export-{date.today()}.zip"
        resp = send_file(buf, mimetype="application/zip",
                         as_attachment=True, download_name=filename)
        # The interface names the skipped files in a notice.
        resp.headers["X-NiCo-Skipped-Links"] = _json.dumps(skipped)
        return resp

    # ------------------------------------------------- app-settings export/import

    @app.route("/api/settings/app/export")
    def export_app_settings():
        """Download app preferences (excluding nixos_config_dir) as JSON."""
        import json as _json
        from datetime import date
        from flask import send_file
        import io

        _EXPORTABLE = {"language", "theme", "code_view_plain", "hidden_sections", "section_filter"}
        all_settings = config_manager.get_app_settings()
        exported = {k: v for k, v in all_settings.items() if k in _EXPORTABLE}

        buf = io.BytesIO(_json.dumps(exported, indent=2, ensure_ascii=False).encode("utf-8"))
        buf.seek(0)
        filename = f"nico-settings-{date.today()}.json"
        return send_file(buf, mimetype="application/json",
                         as_attachment=True, download_name=filename)

    @app.route("/api/settings/app/import", methods=["POST"])
    def import_app_settings():
        """
        Accept a JSON file with exported app preferences.
        Only known exportable keys are accepted; nixos_config_dir is never touched.
        """
        import json as _json

        _IMPORTABLE = {"language", "theme", "code_view_plain", "hidden_sections", "section_filter"}

        if err := _check_csrf(): return err

        file = request.files.get("file")
        if not file:
            return jsonify({"error": "ERR_NO_FILE"}), 400

        try:
            data = _json.loads(file.read().decode("utf-8"))
        except Exception:
            return jsonify({"error": "ERR_INVALID_JSON"}), 400

        if not isinstance(data, dict):
            return jsonify({"error": "ERR_INVALID_JSON"}), 400

        patch = {k: v for k, v in data.items() if k in _IMPORTABLE}
        if not patch:
            return jsonify({"error": "ERR_NO_VALID_KEYS"}), 400

        config_manager.save_app_settings(patch)
        return jsonify({"ok": True, "imported": list(patch.keys())})

