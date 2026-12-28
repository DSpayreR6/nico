"""Run the browser tests side by side (Martin, 2026-12-26).

One after another the suite took 20-25 minutes. Each test gets its own
throw-away config (make_test_config.py), its own XDG directories and its
own port (NICO_UI_PORT), so several can run at once. A test that fails in
the crowd runs once more alone before it counts as red: a timing-bound
check may lose under load, a real error fails again.

Green or red is the exit code of the test, never its text.

    export CHROMEDRIVER=$ENV/bin/chromedriver CHROME_BIN=$ENV/bin/chromium
    export TREE_SITTER_NIX_GRAMMAR=$GRAMMAR
    $ENV/bin/python3 testing/ui/run_all.py              # all, 4 at once
    $ENV/bin/python3 testing/ui/run_all.py -j 6         # 6 at once, flakier
    $ENV/bin/python3 testing/ui/run_all.py test_toast test_i18n

Exit code 0 = all green. The output of every red test is printed, the
logs of all tests stay in the directory named at the end.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
TIMEOUT = 600   # seconds per test


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_one(name: str, logs: pathlib.Path, attempt: int) -> tuple[str, int, float, pathlib.Path]:
    base = pathlib.Path(tempfile.mkdtemp(prefix=f"{name}-", dir=logs))
    log = logs / f"{name}.{attempt}.log"
    start = time.monotonic()
    with open(log, "w", encoding="utf-8") as out:
        made = subprocess.run([sys.executable, str(HERE / "make_test_config.py"),
                               "--for", name, str(base)],
                              cwd=ROOT, stdout=subprocess.DEVNULL, stderr=out)
        if made.returncode != 0:
            return name, made.returncode, time.monotonic() - start, log
        env = dict(os.environ)
        env.pop("LD_LIBRARY_PATH", None)
        env.update({
            "XDG_CONFIG_HOME": str(base / "xdg"),
            "XDG_CACHE_HOME": str(base / "cache"),
            "XDG_RUNTIME_DIR": str(base / "run"),   # instance.json per test
            "NICO_UI_PORT": str(free_port()),
            "PYTHONUNBUFFERED": "1",   # a test ending in os._exit keeps its output
        })
        (base / "run").mkdir(mode=0o700, exist_ok=True)
        try:
            rc = subprocess.run([sys.executable, str(HERE / f"{name}.py")], cwd=ROOT,
                                env=env, stdout=out, stderr=subprocess.STDOUT,
                                timeout=TIMEOUT).returncode
        except subprocess.TimeoutExpired:
            out.write(f"\n*** Abgebrochen nach {TIMEOUT} s\n")
            rc = 124
    return name, rc, time.monotonic() - start, log


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tests", nargs="*", help="test names (default: all)")
    ap.add_argument("-j", "--jobs", type=int, default=4, help="tests at once (default 4)")
    args = ap.parse_args()
    for var in ("CHROMEDRIVER", "CHROME_BIN", "TREE_SITTER_NIX_GRAMMAR"):
        if not os.environ.get(var):
            print(f"{var} fehlt – siehe testing/ui/README.md")
            return 2
    # A set but wrong path (e.g. /parser twice) let NiCo fall back to the
    # regex parser without a word, and test_raw_panel_keep failed for no
    # visible reason (2026-12-18, hinweisliste.txt).
    sys.path.insert(0, str(HERE.parent.parent))
    from nico import nix_parser
    if not nix_parser.is_available():
        print("Tree-sitter-Grammatik lädt nicht (TREE_SITTER_NIX_GRAMMAR="
              f"{os.environ['TREE_SITTER_NIX_GRAMMAR']}) – NiCo liefe mit dem "
              "Regex-Parser, siehe testing/ui/README.md")
        return 2
    names = [n.removesuffix(".py") for n in args.tests] or \
        sorted(p.stem for p in HERE.glob("test_*.py"))
    logs = pathlib.Path(tempfile.mkdtemp(prefix="nico-ui-"))
    start = time.monotonic()
    print(f"{len(names)} Browser-Tests, {args.jobs} gleichzeitig")

    red: list[str] = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = [pool.submit(run_one, n, logs, 1) for n in names]
        for done in as_completed(jobs):
            name, rc, secs, _log = done.result()
            print(f"  {'OK ' if rc == 0 else 'ROT'}  {name}  ({secs:.0f} s)", flush=True)
            if rc != 0:
                red.append(name)

    still: list[tuple[str, pathlib.Path]] = []
    if red:
        print(f"\nNoch einmal allein: {len(red)}")
        for name in sorted(red):
            _n, rc, secs, log = run_one(name, logs, 2)
            print(f"  {'OK ' if rc == 0 else 'ROT'}  {name}  ({secs:.0f} s)", flush=True)
            if rc != 0:
                still.append((name, log))

    mins = (time.monotonic() - start) / 60
    for name, log in still:
        print(f"\n── {name} " + "─" * max(0, 60 - len(name)))
        print(log.read_text(encoding="utf-8", errors="replace")[-4000:])
    flaky = sorted(set(red) - {n for n, _ in still})
    print(f"\n{len(names) - len(still)} von {len(names)} grün in {mins:.1f} min")
    if flaky:
        print("Erst im zweiten Lauf grün (allein): " + ", ".join(flaky))
    if still:
        print("ROT: " + ", ".join(n for n, _ in still))
    print(f"Protokolle: {logs}")
    return 1 if still else 0


if __name__ == "__main__":
    sys.exit(main())
