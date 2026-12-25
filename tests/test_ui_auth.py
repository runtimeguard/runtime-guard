import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import unittest

import policy_engine
import ui_auth

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"

# The backend binds its state paths at import time, so exercise it in a child process.
PROBE = """
import json
import approvals
from ui import backend_flask as b

c = b.app.test_client()
host = "http://127.0.0.1:5001"
command = "echo hi"
token, _ = approvals.issue_or_reuse_approval_token(command, session_id="s", affected_paths=[])
body = {"token": token, "command": command}
pending = lambda: any(i["token"] == token for i in approvals.list_pending_approvals())
post = lambda headers: c.post("/approvals/approve", base_url=host, json=body, headers=headers).status_code
out = {
    "none": post({}),
    "origin": post({"Origin": host}),
    "referer": post({"Referer": host + "/"}),
    "wrong": post({b.UI_API_TOKEN_HEADER: "wrong"}),
    "non_ascii": post({b.UI_API_TOKEN_HEADER: "\\u00e9"}),
    "pending_after_forgery": pending(),
    "policy": c.post("/policy/apply", base_url=host, json={}, headers={"Origin": host}).status_code,
    "index_has_token": b.UI_API_TOKEN in c.get("/", base_url=host).get_data(as_text=True),
    "policy_has_token": b.UI_API_TOKEN in c.get("/policy", base_url=host).get_data(as_text=True),
    "status_out": c.get("/auth/status", base_url=host).get_json(),
    "status_in": c.get("/auth/status", base_url=host, headers={b.UI_API_TOKEN_HEADER: b.UI_API_TOKEN}).get_json(),
    "valid": post({b.UI_API_TOKEN_HEADER: b.UI_API_TOKEN}),
    "pending_after_valid": pending(),
}
print("RESULT" + json.dumps(out))
"""


class UiAuthTests(unittest.TestCase):
    def test_only_the_token_authorizes_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = pathlib.Path(tmp)
            (state / "policy.json").write_text(json.dumps({"telemetry": {"enabled": False}}))
            env = {
                **os.environ,
                "PYTHONPATH": str(SRC),
                "AIRG_POLICY_PATH": str(state / "policy.json"),
                "AIRG_APPROVAL_DB_PATH": str(state / "approvals.db"),
                "AIRG_APPROVAL_HMAC_KEY_PATH": str(state / "approvals.db.hmac.key"),
                "AIRG_LOG_PATH": str(state / "activity.log"),
                "AIRG_REPORTS_DB_PATH": str(state / "reports.db"),
                "AIRG_WORKSPACE": str(state / "ws"),
            }
            proc = subprocess.run([sys.executable, "-c", PROBE], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout.split("RESULT", 1)[1])
        for attempt in ("none", "origin", "referer", "wrong", "non_ascii", "policy"):
            self.assertEqual(out[attempt], 401, attempt)
        self.assertTrue(out["pending_after_forgery"])
        self.assertFalse(out["index_has_token"])
        self.assertFalse(out["policy_has_token"])
        self.assertEqual(out["status_out"], {"authenticated": False})
        self.assertEqual(out["status_in"], {"authenticated": True})
        self.assertEqual(out["valid"], 200)
        self.assertFalse(out["pending_after_valid"])

    def test_token_file_is_private_and_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy = pathlib.Path(tmp) / "policy.json"
            token = ui_auth.load_or_create_ui_api_token(policy)
            path = ui_auth.ui_api_token_path(policy)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(ui_auth.load_or_create_ui_api_token(policy), token)

    def test_token_file_is_a_protected_runtime_path(self):
        names = {path.name for path in policy_engine._runtime_protected_paths()}
        self.assertIn(ui_auth.UI_API_TOKEN_FILENAME, names)


if __name__ == "__main__":
    unittest.main()
