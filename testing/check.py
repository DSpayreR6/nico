#!/usr/bin/env python3
"""One command for the headless checks: roundtrip plus every route test.

    nix-shell shell.nix --run "python testing/check.py"

Until 2026-12-06 there was no such command: `testing/run.py` ran the
roundtrip only, and the route tests were started one by one or in a
hand-written loop. A new test file did not run unless someone remembered it
(found when Codex added test_detach_string.py and asked how it would be
picked up). Now every testing/routes/test_*.py is collected by name, so a
new test runs from the moment it exists.

Each route test gets an empty XDG_CONFIG_HOME/XDG_CACHE_HOME of its own: it
must neither read nor write the user's settings, and one test's leftovers
must not decide another's result. The browser tests (testing/ui/) are not
part of this: they need Chromium and a throwaway config per test, see
testing/ui/README.md.

Exit code 0 only when the roundtrip and every route test pass; the names of
the failed ones are listed at the end, with the tail of their output.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ROOT / "testing" / "routes"
TIMEOUT = 600   # seconds per script; the slowest route test takes about a minute


def run(cmd: list[str], env: dict) -> tuple[int, str, float]:
    start = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True,
                              text=True, timeout=TIMEOUT)
        code, out = proc.returncode, proc.stdout + proc.stderr
    except subprocess.TimeoutExpired as exc:
        code = 124
        out = ((exc.stdout or b"").decode(errors="replace") if isinstance(exc.stdout, bytes)
               else (exc.stdout or "")) + f"\n[timeout after {TIMEOUT}s]"
    return code, out, time.monotonic() - start


def main() -> int:
    parser = argparse.ArgumentParser(description="Roundtrip plus all route tests.")
    parser.add_argument("--no-roundtrip", action="store_true", help="Route tests only.")
    parser.add_argument("-k", dest="pattern", default="",
                        help="Only route tests whose file name contains this text.")
    args = parser.parse_args()

    failed: list[tuple[str, str]] = []
    passed = 0

    if not args.no_roundtrip:
        print("roundtrip  testing/run.py ...", flush=True)
        code, out, secs = run([sys.executable, "-B", "testing/run.py"], dict(os.environ))
        if code == 0:
            passed += 1
            print(f"  ok      roundtrip ({secs:.0f}s)", flush=True)
        else:
            failed.append(("roundtrip", out))
            print(f"  FAILED  roundtrip (exit {code})", flush=True)

    tests = sorted(p for p in ROUTES.glob("test_*.py") if args.pattern in p.name)
    print(f"route tests  {len(tests)} in testing/routes/", flush=True)
    for test in tests:
        with tempfile.TemporaryDirectory(prefix="nico-check-") as tmp:
            env = dict(os.environ)
            env["XDG_CONFIG_HOME"] = str(Path(tmp) / "xdg")
            env["XDG_CACHE_HOME"] = str(Path(tmp) / "cache")
            code, out, secs = run([sys.executable, "-B", "-u", str(test)], env)
        if code == 0:
            passed += 1
            print(f"  ok      {test.stem} ({secs:.0f}s)", flush=True)
        else:
            failed.append((test.stem, out))
            print(f"  FAILED  {test.stem} (exit {code})", flush=True)

    total = passed + len(failed)
    print()
    if failed:
        for name, out in failed:
            tail = "\n".join(out.rstrip().splitlines()[-15:])
            print(f"── {name} ──\n{tail}\n")
        print(f"FAILED: {len(failed)} of {total}: " + ", ".join(n for n, _ in failed))
        return 1
    print(f"ALL PASSED: {total} of {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
