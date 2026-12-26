"""Match paths against policy entries. Used by the server and by the agent hook.

Entries can be:
- a name, such as `.ssh` or `.env.*`, which matches that file or folder anywhere;
- part of a path, such as `.docker/config.json`;
- a full path, such as `/etc/passwd`;
- an exception, such as `!.env.example`, for a file name that is safe to use.
"""

import fnmatch
import os
import pathlib

_WILDCARDS = set("*?[")


def _part_matches(part: str, pattern: str) -> bool:
    if fnmatch.fnmatchcase(part, pattern):
        return True
    # `cat .env*` reaches `.env`. Only dotted wildcards count, or `ls *` would match everything.
    return part.startswith(".") and bool(_WILDCARDS & set(part)) and fnmatch.fnmatchcase(pattern, part)


def _full(path: str) -> str:
    return str(pathlib.Path(os.path.expanduser(path)).resolve()).lower()


def matching_entry(path: str, entries: list[str]) -> str | None:
    """Return the first entry that covers this path, or None."""
    parts = [p for p in path.replace("\\", "/").lower().split("/") if p]
    if not parts:
        return None
    exceptions = [e.strip()[1:].lower() for e in entries if e.strip().startswith("!")]
    # An exception must be spelled out. A wildcard could match real secrets as well.
    excepted = not (_WILDCARDS & set(parts[-1])) and any(fnmatch.fnmatchcase(parts[-1], e) for e in exceptions)
    for entry in entries:
        raw = str(entry).strip().replace("\\", "/")
        if not raw or raw.startswith("!"):
            continue
        if os.path.isabs(raw) or raw.startswith("~"):
            try:
                # Compare real locations: on macOS, /etc is a link to /private/etc.
                if path.startswith(("/", "~")) and _full(path) == _full(raw):
                    return entry
            except (OSError, RuntimeError):
                pass
            continue
        pattern = [p for p in raw.lower().split("/") if p]
        for start in range(len(parts) - len(pattern) + 1):
            window = parts[start : start + len(pattern)]
            if all(_part_matches(part, p) for part, p in zip(window, pattern)):
                if excepted and start + len(pattern) == len(parts):
                    continue
                return entry
    return None


def matching_extension(path: str, extensions: list[str]) -> str | None:
    """Return the blocked ending this path has. A bare `.key`, as used by `jq .key`, is not a file ending."""
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for extension in extensions:
        ending = str(extension).strip().lower()
        index = name.find(ending, 1) if ending else -1
        while index > 0:
            after = name[index + len(ending) : index + len(ending) + 1]
            if not (after.isalnum() or after == "_"):
                return extension
            index = name.find(ending, index + 1)
    return None
