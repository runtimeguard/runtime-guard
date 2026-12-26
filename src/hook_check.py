"""Find AIRG's hook program and check that it runs and gives an answer the client accepts.

A client that cannot start the hook, or cannot read its answer, runs the tool anyway. So a
hook counts as active only if this check passes.

Client settings can live in a project folder, where an agent could have written them. The
check therefore only ever runs AIRG's own hook program, never another command it finds there.
"""

import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import time

_KEEP_SECONDS = 60
_results: dict[tuple, tuple[float, str | None]] = {}

_QUESTIONS = {
    "claude_code": {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "airg hook check"}},
    "cursor": {"hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": "airg hook check"}},
}
FIX = "Press Apply under Settings > Agents > Security Posture to repair it."


def own_hook_command() -> str:
    """Full path of the airg-hook that belongs to this install, or the bare name if it is missing."""
    explicit = str(os.environ.get("AIRG_HOOK_COMMAND", "")).strip()
    if explicit:
        parts = shlex.split(explicit)
        if parts:
            cmd = parts[0]
            if os.path.isabs(cmd):
                return cmd
            resolved = shutil.which(cmd)
            if resolved:
                return str(pathlib.Path(resolved).resolve())
            return cmd
        return explicit

    venv = str(os.environ.get("VIRTUAL_ENV", "")).strip()
    # Do not resolve links here. In a venv or pipx install, `python` is a link to the system
    # Python, and airg-hook sits next to the link, not next to the system Python.
    folders = [pathlib.Path(venv) / "bin"] if venv else []
    folders.append(pathlib.Path(sys.executable).absolute().parent)
    for folder in folders:
        candidate = folder / "airg-hook"
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate.resolve())

    resolved = shutil.which("airg-hook")
    if resolved:
        return str(pathlib.Path(resolved).resolve())
    return "airg-hook"


def _answer_problem(client: str, output: str) -> str | None:
    try:
        answer = json.loads(output)
    except json.JSONDecodeError:
        return "gave no readable answer"
    if not isinstance(answer, dict):
        return "gave no readable answer"
    if client == "claude_code":
        # Claude Code drops the whole answer if it holds a field it does not accept.
        specific = answer.get("hookSpecificOutput")
        refused = isinstance(specific, dict) and specific.get("permissionDecision") == "deny"
        return None if refused and set(answer) == {"hookSpecificOutput"} else "gave an answer Claude Code does not accept"
    return None if answer.get("permission") == "deny" else "gave an answer Cursor does not accept"


def _run(path: str, client: str) -> str | None:
    # No AIRG settings are passed on, and the test question is not written to the activity log.
    env = {k: v for k, v in os.environ.items() if not k.startswith("AIRG_")}
    env["AIRG_LOG_PATH"] = os.devnull
    try:
        done = subprocess.run([path], input=json.dumps(_QUESTIONS[client]), capture_output=True, text=True, env=env, timeout=10)
    except subprocess.TimeoutExpired:
        return "did not answer within 10 seconds"
    except OSError as exc:
        return f"could not be started ({exc.strerror or exc})"
    if done.returncode != 0:
        return f"stopped with an error (exit code {done.returncode})"
    return _answer_problem(client, done.stdout)


def problem(command: str, client: str) -> str | None:
    """Why this hook command would not protect the client, in plain words. None if it works."""
    command = str(command or "").strip()
    own = own_hook_command()
    if not os.path.isabs(own):
        return "AIRG cannot find its own airg-hook program. Reinstall AIRG."
    if command == "airg-hook":
        return f"The hook is set without its folder, so the client may not find it and would then allow the tool. {FIX}"
    if os.path.realpath(command) != os.path.realpath(own):
        return f"The hook points to {command}, which is not this AIRG install, so it was not checked. {FIX}"
    try:
        changed = os.stat(command).st_mtime_ns
    except OSError:
        return f"The hook program {command} is missing. {FIX}"
    key = (command, changed, client)
    checked_at, result = _results.get(key, (0.0, None))
    if key not in _results or time.monotonic() - checked_at > _KEEP_SECONDS:
        result = _run(command, client)
        _results[key] = (time.monotonic(), result)
    return f"The hook does not work: it {result}. Update AIRG, then restart the client." if result else None
