"""NiCo Terminal's way into the backend: the routes the browser uses.

No file is read or written here; every value goes through the NiCo server
(runtime.Server), so the guards behind the routes apply as for the browser.
The exceptions are the browser's own: a file the user picks is read by the
caller and sent (upload), a download is saved where the user chose.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .runtime import HOST

SETTINGS_URL = {"machine": "/api/app/settings", "config": "/api/config/settings"}


class ApiError(Exception):
    """A route answered with an error; .code is NiCo's error code."""

    def __init__(self, code: str, status: int = 0):
        super().__init__(code)
        self.code, self.status = code, status


def notices(headers) -> list[tuple[str, object]]:
    """The warnings the server sends as headers of any answer (server.py
    _checkpoint_header), as core.js reads them from every response:
    ("checkpoint_error", reason), ("checkpoint_skipped", {files, more,
    pushed}), ("link_out", file), ("index_marked", checkpoint_held_back).
    Codex 2026-12-27, T-02/T-06: the terminal read none of them."""
    if not headers:
        return []
    get = headers.get
    out: list[tuple[str, object]] = []
    err = get("X-NiCo-Checkpoint-Error")
    if get("X-NiCo-Index-Marked"):
        out.append(("index_marked", urllib.parse.unquote(err or "") == "ERR_INDEX_MARKED"))
    if err:
        reason = urllib.parse.unquote(err)
        if reason != "ERR_INDEX_MARKED":        # index_marked asks instead
            out.append(("checkpoint_error", reason))
    raw = get("X-NiCo-Checkpoint-Skipped")
    if raw:
        try:
            info = json.loads(urllib.parse.unquote(raw))
        except ValueError:
            info = None
        if not isinstance(info, dict):          # still warned, without names
            info = {}
        out.append(("checkpoint_skipped", {
            "files": [str(f) for f in info.get("files") or [] if isinstance(f, str)],
            "more": int(info.get("more") or 0) if str(info.get("more") or 0).isdigit() else 0,
            "pushed": bool(info.get("pushed"))}))
    link = get("X-NiCo-Link-Out")
    if link:
        out.append(("link_out", urllib.parse.unquote(link)))
    return out


class Client:
    def __init__(self, port: int, token: str) -> None:
        self.read_once: set[str] = set()
        # Called with each (kind, value) of notices() - set by the app; it
        # may come from a worker thread (app._busy).
        self.on_notice = None
        self.base = f"http://{HOST}:{port}"
        self.token = token

    def _call(self, method: str, path: str, body: dict | None = None,
              timeout: float = 30) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"X-CSRF-Token": self.token, "Content-Type": "application/json"}
        if self.read_once:          # core.js: reading released once (hostread)
            headers["X-NiCo-Read-Once"] = ",".join(sorted(self.read_once))
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self._notice(r.headers)
                raw = r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            self._notice(e.headers)
            try:
                code = json.loads(e.read().decode("utf-8")).get("error") or f"HTTP {e.code}"
            except ValueError:
                code = f"HTTP {e.code}"
            raise ApiError(code, e.code) from None
        except (OSError, urllib.error.URLError) as e:
            raise ApiError("ERR_NO_SERVER") from e
        return json.loads(raw) if raw else {}

    def _notice(self, headers) -> None:
        if self.on_notice is None:
            return
        for kind, value in notices(headers):
            try:
                self.on_notice(kind, value)
            except Exception:       # a warning must never break the request
                pass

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

    # ── Files of the config (the web's file tree, sidebar.js)
    def files(self) -> dict:
        """{tree: [{name, type: dir|file, path, children|file_type}], root}"""
        return self._call("GET", "/api/files")

    def file(self, path: str) -> dict:
        """/api/file: content, file_type, panel flags of one file."""
        return self._call("GET", f"/api/file?path={urllib.parse.quote(path)}")

    def search(self, q: str, on: dict) -> dict:
        """/api/search: names and lines over the whole config."""
        return self.request("GET", "/api/search?" + urllib.parse.urlencode(
            {"q": q, **{k: int(bool(v)) for k, v in on.items()}}))

    def write_file(self, path: str, content: str, base, overwrite: bool = False,
                   force: bool = False) -> dict:
        """POST /api/file (the web's text editor): the answer as it comes,
        refusals included - they carry file and nested."""
        return self.request("POST", "/api/file", {
            "files": [{"path": path, "content": content, "base": base}],
            "overwrite": overwrite, "force": force})

    def events(self, from_index: int = 0, job: str | None = None):
        """/api/rebuild/stream (the browser's EventSource): yields each
        event as a dict until eof. A dropped connection is taken up again
        after the last event seen, as EventSource does with Last-Event-ID."""
        last = from_index - 1
        tries = 0
        while True:
            url = (f"{self.base}/api/rebuild/stream?token={urllib.parse.quote(self.token)}"
                   f"&from={last + 1}" + (f"&job={urllib.parse.quote(job)}" if job else ""))
            try:
                with urllib.request.urlopen(url, timeout=60) as r:
                    tries = 0
                    data, eid = [], None
                    for raw in r:
                        line = raw.decode("utf-8", "replace").rstrip("\r\n")
                        if line.startswith("id:"):
                            eid = line[3:].strip()
                        elif line.startswith("data:"):
                            data.append(line[5:].lstrip())
                        elif line == "" and data:
                            try:
                                ev = json.loads("\n".join(data))
                            except ValueError:
                                ev = {}
                            data = []
                            if eid is not None and eid.isdigit():
                                last = int(eid)
                            eid = None
                            yield ev
                            if ev.get("type") == "eof":
                                return
            except (OSError, urllib.error.URLError):
                tries += 1
                if tries > 3:
                    yield {"type": "eof"}
                    return

    def request(self, method: str, path: str, body: dict | None = None,
                timeout: float = 60) -> dict:
        """Any route; the JSON answer as it comes, refusals included (their
        extra fields - nested, detail, details - are what the web shows)."""
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"X-CSRF-Token": self.token, "Content-Type": "application/json"}
        if self.read_once:
            headers["X-NiCo-Read-Once"] = ",".join(sorted(self.read_once))
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self._notice(r.headers)
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            self._notice(e.headers)
            try:
                return json.loads(e.read().decode("utf-8"))
            except ValueError:
                return {"error": f"HTTP {e.code}"}
        except (OSError, urllib.error.URLError):
            return {"error": "ERR_NO_SERVER"}

    def upload(self, path: str, name: str, raw: bytes, fields: dict | None = None,
               timeout: float = 300, ctype: str = "application/zip") -> dict:
        """A file as the browser's FormData sends it ("file" plus fields);
        the bytes come from the caller, as the browser reads the chosen
        file."""
        boundary = "nico" + os.urandom(12).hex()
        parts = []
        for k, v in (fields or {}).items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                         .encode("utf-8"))
        safe = name.replace('"', "_").replace("\r", "_").replace("\n", "_")
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\n'
                     f"Content-Type: {ctype}\r\n\r\n".encode("utf-8") + raw + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        headers = {"X-CSRF-Token": self.token,
                   "Content-Type": f"multipart/form-data; boundary={boundary}"}
        if self.read_once:
            headers["X-NiCo-Read-Once"] = ",".join(sorted(self.read_once))
        req = urllib.request.Request(self.base + path, data=b"".join(parts), method="POST",
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self._notice(r.headers)
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            self._notice(e.headers)
            try:
                return json.loads(e.read().decode("utf-8"))
            except ValueError:
                return {"error": f"HTTP {e.code}"}
        except (OSError, urllib.error.URLError):
            return {"error": "ERR_NO_SERVER"}

    def download(self, path: str, timeout: float = 300) -> tuple[int, dict, bytes]:
        """A GET whose answer is a file (the browser's download): status,
        headers, bytes. The caller saves it where the user chose."""
        req = urllib.request.Request(self.base + path, headers={"X-CSRF-Token": self.token})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self._notice(r.headers)
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            self._notice(e.headers)
            return e.code, dict(e.headers or {}), b""
        except (OSError, urllib.error.URLError):
            return 0, {}, b""

    def text(self, path: str) -> tuple[int, str]:
        """A GET whose answer is text (the rebuild log)."""
        req = urllib.request.Request(self.base + path, headers={"X-CSRF-Token": self.token})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
        except (OSError, urllib.error.URLError):
            return 0, ""

    def get(self, path: str) -> dict:
        """A plain GET of one of the web's routes."""
        return self._call("GET", path)

    def post(self, path: str, body: dict) -> dict:
        """A plain POST to one of the web's routes."""
        return self._call("POST", path, body)

    def outside_diff(self, path: str, base: str) -> dict:
        """/api/file/outside-diff: what changed on disk since base."""
        return self._call("GET", f"/api/file/outside-diff?path={urllib.parse.quote(path)}"
                          f"&base={urllib.parse.quote(base)}")

    def restructure_diff(self, path: str) -> dict:
        """/api/file/restructure-diff: what the panel would change."""
        return self._call("GET", f"/api/file/restructure-diff?path={urllib.parse.quote(path)}")

    def hm_patch(self, body: dict) -> dict:
        """/api/hm/patch: write the fields of the HM panel into the file."""
        return self._call("POST", "/api/hm/patch", body)

    def read_file(self, path: str) -> str:
        return self._call("GET", f"/api/file?path={urllib.parse.quote(path)}").get("content", "")

    # ── Panel form of a file (the routes of the web form, form.js / save.js)
    def parse_form(self, path: str) -> dict:
        """The complete form of a file, with its base (_base) for the
        outside-change check; unchanged it saves back the same file."""
        return self._call("GET", f"/api/parse/co?path={urllib.parse.quote(path)}")

    def preview(self, form: dict, path: str) -> str:
        """The file as the form would write it - nothing is written."""
        body = {k: v for k, v in form.items() if not k.startswith("_")}
        body["_path"] = path
        return self._call("POST", "/api/preview", body).get("configuration_nix", "")

    def save_form(self, form: dict, path: str, host: str | None = None,
                  overwrite: bool = False) -> str:
        """Write the form; returns the new base. host: the file is that
        host's default.nix (the web's host mode, its own route).
        ERR_CHANGED_OUTSIDE (409) when the file changed outside since it was
        read - overwrite=True is the user's answer, the server keeps the
        outside state in a checkpoint first."""
        body = dict(form)
        body.update({"_co_ready": True, "_co_path": path})
        if overwrite:
            body["_overwrite"] = True
        url = (f"/api/host/{urllib.parse.quote(host)}/config" if host else "/api/config")
        res = self._call("POST", url, body)
        if not res.get("success"):
            raise ApiError(res.get("error") or "ERR_SAVE")
        return res.get("_base") or ""

    def search_packages(self, query: str) -> dict:
        """/api/packages/search: nix search, can take a minute the first time."""
        import urllib.parse
        # The route gives nix search up to 60 s (packages.py).
        return self._call("GET", "/api/packages/search?q=" + urllib.parse.quote(query),
                          timeout=90)

    def gnome_indicator_context(self, host: str, file: str) -> dict:
        """/api/gnome-indicator-context: GNOME/update/extension elsewhere."""
        import urllib.parse
        return self._call("GET", "/api/gnome-indicator-context?"
                          + urllib.parse.urlencode({"host": host, "file": file}))

    def hm_files(self) -> dict:
        """/api/hm/files: the .nix files of hm_dir."""
        return self._call("GET", "/api/hm/files")

    def hm_create(self, username: str, home_dir: str, state_version: str) -> dict:
        """/api/hm/create: a new HM file for one user."""
        return self._call("POST", "/api/hm/create", {"username": username,
                          "home_dir": home_dir, "state_version": state_version})

    def create_flake(self) -> dict:
        """/api/flake/create: turn the classic config into a flake."""
        return self._call("POST", "/api/flake/create", {})

    def flake_hosts(self) -> dict:
        """/api/flake/hosts: flake_mode False = no flake.nix."""
        return self._call("GET", "/api/flake/hosts")

    def auto_upgrade_ready(self) -> dict:
        """/api/autoupgrade/ready: what the update still lacks here."""
        return self._call("GET", "/api/autoupgrade/ready")

    def status(self) -> dict:
        """/api/status: among others the running machine's root file system."""
        return self._call("GET", "/api/status")

    def state_version_hosts(self) -> dict:
        """Where system.stateVersion stands, per host (form.js hint)."""
        return self._call("GET", "/api/state-version/hosts")

    # ── Named conditions of settings_spec.py (show_if) that need the server
    def has_remote(self) -> bool:
        """Does the config have a remote? (as admin.js asks for the push rows)"""
        res = self._call("GET", "/api/git/remote-status")
        return bool(res.get("has_git") and res.get("has_remote"))
