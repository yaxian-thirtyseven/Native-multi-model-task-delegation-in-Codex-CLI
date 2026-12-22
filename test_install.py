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

    def test_render_preserves_trusted_hook_state(self):
        original = '[hooks.state]\nstartup = "trusted"\n'
        (self.home / "config.toml").write_text(original)
        files = installer.render(self.home)
        self.assertIn('[hooks.state]\nstartup = "trusted"', files["config.toml"])

    def test_render_rejects_inline_hooks_and_legacy_profiles(self):
        cases = (
            ('[hooks]\nSessionStart = []\n', "hooks"),
            ('[profiles.old]\nmodel = "old"\n', "profiles"),
            ('[profile]\nmodel = "old"\n', "profile"),
        )
        for config, expected in cases:
            with self.subTest(expected=expected):
                (self.home / "config.toml").write_text(config)
                with self.assertRaisesRegex(ValueError, "迁移"):
                    installer.render(self.home)

    def test_installed_role_and_routing_protocol(self):
        with patch.object(installer, "strict_check"):
            installer.install(self.home)
        luna = (self.home / "agents/worker_luna.toml").read_text()
        luna_config = (self.home / "luna.config.toml").read_text()
        sol = (self.home / "agents/reviewer_sol.toml").read_text()
        sol_config = (self.home / "sol.config.toml").read_text()
        main = (self.home / "config.toml").read_text()
        rules = (self.home / "AGENTS.md").read_text()
        self.assertIn('model = "gpt-6-luna"', luna)
        self.assertIn('model = "gpt-6.2-sol"', sol)
        self.assertIn('sandbox_mode = "workspace-write"', luna)
        self.assertIn('sandbox_mode = "read-only"', sol)
        self.assertIn('model_reasoning_effort = "medium"', luna_config)
        self.assertIn('model_reasoning_effort = "medium"', sol_config)
        self.assertIn('sandbox_mode = "workspace-write"', main)
        for rule in ("worker_sol", "worker_luna", "禁止再委派"):
            self.assertIn(rule, rules)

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

    def test_render_time_edit_is_preserved_and_install_aborts(self):
        config = self.home / "config.toml"
        concurrent_edit = config.read_text() + "# edited during render\n"
        original_render = installer.render
        def edit_after_render(home):
            files = original_render(home)
            config.write_text(concurrent_edit)
            return files
        with patch.object(installer, "render", side_effect=edit_after_render):
            with self.assertRaisesRegex(RuntimeError, "安装期间文件发生变化"):
                installer.install(self.home)
        self.assertEqual(config.read_text(), concurrent_edit)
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


class RoutingPolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = (Path(__file__).parent / "templates/routing.md").read_text(encoding="utf-8")

    def test_dispatch_budget_and_permissions(self):
        self.assertLess(len(self.rules.encode()), 4000)
        for rule in ("纯对话", "不逐级试跑", "单一任务最多一次额外调用",
                     "混合任务默认最多两次", "均合计原生派单和外部调用",
                     'fork_turns="none"', "当前已是目标模型则直接做对应部分",
                     "分别核实当前模型和可派生能力", "用通用 worker 指定目标模型",
                     "仅回退受影响部分，其他部分照计划执行", "实际执行者及是否回退",
                     "禁止 followup_task 循环、自动二审和重复验证", "不扩大权限"):
            with self.subTest(rule=rule):
                self.assertIn(rule, self.rules)

    def test_tier_boundaries(self):
        tiers = self.rules.splitlines()
        luna = next(line for line in tiers if line.startswith("1. "))
        flash = next(line for line in tiers if line.startswith("2. "))
        sol = next(line for line in tiers if line.startswith("3. "))
        astra = next(line for line in tiers if line.startswith("4. "))
        for rule in ("gpt-6-luna", "批处理优先于短任务例外", "操作文件前整批只派一次 worker_luna",
                     "不按文件或步骤拆单", "不复制名单", "不发往外部 API"):
            self.assertIn(rule, luna)
        for rule in ("deepseek-flash 仅用于中等、独立", "公开脱敏摘要", "已获用户授权且 WSL 本机存在",
                     "优先调用一次 --sanitized-code", "禁止外发",
                     "不重试、不绕过沙盒"):
            self.assertIn(rule, flash)
        self.assertIn("gpt-6.2-sol（worker_sol）处理困难及高风险实现", sol)
        self.assertIn("新旧存档兼容、状态及奖励逻辑、隔离回归测试", sol)
        self.assertIn("gpt-6.3-astra 仅处理极难且无法通过既有机制解决的核心", astra)
        self.assertIn("未查清业务细节、涉及存档或高风险本身不升档", astra)

    def test_mixed_assignment_and_handoff(self):
        for rule in ("先找可独立验收的边界，仅在拆分有净收益时按档合并",
                     "依赖通过简短接口交接，明确文件归属，不并行修改同一文件",
                     "图标和资源校验及分页实现合并交 Luna",
                     "20 人存档迁移、奖励状态、新旧兼容和隔离回归交 Sol",
                     "仅格式推导交 Astra，输出格式约定供 Sol 迁移"):
            with self.subTest(rule=rule):
                self.assertIn(rule, self.rules)


if __name__ == "__main__":
    unittest.main()
