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
must not decide another's result.

Since 2026-12-26 the route tests run side by side, by default as many as
the machine has cores (-j to change it; Martin: 218 s one after another
were too long). Each one now also gets its own XDG_RUNTIME_DIR - six tests
register a NiCo instance there and would see each other's - and its own
TMPDIR. The roundtrip runs alongside. A test that fails runs once more
alone: passing then is reported, it points to tests getting in each
other's way rather than to a fault in NiCo, and counts as passed - the same
rule as testing/ui/run_all.py. The browser tests (testing/ui/) are not
part of this: they need Chromium and a throwaway config per test, see
testing/ui/README.md.

Exit code 0 only when the roundtrip and every route test pass; the names of
the failed ones are listed at the end, with the tail of their output.
"""
from __future__ import annotations

import argparse
import concurrent.futures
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


def isolated_env(tmp: str) -> dict:
    """The environment of one test: settings, cache, runtime and temp
    folders of its own."""
    env = dict(os.environ)
    for var, sub in (("XDG_CONFIG_HOME", "xdg"), ("XDG_CACHE_HOME", "cache"),
                     ("XDG_RUNTIME_DIR", "run"), ("TMPDIR", "tmp")):
        path = Path(tmp) / sub
        path.mkdir(mode=0o700)
        env[var] = str(path)
    return env


def run_test(test: Path) -> tuple[int, str, float]:
    with tempfile.TemporaryDirectory(prefix="nico-check-") as tmp:
        return run([sys.executable, "-B", "-u", str(test)], isolated_env(tmp))


def main() -> int:
    parser = argparse.ArgumentParser(description="Roundtrip plus all route tests.")
    parser.add_argument("--no-roundtrip", action="store_true", help="Route tests only.")
    parser.add_argument("-k", dest="pattern", default="",
                        help="Only route tests whose file name contains this text.")
    parser.add_argument("-j", dest="jobs", type=int, default=os.cpu_count() or 4,
                        help="Tests at once (default: number of cores; 1 = one after another).")
    args = parser.parse_args()

    failed: list[tuple[str, str]] = []
    passed = 0
    start = time.monotonic()
    tests = sorted(p for p in ROUTES.glob("test_*.py") if args.pattern in p.name)
    print(f"route tests  {len(tests)} in testing/routes/, {args.jobs} at once"
          + ("" if args.no_roundtrip else ", roundtrip alongside"), flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        jobs = {}
        if not args.no_roundtrip:
            jobs[pool.submit(run, [sys.executable, "-B", "testing/run.py"],
                             dict(os.environ))] = "roundtrip"
        for test in tests:
            jobs[pool.submit(run_test, test)] = test
        for job in concurrent.futures.as_completed(jobs):
            what = jobs[job]
            name = what if isinstance(what, str) else what.stem
            code, out, secs = job.result()
            if code != 0 and not isinstance(what, str):
                # Once more alone, after the others are done (below).
                failed.append((name, out))
                print(f"  red     {name} (exit {code}) - runs again alone", flush=True)
                continue
            if code == 0:
                passed += 1
                print(f"  ok      {name} ({secs:.0f}s)", flush=True)
            else:
                failed.append((name, out))
                print(f"  FAILED  {name} (exit {code})", flush=True)

    again = [(n, o) for n, o in failed if n != "roundtrip"]
    failed = [(n, o) for n, o in failed if n == "roundtrip"]
    for name, first in again:
        code, out, secs = run_test(ROUTES / f"{name}.py")
        if code == 0:
            passed += 1
            # The red output is the only trace of the cause: shown, not dropped.
            tail = "\n".join("          " + line for line in first.rstrip().splitlines()[-12:])
            print(f"  ok      {name} ({secs:.0f}s) - red side by side, green alone: "
                  f"tests getting in each other's way? The red run ended:\n{tail}", flush=True)
        else:
            failed.append((name, out))
            print(f"  FAILED  {name} (exit {code}, also alone)", flush=True)

    print(f"\n{time.monotonic() - start:.0f}s")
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
