"""Shared setup of the NiCo Terminal tests (not a test itself: no test_
prefix, check.py does not start it).

Split off on 2026-12-26 so the panel chapters can run as test files of
their own, side by side (Martin: the single file took 64 s and set the
pace of check.py). Every file that imports this gets its own throwaway
config, settings and runtime folder and its own NiCo server.
"""
import json, os, pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

tmp = pathlib.Path(tempfile.mkdtemp())
for k, v in {"XDG_CONFIG_HOME": tmp / "xdg", "XDG_CACHE_HOME": tmp / "cache",
             "XDG_RUNTIME_DIR": tmp / "run"}.items():
    v.mkdir(parents=True, exist_ok=True)
    os.environ[k] = str(v)
(tmp / "xdg" / "nico").mkdir()
SETTINGS = tmp / "xdg" / "nico" / "settings.json"
cfg = tmp / "config"
cfg.mkdir()
SETTINGS.write_text(json.dumps({"nixos_config_dir": str(cfg), "own_config": str(cfg),
                                "configs": [str(cfg)], "language": "de",
                                "options_asked": True, "git_sync": False}), encoding="utf-8")
CONFIG = cfg / "config.json"
CONFIG.write_text("{}", encoding="utf-8")

from nico import config_manager, generator, instance  # noqa: E402
config_manager.APP_SETTINGS_FILE = SETTINGS
(cfg / "configuration.nix").write_text(
    generator.generate_configuration_nix({"hostname": "t", "username": "nico"}), encoding="utf-8")
for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
             ["config", "user.name", "t"], ["add", "-A"], ["commit", "-q", "-m", "init"],
             # A remote nobody can reach: the push rows show (show_if
             # has_remote) and check_write fails.
             ["remote", "add", "origin", str(tmp / "nowhere.git")]):
    subprocess.run(["git"] + args, cwd=cfg, capture_output=True)

from nico.terminal import runtime  # noqa: E402
from nico.terminal.client import ApiError, Client  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def stored(p):
    return json.loads(p.read_text(encoding="utf-8"))


server = runtime.Server().start()
client = Client(server.port, server.token)
# A tidy config: the start's upkeep check (git.js checkGitHygiene) has
# nothing to say, so its window does not stand in front of every test.
client.request("POST", "/api/git/hygiene/fix", {"actions": ["gitignore"]})
assert not client.request("GET", "/api/git/hygiene").get("items"),     client.request("GET", "/api/git/hygiene")
CO = cfg / "configuration.nix"


def finish() -> None:
    """Stop the server, print the verdict, exit 0 only without failures."""
    server.stop()
    print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
    sys.exit(1 if fails else 0)
