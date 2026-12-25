"""Work out which files a shell command deletes, moves or overwrites.

Used only to decide what to back up, never to decide whether a command may run.
Targets hidden in scripts or variables cannot be seen here.
"""

import glob
import os
import pathlib

from policy_engine import shell_command_contexts
from shell_reader import Word as _Word, strip_wrappers, tokenize

_WRITE_OPERATORS = {">", ">|", "&>", ">&"}
_MAX_GLOB_MATCHES = 1000


def _paths(word: _Word, cwd: pathlib.Path | None, home: pathlib.Path) -> list[pathlib.Path]:
    if word.dynamic or not word:
        return []
    pattern = word.pattern
    if pattern == "~" or pattern.startswith("~/"):
        pattern = glob.escape(str(home)) + pattern[1:]
    if not os.path.isabs(pattern):
        if cwd is None:
            return []
        pattern = os.path.join(glob.escape(str(cwd)), pattern)
    # iglob also handles plain names, and returns only paths that exist.
    matches = []
    for match in glob.iglob(pattern):
        matches.append(pathlib.Path(os.path.normpath(match)))
        if len(matches) >= _MAX_GLOB_MATCHES:
            break
    return matches


def _split_options(args: list[_Word]) -> tuple[list[_Word], list[_Word]]:
    options: list[_Word] = []
    names: list[_Word] = []
    for index, arg in enumerate(args):
        if arg == "--":
            return options, names + args[index + 1 :]
        (options if arg.startswith("-") and arg != "-" else names).append(arg)
    return options, names


def _rm_targets(args: list[_Word], expand) -> list[pathlib.Path]:
    options, names = _split_options(args)
    recursive = any(
        o in {"--recursive", "--dir"} or (not o.startswith("--") and set(o[1:]) & set("rRd")) for o in options
    )
    found = [p for name in names for p in expand(name)]
    # Removing a link leaves the file it points to alone.
    return [p for p in found if not p.is_symlink() and (recursive or not p.is_dir())]


def _mv_targets(args: list[_Word], expand) -> list[pathlib.Path]:
    destination: _Word | None = None
    rest: list[_Word] = []
    index = 0
    while index < len(args):
        if args[index] in {"-t", "--target-directory"} and index + 1 < len(args):
            destination = args[index + 1]
            index += 1
        else:
            rest.append(args[index])
        index += 1
    _options, names = _split_options(rest)
    if destination is None:
        if len(names) < 2:
            return []
        destination = names.pop()
    sources = [p for name in names for p in expand(name) if not p.is_symlink()]
    overwritten: list[pathlib.Path] = []
    for target in expand(destination):
        if target.is_dir():
            overwritten.extend(target / s.name for s in sources if (target / s.name).is_file())
        else:
            overwritten.append(target)
    return sources + overwritten


def _command_targets(words: list[_Word], expand) -> list[pathlib.Path]:
    if not words:
        return []
    name, args = os.path.basename(words[0]), words[1:]
    if name == "git" and args and args[0] in {"rm", "mv"}:
        name, args = str(args[0]), args[1:]
    if name == "rm":
        return _rm_targets(args, expand)
    if name == "mv":
        return _mv_targets(args, expand)
    if name == "find":
        runs = [os.path.basename(args[i + 1]) for i, a in enumerate(args[:-1]) if a in {"-exec", "-execdir", "-ok"}]
        if "-delete" in args or {"rm", "mv"} & set(runs):
            starts = []
            for arg in args:
                if arg.startswith("-") or arg in {"(", "!"}:
                    break
                starts.append(arg)
            return [p for start in starts for p in expand(start)]
    return []


def modification_targets(command: str, workspace: str) -> list[str]:
    """Existing files and folders the command would delete, move or overwrite."""
    root = pathlib.Path(workspace).resolve()
    found: dict[str, None] = {}

    for context in shell_command_contexts(command):
        cwd: pathlib.Path | None = root
        saved: list[pathlib.Path | None] = []
        words: list[_Word] = []
        redirect = ""

        def expand(word: _Word) -> list[pathlib.Path]:
            return _paths(word, cwd, root)  # Commands run with HOME set to the workspace.

        def finish(operator: str) -> None:
            nonlocal cwd
            simple = strip_wrappers(words)
            for path in _command_targets(simple, expand):
                found[str(path)] = None
            if simple and simple[0] in {"cd", "pushd"}:
                names = [w for w in simple[1:] if not w.startswith("-")]
                matches = expand(names[0]) if names else [root]
                known = not any(name.dynamic for name in names)
                if matches:
                    cwd = matches[0]
                elif not known or operator == "&&":
                    # `cd $UNKNOWN`, or a folder that does not exist yet: relative names cannot be resolved.
                    cwd = None
                # Otherwise `cd` fails and the shell carries on where it was.
            words.clear()

        for kind, value in [*tokenize(context), ("operator", ";")]:
            if kind == "word":
                if redirect:
                    is_stream = redirect == ">&" and (value.isdigit() or value == "-")
                    if redirect in _WRITE_OPERATORS and not is_stream:
                        for path in expand(value):
                            if path.is_file():  # Not /dev/null
                                found[str(path)] = None
                    redirect = ""
                else:
                    words.append(value)
            elif value[0] in "<>" or value.startswith("&>"):
                redirect = str(value)
            else:
                redirect = ""
                finish(str(value))
                if value == "(":
                    saved.append(cwd)
                elif value == ")" and saved:
                    cwd = saved.pop()
    return list(found)
