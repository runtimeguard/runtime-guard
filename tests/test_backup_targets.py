import json
import os
import pathlib
import shutil
import socket
import tempfile
import unittest
from unittest.mock import patch

import backup
import config
import policy_engine
from tools import command_tools
from tools.command_tools import execute_command

from tests.test_helpers import apply_test_environment, install_test_policy, reset_runtime_state, restore_policy


class CommandBackupTests(unittest.TestCase):
    def setUp(self):
        self.base = pathlib.Path(tempfile.mkdtemp(prefix="airg-bak-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.ws = self.base / "ws"
        self.ws.mkdir()
        stack = apply_test_environment(self.ws)
        stack.__enter__()
        self.addCleanup(stack.close)
        self.store = self.base / "store"
        for module in (backup, policy_engine):
            item = patch.object(module, "BACKUP_DIR", str(self.store))
            item.start()
            self.addCleanup(item.stop)
        item = patch.object(command_tools, "refresh_policy_if_changed")
        item.start()
        self.addCleanup(item.stop)
        self.addCleanup(restore_policy, install_test_policy())
        reset_runtime_state()
        for name in ("project/notes.txt", "project/keep.txt", "project/logs/a.log", "project/logs/b.log", "notes.txt", "other/big.txt"):
            path = self.ws / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)

    def backed_up(self) -> set[str]:
        found = set()
        for manifest in self.store.glob("*/manifest.json"):
            found |= {os.path.relpath(item["source"], self.ws) for item in json.loads(manifest.read_text())}
        return found

    def events(self, name: str) -> list[dict]:
        lines = (self.ws / "activity.log").read_text().splitlines()
        return [e for e in map(json.loads, lines) if e.get("event") == name]

    def test_commands_that_change_nothing_make_no_backup(self):
        for command in (
            f"cd {self.ws}/project && ls 2>&1",
            f"ls {self.ws}/project 2>&1 | head -5",
            "cat project/notes.txt 2>/dev/null",
            "ls project >/dev/null 2>&1",
            "ls project &>/dev/null",
            "echo 'a > b' project/notes.txt",
            "echo \"rm project/notes.txt\"",
            "grep rm project/notes.txt",
            "echo project/notes.txt \\> x",
            "test 1 -gt 0 && echo project/notes.txt >&2",
        ):
            with self.subTest(command):
                execute_command(command)
                self.assertEqual(self.backed_up(), set())

    def test_only_the_real_targets_are_backed_up(self):
        cases = {
            f"cd {self.ws}/project && rm notes.txt": {"project/notes.txt"},
            "cd project && rm -f notes.txt 2>&1": {"project/notes.txt"},
            "(cd project && rm notes.txt); rm notes.txt": {"project/notes.txt", "notes.txt"},
            "cd project; cd logs; rm a.log": {"project/logs/a.log"},
            "cd project && rm logs/*.log": {"project/logs/a.log", "project/logs/b.log"},
            "cd missing; rm notes.txt": {"notes.txt"},
            "cd missing && rm notes.txt": set(),
            "rm -r project/logs": {"project/logs"},
            "/bin/rm -- project/notes.txt": {"project/notes.txt"},
            "X=1 env Y=2 rm project/notes.txt": {"project/notes.txt"},
            "if true; then rm project/notes.txt; fi": {"project/notes.txt"},
            "echo \"$(rm project/notes.txt)\"": {"project/notes.txt"},
            "mv project/notes.txt project/logs/": {"project/notes.txt"},
            "mv project/notes.txt notes.txt": {"project/notes.txt", "notes.txt"},
            "mv -t project notes.txt": {"notes.txt", "project/notes.txt"},
            "echo x > project/notes.txt": {"project/notes.txt"},
            "cat other/big.txt >project/notes.txt 2>&1": {"project/notes.txt"},
            "ls other &> project/notes.txt": {"project/notes.txt"},
            "echo x >| 'project/notes.txt'": {"project/notes.txt"},
            "find project/logs -name '*.log' -delete": {"project/logs"},
            "find project/logs -name '*.log' -exec rm {} +": {"project/logs"},
        }
        for command, expected in cases.items():
            with self.subTest(command):
                shutil.rmtree(self.store, ignore_errors=True)
                for name in ("project/notes.txt", "project/logs/a.log", "project/logs/b.log", "notes.txt"):
                    (self.ws / name).parent.mkdir(parents=True, exist_ok=True)
                    (self.ws / name).write_text(name)
                (self.ws / "project/logs/notes.txt").unlink(missing_ok=True)
                execute_command(command)
                self.assertEqual(self.backed_up(), expected)

    def test_append_is_not_backed_up(self):
        execute_command("echo x >> project/notes.txt")
        self.assertEqual(self.backed_up(), set())

    def test_large_folder_is_skipped_logged_and_command_still_runs(self):
        config.POLICY["audit"]["backup_max_mb"] = 1
        (self.ws / "other/big.txt").write_bytes(b"x" * 2_000_000)
        execute_command("rm -r other")
        self.assertFalse((self.ws / "other").exists())
        self.assertEqual(self.backed_up(), set())
        self.assertIn("backup_max_mb", self.events("backup_skipped")[0]["backup_skipped"][0]["reason"])

    def test_sockets_and_links_do_not_stop_the_command(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "private.txt").write_text("private")
        os.symlink(outside, self.ws / "other/link")
        os.symlink("missing", self.ws / "other/dangling")
        here = os.getcwd()
        os.chdir(self.ws / "other")
        try:
            sock = socket.socket(socket.AF_UNIX)
            sock.bind("s")
        finally:
            os.chdir(here)
        self.addCleanup(sock.close)
        execute_command("rm -r other")
        self.assertFalse((self.ws / "other").exists())
        self.assertTrue((outside / "private.txt").exists())
        saved = next(self.store.glob("*/other"))
        self.assertEqual((saved / "big.txt").read_text(), "other/big.txt")
        self.assertTrue((saved / "link").is_symlink())

    def test_backup_store_inside_the_folder_is_not_copied_into_itself(self):
        store = self.ws / "project/store"
        with patch.object(backup, "BACKUP_DIR", str(store)):
            location = pathlib.Path(backup.backup_paths([str(self.ws / "project")]))
        self.assertTrue((location / "project/notes.txt").exists())
        self.assertFalse((location / "project/store").exists())

    def test_files_outside_the_workspace_are_ignored(self):
        (self.base / "x.txt").write_text("x")
        execute_command(f"rm {self.base}/x.txt")
        self.assertEqual(self.backed_up(), set())

    def test_rejects_bad_size_limit(self):
        with self.assertRaises(ValueError):
            config._validate_and_normalize_policy({"audit": {"backup_max_mb": 0}})


if __name__ == "__main__":
    unittest.main()
