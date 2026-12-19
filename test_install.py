import install as installer
import subprocess
import time
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "codex"
        self.home.mkdir()
        (self.home / "config.toml").write_text('model = "old-model"\n[custom]\nvalue = true\n')
        (self.home / "hooks.json").write_text(json.dumps({"keep": 1, "hooks": {"SessionStart": [
            {"matcher": "custom", "hooks": [{"type": "command", "command": "custom-hook"}]}
        ]}}))
        (self.home / "AGENTS.md").write_text("Existing instructions.\n")

    def test_render_merges_existing_settings(self):
        files = installer.render(self.home)
        self.assertIn('value = true', files["config.toml"])
        self.assertIn('model = "gpt-6.3-astra"', files["config.toml"])
        hooks = json.loads(files["hooks.json"])
        self.assertEqual(hooks["keep"], 1)
        self.assertEqual(hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"], "custom-hook")
        self.assertIn("Existing instructions.", files["AGENTS.md"])
        self.assertIn("<!-- codex-routing:start -->", files["AGENTS.md"])

    def test_repeated_install_is_idempotent(self):
        with patch.object(installer, "strict_check"):
            installer.install(self.home)
            mtimes = {p: p.stat().st_mtime_ns for p in self.home.rglob("*") if p.is_file()}
            backups = set(self.home.glob("*.bak.*"))
            installer.install(self.home)
        self.assertEqual(mtimes, {p: p.stat().st_mtime_ns for p in self.home.rglob("*") if p.is_file()})
        self.assertEqual(backups, set(self.home.glob("*.bak.*")))

    def test_strict_check_failure_rolls_back(self):
        original = (self.home / "config.toml").read_bytes()
        def fail(_):
            raise RuntimeError("rejected")
        with patch.object(installer, "strict_check", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "rejected"):
                installer.install(self.home)
        self.assertEqual((self.home / "config.toml").read_bytes(), original)
        self.assertFalse((self.home / "luna.config.toml").exists())

    def test_probe_script_reports_groups_and_is_bounded(self):
        script = installer.ROOT / installer.SCRIPT
        start = time.monotonic()
        result = subprocess.run(["bash", script], input="{}", text=True, check=True,
                                env=dict(os.environ, CODEX_HOME=str(self.home), PATH="/usr/bin:/bin"),
                                capture_output=True, timeout=3)
        self.assertLess(time.monotonic() - start, 3)
        self.assertLessEqual(len(result.stdout.splitlines()), 15)
        self.assertNotIn("/usr/bin/", result.stdout)
        for group in ("WSL/搜索", "WSL/构建", "WSL/检查", "WSL/诊断", "Windows"):
            self.assertIn(group, result.stdout)
        cache = self.home / "cache/local-tools.txt"
        self.assertIn("python3", cache.read_text())
        self.assertEqual(cache.stat().st_mode & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
