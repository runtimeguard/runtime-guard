"""Sign-in token shared by the web GUI backend and the CLI."""

import os
import pathlib
import secrets

UI_API_TOKEN_FILENAME = "ui_api_token"


def ui_api_token_path(policy_path: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(policy_path).parent / UI_API_TOKEN_FILENAME


def load_or_create_ui_api_token(policy_path: pathlib.Path) -> str:
    path = ui_api_token_path(policy_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if token:
            _restrict_permissions(path)
            return token
    token = secrets.token_hex(24)
    # Create with owner-only permissions so the token is never briefly readable.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token)
    _restrict_permissions(path)
    return token


def _restrict_permissions(path: pathlib.Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def sign_in_url(host: str, port: int, token: str) -> str:
    # The fragment is handled in the browser and never sent to the server.
    return f"http://{host}:{port}/#token={token}"
