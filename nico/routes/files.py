"""Config file tree and raw file routes.

Split from server.py. Route bodies are unchanged; shared request helpers
from create_app() are passed in via the ctx dict.
"""

import contextlib
import copy
import shutil
from pathlib import Path

from flask import jsonify, request

from .. import configfiles
from .. import atomic, config_manager, git_manager, importer, outside
from ..hardware import _keep_replaced
from ..core import (
    _FILENAME_TYPE_HINTS,
    _SAFE_NAME_RE,
    _VALID_FILE_TYPES,
    classify_filename as _classify_filename,
    file_unmappable as _file_unmappable,
    get_nico_type as _get_nico_type,
    list_config_tree as _list_config_tree,
    read_config_file as _read_config_file,
    hm_text_for_save as _hm_text_for_save,
    set_type_in_content as _set_type_in_content,
    check_brix_integrity as _check_brix_integrity,
    get_panel_mode as _get_panel_mode,
    effective_panel_mode as _effective_panel_mode,
    panel_default as _panel_default,
    pro_mode as _pro_mode,
    set_panel_mode as _set_panel_mode,
    outside_status as _outside_status,
    panel_changes as _panel_changes,
    restructured_text as _restructured_text,
    restructure_file as _restructure_file,
    restructure_unfaithful as _restructure_unfaithful,
    checkpoint_after_write as _checkpoint_after_write,
)
from ..brix import find_nested_bricks as _find_nested_bricks, new_nested_bricks as _new_nested_bricks
from ..fidelity import NotFaithful


def register(app, ctx):
    _check_csrf    = ctx["check_csrf"]
    _require_setup = ctx["require_setup"]
    _path_inside   = ctx["path_inside"]

    # ------------------------------------------------------------------ filesystem

    @app.route("/api/files")
    def list_files():
        """Return .nix files and folders under the nixos config dir as a tree."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        return jsonify(_list_config_tree(nixos_dir))

    def _hardware_config_meta(candidate: Path, root: Path) -> dict:
        inside_config = False
        try:
            candidate.relative_to(root)
            inside_config = True
        except ValueError:
            inside_config = False
        stat = candidate.stat()
        return {
            "path": str(candidate),
            "label": str(candidate),
            "mtime": int(stat.st_mtime),
            "inside_config": inside_config,
        }

    def _resolve_importable_hardware_config(raw_path: str) -> Path:
        try:
            base = Path(raw_path).expanduser().resolve()
        except OSError as exc:
            raise ValueError("ERR_INVALID_PATH") from exc

        candidate = base / "hardware-configuration.nix" if base.is_dir() else base
        if candidate.name != "hardware-configuration.nix":
            raise ValueError("ERR_INVALID_PATH")
        if not candidate.exists() or not candidate.is_file():
            raise ValueError("ERR_FILE_NOT_FOUND")
        return candidate

    @app.route("/api/files/hardware-configs")
    def list_hardware_config_candidates():
        """Return importable hardware-configuration.nix candidates from known local paths."""
        nixos_dir, err = _require_setup()
        if err:
            return err

        # The search looks in /etc/nixos, /run/current-system and
        # /nix/var/nix/profiles – only with the release (hostread.py). A path
        # the user types in is their own choice and stays possible.
        from .. import hostread
        if not hostread.allowed(hostread.HARDWARE):
            return jsonify({"allowed": False, "configs": []})
        root = Path(nixos_dir).resolve()
        configs = []
        for raw in importer.find_hardware_configs():
            try:
                path = _resolve_importable_hardware_config(raw)
                configs.append(_hardware_config_meta(path, root))
            except (OSError, ValueError):
                continue

        return jsonify({"configs": configs})

    @app.route("/api/files/hardware-configs/check", methods=["POST"])
    def check_manual_hardware_config_candidate():
        """Check a manual file or directory path for a direct hardware-configuration.nix candidate."""
        if err := _check_csrf():
            return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        body = request.get_json(silent=True) or {}
        raw_path = (body.get("path") or "").strip()
        if not raw_path:
            return jsonify({"error": "ERR_NO_PATH"}), 400

        root = Path(nixos_dir).resolve()
        inside_config = False
        try:
            candidate = _resolve_importable_hardware_config(raw_path)
            candidate.relative_to(root)
            inside_config = True
        except ValueError as exc:
            code = str(exc)
            if code in {"ERR_INVALID_PATH", "ERR_FILE_NOT_FOUND"}:
                return jsonify({"error": code}), 400 if code == "ERR_INVALID_PATH" else 404
            inside_config = False
            try:
                candidate = _resolve_importable_hardware_config(raw_path)
            except ValueError as inner_exc:
                code = str(inner_exc)
                return jsonify({"error": code}), 400 if code == "ERR_INVALID_PATH" else 404
        except OSError as exc:
            return jsonify({"error": "ERR_FILE_READ", "detail": str(exc)}), 500

        try:
            return jsonify({"config": _hardware_config_meta(candidate, root)})
        except OSError as exc:
            return jsonify({"error": "ERR_FILE_READ", "detail": str(exc)}), 500

    @app.route("/api/files/import-hardware", methods=["POST"])
    def import_hardware_config_to_dir():
        """Copy a chosen hardware-configuration.nix into a target config directory."""
        if err := _check_csrf():
            return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        body = request.get_json(silent=True) or {}
        if "target_dir" not in body:
            return jsonify({"error": "ERR_NO_DIR"}), 400
        rel_dir_raw = body.get("target_dir")
        rel_dir = rel_dir_raw.strip() if isinstance(rel_dir_raw, str) else ""
        src_path = (body.get("source_path") or "").strip()
        if not src_path:
            return jsonify({"error": "ERR_NO_PATH"}), 400

        root = Path(nixos_dir).resolve()
        target_dir = (root / rel_dir).resolve()
        try:
            target_dir.relative_to(root)
        except ValueError:
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
        if not target_dir.exists() or not target_dir.is_dir():
            return jsonify({"error": "ERR_NOT_A_DIR"}), 400

        try:
            src = _resolve_importable_hardware_config(src_path)
        except ValueError as exc:
            code = str(exc)
            return jsonify({"error": code}), 400 if code == "ERR_INVALID_PATH" else 404

        dst = target_dir / "hardware-configuration.nix"
        replaced = dst.exists()

        try:
            if replaced:
                # Never over an existing backup: the first free name is taken
                # (hardware._keep_replaced). A `.bak` already there used to be
                # deleted, and with it the only copy of an earlier state
                # (revision 2026-11-10, B45 – the second place after B26).
                _keep_replaced(dst)
            # copy2 writes through a link at the target (finding 06).
            configfiles.refuse_link_out(dst)
            shutil.copy2(src, dst)
        except PermissionError:
            return jsonify({"error": "ERR_IMPORT_PERMISSION"}), 403
        except OSError as exc:
            return jsonify({"error": "ERR_FILE_WRITE", "detail": str(exc)}), 500

        return jsonify({
            "success": True,
            "target_path": str(dst.relative_to(root)),
            "backup_created": replaced,
            "source_path": str(src),
        })

    def _resolve_config_rel(root: Path, rel_path: str) -> Path:
        target = (root / rel_path).resolve()
        target.relative_to(root)
        return target

    def _resolve_entry(root: Path, rel_path: str) -> Path:
        """The entry itself for rename and delete – not what it points to.

        Only the parent directory is resolved. Resolving the whole path
        followed a symlink: deleting the link removed its target and left
        the link dangling. Hidden segments (.git) and `..` are refused
        (revision 2026-11-10, B47).
        """
        import os
        rel = Path(rel_path)
        if rel.is_absolute() or not rel.parts:
            raise ValueError(rel_path)
        if any(part == ".." or part.startswith(".") for part in rel.parts):
            raise ValueError(rel_path)
        parent = (root / rel.parent).resolve()
        parent.relative_to(root)
        target = parent / rel.name
        if not os.path.lexists(target):
            raise FileNotFoundError(rel_path)
        return target

    def _validate_entry_name(name: str, *, file_name: bool = False) -> str | None:
        cleaned = (name or "").strip()
        if not cleaned or cleaned in {".", ".."}:
            return None
        if not _SAFE_NAME_RE.fullmatch(cleaned):
            return None
        if file_name and not cleaned.endswith((".nix", ".lock")):
            return None
        return cleaned

    @app.route("/api/files/create", methods=["POST"])
    def create_file_entry():
        if err := _check_csrf():
            return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        body = request.get_json(silent=True) or {}
        parent_rel = (body.get("parent_path") or "").strip()
        entry_name = _validate_entry_name(body.get("name", ""), file_name=(body.get("type") == "file"))
        entry_type = (body.get("type") or "").strip()
        if entry_type not in {"file", "dir"}:
            return jsonify({"error": "ERR_INVALID_PATH"}), 400
        if not entry_name:
            return jsonify({"error": "ERR_INVALID_NAME"}), 400

        root = Path(nixos_dir).resolve()
        try:
            parent = _resolve_config_rel(root, parent_rel)
        except ValueError:
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
        if not parent.exists() or not parent.is_dir():
            return jsonify({"error": "ERR_NOT_A_DIR"}), 400

        target = parent / entry_name
        if target.exists():
            return jsonify({"error": "ERR_FILE_EXISTS"}), 409

        try:
            if entry_type == "dir":
                target.mkdir(parents=False, exist_ok=False)
            else:
                # An empty .nix is not valid Nix: imported, it stopped the
                # Validator and the dry run (VM test 2026-11-20). A new module
                # starts as the smallest one that reads and builds.
                atomic.write_text(target, "{ ... }:\n{\n}\n" if target.suffix == ".nix" else "")
        except OSError as exc:
            return jsonify({"error": "ERR_FILE_WRITE", "detail": str(exc)}), 500

        return jsonify({
            "success": True,
            "path": str(target.relative_to(root)),
            "type": entry_type,
        })

    @app.route("/api/files/rename", methods=["POST"])
    def rename_file_entry():
        if err := _check_csrf():
            return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        body = request.get_json(silent=True) or {}
        rel = (body.get("path") or "").strip()
        if not rel:
            return jsonify({"error": "ERR_NO_PATH"}), 400

        root = Path(nixos_dir).resolve()
        try:
            target = _resolve_entry(root, rel)
        except ValueError:
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
        except FileNotFoundError:
            return jsonify({"error": "ERR_FILE_NOT_FOUND"}), 404

        is_file = not target.is_dir()
        new_name = _validate_entry_name(body.get("new_name", ""), file_name=is_file)
        if not new_name:
            return jsonify({"error": "ERR_INVALID_NAME"}), 400

        dest = target.with_name(new_name)
        try:
            dest.relative_to(root)
        except ValueError:
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
        if dest.exists():
            return jsonify({"error": "ERR_FILE_EXISTS"}), 409

        try:
            target.rename(dest)
        except OSError as exc:
            return jsonify({"error": "ERR_FILE_WRITE", "detail": str(exc)}), 500

        return jsonify({
            "success": True,
            "old_path": rel,
            "new_path": str(dest.relative_to(root)),
        })

    @app.route("/api/files/delete", methods=["POST"])
    def delete_file_entry():
        if err := _check_csrf():
            return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        body = request.get_json(silent=True) or {}
        rel = (body.get("path") or "").strip()
        if not rel:
            return jsonify({"error": "ERR_NO_PATH"}), 400

        root = Path(nixos_dir).resolve()
        try:
            target = _resolve_entry(root, rel)
        except ValueError:
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
        except FileNotFoundError:
            return jsonify({"error": "ERR_FILE_NOT_FOUND"}), 404

        try:
            # A link is removed as a link, also one that points at a directory.
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink()
        except OSError as exc:
            return jsonify({"error": "ERR_FILE_WRITE", "detail": str(exc)}), 500

        return jsonify({"success": True, "deleted_path": rel})

    @app.route("/api/files/info")
    def files_info():
        """Return info (path, mtime, size) for all managed NiCo files."""
        import datetime
        nixos_dir, err = _require_setup()
        if err:
            return err

        cfg = config_manager.load_config(nixos_dir)
        root = Path(nixos_dir)

        candidates = [
            ("configuration.nix", root / "configuration.nix"),
        ]
        if config_manager.flake_mode(nixos_dir):
            candidates.append(("flake.nix", root / "flake.nix"))
        hm_cfg = config_manager.load_config_settings(nixos_dir)
        hm_dir_name = hm_cfg.get("hm_dir", "home") or "home"
        hm_dir_path = (root / hm_dir_name).resolve()
        if _path_inside(hm_dir_path, root) and hm_dir_path.is_dir():
            for hm_file in sorted(hm_dir_path.glob("*.nix")):
                candidates.append((f"{hm_dir_name}/{hm_file.name}", hm_file))

        files = []
        for name, path in candidates:
            if path.exists():
                stat = path.stat()
                dt = datetime.datetime.fromtimestamp(stat.st_mtime)
                files.append({
                    "name": name,
                    "path": str(path),
                    "mtime": dt.strftime("%d.%m.%Y %H:%M"),
                    "size": stat.st_size,
                })
            else:
                files.append({
                    "name": name,
                    "path": str(path),
                    "mtime": None,
                    "size": None,
                })

        return jsonify({"files": files, "count": len(files)})

    @app.route("/api/file/outside-diff")
    def outside_diff():
        """What changed on disk since the form was loaded (outside.py)."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        rel = request.args.get("path", "").strip()
        if not rel:
            return jsonify({"error": "ERR_NO_PATH"}), 400
        root   = Path(nixos_dir).resolve()
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
        return jsonify(outside.diff(target, rel, request.args.get("base") or None))

    def _outside_target(nixos_dir, rel):
        """(target, content, status) or an error response for the two
        routes below."""
        if not rel:
            return None, (jsonify({"error": "ERR_NO_PATH"}), 400)
        root   = Path(nixos_dir).resolve()
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return None, (jsonify({"error": "ERR_SYSTEM_PATH"}), 403)
        try:
            content = configfiles.read_text(target)
        except OSError:
            return None, (jsonify({"error": "ERR_FILE_READ"}), 500)
        return (target, content, bool(_outside_status(nixos_dir, rel, content)
                                      or _panel_changes(nixos_dir, rel, content))), None

    @app.route("/api/file/panel-check")
    def panel_check():
        """Before switching from raw mode to the panel: would the panel write
        this file differently (core.panel_changes), and was it changed
        outside NiCo (core.outside_status)?"""
        nixos_dir, err = _require_setup()
        if err:
            return err
        rel = request.args.get("path", "").strip()
        found, err = _outside_target(nixos_dir, rel)
        if err:
            return err
        _target, content, _any = found
        return jsonify({"changes": _panel_changes(nixos_dir, rel, content),
                        "outside": _outside_status(nixos_dir, rel, content)})

    @app.route("/api/file/restructure-diff")
    def restructure_diff():
        """What restructuring a file changed outside NiCo would change (Fall A).

        Against what NiCo would write, not against the last checkpoint: after
        a `git pull` the change from outside is already in the checkpoint,
        and that comparison would come back empty."""
        nixos_dir, err = _require_setup()
        if err:
            return err
        rel = request.args.get("path", "").strip()
        found, err = _outside_target(nixos_dir, rel)
        if err:
            return err
        _target, content, _changes = found
        try:
            after = _restructured_text(nixos_dir, rel, content)
        except NotFaithful:
            return jsonify({"error": "ERR_NOT_MAPPABLE", "file": rel}), 400
        except Exception:
            return jsonify({"error": "ERR_RESTRUCTURE"}), 500
        return jsonify(outside.diff_texts(content, after, rel))

    @app.route("/api/file/restructure", methods=["POST"])
    def restructure_route():
        """Answer "restructure" to a file changed outside NiCo (Fall A):
        checkpoint with the state from outside (a ZIP without git), then
        write the file as the form would."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        rel = ((request.get_json(silent=True) or {}).get("path") or "").strip()
        found, err = _outside_target(nixos_dir, rel)
        if err:
            return err
        _target, _content, changes = found
        if not changes:
            return jsonify({"success": True, "backup": None})
        # No backup, no restructuring: the state from outside would be gone
        # for good. backup_before_write checks that the commit really holds
        # the file and takes a ZIP when it does not – an ignored or never
        # committed file was "secured" by an empty commit before (revision
        # 2026-11-18, finding 2).
        try:
            backup, detail = git_manager.backup_before_write(
                nixos_dir, [rel], label=f"NiCo: backup before restructuring {rel}")
        except git_manager.BackupError as exc:
            return jsonify({"error": "ERR_RESTRUCTURE_BACKUP", "detail": str(exc)}), 500
        zip_name = detail if backup == "zip" else None
        try:
            _restructure_file(nixos_dir, rel)
        except config_manager.DuplicateAttrError as exc:
            return jsonify({"error": "ERR_DUPLICATE_ATTR", "duplicates": exc.names}), 409
        except NotFaithful:
            # The checkpoint above is harmless; the file stays as it is.
            return jsonify({"error": "ERR_NOT_MAPPABLE", "file": rel}), 400
        except Exception:
            return jsonify({"error": "ERR_RESTRUCTURE"}), 500
        return jsonify({"success": True, "backup": backup, "zip": zip_name,
                        **_checkpoint_after_write(nixos_dir, push=False)})

    @app.route("/api/parse/co")
    def parse_co_file():
        """Parst eine CO-Datei und gibt ein vollständiges Formular zurück.
        Was nicht in der Datei steht, bekommt den Wert des leeren Formulars
        (config_manager.EMPTY_FORM), nie einen nico.json- oder Standardwert.
        Unverändert zurückgeschickt ergibt es dieselbe Datei (2026-12-26).
        """
        nixos_dir, err = _require_setup()
        if err:
            return err

        rel = request.args.get("path", "").strip()
        if not rel:
            return jsonify({"error": "ERR_NO_PATH"}), 400

        root   = Path(nixos_dir)
        target = (root / rel).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403

        if not target.exists():
            return jsonify({"error": "ERR_FILE_NOT_FOUND"}), 404

        try:
            content = configfiles.read_text(target)
        except OSError:
            return jsonify({"error": "ERR_FILE_READ"}), 500

        # An empty form for a file NiCo cannot represent would look like a
        # config without settings – and invite saving one.
        if importer.config_unmappable(content):
            return jsonify({"error": "ERR_NOT_MAPPABLE", "file": rel})

        # The form is filled from this content: its digest goes to the form,
        # which sends it back with every save (outside.py). Recording it for
        # the whole process instead let a second tab hide a change from the
        # first one (revision 2026-11-18, finding 4).
        base = outside.loaded(target, content)
        parsed = importer.parse_config(content)
        # Deactivated packages live in a reserved brick, which the parser
        # never sees. Without them the form would show a shorter list and
        # the next save would drop them from the file.
        from ..brix import (extract_brick_blocks, merge_inactive_packages,
                            brix_set_option)
        blocks = extract_brick_blocks(content)
        inactive = merge_inactive_packages(
            {"packages": [], "brick_blocks": blocks})["packages"]
        # A brick sets the kernel: the panel locks its choice, a second
        # definition would make Nix refuse the file (2026-12-12).
        parsed["boot_kernel_in_brick"] = brix_set_option(
            blocks, ("boot", "kernelPackages"))
        if inactive:
            have = {p.get("attr") for p in parsed.get("packages", [])}
            parsed["packages"] = list(parsed.get("packages", [])) + [
                p for p in inactive if p["attr"] not in have]
        # A complete form (2026-12-26): what the file does not set gets the
        # value the cleared form holds, so the answer sent back unchanged
        # gives the same file - for NiCo Terminal as for the web form, which
        # clears itself first anyway. The package list above holds the
        # deactivated ones too: complete, like the form says with the flag.
        from ..brix import PKG_INACTIVE_KNOWN
        parsed = {**copy.deepcopy(config_manager.EMPTY_FORM), **parsed,
                  PKG_INACTIVE_KNOWN: True}
        parsed["_base"] = base
        return jsonify(parsed)

    @app.route("/api/parse/flake", methods=["POST"])
    def parse_flake_file():
        """Parst den Inhalt einer flake.nix und gibt die gefundenen Felder zurück.
        Wird aufgerufen wenn der User flake.nix öffnet, damit das Formular mit
        den tatsächlichen Datei-Werten gefüllt wird – nicht mit nico.json-Defaults.
        """
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        body    = request.get_json(silent=True) or {}
        content = body.get("content", "")
        if not content:
            return jsonify({"error": "ERR_NO_CONTENT"}), 400

        parsed = importer.parse_flake_nix(content)
        return jsonify(parsed)

    @app.route("/api/file")
    def read_file_by_query():
        """Read a .nix or .lock file from the nixos config dir.
        Also detects/stamps the nico file-type code on first open (only for
        same-origin requests carrying the CSRF token).
        Returns: { content, path, file_type, writable }
          file_type: 'co'|'nd'|'fl'|'hw'|'mo'|'hm' or null (no nico-version)
        """
        nixos_dir, err = _require_setup()
        if err:
            return err

        rel = request.args.get("path", "").strip()
        try:
            result = _read_config_file(nixos_dir, rel,
                                       persist_stamp=_check_csrf() is None)
        except ValueError as exc:
            if str(exc) == "ERR_FILE_TYPE":
                return jsonify({"error": "ERR_NOT_NIX"}), 400
            if str(exc).startswith("ERR_"):
                return jsonify({"error": str(exc)}), 400
            return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
        except FileNotFoundError:
            return jsonify({"error": "ERR_FILE_NOT_FOUND"}), 404
        except OSError:
            return jsonify({"error": "ERR_FILE_READ"}), 500
        return jsonify(result)


    @app.route("/api/file", methods=["POST"])
    def write_file():
        """Write content to a .nix file. Saves ALL open files at once."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err

        body = request.get_json(silent=True) or {}
        files = body.get("files", [])  # list of {path, content}

        if not files:
            return jsonify({"error": "ERR_NO_FILES"}), 400

        root = Path(nixos_dir).resolve()

        # Text mode, changed outside NiCo since the editor opened the file
        # (revision 2026-11-25, F3): the same question as for a form
        # (outside.py, Martin 2026-11-17). Kate saved the file while NiCo
        # had it open, and the next save here wrote the old text back over
        # it without a word. `base` is the digest /api/file handed out when
        # the editor was filled; `overwrite` is the user's answer - the state
        # from outside goes into a checkpoint or ZIP first. Without a base
        # (an older client) nothing is compared, as before.
        #
        # Strict since the Codex re-check of 2026-11-26: any state other
        # than the tab's base is a conflict, NiCo's own last write included
        # - that was tab A's save, and tab B overwrote it. The lock of each
        # file is held from the comparison to the end of the write, so two
        # saves with the same base cannot both pass the comparison.
        with contextlib.ExitStack() as held:
            for key in sorted({str((root / (f.get("path") or "").strip()).resolve())
                               for f in files if (f.get("path") or "").strip()}):
                held.enter_context(outside.path_lock(key))
            return _write_files_locked(nixos_dir, root, files, body)

    def _write_files_locked(nixos_dir, root, files, body):
        written = []
        bases: dict[str, str] = {}
        conflicts = []
        for f in files:
            rel  = (f.get("path") or "").strip()
            base = f.get("base")
            if not rel or not isinstance(base, str) or not base:
                continue
            target = (root / rel).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                continue          # refused by the loop below
            if outside.differs_from_base(target, base):
                conflicts.append(rel)
        if conflicts:
            if not body.get("overwrite"):
                return jsonify({"error": "ERR_CHANGED_OUTSIDE", "file": conflicts[0]}), 409
            try:
                git_manager.backup_before_write(
                    nixos_dir, conflicts,
                    label=f"NiCo: backup before overwriting {', '.join(conflicts)}")
            except git_manager.BackupError as exc:
                return jsonify({"error": "ERR_RESTRUCTURE_BACKUP", "detail": str(exc)}), 500

        # Every file is checked and prepared before the first one is written:
        # a refusal (managed file, new nesting) must not leave the files
        # before it saved and the rest not.
        prepared: list[tuple[str, Path, str, str]] = []   # rel, target, content, before
        for f in files:
            rel  = (f.get("path") or "").strip()
            content = f.get("content", "")
            if not rel:
                continue
            target = (root / rel).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                return jsonify({"error": "ERR_SYSTEM_PATH"}), 403
            if target.suffix != '.nix':
                return jsonify({"error": "ERR_NOT_NIX"}), 400
            try:
                existing = configfiles.read_text(target) if target.exists() else ''
            except OSError:
                existing = ''
            # Refuse to overwrite NiCo-managed files unless explicitly in raw mode.
            # A file NiCo cannot represent has no other mode: there the
            # raw editor is the only way to change it at all.
            if target.name in ('configuration.nix', 'flake.nix'):
                if _effective_panel_mode(nixos_dir, existing) != 'r' and \
                        not _file_unmappable(nixos_dir, rel, existing):
                    return jsonify({"error": "ERR_MANAGED_FILE"}), 400

            # Home Manager in text mode as typed (core.hm_text_for_save,
            # revision 2026-12-19, finding 09).
            content = _hm_text_for_save(nixos_dir, rel, content)
            # Recompute nico-version hash for NiCo-managed files saved in raw mode
            ftype = _get_nico_type(content)
            if ftype:
                content = _set_type_in_content(content, ftype)
            prepared.append((rel, target, content, existing))

        # A brick start marker inside an open brick hides the inner brick
        # from NiCo, and it dies with the outer one (b60eaec, 2026-09-16).
        # A nesting this save introduces is a question, not a refusal: the
        # markers are visible in the editor and keeping them can be
        # deliberate; `force` is the answer. One already on disk is written
        # and reported, or a single nesting would lock the file. Lost from
        # the text mode on 2026-11-20 (24571f9), when the editor that asked
        # went and this route, which never checked, was left (found
        # 2026-12-06 while checking revision finding T15).
        if not body.get("force"):
            introduced = [{**n, "file": rel} for rel, _t, content, before in prepared
                          for n in _new_nested_bricks(before, content)]
            if introduced:
                return jsonify({"error": "ERR_BRICK_NESTED", "nested": introduced}), 409

        # All or none (revision 2026-12-19, finding 13): a failing second
        # file left the first one already replaced. Remembered before the
        # first write; a failure puts every file back as it was, and says
        # so when even that fails.
        try:
            rollback = atomic.Rollback([t for _r, t, _c, _b in prepared])
        except OSError:
            return jsonify({"error": "ERR_FILE_READ"}), 500
        for rel, target, content, _before in prepared:
            try:
                atomic.write_text(target, content)
            except OSError as exc:
                from ..configfiles import LinkOutError
                if isinstance(exc, LinkOutError) and not written:
                    raise       # nothing written: the plain refusal (server.py)
                if rollback.restore():
                    return jsonify({"error": "ERR_WRITE_RESTORED", "file": rel}), 500
                return jsonify({"error": "ERR_WRITE_PARTIAL", "file": rel}), 500
            written.append(rel)
            # The file as this save left it (hash, Home Manager
            # normalisation) is the editor's new base.
            bases[rel] = outside.loaded(target, content)

        result: dict = {"success": True, "written": written, "bases": bases}
        if written:
            nested = [{**n, "file": rel} for rel, _t, content, _b in prepared
                      for n in _find_nested_bricks(content)]
            if nested:
                result["nested"] = nested
            # Checkpoint, then the upload like the form does when both
            # switches ask for it - not without a checkpoint (revision
            # 2026-12-19, finding 02; core.checkpoint_after_write).
            result.update(_checkpoint_after_write(nixos_dir))
        return jsonify(result)

    @app.route("/api/file/set-type", methods=["POST"])
    def set_file_type():
        """Set the nico file-type code in a file's nico-version header."""
        try:
            if err := _check_csrf(): return err
            nixos_dir, err = _require_setup()
            if err:
                return err

            body  = request.get_json(silent=True) or {}
            rel   = (body.get("path") or "").strip()
            ftype = (body.get("file_type") or "").strip()

            if not rel:
                return jsonify({"error": "ERR_NO_PATH"}), 400
            if ftype not in _VALID_FILE_TYPES:
                return jsonify({"error": "ERR_INVALID_TYPE"}), 400

            root   = Path(nixos_dir).resolve()
            target = (root / rel).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                return jsonify({"error": "ERR_SYSTEM_PATH"}), 403

            if target.suffix not in (".nix", ".lock"):
                return jsonify({"error": "ERR_NOT_NIX"}), 400

            # .lock-Dateien sind JSON – können keine Nix-Kommentare enthalten
            if target.suffix == ".lock":
                return jsonify({"ok": True, "file_type": _FILENAME_TYPE_HINTS.get(target.name) or ftype})

            try:
                content = configfiles.read_text(target)
            except OSError:
                return jsonify({"error": "ERR_FILE_READ"}), 500

            new_content = _set_type_in_content(content, ftype)

            try:
                atomic.write_text(target, new_content)
            except OSError:
                # Schreibgeschützte Datei – Typ aus Dateinamen zurückgeben falls vorhanden
                hint = _FILENAME_TYPE_HINTS.get(target.name)
                if hint:
                    return jsonify({"ok": True, "file_type": hint})
                return jsonify({"error": "ERR_FILE_WRITE"}), 500

            return jsonify({"ok": True, "file_type": ftype,
                            **_checkpoint_after_write(nixos_dir, push=False)})
        except Exception as exc:
            return jsonify({"error": f"ERR_INTERNAL: {exc}"}), 500

    @app.route("/api/file/panel-mode", methods=["POST"])
    def set_panel_mode_route():
        """Set the panel mode flag (#p or #r) in a file's nico-version header.
        Optionally saves new file content at the same time (when switching modes
        with unsaved changes). Checks brix integrity when switching to panel mode.
        """
        try:
            if err := _check_csrf(): return err
            nixos_dir, err = _require_setup()
            if err:
                return err

            body    = request.get_json(silent=True) or {}
            rel     = (body.get("path")    or "").strip()
            mode    = (body.get("mode")    or "").strip()
            content = body.get("content")  # optional – send when switching with unsaved edits

            if not rel:
                return jsonify({"error": "ERR_NO_PATH"}), 400
            if mode not in ("p", "r"):
                return jsonify({"error": "ERR_INVALID_MODE"}), 400
            # Pro mode: no file goes to the panel (2026-12-15). The UI has no
            # switch there; this keeps a stale page from doing it anyway.
            if mode == 'p' and _pro_mode(nixos_dir):
                return jsonify({"error": "ERR_PRO_MODE"}), 400

            root   = Path(nixos_dir).resolve()
            target = (root / rel).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                return jsonify({"error": "ERR_SYSTEM_PATH"}), 403

            if target.suffix != '.nix':
                return jsonify({"error": "ERR_NOT_NIX"}), 400

            try:
                current = configfiles.read_text(target)
            except OSError:
                return jsonify({"error": "ERR_FILE_READ"}), 500

            # Use provided content if supplied (unsaved raw edits), else existing file
            base = content if content is not None else current

            # When switching to panel mode, verify brix markers are intact
            if mode == 'p' and not _check_brix_integrity(base):
                return jsonify({"error": "ERR_BRIX_INCOMPLETE"}), 400
            # … and that there is a panel this file fits into at all
            if mode == 'p' and _file_unmappable(nixos_dir, rel, base, _get_nico_type(base)):
                return jsonify({"error": "ERR_NOT_MAPPABLE", "file": rel}), 400
            # … and that the form can hold it without changing what it says
            # (Gegenprobe, 2026-11-19)
            if mode == 'p' and _restructure_unfaithful(nixos_dir, rel, base):
                return jsonify({"error": "ERR_NOT_MAPPABLE", "file": rel}), 400

            if _get_nico_type(base) is None and mode == _panel_default(nixos_dir):
                # No NiCo line and the config default is this mode already:
                # nothing to mark, the file stays as it is (text mode keeps
                # a foreign file byte for byte, Martin 2026-11-22).
                updated = base
            elif _get_nico_type(base) is None:
                # The flag lives in the NiCo line; without one there was
                # nowhere to put it and the switch silently did nothing –
                # the file stayed in the default mode (2026-11-22).
                hm_dir = (config_manager.load_config_settings(nixos_dir).get("hm_dir", "home")
                          .strip() or "home")
                is_hm = config_manager.below(rel, hm_dir) is not None
                stamp = "hm" if is_hm else (_classify_filename(target.name) or "nd")
                updated = _set_panel_mode(_set_type_in_content(base, stamp), mode)
            else:
                updated = _set_panel_mode(base, mode)

            # Recompute hash so change-detection stays consistent
            ftype = _get_nico_type(updated)
            if ftype:
                updated = _set_type_in_content(updated, ftype)

            # Text from the editor replaces what is on disk: that state must be
            # secured first, as for every other overwrite. The commit after the
            # write used to be the only backup and its failure went unnoticed
            # (Codex re-check 2026-11-20, finding 2).
            if content is not None and content != current:
                try:
                    git_manager.backup_before_write(
                        nixos_dir, [rel], label=f"NiCo: backup before switching {rel}")
                except git_manager.BackupError as exc:
                    return jsonify({"error": "ERR_RESTRUCTURE_BACKUP", "detail": str(exc)}), 500

            try:
                atomic.write_text(target, updated)
            except OSError:
                return jsonify({"error": "ERR_FILE_WRITE"}), 500

            return jsonify({"ok": True, "mode": mode,
                            **_checkpoint_after_write(nixos_dir, push=False)})
        except Exception as exc:
            return jsonify({"error": f"ERR_INTERNAL: {exc}"}), 500

