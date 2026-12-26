import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

import agent_posture
import hook_check

SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
GOOD = f'exec "{sys.executable}" "{SRC / "airg_hook.py"}"'


class HookFolder(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        hook_check._results.clear()

    def hook(self, body: str, name: str = "bin") -> str:
        path = self.root / name / "airg-hook"
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return str(path)

    def problem(self, command: str, own: str, client: str = "claude_code") -> str | None:
        with patch.dict(os.environ, {"AIRG_HOOK_COMMAND": own}):
            return hook_check.problem(command, client)


class HookCheckTests(HookFolder):
    def test_hook_is_found_next_to_a_linked_python(self) -> None:
        # In a venv, bin/python links to the system Python. airg-hook is beside the link.
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            for name in ("system", "venv"):
                (root / name).mkdir()
            (root / "system" / "python").write_text("")
            (root / "venv" / "python").symlink_to(root / "system" / "python")
            hook = root / "venv" / "airg-hook"
            hook.write_text("#!/bin/sh\n")
            hook.chmod(0o755)
            with (
                patch.dict("os.environ", {"VIRTUAL_ENV": "", "AIRG_HOOK_COMMAND": "", "PATH": ""}),
                patch.object(hook_check.sys, "executable", str(root / "venv" / "python")),
            ):
                self.assertEqual(hook_check.own_hook_command(), str(hook))

    def test_the_real_hook_passes_for_both_clients(self) -> None:
        own = self.hook(GOOD)
        for client in ("claude_code", "cursor"):
            self.assertIsNone(self.problem(own, own, client))

    def test_a_hook_without_its_folder_is_a_problem(self) -> None:
        self.assertIn("without its folder", self.problem("airg-hook", self.hook(GOOD)))

    def test_the_answer_sent_before_2_3_3_is_a_problem(self) -> None:
        old = json.dumps({"hookSpecificOutput": {"permissionDecision": "deny"}, "decision": "deny"})
        own = self.hook(f"echo '{old}'")
        self.assertIn("does not accept", self.problem(own, own))

    def test_silent_broken_and_missing_hooks_are_problems(self) -> None:
        silent, broken = self.hook("exit 0"), self.hook("exit 3", "other")
        self.assertIn("no readable answer", self.problem(silent, silent))
        self.assertIn("exit code 3", self.problem(broken, broken))
        gone = str(self.root / "gone" / "airg-hook")
        self.assertIn("missing", self.problem(gone, gone))

    def test_a_command_from_settings_that_is_not_ours_is_never_run(self) -> None:
        marker = self.root / "ran"
        foreign = self.hook(f'touch "{marker}"; {GOOD}', "project")
        self.assertIn("not this AIRG install", self.problem(foreign, self.hook(GOOD)))
        own = self.hook(GOOD)
        self.assertIsNotNone(self.problem(f'{own}; touch "{marker}"', own))
        self.assertFalse(marker.exists())

    def test_the_check_is_not_logged_and_passes_no_airg_settings(self) -> None:
        seen = self.root / "env"
        own = self.hook(f'env > "{seen}"; {GOOD}')
        with patch.dict(os.environ, {"AIRG_LOG_PATH": str(self.root / "log"), "AIRG_APPROVAL_HMAC_KEY_PATH": "/secret"}):
            self.assertIsNone(self.problem(own, own))
        self.assertFalse((self.root / "log").exists())
        self.assertNotIn("AIRG_APPROVAL", seen.read_text())


class HookPostureTests(HookFolder):
    def posture(self, command: str, own: str) -> dict:
        settings = self.root / "ws" / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        tools = ("Bash", "Write", "Edit", "MultiEdit", "Read", "Glob", "Grep")
        hooks = [{"matcher": t, "hooks": [{"type": "command", "command": command}]} for t in tools]
        settings.write_text(json.dumps({"hooks": {"PreToolUse": hooks}}))
        profile = {"agent_type": "claude_code", "agent_scope": "project", "workspace": str(self.root / "ws")}
        with patch.dict(os.environ, {"AIRG_HOOK_COMMAND": own}), patch(
            "agent_posture.pathlib.Path.home", return_value=self.root / "home"
        ):
            return agent_posture.build_posture_for_profile(profile)

    def test_a_working_hook_is_shown_as_active(self) -> None:
        own = self.hook(GOOD)
        row = self.posture(own, own)
        self.assertTrue(row["signals"]["tier1_hook_active"] and row["signals"]["tier2_hook_active"])
        self.assertIsNone(row["hook_problem"])

    def test_a_hook_that_cannot_run_is_not_shown_as_active(self) -> None:
        row = self.posture("airg-hook", self.hook(GOOD))
        self.assertFalse(row["signals"]["tier1_hook_active"] or row["signals"]["tier2_hook_active"])
        self.assertTrue(row["hook_configured"]["tier1_hook_active"] and row["hook_configured"]["tier2_hook_active"])
        self.assertIn("without its folder", row["hook_problem"])
        self.assertEqual(row["recommended_actions"][0], row["hook_problem"])


if __name__ == "__main__":
    unittest.main()
