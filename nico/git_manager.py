"""
Git integration for NiCo – Layer 1: local repository.

Layer 1 (this file): init local repo, auto-commit after every write.
Layer 2 (future, Admin-Bereich): optional GitHub/remote push.

All git commands use subprocess with explicit argument lists – never shell=True
with variable content to prevent shell injection.
"""

import os
import subprocess
from datetime import datetime
from pathlib import Path

from . import configfiles
from . import atomic

# SSH-Optionen für alle Remote-Operationen: kein interaktiver Prompt,
# neuer Host-Key wird automatisch akzeptiert, Verbindungs-Timeout 10s.
# git is translated, and NiCo reads its output. Without a fixed language every
# text comparison in this module depends on the user's locale - and every one
# of them is written in English. Measured on nix-desktop (LANG=de_DE.UTF-8)
# on 2026-11-01: git answers "Fehler: Fehler beim Versenden einiger
# Referenzen", so classify_push_error() below matched nothing and returned
# UNKNOWN for every push failure - no SSH key, file too large, not
# fast-forward, authentication failed, all of them indistinguishable. The one
# German variant someone had bolted onto a single comparison was the symptom;
# this is the cause. (The literal German phrase is deliberately not quoted
# anywhere in this file: test_git_states.py greps for it as a tripwire.)
#
# C instead of en_US: always available, no locale archive needed, and it is
# what git's own test suite uses. The output also travels into error messages
# the user may paste into a bug report, where English is the more useful of
# the two.
_GIT_LANG = {"LC_ALL": "C", "LANG": "C", "LC_MESSAGES": "C"}


def _identity_env() -> dict:
    """Author and committer of every commit NiCo makes: user@hostname.

    So a checkpoint shows which machine it came from, and the start guard can
    say so (decided 2026-11-21). Passed per git call, not written into
    .git/config (T19, Martin 2026-12-06): written there it applied to the
    user's own terminal commits too and overwrote a name and e-mail set on
    purpose for this repository on every save. Older NiCo versions wrote it;
    such an entry stays as it is - it cannot be told from one set by hand.
    """
    import socket
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or "nico"
    host = socket.gethostname() or "localhost"
    email = f"{user}@{host}"
    return {"GIT_AUTHOR_NAME": user, "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": user, "GIT_COMMITTER_EMAIL": email}


_BASE_ENV = {**os.environ, **_GIT_LANG, **_identity_env()}

_SSH_ENV = {
    **_BASE_ENV,
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10",
}

# Standard entries for .gitignore – NiCo-generated files that must not be committed.
GITIGNORE_ENTRIES = [
    "nixos-rebuild.log",
    "nixos-config-*.zip",
    "vergleich.zip",
    "result",
    "result-*",
    "*.bak",
    ".stfolder",
]

# Root-level files that belong to the config besides *.nix. Everything else
# is a "foreign file": the foreign-file guard asks before committing it.
CONFIG_FILE_NAMES = frozenset({"flake.lock", "config.json", ".gitignore"})

# Messages that double as error codes. These used to be 20 copies of a German
# sentence returned as plain text – it never passed through t(), so an English
# user read German. The frontend sends every message through tErr(), which
# translates anything starting with ERR_ and shows the rest verbatim.
ERR_NO_GIT_REPO = "ERR_NO_GIT_REPO"
ERR_NO_REMOTE   = "ERR_NO_REMOTE"
# Codes instead of German sentences: these messages travel straight into the
# interface, where tErr() turns a code into the user's language and passes
# anything else through unchanged. Five German sentences were left here when
# the twenty no-repository messages were converted on 2026-10-24 - they do not
# read like translatable text, which is exactly why they were missed. Added
# 2026-11-01. The literal German sentence is deliberately not quoted here:
# test_git_states.py greps this file for it as a tripwire.
ERR_BAD_REMOTE_BRANCH    = "ERR_BAD_REMOTE_BRANCH"
# A failed git call, with the command as a parameter. One code covers the
# eighteen "<something> failed" sites: the sentence carried no information the
# user did not already have from git's own output, and keeping eighteen
# separate translations of "failed" would be work without a reader.
ERR_GIT_FAILED           = "ERR_GIT_FAILED"
ERR_INSIDE_OTHER_REPO    = "ERR_INSIDE_OTHER_REPO"
ERR_GIT_FAILED_OUT       = "ERR_GIT_FAILED_OUT"
ERR_REMOTE_BRANCHES      = "ERR_REMOTE_BRANCHES"
ERR_UPSTREAM_SET_FAILED  = "ERR_UPSTREAM_SET_FAILED"
ERR_LOCAL_BRANCH_UNKNOWN = "ERR_LOCAL_BRANCH_UNKNOWN"
ERR_NOT_BACKUP_BRANCH    = "ERR_NOT_BACKUP_BRANCH"
ERR_NO_UPSTREAM          = "ERR_NO_UPSTREAM"
ERR_GIT_MERGE_OVERLAP    = "ERR_GIT_MERGE_OVERLAP"
ERR_GIT_MERGE_DIRTY      = "ERR_GIT_MERGE_DIRTY"
ERR_GIT_MERGE_FAILED     = "ERR_GIT_MERGE_FAILED"
ERR_NOTHING_RESTORED     = "ERR_NOTHING_RESTORED"
ERR_PARTIALLY_RESTORED   = "ERR_PARTIALLY_RESTORED"
ERR_ROLLBACK_SKIPPED     = "ERR_ROLLBACK_SKIPPED"
ERR_ROLLBACK_UNSAVED     = "ERR_ROLLBACK_UNSAVED"
ERR_ROLLBACK_UNDONE      = "ERR_ROLLBACK_UNDONE"
ERR_INDEX_MARKED         = "ERR_INDEX_MARKED"
ERR_CHECKPOINT_INCOMPLETE = "ERR_CHECKPOINT_INCOMPLETE"
ERR_TOO_BIG_FOR_GIT      = "ERR_TOO_BIG_FOR_GIT"
ERR_BLOB_TOO_BIG_TO_PUSH = "ERR_BLOB_TOO_BIG_TO_PUSH"

# Unit separator. A code plus its data in one string, because that is the
# channel these functions already have - they return (ok, message, …) and the
# routes put the message into JSON. tErr() in the interface splits on it again
# and fills the placeholders of the translation.
#
# \x1f and not a tab or a colon: it occurs in neither a file name nor git's
# output, so nothing can be mistaken for a separator.
_P_SEP = "\x1f"


def _err(code: str, *params) -> str:
    """An error code carrying its data, to be split again in the interface."""
    return _P_SEP.join([code, *(str(p) for p in params)])
ERR_BLOB_PUBLISHED       = "ERR_BLOB_PUBLISHED"
ERR_PUBLISH_UNKNOWN      = "ERR_PUBLISH_UNKNOWN"
ERR_BRANCH_DELETE_FAILED = "ERR_BRANCH_DELETE_FAILED"
ERR_BAD_COMMIT_HASH      = "ERR_BAD_COMMIT_HASH"
ERR_COMMIT_NOT_FOUND     = "ERR_COMMIT_NOT_FOUND"


def is_config_file(relpath: str) -> bool:
    """True if relpath is part of the NixOS config (never treated as foreign)."""
    return Path(relpath).suffix == ".nix" or relpath in CONFIG_FILE_NAMES


def foreign_guard_enabled(nixos_dir: str) -> bool:
    """Whether the foreign-file guard (ask before committing non-config files) is on."""
    from . import config_manager
    return bool(config_manager.load_config_settings(nixos_dir).get("git_foreign_guard", True))


# Every path git prints is parsed here, so it has to arrive as it is on disk.
# With core.quotePath on - the default - git escapes anything outside ASCII and
# wraps it in quotes: "drucker-b\303\274ro.nix". Read literally, such a name
# matches no file, and three things went wrong at once: a new config file with
# an umlaut was never staged (auto_commit then reported success and an empty
# skip list), the 50 MB guard did not see an oversized file and let its blob
# into the commit, and a rollback left exactly those files on the newer state
# while everything else went back - the mixed working tree this module takes
# care to avoid everywhere else.
_PATHS_VERBATIM = ["-c", "core.quotePath=false"]


def _run(args: list[str], cwd: str, timeout: int = 10, remote: bool = False,
         input: str | None = None) -> tuple[int, str]:
    """Run a git command. Returns (returncode, combined stdout+stderr).
    Returns (127, 'git not found') if git is not installed.
    Pass remote=True for commands that involve network access."""
    try:
        result = subprocess.run(
            ["git"] + _PATHS_VERBATIM + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_SSH_ENV if remote else _BASE_ENV,
            input=input,
        )
        return result.returncode, (result.stdout + result.stderr).strip()
    except FileNotFoundError:
        return 127, "git not found"
    except subprocess.TimeoutExpired:
        # Marked so callers can tell a timeout from a real git error: the two
        # need different advice ("wait / check the upload" vs. "fix the repo").
        # Tool output, so English like git's own lines; the interface shows
        # its translated advice for the TIMEOUT class next to it.
        return 1, f"__TIMEOUT__ git {args[0]} timed out after {timeout}s"
    except Exception as e:
        return 1, str(e)


def _run_paths(args: list[str], cwd: str) -> tuple[int, list[str]]:
    """Run a git command that prints a path list, NUL-separated.

    `-z` is the only form git never escapes: with it a name keeps its bytes
    whatever it contains, so nothing has to be unquoted afterwards. The
    alternative - reading the normal output and undoing the escaping - has to
    get tab, newline, backslash and quote right to be correct, and the cost of
    getting it wrong is silent: the path matches no file, git stages nothing,
    and the caller reports success for a file it never touched.

    Returns (returncode, paths). An empty list on error - callers bail on rc.
    """
    rc, out = _run(args + ["-z"], cwd=cwd)
    if rc != 0:
        return rc, []
    return rc, [p for p in out.split("\0") if p]


def is_git_repo(nixos_dir: str) -> bool:
    """Return True if nixos_dir is the root of its own git repository."""
    rc, out = _run(["rev-parse", "--show-toplevel"], cwd=nixos_dir)
    if rc != 0:
        return False
    return Path(out.strip()).resolve() == Path(nixos_dir).resolve()


def inside_other_repo(nixos_dir: str) -> str:
    """Root of the repository nixos_dir lies in as a subdirectory, '' if none.

    A config kept inside a larger repository (dotfiles) is not "no repository":
    `git init` there creates a nested one, and the outer repository then sees
    the config as an untracked directory it can no longer take in
    (revision 2026-11-10, B41).
    """
    rc, out = _run(["rev-parse", "--show-toplevel"], cwd=nixos_dir)
    if rc != 0 or not out.strip():
        return ""
    top = Path(out.strip()).resolve()
    return "" if top == Path(nixos_dir).resolve() else str(top)


def _get_primary_remote_name(nixos_dir: str) -> str:
    """Return the configured primary remote name, preferring the upstream remote, then origin."""
    rc, current_branch = _run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=nixos_dir)
    if rc == 0 and current_branch.strip() and current_branch.strip() != "HEAD":
        branch = current_branch.strip()
        rc, branch_remote = _run(["config", "--get", f"branch.{branch}.remote"], cwd=nixos_dir)
        if rc == 0 and branch_remote.strip():
            return branch_remote.strip()

    rc, remotes = _run(["remote"], cwd=nixos_dir)
    remote_names = [line.strip() for line in remotes.splitlines() if line.strip()]
    if "origin" in remote_names:
        return "origin"
    return remote_names[0] if remote_names else ""


def create_gitignore(nixos_dir: str) -> tuple[bool, str]:
    """Add missing GITIGNORE_ENTRIES to .gitignore (creates file if absent)."""
    path = Path(nixos_dir) / ".gitignore"
    existing_lines = configfiles.read_text(path).splitlines() if path.exists() else []
    existing = {l.strip() for l in existing_lines if l.strip() and not l.startswith("#")}
    missing = [e for e in GITIGNORE_ENTRIES if e not in existing]
    if not missing:
        return True, ""
    content = "\n".join(existing_lines)
    if content and not content.endswith("\n"):
        content += "\n"
    if not content:
        content = "# NiCo\n"
    content += "\n".join(missing) + "\n"
    try:
        atomic.write_text(path, content)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def read_gitignore(nixos_dir: str) -> tuple[bool, str]:
    """Return (exists, content) for .gitignore."""
    path = Path(nixos_dir) / ".gitignore"
    if not path.exists():
        return False, ""
    return True, configfiles.read_text(path)


def write_gitignore(nixos_dir: str, content: str) -> tuple[bool, str]:
    """Overwrite .gitignore with the given content."""
    try:
        atomic.write_text(Path(nixos_dir) / ".gitignore", content)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def list_tracked_files(nixos_dir: str) -> list[str]:
    """Return all files currently tracked by git."""
    if not is_git_repo(nixos_dir):
        return []
    rc, files = _run_paths(["ls-files"], cwd=nixos_dir)
    return files if rc == 0 else []


def init_repo(nixos_dir: str) -> tuple[bool, str]:
    """
    Initialize a git repository in nixos_dir and create an initial commit
    of all existing files.
    Returns (success, message).
    """
    outer = inside_other_repo(nixos_dir)
    if outer:
        return False, _err(ERR_INSIDE_OTHER_REPO, outer)
    rc, out = _run(["init"], cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED_OUT, "git init", out)

    create_gitignore(nixos_dir)  # ensure .gitignore exists before first commit

    # The same staging as every later checkpoint: with the foreign-file guard
    # on, only config files go in. A plain `git add -A` here took private
    # files into the very first checkpoint, before the foreign-file dialog
    # could ever ask, and from there to the remote on the first push
    # (revision 2026-12-19, finding 01). It also keeps the size limit
    # (incident 2026-09-12; revision 2026-11-10, B46).
    try:
        _stage_for_commit(nixos_dir, strict=True)
    except StageError as exc:
        return False, str(exc)
    rc, out = _run(["commit", "-m", "NiCo: repository initialised"], cwd=nixos_dir)
    if rc != 0 and "nothing to commit" not in out:
        return False, _err(ERR_GIT_FAILED_OUT, "git commit", out)

    # The interface shows git.initSuccess, not this string - silent like
    # the other successful paths in this module.
    return True, ""


def list_untracked_foreign(nixos_dir: str) -> list[str]:
    """Untracked, not-ignored files that are not part of the config
    (the candidates for the foreign-file dialog)."""
    if not is_git_repo(nixos_dir):
        return []
    rc, entries = _run_paths(["status", "--porcelain", "-uall"], cwd=nixos_dir)
    if rc != 0:
        return []
    files = []
    for entry in entries:
        if not entry.startswith("??"):
            continue
        # This list is the allowlist for "add" and "gitignore" below, so an
        # escaped name would be offered, accepted and then quietly match no
        # file at all.
        path = entry[2:].lstrip()
        if path and not is_config_file(path):
            files.append(path)
    return sorted(files)


def list_tracked_foreign(nixos_dir: str, keep: list[str] | None = None) -> list[str]:
    """Tracked files that are not part of the config, minus the user's keep list."""
    keep_set = set(keep or [])
    return sorted(f for f in list_tracked_files(nixos_dir)
                  if not is_config_file(f) and f not in keep_set)


# Nothing in a NixOS config legitimately reaches this size, while git history is
# effectively permanent: a committed blob can only be removed by rewriting every
# commit that references it. GitHub rejects anything above 100 MB outright, so a
# single oversized file can block every further push (incident 2026-09-12: a
# 2.1 GB nixos-rebuild.log). Staging therefore refuses such files everywhere.
MAX_STAGE_BYTES = 50 * 1024 * 1024

# Hosters refuse single files above this size (GitHub: 100 MB, hard limit in the
# pre-receive hook). Checked before pushing so the user is not left waiting for
# an upload that is certain to be rejected.
REMOTE_BLOB_LIMIT = 100 * 1024 * 1024

# Push and pull can move a lot of data over a slow uplink. The old 30 s aborted
# such transfers midway and the timeout was then reported as a network problem,
# which sent the user looking in the wrong place (incident 2026-09-12).
REMOTE_TRANSFER_TIMEOUT = 600


def oversized_files(nixos_dir: str, paths: list[str]) -> list[str]:
    """Of the given repo-relative paths, those above MAX_STAGE_BYTES."""
    out = []
    for rel in paths:
        p = Path(nixos_dir) / rel
        try:
            if p.is_file() and not p.is_symlink() and p.stat().st_size > MAX_STAGE_BYTES:
                out.append(rel)
        except OSError:
            continue
    return out


def _unstage_oversized(nixos_dir: str) -> list[str]:
    """Drop files above the size limit from the index again.

    Runs after staging so it catches every path, no matter which of the staging
    branches added it. A tracked file keeps its previous committed version, a
    new one simply stays untracked. Returns what was skipped.
    """
    rc, staged = _run_paths(["diff", "--cached", "--name-only", "--diff-filter=ACMR"],
                            cwd=nixos_dir)
    if rc != 0:
        return []
    skipped = oversized_files(nixos_dir, staged)
    for rel in skipped:
        # Already committed once: restore the index entry to the last committed
        # version, so the file stays tracked and only the new content is left
        # out. Otherwise (new file, or a repo without any commit yet) drop the
        # entry entirely – it goes back to being untracked.
        rc, _ = _run(["cat-file", "-e", f"HEAD:{rel}"], cwd=nixos_dir)
        if rc == 0:
            _run(["restore", "--staged", "--", rel], cwd=nixos_dir)
        else:
            _run(["rm", "--cached", "--force", "--quiet", "--", rel], cwd=nixos_dir)
    return skipped


class StageError(Exception):
    """A git step of the staging failed (strict mode)."""


def _stage_for_commit(nixos_dir: str, strict: bool = False) -> list[str]:
    """Stage changes for a NiCo commit.

    With the foreign-file guard on, untracked non-config files are left alone –
    the user decides about them in the foreign-file dialog. Everything tracked
    plus new config files is staged. Guard off = plain `git add -A`.

    strict: raise StageError when a git step fails. The rebuild paths need
    it – a flake built from a half-staged index is not what is on disk, and
    stage_all reported success after a failed git (Codex re-check 2026-11-20).

    Returns the files that were left out for being oversized."""
    def step(args):
        rc, out = _run(args, cwd=nixos_dir)
        if rc != 0 and strict:
            raise StageError(_err(ERR_GIT_FAILED_OUT, "git " + " ".join(args[:2]), out))

    if not foreign_guard_enabled(nixos_dir):
        step(["add", "-A"])
        skipped = _unstage_oversized(nixos_dir)
        remember_index(nixos_dir)
        return skipped
    step(["add", "-u"])
    # -z entries are "XY <path>" without a line break; a rename adds a second
    # chunk holding the old path, which cannot start with "??" and is skipped.
    rc, entries = _run_paths(["status", "--porcelain", "-uall"], cwd=nixos_dir)
    if rc != 0:
        if strict:
            raise StageError(_err(ERR_GIT_FAILED_OUT, "git status", ""))
        return _unstage_oversized(nixos_dir)
    for entry in entries:
        if not entry.startswith("??"):
            continue
        path = entry[2:].lstrip()
        if path and is_config_file(path):
            step(["add", "--", path])
    skipped = _unstage_oversized(nixos_dir)
    remember_index(nixos_dir)
    return skipped


# ── Changes marked for the next commit by someone else ──────────────────────
# NiCo stages everything before a flake build (Nix only sees what git knows)
# and before each checkpoint. A selection made in a terminal - `git add -p`,
# part of a file marked for the next commit - was replaced without a word
# (revision 2026-12-19, finding 11). Telling such a selection from NiCo's
# own staging needs a memory: after every staging of its own NiCo keeps the
# index's tree id (`git write-tree`) in ~/.cache/nico/. An index that is
# neither that nor the last commit was marked by someone else. The id says
# nothing about the content (decision Martin, 2026-12-19).

def _index_mark_file(nixos_dir: str) -> Path:
    import hashlib
    from . import config_manager
    key = hashlib.sha256(str(Path(nixos_dir).resolve()).encode()).hexdigest()[:16]
    return config_manager._xdg_cache_home() / "nico" / f"index-{key}"


def _tree_of_index(nixos_dir: str) -> "str | None":
    rc, out = _run(["write-tree"], cwd=nixos_dir)
    return out.strip() if rc == 0 and out.strip() else None


def remember_index(nixos_dir: str) -> None:
    """Note the index as NiCo's own (after NiCo staged, or the user said
    "go on"). Best effort: without the note the next check asks once more."""
    tree = _tree_of_index(nixos_dir)
    if not tree:
        return
    f = _index_mark_file(nixos_dir)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_text(f, tree + "\n")
    except OSError:
        pass


def _note_skipped(files: list[str], pushed: bool = False) -> None:
    """Files left out of a checkpoint for their size, for the page (server.py,
    header X-NiCo-Checkpoint-Skipped): named for every way of making a
    checkpoint - form, text mode, rebuild monitor, manual button."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            g.nico_checkpoint_skipped = list(files)
            if pushed:
                g.nico_checkpoint_skipped_pushed = True
    except ImportError:
        pass


def _note_index_marked() -> None:
    """Tell the page (server.py, header X-NiCo-Index-Marked): one question
    for every action that ran into the selection, whichever route it was."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            g.nico_index_marked = True
    except ImportError:
        pass


def index_marked_outside(nixos_dir: str) -> bool:
    """True when the index holds a selection NiCo did not make."""
    if not is_git_repo(nixos_dir):
        return False
    tree = _tree_of_index(nixos_dir)
    if not tree:
        return False          # an unfinished merge: not this question
    rc, head = _run(["rev-parse", "-q", "--verify", "HEAD^{tree}"], cwd=nixos_dir)
    head = head.strip() if rc == 0 else ""
    # No commit yet: an empty index is nobody's selection.
    if tree == (head or "4b825dc642cb6eb9a060e54bf8d69288fbee4904"):
        return False
    mark_file = _index_mark_file(nixos_dir)
    if not mark_file.exists():
        # No note at all: the first start after the update that brought this
        # check (an older NiCo staged without keeping a note), or an emptied
        # cache. Asking here was a false alarm in the middle of an ordinary
        # checkpoint (VM test 2026-12-20). The index is taken as NiCo's own;
        # a selection made in a terminal at exactly this moment is the price.
        remember_index(nixos_dir)
        return False
    try:
        mark = mark_file.read_text(encoding="utf-8").strip()  # outside-config
    except OSError:
        mark = ""
    return tree != mark


def stage_all(nixos_dir: str, on_marked: str = "refuse") -> tuple[bool, str]:
    """Stage current files in nixos_dir for rebuild flows – the one routine
    for the monitor, the terminal script, the dry run and the precheck.
    Respects the foreign-file guard and the size limit (_stage_for_commit).

    (True, "") staged · (False, ERR_NO_GIT_REPO) nothing to stage · (False,
    error) a git step failed: the caller must stop before calling nix.

    A selection made outside NiCo (index_marked_outside, finding 11) is not
    replaced: on_marked="refuse" answers ERR_INDEX_MARKED - the page asked
    before (/api/git/index-check) and noted a "go on" -, "skip" leaves the
    index alone and reports success (the option list in the background)."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    if index_marked_outside(nixos_dir):
        if on_marked == "skip":
            return True, ""
        _note_index_marked()
        return False, ERR_INDEX_MARKED
    try:
        _stage_for_commit(nixos_dir, strict=True)
    except StageError as exc:
        return False, str(exc)
    return True, ""


def auto_commit(nixos_dir: str, label: str = "") -> tuple[bool, str, list[str]]:
    """
    Stage all changes and create a commit.
    label: optional user-provided name shown in the git log (the "Sicherungspunkt" label).
    Returns (success, message, skipped) – skipped lists files left out for
    being oversized, so callers can tell the user instead of silently
    committing less than they asked for.
    """
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, []

    # A selection marked outside NiCo is not swallowed into a checkpoint
    # (finding 11): the checkpoint is refused, the reason reaches the user
    # (core.checkpoint_after_write), the selection stays as it is.
    if index_marked_outside(nixos_dir):
        _note_index_marked()
        return False, ERR_INDEX_MARKED, []

    # Strict: a failed git step is a failed checkpoint. It used to be
    # swallowed, and a failed `git status` read as "nothing to commit" -
    # the form then reported the old checkpoint as "unchanged" and the
    # upload went ahead (revision 2026-12-19, finding 02).
    try:
        skipped = _stage_for_commit(nixos_dir, strict=True)
    except StageError as exc:
        return False, str(exc), []
    if skipped:
        _note_skipped(skipped)

    # Check if there's actually something to commit. -uno: undecided foreign
    # files are untracked by design and must not trigger (or fail) a commit.
    rc, status = _run(["status", "--porcelain", "-uno"], cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED_OUT, "git status", status), skipped
    if not status:
        return True, "", skipped  # Nothing changed – silent success

    # Commit labels are English (decision Martin, 2026-11-01). They are not
    # interface text: they land permanently in the user's repository, visible
    # in `git log`, on a hosting site, and in NiCo's own checkpoint list.
    # Translating them to the UI language would make two machines with
    # different languages write a mixed-language history into one repository
    # and break `git log --grep` across them - the same reason the section
    # names in the .nix files are English (2026-10-18). Nothing in NiCo
    # matches on these texts, so the change breaks nothing; only branch names
    # (`nico-backup-*`) are matched on.
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    if label and label.strip():
        msg = f"{label.strip()} ({ts})"
    else:
        msg = f"NiCo: configuration written ({ts})"

    rc, out = _run(["commit", "-m", msg], cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED_OUT, "git commit", out), skipped

    return True, msg, skipped


NICO_OWN_FILES = ("config.json", ".gitignore")


def commit_nico_files(nixos_dir: str) -> tuple[bool, str]:
    """Commit config.json and .gitignore after NiCo itself wrote them.

    Both are written by dialogs (hygiene: complete .gitignore; foreign files:
    keep/exclude; settings) that do not make a checkpoint. Left uncommitted
    they made the start guard report "dirty" on the next load:
      - a new, untracked file: "discard" (git reset --hard) cannot remove it,
        the dialog came back after every reload (Martin, 2026-12-24, other
        config);
      - a change to the tracked file (Martin, 2026-12-25: foreign files kept,
        git_keep_files in config.json): "discard" would drop what the user
        just chose, and the foreign-file question would come back.
    So both are committed right away, new or changed.

    Only these two files. `commit --only` leaves anything else marked for the
    next commit where it is. Skipped without a first commit (init_repo makes
    it) and when the index holds a selection made outside NiCo (finding 11)."""
    if not is_git_repo(nixos_dir):
        return True, ""
    rc, _ = _run(["rev-parse", "-q", "--verify", "HEAD"], cwd=nixos_dir)
    if rc != 0:
        return True, ""
    rc, untracked = _run_paths(["ls-files", "--others", "--exclude-standard", "--"]
                               + list(NICO_OWN_FILES), cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED, "git ls-files")
    rc, changed = _run_paths(["diff", "--name-only", "HEAD", "--"]
                             + list(NICO_OWN_FILES), cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED, "git diff")
    new = [f for f in NICO_OWN_FILES if f in untracked]
    upd = [f for f in NICO_OWN_FILES if f in changed and f not in new]
    if not new and not upd:
        return True, ""
    if index_marked_outside(nixos_dir):
        return True, ""
    if new:
        rc, out = _run(["add", "--"] + new, cwd=nixos_dir)
        if rc != 0:
            return False, _err(ERR_GIT_FAILED_OUT, "git add", out)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    what = ", ".join([f"{f} added" for f in new] + [f"{f} updated" for f in upd])
    rc, out = _run(["commit", "-m", f"NiCo: {what} ({ts})",
                    "--only", "--"] + new + upd, cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED_OUT, "git commit", out)
    remember_index(nixos_dir)
    return True, ""


class BackupError(Exception):
    """The state before a write could not be secured; nothing may be written."""


def _blob_bytes(nixos_dir: str, ref: str, rel: str) -> "bytes | None":
    """The file as commit `ref` holds it, byte for byte; None if absent."""
    try:
        r = subprocess.run(["git"] + _PATHS_VERBATIM + ["show", f"{ref}:./{rel}"],
                           cwd=nixos_dir, capture_output=True, timeout=10, env=_BASE_ENV)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _head_bytes(nixos_dir: str, rel: str) -> "bytes | None":
    """The file as the last commit holds it, byte for byte; None if absent."""
    try:
        r = subprocess.run(["git"] + _PATHS_VERBATIM + ["show", f"HEAD:./{rel}"],
                           cwd=nixos_dir, capture_output=True, timeout=10, env=_BASE_ENV)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def differs_from_head(nixos_dir: str, rel: str) -> bool:
    """True when `rel` is a regular file whose bytes differ from the last commit.

    False without a repository, without the file in HEAD, and for a link: a
    file linked in from outside the config is never NiCo's to touch
    (vorgaben.txt, decision 2026-11-26).
    """
    if not is_git_repo(nixos_dir):
        return False
    p = Path(nixos_dir) / rel
    if p.is_symlink() or not p.is_file():
        return False
    head = _head_bytes(nixos_dir, rel)
    if head is None:
        return False
    try:
        return configfiles.read_bytes(p) != head
    except OSError:
        return False


def restore_from_head(nixos_dir: str, rel: str) -> tuple[bool, str]:
    """Take one file back from the last commit, worktree and index; no commit.

    Used for flake.lock after a failed rebuild with `nix flake update`
    (2026-12-04): only this file, the user's other unbuilt changes stay.
    Nothing to do (already equal, a link, not in HEAD) counts as success, so
    a second click after a reload is harmless.
    """
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    if not differs_from_head(nixos_dir, rel):
        return True, ""
    # The checkout also resets the file's index entry, so the index no longer
    # matches NiCo's note - the next action would ask about a selection
    # "made outside". Renew the note, but only when the index was NiCo's own
    # before: a real outside selection must stay recognisable.
    was_own = not index_marked_outside(nixos_dir)
    rc, out = _run(["checkout", "HEAD", "--", rel], cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED_OUT, f"git checkout HEAD -- {rel}", out)
    if was_own:
        remember_index(nixos_dir)
    return True, ""


def backup_before_write(nixos_dir: str, rels: list[str], label: str) -> "tuple[str, str]":
    """Secure the current state of `rels` before NiCo overwrites them.

    Returns ("git", message) when the last commit holds every file exactly as
    it is on disk, ("zip", file name) otherwise. Raises BackupError when
    neither can be made – the caller must then not write.

    A successful auto_commit alone proved nothing: "nothing to commit" is a
    success too, and a file git ignores, has never seen or leaves out for
    its size is in no commit at all (revision 2026-11-18, finding 2). So the
    commit is checked against the disk, and a ZIP – which takes every
    visible file – covers what git did not. A commit that fails outright
    (broken repository, locked index) stops here: the user expects a
    checkpoint, and a silent ZIP instead would hide that git is not working.
    """
    from . import importer
    root = Path(nixos_dir)
    if is_git_repo(nixos_dir):
        ok, msg, _skipped = auto_commit(nixos_dir, label=label)
        if not ok:
            raise BackupError(msg)
        held = True
        for rel in rels:
            path = root / rel
            if path.is_file() and _head_bytes(nixos_dir, rel) != configfiles.read_bytes(path):
                held = False
                break
        if held:
            return "git", msg
    try:
        return "zip", importer.backup_to_zip(nixos_dir)
    except OSError as exc:
        raise BackupError(str(exc)) from exc


def _append_gitignore_entries(nixos_dir: str, entries: list[str]) -> None:
    """Append entries to .gitignore (created if missing), skipping duplicates."""
    path = Path(nixos_dir) / ".gitignore"
    existing_lines = configfiles.read_text(path).splitlines() if path.exists() else []
    existing = {l.strip() for l in existing_lines if l.strip() and not l.startswith("#")}
    add = [e for e in entries if e not in existing]
    if not add:
        return
    content = "\n".join(existing_lines)
    if content and not content.endswith("\n"):
        content += "\n"
    content += "\n".join(add) + "\n"
    atomic.write_text(path, content)


def include_foreign_files(nixos_dir: str, files: list[str]) -> tuple[bool, str]:
    """Stage the given untracked foreign files so the next commit includes them."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    # Refuse oversized files here rather than dropping them silently in
    # _stage_for_commit: this is the one place where the user actively asked
    # for the file to go into git, so they get a reason instead of nothing.
    too_big = oversized_files(nixos_dir, files)
    if too_big:
        limit_mb = MAX_STAGE_BYTES // (1024 * 1024)
        return False, _err(ERR_TOO_BIG_FOR_GIT, limit_mb, ", ".join(too_big))
    allowed = set(list_untracked_foreign(nixos_dir))
    for f in files:
        if f in allowed:
            _run(["add", "--", f], cwd=nixos_dir)
    remember_index(nixos_dir)   # NiCo's own staging (finding 11)
    return True, ""


def exclude_foreign_files(nixos_dir: str, files: list[str]) -> tuple[bool, str]:
    """Put the given untracked foreign files on .gitignore (created if missing)."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    allowed = set(list_untracked_foreign(nixos_dir))
    chosen  = [f for f in files if f in allowed]
    if chosen:
        _append_gitignore_entries(nixos_dir, chosen)
    return True, ""


def untrack_foreign_files(nixos_dir: str, files: list[str]) -> tuple[bool, str]:
    """Remove tracked foreign files from git (files stay on disk), put them on
    .gitignore and commit. Note: the files remain in the git history."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    allowed = set(list_tracked_foreign(nixos_dir))
    chosen  = [f for f in files if f in allowed]
    if not chosen:
        return True, ""
    rc, out = _run(["rm", "--cached", "--"] + chosen, cwd=nixos_dir)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git rm --cached")
    _append_gitignore_entries(nixos_dir, chosen)
    _run(["add", "--", ".gitignore"], cwd=nixos_dir)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    rc, out = _run(["commit", "-m", f"NiCo: foreign files removed from git ({ts})"], cwd=nixos_dir)
    if rc != 0:
        return False, _err(ERR_GIT_FAILED_OUT, "git commit", out)
    return True, ""


def delete_foreign_files(nixos_dir: str, files: list[str], tracked: bool) -> tuple[bool, list[str]]:
    """Delete foreign files the user marked "Löschen" in the foreign-file
    dialog (T19, Martin 2026-12-06). Returns (ok, deleted rel paths).

    Only names the dialog was offered: untracked foreign files (list_untracked_
    foreign) or, with tracked=True, tracked ones (list_tracked_foreign) – the
    lists are the allowlist, a name from the browser outside them is ignored.
    An untracked file is gone for good, which the dialog asks first; a tracked
    one leaves the index in a commit and stays in the history. A symlink is
    removed itself, never what it points at.
    """
    if not is_git_repo(nixos_dir):
        return False, []
    allowed = set(list_tracked_foreign(nixos_dir) if tracked else list_untracked_foreign(nixos_dir))
    chosen = sorted({f for f in files if f in allowed})
    if not chosen:
        return True, []
    root = Path(nixos_dir).resolve()
    if tracked:
        rc, out = _run(["rm", "-q", "--"] + chosen, cwd=nixos_dir)
        if rc != 0:
            return False, []
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        rc, out = _run(["commit", "-m", f"NiCo: foreign files deleted ({ts})"], cwd=nixos_dir)
        return rc == 0, chosen if rc == 0 else []
    deleted: list[str] = []
    for rel in chosen:
        p = root / rel
        try:
            # The directory it sits in must be inside the config; the entry
            # itself is not resolved, so a link is unlinked, not followed.
            p.parent.resolve().relative_to(root)
        except (OSError, ValueError):
            continue
        try:
            if p.is_symlink() or p.is_file():
                p.unlink()
                deleted.append(rel)
        except OSError:
            continue
    return True, deleted


def _remote_label(nixos_dir: str) -> tuple[str, str]:
    """(upstream branch, remote url) for display, empty strings if unknown."""
    rc, upstream = _run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], cwd=nixos_dir)
    branch = upstream.strip() if rc == 0 else ""
    name   = _get_primary_remote_name(nixos_dir)
    rc, url = _run(["remote", "get-url", name], cwd=nixos_dir) if name else (1, "")
    return branch, (url.strip() if rc == 0 else "")


def push_info(nixos_dir: str) -> dict:
    """What a push would transfer right now – must be called before pushing.

    Afterwards the commits are no longer "ahead" and there would be nothing
    left to report, which is why a push used to say nothing but "done".
    """
    branch, url = _remote_label(nixos_dir)
    commits = _get_commit_list(nixos_dir, "@{u}..HEAD", limit=20) if branch else []
    return {"remote": branch, "url": url, "commits": commits}


def pull_info(nixos_dir: str, before: str) -> dict:
    """What a pull brought in, compared to the commit we were on before."""
    branch, url = _remote_label(nixos_dir)
    rc, head = _run(["rev-parse", "HEAD"], cwd=nixos_dir)
    after = head.strip() if rc == 0 else ""
    if not before or not after or before == after:
        return {"remote": branch, "url": url, "commits": [], "files": []}
    commits = _get_commit_list(nixos_dir, f"{before}..{after}", limit=20)
    rc, out = _run(["diff", "--name-only", before, after], cwd=nixos_dir)
    files = [f.strip() for f in out.splitlines() if f.strip()] if rc == 0 else []
    return {"remote": branch, "url": url, "commits": commits, "files": files}


def git_pull(nixos_dir: str) -> tuple[bool, str, dict]:
    """
    Bring the remote's checkpoints in ("Holen").
    Returns (success, output_message, info) – info describes what came in.

    No longer a plain `git pull` (Martin, 2026-12-26): when both sides have
    new checkpoints, git refuses that without a configured pull strategy,
    and NiCo had no way out but to throw one side away. Now it fetches and
    joins the two as merge_with_remote does - a fast-forward when only the
    remote moved, the local checkpoints on top of the remote's otherwise.
    """
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, {}
    remote_name = _get_primary_remote_name(nixos_dir)
    if not remote_name:
        return False, ERR_NO_REMOTE, {}
    rc, out = _run(["fetch", "--quiet", remote_name], cwd=nixos_dir,
                   timeout=REMOTE_TRANSFER_TIMEOUT, remote=True)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git fetch"), {}
    ok, msg, info = merge_with_remote(nixos_dir)
    return ok, msg, info


def merge_overlap(nixos_dir: str, extra_local: list[str] | None = None) -> dict:
    """What each side changed since the two parted, from the last fetch.

    Returns {"ahead", "behind", "local", "remote", "both"}; "both" lists
    the files changed on both sides - there NiCo does not join anything by
    itself, a line-by-line merge of a .nix file can build and still be
    wrong. `extra_local` adds uncommitted paths that would become a local
    checkpoint first. Empty lists when git cannot tell (no upstream).
    """
    res = {"ahead": 0, "behind": 0, "local": [], "remote": [], "both": []}
    rc, counts = _run(["rev-list", "--left-right", "--count", "HEAD...@{u}"], cwd=nixos_dir)
    if rc != 0:
        return res
    try:
        res["ahead"], res["behind"] = (int(x) for x in counts.split()[:2])
    except ValueError:
        return res
    rc, base = _run(["merge-base", "HEAD", "@{u}"], cwd=nixos_dir)
    if rc != 0 or not base.strip():
        return res
    base = base.strip()
    rc, local = _run_paths(["diff", "--name-only", base, "HEAD"], cwd=nixos_dir)
    local = set(local if rc == 0 else []) | set(extra_local or [])
    rc, remote = _run_paths(["diff", "--name-only", base, "@{u}"], cwd=nixos_dir)
    remote = set(remote if rc == 0 else [])
    res.update(local=sorted(local), remote=sorted(remote), both=sorted(local & remote))
    return res


def merge_with_remote(nixos_dir: str) -> tuple[bool, str, dict]:
    """Join the local and the remote checkpoints, from the last fetch
    ("Zusammenführen", Martin 2026-12-26: a second machine had uploaded
    meanwhile, and NiCo offered only "throw away mine" or "overwrite theirs").

    Only the remote moved: fast-forward. Both moved: the local checkpoints
    are put on top of the remote's (`git rebase`), so the history stays one
    straight line, which the rest of NiCo expects (rollback, start guard).
    Refused without touching anything when a file changed on both sides
    (ERR_GIT_MERGE_OVERLAP, with the files) or tracked files have unsaved
    changes (ERR_GIT_MERGE_DIRTY). A rebase that still fails is aborted -
    the repository is exactly as before (ERR_GIT_MERGE_FAILED, git's words).
    Returns (success, message, info) - info like pull_info: what came in.
    """
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, {}
    rc, upstream = _run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
                        cwd=nixos_dir)
    if rc != 0 or not upstream.strip():
        return False, ERR_NO_UPSTREAM, {}
    rc, before = _run(["rev-parse", "HEAD"], cwd=nixos_dir)
    before = before.strip() if rc == 0 else ""
    ov = merge_overlap(nixos_dir)
    if ov["behind"] == 0:
        return True, "", pull_info(nixos_dir, before)
    if ov["ahead"] == 0:
        rc, out = _run(["merge", "--ff-only", "@{u}"], cwd=nixos_dir, timeout=60)
        if rc != 0:
            return False, _err(ERR_GIT_MERGE_FAILED, out), {}
        return True, out, pull_info(nixos_dir, before)
    if ov["both"]:
        return False, _err(ERR_GIT_MERGE_OVERLAP, ", ".join(ov["both"])), {}
    rc, status = _run(["status", "--porcelain", "--untracked-files=no"], cwd=nixos_dir)
    if rc != 0 or status.strip():
        return False, ERR_GIT_MERGE_DIRTY, {}
    # core.editor=true: never wait for an editor, whatever the user set.
    rc, out = _run(["-c", "core.editor=true", "rebase", "@{u}"], cwd=nixos_dir, timeout=120)
    if rc != 0:
        _run(["rebase", "--abort"], cwd=nixos_dir, timeout=60)
        return False, _err(ERR_GIT_MERGE_FAILED, out), {}
    return True, out, pull_info(nixos_dir, before)


def git_fetch_remote(nixos_dir: str) -> tuple[bool, str]:
    """Fetch the configured remote without changing local files."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    remote_name = _get_primary_remote_name(nixos_dir)
    if not remote_name:
        return False, ERR_NO_REMOTE
    rc, out = _run(["fetch", "--quiet", remote_name], cwd=nixos_dir, timeout=30, remote=True)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git fetch")
    return True, out


def list_remote_branches(nixos_dir: str) -> tuple[bool, list[str], str]:
    """List fetched remote branches below the configured remote."""
    if not is_git_repo(nixos_dir):
        return False, [], ERR_NO_GIT_REPO
    remote_name = _get_primary_remote_name(nixos_dir)
    if not remote_name:
        return False, [], ERR_NO_REMOTE
    rc, out = _run(["for-each-ref", "--format=%(refname:short)", f"refs/remotes/{remote_name}/*"], cwd=nixos_dir)
    if rc != 0:
        return False, [], out or ERR_REMOTE_BRANCHES
    branches = []
    for line in out.splitlines():
        branch = line.strip()
        if (
            not branch
            or branch == f"{remote_name}/HEAD"
            or branch == remote_name
            or not branch.startswith(f"{remote_name}/")
        ):
            continue
        branches.append(branch)
    return True, branches, ""


def set_upstream_branch(nixos_dir: str, remote_branch: str,
                        rename: bool = False) -> tuple[bool, str]:
    """Connect the current local branch to a <remote>/<branch> upstream.

    rename: first give the local branch the remote one's name (master →
    main), unless a local branch of that name exists. Pushing works either
    way (_PUSH); the same name keeps git in a terminal working too."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    rc, local_branch = _run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=nixos_dir)
    if rc != 0 or not local_branch or local_branch.strip() == "HEAD":
        return False, ERR_LOCAL_BRANCH_UNKNOWN
    local_branch = local_branch.strip()
    remote_branch = remote_branch.strip()
    remote_name = _get_primary_remote_name(nixos_dir)
    if not remote_name:
        return False, ERR_NO_REMOTE
    if not remote_branch.startswith(f"{remote_name}/"):
        return False, ERR_BAD_REMOTE_BRANCH
    short = remote_branch[len(remote_name) + 1:]
    if rename and short and short != local_branch:
        rc, _ = _run(["rev-parse", "--verify", "--quiet", f"refs/heads/{short}"], cwd=nixos_dir)
        if rc != 0:
            rc, out = _run(["branch", "-m", local_branch, short], cwd=nixos_dir)
            if rc != 0:
                return False, out or ERR_UPSTREAM_SET_FAILED
            local_branch = short
    rc, out = _run(["branch", "--set-upstream-to", remote_branch, local_branch], cwd=nixos_dir)
    if rc != 0:
        return False, out or ERR_UPSTREAM_SET_FAILED
    return True, ""


# Every push goes to the branch the local one is connected to. Git's default
# (push.default=simple) refuses when the names differ – a config restored
# from a ZIP starts on `master`, connected to `origin/main` – and suggests
# `git push origin HEAD`, which creates a second branch on the remote
# (Martin, VM 2026-12-22). With "upstream" the names do not matter.
_PUSH = ["-c", "push.default=upstream", "push"]


def classify_push_error(output: str) -> str:
    """Map raw git error output to a short error code."""
    o = output.lower()
    if '__timeout__' in o:
        return 'TIMEOUT'
    # GitHub's 100 MB limit, refused by the pre-receive hook. Worth its own code:
    # the fix is to get the file out of the history, not to retry the push.
    if 'gh001' in o or "exceeds github's file size limit" in o or 'large files detected' in o:
        return 'FILE_TOO_LARGE'
    # Before NO_KEY: GitHub ends both with "Could not read from remote
    # repository", so a wrong name used to read as a missing key. An email
    # address in place of the user name gives "not a valid repository name"
    # (Martin, VM 2026-12-22).
    if 'is not a valid repository name' in o:
        return 'BAD_REPO_NAME'
    if 'repository not found' in o or 'does not exist' in o:
        return 'NOT_FOUND'
    if 'permission denied (publickey)' in o or 'could not read from remote repository' in o:
        return 'NO_KEY'
    if ('permission to' in o and 'denied' in o) or 'access denied' in o:
        return 'NO_WRITE'
    if 'could not resolve' in o or 'connection refused' in o or 'timed out' in o or 'network is unreachable' in o:
        return 'NO_NETWORK'
    # --force-with-lease refused: the remote is no longer where NiCo last saw
    # it. Before the generic rejection - the line reads "[rejected] (stale info)".
    if 'stale info' in o:
        return 'REMOTE_CHANGED'
    if 'rejected' in o and ('non-fast-forward' in o or 'fetch first' in o):
        return 'NOT_FAST_FORWARD'
    if 'authentication failed' in o or 'invalid username or password' in o or 'bad credentials' in o:
        return 'AUTH_FAILED'
    return 'UNKNOWN'


def oversized_blobs_to_push(nixos_dir: str) -> list[tuple[str, int]]:
    """Files above REMOTE_BLOB_LIMIT in commits the remote does not have yet.

    Looks at the objects themselves, not the working tree: the file causing the
    trouble is usually long deleted while the blob lives on in the history.
    Returns [(path, size_in_bytes)]; empty when the check could not run.
    """
    rc, upstream = _run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], cwd=nixos_dir)
    rev_range = f"{upstream.strip()}..HEAD" if rc == 0 and upstream.strip() else "HEAD"
    rc, out = _run(["rev-list", "--objects", rev_range], cwd=nixos_dir, timeout=20)
    if rc != 0 or not out.strip():
        return []
    entries = {}
    for line in out.splitlines():
        sha, _, path = line.partition(" ")
        if path.strip():
            entries[sha] = path.strip()
    if not entries:
        return []
    rc, sizes = _run(["cat-file", "--batch-check=%(objecttype) %(objectsize) %(objectname)"],
                     cwd=nixos_dir, timeout=20, input="\n".join(entries) + "\n")
    if rc != 0:
        return []
    found = {}
    for line in sizes.splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[0] != "blob":
            continue
        size = int(parts[1])
        if size > REMOTE_BLOB_LIMIT:
            path = entries.get(parts[2], parts[2])
            found[path] = max(found.get(path, 0), size)
    return sorted(found.items(), key=lambda kv: -kv[1])


def _published_base(nixos_dir: str) -> str | None:
    """Newest commit the remote already has (empty if nothing was ever pushed,
    None if that cannot be told).

    Everything after it is local-only and may be rewritten; everything up to
    and including it is published and must not be touched.

    Without an upstream (pushed by hand without -u) the whole history used
    to count as local, published or not, and the clean-up rewrote it
    (revision 2026-11-25, F7). Then the remote-tracking refs decide
    (decision 2026-11-26): local are the commits on no remote
    (`git rev-list HEAD --not --remotes`), the base is the parent of the
    oldest of them. A history where that is not one straight line - a merge
    among them - gives None, and the caller stops.
    """
    rc, upstream = _run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], cwd=nixos_dir)
    if rc == 0 and upstream.strip():
        rc, base = _run(["merge-base", "HEAD", upstream.strip()], cwd=nixos_dir)
        return base.strip() if rc == 0 else ""
    rc, refs = _run(["for-each-ref", "--format=%(objectname)", "refs/remotes"], cwd=nixos_dir)
    if rc != 0 or not refs.strip():
        return ""                       # no remote at all: nothing published
    rc, out = _run(["rev-list", "--reverse", "HEAD", "--not", "--remotes"], cwd=nixos_dir)
    if rc != 0:
        return None
    local = [c.strip() for c in out.splitlines() if c.strip()]
    if not local:
        rc, head = _run(["rev-parse", "HEAD"], cwd=nixos_dir)
        return head.strip() if rc == 0 else None
    rc, line = _run(["rev-list", "--parents", "-n", "1", local[0]], cwd=nixos_dir)
    if rc != 0:
        return None
    parents = line.split()[1:]
    if not parents:
        base = ""                       # the root itself is local
    elif len(parents) == 1:
        base = parents[0]
    else:
        return None
    rc, check = _run(["rev-list", "--reverse", f"{base}..HEAD" if base else "HEAD"], cwd=nixos_dir)
    if rc != 0 or [c.strip() for c in check.splitlines() if c.strip()] != local:
        return None
    return base


def _blobs_in_commit(nixos_dir: str, commit: str, limit: int) -> list[tuple[str, int]]:
    """Files above limit in that commit's tree, as [(path, size)]."""
    rc, out = _run(["ls-tree", "-r", "-l", commit], cwd=nixos_dir, timeout=20)
    if rc != 0:
        return []
    found = []
    for line in out.splitlines():
        # <mode> blob <sha> <size>\t<path>
        meta, _, path = line.partition("\t")
        parts = meta.split()
        if len(parts) < 4 or parts[1] != "blob" or not parts[3].isdigit():
            continue
        if int(parts[3]) > limit:
            found.append((path.strip(), int(parts[3])))
    return found


def large_file_report(nixos_dir: str, limit: int | None = None) -> dict:
    """Where oversized files sit, which decides what can safely be done.

    worktree  – on disk but in no commit: deleting is enough
    local     – in commits the remote does not have: rewritable without harm
    published – already on the remote: only a history rewrite would help, and
                that breaks every other clone, so NiCo does not offer it
    """
    limit = MAX_STAGE_BYTES if limit is None else limit
    empty = {"worktree": [], "local": [], "published": [], "base": "", "commits": 0}
    if not is_git_repo(nixos_dir):
        return empty

    root = Path(nixos_dir)
    tracked = set(list_tracked_files(nixos_dir))
    worktree = []
    for path in root.rglob("*"):
        if ".git" in path.parts or path.is_symlink() or not path.is_file():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > limit:
            rel = path.relative_to(root).as_posix()
            if rel not in tracked:
                worktree.append((rel, size))

    base = _published_base(nixos_dir)
    if base is None:
        # Where the published history ends cannot be told: nothing counts
        # as rewritable, everything in HEAD as published (F7).
        empty.update(worktree=sorted(worktree, key=lambda kv: -kv[1]),
                     published=sorted(_blobs_in_commit(nixos_dir, "HEAD", limit),
                                      key=lambda kv: -kv[1]),
                     unknown_base=True)
        return empty
    rc, out = _run(["rev-list", "--reverse", f"{base}..HEAD" if base else "HEAD"], cwd=nixos_dir, timeout=20)
    local_commits = [c.strip() for c in out.splitlines() if c.strip()] if rc == 0 else []

    local, seen = [], set()
    for commit in local_commits:
        for path, size in _blobs_in_commit(nixos_dir, commit, limit):
            if path not in seen:
                seen.add(path)
                local.append((path, size))

    published = []
    if base:
        for path, size in _blobs_in_commit(nixos_dir, base, limit):
            published.append((path, size))

    return {
        "worktree":  sorted(worktree, key=lambda kv: -kv[1]),
        "local":     sorted(local, key=lambda kv: -kv[1]),
        "published": sorted(published, key=lambda kv: -kv[1]),
        "base":      base,
        "commits":   len(local_commits),
    }


def clean_large_files(nixos_dir: str, paths: list[str], delete_from_disk: bool = True) -> tuple[bool, str, dict]:
    """Get oversized files out of the working tree and out of local commits.

    Local commits back to the last published one are folded into a single new
    commit without the files. Published history is never touched – a rewrite
    there would need a force push and would break the clones on the user's
    other machines. A backup branch is left behind, so nothing is lost until
    the user says so.
    """
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, {}
    report = large_file_report(nixos_dir)
    # No upstream and no clear line to the remote: stop before rewriting
    # anything that is in a commit (revision 2026-11-25, F7).
    if report.get("unknown_base") and any(
            p not in {w for w, _ in report["worktree"]} for p in paths):
        return False, ERR_PUBLISH_UNKNOWN, {}
    if any(p in [x[0] for x in report["published"]] for p in paths):
        return False, ERR_BLOB_PUBLISHED, {}

    # Only what the report itself lists. The paths arrive from the browser and
    # every one of them was deleted below - `../other/file` just as well as a
    # 12-byte configuration.nix (revision 2026-11-10, S10). The report holds
    # repo-relative names of files that really are oversized, so membership
    # is path validation and size check in one.
    reported = {p for p, _ in report["worktree"]} | {p for p, _ in report["local"]}
    paths = [p for p in paths if p in reported]
    if not paths:
        return False, "ERR_NO_FILE", {}

    result = {"backup_branch": "", "commit": "", "removed": [], "deleted": []}

    in_commits = [p for p, _ in report["local"] if p in paths]
    if in_commits:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = f"nico-backup-{ts}"
        rc, out = _run(["branch", backup, "HEAD"], cwd=nixos_dir)
        if rc != 0:
            return False, _err(ERR_GIT_FAILED_OUT, "git branch", out), {}
        result["backup_branch"] = backup

        target = report["base"] or ""
        if target:
            rc, out = _run(["reset", "--soft", target], cwd=nixos_dir)
        else:
            # Never pushed: fold everything into one commit, there is no
            # published history that could break.
            rc, out = _run(["update-ref", "-d", "HEAD"], cwd=nixos_dir)
        if rc != 0:
            return False, _err(ERR_GIT_FAILED_OUT, "git reset", out), {}

        for rel in in_commits:
            _run(["rm", "--cached", "--force", "--quiet", "--", rel], cwd=nixos_dir)
        result["removed"] = in_commits

    _append_gitignore_entries(nixos_dir, paths)
    _run(["add", "--", ".gitignore"], cwd=nixos_dir)

    if delete_from_disk:
        for rel in paths:
            try:
                (Path(nixos_dir) / rel).unlink(missing_ok=True)
                result["deleted"].append(rel)
            except OSError:
                pass

    _stage_for_commit(nixos_dir)
    rc, status = _run(["status", "--porcelain", "-uno"], cwd=nixos_dir)
    if status.strip():
        ts_msg = datetime.now().strftime("%Y-%m-%d %H:%M")
        msg = f"NiCo: oversized files removed from version control ({ts_msg})"
        rc, out = _run(["commit", "-m", msg], cwd=nixos_dir)
        if rc != 0:
            return False, _err(ERR_GIT_FAILED_OUT, "git commit", out), result
        rc, head = _run(["rev-parse", "--short", "HEAD"], cwd=nixos_dir)
        result["commit"] = head.strip() if rc == 0 else ""

    return True, "", result


def drop_backup_branch(nixos_dir: str, branch: str) -> tuple[bool, str]:
    """Delete a nico-backup-* branch and reclaim the space its objects held."""
    if not branch.startswith("nico-backup-"):
        return False, ERR_NOT_BACKUP_BRANCH
    rc, out = _run(["branch", "-D", branch], cwd=nixos_dir)
    if rc != 0:
        return False, out or ERR_BRANCH_DELETE_FAILED
    _run(["reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all"],
         cwd=nixos_dir, timeout=60)
    _run(["gc", "--prune=now", "--quiet"], cwd=nixos_dir, timeout=300)
    return True, ""


def _oversized_push_message(blobs: list[tuple[str, int]]) -> str:
    limit_mb = REMOTE_BLOB_LIMIT // (1024 * 1024)
    listed = ", ".join(f"{p} ({s / (1024 * 1024):.0f} MB)" for p, s in blobs)
    return _err(ERR_BLOB_TOO_BIG_TO_PUSH, listed, limit_mb)


def git_push(nixos_dir: str) -> tuple[bool, str, str]:
    """Run git push. Returns (success, raw_output, error_code)."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, ERR_NO_GIT_REPO
    if not _get_primary_remote_name(nixos_dir):
        # Without this, git's own error comes back raw – and localised, so the
        # message language follows the system, not NiCo's.
        return False, ERR_NO_REMOTE, ERR_NO_REMOTE
    if blobs := oversized_blobs_to_push(nixos_dir):
        return False, _oversized_push_message(blobs), "FILE_TOO_LARGE"
    rc, out = _run(_PUSH, cwd=nixos_dir, timeout=REMOTE_TRANSFER_TIMEOUT, remote=True)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git push"), classify_push_error(out)
    return True, out, ""


def check_write_access(nixos_dir: str) -> tuple[bool, str, str]:
    """Test push write access via dry run. Returns (ok, error_code, raw_output)."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, ERR_NO_GIT_REPO
    rc, out = _run(_PUSH + ["--dry-run"], cwd=nixos_dir, timeout=60, remote=True)
    if rc != 0:
        return False, classify_push_error(out), out
    return True, '', out


def test_remote_url(nixos_dir: str, url: str) -> tuple[bool, str, str]:
    """Can this machine read the repository at `url`? `git ls-remote`, read
    only, nothing changes. Returns (ok, error_code, raw_output); the codes
    are those of classify_push_error. Asked before a remote is saved, so a
    wrong name or a missing key is said there, not at the first upload."""
    if url.startswith("-"):
        return False, "BAD_REPO_NAME", ""      # would be read as an option
    rc, out = _run(["ls-remote", "--heads", url], cwd=nixos_dir, timeout=30, remote=True)
    if rc == 127:
        return False, "ERR_GIT_NOT_FOUND", out
    if rc != 0:
        return False, classify_push_error(out), out
    return True, '', out


def clone_repo(url: str, dest: str, cwd: str) -> tuple[bool, str, str]:
    """Clone `url` into `dest` (must not exist or be empty). Returns
    (ok, error_code, raw_output), the codes those of classify_push_error.
    A config repository is small; the timeout is generous for a slow line.
    `--` keeps a URL starting with a dash from being read as an option."""
    rc, out = _run(["clone", "--quiet", "--", url, dest], cwd=cwd, timeout=600, remote=True)
    if rc == 127:
        return False, "ERR_GIT_NOT_FOUND", out
    if rc != 0:
        return False, classify_push_error(out), out
    return True, '', out


def set_remote(nixos_dir: str, url: str) -> tuple[bool, str]:
    """Add or update origin remote. Returns (ok, raw_output)."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    remote_name = _get_primary_remote_name(nixos_dir) or "origin"
    rc, _ = _run(["remote", "get-url", remote_name], cwd=nixos_dir)
    if rc == 0:
        rc, out = _run(["remote", "set-url", remote_name, url], cwd=nixos_dir)
    else:
        rc, out = _run(["remote", "add", remote_name, url], cwd=nixos_dir)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git remote")
    return True, ''


# Untracked files are left alone by both (T19, Martin 2026-12-06). Until then
# `git clean -fd` followed the reset and deleted every file git did not know –
# undecided foreign files, a parked config.json.kaputt-*, a new .nix from an
# editor – for good and without a word, although the cards only promised to
# reset changes. Now they stay, and the foreign-file dialog asks about them at
# the next checkpoint, where "Löschen" is one of the answers. A flake sees only
# files git knows, a classic config only what it imports: a leftover does not
# change the build.

def git_reset_hard(nixos_dir: str) -> tuple[bool, str]:
    """Reset tracked files to the configured upstream branch."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    rc, upstream = _run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], cwd=nixos_dir)
    if rc != 0 or not upstream:
        return False, ERR_NO_UPSTREAM
    rc, out = _run(["reset", "--hard", upstream.strip()], cwd=nixos_dir)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git reset")
    return True, out


def git_discard_changes(nixos_dir: str) -> tuple[bool, str]:
    """Discard uncommitted changes to tracked files. Local commits stay intact."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO
    rc, out = _run(["reset", "--hard", "HEAD"], cwd=nixos_dir)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git reset")
    return True, out


def git_commit_push(nixos_dir: str, label: str = "",
                    auto: bool = False) -> tuple[bool, str, str, dict]:
    """Commit all local changes and push to remote.
    Returns (success, message, error_code, info) – the code classifies the push
    failure so the UI can show a readable reason instead of raw git output,
    info lists what was transferred (collected before the push, see push_info).

    `auto`: the upload after a rebuild that nobody clicked. A checkpoint that
    left files out for their size is then not uploaded (Codex re-check
    2026-12-19, rest of finding 02, decision Martin: no automatic upload of
    an incomplete checkpoint); by the button it is, and the page says what
    is missing."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, ERR_NO_GIT_REPO, {}
    ok_commit, msg_commit, skipped = auto_commit(nixos_dir, label=label or "NiCo: local changes")
    if not ok_commit and "nothing to commit" not in msg_commit:
        return False, msg_commit, "", {}   # commit failed, not a push error
    if skipped and auto:
        return False, _err(ERR_CHECKPOINT_INCOMPLETE, ", ".join(skipped[:10])), \
            ERR_CHECKPOINT_INCOMPLETE, {}
    info = push_info(nixos_dir)
    ok_push, msg_push, code = git_push(nixos_dir)
    if not ok_push:
        return False, msg_push, code, {}
    if skipped:
        _note_skipped(skipped, pushed=True)
    return True, "", "", info


def _get_commit_info(nixos_dir: str, ref: str) -> dict:
    """Return {hash, message, date, author} for a given ref, or empty dict on failure."""
    fmt = "%H\x1f%s\x1f%ai\x1f%ae"
    rc, out = _run(["log", ref, "-1", f"--format={fmt}"], cwd=nixos_dir)
    if rc != 0 or not out.strip():
        return {}
    parts = out.strip().split("\x1f", 3)
    if len(parts) != 4:
        return {}
    return {"hash": parts[0][:7], "message": parts[1], "date": parts[2][:16], "author": parts[3]}


def _get_commit_list(nixos_dir: str, range_spec: str, limit: int = 5) -> list:
    """Return up to `limit` commits for a range as list of {hash, message, date, author}."""
    fmt = "%H\x1f%s\x1f%ai\x1f%ae"
    rc, out = _run(["log", range_spec, f"-{limit}", f"--format={fmt}"], cwd=nixos_dir)
    if rc != 0 or not out.strip():
        return []
    result = []
    for line in out.strip().splitlines():
        parts = line.split("\x1f", 3)
        if len(parts) == 4:
            result.append({"hash": parts[0][:7], "message": parts[1], "date": parts[2][:16], "author": parts[3]})
    return result


def check_remote_status(nixos_dir: str, fetch: bool = True) -> dict:
    """
    Check whether the local repo is behind its remote.
    Returns {
        "has_git": bool,
        "has_remote": bool,
        "remote_url": str,
        "behind": int,   # commits local is behind remote (0 = up to date)
        "error": str     # non-empty if fetch failed
    }
    """
    if not is_git_repo(nixos_dir):
        return {"has_git": False, "has_remote": False, "remote_url": "", "behind": 0, "error": ""}

    remote_name = _get_primary_remote_name(nixos_dir)
    if not remote_name:
        return {"has_git": True, "has_remote": False, "remote_url": "", "behind": 0, "error": ""}
    rc, remote_url = _run(["remote", "get-url", remote_name], cwd=nixos_dir)
    if rc != 0 or not remote_url:
        return {"has_git": True, "has_remote": False, "remote_url": "", "behind": 0, "error": ""}

    # fetch=False: "Mit Remote abgleichen" is off. The answer then rests on
    # what the last fetch left behind – the remote is not contacted.
    if fetch:
        rc, fetch_out = _run(["fetch", "--quiet", remote_name], cwd=nixos_dir, timeout=15, remote=True)
        if rc != 0:
            return {"has_git": True, "has_remote": True, "remote_url": remote_url, "behind": 0,
                    "error": _err(ERR_GIT_FAILED_OUT, "git fetch", fetch_out)}

    rc, count_out = _run(["rev-list", "HEAD..@{u}", "--count"], cwd=nixos_dir)
    if rc != 0:
        # No upstream tracking branch configured
        return {"has_git": True, "has_remote": True, "remote_url": remote_url, "behind": 0, "error": ""}

    try:
        behind = int(count_out.strip())
    except ValueError:
        behind = 0

    return {"has_git": True, "has_remote": True, "remote_url": remote_url, "behind": behind, "error": ""}


def check_start_guard(nixos_dir: str, fetch: bool = True) -> dict:
    """
    Inspect the local repository before NiCo loads and normalizes files.
    Returns a state machine for the startup guard dialog.
    States:
      not_git | no_remote | remote_no_upstream | clean_up_to_date | dirty | behind | ahead | diverged | error
    """
    import shutil

    if shutil.which("git") is None:
        return {
            "state": "error",
            "git_installed": False,
            "has_git": False,
            "has_remote": False,
            "dirty": False,
            "ahead": 0,
            "behind": 0,
            "remote_url": "",
            "detail": "ERR_GIT_NOT_FOUND",
        }

    if not is_git_repo(nixos_dir):
        return {
            "state": "not_git",
            "git_installed": True,
            "has_git": False,
            "has_remote": False,
            "dirty": False,
            "ahead": 0,
            "behind": 0,
            "remote_url": "",
            "detail": "",
        }

    remote_name = _get_primary_remote_name(nixos_dir)
    if not remote_name:
        return {
            "state": "no_remote",
            "git_installed": True,
            "has_git": True,
            "has_remote": False,
            "dirty": False,
            "ahead": 0,
            "behind": 0,
            "remote_url": "",
            "detail": "",
        }
    rc, remote_url = _run(["remote", "get-url", remote_name], cwd=nixos_dir)
    if rc != 0 or not remote_url:
        return {
            "state": "no_remote",
            "git_installed": True,
            "has_git": True,
            "has_remote": False,
            "dirty": False,
            "ahead": 0,
            "behind": 0,
            "remote_url": "",
            "detail": "",
        }

    # Undecided foreign files (untracked, guard on) are not "dirty" – they get
    # their own dialog at the next interactive commit, the guard ignores them.
    _guard_on = foreign_guard_enabled(nixos_dir)

    def _relevant_status_lines(lines: list[str]) -> list[str]:
        if not _guard_on:
            return lines
        return [l for l in lines
                if not (l.startswith("??") and not is_config_file(l[2:].strip().strip('"')))]

    rc, status_out = _run(["status", "--porcelain"], cwd=nixos_dir)
    _relevant = _relevant_status_lines(status_out.splitlines()) if rc == 0 else []
    dirty = bool(_relevant)
    # Changes "discard" (reset --hard) can undo. New files it cannot: with
    # only those the dialog offers a checkpoint instead (2026-12-24, loop).
    dirty_tracked = any(not l.startswith("??") for l in _relevant)

    rc, upstream = _run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], cwd=nixos_dir)
    if rc != 0 or not upstream:
        _, local_branch = _run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=nixos_dir)
        return {
            "state": "remote_no_upstream",
            "git_installed": True,
            "has_git": True,
            "has_remote": True,
            "dirty": dirty,
            "ahead": 0,
            "behind": 0,
            "remote_url": remote_url,
            "detail": "",
            "local_branch": local_branch.strip() if local_branch else "",
        }

    rc, fetch_out = (_run(["fetch", "--quiet", remote_name], cwd=nixos_dir, timeout=15, remote=True)
                     if fetch else (0, ""))
    if rc != 0:
        return {
            "state": "error",
            "git_installed": True,
            "has_git": True,
            "has_remote": True,
            "dirty": dirty,
            "ahead": 0,
            "behind": 0,
            "remote_url": remote_url,
            "detail": fetch_out,
        }

    rc, count_out = _run(["rev-list", "--left-right", "--count", "HEAD...@{u}"], cwd=nixos_dir)
    if rc != 0:
        return {
            "state": "error",
            "git_installed": True,
            "has_git": True,
            "has_remote": True,
            "dirty": dirty,
            "ahead": 0,
            "behind": 0,
            "remote_url": remote_url,
            "detail": count_out,
        }

    parts = count_out.split()
    try:
        ahead = int(parts[0]) if len(parts) >= 1 else 0
        behind = int(parts[1]) if len(parts) >= 2 else 0
    except ValueError:
        ahead = 0
        behind = 0

    if ahead > 0 and behind > 0:
        state = "diverged"
    elif behind > 0:
        state = "behind"
    elif dirty:
        state = "dirty"
    elif ahead > 0:
        state = "ahead"
    else:
        state = "clean_up_to_date"

    _, local_branch  = _run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=nixos_dir)
    _, remote_branch = _run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], cwd=nixos_dir)

    dirty_files = []
    if dirty:
        # Use stdout directly — _run strips the full output which eats the leading
        # space of the first porcelain line (e.g. " M hosts/...") causing path[0] loss.
        try:
            _proc = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=nixos_dir, capture_output=True, text=True, timeout=10,
            )
            for line in _relevant_status_lines(_proc.stdout.splitlines())[:15]:
                if len(line) >= 4:
                    dirty_files.append({"status": line[:2].strip(), "path": line[3:]})
        except Exception:
            pass

    # Diverged: can the two be joined (merge_with_remote)? Uncommitted
    # changes count as local - the card makes them a checkpoint first.
    merge_both: list[str] = []
    if state == "diverged":
        dirty_paths = []
        try:
            _p = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no", "-z"],
                                cwd=nixos_dir, capture_output=True, text=True, timeout=10)
            for entry in _p.stdout.split("\0"):
                if len(entry) > 3:
                    dirty_paths.append(entry[3:])
        except Exception:
            pass
        merge_both = merge_overlap(nixos_dir, dirty_paths)["both"]

    ahead_commits  = _get_commit_list(nixos_dir, "@{u}..HEAD")  if ahead  > 0 else []
    behind_commits = _get_commit_list(nixos_dir, "HEAD..@{u}")  if behind > 0 else []
    last_local     = _get_commit_info(nixos_dir, "HEAD")
    last_remote    = _get_commit_info(nixos_dir, "@{u}")

    return {
        "state": state,
        "git_installed": True,
        "has_git": True,
        "has_remote": True,
        "dirty": dirty,
        "ahead": ahead,
        "behind": behind,
        "remote_url": remote_url,
        "detail": "",
        "local_branch":   local_branch.strip(),
        "remote_branch":  remote_branch.strip(),
        "dirty_files":    dirty_files,
        "dirty_tracked":  dirty_tracked,
        "ahead_commits":  ahead_commits,
        "behind_commits": behind_commits,
        "last_local":     last_local,
        "last_remote":    last_remote,
        "can_merge":      state == "diverged" and not merge_both,
        "merge_overlap":  merge_both,
    }


def git_push_force(nixos_dir: str) -> tuple[bool, str, str]:
    """Overwrite the remote branch with the local one – but only the state the
    user saw. Returns (success, raw_output, error_code) like git_push.

    --force-with-lease instead of --force (T19, Martin 2026-12-06): the start
    guard fetched and showed the remote, then the user clicked "upload
    forcibly". If another machine pushed in between, --force would have wiped
    that too, unseen. The lease is the remote-tracking ref from that fetch;
    a changed remote is refused as REMOTE_CHANGED and the guard looks again.
    """
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, ERR_NO_GIT_REPO
    if not _get_primary_remote_name(nixos_dir):
        return False, ERR_NO_REMOTE, ERR_NO_REMOTE
    if blobs := oversized_blobs_to_push(nixos_dir):
        return False, _oversized_push_message(blobs), "FILE_TOO_LARGE"
    rc, out = _run(_PUSH + ["--force-with-lease"], cwd=nixos_dir,
                   timeout=REMOTE_TRANSFER_TIMEOUT, remote=True)
    if rc != 0:
        return False, out or _err(ERR_GIT_FAILED, "git push --force-with-lease"), classify_push_error(out)
    return True, out, ""


def git_commit_push_force(nixos_dir: str) -> tuple[bool, str, str, dict]:
    """Commit all local changes (if any) and force-push to remote.
    Returns (success, message, error_code, info) – see git_commit_push."""
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO, ERR_NO_GIT_REPO, {}
    ok_commit, msg_commit, skipped = auto_commit(nixos_dir, label="NiCo: local changes")
    if not ok_commit and "nothing to commit" not in msg_commit:
        return False, msg_commit, "", {}   # commit failed, not a push error
    info = push_info(nixos_dir)
    ok_push, msg_push, code = git_push_force(nixos_dir)
    if not ok_push:
        return False, msg_push, code, {}
    if skipped:
        _note_skipped(skipped, pushed=True)
    return True, "", "", info


def check_close_state(nixos_dir: str) -> dict:
    """
    Fast check at close time (no network fetch).
    Returns {has_remote, needs_push, ahead, dirty}
    """
    if not is_git_repo(nixos_dir):
        return {"has_remote": False, "needs_push": False, "ahead": 0, "dirty": False}

    remote_name = _get_primary_remote_name(nixos_dir)
    if not remote_name:
        return {"has_remote": False, "needs_push": False, "ahead": 0, "dirty": False}
    rc, remote_url = _run(["remote", "get-url", remote_name], cwd=nixos_dir)
    if rc != 0 or not remote_url:
        return {"has_remote": False, "needs_push": False, "ahead": 0, "dirty": False}

    # -uno: ignore untracked files (e.g. result symlink, .stfolder) – only tracked changes matter here
    rc, status_out = _run(["status", "--porcelain", "-uno"], cwd=nixos_dir)
    dirty = bool(status_out.strip()) if rc == 0 else False

    rc, count_out = _run(["rev-list", "@{u}..HEAD", "--count"], cwd=nixos_dir)
    try:
        ahead = int(count_out.strip()) if rc == 0 else 0
    except ValueError:
        ahead = 0

    return {
        "has_remote": True,
        "needs_push": dirty or ahead > 0,
        "ahead": ahead,
        "dirty": dirty,
    }


def checkpoint_unchanged(nixos_dir: str, head_before: dict | None) -> dict | None:
    """After a requested checkpoint: the last one, if no new one was made.

    git makes no commit when nothing changed, and the "Checkpoint (commit)"
    action reported plain success anyway - in Martin's VM test (2026-12-06)
    a checkpoint "was not created", because the state was already saved by
    the last rebuild. Returns {"hash", "message", "date"} of the existing
    checkpoint when HEAD did not move, else None. `head_before` is
    get_log(nixos_dir, 1) taken before the commit.
    """
    if not head_before:
        return None
    now = get_log(nixos_dir, 1)
    if now and now[0]["hash"] == head_before[0]["hash"]:
        return {**now[0], "hash": now[0]["hash"][:7]}
    return None


def get_log(nixos_dir: str, n: int = 30, skip: int = 0) -> list[dict]:
    """Return n commits as a list of {hash, message, date} dicts, newest
    first, leaving out the newest `skip` (time machine "Load more",
    2026-11-25)."""
    if not is_git_repo(nixos_dir):
        return []
    # Use unit separator (\x1f) so messages with spaces don't break parsing
    fmt = "%H\x1f%s\x1f%ai"
    rc, out = _run(["log", f"-{n}", f"--skip={max(0, int(skip))}", f"--format={fmt}"],
                   cwd=nixos_dir)
    if rc != 0 or not out:
        return []
    commits = []
    for line in out.splitlines():
        parts = line.split("\x1f", 2)
        if len(parts) == 3:
            commits.append({"hash": parts[0], "message": parts[1], "date": parts[2]})
    return commits


def rollback(nixos_dir: str, commit_hash: str) -> tuple[bool, str]:
    """
    Restore all tracked files from a previous commit without rewriting history.
    Uses git ls-tree to discover every file present at that commit, checks out
    each one, then creates a new auto-commit to record the rollback.
    Returns (success, message).
    """
    import re as _re
    if not _re.fullmatch(r"[0-9a-f]{7,40}", commit_hash):
        return False, ERR_BAD_COMMIT_HASH
    if not is_git_repo(nixos_dir):
        return False, ERR_NO_GIT_REPO


    rc, target_list = _run_paths(["ls-tree", "-r", "--name-only", commit_hash],
                                 cwd=nixos_dir)
    if rc != 0 or not target_list:
        return False, ERR_COMMIT_NOT_FOUND

    # Checkpoint first. `git checkout <hash> -- <file>` overwrites whatever is
    # in the working tree without asking, so anything not committed yet would
    # be in no checkpoint afterwards - the time machine destroying the one
    # state it cannot bring back (revision 2026-11-10, B40). A clean tree
    # yields no commit. If the checkpoint fails, nothing is restored: going on
    # would trade a visible error for a silent loss.
    ok_backup, msg_backup, skipped = auto_commit(nixos_dir, label="NiCo: backup before rollback")
    if not ok_backup:
        return False, msg_backup
    # A file above the size limit is left out of that checkpoint. If the
    # restore then overwrote it, its current content would be in no commit
    # at all - the same loss B40 closed, through the size limit (revision
    # 2026-11-25, F2). Stop before the first file is touched.
    if skipped:
        return False, _err(ERR_ROLLBACK_SKIPPED, ", ".join(sorted(skipped)[:10]))

    target_files = set(target_list)

    # A file the old checkpoint holds may be on disk today without being in
    # any checkpoint: ignored since, or a foreign file the guard left out of
    # the backup above. `git checkout` would replace it under the same name,
    # and its content would be gone (revision 2026-12-19, finding 05).
    # Decision Martin: stop before the first file is touched and name them -
    # no silent backup into git, no copy beside it. A file whose content is
    # already what the checkpoint holds loses nothing and does not count.
    rc_trk, tracked = _run_paths(["ls-files"], cwd=nixos_dir)
    if rc_trk != 0:
        return False, _err(ERR_GIT_FAILED_OUT, "git ls-files", "")
    tracked_now = set(tracked)
    unsaved = []
    # untracked, already as in the target: content and permissions - a
    # private 0600 file came back as 0644 after an undo (Codex re-check
    # 2026-12-19, rest of finding 05).
    same_untracked: dict[str, tuple[bytes, int]] = {}
    root = Path(nixos_dir)
    for fname in sorted(target_files - tracked_now):
        p = root / fname
        if not (p.exists() or p.is_symlink()):
            continue
        try:
            current = configfiles.read_bytes(p) if p.is_file() and not p.is_symlink() else None
        except OSError:
            current = None
        if current is None or current != _blob_bytes(nixos_dir, commit_hash, fname):
            unsaved.append(fname)
        else:
            same_untracked[fname] = (current, p.stat().st_mode & 0o7777)
    if unsaved:
        return False, _err(ERR_ROLLBACK_UNSAVED, ", ".join(unsaved[:10]))

    def _undo(failed_files: list[str]) -> tuple[bool, str]:
        """A step failed halfway: back to the state before, not a mix of both
        (revision 2026-12-19, finding 05). The backup above made HEAD exactly
        that state for every tracked file, so a hard reset brings it back and
        drops what the restore added. Untracked files that were already as in
        the target were taken into the index by the checkout; the reset
        deletes them, so they are written back as they were."""
        rc_back, _ = _run(["reset", "-q", "--hard", "HEAD"], cwd=nixos_dir)
        for name, (data, mode) in same_untracked.items():
            try:
                atomic.write_bytes(root / name, data, mode=mode)
                if (root / name).stat().st_mode & 0o7777 != mode:
                    rc_back = 1
            except OSError:
                rc_back = 1
        files = ", ".join(sorted(failed_files)[:10])
        if rc_back == 0:
            return False, _err(ERR_ROLLBACK_UNDONE, files)
        return False, _err(ERR_PARTIALLY_RESTORED, files)

    restored = []
    failed   = []
    for fname in sorted(target_files):
        rc, _ = _run(["checkout", commit_hash, "--", fname], cwd=nixos_dir)
        if rc == 0:
            restored.append(fname)
        else:
            failed.append(fname)

    if not restored:
        return False, ERR_NOTHING_RESTORED

    # A file that could not be checked out stays on its newer content while
    # everything around it went back - the mixed state this function exists to
    # avoid. It must not pass as a successful restore, and since 2026-12-19
    # it does not stay either (_undo).
    if failed:
        return _undo(failed)

    # Tracked files that were added after the target commit must be removed,
    # otherwise the working tree is a mix of both states.
    # A failure here is the same mixed state as a failed checkout and is
    # reported the same way; it used to be ignored and committed as a
    # successful restore (revision 2026-11-18, finding 24).
    removed = []
    rc_cur, current = _run_paths(["ls-files"], cwd=nixos_dir)
    if rc_cur != 0:
        return _undo(["git ls-files"])
    for fname in current:
        if fname and fname not in target_files:
            rc_rm, _ = _run(["rm", "-f", "--", fname], cwd=nixos_dir)
            if rc_rm == 0:
                removed.append(fname)
            else:
                failed.append(fname)
    if failed:
        return _undo(failed)

    short = commit_hash[:7]
    parts = [f"{len(restored)} file(s)"]
    if removed:
        parts.append(f"{len(removed)} removed")
    msg   = f"NiCo: rollback to {short} ({', '.join(parts)})"
    rc, out = _run(["commit", "-m", msg], cwd=nixos_dir)
    # One wording only: git runs under LC_ALL=C, so its output is fixed. The
    # translated variant that used to sit here was the only comparison in this
    # module that worked on a German system - every other one silently did not.
    _no_change = ("nothing to commit" in out
                  or "nothing added to commit" in out)
    if rc != 0 and not _no_change:
        return False, _err(ERR_GIT_FAILED_OUT, "git commit", out)

    return True, f"Wiederhergestellt: {', '.join(parts)} → {short}"


def _parse_diff(diff_text: str) -> list[dict]:
    """Parse unified diff text into hunk list.

    Only added/removed lines are collected; context lines are ignored.
    Lines that appear identically in both added and removed sets were merely
    reordered by the editor (not semantically changed) and are excluded, so
    only truly new or truly deleted content remains.
    """
    raw = []
    for line in diff_text.splitlines():
        if line.startswith(("diff ", "index ", "--- ", "+++ ", "@@ ")):
            continue
        if line.startswith("+"):
            raw.append({"type": "added",   "content": line[1:]})
        elif line.startswith("-"):
            raw.append({"type": "removed", "content": line[1:]})

    # Cancel reordered lines pairwise (multiset): each removed occurrence
    # neutralizes at most one added occurrence of the same content, so a real
    # net addition/removal of duplicated lines is preserved.
    from collections import Counter
    added_counts   = Counter(h["content"] for h in raw if h["type"] == "added")
    removed_counts = Counter(h["content"] for h in raw if h["type"] == "removed")
    cancel = {c: min(added_counts[c], removed_counts[c])
              for c in added_counts.keys() & removed_counts.keys()}

    skipped: dict[tuple, int] = {}
    result = []
    for h in raw:
        key = (h["type"], h["content"])
        if skipped.get(key, 0) < cancel.get(h["content"], 0):
            skipped[key] = skipped.get(key, 0) + 1
            continue
        result.append(h)
    return result


def get_diff(nixos_dir: str, from_hash: str, to_hash: str = "HEAD") -> dict:
    """Return structured diff between two commits as {files: [...]}."""
    import re as _re

    def _valid(h: str) -> bool:
        return bool(_re.fullmatch(r"[0-9a-f]{7,40}|HEAD|HEAD~\d+", h))

    if not _valid(from_hash) or not _valid(to_hash):
        return {"error": ERR_BAD_COMMIT_HASH}
    if not is_git_repo(nixos_dir):
        return {"error": ERR_NO_GIT_REPO}

    rc, out = _run(["diff", "-w", "--name-status", from_hash, to_hash],
                   cwd=nixos_dir, timeout=30)
    if rc != 0:
        return {"error": out or _err(ERR_GIT_FAILED, "git diff")}

    _DIFF_EXTENSIONS = {".nix", ".lock"}  # only config-relevant files

    status_map = {"A": "added", "M": "modified", "D": "deleted"}
    files = []
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        status_char = parts[0][0]
        filename = parts[1]
        if status_char == "R":          # rename: "old\tnew"
            fn_parts = filename.split("\t")
            filename = fn_parts[-1]

        # Only show .nix files and flake.lock
        ext = "." + filename.rsplit(".", 1)[-1] if "." in filename else ""
        if ext not in _DIFF_EXTENSIONS:
            continue

        status = status_map.get(status_char, "modified")

        # flake.lock: don't diff content, just signal that it changed
        if filename == "flake.lock" or filename.endswith("/flake.lock"):
            files.append({"filename": filename, "status": status,
                          "hunks": [], "lock_updated": True})
            continue

        rc2, diff_out = _run(
            ["diff", "-w", from_hash, to_hash, "--", filename],
            cwd=nixos_dir, timeout=30,
        )
        files.append({
            "filename": filename,
            "status":   status,
            "hunks":    _parse_diff(diff_out),
        })

    return {"files": files}
