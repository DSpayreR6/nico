"""The initial password of a user as a hash (Martin, 2026-12-28).

A password typed into the form used to go into the .nix file as plain text
(`initialPassword`): readable in the Nix store by every user of the machine
and, with versioning, in the repository and its history. With the switch
"store as hash" (on by default) NiCo writes `initialHashedPassword`
instead - yescrypt, the method NixOS uses itself, made by `mkpasswd` from
the NiCo package (NICO_MKPASSWD, set by the flake's wrapper); nothing is
fetched from the network.

The hash is made once, when the password is entered (POST /api/users/hash),
never by the generator: a hash carries a random salt, so hashing on every
save would change the file every time.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess

ERR_NO_TOOL = "ERR_PW_NO_MKPASSWD"
ERR_HASH = "ERR_PW_HASH"

# crypt(3) strings NixOS accepts for initialHashedPassword: yescrypt ($y$,
# $gy$), scrypt ($7$), bcrypt ($2a$/$2b$/$2y$), SHA-512/256 ($6$/$5$). Only
# the shape is checked - enough to tell a hash from a typed password.
_RE_HASH = re.compile(r"\$(?:y|gy|7|2[aby]|6|5)\$[./0-9A-Za-z$]{8,}")


class PasswordHashError(Exception):
    """str(exc) is an error code of the language files (errors.*)."""


def is_hash(value: str) -> bool:
    return bool(_RE_HASH.fullmatch(value or ""))


def _tool() -> str | None:
    path = os.environ.get("NICO_MKPASSWD", "").strip()
    if path and os.access(path, os.X_OK):
        return path
    return shutil.which("mkpasswd")


def hash_password(password: str) -> str:
    """yescrypt hash of `password`. Raises PasswordHashError."""
    if not password or "\n" in password:
        raise PasswordHashError(ERR_HASH)
    tool = _tool()
    if not tool:
        raise PasswordHashError(ERR_NO_TOOL)
    try:
        # On stdin, never as an argument: arguments are visible to every
        # user of the machine in the process list.
        res = subprocess.run([tool, "--method=yescrypt", "--stdin"],
                             input=password + "\n", capture_output=True,
                             text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise PasswordHashError(ERR_HASH) from None
    out = res.stdout.strip()
    if res.returncode != 0 or not is_hash(out):
        raise PasswordHashError(ERR_HASH)
    return out
