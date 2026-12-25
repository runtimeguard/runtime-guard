import os
import subprocess

from config import WORKSPACE_ROOT


def safe_subprocess_env() -> dict:
    source = os.environ.copy()
    allowed_exact = {
        "LANG",
        "LC_ALL",
        "TERM",
        "TZ",
        "PATH",
        "USER",
        "LOGNAME",
        "SHELL",
        "TMPDIR",
        # Identity only. Other AIRG_* values hold the approval signing secret or
        # point at AIRG state, and must never reach an agent command.
        "AIRG_AGENT_ID",
        "AIRG_WORKSPACE",
    }
    safe: dict[str, str] = {}
    for key, value in source.items():
        if key in allowed_exact:
            safe[key] = value

    safe["HOME"] = WORKSPACE_ROOT
    if "PATH" not in safe:
        safe["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    if "LANG" not in safe:
        safe["LANG"] = "C"
    if "LC_ALL" not in safe:
        safe["LC_ALL"] = safe["LANG"]
    return safe


def run_shell_command(command: str, timeout_seconds: int):
    return subprocess.run(
        command,
        shell=True,
        executable="/bin/bash",
        cwd=WORKSPACE_ROOT,
        env=safe_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
