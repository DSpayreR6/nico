"""Entkoppeln nimmt die Updates vom Remote-Repository mit (Martin, 2026-12-21:
„dieser Polkit-Aufruf für das automatische Update … sollte auch aus der Config
verschwinden, wenn man NiCo zurückbaut“).

Geprüft:
  1. Alle acht Formen, die NiCo schreibt (boot/switch × Flake/klassisch ×
     mit/ohne Regel ohne Passwort), verschwinden vollständig; der Rest bleibt.
  2. Eingerückt wie in einer Host-Datei: ebenso.
  3. Ein von Hand geänderter Block bleibt, wie er ist.
  4. Über /api/config/detach: configuration.nix ohne Block und ohne
     NiCo-Kommentare, die Datei wird gemeldet und bleibt gültiges Nix.
"""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from nico import generator, importer, config_manager  # noqa: E402

KEEP = ["  networking.hostName = \"pc\";", "  nix.settings.auto-optimise-store = true;"]
TRACES = ("autoUpgrade", "nixos-upgrade", "nico-activate", "polkit", "50-nico-upgrade")


def wrap(block):
    return "\n".join(["{ pkgs, ... }:", "{", KEEP[0], *block, KEEP[1], "}", ""])


class StripTest(unittest.TestCase):
    def test_every_shape(self):
        n = 0
        for op in ("boot", "switch"):
            for flake in (True, False):
                for nopass in (True, False):
                    block = generator.auto_upgrade_lines(
                        {"auto_upgrade": True, "auto_upgrade_operation": op,
                         "auto_upgrade_nopass": nopass}, flake=flake)
                    out = importer.strip_auto_upgrade(wrap(block))
                    self.assertEqual(out, wrap([]), (op, flake, nopass))
                    n += 1
        self.assertEqual(n, 8)

    def test_indented(self):
        block = generator.auto_upgrade_lines({"auto_upgrade": True}, flake=True)
        text = wrap(["    " + l for l in block])
        self.assertEqual(importer.strip_auto_upgrade(text), wrap([]))

    def test_hand_edited_stays(self):
        block = generator.auto_upgrade_lines({"auto_upgrade": True}, flake=True)
        block = [l.replace('"boot"', '"switch"') if "operation" in l else l for l in block]
        block.insert(2, "    dates = \"04:40\";")
        text = wrap(block)
        self.assertEqual(importer.strip_auto_upgrade(text), text)


class DetachRouteTest(unittest.TestCase):
    def test_detach_removes_block(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "testing") as tmp:
            root = Path(tmp)
            (root / "xdg" / "nico").mkdir(parents=True)
            cfg = root / "config"
            cfg.mkdir()
            (cfg / "config.json").write_text("{}", encoding="utf-8")
            data = config_manager.get_defaults()
            data.update(_flake_mode=False, auto_upgrade=True, auto_upgrade_nopass=True,
                        auto_upgrade_operation="boot")
            conf = cfg / "configuration.nix"
            conf.write_text(generator.generate_configuration_nix(data), encoding="utf-8")
            self.assertIn("nico-activate", conf.read_text(encoding="utf-8"))
            with patch.dict(os.environ, XDG_CONFIG_HOME=str(root / "xdg")):
                config_manager.save_app_settings({"nixos_config_dir": str(cfg), "language": "de"})
                from nico import server
                client = server.create_app().test_client()
                page = client.get("/").get_data(as_text=True)
                csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)[1]
                r = client.post("/api/config/detach", json={}, headers={"X-CSRF-Token": csrf})
                self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
                self.assertIn("configuration.nix", r.get_json()["cleaned_files"])
            text = conf.read_text(encoding="utf-8")
            for word in TRACES:
                self.assertNotIn(word, text, word)
            self.assertNotIn("NiCo", text)
            self.assertFalse((cfg / "config.json").exists())
            p = subprocess.run(["nix-instantiate", "--parse", str(conf)],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
