"""NiCo Terminal's way into the backend: the routes the browser uses.

No file is read or written here; every value goes through the NiCo server
(runtime.Server), so the guards behind the routes apply as for the browser.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .runtime import HOST

SETTINGS_URL = {"machine": "/api/app/settings", "config": "/api/config/settings"}


class ApiError(Exception):
    """A route answered with an error; .code is NiCo's error code."""

    def __init__(self, code: str, status: int = 0):
        super().__init__(code)
        self.code, self.status = code, status


class Client:
    def __init__(self, port: int, token: str) -> None:
        self.base = f"http://{HOST}:{port}"
        self.token = token

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"X-CSRF-Token": self.token,
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            try:
                code = json.loads(e.read().decode("utf-8")).get("error") or f"HTTP {e.code}"
            except ValueError:
                code = f"HTTP {e.code}"
            raise ApiError(code, e.code) from None
        except (OSError, urllib.error.URLError) as e:
            raise ApiError("ERR_NO_SERVER") from e
        return json.loads(raw) if raw else {}

    # ── Settings (nico/settings_spec.py: store "machine" or "config")
    def settings(self, store: str) -> dict:
        return self._call("GET", SETTINGS_URL[store])

    def save_setting(self, store: str, key: str, value) -> None:
        self._call("PATCH", SETTINGS_URL[store], {key: value})

    # ── Named checks of settings_spec.py (before_on)
    def check(self, name: str) -> tuple[bool, str]:
        """(ok, error code) of a named check, as the browser runs it."""
        if name == "check_write":
            res = self._call("POST", "/api/git/check-write")
            return bool(res.get("ok")), res.get("error_code") or ""
        return False, "ERR_UNKNOWN_CHECK"

    # ── Named conditions of settings_spec.py (show_if) that need the server
    def has_remote(self) -> bool:
        """Does the config have a remote? (as admin.js asks for the push rows)"""
        res = self._call("GET", "/api/git/remote-status")
        return bool(res.get("has_git") and res.get("has_remote"))
